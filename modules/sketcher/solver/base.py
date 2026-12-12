"""Shared solver contracts, 2-lane catalog extraction, port mating, and SolverWorker QThread."""

from __future__ import annotations

import abc
import copy
import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from modules.sketcher.config import SketcherSolverConfig
from modules.sketcher.items import bbox_center, polyline_length
from modules.sketcher.solver.preprocessor import SketcherPreprocessor, extract_system_metrics
from modules.track_designer.models import (
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)

STRATEGY_SECTIONAL = "sectional"
STRATEGY_CONTINUOUS = "continuous"
DEFAULT_MAX_GAP_MM = 15.0
DEFAULT_MAX_ANGLE_DEG = 5.0


@dataclass(frozen=True)
class CatalogPartSpec:
    """Normalized discrete 2-lane straight or curve track piece from ``parts_manager``."""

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


@dataclass
class FittedPiece:
    """A discrete catalog piece placed by a solver with exact world pose and port links."""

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
class BomItem:
    """Bill of Materials entry for a solved layout."""

    part_number: str
    name: str
    quantity: int
    unit_length_mm: float


def _is_digital_only_system_types(raw_types: Any) -> bool:
    """Return True when ``raw_types`` declares ``'digital'`` without analog/analogue."""
    if not isinstance(raw_types, list) or not raw_types:
        return False
    normalized = {str(item).strip().lower() for item in raw_types if str(item).strip()}
    return "digital" in normalized and "analog" not in normalized and "analogue" not in normalized


def resolve_generated_track_mode(
    system_id: str,
    pieces: Sequence[FittedPiece] = (),
    parts_engine: Any = None,
) -> str:
    """Resolve default ``track_mode`` (``'digital'`` if digital-only, else ``'analog'``)."""
    if parts_engine is not None and system_id:
        sys_def: Any = None
        if hasattr(parts_engine, "get_system"):
            sys_def = parts_engine.get_system(system_id)
        elif hasattr(parts_engine, "list_systems"):
            for candidate in parts_engine.list_systems():
                if (
                    isinstance(candidate, dict)
                    and str(candidate.get("system_id") or "").strip() == system_id
                ):
                    sys_def = candidate
                    break
        if isinstance(sys_def, dict) and _is_digital_only_system_types(sys_def.get("system_types")):
            return "digital"

    for piece in pieces:
        pdef: Any = piece.part_def if isinstance(piece.part_def, dict) and piece.part_def else None
        if pdef is None and parts_engine is not None and hasattr(parts_engine, "get_part"):
            pdef = parts_engine.get_part(piece.part_number)
        if isinstance(pdef, dict) and _is_digital_only_system_types(pdef.get("system_types")):
            return "digital"

    return "analog"


@dataclass
class SolverResult:
    """Complete output of ``BaseSolver.solve()`` enforcing the Strict Closed-Circuit Invariant."""

    success: bool
    is_closed: bool
    pieces: list[FittedPiece]
    bom: list[BomItem]
    gap_mm: float
    angle_deflection_deg: float
    fitted_length_mm: float
    sketch_length_mm: float
    mean_deviation_mm: float
    system_id: str
    brand: str
    strategy: str
    failure_reason: str | None = None
    track_set: dict[str, Any] | None = None

    def to_track_set_dict(
        self,
        name: str = "Sketched Track Layout",
        space_underlay_path: str | None = None,
        *,
        track_mode: str = "analog",
        flow_direction: str = "forward",
    ) -> dict[str, Any]:
        """Serialize into a Tier 5 Track Designer / TrackSet JSON payload."""
        resolved_mode = "digital" if str(track_mode).strip().lower() == "digital" else "analog"
        resolved_flow = "reverse" if str(flow_direction).strip().lower() == "reverse" else "forward"
        return {
            "schema_version": "1.0",
            "entity_type": "track_set",
            "name": name,
            "brand": self.brand,
            "system_id": self.system_id,
            "metadata": {
                "track_mode": resolved_mode,
                "flow_direction": resolved_flow,
            },
            "space_underlay_path": space_underlay_path,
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
                "strategy": self.strategy,
            },
        }


