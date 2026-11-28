"""Tests for Universal Track Part Specification v2.4 five-tier relational hierarchy."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PASSIVE_ELECTRICAL_BADGE, PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.models import Brand, TrackPart, TrackSystem
from modules.parts_manager.validator import (
    get_brand_schema_path,
    get_tracksystem_schema_path,
    load_brand_schema,
    load_tracksystem_schema,
    validate_brand,
    validate_track_system,
)
from modules.parts_manager.view import PartsManagerView


def _minimal_track_part_without_scales(part_number: str, system_id: str) -> dict[str, Any]:
    return {
        "schema_version": "2.4",
        "part_number": part_number,
        "name": f"Inherited Part {part_number}",
        "brand": "Carrera",
        "system_id": system_id,
        "category": "Straight",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 198.0, "y": 0.0},
                {"x": 198.0, "y": 345.0},
                {"x": 0.0, "y": 345.0},
            ],
            "length_mm": 345.0,
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 99.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": 198.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_A_L0",
                        "lane_index": 0,
                        "position": {"x": 49.5, "y": 0.0},
                    }
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 99.0, "y": 345.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 198.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 49.5, "y": 345.0},
                    }
                ],
            },
        ],
        "slots": [
            {
                "slot_id": "SLOT_L0",
                "start_terminal_id": "PORT_A_L0",
                "end_terminal_id": "PORT_B_L0",
                "geometry": {
                    "type": "line",
                    "p0": {"x": 49.5, "y": 0.0},
                    "p1": {"x": 49.5, "y": 345.0},
                },
            }
        ],
    }


def test_brand_and_tracksystem_schemas_and_validators() -> None:
    """Bundled brand.schema.json and tracksystem.schema.json load and validate accurately."""
    assert get_brand_schema_path().is_file()
    assert get_tracksystem_schema_path().is_file()
    brand_schema = load_brand_schema()
    sys_schema = load_tracksystem_schema()
    assert "brand_id" in brand_schema["required"]
    assert "electrical_baseline" in sys_schema["required"]

    valid_brand = {
        "schema_version": "2.4",
        "brand_id": "policar",
        "name": "Policar",
        "company_name": "Galileo Engineering S.r.l.",
        "headquarters": "Reggio Emilia, Italy",
        "website": "https://www.policar.it",
        "ui_presentation": {
            "brand_color_primary": "#D91E18",
            "brand_color_secondary": "#FFFFFF",
            "logo_asset_path": "brands/policar.svg",
        },
    }
    assert validate_brand(valid_brand) == []
    brand_obj = Brand.from_dict(valid_brand)
    assert brand_obj.primary_color == "#D91E18"
    assert brand_obj.secondary_color == "#FFFFFF"
    assert brand_obj.logo_asset_path == "brands/policar.svg"
    assert brand_obj.to_dict()["brand_id"] == "policar"

    # Invalid brand payloads
    bad_brand: Any = "not-a-dict"
    assert validate_brand(bad_brand)
    bad_color_brand = {
        "schema_version": "2.4",
        "brand_id": "",
        "name": "",
        "ui_presentation": {"brand_color_primary": "red"},
    }
    errs = validate_brand(bad_color_brand)
    assert any("brand_id" in e for e in errs)
    assert any("brand_color_primary" in e for e in errs)
    assert validate_brand(
        {"schema_version": "2.4", "brand_id": "x", "name": "X", "ui_presentation": []}
    )

    # Invalid TrackSystem payloads
    bad_sys: Any = "not-a-dict"
    assert validate_track_system(bad_sys)
    bad_sys_dict = {
        "schema_version": "2.4",
        "system_id": "bad_sys",
        "brand_id": "carrera",
        "name": "Bad System",
        "scales": ["1:32"],
        "system_types": ["analogue"],
        "geometry_defaults": {
            "track_width_mm": -10.0,
            "lane_spacing_mm": "abc",
        },
        "electrical_baseline": {
            "linear_rail_resistance_ohms_per_m": -0.1,
            "joint_contact_resistance_ohms": "bad",
            "max_permissible_voltage_drop_v": 0.0,
            "max_recommended_current_a": "bad",
            "nominal_supply_voltage_v": {"1:32": -5.0},
        },
    }
    sys_errs = validate_track_system(bad_sys_dict)
    assert any("track_width_mm" in e for e in sys_errs)
    assert any("lane_spacing_mm" in e for e in sys_errs)
    assert any("track_thickness_mm" in e for e in sys_errs)
    assert any("linear_rail_resistance_ohms_per_m" in e for e in sys_errs)
    assert any("nominal_supply_voltage_v" in e for e in sys_errs)


def test_bundled_v24_brands_systems_and_part_resolution(isolated_runtime_root: Path) -> None:
    """Bundled Carrera and Scalextric brands/systems load and resolve onto bundled parts."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    brands = engine.get_brands()
    brand_ids = {b["brand_id"] for b in brands}
    assert {"carrera", "scalextric"} <= brand_ids

    carrera = engine.get_brand("carrera")
    assert carrera is not None
    assert carrera["company_name"] == "Carrera Toys GmbH"
    assert carrera["ui_presentation"]["brand_color_primary"] == "#E2001A"
    assert engine.get_brand("Carrera") is not None
    assert engine.get_brand("nonexistent") is None

    systems = engine.get_systems()
    sys_ids = {s["system_id"] for s in systems}
    assert {"carrera_standard_124_132", "carrera_go", "scalextric_sport_132"} <= sys_ids
    assert len(engine.get_systems(brand_id="carrera")) == 2
    assert engine.get_system("nonexistent") is None

    # Bundled parts carry system_id and resolved brand/system/electrical_baseline
    part_20577 = engine.get_part("20577")
    assert part_20577 is not None
    assert part_20577["system_id"] == "carrera_standard_124_132"
    assert part_20577["resolved_brand"]["brand_id"] == "carrera"
    assert part_20577["resolved_system"]["system_id"] == "carrera_standard_124_132"
    assert part_20577["electrical_baseline"]["linear_rail_resistance_ohms_per_m"] == pytest.approx(
        0.12
    )
    assert part_20577["electrical_baseline"]["joint_contact_resistance_ohms"] == pytest.approx(
        0.015
    )

    part_c8210 = engine.get_part("C8210")
    assert part_c8210 is not None
    assert part_c8210["system_id"] == "scalextric_sport_132"
    assert part_c8210["resolved_brand"]["brand_id"] == "scalextric"
    assert part_c8210["electrical_baseline"]["linear_rail_resistance_ohms_per_m"] == pytest.approx(
        0.15
    )


