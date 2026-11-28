"""Geometric verification tests for Scalextric C8201 (J) Hairpin Squeeze 90° curve."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import CubicBezier, Point2D, Vector2D, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.parts_manager.view import Blueprint2DCanvas
from modules.track_designer.canvas import _sample_slot_polylines


def _load_c8201(tmp_path: Path) -> dict[str, Any]:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    part = engine.get_part("C8201 (J)")
    assert part is not None, "C8201 (J) not found in bundled catalog"
    return part


def _point_strictly_inside_polygon(
    px: float,
    py: float,
    polygon: list[tuple[float, float]],
) -> bool:
    """Standard ray-casting test returning True when (px, py) lies strictly inside polygon."""
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            x_intersect = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_intersect:
                inside = not inside
    return inside


def test_c8201_terminal_geometry_and_port_origins(tmp_path: Path) -> None:
    """PORT_ENTRY and PORT_EXIT have 78.0 mm terminal pitch and centered port origins."""
    part = _load_c8201(tmp_path)
    assert validate_track_part(part, allow_legacy=False) == []
    assert part["part_number"] == "C8201 (J)"
    assert "Hairpin Squeeze" in part["name"]
    assert part["surface"]["width_mm"] == pytest.approx(156.0)
    assert part["surface"]["sweep_angle_deg"] == pytest.approx(90.0)

    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_ENTRY", "PORT_EXIT"}

    entry = ports_by_id["PORT_ENTRY"]
    assert entry["position"] == {"x": 222.0, "y": 0.0}
    assert entry["normal"] == {"dx": 0.0, "dy": -1.0}
    entry_terms = {t["terminal_id"]: Point2D.from_dict(t["position"]) for t in entry["terminals"]}
    assert entry_terms["T_ENTRY_L0"].distance_to(entry_terms["T_ENTRY_L1"]) == pytest.approx(
        78.0, abs=1e-6
    )

    exit_port = ports_by_id["PORT_EXIT"]
    assert exit_port["position"] == {"x": 0.0, "y": 222.0}
    assert exit_port["normal"] == {"dx": -1.0, "dy": 0.0}
    exit_terms = {
        t["terminal_id"]: Point2D.from_dict(t["position"]) for t in exit_port["terminals"]
    }
    assert exit_terms["T_EXIT_L0"].distance_to(exit_terms["T_EXIT_L1"]) == pytest.approx(
        78.0, abs=1e-6
    )


def test_c8201_slot_tangent_c1_continuity_at_ports(tmp_path: Path) -> None:
    """Both CubicBezier slots have terminal tangents strictly collinear with port normals."""
    part = _load_c8201(tmp_path)
    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    entry_normal = Vector2D.from_dict(ports_by_id["PORT_ENTRY"]["normal"]).normalized()
    exit_normal = Vector2D.from_dict(ports_by_id["PORT_EXIT"]["normal"]).normalized()

    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    assert set(slots_by_id) == {"SLOT_L0", "SLOT_L1"}

    for slot_id in ("SLOT_L0", "SLOT_L1"):
        geom = geometry_from_dict(slots_by_id[slot_id]["geometry"])
        assert isinstance(geom, CubicBezier)

        t_start = geom.tangent_at(0.0)
        t_end = geom.tangent_at(1.0)

        # Entry tangent points inward (anti-parallel to outward PORT_ENTRY normal)
        assert abs(t_start.cross(entry_normal)) == pytest.approx(0.0, abs=1e-6)
        assert t_start.dot(entry_normal) == pytest.approx(-1.0, abs=1e-6)

        # Exit tangent points outward (parallel to outward PORT_EXIT normal)
        assert abs(t_end.cross(exit_normal)) == pytest.approx(0.0, abs=1e-6)
        assert t_end.dot(exit_normal) == pytest.approx(1.0, abs=1e-6)


def test_c8201_apex_squeeze_clearance_is_40mm(tmp_path: Path) -> None:
    """Minimum distance between SLOT_L0 and SLOT_L1 is 40.0 ± 1.0 mm near the 45° apex."""
    part = _load_c8201(tmp_path)
    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    geom_l0 = geometry_from_dict(slots_by_id["SLOT_L0"]["geometry"])
    geom_l1 = geometry_from_dict(slots_by_id["SLOT_L1"]["geometry"])

    num_samples = 101
    pts_l0 = geom_l0.sample_points(num_samples)
    pts_l1 = geom_l1.sample_points(num_samples)

    min_dist = float("inf")
    min_t0 = 0.0
    min_t1 = 0.0
    for i, p0 in enumerate(pts_l0):
        for j, p1 in enumerate(pts_l1):
            d = p0.distance_to(p1)
            if d < min_dist:
                min_dist = d
                min_t0 = i / (num_samples - 1)
                min_t1 = j / (num_samples - 1)

    assert min_dist == pytest.approx(40.0, abs=1.0)
    assert min_t0 == pytest.approx(0.5, abs=0.05)
    assert min_t1 == pytest.approx(0.5, abs=0.05)

    # Verify outer slot apex radius converges to R_L0 + 40.0 = 223.0 mm
    apex_l1 = geom_l1.point_at(0.5)
    assert math.hypot(apex_l1.x, apex_l1.y) == pytest.approx(223.0, abs=0.5)


def test_c8201_slots_and_rails_strictly_inside_boundary_hull(tmp_path: Path) -> None:
    """All interior sampled slot points and ±4.0 mm rails remain strictly inside Layer 1 hull."""
    part = _load_c8201(tmp_path)
    poly = [(float(pt["x"]), float(pt["y"])) for pt in part["surface"]["boundary_polygon"]]

    for slot in part["slots"]:
        geom = geometry_from_dict(slot["geometry"])
        half_inset = 0.5 * float(slot["profile"]["rail_inset_mm"])
        assert half_inset == pytest.approx(4.0, abs=1e-6)

        # Sample interior parameter values t in (0, 1) (endpoints lie on the boundary mating faces)
        for i in range(1, 64):
            t = i / 64.0
            pt = geom.point_at(t)
            nrm = geom.normal_at(t)
            assert _point_strictly_inside_polygon(pt.x, pt.y, poly)
            assert _point_strictly_inside_polygon(
                pt.x + nrm.dx * half_inset,
                pt.y + nrm.dy * half_inset,
                poly,
            )
            assert _point_strictly_inside_polygon(
                pt.x - nrm.dx * half_inset,
                pt.y - nrm.dy * half_inset,
                poly,
            )


def test_c8201_2d_and_track_canvas_bezier_rendering(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Blueprint2DCanvas and TrackCanvas sample C8201 Bézier slots (N >= 32, ±4 mm rails)."""
    part = _load_c8201(tmp_path)

    canvas_2d = Blueprint2DCanvas()
    qtbot.addWidget(canvas_2d)
    canvas_2d.set_part(part)

    for slot in part["slots"]:
        center_path, left_path, right_path = canvas_2d.build_slot_paths(
            slot,
            lambda x, y: QPointF(x, y),
        )
        assert center_path.elementCount() >= 32
        assert left_path.elementCount() == center_path.elementCount()
        assert right_path.elementCount() == center_path.elementCount()

        center_pts, left_pts, right_pts = _sample_slot_polylines(slot)
        assert len(center_pts) >= 32
        assert len(left_pts) == len(center_pts)
        assert len(right_pts) == len(center_pts)
        mid = len(center_pts) // 2
        cx, cy = center_pts[mid]
        lx, ly = left_pts[mid]
        rx, ry = right_pts[mid]
        assert math.hypot(lx - cx, ly - cy) == pytest.approx(4.0, abs=1e-5)
        assert math.hypot(rx - cx, ry - cy) == pytest.approx(4.0, abs=1e-5)
