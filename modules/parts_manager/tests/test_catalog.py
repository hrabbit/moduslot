"""Catalog validation and integration tests for Tomy AFX (HO 1:64) 2005 parts & sets."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.inventory.engine import merge_catalog_and_inventory
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.validator import validate_track_part, validate_track_set
from modules.parts_manager.view import PartsManagerView
from modules.sketcher.solver import extract_2lane_catalog_parts
from moduslot.services.event_bus import EventBus

AFX_2005_PART_NUMBERS: tuple[str, ...] = (
    "AFX-8621",
    "AFX-8622",
    "AFX-8641",
    "AFX-8632",
    "AFX-8626",
    "AFX-8656",
    "AFX-8624",
    "AFX-8623",
    "AFX-8642",
    "AFX-8663",
    "AFX-70614",
    "AFX-70617-LR",
    "AFX-70617-RL",
    "AFX-70604",
    "AFX-8655",
    "AFX-8628",
    "AFX-8991",
    "AFX-8627",
    "AFX-8646",
)

AFX_2005_SET_NUMBERS: tuple[str, ...] = (
    "AFX-9939",
    "AFX-9945",
    "AFX-9868",
    "AFX-9946",
    "AFX-9111",
    "AFX-9117",
)


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    user_dir = tmp_path / "user_parts"
    user_dir.mkdir(parents=True, exist_ok=True)
    engine = PartsManagerEngine(user_parts_dir=user_dir)
    engine.reload_catalog()
    return engine


def test_afx_2005_track_parts_load_and_pass_four_layer_validation(tmp_path: Path) -> None:
    """All 18 Tomy AFX 2005 catalog track parts load and pass strict Four-Layer validation."""
    engine = _make_engine(tmp_path)
    by_part_number = {p["part_number"]: p for p in engine.get_catalog()}

    for part_number in AFX_2005_PART_NUMBERS:
        assert part_number in by_part_number, f"Missing AFX 2005 part {part_number}"
        part = by_part_number[part_number]
        assert part["brand"] == "Tomy AFX"
        assert part["system_id"] == "afx_ho_164"
        assert part["scales"] == ["1:64"]
        assert part["system_types"] == ["analogue"]
        expected_width = (
            152.4 if part_number in {"AFX-70614", "AFX-70617-LR", "AFX-70617-RL"} else 76.2
        )
        assert pytest.approx(part["surface"]["width_mm"], abs=0.05) == expected_width
        assert isinstance(part.get("resolved_system"), dict)
        assert part["resolved_system"]["system_id"] == "afx_ho_164"

        errors = validate_track_part(part, allow_legacy=False)
        assert errors == [], f"{part_number} failed strict validation: {errors}"


def test_afx_2005_geometry_and_specialty_features(tmp_path: Path) -> None:
    """Verify key dimensions, banking angles, crossover/chicane splines, power feed, and sensors."""
    engine = _make_engine(tmp_path)
    by_part_number = {p["part_number"]: p for p in engine.get_catalog()}

    # Straights & Adapter
    expected_lengths = {
        "AFX-8621": 381.0,
        "AFX-8622": 228.6,
        "AFX-8641": 152.4,
        "AFX-8632": 76.2,
        "AFX-8626": 76.2,
    }
    for pn, length_mm in expected_lengths.items():
        assert pytest.approx(by_part_number[pn]["surface"]["length_mm"], abs=0.05) == length_mm

    # Standard curves
    expected_curves = {
        "AFX-8656": (133.35, 45.0),
        "AFX-8624": (209.55, 45.0),
        "AFX-8623": (209.55, 90.0),
        "AFX-8642": (285.75, 45.0),
        "AFX-8663": (361.95, 45.0),
    }
    for pn, (radius_mm, sweep_deg) in expected_curves.items():
        part = by_part_number[pn]
        surface = part["surface"]
        assert pytest.approx(surface["sweep_angle_deg"], abs=0.05) == sweep_deg
        slot_radii = [s["geometry"]["radius"] for s in part["slots"]]
        centerline_radius = sum(slot_radii) / len(slot_radii)
        assert pytest.approx(centerline_radius, abs=0.05) == radius_mm

    # Hairpin 180 deg (monolithic dual-roadbed turnaround)
    hairpin = by_part_number["AFX-70614"]
    assert hairpin["category"] == "Hairpin"
    assert pytest.approx(hairpin["surface"]["sweep_angle_deg"], abs=0.05) == 180.0
    assert "8992" in hairpin.get("aliases", [])

    # Banked curves
    for pn in ("AFX-8628", "AFX-8991"):
        part = by_part_number[pn]
        assert part["category"] == "Banked Curve"
        assert pytest.approx(part["surface"]["banking_angle_deg"], abs=0.1) == 12.5

    # Specialty composite / crossing splines
    for pn in ("AFX-70617-LR", "AFX-70617-RL", "AFX-70604", "AFX-8655"):
        slots = by_part_number[pn]["slots"]
        assert len(slots) == 2
        assert all(s["geometry"]["type"] in {"cubic_bezier", "composite"} for s in slots)

    # Terminal track power feed
    terminal = by_part_number["AFX-8627"]
    assert terminal["electrical"]["is_power_feed"] is True

    # Mechanical lap counter Layer 4 sensors
    lap_counter = by_part_number["AFX-8646"]
    sensors = lap_counter["interaction"]["sensors"]
    assert len(sensors) == 2
    assert {s["monitored_slot_id"] for s in sensors} == {"SLOT_L0", "SLOT_L1"}


def test_afx_2005_boxed_sets_validate_and_resolve_all_bom_parts(tmp_path: Path) -> None:
    """All 6 Tomy AFX 2005 boxed sets pass TrackSet validation and reference valid catalog parts."""
    engine = _make_engine(tmp_path)
    valid_part_numbers = {p["part_number"] for p in engine.get_catalog()}
    sets_by_number = {s["set_number"]: s for s in engine.get_sets()}

    for set_number in AFX_2005_SET_NUMBERS:
        assert set_number in sets_by_number, f"Missing AFX 2005 set {set_number}"
        track_set = sets_by_number[set_number]
        assert track_set["brand"] == "Tomy AFX"
        assert track_set["system_id"] == "afx_ho_164"
        assert track_set["scales"] == ["1:64"]

        errors = validate_track_set(track_set)
        assert errors == [], f"Set {set_number} failed validation: {errors}"

        inventory_items = track_set.get("inventory", [])
        assert len(inventory_items) > 0
        for item in inventory_items:
            pn = item["part_number"]
            assert pn in valid_part_numbers, (
                f"Set {set_number} references unknown part_number '{pn}'"
            )
            assert item["quantity"] > 0


def test_afx_2005_parts_render_in_2d_and_3d_preview(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """All 18 Tomy AFX 2005 parts render cleanly in PartsManagerView 2D and 3D canvases."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    engine = PartsManagerEngine()
    engine.reload_catalog()

    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()

    by_part_number = {p["part_number"]: p for p in engine.get_catalog()}
    for part_number in AFX_2005_PART_NUMBERS:
        part = by_part_number[part_number]
        view.display_part(part)
        assert view.canvas_2d.part is not None
        assert view.canvas_2d.part["part_number"] == part_number
        assert not view.canvas_2d.grab().isNull()
        assert not view.canvas_3d.grab().isNull()


