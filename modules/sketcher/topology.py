"""Topological shape recognition, 1D straightaway knapsack, and symmetric loop snapping."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from modules.sketcher.geometry import bbox_center

TOPOLOGY_OVAL = "oval"
TOPOLOGY_DOGBONE = "dogbone"
TOPOLOGY_FIGURE_8 = "figure_8"
TOPOLOGY_FREEFORM = "freeform"

TOPOLOGY_LABELS: dict[str, str] = {
    TOPOLOGY_OVAL: "Oval Topology",
    TOPOLOGY_DOGBONE: "Dogbone Topology",
    TOPOLOGY_FIGURE_8: "Figure-8 Topology",
    TOPOLOGY_FREEFORM: "Freeform Circuit",
}


@dataclass(frozen=True)
class TopologyAnalysis:
    """Topological classification and oriented-frame metrics of a sketched loop."""

    topology_type: str
    topology_label: str
    total_turning_deg: float
    winding: int  # +1 CCW, -1 CW
    inflection_count: int
    convex_corners: int
    self_intersections: int
    solidity: float
    principal_angle_rad: float
    major_extent_mm: float
    minor_extent_mm: float
    centroid: tuple[float, float]


def _wrap_angle_rad(angle: float) -> float:
    while angle <= -math.pi:
        angle += 2.0 * math.pi
    while angle > math.pi:
        angle -= 2.0 * math.pi
    return angle


def _polygon_area(points: Sequence[tuple[float, float]]) -> float:
    """Return signed shoelace area of a closed 2D polygon."""
    n = len(points)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _convex_hull(points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Compute the 2D convex hull (Monotone Chain) of ``points``."""
    pts = sorted({(float(p[0]), float(p[1])) for p in points})
    if len(pts) <= 2:
        return pts

    def _cross(
        o: tuple[float, float],
        a: tuple[float, float],
        b: tuple[float, float],
    ) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0.0:
            lower.pop()
        lower.append(p)

    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0.0:
            upper.pop()
        upper.append(p)

    return lower[:-1] + upper[:-1]


