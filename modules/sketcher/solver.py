"""Curvature profiling and discrete catalog track fitting solver with loop closure optimization."""

from __future__ import annotations

import copy
import heapq
import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from modules.sketcher.geometry import (
    SystemGeometryProfile,
    bbox_center,
    bbox_extents,
    build_conformance_notice,
    resolve_system_geometry,
    stroke_exceeds_space_bounds,
)
from modules.sketcher.topology import (
    TOPOLOGY_FREEFORM,
    TOPOLOGY_LABELS,
    TOPOLOGY_OVAL,
    classify_topology,
    format_piece_summary,
    synthesize_symmetric_oval,
)
from modules.track_designer.models import (
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)

SAMPLE_INTERVAL_MM = 10.0
SMOOTH_RESAMPLE_INTERVAL_MM = 50.0
STRAIGHT_KAPPA_THRESHOLD = 0.0012  # |kappa| < 0.0012 rad/mm => R > ~833 mm treated as straight
CLOSURE_GAP_TOLERANCE_MM = 15.0
CLOSURE_ANGLE_TOLERANCE_DEG = 5.0
DEFAULT_TRACING_TOLERANCE = 0.40


def _wrap_angle_rad(angle: float) -> float:
    """Wrap an angle in radians to ``(-pi, pi]``."""
    while angle <= -math.pi:
        angle += 2.0 * math.pi
    while angle > math.pi:
        angle -= 2.0 * math.pi
    return angle


def _polyline_length(points: Sequence[tuple[float, float]], closed: bool = True) -> float:
    """Return total arc length in mm of an ordered polyline."""
    if len(points) < 2:
        return 0.0
    total = 0.0
    count = len(points)
    limit = count if closed else count - 1
    for i in range(limit):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % count]
        total += math.hypot(x2 - x1, y2 - y1)
    return total


@dataclass(frozen=True)
class CatalogPartSpec:
    """Normalized discrete straight or curve track piece extracted from ``parts_manager``."""

    part_number: str
    name: str
    brand: str
    system_id: str
    category: str
    is_straight: bool
    length_mm: float
    radius_mm: float | None
    sweep_angle_deg: float | None
    width_mm: float
    entry_port_id: str
    exit_port_id: str
    entry_pos: tuple[float, float]
    entry_normal: tuple[float, float]
    exit_pos: tuple[float, float]
    exit_normal: tuple[float, float]
    lane_count: int = 2
    raw_def: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class CurvatureSample:
    """Single arc-length sample along a continuous track spline."""

    s_mm: float
    x: float
    y: float
    theta_rad: float
    kappa: float


@dataclass(frozen=True)
class ClassifiedSegment:
    """Classified straightaway or constant-sign curve region of a sketched spline."""

    kind: str  # "straight" or "curve"
    start_idx: int
    end_idx: int
    length_mm: float
    mean_radius_mm: float | None
    sweep_deg: float
    direction: int  # +1 CCW, -1 CW, 0 straight
    points: tuple[tuple[float, float], ...]


@dataclass
class FittedPiece:
    """A discrete catalog piece placed by the solver with exact world pose and port links."""

    instance_id: str
    part_number: str
    name: str
    system_id: str
    brand_id: str
    position: tuple[float, float]
    rotation_deg: float
    is_flipped: bool
    length_mm: float
    entry_port_id: str
    exit_port_id: str
    lane_count: int = 2
    part_def: dict[str, Any] = field(default_factory=dict, repr=False)
    connected_ports: dict[str, tuple[str, str]] = field(default_factory=dict)

    def to_placed_piece_dict(self) -> dict[str, Any]:
        """Serialize to ``PlacedPiece.from_dict()``-compatible dictionary."""
        return {
            "instance_id": self.instance_id,
            "part_number": self.part_number,
            "system_id": self.system_id,
            "brand_id": self.brand_id,
            "position": [self.position[0], self.position[1]],
            "rotation_deg": self.rotation_deg,
            "is_flipped": self.is_flipped,
            "z_index": 0,
            "connected_ports": {
                pid: [other_id, other_port]
                for pid, (other_id, other_port) in self.connected_ports.items()
            },
            "connected_terminals": {},
        }


@dataclass(frozen=True)
class OverpassInfo:
    """Detected grade-separated crossover / self-intersection along a track."""

    position: tuple[float, float]
    angle_deg: float
    piece_indices: tuple[int, int]


@dataclass(frozen=True)
class BomItem:
    """Bill of Materials entry for a solved layout."""

    part_number: str
    name: str
    quantity: int
    unit_length_mm: float


@dataclass
class SolverResult:
    """Complete output of ``DiscreteTrackSolver.solve_layout()``."""

    pieces: list[FittedPiece]
    is_closed: bool
    gap_mm: float
    angle_deflection_deg: float
    fitted_length_mm: float
    sketch_length_mm: float
    mean_deviation_mm: float
    bom: list[BomItem]
    system_id: str
    brand: str
    segments: list[ClassifiedSegment] = field(default_factory=list)
    overpasses: list[OverpassInfo] = field(default_factory=list)
    open_gap_endpoints: tuple[tuple[float, float], tuple[float, float]] | None = None
    scale_notice: str | None = None
    success: bool = False
    track_set: dict[str, Any] | None = None
    failure_reason: str | None = None
    topology_type: str = TOPOLOGY_FREEFORM
    topology_label: str = TOPOLOGY_LABELS[TOPOLOGY_FREEFORM]
    piece_summary: str = ""

    def to_track_set_dict(
        self,
        name: str = "Sketched Track Layout",
        space_underlay_path: str | None = None,
        reference_image_path: str | None = None,
    ) -> dict[str, Any]:
        """Serialize into a Tier 5 ``TrackSet`` & ``TrackCircuitGraph`` JSON payload."""
        return {
            "schema_version": "1.0",
            "entity_type": "track_set",
            "name": name,
            "brand": self.brand,
            "system_id": self.system_id,
            "space_underlay_path": space_underlay_path,
            "reference_image_path": reference_image_path,
            "pieces": [piece.to_placed_piece_dict() for piece in self.pieces],
            "bom": [
                {
                    "part_number": item.part_number,
                    "name": item.name,
                    "quantity": item.quantity,
                    "unit_length_mm": item.unit_length_mm,
                }
                for item in self.bom
            ],
            "metrics": {
                "is_closed": self.is_closed,
                "gap_mm": round(self.gap_mm, 3),
                "angle_deflection_deg": round(self.angle_deflection_deg, 3),
                "fitted_length_mm": round(self.fitted_length_mm, 2),
                "sketch_length_mm": round(self.sketch_length_mm, 2),
                "mean_deviation_mm": round(self.mean_deviation_mm, 2),
                "topology_type": self.topology_type,
                "overpasses": [
                    {
                        "position": [round(ov.position[0], 2), round(ov.position[1], 2)],
                        "angle_deg": round(ov.angle_deg, 1),
                        "piece_indices": [ov.piece_indices[0], ov.piece_indices[1]],
                    }
                    for ov in self.overpasses
                ],
            },
        }


def _make_default_straight_def(
    part_number: str,
    name: str,
    length_mm: float,
    width_mm: float = 156.0,
    brand: str = "Scalextric",
    system_id: str = "scalextric_sport_132",
) -> dict[str, Any]:
    hw = width_mm * 0.5
    lane = width_mm * 0.25
    return {
        "part_number": part_number,
        "name": name,
        "brand": brand,
        "system_id": system_id,
        "category": "Straight",
        "surface": {
            "boundary_polygon": [
                {"x": -hw, "y": 0.0},
                {"x": hw, "y": 0.0},
                {"x": hw, "y": length_mm},
                {"x": -hw, "y": length_mm},
            ],
            "width_mm": width_mm,
            "length_mm": length_mm,
            "sweep_angle_deg": None,
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": width_mm,
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 0.0, "y": length_mm},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": width_mm,
            },
        ],
        "slots": [
            {
                "slot_id": "SLOT_L0",
                "geometry": {
                    "type": "line",
                    "p0": {"x": -lane, "y": 0.0},
                    "p1": {"x": -lane, "y": length_mm},
                },
            },
            {
                "slot_id": "SLOT_L1",
                "geometry": {
                    "type": "line",
                    "p0": {"x": lane, "y": 0.0},
                    "p1": {"x": lane, "y": length_mm},
                },
            },
        ],
    }


