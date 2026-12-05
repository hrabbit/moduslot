"""Non-destructive de-jitter and tight-feature-preserving pre-processor for Sketcher solvers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from modules.sketcher.config import SketcherSolverConfig

_MICRO_STEP_MM = 5.0


@dataclass(frozen=True)
class SystemMetrics:
    """Catalog geometry scale parameters driving scale-aware de-jitter tolerances."""

    roadbed_width_mm: float = 156.0
    min_curve_radius_mm: float = 136.0
    min_curve_sweep_deg: float = 22.5


def extract_system_metrics(specs: Sequence[Any]) -> SystemMetrics:
    """Derive ``(roadbed_width_mm, min_curve_radius_mm, min_curve_sweep_deg)`` from catalog."""
    widths = [float(s.width_mm) for s in specs if getattr(s, "width_mm", 0.0) > 1.0]
    radii = [
        float(s.radius_mm)
        for s in specs
        if not getattr(s, "is_straight", True)
        and getattr(s, "radius_mm", None) is not None
        and float(s.radius_mm) > 1.0
    ]
    sweeps = [
        abs(float(s.sweep_angle_deg))
        for s in specs
        if not getattr(s, "is_straight", True)
        and getattr(s, "sweep_angle_deg", None) is not None
        and abs(float(s.sweep_angle_deg)) > 1.0
    ]
    return SystemMetrics(
        roadbed_width_mm=min(widths) if widths else 156.0,
        min_curve_radius_mm=min(radii) if radii else 136.0,
        min_curve_sweep_deg=min(sweeps) if sweeps else 22.5,
    )


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _point_to_segment_dist(
    p: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-12:
        return _dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq))
    proj_x = a[0] + t * dx
    proj_y = a[1] + t * dy
    return math.hypot(p[0] - proj_x, p[1] - proj_y)


def _signed_turn_deg(
    p_prev: tuple[float, float],
    p_curr: tuple[float, float],
    p_next: tuple[float, float],
) -> float:
    ax = p_curr[0] - p_prev[0]
    ay = p_curr[1] - p_prev[1]
    bx = p_next[0] - p_curr[0]
    by = p_next[1] - p_curr[1]
    if math.hypot(ax, ay) <= 1e-9 or math.hypot(bx, by) <= 1e-9:
        return 0.0
    cross = ax * by - ay * bx
    dot = ax * bx + ay * by
    return math.degrees(math.atan2(cross, dot))


def _filter_micro_steps(
    points: Sequence[tuple[float, float]],
    min_step_mm: float = _MICRO_STEP_MM,
    *,
    closed: bool = True,
) -> list[tuple[float, float]]:
    if not points:
        return []
    out: list[tuple[float, float]] = [(float(points[0][0]), float(points[0][1]))]
    for pt in points[1:]:
        cand = (float(pt[0]), float(pt[1]))
        if _dist(out[-1], cand) >= min_step_mm:
            out.append(cand)
    if closed and len(out) > 2 and _dist(out[-1], out[0]) < min_step_mm:
        out.pop()
    return out


def _uniform_resample(
    points: Sequence[tuple[float, float]],
    step_mm: float,
    *,
    closed: bool = True,
) -> list[tuple[float, float]]:
    n = len(points)
    if n < 3:
        return list(points)

    segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    count = n if closed else n - 1
    total_len = 0.0
    for i in range(count):
        a = points[i]
        b = points[(i + 1) % n]
        seg_len = _dist(a, b)
        if seg_len > 1e-9:
            segs.append((a, b, seg_len))
            total_len += seg_len

    if total_len <= step_mm:
        return list(points)

    num_samples = max(4, int(round(total_len / step_mm)))
    actual_step = total_len / num_samples if closed else total_len / max(1, num_samples - 1)
    sample_count = num_samples if closed else num_samples

    resampled: list[tuple[float, float]] = []
    seg_idx = 0
    accum = 0.0
    for k in range(sample_count):
        target = min(k * actual_step, total_len)
        while seg_idx + 1 < len(segs) and accum + segs[seg_idx][2] < target:
            accum += segs[seg_idx][2]
            seg_idx += 1
        a, b, seg_len = segs[seg_idx]
        t = max(0.0, min(1.0, (target - accum) / seg_len))
        resampled.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return resampled


def _compute_base_tolerance(metrics: SystemMetrics, config: SketcherSolverConfig) -> float:
    """Compute scale-aware RDP tolerance clamped by smallest catalog curve sagitta."""
    width_tol = config.preprocess_rdp_scale_factor * max(10.0, metrics.roadbed_width_mm)
    half_theta = math.radians(max(1.0, metrics.min_curve_sweep_deg)) * 0.5
    sagitta = max(1.0, metrics.min_curve_radius_mm * (1.0 - math.cos(half_theta)))
    sagitta_tol = config.preprocess_sagitta_clamp_factor * sagitta
    return max(0.5, min(width_tol, sagitta_tol))


def _sliding_window_turns(
    points: Sequence[tuple[float, float]],
    half_window: int,
    *,
    closed: bool = True,
) -> list[float]:
    """Compute signed net heading change (deg) on a tremor-smoothed copy of ``points``."""
    n = len(points)
    if n < 3:
        return [0.0] * n
    # 2-pass Laplacian smoothing solely for curvature estimation (never mutates points)
    smooth = list(points)
    for _ in range(2):
        nxt = list(smooth)
        for i in range(n):
            if not closed and (i == 0 or i == n - 1):
                continue
            p_prev = smooth[(i - 1) % n]
            p_curr = smooth[i]
            p_next = smooth[(i + 1) % n]
            nxt[i] = (
                0.25 * p_prev[0] + 0.5 * p_curr[0] + 0.25 * p_next[0],
                0.25 * p_prev[1] + 0.5 * p_curr[1] + 0.25 * p_next[1],
            )
        smooth = nxt

    window_turns: list[float] = [0.0] * n
    w = max(2, half_window)
    for i in range(n):
        if closed:
            a0 = smooth[(i - w) % n]
            a1 = smooth[(i - 1) % n]
            b0 = smooth[(i + 1) % n]
            b1 = smooth[(i + w) % n]
        else:
            li0 = max(0, i - w)
            li1 = max(0, i - 1)
            ri0 = min(n - 1, i + 1)
            ri1 = min(n - 1, i + w)
            if li0 == li1 or ri0 == ri1:
                window_turns[i] = 0.0
                continue
            a0, a1 = smooth[li0], smooth[li1]
            b0, b1 = smooth[ri0], smooth[ri1]
        ax, ay = a1[0] - a0[0], a1[1] - a0[1]
        bx, by = b1[0] - b0[0], b1[1] - b0[1]
        if math.hypot(ax, ay) <= 1e-9 or math.hypot(bx, by) <= 1e-9:
            window_turns[i] = 0.0
            continue
        cross = ax * by - ay * bx
        dot = ax * bx + ay * by
        window_turns[i] = math.degrees(math.atan2(cross, dot))
    return window_turns


def _detect_chicane_inflections(
    points: Sequence[tuple[float, float]],
    window_turns: Sequence[float],
    min_lobe_deg: float,
    min_lateral_mm: float,
    half_window: int,
    *,
    closed: bool = True,
) -> set[int]:
    """Pin inflection midpoints between opposing-sign turn lobes exceeding ``min_lobe_deg``."""
    n = len(window_turns)
    if n < 5:
        return set()

    pinned: set[int] = set()
    search_span = max(2, half_window * 2)
    end_idx = n if closed else n - 1
    for i in range(end_idx):
        a = window_turns[i]
        b = window_turns[(i + 1) % n]
        # Zero-crossing or sign flip between adjacent windows
        if a * b < 0.0 or (a == 0.0 and abs(b) > 1e-6):
            left_peak = 0.0
            right_peak = 0.0
            left_idx = i
            right_idx = (i + 1) % n
            for k in range(1, search_span + 1):
                li = (i - k) % n if closed else max(0, i - k)
                ri = (i + 1 + k) % n if closed else min(n - 1, i + 1 + k)
                if abs(window_turns[li]) > abs(left_peak):
                    left_peak = window_turns[li]
                    left_idx = li
                if abs(window_turns[ri]) > abs(right_peak):
                    right_peak = window_turns[ri]
                    right_idx = ri
            if (
                left_peak * right_peak < 0.0
                and abs(left_peak) >= min_lobe_deg
                and abs(right_peak) >= min_lobe_deg
            ):
                # Reject high-frequency hand tremor whose lateral amplitude stays within eps_base
                p_left = points[left_idx]
                p_right = points[right_idx]
                lateral_dev = max(
                    _point_to_segment_dist(points[i], p_left, p_right),
                    _point_to_segment_dist(
                        points[(i - half_window) % n if closed else max(0, i - half_window)],
                        p_left,
                        p_right,
                    ),
                    _point_to_segment_dist(
                        points[(i + half_window) % n if closed else min(n - 1, i + half_window)],
                        p_left,
                        p_right,
                    ),
                )
                if lateral_dev > min_lateral_mm:
                    pinned.add(i)
    return pinned


def _effective_tolerance(
    max_window_turn_deg: float,
    eps_base: float,
    config: SketcherSolverConfig,
) -> float:
    low = config.preprocess_corner_low_deg
    high = max(low, config.preprocess_corner_high_deg)
    corner_eps = eps_base * config.preprocess_corner_tol_mult
    if max_window_turn_deg <= low:
        return eps_base
    if max_window_turn_deg >= high:
        return corner_eps
    frac = (max_window_turn_deg - low) / max(1e-6, high - low)
    return eps_base + frac * (corner_eps - eps_base)


def _rdp_curvature_gated(
    points: Sequence[tuple[float, float]],
    window_turns: Sequence[float],
    start: int,
    end: int,
    eps_base: float,
    config: SketcherSolverConfig,
) -> list[int]:
    if end <= start + 1:
        return [start, end]

    max_dist = -1.0
    split_idx = -1
    a = points[start]
    b = points[end]
    for i in range(start + 1, end):
        d = _point_to_segment_dist(points[i], a, b)
        if d > max_dist:
            max_dist = d
            split_idx = i

    if split_idx == -1:
        return [start, end]

    tol = _effective_tolerance(abs(window_turns[split_idx]), eps_base, config)
    if max_dist > tol:
        left = _rdp_curvature_gated(points, window_turns, start, split_idx, eps_base, config)
        right = _rdp_curvature_gated(points, window_turns, split_idx, end, eps_base, config)
        return left[:-1] + right
    return [start, end]


def _merge_collinear(
    points: list[tuple[float, float]],
    pinned_coords: set[tuple[float, float]],
    merge_deg: float,
    *,
    closed: bool = True,
) -> list[tuple[float, float]]:
    if len(points) < 4:
        return points
    pts = list(points)
    changed = True
    while changed and len(pts) >= 4:
        changed = False
        n = len(pts)
        next_pts: list[tuple[float, float]] = []
        for i in range(n):
            if not closed and (i == 0 or i == n - 1):
                next_pts.append(pts[i])
                continue
            if pts[i] in pinned_coords:
                next_pts.append(pts[i])
                continue
            prev_pt = next_pts[-1] if next_pts else pts[(i - 1) % n]
            next_pt = pts[(i + 1) % n]
            turn = abs(_signed_turn_deg(prev_pt, pts[i], next_pt))
            if turn < merge_deg:
                changed = True
                continue
            next_pts.append(pts[i])
        if len(next_pts) >= 3:
            pts = next_pts
        else:
            break
    return pts


class SketcherPreprocessor:
    """Non-destructive de-jitter and feature-preserving pre-processor for Sketcher solvers."""

    @staticmethod
    def compute_base_tolerance(
        system_metrics: SystemMetrics,
        config: SketcherSolverConfig | None = None,
    ) -> float:
        """Return scale-aware base RDP tolerance (mm) clamped by catalog curve sagitta."""
        cfg = config if config is not None else SketcherSolverConfig()
        return _compute_base_tolerance(system_metrics, cfg)

    @staticmethod
    def process(
        points: Sequence[tuple[float, float]],
        system_metrics: SystemMetrics | None = None,
        config: SketcherSolverConfig | None = None,
        *,
        closed: bool = True,
    ) -> list[tuple[float, float]]:
        """Return a de-jittered copy of ``points`` without mutating the input sequence."""
        if len(points) < 4:
            return [(float(p[0]), float(p[1])) for p in points]

        metrics = system_metrics if system_metrics is not None else SystemMetrics()
        cfg = config if config is not None else SketcherSolverConfig()

        # 1. Micro-step filter + uniform periodic resampling
        filtered = _filter_micro_steps(points, _MICRO_STEP_MM, closed=closed)
        if len(filtered) < 4:
            return filtered

        step_mm = max(_MICRO_STEP_MM, metrics.roadbed_width_mm * cfg.preprocess_resample_factor)
        resampled = _uniform_resample(filtered, step_mm, closed=closed)
        if len(resampled) < 4:
            return resampled

        # 2. Scale-aware RDP tolerance with sagitta clamp
        eps_base = _compute_base_tolerance(metrics, cfg)

        # 3. Sliding-window signed turn angle (~1.5 * W) + chicane inflection pinning
        half_window = max(1, int(round(0.75 * metrics.roadbed_width_mm / step_mm)))
        window_turns = _sliding_window_turns(resampled, half_window, closed=closed)
        pinned = _detect_chicane_inflections(
            resampled,
            window_turns,
            cfg.preprocess_chicane_inflection_deg,
            eps_base,
            half_window,
            closed=closed,
        )

        # Anchor indices: always include endpoints (or 0 + farthest point for closed loop)
        n = len(resampled)
        anchors = set(pinned)
        anchors.add(0)
        if closed:
            far_idx = max(range(1, n), key=lambda idx: _dist(resampled[0], resampled[idx]))
            anchors.add(far_idx)
        else:
            anchors.add(n - 1)
        sorted_anchors = sorted(anchors)

        kept_indices: list[int] = []
        if closed:
            # Simplify each interval between consecutive anchors around the loop
            for a_pos, start_idx in enumerate(sorted_anchors):
                end_idx = sorted_anchors[(a_pos + 1) % len(sorted_anchors)]
                if end_idx > start_idx:
                    sub_pts = resampled[start_idx : end_idx + 1]
                    sub_turns = window_turns[start_idx : end_idx + 1]
                    local_idx = _rdp_curvature_gated(
                        sub_pts, sub_turns, 0, len(sub_pts) - 1, eps_base, cfg
                    )
                    for li in local_idx[:-1]:
                        kept_indices.append(start_idx + li)
                else:
                    # Wrap-around segment from last anchor back to first anchor (0)
                    sub_pts = list(resampled[start_idx:]) + list(resampled[: end_idx + 1])
                    sub_turns = list(window_turns[start_idx:]) + list(window_turns[: end_idx + 1])
                    local_idx = _rdp_curvature_gated(
                        sub_pts, sub_turns, 0, len(sub_pts) - 1, eps_base, cfg
                    )
                    for li in local_idx[:-1]:
                        kept_indices.append((start_idx + li) % n)
        else:
            for a_pos in range(len(sorted_anchors) - 1):
                start_idx = sorted_anchors[a_pos]
                end_idx = sorted_anchors[a_pos + 1]
                sub_pts = resampled[start_idx : end_idx + 1]
                sub_turns = window_turns[start_idx : end_idx + 1]
                local_idx = _rdp_curvature_gated(
                    sub_pts, sub_turns, 0, len(sub_pts) - 1, eps_base, cfg
                )
                for li in local_idx[:-1]:
                    kept_indices.append(start_idx + li)
            kept_indices.append(sorted_anchors[-1])

        simplified = [resampled[idx] for idx in kept_indices]
        protected_coords = {resampled[idx] for idx in pinned} | {
            resampled[idx]
            for idx in kept_indices
            if abs(window_turns[idx]) >= cfg.preprocess_corner_low_deg
        }

        # 4. Collinear segment merging (preserving pinned chicane & curved corner vertices)
        merged = _merge_collinear(
            simplified,
            protected_coords,
            cfg.preprocess_collinear_merge_deg,
            closed=closed,
        )
        return merged
