"""Continuous Chain discrete track solver using forward beam search along the spline."""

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
    compute_sketch_length,
    evaluate_chain_closure,
    extract_2lane_catalog_parts,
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
        brand = specs[0].brand if specs else system_id
        resolved_sys = specs[0].system_id if specs else system_id
        sketch_len = compute_sketch_length(stroke_points, closed=True)

        if len(stroke_points) < 4 or not curves:
            return self._make_failed_result(
                sketch_len, resolved_sys, brand, 0.0, 0.0, "Insufficient stroke or catalog curves."
            )

        _report(20, "Resampling spline & locating longest straightaway...")
        resampled = resample_closed_loop(stroke_points, step_mm=20.0)
        anchor_idx = self._find_longest_straight_start(resampled)
        ordered = resampled[anchor_idx:] + resampled[:anchor_idx]

        start_pos = ordered[0]
        start_heading = math.atan2(ordered[1][1] - ordered[0][1], ordered[1][0] - ordered[0][0])
        start_normal = (math.cos(start_heading), math.sin(start_heading))

        # Build compact candidate piece list (straights + CCW/CW curves)
        candidates: list[tuple[CatalogPartSpec, bool]] = [(s, False) for s in straights]
        for c in curves:
            candidates.append((c, False))
            candidates.append((c, True))

        _report(35, "Running forward beam search along spline...")
        # Precompute unit tangents along ordered spline for heading-aware lookahead
        m = len(ordered)
        spline_tangents: list[tuple[float, float]] = []
        for i in range(m):
            p_prev = ordered[(i - 1) % m]
            p_next = ordered[(i + 1) % m]
            tx, ty = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
            tlen = math.hypot(tx, ty)
            spline_tangents.append((tx / tlen, ty / tlen) if tlen > 1e-6 else (1.0, 0.0))

        # Beam state: (score, total_len, cur_pos, cur_normal, plan)
        beam: list[
            tuple[
                float,
                float,
                tuple[float, float],
                tuple[float, float],
                list[tuple[CatalogPartSpec, bool]],
            ]
        ] = [(0.0, 0.0, start_pos, start_normal, [])]

        best_closed_plan: list[tuple[CatalogPartSpec, bool]] | None = None
        best_closed_cost = float("inf")
        best_overall_plan: list[tuple[CatalogPartSpec, bool]] = []
        best_overall_gap = float("inf")

        min_piece_len = max(60.0, min(s.length_mm for s in specs))
        max_steps = max(8, min(36, int(sketch_len / min_piece_len) + 4))
        beam_width = 16

        for step in range(max_steps):
            pct = 35 + int(50 * (step + 1) / max_steps)
            if step % 3 == 0:
                _report(pct, f"Continuous beam step {step + 1}/{max_steps}...")

            next_beam: list[
                tuple[
                    float,
                    float,
                    tuple[float, float],
                    tuple[float, float],
                    list[tuple[CatalogPartSpec, bool]],
                ]
            ] = []

            for _score, acc_len, cur_pos, cur_normal, plan in beam:
                for spec, is_flipped in candidates:
                    nxt_pos, nxt_normal = _advance_pose(spec, is_flipped, cur_pos, cur_normal)
                    nxt_len = acc_len + spec.length_mm
                    if nxt_len > sketch_len * 1.25:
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
                    if heading_err > 1.1:
                        continue

                    nxt_plan = [*plan, (spec, is_flipped)]

                    if len(nxt_plan) >= 4 and nxt_len >= sketch_len * 0.65:
                        gap_mm, ang_deg = evaluate_chain_closure(nxt_plan, start_pos, start_heading)
                        if gap_mm < best_overall_gap:
                            best_overall_gap = gap_mm
                            best_overall_plan = nxt_plan
                        if gap_mm <= self.max_gap_mm and ang_deg <= self.max_angle_deg:
                            total_cost = gap_mm + 2.0 * ang_deg + dist_to_spline
                            if total_cost < best_closed_cost:
                                best_closed_cost = total_cost
                                best_closed_plan = nxt_plan

                    step_score = dist_to_spline + 80.0 * heading_err
                    next_beam.append((step_score, nxt_len, nxt_pos, nxt_normal, nxt_plan))

            if not next_beam:
                break
            next_beam.sort(key=lambda item: item[0])
            pruned: list[
                tuple[
                    float,
                    float,
                    tuple[float, float],
                    tuple[float, float],
                    list[tuple[CatalogPartSpec, bool]],
                ]
            ] = []
            seen_poses: set[tuple[int, int, int]] = set()
            for item in next_beam:
                px, py = item[2]
                nx, ny = item[3]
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
            if best_closed_plan is not None and best_closed_cost < 15.0:
                break

        final_plan = best_closed_plan if best_closed_plan is not None else best_overall_plan
        pieces, gap_mm, ang_deg = assemble_piece_chain(
            final_plan, start_pos, start_heading, self.max_gap_mm, self.max_angle_deg
        )
        return self._finalize_result(
            pieces, gap_mm, ang_deg, resampled, sketch_len, resolved_sys, brand, _report
        )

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
