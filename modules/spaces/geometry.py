"""2D geometric primitives, circular arc math, intersection, and containment algorithms."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

EPSILON = 1e-6


@dataclass(frozen=True, slots=True)
class Point2D:
    """Immutable 2D Cartesian point / vector in millimeters."""

    x: float
    y: float

    def add(self, other: Point2D) -> Point2D:
        """Return vector sum ``self + other``."""
        return Point2D(self.x + other.x, self.y + other.y)

    def subtract(self, other: Point2D) -> Point2D:
        """Return vector difference ``self - other``."""
        return Point2D(self.x - other.x, self.y - other.y)

    def scale(self, factor: float) -> Point2D:
        """Return scalar-multiplied vector ``self * factor``."""
        return Point2D(self.x * factor, self.y * factor)

    def __add__(self, other: Point2D) -> Point2D:
        return self.add(other)

    def __sub__(self, other: Point2D) -> Point2D:
        return self.subtract(other)

    def __mul__(self, factor: float) -> Point2D:
        return self.scale(factor)

    def length(self) -> float:
        """Return Euclidean norm of this vector."""
        return math.hypot(self.x, self.y)

    def distance(self, other: Point2D) -> float:
        """Return Euclidean distance between ``self`` and ``other``."""
        return math.hypot(other.x - self.x, other.y - self.y)

    def distance_to(self, other: Point2D) -> float:
        """Alias for ``distance``."""
        return self.distance(other)

    def angle_to(self, other: Point2D) -> float:
        """Return angle in degrees ``[0, 360)`` from ``self`` to ``other``."""
        raw = math.degrees(math.atan2(other.y - self.y, other.x - self.x))
        return raw % 360.0

    def rotate(self, angle_degrees: float, origin: Point2D | None = None) -> Point2D:
        """Rotate this point counter-clockwise by ``angle_degrees`` around ``origin``."""
        ox = origin.x if origin is not None else 0.0
        oy = origin.y if origin is not None else 0.0
        rad = math.radians(angle_degrees)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        dx = self.x - ox
        dy = self.y - oy
        return Point2D(ox + dx * cos_a - dy * sin_a, oy + dx * sin_a + dy * cos_a)

    def dot(self, other: Point2D) -> float:
        """Return 2D dot product ``self · other``."""
        return self.x * other.x + self.y * other.y

    def cross(self, other: Point2D) -> float:
        """Return 2D scalar cross product ``self × other``."""
        return self.x * other.y - self.y * other.x

    def midpoint(self, other: Point2D) -> Point2D:
        """Return the midpoint between ``self`` and ``other``."""
        return Point2D((self.x + other.x) * 0.5, (self.y + other.y) * 0.5)

    def normalized(self) -> Point2D:
        """Return unit vector in the same direction, or ``(0, 0)`` for zero-length."""
        mag = self.length()
        if mag <= EPSILON:
            return Point2D(0.0, 0.0)
        return Point2D(self.x / mag, self.y / mag)

    def is_close(self, other: Point2D, tol: float = EPSILON) -> bool:
        """Return True if ``other`` is within ``tol`` distance of ``self``."""
        return self.distance(other) <= tol

    def to_dict(self) -> dict[str, float]:
        """Serialize to JSON-compatible dictionary."""
        return {"x": float(self.x), "y": float(self.y)}

    @classmethod
    def from_dict(cls, data: dict[str, float | int | str]) -> Point2D:
        """Deserialize from dictionary containing ``x`` and ``y``."""
        return cls(x=float(data["x"]), y=float(data["y"]))


@dataclass(frozen=True, slots=True)
class ArcGeometry:
    """Resolved geometric parameters of a symmetrical circular arc defined by bow offset."""

    radius: float
    center: Point2D
    start_angle_rad: float
    sweep_angle_rad: float
    arc_length: float
    midpoint: Point2D
    chord_length: float
    sagitta: float


def chord_unit_normal(p_a: Point2D, p_b: Point2D) -> Point2D:
    """Return unit normal ``(-dy, dx) / L`` perpendicular to chord ``p_a -> p_b``."""
    dx = p_b.x - p_a.x
    dy = p_b.y - p_a.y
    chord = math.hypot(dx, dy)
    if chord <= EPSILON:
        return Point2D(0.0, 0.0)
    return Point2D(-dy / chord, dx / chord)


def compute_arc_geometry(
    p_a: Point2D,
    p_b: Point2D,
    bow_offset: float,
) -> ArcGeometry | None:
    """Compute circular arc parameters from endpoints and perpendicular midpoint bow offset.

    Returns ``None`` if the segment is straight (``abs(bow_offset) <= EPSILON``) or degenerate.
    Uses the exact sagitta-radius relation ``R = h / 2 + L^2 / (8 * h)``.
    """
    chord = p_a.distance(p_b)
    sagitta = abs(bow_offset)
    if chord <= EPSILON or sagitta <= EPSILON:
        return None

    normal = chord_unit_normal(p_a, p_b)
    chord_mid = p_a.midpoint(p_b)
    arc_mid = chord_mid + normal * bow_offset

    radius = (sagitta * 0.5) + (chord * chord) / (8.0 * sagitta)
    sign = 1.0 if bow_offset > 0.0 else -1.0
    center = chord_mid - normal * (sign * (radius - sagitta))

    two_pi = 2.0 * math.pi
    alpha_a = math.atan2(p_a.y - center.y, p_a.x - center.x)
    alpha_m = math.atan2(arc_mid.y - center.y, arc_mid.x - center.x)
    alpha_b = math.atan2(p_b.y - center.y, p_b.x - center.x)

    delta_ccw = (alpha_b - alpha_a) % two_pi
    mid_ccw = (alpha_m - alpha_a) % two_pi
    sweep = delta_ccw if mid_ccw <= delta_ccw + 1e-9 else -(two_pi - delta_ccw)

    arc_length = radius * abs(sweep)
    return ArcGeometry(
        radius=radius,
        center=center,
        start_angle_rad=alpha_a,
        sweep_angle_rad=sweep,
        arc_length=arc_length,
        midpoint=arc_mid,
        chord_length=chord,
        sagitta=sagitta,
    )


def discretize_segment(
    p_a: Point2D,
    p_b: Point2D,
    bow_offset: float = 0.0,
    steps: int = 32,
) -> list[Point2D]:
    """Sample a straight or circular-arc segment into an ordered polyline."""
    arc = compute_arc_geometry(p_a, p_b, bow_offset)
    if arc is None:
        return [p_a, p_b]

    n = max(4, steps)
    points: list[Point2D] = [p_a]
    for i in range(1, n):
        theta = arc.start_angle_rad + arc.sweep_angle_rad * (i / n)
        points.append(
            Point2D(
                arc.center.x + arc.radius * math.cos(theta),
                arc.center.y + arc.radius * math.sin(theta),
            )
        )
    points.append(p_b)
    return points


def perpendicular_bow_offset(point: Point2D, p_a: Point2D, p_b: Point2D) -> float:
    """Project ``point`` strictly onto the chord midpoint normal to compute ``bow_offset``."""
    normal = chord_unit_normal(p_a, p_b)
    if normal.length() <= EPSILON:
        return 0.0
    chord_mid = p_a.midpoint(p_b)
    return (point - chord_mid).dot(normal)


def project_point_to_segment(
    point: Point2D,
    p_a: Point2D,
    p_b: Point2D,
) -> tuple[Point2D, float, float]:
    """Return ``(closest_point, distance, t)`` projecting ``point`` onto ``p_a->p_b``."""
    ab = p_b - p_a
    ab_len_sq = ab.dot(ab)
    if ab_len_sq <= EPSILON * EPSILON:
        return p_a, point.distance(p_a), 0.0
    t = max(0.0, min(1.0, (point - p_a).dot(ab) / ab_len_sq))
    closest = Point2D(p_a.x + ab.x * t, p_a.y + ab.y * t)
    return closest, point.distance(closest), t


def distance_point_to_polyline(
    point: Point2D,
    polyline: Sequence[Point2D],
) -> tuple[Point2D, float]:
    """Return ``(closest_point, min_distance)`` from ``point`` to a polyline."""
    if not polyline:
        return point, math.inf
    if len(polyline) == 1:
        return polyline[0], point.distance(polyline[0])

    best_pt = polyline[0]
    best_dist = math.inf
    for idx in range(len(polyline) - 1):
        pt, dist, _t = project_point_to_segment(point, polyline[idx], polyline[idx + 1])
        if dist < best_dist:
            best_dist = dist
            best_pt = pt
    return best_pt, best_dist


def _orient(a: Point2D, b: Point2D, c: Point2D) -> float:
    return (b - a).cross(c - a)


def _on_segment(a: Point2D, b: Point2D, p: Point2D, tol: float = EPSILON) -> bool:
    return (
        min(a.x, b.x) - tol <= p.x <= max(a.x, b.x) + tol
        and min(a.y, b.y) - tol <= p.y <= max(a.y, b.y) + tol
    )


def segments_intersect(
    p1: Point2D,
    p2: Point2D,
    p3: Point2D,
    p4: Point2D,
    *,
    ignore_shared_endpoints: bool = True,
    tol: float = EPSILON,
) -> bool:
    """Return True if line segments ``p1-p2`` and ``p3-p4`` intersect.

    When ``ignore_shared_endpoints`` is True, segments meeting solely at an endpoint
    are not treated as intersecting.
    """
    if ignore_shared_endpoints and (
        p1.is_close(p3, tol) or p1.is_close(p4, tol) or p2.is_close(p3, tol) or p2.is_close(p4, tol)
    ):
        # Still check for collinear overlap where one segment folds back over the other
        o1 = _orient(p1, p2, p3)
        o2 = _orient(p1, p2, p4)
        if abs(o1) <= tol and abs(o2) <= tol:
            # Check if any non-shared endpoint lies strictly inside the other segment
            for pt, a, b in ((p3, p1, p2), (p4, p1, p2), (p1, p3, p4), (p2, p3, p4)):
                if (
                    not pt.is_close(a, tol)
                    and not pt.is_close(b, tol)
                    and _on_segment(a, b, pt, tol)
                ):
                    return True
        return False

    o1 = _orient(p1, p2, p3)
    o2 = _orient(p1, p2, p4)
    o3 = _orient(p3, p4, p1)
    o4 = _orient(p3, p4, p2)

    if ((o1 > tol and o2 < -tol) or (o1 < -tol and o2 > tol)) and (
        (o3 > tol and o4 < -tol) or (o3 < -tol and o4 > tol)
    ):
        return True

    if abs(o1) <= tol and _on_segment(p1, p2, p3, tol):
        return True
    if abs(o2) <= tol and _on_segment(p1, p2, p4, tol):
        return True
    if abs(o3) <= tol and _on_segment(p3, p4, p1, tol):
        return True
    return abs(o4) <= tol and _on_segment(p3, p4, p2, tol)


def polylines_intersect(
    poly_a: Sequence[Point2D],
    poly_b: Sequence[Point2D],
    *,
    ignore_shared_endpoints: bool = True,
    tol: float = EPSILON,
) -> bool:
    """Return True if any sub-segment of ``poly_a`` intersects any sub-segment of ``poly_b``."""
    if len(poly_a) < 2 or len(poly_b) < 2:
        return False
    for i in range(len(poly_a) - 1):
        a1, a2 = poly_a[i], poly_a[i + 1]
        for j in range(len(poly_b) - 1):
            b1, b2 = poly_b[j], poly_b[j + 1]
            if segments_intersect(
                a1,
                a2,
                b1,
                b2,
                ignore_shared_endpoints=ignore_shared_endpoints,
                tol=tol,
            ):
                return True
    return False


def point_in_polygon(point: Point2D, polygon: Sequence[Point2D]) -> bool:
    """Determine if ``point`` lies strictly inside ``polygon`` using ray casting."""
    n = len(polygon)
    if n < 3:
        return False

    inside = False
    j = n - 1
    for i in range(n):
        pi = polygon[i]
        pj = polygon[j]
        if (pi.y > point.y) != (pj.y > point.y):
            denom = pj.y - pi.y
            if abs(denom) > 1e-12:
                x_intersect = (pj.x - pi.x) * (point.y - pi.y) / denom + pi.x
                if point.x < x_intersect:
                    inside = not inside
        j = i
    return inside


def polygon_signed_area(points: Sequence[Point2D]) -> float:
    """Compute signed polygon area via the shoelace formula (positive for CCW)."""
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        p1 = points[i]
        p2 = points[(i + 1) % n]
        total += p1.x * p2.y - p2.x * p1.y
    return 0.5 * total


def polygon_area(points: Sequence[Point2D]) -> float:
    """Compute non-negative polygon area in square millimeters."""
    return abs(polygon_signed_area(points))


def compute_bounding_box(points: Sequence[Point2D]) -> tuple[Point2D, Point2D]:
    """Compute axis-aligned bounding box ``(min_pt, max_pt)`` for ``points``."""
    if not points:
        return Point2D(0.0, 0.0), Point2D(0.0, 0.0)
    min_x = min(p.x for p in points)
    max_x = max(p.x for p in points)
    min_y = min(p.y for p in points)
    max_y = max(p.y for p in points)
    return Point2D(min_x, min_y), Point2D(max_x, max_y)
