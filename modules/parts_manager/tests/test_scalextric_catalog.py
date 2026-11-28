"""Catalog geometry and topology validation tests for Scalextric track parts."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import geometry_from_dict
from modules.parts_manager.validator import validate_track_part

PIT_PART_NUMBERS = (
    "C7014 (CA)",
    "C7014 (CB)",
    "C7015 (CA)",
    "C7015 (CB)",
)


def _load_scalextric_part(tmp_path: Path, part_number: str) -> dict[str, Any]:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    for part in engine.get_catalog():
        if part.get("part_number") == part_number:
            return part
    raise AssertionError(f"Part {part_number!r} not found in bundled catalog")


def _polygon_radii(part: dict[str, Any]) -> tuple[float, float]:
    """Return (min_radius, max_radius) from origin for all boundary polygon vertices."""
    polygon = part["surface"]["boundary_polygon"]
    radii = [math.hypot(float(pt["x"]), float(pt["y"])) for pt in polygon]
    return min(radii), max(radii)


@pytest.mark.parametrize("part_number", PIT_PART_NUMBERS)
def test_scalextric_digital_pit_dimensions_are_525mm(tmp_path: Path, part_number: str) -> None:
    """All four Scalextric Digital Pit turnouts conform to the authentic 525.0 mm standard."""
    part = _load_scalextric_part(tmp_path, part_number)

    # Metadata & description
    assert "525.0 mm" in part["description"]
    assert "725" not in part["description"]

    # Layer 1: Surface length & bounding box
    surface = part["surface"]
    assert surface["length_mm"] == pytest.approx(525.0)
    assert surface["width_mm"] == pytest.approx(156.0)

    polygon = surface["boundary_polygon"]
    xs = [float(pt["x"]) for pt in polygon]
    ys = [float(pt["y"]) for pt in polygon]
    assert min(ys) == pytest.approx(0.0, abs=1e-6)
    assert max(ys) == pytest.approx(525.0, abs=1e-6)
    assert (max(ys) - min(ys)) == pytest.approx(525.0, abs=1e-6)
    assert (max(xs) - min(xs)) == pytest.approx(156.0, abs=1e-6)

    # Layer 2: Exit ports & SlotTerminal coordinates
    exit_port_ids = (
        {"PORT_MAIN_EXIT", "PORT_PIT_EXIT"} if part_number.startswith("C7014") else {"PORT_EXIT"}
    )
    found_exit_ids: set[str] = set()
    for port in part["ports"]:
        if port["port_id"] in exit_port_ids:
            found_exit_ids.add(port["port_id"])
            assert port["position"]["y"] == pytest.approx(525.0, abs=1e-6)
            assert port["normal"]["dx"] == pytest.approx(0.0, abs=1e-6)
            assert port["normal"]["dy"] == pytest.approx(1.0, abs=1e-6)
            for terminal in port["terminals"]:
                assert terminal["position"]["y"] == pytest.approx(525.0, abs=1e-6)
    assert found_exit_ids == exit_port_ids

    # Layer 3: Slot paths & Bézier terminal tangents
    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    through = slots_by_id["SLOT_THROUGH"]
    through_geom = geometry_from_dict(through["geometry"])
    assert through_geom.length_mm() == pytest.approx(525.0, abs=1e-6)
    assert through["geometry"]["p0"]["y"] == pytest.approx(0.0, abs=1e-6)
    assert through["geometry"]["p1"]["y"] == pytest.approx(525.0, abs=1e-6)

    branch_id = "SLOT_DIVERT" if part_number.startswith("C7014") else "SLOT_MERGE"
    branch = slots_by_id[branch_id]
    segments = branch["geometry"]["segments"]
    bezier_seg = next(seg for seg in segments if seg["type"] == "cubic_bezier")
    # Terminal tangents (P1 - P0 and P3 - P2) must be strictly parallel to +y
    assert bezier_seg["p1"]["x"] - bezier_seg["p0"]["x"] == pytest.approx(0.0, abs=1e-6)
    assert bezier_seg["p1"]["y"] - bezier_seg["p0"]["y"] > 0.0
    assert bezier_seg["p3"]["x"] - bezier_seg["p2"]["x"] == pytest.approx(0.0, abs=1e-6)
    assert bezier_seg["p3"]["y"] - bezier_seg["p2"]["y"] > 0.0

    # Layer 4: Interaction coordinates within 525 mm span
    interaction = part["interaction"]
    for sensor in interaction["sensors"]:
        assert 0.0 < float(sensor["position"]["y"]) < 525.0
    for switch in interaction["switches"]:
        assert 0.0 < float(switch["pivot_position"]["y"]) < 525.0

    # Full 4-layer topology and terminal validation
    assert validate_track_part(part) == []


def test_c8222_analogue_powerbase_physical_dimensions_and_electrical(tmp_path: Path) -> None:
    """C8222 reports 175.0 mm nominal length, 196.0 mm max bounding width, and analogue DC feed."""
    part = _load_scalextric_part(tmp_path, "C8222")
    assert validate_track_part(part, allow_legacy=False) == []

    surface = part["surface"]
    assert surface["length_mm"] == pytest.approx(175.0)
    assert surface["width_mm"] == pytest.approx(156.0)

    polygon = surface["boundary_polygon"]
    xs = [float(pt["x"]) for pt in polygon]
    ys = [float(pt["y"]) for pt in polygon]
    assert min(xs) == pytest.approx(0.0, abs=1e-6)
    assert max(xs) == pytest.approx(196.0, abs=1e-6)
    assert (max(xs) - min(xs)) == pytest.approx(196.0, abs=1e-6)
    assert min(ys) == pytest.approx(0.0, abs=1e-6)
    assert max(ys) == pytest.approx(175.0, abs=1e-6)
    assert (max(ys) - min(ys)) == pytest.approx(175.0, abs=1e-6)

    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_ENTRY", "PORT_EXIT"}
    assert ports_by_id["PORT_ENTRY"]["position"]["y"] == pytest.approx(0.0, abs=1e-6)
    assert ports_by_id["PORT_ENTRY"]["normal"] == {"dx": 0.0, "dy": -1.0}
    assert ports_by_id["PORT_EXIT"]["position"]["y"] == pytest.approx(175.0, abs=1e-6)
    assert ports_by_id["PORT_EXIT"]["normal"] == {"dx": 0.0, "dy": 1.0}

    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    assert set(slots_by_id) == {"SLOT_L0", "SLOT_L1"}
    for slot_id, expected_x in (("SLOT_L0", 39.0), ("SLOT_L1", 117.0)):
        geom = geometry_from_dict(slots_by_id[slot_id]["geometry"])
        assert geom.length_mm() == pytest.approx(175.0, abs=1e-6)
        assert slots_by_id[slot_id]["geometry"]["p0"]["x"] == pytest.approx(expected_x, abs=1e-6)
        assert slots_by_id[slot_id]["geometry"]["p1"]["x"] == pytest.approx(expected_x, abs=1e-6)

    electrical = part["electrical"]
    assert electrical["is_power_feed"] is True
    assert electrical["feed_type"] == "analogue_dc"
    assert electrical["supply_voltage_v"] == pytest.approx(12.0)
    assert electrical["max_current_a"] == pytest.approx(2.0)


def test_c8435_arc_pro_powerbase_physical_dimensions_and_sensors(tmp_path: Path) -> None:
    """C8435 reports 350.0 mm nominal length, 258.0 mm max bounding width, sensors, and PWM feed."""
    part = _load_scalextric_part(tmp_path, "C8435")
    assert validate_track_part(part, allow_legacy=False) == []

    surface = part["surface"]
    assert surface["length_mm"] == pytest.approx(350.0)
    assert surface["width_mm"] == pytest.approx(156.0)

    polygon = surface["boundary_polygon"]
    xs = [float(pt["x"]) for pt in polygon]
    ys = [float(pt["y"]) for pt in polygon]
    assert min(xs) == pytest.approx(0.0, abs=1e-6)
    assert max(xs) == pytest.approx(258.0, abs=1e-6)
    assert (max(xs) - min(xs)) == pytest.approx(258.0, abs=1e-6)
    assert min(ys) == pytest.approx(0.0, abs=1e-6)
    assert max(ys) == pytest.approx(350.0, abs=1e-6)
    assert (max(ys) - min(ys)) == pytest.approx(350.0, abs=1e-6)

    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_ENTRY", "PORT_EXIT"}
    assert ports_by_id["PORT_ENTRY"]["position"]["y"] == pytest.approx(0.0, abs=1e-6)
    assert ports_by_id["PORT_EXIT"]["position"]["y"] == pytest.approx(350.0, abs=1e-6)

    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    for slot_id, expected_x in (("SLOT_L0", 39.0), ("SLOT_L1", 117.0)):
        geom = geometry_from_dict(slots_by_id[slot_id]["geometry"])
        assert geom.length_mm() == pytest.approx(350.0, abs=1e-6)
        assert slots_by_id[slot_id]["geometry"]["p0"]["x"] == pytest.approx(expected_x, abs=1e-6)
        assert slots_by_id[slot_id]["geometry"]["p1"]["x"] == pytest.approx(expected_x, abs=1e-6)

    sensors = part["interaction"]["sensors"]
    assert len(sensors) == 2
    for sensor in sensors:
        assert sensor["position"]["y"] == pytest.approx(175.0, abs=1e-6)
        assert sensor["emits_event"] == "lap_trigger"

    electrical = part["electrical"]
    assert electrical["is_power_feed"] is True
    assert electrical["feed_type"] == "digital_pwm"
    assert electrical["supply_voltage_v"] == pytest.approx(15.0)
    assert electrical["max_current_a"] == pytest.approx(4.0)
    assert electrical["telemetry_support"] == ["bluetooth_app", "track_sensors"]


@pytest.mark.parametrize(
    ("part_number", "sweep_deg", "r_in", "r_l0", "r_l1", "r_out"),
    [
        ("C8201 (J)", 90.0, 144.0, 183.0, 261.0, 300.0),
        ("C8203 (E)", 45.0, 300.0, 339.0, 417.0, 456.0),
    ],
)
def test_scalextric_curves_c8201_and_c8203_topology_and_arc_lengths(
    tmp_path: Path,
    part_number: str,
    sweep_deg: float,
    r_in: float,
    r_l0: float,
    r_l1: float,
    r_out: float,
) -> None:
    """C8201 (J) and C8203 (E) validate with 0 errors, unit normals, and valid slot geometry."""
    part = _load_scalextric_part(tmp_path, part_number)
    assert validate_track_part(part, allow_legacy=False) == []
    assert part["system_id"] == "scalextric_sport_132"
    assert part["scales"] == ["1:32"]
    assert part["system_types"] == ["analogue", "digital"]

    surface = part["surface"]
    assert surface["width_mm"] == pytest.approx(156.0)
    assert surface["sweep_angle_deg"] == pytest.approx(sweep_deg)

    min_r, max_r = _polygon_radii(part)
    assert min_r == pytest.approx(r_in, abs=1e-3)
    assert max_r == pytest.approx(r_out, abs=1e-3)

    # Unit-length port normals and exact terminal references
    terminal_ids: set[str] = set()
    for port in part["ports"]:
        nx = float(port["normal"]["dx"])
        ny = float(port["normal"]["dy"])
        assert math.hypot(nx, ny) == pytest.approx(1.0, abs=1e-5)
        for terminal in port["terminals"]:
            terminal_ids.add(terminal["terminal_id"])

    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    sweep_rad = math.radians(sweep_deg)
    if part_number == "C8203 (E)":
        assert set(slots_by_id) == {"SLOT_CROSS_IN_TO_OUT", "SLOT_CROSS_OUT_TO_IN"}
        for slot_id in ("SLOT_CROSS_IN_TO_OUT", "SLOT_CROSS_OUT_TO_IN"):
            slot = slots_by_id[slot_id]
            assert slot["start_terminal_id"] in terminal_ids
            assert slot["end_terminal_id"] in terminal_ids
            assert slot["geometry"]["type"] == "cubic_bezier"
            geom = geometry_from_dict(slot["geometry"])
            assert r_l0 * sweep_rad < geom.length_mm() < r_l1 * sweep_rad
    else:
        assert set(slots_by_id) == {"SLOT_L0", "SLOT_L1"}
        for slot_id, radius in (("SLOT_L0", r_l0), ("SLOT_L1", r_l1)):
            slot = slots_by_id[slot_id]
            assert slot["start_terminal_id"] in terminal_ids
            assert slot["end_terminal_id"] in terminal_ids
            geom = geometry_from_dict(slot["geometry"])
            if slot_id == "SLOT_L1":
                # Squeeze outer lane converges to R=223 mm at 45° apex (< 261 mm arc length)
                assert slot["geometry"]["type"] == "cubic_bezier"
                assert 375.0 < geom.length_mm() < radius * sweep_rad
            else:
                assert slot["geometry"]["type"] == "cubic_bezier"
                assert geom.length_mm() == pytest.approx(radius * sweep_rad, abs=0.1)


def test_scalextric_curves_concentric_alignment_with_c8206(tmp_path: Path) -> None:
    """C8203 matches C8206 radii (300/456 mm) and C8201 outer edge mates C8206 inner edge."""
    c8201 = _load_scalextric_part(tmp_path, "C8201 (J)")
    c8203 = _load_scalextric_part(tmp_path, "C8203 (E)")
    c8206 = _load_scalextric_part(tmp_path, "C8206 (C)")

    r1_in, r1_out = _polygon_radii(c8201)
    r2_half_in, r2_half_out = _polygon_radii(c8203)
    r2_std_in, r2_std_out = _polygon_radii(c8206)

    assert r2_half_in == pytest.approx(300.0, abs=1e-3)
    assert r2_half_out == pytest.approx(456.0, abs=1e-3)
    assert r2_std_in == pytest.approx(300.0, abs=1e-3)
    assert r2_std_out == pytest.approx(456.0, abs=1e-3)
    assert r2_half_in == pytest.approx(r2_std_in, abs=1e-3)
    assert r2_half_out == pytest.approx(r2_std_out, abs=1e-3)

    assert r1_in == pytest.approx(144.0, abs=1e-3)
    assert r1_out == pytest.approx(300.0, abs=1e-3)
    assert r1_out == pytest.approx(r2_std_in, abs=1e-3)