def _make_straight_def(
    part_number: str,
    name: str,
    length_mm: float,
    width_mm: float,
    brand: str,
    system_id: str,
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


def _make_curve_def(
    part_number: str,
    name: str,
    radius_mm: float,
    sweep_deg: float,
    width_mm: float,
    brand: str,
    system_id: str,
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

    return {
        "part_number": part_number,
        "name": name,
        "brand": brand,
        "system_id": system_id,
        "category": "Curve",
        "surface": {
            "boundary_polygon": poly,
            "width_mm": width_mm,
            "length_mm": round(radius_mm * sweep_rad, 2),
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
                "normal": {"dx": -math.sin(sweep_rad), "dy": math.cos(sweep_rad)},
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


def _fallback_parts_for_system(system_id: str) -> list[dict[str, Any]]:
    sid = (system_id or "scalextric_sport_132").strip().lower()
    if "afx" in sid or "ho" in sid:
        return [
            _make_straight_def(
                "AFX-70600", '15" Straight (381.0 mm)', 381.0, 76.2, "Tomy AFX", sid
            ),
            _make_straight_def("AFX-70601", '9" Straight (228.6 mm)', 228.6, 76.2, "Tomy AFX", sid),
            _make_straight_def("AFX-70602", '6" Straight (152.4 mm)', 152.4, 76.2, "Tomy AFX", sid),
            _make_straight_def("AFX-70604", '3" Straight (76.2 mm)', 76.2, 76.2, "Tomy AFX", sid),
            _make_curve_def("AFX-70606", '6" Radius Turn 45°', 133.35, 45.0, 76.2, "Tomy AFX", sid),
            _make_curve_def("AFX-70603", '9" Radius Turn 45°', 209.55, 45.0, 76.2, "Tomy AFX", sid),
            _make_curve_def("AFX-70607", '9" Radius Turn 90°', 209.55, 90.0, 76.2, "Tomy AFX", sid),
            _make_curve_def(
                "AFX-70608", '12" Radius Turn 45°', 285.75, 45.0, 76.2, "Tomy AFX", sid
            ),
            _make_curve_def(
                "AFX-70609", '15" Radius Turn 45°', 361.95, 45.0, 76.2, "Tomy AFX", sid
            ),
        ]
    if "carrera_go" in sid or "143" in sid:
        return [
            _make_straight_def("61602", "Standard Straight 342mm", 342.0, 114.0, "Carrera", sid),
            _make_straight_def("61603", "1/3 Straight 114mm", 114.0, 114.0, "Carrera", sid),
            _make_straight_def("61658", "Short Straight 100mm", 100.0, 114.0, "Carrera", sid),
            _make_curve_def("61609", "Curve R1 90°", 171.0, 90.0, 114.0, "Carrera", sid),
            _make_curve_def("61610", "Curve R1 45°", 171.0, 45.0, 114.0, "Carrera", sid),
            _make_curve_def("61617", "Curve R2 45°", 285.0, 45.0, 114.0, "Carrera", sid),
            _make_curve_def("61616", "Curve R3 45°", 399.0, 45.0, 114.0, "Carrera", sid),
        ]
    if "carrera" in sid:
        return [
            _make_straight_def("20509", "Standard Straight 345mm", 345.0, 198.0, "Carrera", sid),
            _make_straight_def("20611", "1/3 Straight 115mm", 115.0, 198.0, "Carrera", sid),
            _make_straight_def("20612", "1/4 Straight 86mm", 86.0, 198.0, "Carrera", sid),
            _make_curve_def("20571", "Curve 1/60°", 299.5, 60.0, 198.0, "Carrera", sid),
            _make_curve_def("20577", "Curve 1/30°", 299.5, 30.0, 198.0, "Carrera", sid),
            _make_curve_def("20572", "Curve 2/30°", 497.5, 30.0, 198.0, "Carrera", sid),
            _make_curve_def("20573", "Curve 3/30°", 695.5, 30.0, 198.0, "Carrera", sid),
        ]
    return [
        _make_straight_def("C8205", "Standard Straight 350mm", 350.0, 156.0, "Scalextric", sid),
        _make_straight_def("C8207", "Half Straight 175mm", 175.0, 156.0, "Scalextric", sid),
        _make_straight_def("C8200", "Quarter Straight 87.5mm", 87.5, 156.0, "Scalextric", sid),
        _make_straight_def("C8236 (T)", "Short Straight 78mm", 78.0, 156.0, "Scalextric", sid),
        _make_curve_def("C8202 (K)", "R1 Curve 45°", 136.0, 45.0, 156.0, "Scalextric", sid),
        _make_curve_def("C8278 (V)", "R1 Curve 22.5°", 136.0, 22.5, 156.0, "Scalextric", sid),
        _make_curve_def("C8206 (C)", "R2 Curve 45°", 292.0, 45.0, 156.0, "Scalextric", sid),
        _make_curve_def("C8529 (CF)", "R2 Curve 90°", 292.0, 90.0, 156.0, "Scalextric", sid),
        _make_curve_def("C8204 (N)", "R3 Curve 22.5°", 448.0, 22.5, 156.0, "Scalextric", sid),
        _make_curve_def("C8235 (S)", "R4 Curve 22.5°", 604.0, 22.5, 156.0, "Scalextric", sid),
    ]


def infer_lane_count(part_def: dict[str, Any]) -> int:
    """Infer physical lane count for the Universal 2-Lane Rule."""
    explicit = part_def.get("lane_count", part_def.get("lanes"))
    if isinstance(explicit, int) and explicit > 0:
        return explicit

    blob = f"{part_def.get('name', '')} {part_def.get('description', '')}".lower()
    if any(tok in blob for tok in ("single-lane", "single lane", "1-lane", "1 lane", "pit lane")):
        return 1
    if any(tok in blob for tok in ("4-lane", "4 lane", "four-lane")):
        return 4
    if any(tok in blob for tok in ("3-lane", "3 lane", "three-lane")):
        return 3

    ports = part_def.get("ports", [])
    if isinstance(ports, list):
        counts = [
            len(p["terminals"])
            for p in ports
            if isinstance(p, dict) and isinstance(p.get("terminals"), list) and p["terminals"]
        ]
        if counts:
            return min(counts)

    slots = part_def.get("slots", [])
    if isinstance(slots, list) and slots:
        return len(slots)
    return 2


def extract_2lane_catalog_parts(
    system_id: str,
    parts_engine: Any = None,
    raw_parts: Sequence[dict[str, Any]] | None = None,
) -> list[CatalogPartSpec]:
    """Extract strictly 2-lane straight and curve ``CatalogPartSpec`` entries for ``system_id``."""
    catalog: list[dict[str, Any]] = []
    if raw_parts is not None:
        catalog = list(raw_parts)
    elif parts_engine is not None and hasattr(parts_engine, "get_catalog"):
        catalog = parts_engine.get_catalog({"system_id": system_id})

    if not catalog:
        catalog = _fallback_parts_for_system(system_id)

    specs: list[CatalogPartSpec] = []
    for part_def in catalog:
        cat_raw = str(part_def.get("category", "")).strip().lower()
        if cat_raw not in {"straight", "straights", "curve", "curves"}:
            continue
        lane_count = infer_lane_count(part_def)
        if lane_count != 2:
            continue
        ports = part_def.get("ports", [])
        surface = part_def.get("surface", {})
        if not (isinstance(ports, list) and len(ports) == 2 and isinstance(surface, dict)):
            continue
        length_mm = float(surface.get("length_mm") or 0.0)
        if length_mm <= 1.0:
            continue
        width_mm = float(surface.get("width_mm") or 100.0)
        p0, p1 = ports[0], ports[1]
        if not (isinstance(p0, dict) and isinstance(p1, dict)):
            continue
        pos0, nrm0 = p0.get("position", {}), p0.get("normal", {})
        pos1, nrm1 = p1.get("position", {}), p1.get("normal", {})
        is_straight = cat_raw in {"straight", "straights"}
        sweep_deg: float | None = None
        radius_mm: float | None = None
        if not is_straight:
            raw_sw = surface.get("sweep_angle_deg")
            if raw_sw is None:
                continue
            sweep_deg = abs(float(raw_sw))
            if sweep_deg < 1.0:
                continue
            slots = part_def.get("slots", [])
            arc_r = [
                float(s["geometry"]["radius"])
                for s in slots
                if isinstance(s, dict)
                and isinstance(s.get("geometry"), dict)
                and s["geometry"].get("type") == "arc"
                and float(s["geometry"].get("radius") or 0.0) > 1.0
            ]
            radius_mm = (
                (sum(arc_r) / len(arc_r)) if arc_r else (length_mm / math.radians(sweep_deg))
            )

        specs.append(
            CatalogPartSpec(
                part_number=str(part_def.get("part_number", "")),
                name=str(part_def.get("name", "")),
                brand=str(part_def.get("brand", "")),
                system_id=str(part_def.get("system_id", system_id)),
                category="Straight" if is_straight else "Curve",
                is_straight=is_straight,
                length_mm=length_mm,
                radius_mm=radius_mm,
                sweep_angle_deg=sweep_deg,
                width_mm=width_mm,
                entry_port_id=str(p0.get("port_id", "PORT_A")),
                exit_port_id=str(p1.get("port_id", "PORT_B")),
                entry_pos=(float(pos0.get("x", 0.0)), float(pos0.get("y", 0.0))),
                entry_normal=(float(nrm0.get("dx", 0.0)), float(nrm0.get("dy", -1.0))),
                exit_pos=(float(pos1.get("x", 0.0)), float(pos1.get("y", length_mm))),
                exit_normal=(float(nrm1.get("dx", 0.0)), float(nrm1.get("dy", 1.0))),
                lane_count=2,
                raw_def=copy.deepcopy(part_def),
            )
        )
    return specs


def resample_closed_loop(
    points: Sequence[tuple[float, float]],
    step_mm: float = 20.0,
) -> list[tuple[float, float]]:
    """Resample a closed loop at uniform arc-length intervals."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 3:
        return pts
    ring = [*pts, pts[0]]
    cum = [0.0]
    for i in range(1, len(ring)):
        cum.append(cum[-1] + math.hypot(ring[i][0] - ring[i - 1][0], ring[i][1] - ring[i - 1][1]))
    total = cum[-1]
    if total <= 1e-6:
        return [pts[0]]
    count = max(12, round(total / max(5.0, step_mm)))
    out: list[tuple[float, float]] = []
    seg_idx = 0
    for i in range(count):
        target = (i / count) * total
        while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < target:
            seg_idx += 1
        span = cum[seg_idx + 1] - cum[seg_idx]
        frac = 0.0 if span <= 1e-9 else max(0.0, min(1.0, (target - cum[seg_idx]) / span))
        x = ring[seg_idx][0] + (ring[seg_idx + 1][0] - ring[seg_idx][0]) * frac
        y = ring[seg_idx][1] + (ring[seg_idx + 1][1] - ring[seg_idx][1]) * frac
        out.append((x, y))
    return out


def solve_straight_knapsack(
    target_mm: float,
    straights: Sequence[CatalogPartSpec],
    max_pieces: int = 14,
) -> list[CatalogPartSpec]:
    """Find optimal combination of standard straight pieces closest to ``target_mm``."""
    if not straights or target_mm <= 5.0:
        return []
    by_len: dict[float, CatalogPartSpec] = {}
    for st in sorted(straights, key=lambda s: (1 if s.length_mm > 450.0 else 0, s.part_number)):
        key = round(st.length_mm, 2)
        if key not in by_len:
            by_len[key] = st
    cands = sorted(by_len.values(), key=lambda s: -s.length_mm)
    min_len = min(c.length_mm for c in cands)
    if target_mm < min_len * 0.45:
        return []

    best_score = float("inf")
    best_combo: list[CatalogPartSpec] = []

    def _dfs(idx: int, cur: list[CatalogPartSpec], total: float) -> None:
        nonlocal best_score, best_combo
        score = abs(total - target_mm) + 0.35 * len(cur)
        if cur and score < best_score:
            best_score = score
            best_combo = list(cur)
        if idx >= len(cands) or len(cur) >= max_pieces or total >= target_mm + min_len * 0.5:
            return
        spec = cands[idx]
        max_add = max(0, min(max_pieces - len(cur), int((target_mm - total) / spec.length_mm) + 1))
        for count in range(max_add, -1, -1):
            if count:
                cur.extend([spec] * count)
            _dfs(idx + 1, cur, total + count * spec.length_mm)
            if count:
                del cur[-count:]

    _dfs(0, [], 0.0)
    return best_combo


def pack_exact_sweep(
    target_deg: float,
    radius_curves: Sequence[CatalogPartSpec],
) -> list[CatalogPartSpec] | None:
    """Pack curves of a single radius to sum exactly to ``target_deg``."""
    if not radius_curves:
        return None
    ordered = sorted(radius_curves, key=lambda c: -(c.sweep_angle_deg or 0.0))
    chosen: list[CatalogPartSpec] = []
    rem = float(target_deg)
    for _ in range(32):
        if abs(rem) <= 0.05:
            return chosen
        placed = False
        for spec in ordered:
            sw = spec.sweep_angle_deg or 0.0
            if sw > 0.5 and sw <= rem + 0.05:
                chosen.append(spec)
                rem -= sw
                placed = True
                break
        if not placed:
            return None
    return chosen if abs(rem) <= 0.05 else None


def evaluate_chain_closure(
    plan: Sequence[tuple[CatalogPartSpec, bool]],
    start_pos: tuple[float, float],
    start_heading_rad: float,
) -> tuple[float, float]:
    """Zero-copy evaluation of ``(gap_mm, angle_deflection_deg)`` for ``plan``."""
    if not plan:
        return 0.0, 0.0
    cur_pos = start_pos
    cur_normal = (math.cos(start_heading_rad), math.sin(start_heading_rad))
    first_pos = start_pos
    first_normal = cur_normal
    for idx, (spec, is_flipped) in enumerate(plan):
        (tx, ty), rot_deg = compute_mated_transform(
            spec.entry_pos,
            spec.entry_normal,
            cur_pos,
            cur_normal,
            is_flipped=is_flipped,
        )
        if idx == 0:
            first_pos = transform_local_point(
                spec.entry_pos[0], spec.entry_pos[1], tx, ty, rot_deg, is_flipped=is_flipped
            )
            first_normal = transform_local_normal(
                spec.entry_normal[0], spec.entry_normal[1], rot_deg, is_flipped=is_flipped
            )
        cur_pos = transform_local_point(
            spec.exit_pos[0], spec.exit_pos[1], tx, ty, rot_deg, is_flipped=is_flipped
        )
        cur_normal = transform_local_normal(
            spec.exit_normal[0], spec.exit_normal[1], rot_deg, is_flipped=is_flipped
        )
    gap_mm = math.hypot(cur_pos[0] - first_pos[0], cur_pos[1] - first_pos[1])
    dot = max(
        -1.0,
        min(1.0, cur_normal[0] * (-first_normal[0]) + cur_normal[1] * (-first_normal[1])),
    )
    return gap_mm, math.degrees(math.acos(dot))


def assemble_piece_chain(
    plan: Sequence[tuple[CatalogPartSpec, bool]],
    start_pos: tuple[float, float],
    start_heading_rad: float,
    max_gap_mm: float = DEFAULT_MAX_GAP_MM,
    max_angle_deg: float = DEFAULT_MAX_ANGLE_DEG,
) -> tuple[list[FittedPiece], float, float]:
    """Place a sequence of ``(CatalogPartSpec, is_flipped)`` pieces by exact port mating."""
    if not plan:
        return [], 0.0, 0.0
    fitted: list[FittedPiece] = []
    cur_pos = start_pos
    cur_normal = (math.cos(start_heading_rad), math.sin(start_heading_rad))
    for idx, (spec, is_flipped) in enumerate(plan):
        (tx, ty), rot_deg = compute_mated_transform(
            spec.entry_pos,
            spec.entry_normal,
            cur_pos,
            cur_normal,
            is_flipped=is_flipped,
        )
        piece = FittedPiece(
            instance_id=f"piece_{idx + 1}",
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
            lane_count=2,
            part_def=copy.deepcopy(spec.raw_def),
        )
        if fitted:
            prev = fitted[-1]
            prev.connected_ports[prev.exit_port_id] = (piece.instance_id, piece.entry_port_id)
            piece.connected_ports[piece.entry_port_id] = (prev.instance_id, prev.exit_port_id)
        fitted.append(piece)
        cur_pos = transform_local_point(
            spec.exit_pos[0], spec.exit_pos[1], tx, ty, rot_deg, is_flipped=is_flipped
        )
        cur_normal = transform_local_normal(
            spec.exit_normal[0], spec.exit_normal[1], rot_deg, is_flipped=is_flipped
        )

    gap_mm, angle_deg = evaluate_chain_closure(plan, start_pos, start_heading_rad)
    if len(fitted) >= 2 and gap_mm <= max_gap_mm and angle_deg <= max_angle_deg:
        fitted[-1].connected_ports[fitted[-1].exit_port_id] = (
            fitted[0].instance_id,
            fitted[0].entry_port_id,
        )
        fitted[0].connected_ports[fitted[0].entry_port_id] = (
            fitted[-1].instance_id,
            fitted[-1].exit_port_id,
        )
    return fitted, gap_mm, angle_deg


def piece_world_endpoints(piece: FittedPiece) -> tuple[tuple[float, float], tuple[float, float]]:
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


def align_pieces_to_sketch(
    pieces: list[FittedPiece],
    sketch_points: Sequence[tuple[float, float]],
) -> None:
    """Translate fitted piece chain so its bounding-box centroid sits over ``sketch_points``."""
    if not pieces or not sketch_points:
        return
    sk_cx, sk_cy = bbox_center(sketch_points)
    pts: list[tuple[float, float]] = []
    for p in pieces:
        w0, w1 = piece_world_endpoints(p)
        pts.extend((w0, (0.5 * (w0[0] + w1[0]), 0.5 * (w0[1] + w1[1])), w1))
    tr_cx, tr_cy = bbox_center(pts)
    dx, dy = sk_cx - tr_cx, sk_cy - tr_cy
    for p in pieces:
        p.position = (p.position[0] + dx, p.position[1] + dy)


def compute_mean_deviation(
    pieces: Sequence[FittedPiece],
    sketch_points: Sequence[tuple[float, float]],
) -> float:
    """Compute mean distance (mm) from fitted piece midpoints to ``sketch_points``."""
    if not pieces or not sketch_points:
        return 0.0
    total = 0.0
    for p in pieces:
        w0, w1 = piece_world_endpoints(p)
        mx, my = 0.5 * (w0[0] + w1[0]), 0.5 * (w0[1] + w1[1])
        total += min(math.hypot(mx - sx, my - sy) for sx, sy in sketch_points)
    return total / len(pieces)


def build_bom(pieces: Sequence[FittedPiece]) -> list[BomItem]:
    """Aggregate placed pieces into a sorted Bill of Materials."""
    counts = Counter(p.part_number for p in pieces)
    meta = {p.part_number: (p.name, p.length_mm) for p in pieces}
    return [
        BomItem(
            part_number=sku,
            name=meta[sku][0],
            quantity=qty,
            unit_length_mm=meta[sku][1],
        )
        for sku, qty in sorted(counts.items())
    ]


def compute_angular_quantum(curves: Sequence[CatalogPartSpec]) -> float:
    """Return the GCD (degrees) of all available curve sweep angles in ``curves``.

    Examples:
    - Carrera 124/132 (15°, 30°, 60°) -> 15.0°
    - Scalextric Sport (22.5°, 45°, 90°) -> 22.5°
    - Tomy AFX HO (45°, 90°) -> 45.0°
    """
    tenths = [
        round(float(c.sweep_angle_deg) * 10.0)
        for c in curves
        if c.sweep_angle_deg is not None and c.sweep_angle_deg >= 1.0
    ]
    if not tenths:
        return 45.0
    return math.gcd(*tenths) / 10.0


class BaseSolver(abc.ABC):
    """Abstract base contract for Sketcher modular track solvers."""

    strategy_id: str = STRATEGY_SECTIONAL

    def __init__(
        self,
        max_gap_mm: float = DEFAULT_MAX_GAP_MM,
        max_angle_deg: float = DEFAULT_MAX_ANGLE_DEG,
        solver_config: SketcherSolverConfig | None = None,
    ) -> None:
        self.solver_config = (
            solver_config
            if solver_config is not None
            else SketcherSolverConfig(
                solver_max_gap_mm=max(0.5, float(max_gap_mm)),
                solver_max_angle_gap_deg=max(0.5, float(max_angle_deg)),
            )
        )
        self.max_gap_mm = max(
            0.5,
            float(solver_config.solver_max_gap_mm if solver_config is not None else max_gap_mm),
        )
        self.max_angle_deg = max(
            0.5,
            float(
                solver_config.solver_max_angle_gap_deg
                if solver_config is not None
                else max_angle_deg
            ),
        )
        self.angular_quantum: float = 45.0

    def preprocess_stroke(
        self,
        stroke_points: Sequence[tuple[float, float]],
        specs: Sequence[CatalogPartSpec],
    ) -> list[tuple[float, float]]:
        """Non-destructively de-jitter ``stroke_points`` using active catalog scale metrics."""
        metrics = extract_system_metrics(specs)
        cleaned = SketcherPreprocessor.process(
            stroke_points,
            system_metrics=metrics,
            config=self.solver_config,
            closed=True,
        )
        if len(cleaned) < 4:
            return [(float(p[0]), float(p[1])) for p in stroke_points]
        return cleaned

    def detect_angular_quantum(
        self,
        system_id: str,
        parts_engine: Any = None,
        raw_parts: Sequence[dict[str, Any]] | None = None,
    ) -> float:
        """Query 2-lane catalog curves for ``system_id`` and store ``self.angular_quantum``."""
        specs = extract_2lane_catalog_parts(
            system_id, parts_engine=parts_engine, raw_parts=raw_parts
        )
        curves = [s for s in specs if not s.is_straight and s.sweep_angle_deg is not None]
        self.angular_quantum = compute_angular_quantum(curves)
        return self.angular_quantum

    @abc.abstractmethod
    def solve(
        self,
        stroke_points: Sequence[tuple[float, float]],
        system_id: str,
        parts_engine: Any = None,
        raw_parts: Sequence[dict[str, Any]] | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> SolverResult:
        """Transform ``stroke_points`` into a closed modular track layout."""

    def _make_failed_result(
        self,
        sketch_len: float,
        system_id: str,
        brand: str,
        gap_mm: float,
        angle_deg: float,
        reason: str,
    ) -> SolverResult:
        return SolverResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deg,
            fitted_length_mm=0.0,
            sketch_length_mm=sketch_len,
            mean_deviation_mm=0.0,
            system_id=system_id,
            brand=brand,
            strategy=self.strategy_id,
            failure_reason=reason,
            track_set=None,
        )

    def _finalize_result(
        self,
        fitted_pieces: list[FittedPiece],
        gap_mm: float,
        angle_deg: float,
        resampled: Sequence[tuple[float, float]],
        sketch_len: float,
        system_id: str,
        brand: str,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> SolverResult:
        is_closed = (
            len(fitted_pieces) >= 2
            and gap_mm <= self.max_gap_mm
            and angle_deg <= self.max_angle_deg
        )
        if not is_closed:
            if progress_callback is not None:
                progress_callback(100, "Could not close circuit within tolerance")
            return self._make_failed_result(
                sketch_len=sketch_len,
                system_id=system_id,
                brand=brand,
                gap_mm=gap_mm,
                angle_deg=angle_deg,
                reason=(
                    f"⚠️ Could not close circuit within tolerance "
                    f"(Gap: Δd = {gap_mm:.1f} mm, Δθ = {angle_deg:.1f}°). "
                    "Sketch preserved — try adjusting corners or switching solver strategy."
                ),
            )

        align_pieces_to_sketch(fitted_pieces, resampled)
        fitted_len = sum(p.length_mm for p in fitted_pieces)
        if sketch_len > 1.0:
            len_dev_pct = abs(fitted_len - sketch_len) / sketch_len * 100.0
            max_dev_pct = float(self.solver_config.solver_max_length_deviation_pct)
            if len_dev_pct > max_dev_pct:
                if progress_callback is not None:
                    progress_callback(100, "Track length exceeded deviation guardrail")
                return self._make_failed_result(
                    sketch_len=sketch_len,
                    system_id=system_id,
                    brand=brand,
                    gap_mm=gap_mm,
                    angle_deg=angle_deg,
                    reason=(
                        f"⚠️ Generated track length deviates by {len_dev_pct:.1f}% "
                        f"(limit: {max_dev_pct:.0f}%). Sketch preserved — adjust sketch or "
                        "increase Max Length Deviation in Preferences."
                    ),
                )
        mean_dev = compute_mean_deviation(fitted_pieces, resampled)
        bom = build_bom(fitted_pieces)
        if progress_callback is not None:
            progress_callback(100, f"Closed circuit generated ({len(fitted_pieces)} pcs)")
        result = SolverResult(
            success=True,
            is_closed=True,
            pieces=fitted_pieces,
            bom=bom,
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deg,
            fitted_length_mm=fitted_len,
            sketch_length_mm=sketch_len,
            mean_deviation_mm=mean_dev,
            system_id=system_id,
            brand=brand,
            strategy=self.strategy_id,
            failure_reason=None,
            track_set=None,
        )
        result.track_set = result.to_track_set_dict()
        return result


class SolverWorker(QThread):
    """Dedicated worker ``QThread`` executing a ``BaseSolver`` asynchronously."""

    progress_changed = Signal(int, str)
    solution_ready = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        solver: BaseSolver,
        stroke_points: Sequence[tuple[float, float]],
        system_id: str,
        parts_engine: Any = None,
        space_underlay_path: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._solver = solver
        self._stroke_points = [(float(p[0]), float(p[1])) for p in stroke_points]
        self._system_id = system_id
        self._parts_engine = parts_engine
        self._space_underlay_path = space_underlay_path

    def run(self) -> None:
        """Execute solver off the GUI thread and enforce terminal closure gate before emitting."""
        try:
            result = self._solver.solve(
                stroke_points=self._stroke_points,
                system_id=self._system_id,
                parts_engine=self._parts_engine,
                progress_callback=lambda pct, msg: self.progress_changed.emit(pct, msg),
            )
            # Terminal Closure Gate: enforce configured max_gap_mm and max_angle_deg
            gate_gap = self._solver.max_gap_mm
            gate_ang = self._solver.max_angle_deg
            if result.success and (
                not result.is_closed
                or result.gap_mm > gate_gap
                or result.angle_deflection_deg > gate_ang
            ):
                result.success = False
                result.is_closed = False
                result.pieces = []
                result.bom = []
                result.track_set = None
                result.failure_reason = (
                    f"⚠️ Terminal closure gate rejected open circuit "
                    f"(Δd = {result.gap_mm:.1f} mm, Δθ = {result.angle_deflection_deg:.1f}°)."
                )
            elif result.success and result.is_closed:
                result.track_set = result.to_track_set_dict(
                    space_underlay_path=self._space_underlay_path,
                )
            self.solution_ready.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


def compute_sketch_length(points: Sequence[tuple[float, float]], closed: bool = True) -> float:
    """Return total polyline length in mm."""
    return polyline_length(points, closed=closed)