def test_afx_2005_parts_visible_in_inventory_and_sketcher(tmp_path: Path) -> None:
    """All 18 Tomy AFX 2005 parts appear in Inventory and are queryable by Sketcher."""
    parts_engine = _make_engine(tmp_path)

    # 1. Inventory integration
    merged_rows = merge_catalog_and_inventory(parts_engine.get_catalog(), {})
    afx_rows = [row for row in merged_rows if row.get("brand") == "Tomy AFX"]
    inv_part_numbers = {row["part_number"] for row in afx_rows}
    for part_number in AFX_2005_PART_NUMBERS:
        assert part_number in inv_part_numbers, f"{part_number} missing from Inventory"

    # 2. Sketcher catalog extraction
    catalog_specs = extract_2lane_catalog_parts("afx_ho_164", parts_engine=parts_engine)
    straight_pns = {s.part_number for s in catalog_specs if s.is_straight}
    curve_pns = {c.part_number for c in catalog_specs if not c.is_straight}

    for pn in ("AFX-8621", "AFX-8622", "AFX-8641", "AFX-8632"):
        assert pn in straight_pns, f"{pn} missing from Sketcher straights"
    for pn in ("AFX-8656", "AFX-8624", "AFX-8623", "AFX-8642", "AFX-8663"):
        assert pn in curve_pns, f"{pn} missing from Sketcher curves"

    # 3. System geometry queries
    assert parts_engine.get_system_roadbed_width("afx_ho_164") == pytest.approx(76.2, abs=0.05)
    assert parts_engine.get_system_min_curve_radius("afx_ho_164") == pytest.approx(133.35, abs=0.05)
