"""Core geometric primitives and parametric curve evaluators (Layer 3 math engine)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import math
from typing import Any, Dict, List, Tuple, Union


@dataclass(frozen=True)
class Point2D:
    """2D Cartesian coordinate in millimeters (mm)."""

    x: float
    y: float

    def distance_to(self, other: Point2D) -> float:
        """Compute Euclidean distance in mm to another point."""
        return math.hypot(self.x - other.x, self.y - other.y)

    def translate(self, vec: Vector2D) -> Point2D:
        """Return a new point displaced by a 2D vector."""
        return Point2D(self.x + vec.dx, self.y + vec.dy)

    def __add__(self, vec: Vector2D) -> Point2D:
        if not isinstance(vec, Vector2D):
            return NotImplemented
        return Point2D(self.x + vec.dx, self.y + vec.dy)

    def __sub__(self, other: Point2D) -> Vector2D:
        if not isinstance(other, Point2D):
            return NotImplemented
        return Vector2D(self.x - other.x, self.y - other.y)

    def to_tuple(self) -> Tuple[float, float]:
        return (self.x, self.y)

    def to_dict(self) -> Dict[str, float]:
        return {"x": float(self.x), "y": float(self.y)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Point2D:
        if "x" not in data or "y" not in data:
            raise ValueError(f"Point2D requires 'x' and 'y' keys, got: {list(data.keys())}")
        return cls(x=float(data["x"]), y=float(data["y"]))


@dataclass(frozen=True)
class Vector2D:
    """2D Cartesian vector in millimeters (mm) or dimensionless unit direction."""

    dx: float
    dy: float

    def magnitude(self) -> float:
        """Euclidean norm of the vector."""
        return math.hypot(self.dx, self.dy)

    def normalized(self) -> Vector2D:
        """Return unit vector in the same direction."""
        mag = self.magnitude()
        if mag == 0.0:
            raise ValueError("Cannot normalize a zero-length Vector2D.")
        return Vector2D(self.dx / mag, self.dy / mag)

    def dot(self, other: Vector2D) -> float:
        """Dot product with another Vector2D."""
        return self.dx * other.dx + self.dy * other.dy

    def cross(self, other: Vector2D) -> float:
        """2D scalar cross product (z-component)."""
        return self.dx * other.dy - self.dy * other.dx

    def scale(self, factor: float) -> Vector2D:
        """Return vector scaled by a scalar factor."""
        return Vector2D(self.dx * factor, self.dy * factor)

    def perpendicular_ccw(self) -> Vector2D:
        """Return vector rotated 90 degrees counter-clockwise."""
        return Vector2D(-self.dy, self.dx)

    def perpendicular_cw(self) -> Vector2D:
        """Return vector rotated 90 degrees clockwise."""
        return Vector2D(self.dy, -self.dx)

    def angle_deg(self) -> float:
        """Return angle in degrees in (-180, 180]."""
        return math.degrees(math.atan2(self.dy, self.dx))

    def __neg__(self) -> Vector2D:
        return Vector2D(-self.dx, -self.dy)

    def __add__(self, other: Vector2D) -> Vector2D:
        if not isinstance(other, Vector2D):
            return NotImplemented
        return Vector2D(self.dx + other.dx, self.dy + other.dy)

    def __sub__(self, other: Vector2D) -> Vector2D:
        if not isinstance(other, Vector2D):
            return NotImplemented
        return Vector2D(self.dx - other.dx, self.dy - other.dy)

    def to_dict(self) -> Dict[str, float]:
        return {"dx": float(self.dx), "dy": float(self.dy)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Vector2D:
        if "dx" not in data or "dy" not in data:
            raise ValueError(f"Vector2D requires 'dx' and 'dy' keys, got: {list(data.keys())}")
        return cls(dx=float(data["dx"]), dy=float(data["dy"]))

    @classmethod
    def from_angle_deg(cls, angle_deg: float) -> Vector2D:
        """Construct a unit Vector2D from an angle in degrees."""
        rad = math.radians(angle_deg)
        return cls(dx=math.cos(rad), dy=math.sin(rad))


class IGeometryEvaluator(ABC):
    """Evaluates continuous points, lengths, and tangents along a slot path."""

    @abstractmethod
    def point_at(self, t: float) -> Point2D:
        """Evaluate point at parameter t in [0.0, 1.0]."""
        pass

    @abstractmethod
    def tangent_at(self, t: float) -> Vector2D:
        """Evaluate normalized tangent vector at parameter t."""
        pass

    @abstractmethod
    def length_mm(self) -> float:
        """Compute exact continuous arc length in millimeters."""
        pass

    def normal_at(self, t: float) -> Vector2D:
        """Evaluate left-hand unit normal perpendicular to the tangent at t."""
        return self.tangent_at(t).perpendicular_ccw().normalized()

    def sample_points(self, num_samples: int = 64) -> List[Point2D]:
        """Sample uniformly in parameter t across [0.0, 1.0]."""
        if num_samples < 2:
            raise ValueError("num_samples must be at least 2.")
        return [self.point_at(i / (num_samples - 1)) for i in range(num_samples)]

    @abstractmethod
    def to_dict(self) -> Dict[str, Any]:
        """Serialize geometry primitive to a typed dictionary."""
        pass


@dataclass(frozen=True)
class Line(IGeometryEvaluator):
    """Linear segment parametrized as P(t) = P0 + t * (P1 - P0) for t in [0, 1]."""

    p0: Point2D
    p1: Point2D

    @property
    def kind(self) -> str:
        return "line"

    def point_at(self, t: float) -> Point2D:
        x = self.p0.x + t * (self.p1.x - self.p0.x)
        y = self.p0.y + t * (self.p1.y - self.p0.y)
        return Point2D(x, y)

    def tangent_at(self, t: float) -> Vector2D:
        return (self.p1 - self.p0).normalized()

    def length_mm(self) -> float:
        return self.p0.distance_to(self.p1)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "line",
            "p0": self.p0.to_dict(),
            "p1": self.p1.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Line:
        return cls(
            p0=Point2D.from_dict(data["p0"]),
            p1=Point2D.from_dict(data["p1"]),
        )


@dataclass(frozen=True)
class Arc(IGeometryEvaluator):
    """Circular arc defined by center, radius (mm), start angle (deg), and sweep angle (deg).

    CCW sweep angles are positive; CW sweep angles are negative.
    """

    center: Point2D
    radius: float
    start_angle_deg: float
    sweep_angle_deg: float

    def __post_init__(self) -> None:
        if self.radius <= 0.0:
            raise ValueError(f"Arc radius must be positive, got {self.radius}")
        if self.sweep_angle_deg == 0.0:
            raise ValueError("Arc sweep_angle_deg must be non-zero.")

    @property
    def kind(self) -> str:
        return "arc"

    def _angle_rad_at(self, t: float) -> float:
        return math.radians(self.start_angle_deg + t * self.sweep_angle_deg)

    def point_at(self, t: float) -> Point2D:
        theta = self._angle_rad_at(t)
        return Point2D(
            self.center.x + self.radius * math.cos(theta),
            self.center.y + self.radius * math.sin(theta),
        )

    def tangent_at(self, t: float) -> Vector2D:
        theta = self._angle_rad_at(t)
        sign = 1.0 if self.sweep_angle_deg > 0.0 else -1.0
        return Vector2D(-math.sin(theta) * sign, math.cos(theta) * sign).normalized()

    def length_mm(self) -> float:
        return self.radius * abs(math.radians(self.sweep_angle_deg))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "arc",
            "center": self.center.to_dict(),
            "radius": float(self.radius),
            "start_angle_deg": float(self.start_angle_deg),
            "sweep_angle_deg": float(self.sweep_angle_deg),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Arc:
        return cls(
            center=Point2D.from_dict(data["center"]),
            radius=float(data["radius"]),
            start_angle_deg=float(data["start_angle_deg"]),
            sweep_angle_deg=float(data["sweep_angle_deg"]),
        )


@dataclass(frozen=True)
class CubicBezier(IGeometryEvaluator):
    """Cubic Bézier curve defined by control points (P0, P1, P2, P3)."""

    p0: Point2D
    p1: Point2D
    p2: Point2D
    p3: Point2D

    @property
    def kind(self) -> str:
        return "cubic_bezier"

    def point_at(self, t: float) -> Point2D:
        u = 1.0 - t
        b0 = u * u * u
        b1 = 3.0 * u * u * t
        b2 = 3.0 * u * t * t
        b3 = t * t * t
        x = b0 * self.p0.x + b1 * self.p1.x + b2 * self.p2.x + b3 * self.p3.x
        y = b0 * self.p0.y + b1 * self.p1.y + b2 * self.p2.y + b3 * self.p3.y
        return Point2D(x, y)

    def _derivative_at(self, t: float) -> Vector2D:
        u = 1.0 - t
        dx = (
            3.0 * u * u * (self.p1.x - self.p0.x)
            + 6.0 * u * t * (self.p2.x - self.p1.x)
            + 3.0 * t * t * (self.p3.x - self.p2.x)
        )
        dy = (
            3.0 * u * u * (self.p1.y - self.p0.y)
            + 6.0 * u * t * (self.p2.y - self.p1.y)
            + 3.0 * t * t * (self.p3.y - self.p2.y)
        )
        return Vector2D(dx, dy)

    def tangent_at(self, t: float) -> Vector2D:
        deriv = self._derivative_at(t)
        if deriv.magnitude() > 1e-12:
            return deriv.normalized()
        # Handle degenerate control point coincidence at endpoints
        eps = 1e-6
        t_probe = eps if t < 0.5 else 1.0 - eps
        return self._derivative_at(t_probe).normalized()

    def length_mm(self) -> float:
        """Compute continuous arc length via composite Simpson's rule (200 intervals)."""
        n = 200
        h = 1.0 / n
        total = self._derivative_at(0.0).magnitude() + self._derivative_at(1.0).magnitude()
        for i in range(1, n):
            coeff = 4.0 if i % 2 == 1 else 2.0
            total += coeff * self._derivative_at(i * h).magnitude()
        return total * h / 3.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "cubic_bezier",
            "p0": self.p0.to_dict(),
            "p1": self.p1.to_dict(),
            "p2": self.p2.to_dict(),
            "p3": self.p3.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CubicBezier:
        return cls(
            p0=Point2D.from_dict(data["p0"]),
            p1=Point2D.from_dict(data["p1"]),
            p2=Point2D.from_dict(data["p2"]),
            p3=Point2D.from_dict(data["p3"]),
        )


