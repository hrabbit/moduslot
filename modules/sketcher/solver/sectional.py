"""Sectional / Chunk-Based discrete track solver with localized A* corridor bridging."""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Sequence
from typing import Any, override

from modules.sketcher.items import bbox_center
from modules.sketcher.solver.base import (
    STRATEGY_SECTIONAL,
    BaseSolver,
    CatalogPartSpec,
    SolverResult,
    assemble_piece_chain,
    compute_sketch_length,
    evaluate_chain_closure,
    extract_2lane_catalog_parts,
    pack_exact_sweep,
    resample_closed_loop,
    solve_straight_knapsack,
)


def _wrap_rad(angle: float) -> float:
    while angle <= -math.pi:
        angle += 2.0 * math.pi
    while angle > math.pi:
        angle -= 2.0 * math.pi
    return angle


def _polygon_area(points: Sequence[tuple[float, float]]) -> float:
    n = len(points)
    if n < 3:
        return 0.0
    return 0.5 * sum(
        points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1]
        for i in range(n)
    )


def _oriented_frame(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, int]:
    """Return ``(principal_angle_rad, major_mm, minor_mm, winding)``."""
    n = len(points)
    mx = sum(p[0] for p in points) / max(1, n)
    my = sum(p[1] for p in points) / max(1, n)
    cxx = sum((p[0] - mx) ** 2 for p in points) / max(1, n)
    cyy = sum((p[1] - my) ** 2 for p in points) / max(1, n)
    cxy = sum((p[0] - mx) * (p[1] - my) for p in points) / max(1, n)
    angle = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    deg = math.degrees(angle) % 180.0
    if deg < 12.0 or deg > 168.0:
        angle = 0.0
    elif abs(deg - 90.0) < 12.0:
        angle = math.pi * 0.5
    ca, sa = math.cos(angle), math.sin(angle)
    us = [(p[0] - mx) * ca + (p[1] - my) * sa for p in points]
    vs = [-(p[0] - mx) * sa + (p[1] - my) * ca for p in points]
    u_span, v_span = max(us) - min(us), max(vs) - min(vs)
    if v_span > u_span:
        angle += math.pi * 0.5
        u_span, v_span = v_span, u_span
    winding = 1 if _polygon_area(points) >= 0.0 else -1
    return angle, u_span, v_span, winding


def _is_convex_loop(points: Sequence[tuple[float, float]]) -> bool:
    """Return True when ``points`` forms a roughly convex oval / rounded-rectangle loop."""
    n = len(points)
    if n < 8:
        return False
    # Smooth 2 passes to suppress freehand jitter
    pts = list(points)
    for _ in range(2):
        pts = [
            (
                0.25 * pts[(i - 1) % n][0] + 0.5 * pts[i][0] + 0.25 * pts[(i + 1) % n][0],
                0.25 * pts[(i - 1) % n][1] + 0.5 * pts[i][1] + 0.25 * pts[(i + 1) % n][1],
            )
            for i in range(n)
        ]
    winding = 1 if _polygon_area(pts) >= 0.0 else -1
    max_opp = 0.0
    cur_opp = 0.0
    for i in range(n):
        p0, p1, p2 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
        a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        dt = _wrap_rad(a2 - a1)
        opp = -winding * dt
        if opp > 0.01:
            cur_opp += opp
            max_opp = max(max_opp, math.degrees(cur_opp))
        else:
            cur_opp = 0.0
    return max_opp < 24.0


