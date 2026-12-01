"""Geometric and mating verification tests for Scalextric C8203 (E) R2 Crossover 90°."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import CubicBezier, Point2D, Vector2D, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.track_designer.models import PlacedPiece
from modules.track_designer.placement import (
    compute_strict_port_mating,
    get_port_spec,
    verify_terminal_alignment,
)


def _load_part(tmp_path: Path, part_number: str) -> dict[str, Any]:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    part = engine.get_part(part_number)
    assert part is not None, f"{part_number!r} not found in bundled catalog"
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


def test_c8203_metadata_and_terminal_spacing(tmp_path: Path) -> None:
    """C8203 (E) passes v2.5 validation and has exact 78.0 mm terminal spacing at both ports."""
    part = _load_part(tmp_path, "C8203 (E)")
    assert validate_track_part(part, allow_legacy=False) == []
    assert part["part_number"] == "C8203 (E)"
    assert part["id"] == "C8203"
    assert part["system_id"] == "scalextric_sport_132"
    assert part["scales"] == ["1:32"]
    assert part["name"] == "R2 Radius 2 Racing Curve Crossover 90°"
    assert "Scalextric" not in part["name"]
    assert "C8203" not in part["name"]

    surface = part["surface"]
    assert surface["width_mm"] == pytest.approx(156.0)
    assert surface["length_mm"] == pytest.approx(458.67)
    assert surface["thickness_mm"] == pytest.approx(8.0)
    assert surface["sweep_angle_deg"] == pytest.approx(90.0)
    assert surface["finish"]["material"] == "polypropylene_textured"
    assert surface["finish"]["grip_coefficient"] == pytest.approx(0.72)

    # Verify all Layer 1 boundary vertices span R in [214, 370] and theta in [0°, 90°]
    boundary = surface["boundary_polygon"]
    assert len(boundary) >= 20
    for pt in boundary:
        radius = math.hypot(float(pt["x"]), float(pt["y"]))
        angle_deg = math.degrees(math.atan2(float(pt["y"]), float(pt["x"])))
        assert 213.9 <= radius <= 370.1
        assert -1e-6 <= angle_deg <= 90.0 + 1e-6

    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_ENTRY", "PORT_EXIT"}

    entry = ports_by_id["PORT_ENTRY"]
    assert entry["position"]["x"] == pytest.approx(292.0, abs=1e-6)
    assert entry["position"]["y"] == pytest.approx(0.0, abs=1e-6)
    assert entry["normal"] == {"dx": 0.0, "dy": -1.0}
    entry_terms = {t["terminal_id"]: Point2D.from_dict(t["position"]) for t in entry["terminals"]}
    assert entry_terms["T_ENTRY_L0"].x == pytest.approx(253.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L0"].y == pytest.approx(0.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L1"].x == pytest.approx(331.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L1"].y == pytest.approx(0.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L0"].distance_to(entry_terms["T_ENTRY_L1"]) == pytest.approx(
        78.0, abs=1e-5
    )

    exit_port = ports_by_id["PORT_EXIT"]
    assert exit_port["position"]["x"] == pytest.approx(0.0, abs=1e-6)
    assert exit_port["position"]["y"] == pytest.approx(292.0, abs=1e-6)
    assert exit_port["normal"] == {"dx": -1.0, "dy": 0.0}
    exit_terms = {
        t["terminal_id"]: Point2D.from_dict(t["position"]) for t in exit_port["terminals"]
    }
    assert exit_terms["T_EXIT_L0"].x == pytest.approx(0.0, abs=1e-6)
    assert exit_terms["T_EXIT_L0"].y == pytest.approx(253.0, abs=1e-6)
    assert exit_terms["T_EXIT_L1"].x == pytest.approx(0.0, abs=1e-6)
    assert exit_terms["T_EXIT_L1"].y == pytest.approx(331.0, abs=1e-6)
    assert exit_terms["T_EXIT_L0"].distance_to(exit_terms["T_EXIT_L1"]) == pytest.approx(
        78.0, abs=1e-5
    )

    # Layer 4 electrical & crossing metadata
    assert part["electrical"]["is_power_feed"] is False
    interaction = part["interaction"]
    assert interaction["has_turnouts"] is False
    assert len(interaction["crossings"]) == 1
    crossing = interaction["crossings"][0]
    assert crossing["slot_a"] == "SLOT_CROSS_IN_TO_OUT"
    assert crossing["slot_b"] == "SLOT_CROSS_OUT_TO_IN"
    assert crossing["insulated"] is True


def test_c8203_crossover_intersection_and_tangent_continuity(tmp_path: Path) -> None:
    """Both CubicBezier slots intersect at t=0.5 (R=378 mm, 45.0°) with C1 port tangents."""
    part = _load_part(tmp_path, "C8203 (E)")
    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    entry_normal = Vector2D.from_dict(ports_by_id["PORT_ENTRY"]["normal"]).normalized()
    exit_normal = Vector2D.from_dict(ports_by_id["PORT_EXIT"]["normal"]).normalized()

    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    assert set(slots_by_id) == {"SLOT_CROSS_IN_TO_OUT", "SLOT_CROSS_OUT_TO_IN"}

    slot_in_out = slots_by_id["SLOT_CROSS_IN_TO_OUT"]
    slot_out_in = slots_by_id["SLOT_CROSS_OUT_TO_IN"]
    assert slot_in_out["start_terminal_id"] == "T_ENTRY_L0"
    assert slot_in_out["end_terminal_id"] == "T_EXIT_L1"
    assert slot_out_in["start_terminal_id"] == "T_ENTRY_L1"
    assert slot_out_in["end_terminal_id"] == "T_EXIT_L0"

    geom_in_out = geometry_from_dict(slot_in_out["geometry"])
    geom_out_in = geometry_from_dict(slot_out_in["geometry"])
    assert isinstance(geom_in_out, CubicBezier)
    assert isinstance(geom_out_in, CubicBezier)

    # Verify C1 tangent continuity at entry and exit ports
    for geom in (geom_in_out, geom_out_in):
        t_start = geom.tangent_at(0.0)
        t_end = geom.tangent_at(1.0)
        assert abs(t_start.cross(entry_normal)) == pytest.approx(0.0, abs=1e-5)
        assert t_start.dot(entry_normal) == pytest.approx(-1.0, abs=1e-5)
        assert abs(t_end.cross(exit_normal)) == pytest.approx(0.0, abs=1e-5)
        assert t_end.dot(exit_normal) == pytest.approx(1.0, abs=1e-5)

    # Evaluate both curves across t in [0, 1] and verify midpoint intersection
    mid_in_out = geom_in_out.point_at(0.5)
    mid_out_in = geom_out_in.point_at(0.5)
    assert mid_in_out.distance_to(mid_out_in) < 0.5

    # Confirm geometric center at (theta = 45.0°, R = 292.0 mm)
    expected_x = 292.0 * math.cos(math.radians(45.0))
    expected_y = 292.0 * math.sin(math.radians(45.0))
    assert mid_in_out.x == pytest.approx(expected_x, abs=1.0)
    assert mid_in_out.y == pytest.approx(expected_y, abs=1.0)
    assert mid_in_out.x == pytest.approx(206.48, abs=1.0)
    assert mid_in_out.y == pytest.approx(206.48, abs=1.0)
    assert math.hypot(mid_in_out.x, mid_in_out.y) == pytest.approx(292.0, abs=1.0)
    assert math.degrees(math.atan2(mid_in_out.y, mid_in_out.x)) == pytest.approx(45.0, abs=0.1)


def test_c8203_boundary_containment(tmp_path: Path) -> None:
    """Sampling both Bézier slots at 50 points stays within R_in=214 mm and R_out=370 mm."""
    part = _load_part(tmp_path, "C8203 (E)")
    poly = [(float(pt["x"]), float(pt["y"])) for pt in part["surface"]["boundary_polygon"]]

    for slot in part["slots"]:
        geom = geometry_from_dict(slot["geometry"])
        samples = geom.sample_points(50)
        assert len(samples) == 50

        for idx, pt in enumerate(samples):
            radius = math.hypot(pt.x, pt.y)
            assert 214.0 <= radius <= 370.0
            angle_deg = math.degrees(math.atan2(pt.y, pt.x))
            assert -1e-6 <= angle_deg <= 90.0 + 1e-6

            # Interior samples lie strictly inside the Layer 1 boundary polygon
            if 0 < idx < len(samples) - 1:
                assert _point_strictly_inside_polygon(pt.x, pt.y, poly)


def test_c8203_mating_with_c8206(tmp_path: Path) -> None:
    """Standard C8206 (C) mates cleanly to C8203 (E) with 180° opposing normals and exact pins."""
    c8203 = _load_part(tmp_path, "C8203 (E)")
    c8206 = _load_part(tmp_path, "C8206 (C)")

    # Place C8203 (E) at the world origin
    piece_c8203 = PlacedPiece(
        instance_id="c8203_1",
        part_number="C8203 (E)",
        position=(0.0, 0.0),
        rotation_deg=0.0,
    )
    exit_spec = get_port_spec(c8203, "PORT_EXIT")
    assert exit_spec is not None

    anchor_pos = piece_c8203.world_point(exit_spec.position[0], exit_spec.position[1])
    anchor_normal = piece_c8203.world_normal(exit_spec.normal[0], exit_spec.normal[1])

    mating = compute_strict_port_mating(
        candidate_part_def=c8206,
        anchor_world_pos=anchor_pos,
        anchor_world_normal=anchor_normal,
        candidate_port_id="PORT_A",
        anchor_piece=piece_c8203,
        anchor_part_def=c8203,
        anchor_port_id="PORT_EXIT",
    )
    assert mating is not None
    assert mating.normal_dot == pytest.approx(-1.0, abs=1e-5)
    assert mating.aligned_terminals is True

    piece_c8206 = PlacedPiece(
        instance_id="c8206_1",
        part_number="C8206 (C)",
        position=mating.position,
        rotation_deg=mating.rotation_deg,
    )
    assert verify_terminal_alignment(
        piece_c8203,
        c8203,
        "PORT_EXIT",
        piece_c8206,
        c8206,
        "PORT_A",
        tolerance_mm=1e-3,
    )
