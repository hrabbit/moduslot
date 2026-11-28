"""Catalog geometry and topology validation tests for Scalextric Digital Pit parts."""

from __future__ import annotations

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