def _resample_closed_ring(
    points: Sequence[tuple[float, float]],
    target_count: int = 64,
) -> list[tuple[float, float]]:
    """Resample a closed polygon into ``target_count`` evenly spaced vertices."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    n = len(pts)
    if n < 3:
        return pts
    ring = [*pts, pts[0]]
    cum = [0.0]
    for i in range(1, len(ring)):
        cum.append(cum[-1] + math.hypot(ring[i][0] - ring[i - 1][0], ring[i][1] - ring[i - 1][1]))
    total = cum[-1]
    if total <= 1e-6:
        return [pts[0]]

    out: list[tuple[float, float]] = []
    seg_idx = 0
    for i in range(target_count):
        target = (i / target_count) * total
        while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < target:
            seg_idx += 1
        span = cum[seg_idx + 1] - cum[seg_idx]
        frac = 0.0 if span <= 1e-9 else max(0.0, min(1.0, (target - cum[seg_idx]) / span))
        x = ring[seg_idx][0] + (ring[seg_idx + 1][0] - ring[seg_idx][0]) * frac
        y = ring[seg_idx][1] + (ring[seg_idx + 1][1] - ring[seg_idx][1]) * frac
        out.append((x, y))
    return out


def _smooth_closed_ring(
    points: Sequence[tuple[float, float]],
    iterations: int = 3,
) -> list[tuple[float, float]]:
    """Apply gentle Laplacian smoothing to suppress freehand tremor while preserving shape."""
    pts = list(points)
    n = len(pts)
    if n < 4:
        return pts
    for _ in range(iterations):
        nxt: list[tuple[float, float]] = []
        for i in range(n):
            px, py = pts[(i - 1) % n]
            cx, cy = pts[i]
            nx, ny = pts[(i + 1) % n]
            nxt.append((0.25 * px + 0.5 * cx + 0.25 * nx, 0.25 * py + 0.5 * cy + 0.25 * ny))
        pts = nxt
    return pts


def _count_self_intersections(
    points: Sequence[tuple[float, float]],
    merge_distance_mm: float = 60.0,
) -> int:
    """Count distinct self-intersection points along a closed polyline."""
    n = len(points)
    if n < 4:
        return 0
    found: list[tuple[float, float]] = []
    for i in range(n):
        a1 = points[i]
        a2 = points[(i + 1) % n]
        ax, ay = a2[0] - a1[0], a2[1] - a1[1]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            b1 = points[j]
            b2 = points[(j + 1) % n]
            bx, by = b2[0] - b1[0], b2[1] - b1[1]
            denom = ax * by - ay * bx
            if abs(denom) <= 1e-9:
                continue
            dx, dy = b1[0] - a1[0], b1[1] - a1[1]
            t = (dx * by - dy * bx) / denom
            u = (dx * ay - dy * ax) / denom
            if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
                ix = a1[0] + t * ax
                iy = a1[1] + t * ay
                if not any(math.hypot(ix - fx, iy - fy) < merge_distance_mm for fx, fy in found):
                    found.append((ix, iy))
    return len(found)


def _compute_oriented_frame(
    points: Sequence[tuple[float, float]],
) -> tuple[float, float, float]:
    """Compute principal axis angle (rad) and ``(major_extent_mm, minor_extent_mm)``."""
    n = len(points)
    if n < 2:
        return 0.0, 0.0, 0.0
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    cxx = sum((p[0] - mx) ** 2 for p in points) / n
    cyy = sum((p[1] - my) ** 2 for p in points) / n
    cxy = sum((p[0] - mx) * (p[1] - my) for p in points) / n

    angle = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
    # Snap near-horizontal or near-vertical ovals cleanly to axis alignment (+/- 12 deg)
    deg = math.degrees(angle) % 180.0
    if deg < 12.0 or deg > 168.0:
        angle = 0.0
    elif abs(deg - 90.0) < 12.0:
        angle = math.pi * 0.5

    ca, sa = math.cos(angle), math.sin(angle)
    us = [(p[0] - mx) * ca + (p[1] - my) * sa for p in points]
    vs = [-(p[0] - mx) * sa + (p[1] - my) * ca for p in points]
    u_span = max(us) - min(us)
    v_span = max(vs) - min(vs)
    if v_span > u_span:
        angle += math.pi * 0.5
        u_span, v_span = v_span, u_span
    return angle, u_span, v_span


def classify_topology(
    points: Sequence[tuple[float, float]],
    closed: bool = True,
) -> TopologyAnalysis:
    """Classify a sketched closed circuit into Oval, Dogbone, Figure-8, or Freeform topology."""
    centroid = bbox_center(points)
    if not closed or len(points) < 4:
        return TopologyAnalysis(
            topology_type=TOPOLOGY_FREEFORM,
            topology_label=TOPOLOGY_LABELS[TOPOLOGY_FREEFORM],
            total_turning_deg=0.0,
            winding=1,
            inflection_count=0,
            convex_corners=0,
            self_intersections=0,
            solidity=0.0,
            principal_angle_rad=0.0,
            major_extent_mm=0.0,
            minor_extent_mm=0.0,
            centroid=centroid,
        )

    ring = _resample_closed_ring(points, target_count=64)
    smooth = _smooth_closed_ring(ring, iterations=3)
    n = len(smooth)

    # Signed turning angles along the smoothed ring
    dthetas: list[float] = []
    for i in range(n):
        p_prev = smooth[(i - 1) % n]
        p_curr = smooth[i]
        p_next = smooth[(i + 1) % n]
        a1 = math.atan2(p_curr[1] - p_prev[1], p_curr[0] - p_prev[0])
        a2 = math.atan2(p_next[1] - p_curr[1], p_next[0] - p_curr[0])
        dthetas.append(_wrap_angle_rad(a2 - a1))

    total_turning_deg = math.degrees(sum(dthetas))
    winding = 1 if total_turning_deg >= 0.0 else -1

    # Self-intersection check on unsmoothed resampled ring
    self_intersections = _count_self_intersections(ring)

    # Convex hull solidity
    poly_area = abs(_polygon_area(ring))
    hull = _convex_hull(ring)
    hull_area = abs(_polygon_area(hull))
    solidity = (poly_area / hull_area) if hull_area > 1e-6 else 0.0

    # Detect sustained opposite-sign turning runs (concave inflections)
    inflection_count = 0
    max_concave_deg = 0.0
    in_concave = False
    cur_concave_rad = 0.0
    for dt in dthetas:
        opp = -winding * dt
        if opp > 0.01:
            cur_concave_rad += opp
            if not in_concave:
                in_concave = True
        else:
            if in_concave:
                conc_deg = math.degrees(cur_concave_rad)
                max_concave_deg = max(max_concave_deg, conc_deg)
                if conc_deg >= 20.0:
                    inflection_count += 1
                in_concave = False
                cur_concave_rad = 0.0
    if in_concave:
        conc_deg = math.degrees(cur_concave_rad)
        max_concave_deg = max(max_concave_deg, conc_deg)
        if conc_deg >= 20.0:
            inflection_count += 1

    # Count distinct convex corner clusters (sustained same-sign turning peaks)
    convex_corners = 0
    in_corner = False
    corner_turn_rad = 0.0
    for dt in dthetas:
        same = winding * dt
        if same > math.radians(6.5):
            corner_turn_rad += same
            in_corner = True
        else:
            if in_corner and math.degrees(corner_turn_rad) >= 35.0:
                convex_corners += 1
            in_corner = False
            corner_turn_rad = 0.0
    if in_corner and math.degrees(corner_turn_rad) >= 35.0:
        convex_corners += 1

    principal_angle, major_mm, minor_mm = _compute_oriented_frame(ring)

    # Classify topology
    if self_intersections >= 1 and abs(total_turning_deg) < 180.0:
        topo_type = TOPOLOGY_FIGURE_8
    elif (
        self_intersections == 0
        and abs(abs(total_turning_deg) - 360.0) <= 45.0
        and inflection_count == 0
        and max_concave_deg < 22.0
        and solidity >= 0.88
    ):
        topo_type = TOPOLOGY_OVAL
    elif (
        self_intersections == 0
        and abs(abs(total_turning_deg) - 360.0) <= 45.0
        and 1 <= inflection_count <= 2
        and solidity >= 0.65
    ):
        topo_type = TOPOLOGY_DOGBONE
    else:
        topo_type = TOPOLOGY_FREEFORM

    return TopologyAnalysis(
        topology_type=topo_type,
        topology_label=TOPOLOGY_LABELS[topo_type],
        total_turning_deg=total_turning_deg,
        winding=winding,
        inflection_count=inflection_count,
        convex_corners=convex_corners,
        self_intersections=self_intersections,
        solidity=solidity,
        principal_angle_rad=principal_angle,
        major_extent_mm=major_mm,
        minor_extent_mm=minor_mm,
        centroid=centroid,
    )


def solve_straight_knapsack(
    target_length_mm: float,
    straights: Sequence[Any],
    max_pieces: int = 16,
) -> list[Any]:
    """Solve 1D discrete knapsack to find straight pieces closest to ``target_length_mm``.

    Minimizes ``abs(sum(lengths) - target_length_mm) + 0.35 * piece_count``.
    Returns pieces sorted longest-first for clean symmetric visual layout.
    """
    if not straights or target_length_mm <= 5.0:
        return []

    # Deduplicate by length (prefer standard modular straights <= 450mm first)
    by_len: dict[float, Any] = {}
    for st in sorted(straights, key=lambda s: (1 if s.length_mm > 450.0 else 0, s.part_number)):
        key = round(float(st.length_mm), 2)
        if key not in by_len and key > 1.0:
            by_len[key] = st

    candidates = sorted(by_len.values(), key=lambda s: -float(s.length_mm))
    if not candidates:
        return []

    min_len = min(float(c.length_mm) for c in candidates)
    if target_length_mm < min_len * 0.45:
        return []

    best_score = float("inf")
    best_combo: list[Any] = []

    def _search(idx: int, current: list[Any], cur_sum: float) -> None:
        nonlocal best_score, best_combo
        err = abs(cur_sum - target_length_mm)
        score = err + 0.35 * len(current)
        if current and score < best_score:
            best_score = score
            best_combo = list(current)

        if idx >= len(candidates) or len(current) >= max_pieces:
            return
        if cur_sum >= target_length_mm + min_len * 0.5:
            return

        spec = candidates[idx]
        length = float(spec.length_mm)
        max_add = min(
            max_pieces - len(current),
            int((target_length_mm - cur_sum) / length) + 1,
        )
        max_add = max(0, max_add)
        for count in range(max_add, -1, -1):
            if count > 0:
                current.extend([spec] * count)
            _search(idx + 1, current, cur_sum + count * length)
            if count > 0:
                del current[-count:]

    _search(0, [], 0.0)
    return best_combo


def _pack_exact_sweep(
    target_sweep_deg: float,
    radius_curves: Sequence[Any],
) -> list[Any] | None:
    """Pack curve pieces of one radius to sum to ``target_sweep_deg`` exactly."""
    if not radius_curves:
        return None
    ordered = sorted(radius_curves, key=lambda c: -(float(c.sweep_angle_deg or 0.0)))
    chosen: list[Any] = []
    remaining = float(target_sweep_deg)
    for _ in range(32):
        if abs(remaining) <= 0.05:
            return chosen
        placed = False
        for spec in ordered:
            sw = float(spec.sweep_angle_deg or 0.0)
            if sw > 0.5 and sw <= remaining + 0.05:
                chosen.append(spec)
                remaining -= sw
                placed = True
                break
        if not placed:
            return None
    return chosen if abs(remaining) <= 0.05 else None


def _sample_oval_contour(
    cx: float,
    cy: float,
    angle_rad: float,
    lx: float,
    ly: float,
    radius: float,
) -> list[tuple[float, float]]:
    """Generate reference centerline points for a symmetric rounded-rectangle / stadium oval."""
    hlx = 0.5 * lx
    hly = 0.5 * ly
    local: list[tuple[float, float]] = []

    # 4 corners centered at (+/- hlx, +/- hly)
    corners = (
        (hlx, hly, 0.0, math.pi * 0.5),
        (-hlx, hly, math.pi * 0.5, math.pi),
        (-hlx, -hly, math.pi, math.pi * 1.5),
        (hlx, -hly, math.pi * 1.5, math.pi * 2.0),
    )
    for ccx, ccy, a0, a1 in corners:
        for k in range(9):
            a = a0 + (a1 - a0) * (k / 8.0)
            local.append((ccx + radius * math.cos(a), ccy + radius * math.sin(a)))

    ca, sa = math.cos(angle_rad), math.sin(angle_rad)
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in local]


def _mean_contour_distance(
    model_pts: Sequence[tuple[float, float]],
    sketch_pts: Sequence[tuple[float, float]],
) -> float:
    """Compute symmetric mean nearest-neighbor distance (mm) between two point clouds."""
    if not model_pts or not sketch_pts:
        return 0.0
    d1 = sum(
        min(math.hypot(mx - sx, my - sy) for sx, sy in sketch_pts) for mx, my in model_pts
    ) / len(model_pts)
    step = max(1, len(sketch_pts) // 36)
    sub_sketch = sketch_pts[::step]
    d2 = sum(
        min(math.hypot(sx - mx, sy - my) for mx, my in model_pts) for sx, sy in sub_sketch
    ) / len(sub_sketch)
    return 0.5 * (d1 + d2)


def synthesize_symmetric_oval(
    topology: TopologyAnalysis,
    sketch_points: Sequence[tuple[float, float]],
    straights: Sequence[Any],
    curves: Sequence[Any],
    available_radii: Sequence[float],
    max_width_mm: float | None = None,
    max_height_mm: float | None = None,
) -> tuple[list[tuple[Any, bool]], tuple[float, float], float] | None:
    """Synthesize a mathematically closed symmetric oval / rounded-rectangle piece plan.

    Because opposing sides use identical straightaway sequences and all corners use matched
    curve combinations, the resulting loop has mathematically exact closure
    (``gap_mm == 0.0``, ``angle_deflection_deg == 0.0``).
    """
    if not curves or not available_radii:
        return None

    target_w = topology.major_extent_mm
    target_h = topology.minor_extent_mm
    is_flipped = topology.winding < 0
    angle = topology.principal_angle_rad
    cx, cy = topology.centroid

    curves_by_radius: dict[float, list[Any]] = {}
    for c in curves:
        if c.radius_mm is not None:
            r_key = round(float(c.radius_mm), 2)
            curves_by_radius.setdefault(r_key, []).append(c)

    min_straight = min((float(s.length_mm) for s in straights), default=100.0)
    best_cost = float("inf")
    best_plan: list[tuple[Any, bool]] | None = None

    for r_val in available_radii:
        r_curves = [
            c for rk, clist in curves_by_radius.items() if abs(rk - r_val) < 1.5 for c in clist
        ]
        if not r_curves:
            continue

        corner_90 = _pack_exact_sweep(90.0, r_curves)
        turn_180 = _pack_exact_sweep(180.0, r_curves)
        if corner_90 is None and turn_180 is None:
            continue

        # Target straightaway lengths along major (X) and minor (Y) axes
        raw_lx = max(0.0, target_w - 2.0 * r_val)
        raw_ly = max(0.0, target_h - 2.0 * r_val)

        if max_width_mm is not None:
            raw_lx = min(raw_lx, max(0.0, max_width_mm - 2.0 * r_val))
        if max_height_mm is not None:
            raw_ly = min(raw_ly, max(0.0, max_height_mm - 2.0 * r_val))

        lx_pieces = solve_straight_knapsack(raw_lx, straights)
        lx_actual = sum(float(s.length_mm) for s in lx_pieces)

        # Candidate variants: (ly_pieces, use_180_ends)
        variants: list[tuple[list[Any], bool]] = []
        if turn_180 is not None:
            variants.append(([], True))
        if corner_90 is not None and raw_ly >= min_straight * 0.45:
            ly_pieces = solve_straight_knapsack(raw_ly, straights)
            if ly_pieces:
                variants.append((ly_pieces, False))
        elif corner_90 is not None and turn_180 is None:
            variants.append(([], False))

        for ly_pieces, use_180 in variants:
            ly_actual = sum(float(s.length_mm) for s in ly_pieces)
            actual_w = lx_actual + 2.0 * r_val
            actual_h = ly_actual + 2.0 * r_val

            if max_width_mm is not None and actual_w > max_width_mm + 1.0:
                continue
            if max_height_mm is not None and actual_h > max_height_mm + 1.0:
                continue

            if use_180 and turn_180 is not None:
                plan = (
                    [(s, False) for s in lx_pieces]
                    + [(c, is_flipped) for c in turn_180]
                    + [(s, False) for s in lx_pieces]
                    + [(c, is_flipped) for c in turn_180]
                )
            elif corner_90 is not None:
                plan = (
                    [(s, False) for s in lx_pieces]
                    + [(c, is_flipped) for c in corner_90]
                    + [(s, False) for s in ly_pieces]
                    + [(c, is_flipped) for c in corner_90]
                    + [(s, False) for s in lx_pieces]
                    + [(c, is_flipped) for c in corner_90]
                    + [(s, False) for s in ly_pieces]
                    + [(c, is_flipped) for c in corner_90]
                )
            else:
                continue

            if len(plan) < 2:
                continue

            model_pts = _sample_oval_contour(cx, cy, angle, lx_actual, ly_actual, r_val)
            contour_err = _mean_contour_distance(model_pts, sketch_points)
            extent_err = 0.25 * (abs(actual_w - target_w) + abs(actual_h - target_h))
            piece_penalty = 0.20 * len(plan)
            cost = contour_err + extent_err + piece_penalty

            if cost < best_cost:
                best_cost = cost
                best_plan = plan

    if best_plan is None:
        return None
    return best_plan, (cx, cy), angle


def format_piece_summary(pieces: Sequence[Any]) -> str:
    """Format a compact breakdown such as ``Curves: 8x 9\" 45° | Straights: 2x 15\"``."""
    if not pieces:
        return ""

    curve_counts: Counter[str] = Counter()
    straight_counts: Counter[str] = Counter()

    for piece in pieces:
        part_def = getattr(piece, "part_def", {}) or {}
        category = str(part_def.get("category", "")).strip().lower()
        name = str(getattr(piece, "name", "") or "").strip()
        short_label = _abbreviate_part_name(name, getattr(piece, "part_number", ""))
        if category in {"curve", "curves"}:
            curve_counts[short_label] += 1
        else:
            straight_counts[short_label] += 1

    parts: list[str] = []
    if curve_counts:
        curves_str = ", ".join(f"{qty}x {lbl}" for lbl, qty in curve_counts.most_common())
        parts.append(f"Curves: {curves_str}")
    if straight_counts:
        straights_str = ", ".join(f"{qty}x {lbl}" for lbl, qty in straight_counts.most_common())
        parts.append(f"Straights: {straights_str}")
    return " | ".join(parts)


def _abbreviate_part_name(name: str, part_number: str) -> str:
    """Shorten catalog part names cleanly for the diagnostics summary card."""
    if not name:
        return part_number
    # Remove parenthetical suffixes like "(1/8 Circle)" or "(381.0 mm)"
    clean = name.split("(", 1)[0].strip()
    clean = clean.replace("Radius Turn ", "").replace("Radius Curve ", "")
    clean = clean.replace("Straight", "").replace("Curve", "").strip()
    return clean if clean else name