def _make_default_curve_def(
    part_number: str,
    name: str,
    radius_mm: float,
    sweep_deg: float,
    width_mm: float = 156.0,
    brand: str = "Scalextric",
    system_id: str = "scalextric_sport_132",
) -> dict[str, Any]:
    r_in = max(10.0, radius_mm - width_mm * 0.5)
    r_out = radius_mm + width_mm * 0.5
    r_l0 = max(10.0, radius_mm - width_mm * 0.25)
    r_l1 = radius_mm + width_mm * 0.25
    sweep_rad = math.radians(sweep_deg)
    steps = max(8, int(sweep_deg / 3.0))

    poly: list[dict[str, float]] = []
    for k in range(steps + 1):
        a = sweep_rad * (k / steps)
        poly.append({"x": r_out * math.cos(a), "y": r_out * math.sin(a)})
    for k in range(steps, -1, -1):
        a = sweep_rad * (k / steps)
        poly.append({"x": r_in * math.cos(a), "y": r_in * math.sin(a)})

    arc_len = round(radius_mm * sweep_rad, 2)
    return {
        "part_number": part_number,
        "name": name,
        "brand": brand,
        "system_id": system_id,
        "category": "Curve",
        "surface": {
            "boundary_polygon": poly,
            "width_mm": width_mm,
            "length_mm": arc_len,
            "sweep_angle_deg": sweep_deg,
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": radius_mm, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": width_mm,
            },
            {
                "port_id": "PORT_B",
                "position": {
                    "x": radius_mm * math.cos(sweep_rad),
                    "y": radius_mm * math.sin(sweep_rad),
                },
                "normal": {
                    "dx": -math.sin(sweep_rad),
                    "dy": math.cos(sweep_rad),
                },
                "width_mm": width_mm,
            },
        ],
        "slots": [
            {
                "slot_id": "SLOT_INNER",
                "geometry": {
                    "type": "arc",
                    "center": {"x": 0.0, "y": 0.0},
                    "radius": r_l0,
                    "start_angle_deg": 0.0,
                    "sweep_angle_deg": sweep_deg,
                },
            },
            {
                "slot_id": "SLOT_OUTER",
                "geometry": {
                    "type": "arc",
                    "center": {"x": 0.0, "y": 0.0},
                    "radius": r_l1,
                    "start_angle_deg": 0.0,
                    "sweep_angle_deg": sweep_deg,
                },
            },
        ],
    }


def _infer_lane_count(part_def: dict[str, Any]) -> int:
    """Determine the physical lane count of a track part definition."""
    explicit = part_def.get("lane_count", part_def.get("lanes"))
    if isinstance(explicit, int) and explicit > 0:
        return explicit

    text_blob = f"{part_def.get('name', '')} {part_def.get('description', '')}".lower()
    if any(tok in text_blob for tok in ("single-lane", "single lane", "1-lane", "1 lane")):
        return 1
    if any(tok in text_blob for tok in ("4-lane", "4 lane", "four-lane", "four lane")):
        return 4
    if any(tok in text_blob for tok in ("3-lane", "3 lane", "three-lane")):
        return 3

    ports = part_def.get("ports", [])
    if isinstance(ports, list):
        terminal_counts = [
            len(p["terminals"])
            for p in ports
            if isinstance(p, dict) and isinstance(p.get("terminals"), list) and p["terminals"]
        ]
        if terminal_counts:
            return min(terminal_counts)

    slots = part_def.get("slots", [])
    if isinstance(slots, list) and slots:
        return len(slots)

    return 2


def _build_fallback_parts_for_system(system_id: str) -> list[dict[str, Any]]:
    """Return canonical 2-lane straight and curve definitions for a given track system."""
    sid = (system_id or "scalextric_sport_132").strip().lower()
    if "carrera_go" in sid or "143" in sid:
        return [
            _make_default_straight_def(
                "GO_61602", "Standard Straight 342mm", 342.0, 114.0, "Carrera", system_id
            ),
            _make_default_straight_def(
                "GO_61658", "Short Straight 114mm", 114.0, 114.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "GO_61603", "R1 Curve 90°", 171.0, 90.0, 114.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "GO_61612", "R1 Curve 45°", 171.0, 45.0, 114.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "GO_61616", "R2 Curve 45°", 285.0, 45.0, 114.0, "Carrera", system_id
            ),
        ]
    if "carrera" in sid:
        return [
            _make_default_straight_def(
                "C20509", "Standard Straight 345mm", 345.0, 198.0, "Carrera", system_id
            ),
            _make_default_straight_def(
                "C20612", "Third Straight 115mm", 115.0, 198.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "C20571", "R1 Curve 60°", 248.0, 60.0, 198.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "C20572", "R2 Curve 30°", 446.0, 30.0, 198.0, "Carrera", system_id
            ),
            _make_default_curve_def(
                "C20573", "R3 Curve 30°", 644.0, 30.0, 198.0, "Carrera", system_id
            ),
        ]
    if "afx" in sid or "ho" in sid:
        return [
            _make_default_straight_def(
                "AFX-70600", '15" Straight (381.0 mm)', 381.0, 76.2, "Tomy AFX", system_id
            ),
            _make_default_straight_def(
                "AFX-70601", '9" Straight (228.6 mm)', 228.6, 76.2, "Tomy AFX", system_id
            ),
            _make_default_straight_def(
                "AFX-70602", '6" Straight (152.4 mm)', 152.4, 76.2, "Tomy AFX", system_id
            ),
            _make_default_straight_def(
                "AFX-70604", '3" Straight (76.2 mm)', 76.2, 76.2, "Tomy AFX", system_id
            ),
            _make_default_curve_def(
                "AFX-70606", '6" Radius Turn 45°', 133.35, 45.0, 76.2, "Tomy AFX", system_id
            ),
            _make_default_curve_def(
                "AFX-70603", '9" Radius Turn 45°', 209.55, 45.0, 76.2, "Tomy AFX", system_id
            ),
            _make_default_curve_def(
                "AFX-70607", '9" Radius Turn 90°', 209.55, 90.0, 76.2, "Tomy AFX", system_id
            ),
            _make_default_curve_def(
                "AFX-70608", '12" Radius Turn 45°', 285.75, 45.0, 76.2, "Tomy AFX", system_id
            ),
            _make_default_curve_def(
                "AFX-70609", '15" Radius Turn 45°', 361.95, 45.0, 76.2, "Tomy AFX", system_id
            ),
        ]
    return _build_fallback_scalextric_parts()


def _build_fallback_scalextric_parts() -> list[dict[str, Any]]:
    """Return canonical Scalextric Sport 1:32 2-lane straight and curve definitions as fallback."""
    return [
        _make_default_straight_def("C8205", "Standard Straight 350mm", 350.0),
        _make_default_straight_def("C8207", "Half Straight 175mm", 175.0),
        _make_default_straight_def("C8200", "Quarter Straight 87.5mm", 87.5),
        _make_default_straight_def("C8236 (T)", "Short Straight 78mm", 78.0),
        _make_default_curve_def("C8202 (K)", "Radius 1 Curve 45°", 136.0, 45.0),
        _make_default_curve_def("C8278 (V)", "Radius 1 Curve 22.5°", 136.0, 22.5),
        _make_default_curve_def("C8206 (C)", "Radius 2 Curve 45°", 292.0, 45.0),
        _make_default_curve_def("C8204 (N)", "Radius 3 Curve 22.5°", 448.0, 22.5),
        _make_default_curve_def("C8235 (S)", "Radius 4 Curve 22.5°", 604.0, 22.5),
    ]