@dataclass(frozen=True)
class CompositeGeometry(IGeometryEvaluator):
    """Piecewise continuous curve composed of sequential IGeometryEvaluator segments."""

    segments: Tuple[Union[Line, Arc, CubicBezier], ...]

    def __post_init__(self) -> None:
        if not self.segments:
            raise ValueError("CompositeGeometry must contain at least one segment.")
        for idx in range(len(self.segments) - 1):
            p_end = self.segments[idx].point_at(1.0)
            p_next = self.segments[idx + 1].point_at(0.0)
            if p_end.distance_to(p_next) > 1e-4:
                raise ValueError(
                    f"CompositeGeometry segment {idx} -> {idx + 1} breaks C0 continuity: "
                    f"{p_end} vs {p_next} (delta={p_end.distance_to(p_next):.6f} mm)."
                )

    @property
    def kind(self) -> str:
        return "composite"

    def _segment_lengths(self) -> List[float]:
        return [seg.length_mm() for seg in self.segments]

    def _locate(self, t: float) -> Tuple[Union[Line, Arc, CubicBezier], float]:
        t_clamped = max(0.0, min(1.0, t))
        lengths = self._segment_lengths()
        total = sum(lengths)
        if total <= 0.0:
            return self.segments[0], 0.0
        target = t_clamped * total
        accum = 0.0
        for idx, (seg, seg_len) in enumerate(zip(self.segments, lengths)):
            if idx == len(self.segments) - 1 or target <= accum + seg_len:
                local_t = (target - accum) / seg_len if seg_len > 0.0 else 0.0
                return seg, max(0.0, min(1.0, local_t))
            accum += seg_len
        return self.segments[-1], 1.0

    def point_at(self, t: float) -> Point2D:
        seg, local_t = self._locate(t)
        return seg.point_at(local_t)

    def tangent_at(self, t: float) -> Vector2D:
        seg, local_t = self._locate(t)
        return seg.tangent_at(local_t)

    def length_mm(self) -> float:
        return sum(seg.length_mm() for seg in self.segments)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "composite",
            "segments": [seg.to_dict() for seg in self.segments],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CompositeGeometry:
        segs_raw = data.get("segments", [])
        if not isinstance(segs_raw, list) or not segs_raw:
            raise ValueError("CompositeGeometry requires a non-empty 'segments' list.")
        segs = []
        for s in segs_raw:
            geom = geometry_from_dict(s)
            if isinstance(geom, CompositeGeometry):
                raise ValueError("Nested CompositeGeometry is not supported.")
            segs.append(geom)
        return cls(segments=tuple(segs))


# Backwards-compatible alias
CompositeCurve = CompositeGeometry

SlotGeometry = Union[Line, Arc, CubicBezier, CompositeGeometry]


def geometry_from_dict(data: Dict[str, Any]) -> SlotGeometry:
    """Deserialize a SlotGeometry object from its dictionary representation."""
    if not isinstance(data, dict) or "type" not in data:
        raise ValueError("Geometry dictionary must contain a 'type' field.")
    geom_type = data["type"]
    if geom_type == "line":
        return Line.from_dict(data)
    if geom_type == "arc":
        return Arc.from_dict(data)
    if geom_type == "cubic_bezier":
        return CubicBezier.from_dict(data)
    if geom_type == "composite":
        return CompositeGeometry.from_dict(data)
    raise ValueError(f"Unsupported geometry type: {geom_type!r}")