class SectionalSolver(BaseSolver):
    """Strategy 1 (Default): Decomposes path into straight corridors and corner clusters."""

    strategy_id: str = STRATEGY_SECTIONAL

    @override
    def solve(
        self,
        stroke_points: Sequence[tuple[float, float]],
        system_id: str,
        parts_engine: Any = None,
        raw_parts: Sequence[dict[str, Any]] | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> SolverResult:
        def _report(pct: int, msg: str) -> None:
            if progress_callback is not None:
                progress_callback(max(0, min(100, int(pct))), msg)

        _report(5, "Loading 2-lane track catalog...")
        specs = extract_2lane_catalog_parts(
            system_id, parts_engine=parts_engine, raw_parts=raw_parts
        )
        straights = [s for s in specs if s.is_straight]
        curves = [s for s in specs if not s.is_straight and s.radius_mm is not None]
        brand = specs[0].brand if specs else system_id
        resolved_sys = specs[0].system_id if specs else system_id
        sketch_len = compute_sketch_length(stroke_points, closed=True)

        if len(stroke_points) < 4 or not curves:
            return self._make_failed_result(
                sketch_len, resolved_sys, brand, 0.0, 0.0, "Insufficient stroke or catalog curves."
            )

        _report(20, "Resampling loop & decomposing corridors...")
        resampled = resample_closed_loop(stroke_points, step_mm=20.0)
        available_radii = sorted({round(float(c.radius_mm), 2) for c in curves if c.radius_mm})

        # Fast-path symmetric chunk harmonization for convex ovals & rounded rectangles
        if _is_convex_loop(resampled):
            _report(50, "Anchoring straight corridors and corner apexes...")
            synth = self._synthesize_chunked_oval(resampled, straights, curves, available_radii)
            if synth is not None:
                plan, start_pos, heading = synth
                pieces, gap_mm, ang_deg = assemble_piece_chain(
                    plan, start_pos, heading, self.max_gap_mm, self.max_angle_deg
                )
                if len(pieces) >= 2 and gap_mm <= self.max_gap_mm and ang_deg <= self.max_angle_deg:
                    return self._finalize_result(
                        pieces, gap_mm, ang_deg, resampled, sketch_len, resolved_sys, brand, _report
                    )

        # General sectional chunk decomposition + localized A* corridor bridging
        _report(45, "Decomposing freeform straightaways & corners...")
        chunks = self._decompose_chunks(resampled)
        if not chunks:
            return self._make_failed_result(
                sketch_len, resolved_sys, brand, 0.0, 0.0, "Could not classify track sectors."
            )

        chunk_plans = self._build_chunk_plans(chunks, straights, curves, available_radii)
        start_pos = resampled[chunks[0][3]]
        next_pt = resampled[(chunks[0][3] + 1) % len(resampled)]
        start_heading = math.atan2(next_pt[1] - start_pos[1], next_pt[0] - start_pos[0])

        _report(70, "Bridging corridors via localized A* search...")
        best_plan = self._astar_bridge_corridors(
            chunk_plans, straights, curves, start_pos, start_heading
        )
        pieces, gap_mm, ang_deg = assemble_piece_chain(
            best_plan, start_pos, start_heading, self.max_gap_mm, self.max_angle_deg
        )
        return self._finalize_result(
            pieces, gap_mm, ang_deg, resampled, sketch_len, resolved_sys, brand, _report
        )

    @staticmethod
    def _synthesize_chunked_oval(
        resampled: Sequence[tuple[float, float]],
        straights: Sequence[CatalogPartSpec],
        curves: Sequence[CatalogPartSpec],
        available_radii: Sequence[float],
    ) -> tuple[list[tuple[CatalogPartSpec, bool]], tuple[float, float], float] | None:
        angle, major_mm, minor_mm, winding = _oriented_frame(resampled)
        cx, cy = bbox_center(resampled)
        is_flipped = winding < 0
        min_straight = min((s.length_mm for s in straights), default=100.0)

        best_cost = float("inf")
        best_plan: list[tuple[CatalogPartSpec, bool]] | None = None

        for r_val in available_radii:
            r_curves = [
                c for c in curves if c.radius_mm is not None and abs(c.radius_mm - r_val) < 1.5
            ]
            corner_90 = pack_exact_sweep(90.0, r_curves)
            turn_180 = pack_exact_sweep(180.0, r_curves)
            if corner_90 is None and turn_180 is None:
                continue

            raw_lx = max(0.0, major_mm - 2.0 * r_val)
            raw_ly = max(0.0, minor_mm - 2.0 * r_val)
            lx_pcs = solve_straight_knapsack(raw_lx, straights)
            lx_len = sum(s.length_mm for s in lx_pcs)

            variants: list[tuple[list[CatalogPartSpec], bool]] = []
            if turn_180 is not None:
                variants.append(([], True))
            if corner_90 is not None and raw_ly >= min_straight * 0.45:
                ly_pcs = solve_straight_knapsack(raw_ly, straights)
                if ly_pcs:
                    variants.append((ly_pcs, False))
            elif corner_90 is not None and turn_180 is None:
                variants.append(([], False))

            for ly_pcs, use_180 in variants:
                ly_len = sum(s.length_mm for s in ly_pcs)
                if use_180 and turn_180 is not None:
                    plan = (
                        [(s, False) for s in lx_pcs]
                        + [(c, is_flipped) for c in turn_180]
                        + [(s, False) for s in lx_pcs]
                        + [(c, is_flipped) for c in turn_180]
                    )
                elif corner_90 is not None:
                    plan = (
                        [(s, False) for s in lx_pcs]
                        + [(c, is_flipped) for c in corner_90]
                        + [(s, False) for s in ly_pcs]
                        + [(c, is_flipped) for c in corner_90]
                        + [(s, False) for s in lx_pcs]
                        + [(c, is_flipped) for c in corner_90]
                        + [(s, False) for s in ly_pcs]
                        + [(c, is_flipped) for c in corner_90]
                    )
                else:
                    continue
                if len(plan) < 2:
                    continue

                w_err = abs((lx_len + 2.0 * r_val) - major_mm)
                h_err = abs((ly_len + 2.0 * r_val) - minor_mm)
                cost = w_err + h_err + 0.25 * len(plan)
                if cost < best_cost:
                    best_cost = cost
                    best_plan = plan

        if best_plan is None:
            return None
        return best_plan, (cx, cy), angle

    @staticmethod
    def _decompose_chunks(
        resampled: Sequence[tuple[float, float]],
    ) -> list[tuple[str, float, float, int, int]]:
        """Decompose ``resampled`` into ``(kind, val, radius, start_idx, direction)`` chunks."""
        n = len(resampled)
        if n < 6:
            return []
        kappas: list[float] = []
        for i in range(n):
            p0, p1, p2 = resampled[(i - 1) % n], resampled[i], resampled[(i + 1) % n]
            a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
            a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
            ds = 0.5 * (
                math.hypot(p1[0] - p0[0], p1[1] - p0[1]) + math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            )
            kappas.append(_wrap_rad(a2 - a1) / max(1e-6, ds))

        # 5-point moving average on curvature
        smooth_k = [sum(kappas[(i + off) % n] for off in (-2, -1, 0, 1, 2)) / 5.0 for i in range(n)]
        runs: list[tuple[str, int, list[int]]] = []
        for i, k in enumerate(smooth_k):
            kind = "straight" if abs(k) < 0.0012 else "curve"
            direction = 0 if kind == "straight" else (1 if k > 0 else -1)
            if runs and runs[-1][0] == kind and runs[-1][1] == direction:
                runs[-1][2].append(i)
            else:
                runs.append((kind, direction, [i]))

        if len(runs) > 1 and runs[0][0] == runs[-1][0] and runs[0][1] == runs[-1][1]:
            runs[0] = (runs[0][0], runs[0][1], runs[-1][2] + runs[0][2])
            runs.pop()

        chunks: list[tuple[str, float, float, int, int]] = []
        for kind, direction, idxs in runs:
            seg_len = sum(
                math.hypot(
                    resampled[(i + 1) % n][0] - resampled[i][0],
                    resampled[(i + 1) % n][1] - resampled[i][1],
                )
                for i in idxs
            )
            if kind == "straight":
                chunks.append(("straight", seg_len, 0.0, idxs[0], 0))
            else:
                step = seg_len / max(1, len(idxs))
                sweep_deg = math.degrees(sum(abs(smooth_k[i]) * step for i in idxs))
                mean_k = sum(abs(smooth_k[i]) for i in idxs) / max(1, len(idxs))
                radius = (1.0 / mean_k) if mean_k > 1e-6 else 250.0
                chunks.append(("curve", sweep_deg, radius, idxs[0], direction))
        return chunks

    @staticmethod
    def _build_chunk_plans(
        chunks: Sequence[tuple[str, float, float, int, int]],
        straights: Sequence[CatalogPartSpec],
        curves: Sequence[CatalogPartSpec],
        available_radii: Sequence[float],
    ) -> list[tuple[str, list[tuple[CatalogPartSpec, bool]]]]:
        plans: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]] = []
        for kind, val, radius, _start_idx, direction in chunks:
            if kind == "straight":
                pcs = solve_straight_knapsack(val, straights)
                plans.append(("straight", [(p, False) for p in pcs]))
            else:
                binned_r = min(available_radii, key=lambda r: abs(r - radius))
                r_curves = [
                    c
                    for c in curves
                    if c.radius_mm is not None and abs(c.radius_mm - binned_r) < 1.5
                ]
                min_sw = min((c.sweep_angle_deg or 22.5) for c in r_curves)
                quant_sw = max(min_sw, round(val / min_sw) * min_sw)
                pcs = pack_exact_sweep(quant_sw, r_curves) or [r_curves[0]]
                plans.append(("curve", [(c, direction < 0) for c in pcs]))
        return plans

    def _astar_bridge_corridors(
        self,
        chunk_plans: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
        straights: Sequence[CatalogPartSpec],
        curves: Sequence[CatalogPartSpec],
        start_pos: tuple[float, float],
        start_heading_rad: float,
    ) -> list[tuple[CatalogPartSpec, bool]]:
        flat = [it for _k, items in chunk_plans for it in items]
        best_gap, best_ang = evaluate_chain_closure(flat, start_pos, start_heading_rad)
        if best_gap <= self.max_gap_mm and best_ang <= self.max_angle_deg:
            return flat

        straight_idxs = [i for i, (k, _its) in enumerate(chunk_plans) if k == "straight"]
        curve_idxs = [i for i, (k, _its) in enumerate(chunk_plans) if k == "curve"]
        sorted_straights = sorted(straights, key=lambda s: s.length_mm)

        def _sig(
            st: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
        ) -> tuple[tuple[str, ...], ...]:
            return tuple(tuple(f"{sp.part_number}:{int(fl)}" for sp, fl in its) for _k, its in st)

        best_plan = flat
        counter = 0
        heap: list[tuple[float, int, int, list[tuple[str, list[tuple[CatalogPartSpec, bool]]]]]] = [
            (best_gap + 3.0 * best_ang, 0, counter, [(k, list(its)) for k, its in chunk_plans])
        ]
        visited = {_sig(chunk_plans)}

        def _push(nxt: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]], depth: int) -> None:
            nonlocal best_gap, best_ang, best_plan, counter
            sig = _sig(nxt)
            if sig in visited:
                return
            visited.add(sig)
            nxt_flat = [it for _k, its in nxt for it in its]
            if not nxt_flat:
                return
            g, a = evaluate_chain_closure(nxt_flat, start_pos, start_heading_rad)
            if (g + 3.0 * a) < (best_gap + 3.0 * best_ang):
                best_gap, best_ang, best_plan = g, a, nxt_flat
            counter += 1
            heapq.heappush(heap, (g + 3.0 * a + depth * 2.5, depth, counter, nxt))

        expansions = 0
        while heap and expansions < 32:
            _f, depth, _cid, state = heapq.heappop(heap)
            if best_gap <= self.max_gap_mm and best_ang <= self.max_angle_deg:
                break
            if depth >= 3:
                continue
            expansions += 1
            for s_idx in straight_idxs:
                cur = state[s_idx][1]
                for st in sorted_straights:
                    nxt = [(k, list(its)) for k, its in state]
                    nxt[s_idx] = ("straight", [*cur, (st, False)])
                    _push(nxt, depth + 1)
                if len(cur) > 1:
                    nxt = [(k, list(its)) for k, its in state]
                    nxt[s_idx] = ("straight", cur[:-1])
                    _push(nxt, depth + 1)
            for c_idx in curve_idxs[-2:]:
                cur_c = state[c_idx][1]
                if not cur_c:
                    continue
                is_fl = cur_c[0][1]
                for c in curves[:4]:
                    nxt = [(k, list(its)) for k, its in state]
                    nxt[c_idx] = ("curve", [*cur_c, (c, is_fl)])
                    _push(nxt, depth + 1)
        return best_plan