def _part_def_to_spec(part_def: dict[str, Any]) -> CatalogPartSpec | None:
    """Convert a catalog part JSON dictionary into a 2-lane ``CatalogPartSpec`` if eligible."""
    category_raw = str(part_def.get("category", "")).strip()
    cat_lower = category_raw.lower()
    if cat_lower not in {"straight", "straights", "curve", "curves"}:
        return None
    category = "Straight" if cat_lower in {"straight", "straights"} else "Curve"

    # Universal 2-Lane Invariant: strictly forbid single-lane and multi-lane (3+) parts
    lane_count = _infer_lane_count(part_def)
    if lane_count != 2:
        return None

    ports = part_def.get("ports", [])
    if not isinstance(ports, list) or len(ports) != 2:
        return None

    surface = part_def.get("surface", {})
    if not isinstance(surface, dict):
        return None

    length_mm = float(surface.get("length_mm") or 0.0)
    if length_mm <= 1.0:
        return None

    width_mm = float(surface.get("width_mm") or 0.0)
    if width_mm <= 1.0:
        width_mm = float(ports[0].get("width_mm") or 100.0) if isinstance(ports[0], dict) else 100.0
    p0, p1 = ports[0], ports[1]
    if not (isinstance(p0, dict) and isinstance(p1, dict)):
        return None

    entry_id = str(p0.get("port_id", "PORT_A"))
    exit_id = str(p1.get("port_id", "PORT_B"))
    pos0 = p0.get("position", {})
    nrm0 = p0.get("normal", {})
    pos1 = p1.get("position", {})
    nrm1 = p1.get("normal", {})

    entry_pos = (float(pos0.get("x", 0.0)), float(pos0.get("y", 0.0)))
    entry_normal = (float(nrm0.get("dx", 0.0)), float(nrm0.get("dy", -1.0)))
    exit_pos = (float(pos1.get("x", 0.0)), float(pos1.get("y", length_mm)))
    exit_normal = (float(nrm1.get("dx", 0.0)), float(nrm1.get("dy", 1.0)))

    is_straight = category == "Straight"
    sweep_deg: float | None = None
    radius_mm: float | None = None

    if not is_straight:
        raw_sweep = surface.get("sweep_angle_deg")
        if raw_sweep is None:
            return None
        sweep_deg = abs(float(raw_sweep))
        if sweep_deg < 1.0:
            return None

        # Compute centerline radius from arc slot geometries or arc_length / sweep_rad
        slots = part_def.get("slots", [])
        arc_radii: list[float] = []
        if isinstance(slots, list):
            for slot in slots:
                geom = slot.get("geometry") if isinstance(slot, dict) else None
                if isinstance(geom, dict) and geom.get("type") == "arc":
                    rad = float(geom.get("radius") or 0.0)
                    if rad > 1.0:
                        arc_radii.append(rad)
        if arc_radii:
            radius_mm = sum(arc_radii) / len(arc_radii)
        else:
            radius_mm = length_mm / math.radians(sweep_deg)

    return CatalogPartSpec(
        part_number=str(part_def.get("part_number", "")),
        name=str(part_def.get("name", "")),
        brand=str(part_def.get("brand", "")),
        system_id=str(part_def.get("system_id", "")),
        category=category,
        is_straight=is_straight,
        length_mm=length_mm,
        radius_mm=radius_mm,
        sweep_angle_deg=sweep_deg,
        width_mm=width_mm,
        entry_port_id=entry_id,
        exit_port_id=exit_id,
        entry_pos=entry_pos,
        entry_normal=entry_normal,
        exit_pos=exit_pos,
        exit_normal=exit_normal,
        lane_count=lane_count,
        raw_def=copy.deepcopy(part_def),
    )


def _segment_intersection_and_angle(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
    eps: float = 1e-4,
) -> tuple[tuple[float, float], float] | None:
    """Return ``((ix, iy), acute_angle_deg)`` if open segments ``a1-a2`` and ``b1-b2`` cross."""
    ax, ay = a2[0] - a1[0], a2[1] - a1[1]
    bx, by = b2[0] - b1[0], b2[1] - b1[1]
    denom = ax * by - ay * bx
    if abs(denom) <= 1e-9:
        return None
    dx, dy = b1[0] - a1[0], b1[1] - a1[1]
    t = (dx * by - dy * bx) / denom
    u = (dx * ay - dy * ax) / denom
    if not (-eps <= t <= 1.0 + eps and -eps <= u <= 1.0 + eps):
        return None

    ix = a1[0] + t * ax
    iy = a1[1] + t * ay
    len_a = math.hypot(ax, ay)
    len_b = math.hypot(bx, by)
    if len_a <= 1e-9 or len_b <= 1e-9:
        return None
    cos_ang = min(1.0, abs((ax * bx + ay * by) / (len_a * len_b)))
    angle_deg = math.degrees(math.acos(cos_ang))
    return (ix, iy), angle_deg


