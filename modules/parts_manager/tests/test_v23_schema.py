"""Tests for Universal Track Part Specification v2.3 schema, normalization, and indexing."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.validator import (
    TrackPart,
    format_scales,
    format_system_types,
    get_schema_path,
    load_schema,
    normalize_part_metadata,
    validate_track_part,
    validate_v23_metadata,
)
from modules.parts_manager.view import PartsManagerView


def _sample_v23_part() -> dict[str, Any]:
    return {
        "schema_version": "2.3",
        "part_number": "20577",
        "name": "Curve 1/30°",
        "brand": "Carrera",
        "scales": ["1:24", "1:32"],
        "system_types": ["analogue", "digital"],
        "category": "Curve",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 198.0, "y": 0.0},
                {"x": 198.0, "y": 156.0},
                {"x": 0.0, "y": 156.0},
            ],
            "width_mm": 198.0,
            "length_mm": 156.5,
            "thickness_mm": 8.0,
            "sweep_angle_deg": 30.0,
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
                        "position": {"x": 50.0, "y": 0.0},
                    }
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 99.0, "y": 156.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 198.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 50.0, "y": 156.0},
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
                    "p0": {"x": 50.0, "y": 0.0},
                    "p1": {"x": 50.0, "y": 156.0},
                },
            }
        ],
        "interaction": {"sensors": [], "switches": []},
    }


def test_json_schema_file_declares_v23_arrays() -> None:
    """Bundled track_part.schema.json defines scales and system_types array constraints."""
    schema_path = get_schema_path()
    assert schema_path.is_file()
    schema = load_schema()
    assert "scales" in schema["required"]
    assert "system_types" in schema["required"]
    scales_prop = schema["properties"]["scales"]
    assert scales_prop["type"] == "array"
    assert scales_prop["minItems"] == 1
    assert scales_prop["uniqueItems"] is True
    assert set(scales_prop["items"]["enum"]) == {"1:24", "1:32", "1:43", "1:64", "1:87", "custom"}

    systems_prop = schema["properties"]["system_types"]
    assert systems_prop["type"] == "array"
    assert systems_prop["minItems"] == 1
    assert systems_prop["uniqueItems"] is True
    assert systems_prop["default"] == ["analogue", "digital"]


def test_v23_validation_accepts_arrays_and_rejects_invalid_values() -> None:
    """Validator passes valid v2.3 arrays and catches empty, duplicate, or unknown items."""
    valid = _sample_v23_part()
    assert validate_v23_metadata(valid) == []
    assert validate_track_part(valid, allow_legacy=False) == []

    # Empty / missing arrays
    bad_empty = copy.deepcopy(valid)
    bad_empty["scales"] = []
    bad_empty["system_types"] = []
    errs = validate_v23_metadata(bad_empty)
    assert any("'scales' must be a non-empty array" in e for e in errs)
    assert any("'system_types' must be a non-empty array" in e for e in errs)

    # Duplicate and invalid entries
    bad_items = copy.deepcopy(valid)
    bad_items["scales"] = ["1:24", "1:24", "1:18", ""]
    bad_items["system_types"] = ["analogue", "ANALOGUE", "wireless", ""]
    errs = validate_v23_metadata(bad_items)
    assert any("invalid scale '1:18'" in e for e in errs)
    assert any("duplicate scale '1:24'" in e for e in errs)
    assert any("invalid system_type 'wireless'" in e for e in errs)
    assert any("duplicate system_type 'ANALOGUE'" in e for e in errs)

    # Non-dict input
    bad_payload: Any = "not-a-dict"
    assert validate_track_part(bad_payload) == ["Part definition must be a JSON object."]


def test_legacy_scalar_normalization_and_track_part_model() -> None:
    """Legacy scalar scale/system_type fixtures normalize cleanly into v2.3 arrays."""
    legacy = _sample_v23_part()
    del legacy["scales"]
    del legacy["system_types"]
    legacy["scale"] = "1:24"
    legacy["system_type"] = "Analogue"

    # Strict mode rejects missing arrays; legacy mode normalizes and passes
    assert validate_v23_metadata(legacy, allow_legacy=False)
    assert validate_v23_metadata(legacy, allow_legacy=True) == []
    assert validate_track_part(legacy, allow_legacy=True) == []

    normalized = normalize_part_metadata(legacy)
    assert normalized["scales"] == ["1:24"]
    assert normalized["system_types"] == ["analogue"]

    # TrackPart defaults and round-trip
    model = TrackPart.from_dict(legacy)
    assert model.scales == ["1:24"]
    assert model.system_types == ["analogue"]
    assert model.sku == "20577"
    round_trip = model.to_dict()
    assert round_trip["scales"] == ["1:24"]
    assert round_trip["system_types"] == ["analogue"]

    # Format helpers handle arrays and legacy scalars
    assert format_scales({"scales": ["1:24", "1:32"]}) == "1:24, 1:32"
    assert format_scales({"scale": "1:43"}) == "1:43"
    assert format_scales({}) == "—"
    assert format_system_types({"system_types": ["analogue", "digital"]}) == "analogue, digital"
    assert format_system_types({"system_type": "Digital"}) == "digital"
    assert format_system_types({}) == "—"


def test_multi_scale_and_multi_system_catalog_indexing_and_tree(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Carrera 20577 declares 1:24 & 1:32 and appears under both scales in tree & filters."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    part_20577 = engine.get_part("20577")
    assert part_20577 is not None
    assert part_20577["scales"] == ["1:24", "1:32"]
    assert part_20577["system_types"] == ["analogue", "digital"]

    # Matches both 1:24 and 1:32 scale filters, and both analogue and digital system filters
    assert any(p["part_number"] == "20577" for p in engine.get_catalog({"scale": "1:24"}))
    assert any(p["part_number"] == "20577" for p in engine.get_catalog({"scale": "1:32"}))
    assert any(p["part_number"] == "20577" for p in engine.get_catalog({"system": "analogue"}))
    assert any(p["part_number"] == "20577" for p in engine.get_catalog({"system": "digital"}))

    # Tree displays 20577 under Brand -> TrackSystem -> Category -> Part
    view = PartsManagerView(engine=engine)
    qtbot.addWidget(view)
    view.refresh_catalog_tree()
    view.search_input.setText("20577")

    assert view.catalog_tree.topLevelItemCount() == 1
    brand_item = view.catalog_tree.topLevelItem(0)
    assert brand_item is not None
    system_labels = [brand_item.child(i).text(0) for i in range(brand_item.childCount())]
    assert system_labels == ["Carrera Digital 124/132 Standard Track"]

    # Filtering by Scale still retains 20577 under its TrackSystem node
    view.scale_filter.setCurrentText("1:32")
    brand_item_filtered = view.catalog_tree.topLevelItem(0)
    assert brand_item_filtered is not None
    filtered_systems = [
        brand_item_filtered.child(i).text(0) for i in range(brand_item_filtered.childCount())
    ]
    assert filtered_systems == ["Carrera Digital 124/132 Standard Track"]

    # Filtering by System Type works via system_filter combobox
    view.scale_filter.setCurrentText("All Scales")
    view.system_filter.setCurrentText("digital")
    assert view.catalog_tree.topLevelItemCount() == 1
