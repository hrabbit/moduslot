"""Continuous Chain discrete track solver using forward beam search with net-turn invariant."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any, override

from modules.sketcher.solver.base import (
    STRATEGY_CONTINUOUS,
    BaseSolver,
    CatalogPartSpec,
    SolverResult,
    assemble_piece_chain,
    compute_angular_quantum,
    compute_sketch_length,
    evaluate_chain_closure,
    extract_2lane_catalog_parts,
    pack_exact_sweep,
    resample_closed_loop,
)
from modules.track_designer.models import (
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)


def _advance_pose(
    spec: CatalogPartSpec,
    is_flipped: bool,
    cur_pos: tuple[float, float],
    cur_normal: tuple[float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Advance ``(cur_pos, cur_normal)`` across one mated ``(spec, is_flipped)`` piece."""
    (tx, ty), rot_deg = compute_mated_transform(
        spec.entry_pos,
        spec.entry_normal,
        cur_pos,
        cur_normal,
        is_flipped=is_flipped,
    )
    nxt_pos = transform_local_point(
        spec.exit_pos[0], spec.exit_pos[1], tx, ty, rot_deg, is_flipped=is_flipped
    )
    nxt_normal = transform_local_normal(
        spec.exit_normal[0], spec.exit_normal[1], rot_deg, is_flipped=is_flipped
    )
    return nxt_pos, nxt_normal


def _signed_area(points: Sequence[tuple[float, float]]) -> float:
    n = len(points)
    if n < 3:
        return 0.0
    return 0.5 * sum(
        points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1]
        for i in range(n)
    )


def _piece_signed_turn(spec: CatalogPartSpec, is_flipped: bool) -> float:
    if spec.is_straight or spec.sweep_angle_deg is None:
        return 0.0
    return -float(spec.sweep_angle_deg) if is_flipped else float(spec.sweep_angle_deg)