def _bbox_center(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Return the bounding-box center ``((min_x+max_x)/2, (min_y+max_y)/2)`` of ``points``."""
    return bbox_center(points)


def _bbox_extents(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
    """Return ``(min_x, min_y, max_x, max_y)`` bounding box of ``points``."""
    return bbox_extents(points)


class DiscreteTrackSolver:
    """Maps continuous sketched splines to rigid, connected catalog track pieces."""

    def __init__(
        self,
        sample_interval_mm: float = SAMPLE_INTERVAL_MM,
        straight_kappa_threshold: float = STRAIGHT_KAPPA_THRESHOLD,
        closure_gap_tolerance_mm: float = CLOSURE_GAP_TOLERANCE_MM,
        closure_angle_tolerance_deg: float = CLOSURE_ANGLE_TOLERANCE_DEG,
        tolerance: float = DEFAULT_TRACING_TOLERANCE,
    ) -> None:
        self.sample_interval_mm = max(2.0, float(sample_interval_mm))
        self.straight_kappa_threshold = max(1e-5, float(straight_kappa_threshold))
        self.closure_gap_tolerance_mm = max(0.5, float(closure_gap_tolerance_mm))
        self.closure_angle_tolerance_deg = max(0.5, float(closure_angle_tolerance_deg))
        self._tolerance: float = max(0.0, min(1.0, float(tolerance)))

    @property
    def tolerance(self) -> float:
        """Return the tracing tolerance (0.00 Strict Tracing .. 1.00 Loose Creative Flow)."""
        return self._tolerance

    @tolerance.setter
    def tolerance(self, value: float) -> None:
        self._tolerance = max(0.0, min(1.0, float(value)))

    def resample_spline(
        self,
        points: Sequence[tuple[float, float]],
        closed: bool = True,
        interval_mm: float | None = None,
    ) -> list[tuple[float, float]]:
        """Discretize ``points`` at uniform arc-length intervals (default 10 mm)."""
        step = self.sample_interval_mm if interval_mm is None else max(2.0, float(interval_mm))
        pts = [(float(p[0]), float(p[1])) for p in points]
        if len(pts) < 2:
            return pts

        ring = [*pts, pts[0]] if closed else pts
        cum = [0.0]
        for i in range(1, len(ring)):
            cum.append(
                cum[-1] + math.hypot(ring[i][0] - ring[i - 1][0], ring[i][1] - ring[i - 1][1])
            )
        total = cum[-1]
        if total <= 1e-6:
            return [pts[0]]

        count = max(4, round(total / step))
        denom = count if closed else (count - 1)
        out: list[tuple[float, float]] = []
        seg_idx = 0
        for i in range(count):
            target = (i / denom) * total
            while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < target:
                seg_idx += 1
            span = cum[seg_idx + 1] - cum[seg_idx]
            frac = 0.0 if span <= 1e-9 else max(0.0, min(1.0, (target - cum[seg_idx]) / span))
            x = ring[seg_idx][0] + (ring[seg_idx + 1][0] - ring[seg_idx][0]) * frac
            y = ring[seg_idx][1] + (ring[seg_idx + 1][1] - ring[seg_idx][1]) * frac
            out.append((x, y))
        return out

    def compute_curvature_profile(
        self,
        points: Sequence[tuple[float, float]],
        closed: bool = True,
    ) -> list[CurvatureSample]:
        """Compute arc length ``s``, tangent angle ``theta(s)``, and curvature ``kappa(s)``."""
        n = len(points)
        if n < 3:
            return []

        s_vals = [0.0]
        for i in range(1, n):
            s_vals.append(
                s_vals[-1]
                + math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1])
            )

        thetas: list[float] = []
        for i in range(n):
            if closed:
                prev_pt = points[(i - 1) % n]
                next_pt = points[(i + 1) % n]
            else:
                prev_pt = points[max(0, i - 1)]
                next_pt = points[min(n - 1, i + 1)]
            thetas.append(math.atan2(next_pt[1] - prev_pt[1], next_pt[0] - prev_pt[0]))

        samples: list[CurvatureSample] = []
        for i in range(n):
            if closed:
                i_prev = (i - 1) % n
                i_next = (i + 1) % n
                ds_prev = math.hypot(
                    points[i][0] - points[i_prev][0], points[i][1] - points[i_prev][1]
                )
                ds_next = math.hypot(
                    points[i_next][0] - points[i][0], points[i_next][1] - points[i][1]
                )
                ds = ds_prev + ds_next
            else:
                i_prev = max(0, i - 1)
                i_next = min(n - 1, i + 1)
                ds = s_vals[i_next] - s_vals[i_prev]

            dtheta = _wrap_angle_rad(thetas[i_next] - thetas[i_prev])
            kappa = dtheta / ds if ds > 1e-6 else 0.0
            samples.append(
                CurvatureSample(
                    s_mm=s_vals[i],
                    x=points[i][0],
                    y=points[i][1],
                    theta_rad=thetas[i],
                    kappa=kappa,
                )
            )
        return samples

    def classify_segments(
        self,
        samples: Sequence[CurvatureSample],
        closed: bool = True,
        straight_kappa_threshold: float | None = None,
    ) -> list[ClassifiedSegment]:
        """Group curvature samples into contiguous straightaways and constant-sign curves."""
        if len(samples) < 3:
            return []

        thresh = (
            self.straight_kappa_threshold
            if straight_kappa_threshold is None
            else float(straight_kappa_threshold)
        )

        # Tolerance-aware moving average on kappa (3-pt strict .. 7-pt loose)
        n = len(samples)
        half_win = 1 + int(round(self._tolerance * 2.0))
        smooth_kappa: list[float] = []
        for i in range(n):
            vals: list[float] = []
            for offset in range(-half_win, half_win + 1):
                idx = (i + offset) % n if closed else max(0, min(n - 1, i + offset))
                vals.append(samples[idx].kappa)
            smooth_kappa.append(sum(vals) / len(vals))

        labels: list[tuple[str, int]] = []
        for k in smooth_kappa:
            if abs(k) < thresh:
                labels.append(("straight", 0))
            else:
                labels.append(("curve", 1 if k > 0 else -1))

        # Group contiguous runs
        runs: list[tuple[str, int, list[int]]] = []
        for idx, (kind, direction) in enumerate(labels):
            if runs and runs[-1][0] == kind and runs[-1][1] == direction:
                runs[-1][2].append(idx)
            else:
                runs.append((kind, direction, [idx]))

        # Merge wrap-around run for closed loops
        if closed and len(runs) > 1 and runs[0][0] == runs[-1][0] and runs[0][1] == runs[-1][1]:
            runs[0] = (runs[0][0], runs[0][1], runs[-1][2] + runs[0][2])
            runs.pop()

        # Merge tiny noisy runs (< 3 samples) into preceding run
        merged: list[tuple[str, int, list[int]]] = []
        for run in runs:
            if merged and (
                len(run[2]) < 3 or (merged[-1][0] == run[0] and merged[-1][1] == run[1])
            ):
                merged[-1][2].extend(run[2])
            else:
                merged.append(run)
        if len(merged) > 1 and len(merged[0][2]) < 3:
            merged[-1][2].extend(merged[0][2])
            merged.pop(0)
        if (
            closed
            and len(merged) > 1
            and merged[0][0] == merged[-1][0]
            and merged[0][1] == merged[-1][1]
        ):
            merged[0] = (merged[0][0], merged[0][1], merged[-1][2] + merged[0][2])
            merged.pop()

        segments: list[ClassifiedSegment] = []
        for kind, direction, indices in merged:
            pts = tuple((samples[i].x, samples[i].y) for i in indices)
            seg_len = _polyline_length(pts, closed=False)
            # Add one inter-sample step so segment lengths sum cleanly to loop perimeter
            if len(indices) >= 2:
                avg_step = seg_len / (len(indices) - 1)
                seg_len += avg_step

            if kind == "straight":
                segments.append(
                    ClassifiedSegment(
                        kind="straight",
                        start_idx=indices[0],
                        end_idx=indices[-1],
                        length_mm=seg_len,
                        mean_radius_mm=None,
                        sweep_deg=0.0,
                        direction=0,
                        points=pts,
                    )
                )
            else:
                # Integrate signed curvature * ds for accurate sweep angle
                step_len = seg_len / max(1, len(indices))
                total_rad = sum(abs(smooth_kappa[i]) * step_len for i in indices)
                sweep_deg = math.degrees(total_rad)
                mean_k = sum(abs(smooth_kappa[i]) for i in indices) / max(1, len(indices))
                mean_r = (1.0 / mean_k) if mean_k > 1e-6 else None
                segments.append(
                    ClassifiedSegment(
                        kind="curve",
                        start_idx=indices[0],
                        end_idx=indices[-1],
                        length_mm=seg_len,
                        mean_radius_mm=mean_r,
                        sweep_deg=sweep_deg,
                        direction=direction,
                        points=pts,
                    )
                )

        return segments

    @staticmethod
    def extract_catalog_parts(
        parts_engine: Any = None,
        system_id: str = "scalextric_sport_132",
        raw_parts: Sequence[dict[str, Any]] | None = None,
    ) -> list[CatalogPartSpec]:
        """Extract discrete straight and curve ``CatalogPartSpec`` entries for ``system_id``."""
        catalog_dicts: list[dict[str, Any]] = []
        if raw_parts is not None:
            catalog_dicts = list(raw_parts)
        elif parts_engine is not None and hasattr(parts_engine, "get_catalog"):
            catalog_dicts = parts_engine.get_catalog({"system_id": system_id})

        if not catalog_dicts:
            catalog_dicts = _build_fallback_parts_for_system(system_id)

        specs: list[CatalogPartSpec] = []
        for part_def in catalog_dicts:
            spec = _part_def_to_spec(part_def)
            if spec is not None and spec.lane_count == 2:
                specs.append(spec)
        return specs

    @staticmethod
    def bin_curve_radius(target_radius_mm: float, available_radii: Sequence[float]) -> float:
        """Map a continuous curve radius to the nearest discrete catalog radius."""
        if not available_radii:
            return target_radius_mm
        return min(available_radii, key=lambda r: abs(r - target_radius_mm))

    @staticmethod
    def _pack_straight_length(
        target_length_mm: float,
        straights: Sequence[CatalogPartSpec],
    ) -> list[CatalogPartSpec]:
        """Pack discrete straight pieces to best match ``target_length_mm``."""
        if not straights or target_length_mm <= 10.0:
            return []

        # Prefer standard modular straights (<= 400mm) before extra-long pieces
        ordered = sorted(
            straights,
            key=lambda s: (1 if s.length_mm > 450.0 else 0, -s.length_mm),
        )
        min_len = min(s.length_mm for s in ordered)
        chosen: list[CatalogPartSpec] = []
        remaining = target_length_mm

        for _ in range(32):
            if remaining < min_len * 0.5:
                break
            best = min(
                ordered,
                key=lambda s: (
                    abs(remaining - s.length_mm)
                    + (5.0 if s.length_mm > remaining + min_len * 0.45 else 0.0)
                ),
            )
            if abs(remaining - best.length_mm) > remaining:
                break
            chosen.append(best)
            remaining -= best.length_mm

        if not chosen:
            chosen.append(min(ordered, key=lambda s: abs(s.length_mm - target_length_mm)))
        return chosen

    @staticmethod
    def _pack_curve_sweep(
        target_sweep_deg: float,
        radius_curves: Sequence[CatalogPartSpec],
    ) -> list[CatalogPartSpec]:
        """Pack discrete curve pieces of a binned radius to match ``target_sweep_deg``."""
        if not radius_curves:
            return []

        ordered = sorted(
            radius_curves,
            key=lambda c: -(c.sweep_angle_deg or 0.0),
        )
        min_sweep = min(c.sweep_angle_deg or 22.5 for c in ordered)
        quantized = max(min_sweep, round(target_sweep_deg / min_sweep) * min_sweep)

        chosen: list[CatalogPartSpec] = []
        remaining = quantized
        for _ in range(32):
            if remaining < min_sweep * 0.5:
                break
            placed = False
            for spec in ordered:
                sw = spec.sweep_angle_deg or min_sweep
                if sw <= remaining + 1e-3:
                    chosen.append(spec)
                    remaining -= sw
                    placed = True
                    break
            if not placed:
                break

        if not chosen:
            chosen.append(ordered[-1])
        return chosen

    @staticmethod
    def _assemble_piece_chain(
        plan: Sequence[tuple[CatalogPartSpec, bool]],
        start_pos: tuple[float, float],
        start_heading_rad: float,
        close_if_within_mm: float = CLOSURE_GAP_TOLERANCE_MM,
        close_angle_deg: float = CLOSURE_ANGLE_TOLERANCE_DEG,
    ) -> tuple[list[FittedPiece], float, float]:
        """Place a sequence of ``(CatalogPartSpec, is_flipped)`` pieces by exact port mating.

        Returns ``(fitted_pieces, closure_gap_mm, closure_angle_deflection_deg)``.
        """
        if not plan:
            return [], 0.0, 0.0

        fitted: list[FittedPiece] = []
        # Target virtual port at start_pos whose outward normal is opposite to start_heading
        cur_pos = start_pos
        cur_normal = (-math.cos(start_heading_rad), -math.sin(start_heading_rad))

        for idx, (spec, is_flipped) in enumerate(plan):
            (tx, ty), rot_deg = compute_mated_transform(
                spec.entry_pos,
                spec.entry_normal,
                cur_pos,
                cur_normal,
                is_flipped=is_flipped,
            )
            instance_id = f"piece_{idx + 1}"
            piece = FittedPiece(
                instance_id=instance_id,
                part_number=spec.part_number,
                name=spec.name,
                system_id=spec.system_id,
                brand_id=spec.brand.lower(),
                position=(tx, ty),
                rotation_deg=rot_deg,
                is_flipped=is_flipped,
                length_mm=spec.length_mm,
                entry_port_id=spec.entry_port_id,
                exit_port_id=spec.exit_port_id,
                lane_count=spec.lane_count,
                part_def=copy.deepcopy(spec.raw_def),
            )

            if fitted:
                prev_piece = fitted[-1]
                prev_piece.connected_ports[prev_piece.exit_port_id] = (
                    piece.instance_id,
                    piece.entry_port_id,
                )
                piece.connected_ports[piece.entry_port_id] = (
                    prev_piece.instance_id,
                    prev_piece.exit_port_id,
                )

            fitted.append(piece)

            # Advance cursor to this piece's exit port
            cur_pos = transform_local_point(
                spec.exit_pos[0],
                spec.exit_pos[1],
                tx,
                ty,
                rot_deg,
                is_flipped=is_flipped,
            )
            cur_normal = transform_local_normal(
                spec.exit_normal[0],
                spec.exit_normal[1],
                rot_deg,
                is_flipped=is_flipped,
            )

        # Evaluate closure between last exit port and first entry port
        first_spec, first_flipped = plan[0]
        first_piece = fitted[0]
        first_entry_pos = transform_local_point(
            first_spec.entry_pos[0],
            first_spec.entry_pos[1],
            first_piece.position[0],
            first_piece.position[1],
            first_piece.rotation_deg,
            is_flipped=first_flipped,
        )
        first_entry_normal = transform_local_normal(
            first_spec.entry_normal[0],
            first_spec.entry_normal[1],
            first_piece.rotation_deg,
            is_flipped=first_flipped,
        )

        gap_mm = math.hypot(cur_pos[0] - first_entry_pos[0], cur_pos[1] - first_entry_pos[1])
        # Mated exit normal should be anti-parallel (-first_entry_normal)
        dot = max(
            -1.0,
            min(
                1.0,
                cur_normal[0] * (-first_entry_normal[0]) + cur_normal[1] * (-first_entry_normal[1]),
            ),
        )
        angle_deflection_deg = math.degrees(math.acos(dot))

        if (
            len(fitted) >= 2
            and gap_mm <= close_if_within_mm
            and angle_deflection_deg <= close_angle_deg
        ):
            last_piece = fitted[-1]
            last_piece.connected_ports[last_piece.exit_port_id] = (
                first_piece.instance_id,
                first_piece.entry_port_id,
            )
            first_piece.connected_ports[first_piece.entry_port_id] = (
                last_piece.instance_id,
                last_piece.exit_port_id,
            )

        return fitted, gap_mm, angle_deflection_deg

    @staticmethod
    def _compute_mean_deviation(
        pieces: Sequence[FittedPiece],
        sketch_points: Sequence[tuple[float, float]],
    ) -> float:
        """Compute average distance (mm) from fitted piece midpoints to the sketch curve."""
        if not pieces or not sketch_points:
            return 0.0

        total_dist = 0.0
        for piece in pieces:
            # Piece world midpoint approximation using ports
            ports = piece.part_def.get("ports", [])
            if isinstance(ports, list) and len(ports) >= 2:
                p0 = ports[0].get("position", {})
                p1 = ports[1].get("position", {})
                w0 = transform_local_point(
                    float(p0.get("x", 0.0)),
                    float(p0.get("y", 0.0)),
                    piece.position[0],
                    piece.position[1],
                    piece.rotation_deg,
                    piece.is_flipped,
                )
                w1 = transform_local_point(
                    float(p1.get("x", 0.0)),
                    float(p1.get("y", 0.0)),
                    piece.position[0],
                    piece.position[1],
                    piece.rotation_deg,
                    piece.is_flipped,
                )
                mx = 0.5 * (w0[0] + w1[0])
                my = 0.5 * (w0[1] + w1[1])
            else:
                mx, my = piece.position

            min_d = min(math.hypot(mx - sx, my - sy) for sx, sy in sketch_points)
            total_dist += min_d

        return total_dist / len(pieces)

    @staticmethod
    def _evaluate_chain_closure(
        plan: Sequence[tuple[CatalogPartSpec, bool]],
        start_pos: tuple[float, float],
        start_heading_rad: float,
    ) -> tuple[float, float]:
        """Fast zero-copy evaluation of ``(closure_gap_mm, angle_deflection_deg)`` for ``plan``."""
        if not plan:
            return 0.0, 0.0

        cur_pos = start_pos
        cur_normal = (-math.cos(start_heading_rad), -math.sin(start_heading_rad))
        first_entry_pos: tuple[float, float] = start_pos
        first_entry_normal: tuple[float, float] = cur_normal

        for idx, (spec, is_flipped) in enumerate(plan):
            (tx, ty), rot_deg = compute_mated_transform(
                spec.entry_pos,
                spec.entry_normal,
                cur_pos,
                cur_normal,
                is_flipped=is_flipped,
            )
            if idx == 0:
                first_entry_pos = transform_local_point(
                    spec.entry_pos[0],
                    spec.entry_pos[1],
                    tx,
                    ty,
                    rot_deg,
                    is_flipped=is_flipped,
                )
                first_entry_normal = transform_local_normal(
                    spec.entry_normal[0],
                    spec.entry_normal[1],
                    rot_deg,
                    is_flipped=is_flipped,
                )
            cur_pos = transform_local_point(
                spec.exit_pos[0],
                spec.exit_pos[1],
                tx,
                ty,
                rot_deg,
                is_flipped=is_flipped,
            )
            cur_normal = transform_local_normal(
                spec.exit_normal[0],
                spec.exit_normal[1],
                rot_deg,
                is_flipped=is_flipped,
            )

        gap_mm = math.hypot(cur_pos[0] - first_entry_pos[0], cur_pos[1] - first_entry_pos[1])
        dot = max(
            -1.0,
            min(
                1.0,
                cur_normal[0] * (-first_entry_normal[0]) + cur_normal[1] * (-first_entry_normal[1]),
            ),
        )
        return gap_mm, math.degrees(math.acos(dot))

    def _optimize_loop_closure(
        self,
        segment_plans: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
        straights: Sequence[CatalogPartSpec],
        start_pos: tuple[float, float],
        start_heading_rad: float,
        curves: Sequence[CatalogPartSpec] = (),
    ) -> list[tuple[CatalogPartSpec, bool]]:
        """A* branch-and-bound reconciliation over straight & curve sectors to close loop."""
        flat = [item for _kind, items in segment_plans for item in items]
        best_gap, best_ang = self._evaluate_chain_closure(flat, start_pos, start_heading_rad)
        if (
            best_gap <= self.closure_gap_tolerance_mm
            and best_ang <= self.closure_angle_tolerance_deg
        ):
            return flat

        straight_indices = [
            i for i, (kind, _items) in enumerate(segment_plans) if kind == "straight"
        ]
        curve_indices = [i for i, (kind, _items) in enumerate(segment_plans) if kind == "curve"]
        if not straight_indices and not curve_indices:
            return flat

        def _clone_state(
            st: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
        ) -> list[tuple[str, list[tuple[CatalogPartSpec, bool]]]]:
            return [(k, list(its)) for k, its in st]

        def _state_sig(
            st: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
        ) -> tuple[tuple[str, ...], ...]:
            return tuple(tuple(f"{sp.part_number}:{int(fl)}" for sp, fl in its) for _k, its in st)

        sorted_straights = sorted(straights, key=lambda s: s.length_mm)
        curves_by_radius: dict[float, list[CatalogPartSpec]] = {}
        for c in curves:
            if c.radius_mm is not None:
                r_key = round(c.radius_mm, 1)
                curves_by_radius.setdefault(r_key, []).append(c)

        best_plan = flat
        counter = 0
        open_heap: list[
            tuple[float, int, int, list[tuple[str, list[tuple[CatalogPartSpec, bool]]]]]
        ] = [(best_gap + 3.0 * best_ang, 0, counter, _clone_state(segment_plans))]
        visited: set[tuple[tuple[str, ...], ...]] = {_state_sig(segment_plans)}

        def _push(
            nxt_state: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]],
            depth: int,
        ) -> None:
            nonlocal best_gap, best_ang, best_plan, counter
            sig = _state_sig(nxt_state)
            if sig in visited:
                return
            visited.add(sig)
            nxt_flat = [it for _k, its in nxt_state for it in its]
            if not nxt_flat:
                return
            g, a = self._evaluate_chain_closure(nxt_flat, start_pos, start_heading_rad)
            if (g + 3.0 * a) < (best_gap + 3.0 * best_ang):
                best_gap, best_ang = g, a
                best_plan = nxt_flat
            counter += 1
            f_score = g + 3.0 * a + depth * 2.5
            heapq.heappush(open_heap, (f_score, depth, counter, nxt_state))

        max_expansions = 36
        expansions = 0
        while open_heap and expansions < max_expansions:
            _f, depth, _cid, state = heapq.heappop(open_heap)
            if (
                best_gap <= self.closure_gap_tolerance_mm
                and best_ang <= self.closure_angle_tolerance_deg
            ):
                break
            if depth >= 3:
                continue
            expansions += 1

            # 1. Straight sector adjustments (add / remove / swap)
            for seg_idx in straight_indices:
                cur_items = state[seg_idx][1]
                for st in sorted_straights:
                    nxt = _clone_state(state)
                    nxt[seg_idx] = ("straight", [*cur_items, (st, False)])
                    _push(nxt, depth + 1)
                if len(cur_items) > 1:
                    nxt = _clone_state(state)
                    nxt[seg_idx] = ("straight", cur_items[:-1])
                    _push(nxt, depth + 1)

            # 2. Opposite straight pair synchronization (ovals, rectangles, dogbones)
            if len(straight_indices) in {2, 4}:
                pairs = (
                    ((straight_indices[0], straight_indices[1]),)
                    if len(straight_indices) == 2
                    else (
                        (straight_indices[0], straight_indices[2]),
                        (straight_indices[1], straight_indices[3]),
                    )
                )
                for i0, i1 in pairs:
                    for src, dst in ((i0, i1), (i1, i0)):
                        nxt = _clone_state(state)
                        nxt[dst] = ("straight", list(state[src][1]))
                        _push(nxt, depth + 1)

            # 3. Curve radius harmonization on final 2 curve sectors
            if curves_by_radius and curve_indices:
                for c_idx in curve_indices[-2:]:
                    cur_c_items = state[c_idx][1]
                    if not cur_c_items:
                        continue
                    total_sw = sum(sp.sweep_angle_deg or 0.0 for sp, _fl in cur_c_items)
                    is_fl = cur_c_items[0][1]
                    for _r_key, r_curves in curves_by_radius.items():
                        repacked = self._pack_curve_sweep(total_sw, r_curves)
                        nxt = _clone_state(state)
                        nxt[c_idx] = ("curve", [(c, is_fl) for c in repacked])
                        _push(nxt, depth + 1)

        return best_plan

    @staticmethod
    def _piece_world_endpoints(
        piece: FittedPiece,
    ) -> tuple[tuple[float, float], tuple[float, float]]:
        """Return ``(entry_world_xy, exit_world_xy)`` for a placed ``FittedPiece``."""
        ports = piece.part_def.get("ports", [])
        if isinstance(ports, list) and len(ports) >= 2:
            p0 = ports[0].get("position", {})
            p1 = ports[1].get("position", {})
            w0 = transform_local_point(
                float(p0.get("x", 0.0)),
                float(p0.get("y", 0.0)),
                piece.position[0],
                piece.position[1],
                piece.rotation_deg,
                piece.is_flipped,
            )
            w1 = transform_local_point(
                float(p1.get("x", 0.0)),
                float(p1.get("y", 0.0)),
                piece.position[0],
                piece.position[1],
                piece.rotation_deg,
                piece.is_flipped,
            )
            return w0, w1
        return piece.position, piece.position

    @classmethod
    def _piece_chain_sample_points(cls, pieces: Sequence[FittedPiece]) -> list[tuple[float, float]]:
        """Return world-space port and midpoint samples for all fitted pieces."""
        pts: list[tuple[float, float]] = []
        for piece in pieces:
            w0, w1 = cls._piece_world_endpoints(piece)
            pts.append(w0)
            pts.append((0.5 * (w0[0] + w1[0]), 0.5 * (w0[1] + w1[1])))
            pts.append(w1)
        return pts

    @classmethod
    def _align_pieces_to_sketch(
        cls,
        pieces: list[FittedPiece],
        sketch_points: Sequence[tuple[float, float]],
    ) -> None:
        """Rigidly align fitted pieces in-place over ``sketch_points`` by bbox center & RMS."""
        if not pieces or not sketch_points:
            return

        sketch_cx, sketch_cy = _bbox_center(sketch_points)
        chain_pts = cls._piece_chain_sample_points(pieces)
        track_cx, track_cy = _bbox_center(chain_pts)

        # Step 1: Translate piece chain so bounding-box centers coincide
        dx = sketch_cx - track_cx
        dy = sketch_cy - track_cy
        for piece in pieces:
            piece.position = (piece.position[0] + dx, piece.position[1] + dy)

        # Step 2: Evaluate small rigid rotations around sketch_cx, sketch_cy to minimize RMS error
        def _rms_error_for_angle(delta_deg: float) -> float:
            rad = math.radians(delta_deg)
            c, s = math.cos(rad), math.sin(rad)
            sq_sum = 0.0
            count = 0
            for piece in pieces:
                w0, w1 = cls._piece_world_endpoints(piece)
                mx = 0.5 * (w0[0] + w1[0]) - sketch_cx
                my = 0.5 * (w0[1] + w1[1]) - sketch_cy
                rx = sketch_cx + mx * c - my * s
                ry = sketch_cy + mx * s + my * c
                min_d2 = min((rx - sx) ** 2 + (ry - sy) ** 2 for sx, sy in sketch_points)
                sq_sum += min_d2
                count += 1
            return math.sqrt(sq_sum / max(1, count))

        best_angle = 0.0
        best_rms = _rms_error_for_angle(0.0)
        for cand_deg in (-12.0, -8.0, -4.0, -2.0, 2.0, 4.0, 8.0, 12.0):
            rms = _rms_error_for_angle(cand_deg)
            if rms + 0.5 < best_rms:
                best_rms = rms
                best_angle = cand_deg

        if abs(best_angle) > 1e-6:
            rad = math.radians(best_angle)
            c, s = math.cos(rad), math.sin(rad)
            for piece in pieces:
                px = piece.position[0] - sketch_cx
                py = piece.position[1] - sketch_cy
                piece.position = (
                    sketch_cx + px * c - py * s,
                    sketch_cy + px * s + py * c,
                )
                piece.rotation_deg = (piece.rotation_deg + best_angle) % 360.0

            # Re-center bounding box after rotation
            new_pts = cls._piece_chain_sample_points(pieces)
            new_cx, new_cy = _bbox_center(new_pts)
            fix_dx = sketch_cx - new_cx
            fix_dy = sketch_cy - new_cy
            for piece in pieces:
                piece.position = (piece.position[0] + fix_dx, piece.position[1] + fix_dy)

    @staticmethod
    def detect_polyline_overpasses(
        points: Sequence[tuple[float, float]],
        closed: bool = True,
        merge_distance_mm: float = 80.0,
    ) -> list[OverpassInfo]:
        """Detect self-intersections and crossing angles along a 2D polyline."""
        n = len(points)
        if n < 4:
            return []
        seg_count = n if closed else n - 1
        found: list[OverpassInfo] = []
        for i in range(seg_count):
            a1 = points[i]
            a2 = points[(i + 1) % n]
            for j in range(i + 2, seg_count):
                if closed and i == 0 and j == seg_count - 1:
                    continue
                b1 = points[j]
                b2 = points[(j + 1) % n]
                hit = _segment_intersection_and_angle(a1, a2, b1, b2)
                if hit is None:
                    continue
                pos, ang = hit
                if any(
                    math.hypot(pos[0] - ov.position[0], pos[1] - ov.position[1]) < merge_distance_mm
                    for ov in found
                ):
                    continue
                found.append(OverpassInfo(position=pos, angle_deg=ang, piece_indices=(i, j)))
        return found

    @classmethod
    def detect_overpasses(
        cls,
        pieces: Sequence[FittedPiece],
        closed: bool = True,
        merge_distance_mm: float = 80.0,
    ) -> list[OverpassInfo]:
        """Detect grade-separated crossover intersections among fitted track pieces."""
        n = len(pieces)
        if n < 4:
            return []
        endpoints = [cls._piece_world_endpoints(p) for p in pieces]
        found: list[OverpassInfo] = []
        for i in range(n):
            a1, a2 = endpoints[i]
            for j in range(i + 2, n):
                if closed and i == 0 and j == n - 1:
                    continue
                b1, b2 = endpoints[j]
                hit = _segment_intersection_and_angle(a1, a2, b1, b2)
                if hit is None:
                    continue
                pos, ang = hit
                if any(
                    math.hypot(pos[0] - ov.position[0], pos[1] - ov.position[1]) < merge_distance_mm
                    for ov in found
                ):
                    continue
                found.append(OverpassInfo(position=pos, angle_deg=ang, piece_indices=(i, j)))
        return found

    @staticmethod
    def check_space_conformance(
        sketch_points: Sequence[tuple[float, float]],
        space_bounds: tuple[float, float, float, float] | None,
        profile: SystemGeometryProfile | None = None,
        min_catalog_radius_mm: float | None = None,
        segments: Sequence[ClassifiedSegment] = (),
        suppress_tight_turn_warning: bool = False,
    ) -> str | None:
        """Return a dynamic, system-aware notice if sketch exceeds space or min curve radius."""
        if not sketch_points:
            return None
        exceeds_space = stroke_exceeds_space_bounds(sketch_points, space_bounds)
        effective_min_r = (
            profile.min_curve_radius_mm
            if profile is not None
            else (min_catalog_radius_mm if min_catalog_radius_mm is not None else 100.0)
        )
        too_tight = not suppress_tight_turn_warning and any(
            seg.kind == "curve"
            and seg.sweep_deg >= 30.0
            and seg.mean_radius_mm is not None
            and seg.mean_radius_mm < effective_min_r * 0.85
            for seg in segments
        )
        if not exceeds_space and not too_tight:
            return None
        if profile is None:
            profile = SystemGeometryProfile(
                system_id="custom",
                brand_name="active track system",
                system_name="active track system",
                min_curve_radius_mm=effective_min_r,
                min_curve_label=f"{round(effective_min_r)} mm",
                roadbed_width_mm=100.0,
                curve_radii_mm=(effective_min_r,),
                straight_lengths_mm=(),
                default_curve_radius_mm=effective_min_r,
            )
        return build_conformance_notice(exceeds_space, too_tight, profile)

    def snap(
        self,
        spline_points: Sequence[tuple[float, float]],
        system_id: str = "scalextric_sport_132",
        closed: bool = True,
        parts_engine: Any = None,
        raw_parts: Sequence[dict[str, Any]] | None = None,
        tolerance: float | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
        space_bounds: tuple[float, float, float, float] | None = None,
    ) -> SolverResult:
        """Explicit on-demand entry point to snap a sketched curve to modular track."""
        return self.solve_layout(
            spline_points=spline_points,
            system_id=system_id,
            closed=closed,
            parts_engine=parts_engine,
            raw_parts=raw_parts,
            tolerance=tolerance,
            progress_callback=progress_callback,
            space_bounds=space_bounds,
        )

    def solve_layout(
        self,
        spline_points: Sequence[tuple[float, float]],
        system_id: str = "scalextric_sport_132",
        closed: bool = True,
        parts_engine: Any = None,
        raw_parts: Sequence[dict[str, Any]] | None = None,
        tolerance: float | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
        space_bounds: tuple[float, float, float, float] | None = None,
    ) -> SolverResult:
        """Fit discrete catalog track pieces along ``spline_points``."""
        if tolerance is not None:
            self.tolerance = tolerance

        def _report(pct: int, msg: str) -> None:
            if progress_callback is not None:
                progress_callback(max(0, min(100, int(pct))), msg)

        _report(5, "Loading track catalog...")
        specs = self.extract_catalog_parts(
            parts_engine=parts_engine,
            system_id=system_id,
            raw_parts=raw_parts,
        )
        straights = [s for s in specs if s.is_straight]
        curves = [s for s in specs if not s.is_straight and s.radius_mm is not None]

        profile = resolve_system_geometry(system_id, specs, parts_engine=parts_engine)
        brand = profile.brand_name
        resolved_system = profile.system_id
        sketch_len = _polyline_length(spline_points, closed=closed)

        if len(spline_points) < 3 or not specs:
            _report(0, "Draw a closed track loop with Pen (P), then click Snap.")
            return SolverResult(
                pieces=[],
                is_closed=False,
                gap_mm=0.0,
                angle_deflection_deg=0.0,
                fitted_length_mm=0.0,
                sketch_length_mm=sketch_len,
                mean_deviation_mm=0.0,
                bom=[],
                system_id=resolved_system,
                brand=brand,
                segments=[],
                overpasses=[],
            )

        _report(20, "Phase 1: Resampling & curvature profiling...")
        resampled = self.resample_spline(spline_points, closed=closed)
        samples = self.compute_curvature_profile(resampled, closed=closed)
        eff_straight_thresh = self.straight_kappa_threshold * (0.75 + 0.75 * self._tolerance)
        segments = self.classify_segments(
            samples,
            closed=closed,
            straight_kappa_threshold=eff_straight_thresh,
        )

        if not segments:
            _report(0, "Draw a closed track loop with Pen (P), then click Snap.")
            return SolverResult(
                pieces=[],
                is_closed=False,
                gap_mm=0.0,
                angle_deflection_deg=0.0,
                fitted_length_mm=0.0,
                sketch_length_mm=sketch_len,
                mean_deviation_mm=0.0,
                bom=[],
                system_id=resolved_system,
                brand=brand,
                segments=[],
                overpasses=[],
            )

        available_radii = list(profile.curve_radii_mm)
        min_catalog_r = profile.min_curve_radius_mm
        track_w = profile.roadbed_width_mm

        # Bounding Box & Scale Protection: reject loops smaller than minimum physical turning radius
        if closed:
            sk_min_x, sk_min_y, sk_max_x, sk_max_y = _bbox_extents(spline_points)
            sk_w = sk_max_x - sk_min_x
            sk_h = sk_max_y - sk_min_y
            min_centerline_diam = 2.0 * min_catalog_r
            if min(sk_w, sk_h) < min_centerline_diam * 0.70:
                min_outer_h = round(min_centerline_diam + track_w)
                min_outer_w = round(min_outer_h * 2.0)
                too_small_msg = (
                    f"⚠️ Drawn loop is too small for {brand} minimum turning radius "
                    f"({profile.min_curve_label}; requires at least "
                    f"{min_outer_w} x {min_outer_h} mm). "
                    "Please draw a larger circuit or choose a smaller scale (e.g. HO 1:64)."
                )
                _report(100, "Circuit too small for minimum radius")
                return SolverResult(
                    pieces=[],
                    is_closed=False,
                    gap_mm=0.0,
                    angle_deflection_deg=0.0,
                    fitted_length_mm=0.0,
                    sketch_length_mm=sketch_len,
                    mean_deviation_mm=0.0,
                    bom=[],
                    system_id=resolved_system,
                    brand=brand,
                    segments=segments,
                    overpasses=[],
                    success=False,
                    track_set=None,
                    failure_reason=too_small_msg,
                )

        # Classify circuit topology prior to space conformance & discretization
        raw_topology = classify_topology(resampled, closed=closed)
        suppress_tight_warn = (
            raw_topology.topology_type == TOPOLOGY_OVAL
            and raw_topology.minor_extent_mm >= 2.0 * min_catalog_r * 0.85
        )
        scale_notice = self.check_space_conformance(
            spline_points,
            space_bounds=space_bounds,
            profile=profile,
            segments=segments,
            suppress_tight_turn_warning=suppress_tight_warn,
        )

        # Constrain target sketch extents and max curve radius strictly when exceeding space bounds
        fit_points = list(resampled)
        max_allowed_radius: float | None = None
        max_space_w: float | None = None
        max_space_h: float | None = None
        if space_bounds is not None:
            b_min_x, b_min_y, b_max_x, b_max_y = space_bounds
            s_min_x, s_min_y, s_max_x, s_max_y = _bbox_extents(fit_points)
            sw = max(1.0, s_max_x - s_min_x)
            sh = max(1.0, s_max_y - s_min_y)
            bw = max(100.0, (b_max_x - b_min_x) - track_w)
            bh = max(100.0, (b_max_y - b_min_y) - track_w)
            max_space_w = bw
            max_space_h = bh
            max_allowed_radius = 0.5 * min(bw, bh)
            if stroke_exceeds_space_bounds(spline_points, space_bounds) or sw > bw or sh > bh:
                scale_factor = min(bw / sw, bh / sh)
                bcx = 0.5 * (b_min_x + b_max_x)
                bcy = 0.5 * (b_min_y + b_max_y)
                scx = 0.5 * (s_min_x + s_max_x)
                scy = 0.5 * (s_min_y + s_max_y)
                fit_points = self.resample_spline(
                    [
                        (bcx + (x - scx) * scale_factor, bcy + (y - scy) * scale_factor)
                        for x, y in fit_points
                    ],
                    closed=closed,
                    interval_mm=SMOOTH_RESAMPLE_INTERVAL_MM,
                )
                samples = self.compute_curvature_profile(fit_points, closed=closed)
                segments = self.classify_segments(
                    samples,
                    closed=closed,
                    straight_kappa_threshold=eff_straight_thresh,
                )

        if max_allowed_radius is not None and available_radii:
            fitting_radii = [r for r in available_radii if r <= max_allowed_radius]
            if fitting_radii:
                available_radii = fitting_radii

        topology = classify_topology(fit_points, closed=closed)

        # Intent-Recognition Fast Path: Symmetric Loop Harmonization for Oval Topology
        fitted_pieces: list[FittedPiece] = []
        gap_mm = 0.0
        angle_deflection_deg = 0.0
        used_symmetric_oval = False

        if closed and topology.topology_type == TOPOLOGY_OVAL:
            _report(45, "Phase 2: Symmetric Oval topology snapping...")
            oval_synth = synthesize_symmetric_oval(
                topology=topology,
                sketch_points=fit_points,
                straights=straights,
                curves=curves,
                available_radii=available_radii,
                max_width_mm=max_space_w,
                max_height_mm=max_space_h,
            )
            if oval_synth is not None:
                oval_plan, oval_start_pos, oval_heading = oval_synth
                cand_pieces, cand_gap, cand_ang = self._assemble_piece_chain(
                    oval_plan,
                    oval_start_pos,
                    oval_heading,
                    self.closure_gap_tolerance_mm,
                    self.closure_angle_tolerance_deg,
                )
                if (
                    len(cand_pieces) >= 2
                    and cand_gap <= self.closure_gap_tolerance_mm
                    and cand_ang <= self.closure_angle_tolerance_deg
                ):
                    fitted_pieces = cand_pieces
                    gap_mm = cand_gap
                    angle_deflection_deg = cand_ang
                    used_symmetric_oval = True

        if not used_symmetric_oval:
            # Anchor assembly from the longest straightaway sector when available
            if closed and len(segments) > 1:
                straight_segs = [
                    (idx, seg.length_mm)
                    for idx, seg in enumerate(segments)
                    if seg.kind == "straight"
                ]
                if straight_segs:
                    anchor_idx = max(straight_segs, key=lambda pair: pair[1])[0]
                    if anchor_idx > 0:
                        segments = segments[anchor_idx:] + segments[:anchor_idx]

            # Build initial segment plans
            segment_plans: list[tuple[str, list[tuple[CatalogPartSpec, bool]]]] = []
            curve_meta: list[tuple[int, int, float, list[CatalogPartSpec]]] = []

            total_segs = max(1, len(segments))
            for seg_idx, seg in enumerate(segments):
                _report(
                    25 + int(35 * (seg_idx + 1) / total_segs),
                    f"Phase 1 path tracing step {seg_idx + 1}/{total_segs}...",
                )
                if seg.kind == "straight":
                    packed = self._pack_straight_length(seg.length_mm, straights)
                    segment_plans.append(("straight", [(p, False) for p in packed]))
                else:
                    target_r = (
                        seg.mean_radius_mm
                        if seg.mean_radius_mm is not None
                        else profile.default_curve_radius_mm
                    )
                    # Loose creative flow slightly prefers larger, smoother radii
                    adjusted_r = target_r * (1.0 + 0.12 * self._tolerance)
                    binned_r = self.bin_curve_radius(adjusted_r, available_radii)
                    radius_curves = [
                        c
                        for c in curves
                        if c.radius_mm is not None and abs(c.radius_mm - binned_r) < 1.0
                    ]
                    packed_curves = self._pack_curve_sweep(seg.sweep_deg, radius_curves)
                    # Standard curve parts sweep CCW (+1); flip for CW (-1)
                    is_flipped = seg.direction < 0
                    segment_plans.append(("curve", [(c, is_flipped) for c in packed_curves]))
                    curve_meta.append((seg_idx, seg.direction, seg.sweep_deg, radius_curves))

            # For closed loops, normalize total signed sweep to +/- 360 deg (or 0 deg for figure-8)
            if closed and curve_meta:
                total_signed_sweep = sum(
                    (1.0 if not flipped else -1.0) * (spec.sweep_angle_deg or 0.0)
                    for kind, items in segment_plans
                    if kind == "curve"
                    for spec, flipped in items
                )
                if abs(total_signed_sweep) < 180.0:
                    target_total = 0.0
                else:
                    target_total = 360.0 if total_signed_sweep >= 0.0 else -360.0
                diff = target_total - total_signed_sweep

                # Adjust curve segments using their smallest sweep increment until diff ~ 0
                for _ in range(16):
                    if abs(diff) < 1.0:
                        break
                    adjusted = False
                    for seg_idx, direction, _raw_sweep, radius_curves in curve_meta:
                        if not radius_curves:
                            continue
                        smallest = min(radius_curves, key=lambda c: c.sweep_angle_deg or 90.0)
                        step = smallest.sweep_angle_deg or 22.5
                        is_flipped = direction < 0
                        signed_step = step if not is_flipped else -step
                        if (diff > 0 and signed_step > 0) or (diff < 0 and signed_step < 0):
                            if abs(diff) >= step * 0.5:
                                segment_plans[seg_idx][1].append((smallest, is_flipped))
                                diff -= signed_step
                                adjusted = True
                                break
                        elif len(segment_plans[seg_idx][1]) > 1 and abs(diff) >= step * 0.5:
                            segment_plans[seg_idx][1].pop()
                            diff += signed_step
                            adjusted = True
                            break
                    if not adjusted:
                        break

            # Determine starting pose from the first segment's first sample
            first_seg = segments[0]
            start_sample = samples[first_seg.start_idx]
            start_pos = (start_sample.x, start_sample.y)
            start_heading = start_sample.theta_rad

            _report(70, "Phase 2: Optimizing loop closure...")
            if closed:
                final_plan = self._optimize_loop_closure(
                    segment_plans,
                    straights,
                    start_pos,
                    start_heading,
                    curves=curves,
                )
            else:
                final_plan = [item for _kind, items in segment_plans for item in items]

            fitted_pieces, gap_mm, angle_deflection_deg = self._assemble_piece_chain(
                final_plan,
                start_pos,
                start_heading,
                self.closure_gap_tolerance_mm,
                self.closure_angle_tolerance_deg,
            )

        is_closed_loop = (
            closed
            and len(fitted_pieces) >= 2
            and gap_mm <= self.closure_gap_tolerance_mm
            and angle_deflection_deg <= self.closure_angle_tolerance_deg
        )

        # Strict Closed-Circuit Gate: never output unclosed or runaway tracks for closed loops
        if closed and not is_closed_loop:
            failure_msg = (
                f"⚠️ Could not find a closed circuit matching this sketch "
                f"(Gap: Δd = {gap_mm:.1f} mm, Δθ = {angle_deflection_deg:.1f}°). "
                f"The drawn turns may be too tight for {brand} track radii, or the loop "
                "proportions could not be closed. Try smoothing your corners or adjusting "
                "the Sketch Adherence slider."
            )
            _report(100, "Could not close circuit within tolerance")
            return SolverResult(
                pieces=[],
                is_closed=False,
                gap_mm=gap_mm,
                angle_deflection_deg=angle_deflection_deg,
                fitted_length_mm=0.0,
                sketch_length_mm=sketch_len,
                mean_deviation_mm=0.0,
                bom=[],
                system_id=resolved_system,
                brand=brand,
                segments=segments,
                overpasses=[],
                open_gap_endpoints=None,
                scale_notice=scale_notice,
                success=False,
                track_set=None,
                failure_reason=failure_msg,
            )

        _report(88, "Phase 3: Aligning track in-place & detecting overpasses...")
        self._align_pieces_to_sketch(fitted_pieces, fit_points)
        overpasses = self.detect_overpasses(fitted_pieces, closed=closed)

        fitted_len = sum(p.length_mm for p in fitted_pieces)
        mean_dev = self._compute_mean_deviation(fitted_pieces, resampled)

        # Build BOM
        counts = Counter(p.part_number for p in fitted_pieces)
        meta_by_sku = {p.part_number: (p.name, p.length_mm) for p in fitted_pieces}
        bom = [
            BomItem(
                part_number=sku,
                name=meta_by_sku[sku][0],
                quantity=qty,
                unit_length_mm=meta_by_sku[sku][1],
            )
            for sku, qty in sorted(counts.items())
        ]

        piece_summary = format_piece_summary(fitted_pieces)
        _report(100, f"Generated {len(fitted_pieces)} pcs ({fitted_len / 1000.0:.2f}m)")
        result = SolverResult(
            pieces=fitted_pieces,
            is_closed=is_closed_loop,
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deflection_deg,
            fitted_length_mm=fitted_len,
            sketch_length_mm=sketch_len,
            mean_deviation_mm=mean_dev,
            bom=bom,
            system_id=resolved_system,
            brand=brand,
            segments=segments,
            overpasses=overpasses,
            open_gap_endpoints=None,
            scale_notice=scale_notice,
            success=is_closed_loop,
            track_set=None,
            failure_reason=None,
            topology_type=topology.topology_type,
            topology_label=topology.topology_label,
            piece_summary=piece_summary,
        )
        if is_closed_loop:
            result.track_set = result.to_track_set_dict(name="Sketched Track Layout")
        return result