def test_cascading_inheritance_and_legacy_fallback(isolated_runtime_root: Path) -> None:
    """Parts inherit omitted scales/geometry/electricals; legacy parts infer system_id."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.ensure_user_parts_directories()

    # 1. Part with system_id omitting scales, system_types, width_mm, thickness_mm, lane_spacing_mm
    user_catalog_parts = engine.get_user_catalog_dir() / "parts" / "track"
    inherited_part = _minimal_track_part_without_scales("INH_01", "carrera_standard_124_132")
    (user_catalog_parts / "inh_01.json").write_text(json.dumps(inherited_part), encoding="utf-8")

    # 2. Legacy v2.2 part lacking system_id and using scalar scale/system_type
    legacy_carrera = _minimal_track_part_without_scales("LEG_CAR_01", "carrera_standard_124_132")
    del legacy_carrera["system_id"]
    legacy_carrera["scale"] = "1:24"
    legacy_carrera["system_type"] = "Analogue"
    (user_catalog_parts / "leg_car_01.json").write_text(
        json.dumps(legacy_carrera), encoding="utf-8"
    )

    legacy_scalextric = _minimal_track_part_without_scales("LEG_SCX_01", "scalextric_sport_132")
    del legacy_scalextric["system_id"]
    legacy_scalextric["brand"] = "Scalextric"
    legacy_scalextric["scale"] = "1:32"
    legacy_scalextric["system_type"] = "Digital"
    (user_catalog_parts / "leg_scx_01.json").write_text(
        json.dumps(legacy_scalextric), encoding="utf-8"
    )

    engine.reload_catalog()

    res_inh = engine.get_part("INH_01")
    assert res_inh is not None
    assert res_inh["scales"] == ["1:24", "1:32"]
    assert res_inh["system_types"] == ["analogue", "digital"]
    assert res_inh["surface"]["track_width_mm"] == pytest.approx(198.0)
    assert res_inh["surface"]["width_mm"] == pytest.approx(198.0)
    assert res_inh["surface"]["lane_spacing_mm"] == pytest.approx(99.0)
    assert res_inh["surface"]["thickness_mm"] == pytest.approx(8.0)
    assert "scales" in res_inh["inherited_fields"]
    assert "surface.track_width_mm" in res_inh["inherited_fields"]
    assert engine.validate_part(res_inh) == []

    res_leg_car = engine.get_part("LEG_CAR_01")
    assert res_leg_car is not None
    assert res_leg_car["system_id"] == "carrera_standard_124_132"
    assert res_leg_car["scales"] == ["1:24"]
    assert res_leg_car["system_types"] == ["analogue"]

    res_leg_scx = engine.get_part("LEG_SCX_01")
    assert res_leg_scx is not None
    assert res_leg_scx["system_id"] == "scalextric_sport_132"
    assert res_leg_scx["scales"] == ["1:32"]
    assert res_leg_scx["system_types"] == ["digital"]

    # Also test TrackPart.from_dict with TrackSystem directly
    sys_dict = engine.get_system("carrera_standard_124_132")
    assert sys_dict is not None
    sys_model = TrackSystem.from_dict(sys_dict)
    part_model = TrackPart.from_dict(inherited_part, track_system=sys_model)
    assert part_model.scales == ["1:24", "1:32"]
    assert part_model.system_types == ["analogue", "digital"]
    assert part_model.surface["track_width_mm"] == pytest.approx(198.0)
    assert part_model.to_dict()["system_id"] == "carrera_standard_124_132"


def test_relational_tree_brand_badges_and_dock_readouts(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Tree groups Brand (color pill) -> TrackSystem -> Category -> Part; dock shows v2.4 data."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    view = PartsManagerView(engine=engine, dock=dock)
    qtbot.addWidget(view)
    view.refresh_catalog_tree()

    view.search_input.setText("30352")
    assert view.catalog_tree.topLevelItemCount() == 1
    brand_item = view.catalog_tree.topLevelItem(0)
    assert brand_item is not None
    assert brand_item.text(0) == "Carrera"
    assert not brand_item.icon(0).isNull()
    assert brand_item.data(0, Qt.ItemDataRole.UserRole + 1) == "#E2001A"

    system_item = brand_item.child(0)
    assert system_item is not None
    assert system_item.text(0) == "Carrera Digital 124/132 Standard Track"

    # Display Carrera 30352 (active powerbase) -> dock shows system, baseline, and Layer 4 card
    part_30352 = engine.get_part("30352")
    assert part_30352 is not None
    view.display_part(part_30352)

    assert "Carrera Digital 124/132 Standard Track" in dock.system_standard_label.text()
    assert "0.12" in dock.electrical_baseline_label.text()
    assert "0.015" in dock.electrical_baseline_label.text()
    assert "digital_pwm" in dock.electrical_badge_label.text()
    assert "14.8 V" in dock.electrical_details_label.text()
    assert "3.5 A" in dock.electrical_details_label.text()
    assert "app_connect" in dock.electrical_details_label.text()
    assert not view.layer1_inherited_label.isHidden()
    assert not view.layer2_inherited_label.isHidden()

    # Display passive part (Carrera 20577) -> dock shows Passive Component badge
    part_20577 = engine.get_part("20577")
    assert part_20577 is not None
    view.display_part(part_20577)
    assert dock.electrical_badge_label.text() == PASSIVE_ELECTRICAL_BADGE
    assert dock.electrical_details_label.isHidden()