class ContinuousChainSolver(BaseSolver):
    """Strategy 2: Starts at longest straightaway and steps forward via beam search."""

    strategy_id: str = STRATEGY_CONTINUOUS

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
        self.angular_quantum = compute_angular_quantum(curves)
        brand = specs[0].brand if specs else system_id
        resolved_sys = specs[0].system_id if specs else system_id
        sketch_len = compute_sketch_length(stroke_points, closed=True)

        if len(stroke_points) < 4 or not curves:
            return self._make_failed_result(
                sketch_len, resolved_sys, brand, 0.0, 0.0, "Insufficient stroke or catalog curves."
            )

        _report(20, "Pre-processing spline & locating longest straightaway...")
        cleaned = self.preprocess_stroke(stroke_points, specs)
        resampled = resample_closed_loop(cleaned, step_mm=20.0)
        target_turn_deg = 360.0 if _signed_area(resampled) >= 0.0 else -360.0
        anchor_idx = self._find_longest_straight_start(resampled)
        ordered = resampled[anchor_idx:] + resampled[:anchor_idx]

        start_pos = ordered[0]
        start_heading = math.atan2(ordered[1][1] - ordered[0][1], ordered[1][0] - ordered[0][0])
        if self.angular_quantum >= 45.0:
            # Quantize starting heading to nearest 45-deg compass axis for 45-deg systems
            q_rad = math.radians(self.angular_quantum)
            start_heading = round(start_heading / q_rad) * q_rad
        start_normal = (math.cos(start_heading), math.sin(start_heading))

        candidates: list[tuple[CatalogPartSpec, bool]] = [(s, False) for s in straights]
        for c in curves:
            candidates.append((c, False))
            candidates.append((c, True))

        _report(35, "Running forward beam search with net-turn invariant...")
        m = len(ordered)
        spline_tangents: list[tuple[float, float]] = []
        for i in range(m):
            p_prev = ordered[(i - 1) % m]
            p_next = ordered[(i + 1) % m]
            tx, ty = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
            tlen = math.hypot(tx, ty)
            spline_tangents.append((tx / tlen, ty / tlen) if tlen > 1e-6 else (1.0, 0.0))

        # Beam state: (score, total_len, net_turn_deg, cur_pos, cur_normal, plan)
        beam: list[
            tuple[
                float,
                float,
                float,
                tuple[float, float],
                tuple[float, float],
                list[tuple[CatalogPartSpec, bool]],
            ]
        ] = [(0.0, 0.0, 0.0, start_pos, start_normal, [])]

        best_closed_plan: list[tuple[CatalogPartSpec, bool]] | None = None
        best_closed_cost = float("inf")
        near_miss_plans: list[tuple[float, float, list[tuple[CatalogPartSpec, bool]]]] = []

        min_piece_len = max(60.0, min(s.length_mm for s in specs))
        max_steps = max(8, min(36, int(sketch_len / min_piece_len) + 4))
        beam_width = 20 if self.angular_quantum >= 45.0 else 16

        for step in range(max_steps):
            pct = 35 + int(45 * (step + 1) / max_steps)
            if step % 3 == 0:
                _report(pct, f"Continuous beam step {step + 1}/{max_steps}...")

            next_beam: list[
                tuple[
                    float,
                    float,
                    float,
                    tuple[float, float],
                    tuple[float, float],
                    list[tuple[CatalogPartSpec, bool]],
                ]
            ] = []

            for _score, acc_len, cur_turn, cur_pos, cur_normal, plan in beam:
                for spec, is_flipped in candidates:
                    nxt_pos, nxt_normal = _advance_pose(spec, is_flipped, cur_pos, cur_normal)
                    nxt_len = acc_len + spec.length_mm
                    if nxt_len > sketch_len * 1.25:
                        continue

                    nxt_turn = cur_turn + _piece_signed_turn(spec, is_flipped)
                    # Prune over-rotated branches on planar loops
                    if abs(nxt_turn) > 450.0:
                        continue

                    best_idx = 0
                    dist_to_spline = float("inf")
                    for idx in range(0, m, 2):
                        d = math.hypot(nxt_pos[0] - ordered[idx][0], nxt_pos[1] - ordered[idx][1])
                        if d < dist_to_spline:
                            dist_to_spline = d
                            best_idx = idx
                    stx, sty = spline_tangents[best_idx]
                    dot = max(-1.0, min(1.0, nxt_normal[0] * stx + nxt_normal[1] * sty))
                    heading_err = math.acos(dot)
                    if heading_err > 1.2:
                        continue

                    nxt_plan = [*plan, (spec, is_flipped)]

                    if len(nxt_plan) >= 4 and nxt_len >= sketch_len * 0.65:
                        rem_turn = target_turn_deg - nxt_turn
                        if abs(rem_turn) <= self.max_angle_deg:
                            gap_mm, ang_deg = evaluate_chain_closure(
                                nxt_plan, start_pos, start_heading
                            )
                            if gap_mm <= self.max_gap_mm and ang_deg <= self.max_angle_deg:
                                total_cost = gap_mm + 2.0 * ang_deg + dist_to_spline
                                if total_cost < best_closed_cost:
                                    best_closed_cost = total_cost
                                    best_closed_plan = nxt_plan
                            elif gap_mm <= 220.0:
                                near_miss_plans.append((gap_mm, 0.0, nxt_plan))
                        elif abs(rem_turn) <= 90.0 + 0.5:
                            # Allocate missing terminal turn(s) so net turn == +/-360 deg
                            completed = self._try_terminal_turn_completion(
                                nxt_plan,
                                rem_turn,
                                curves,
                                straights,
                                start_pos,
                                start_heading,
                            )
                            if completed is not None:
                                comp_plan, comp_gap, comp_ang = completed
                                if comp_gap <= self.max_gap_mm and comp_ang <= self.max_angle_deg:
                                    total_cost = comp_gap + 2.0 * comp_ang + dist_to_spline
                                    if total_cost < best_closed_cost:
                                        best_closed_cost = total_cost
                                        best_closed_plan = comp_plan
                                elif comp_gap <= 220.0:
                                    near_miss_plans.append((comp_gap, comp_ang, comp_plan))

                    step_score = dist_to_spline + 75.0 * heading_err
                    next_beam.append((step_score, nxt_len, nxt_turn, nxt_pos, nxt_normal, nxt_plan))

            if not next_beam:
                break
            next_beam.sort(key=lambda item: item[0])
            pruned: list[
                tuple[
                    float,
                    float,
                    float,
                    tuple[float, float],
                    tuple[float, float],
                    list[tuple[CatalogPartSpec, bool]],
                ]
            ] = []
            seen_poses: set[tuple[int, int, int]] = set()
            for item in next_beam:
                px, py = item[3]
                nx, ny = item[4]
                key = (
                    round(px / 25.0),
                    round(py / 25.0),
                    round(math.degrees(math.atan2(ny, nx)) / 15.0),
                )
                if key not in seen_poses:
                    seen_poses.add(key)
                    pruned.append(item)
                    if len(pruned) >= beam_width:
                        break
            beam = pruned
            if best_closed_plan is not None and best_closed_cost < 12.0:
                break

        # Backtracking radius substitution & straight adjustment on 0-deg near-miss plans
        if best_closed_plan is None and near_miss_plans:
            _report(85, "Refining corner radii & straights for exact 0° closure...")
            near_miss_plans.sort(key=lambda x: x[0])
            for _gap, _ang, seed_plan in near_miss_plans[:6]:
                refined = self._refine_with_radius_substitution(
                    seed_plan, straights, curves, start_pos, start_heading
                )
                if refined is not None:
                    best_closed_plan = refined
                    break

        final_plan = best_closed_plan
        if final_plan is None:
            # Never emit a 45-deg near-miss as a closure; report best 0-deg attempt or empty
            fallback_plan = near_miss_plans[0][2] if near_miss_plans else []
            pieces, gap_mm, ang_deg = assemble_piece_chain(
                fallback_plan, start_pos, start_heading, self.max_gap_mm, self.max_angle_deg
            )
            return self._finalize_result(
                pieces, gap_mm, ang_deg, resampled, sketch_len, resolved_sys, brand, _report
            )

        pieces, gap_mm, ang_deg = assemble_piece_chain(
            final_plan, start_pos, start_heading, self.max_gap_mm, self.max_angle_deg
        )
        return self._finalize_result(
            pieces, gap_mm, ang_deg, resampled, sketch_len, resolved_sys, brand, _report
        )

    def _try_terminal_turn_completion(
        self,
        plan: list[tuple[CatalogPartSpec, bool]],
        rem_turn_deg: float,
        curves: Sequence[CatalogPartSpec],
        straights: Sequence[CatalogPartSpec],
        start_pos: tuple[float, float],
        start_heading_rad: float,
    ) -> tuple[list[tuple[CatalogPartSpec, bool]], float, float] | None:
        """Append missing terminal curve(s) (+ optional straight) to achieve exact 0° closure."""
        need_flip = rem_turn_deg < 0.0
        abs_turn = abs(rem_turn_deg)
        radii = sorted({round(float(c.radius_mm), 2) for c in curves if c.radius_mm})

        best_plan: list[tuple[CatalogPartSpec, bool]] | None = None
        best_gap = float("inf")
        best_ang = 180.0

        for r_val in radii:
            r_curves = [
                c for c in curves if c.radius_mm is not None and abs(c.radius_mm - r_val) < 1.5
            ]
            turn_pcs = pack_exact_sweep(abs_turn, r_curves)
            if not turn_pcs:
                continue
            turn_items = [(c, need_flip) for c in turn_pcs]
            # Try curve completion alone, and with 1 trailing straight
            variants: list[list[tuple[CatalogPartSpec, bool]]] = [plan + turn_items]
            for st in straights:
                variants.append(plan + turn_items + [(st, False)])
            for cand in variants:
                g, a = evaluate_chain_closure(cand, start_pos, start_heading_rad)
                if a <= self.max_angle_deg and g < best_gap:
                    best_gap, best_ang, best_plan = g, a, cand

        if best_plan is None:
            return None
        return best_plan, best_gap, best_ang

    def _refine_with_radius_substitution(
        self,
        seed_plan: list[tuple[CatalogPartSpec, bool]],
        straights: Sequence[CatalogPartSpec],
        curves: Sequence[CatalogPartSpec],
        start_pos: tuple[float, float],
        start_heading_rad: float,
    ) -> list[tuple[CatalogPartSpec, bool]] | None:
        """Swap curve radii (preserving sweep & 0° net turn) and straights to close gap."""
        cur_plan = list(seed_plan)
        cur_gap, cur_ang = evaluate_chain_closure(cur_plan, start_pos, start_heading_rad)
        if cur_gap <= self.max_gap_mm and cur_ang <= self.max_angle_deg:
            return cur_plan

        curves_by_sweep: dict[float, list[CatalogPartSpec]] = {}
        seen_curve_geom: set[tuple[float, float]] = set()
        for c in curves:
            if c.sweep_angle_deg is not None:
                c_key = (round(c.radius_mm or 0.0, 1), round(c.sweep_angle_deg, 1))
                if c_key not in seen_curve_geom:
                    seen_curve_geom.add(c_key)
                    curves_by_sweep.setdefault(round(c.sweep_angle_deg, 1), []).append(c)

        unique_straights: list[CatalogPartSpec] = []
        seen_straight_len: set[float] = set()
        for st in straights:
            st_len = round(st.length_mm, 1)
            if st_len not in seen_straight_len:
                seen_straight_len.add(st_len)
                unique_straights.append(st)

        beam_plans: list[tuple[float, list[tuple[CatalogPartSpec, bool]]]] = [(cur_gap, cur_plan)]
        for _round in range(4):
            candidates_next: list[tuple[float, list[tuple[CatalogPartSpec, bool]]]] = list(
                beam_plans
            )
            for _g, plan_i in beam_plans:
                # 1. Curve radius substitution (preserves exact sweep & Δθ == 0.0°)
                for idx, (sp, fl) in enumerate(plan_i):
                    if sp.is_straight or sp.sweep_angle_deg is None:
                        continue
                    sp_rad = round(sp.radius_mm or 0.0, 1)
                    for alt in curves_by_sweep.get(round(sp.sweep_angle_deg, 1), []):
                        if round(alt.radius_mm or 0.0, 1) == sp_rad:
                            continue
                        cand = list(plan_i)
                        cand[idx] = (alt, fl)
                        g, a = evaluate_chain_closure(cand, start_pos, start_heading_rad)
                        if a <= self.max_angle_deg:
                            if g <= self.max_gap_mm:
                                return cand
                            candidates_next.append((g, cand))

                # 2. Straight swap / remove / insert (preserves exact Δθ == 0.0°)
                for idx, (sp, _fl) in enumerate(plan_i):
                    if not sp.is_straight:
                        continue
                    sp_len = round(sp.length_mm, 1)
                    for alt_st in unique_straights:
                        if round(alt_st.length_mm, 1) == sp_len:
                            continue
                        cand = list(plan_i)
                        cand[idx] = (alt_st, False)
                        g, a = evaluate_chain_closure(cand, start_pos, start_heading_rad)
                        if a <= self.max_angle_deg:
                            if g <= self.max_gap_mm:
                                return cand
                            candidates_next.append((g, cand))
                    cand_rm = plan_i[:idx] + plan_i[idx + 1 :]
                    if len(cand_rm) >= 4:
                        g, a = evaluate_chain_closure(cand_rm, start_pos, start_heading_rad)
                        if a <= self.max_angle_deg:
                            if g <= self.max_gap_mm:
                                return cand_rm
                            candidates_next.append((g, cand_rm))

            candidates_next.sort(key=lambda item: item[0])
            dedup: list[tuple[float, list[tuple[CatalogPartSpec, bool]]]] = []
            seen: set[tuple[tuple[bool, float, float, float, bool], ...]] = set()
            for g, pl in candidates_next:
                sig = tuple(
                    (
                        sp.is_straight,
                        round(sp.length_mm, 1),
                        round(sp.radius_mm or 0.0, 1),
                        round(sp.sweep_angle_deg or 0.0, 1),
                        fl,
                    )
                    for sp, fl in pl
                )
                if sig not in seen:
                    seen.add(sig)
                    dedup.append((g, pl))
                    if len(dedup) >= 4:
                        break
            if dedup and dedup[0][0] >= beam_plans[0][0] - 0.05 and len(dedup) == len(beam_plans):
                break
            beam_plans = dedup

        return None

    @staticmethod
    def _find_longest_straight_start(points: Sequence[tuple[float, float]]) -> int:
        """Return the vertex index starting the longest low-curvature run."""
        n = len(points)
        if n < 6:
            return 0
        best_start = 0
        best_run = 0
        cur_start = 0
        cur_run = 0
        for i in range(n):
            p0, p1, p2 = points[(i - 1) % n], points[i], points[(i + 1) % n]
            a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
            a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
            diff = abs(((a2 - a1 + math.pi) % (2.0 * math.pi)) - math.pi)
            if diff < 0.08:
                if cur_run == 0:
                    cur_start = i
                cur_run += 1
                if cur_run > best_run:
                    best_run = cur_run
                    best_start = cur_start
            else:
                cur_run = 0
        return best_start
