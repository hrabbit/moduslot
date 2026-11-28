"""Unit tests for PartsManagerEngine (two-tier catalog, indexing, and 4-layer validation)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine


def _make_valid_part(part_number: str = "TEST_01") -> dict[str, Any]:
    return {
        "schema_version": "2026-11-r1-draft.wip.1",
        "part_number": part_number,
        "name": "Test Straight 200mm",
        "brand": "Policar",
        "scale": "1:32",
        "system_type": "Analogue",
        "category": "Straight",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 160.0, "y": 0.0},
                {"x": 160.0, "y": 200.0},
                {"x": 0.0, "y": 200.0},
            ],
            "width_mm": 160.0,
            "length_mm": 200.0,
            "thickness_mm": 7.5,
            "sweep_angle_deg": None,
            "finish": {
                "material": "ABS-Polymer",
                "color_hex": "#1E222A",
                "texture": "textured_asphalt",
                "grip_coefficient": 0.85,
            },
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 80.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": 160.0,
                "direction": "both",
                "latch_type": "both",
                "terminals": [
                    {
                        "terminal_id": "PORT_A_L0",
                        "lane_index": 0,
                        "position": {"x": 40.0, "y": 0.0},
                        "polarity": "standard",
                    }
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 80.0, "y": 200.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 160.0,
                "direction": "both",
                "latch_type": "both",
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 40.0, "y": 200.0},
                        "polarity": "standard",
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
                    "p0": {"x": 40.0, "y": 0.0},
                    "p1": {"x": 40.0, "y": 200.0},
                },
                "profile": {
                    "slot_width_mm": 3.0,
                    "slot_depth_mm": 7.0,
                    "rail_inset_mm": 10.0,
                    "rail_width_mm": 1.2,
                },
                "bidirectional": True,
            }
        ],
        "interaction": {"sensors": [], "switches": []},
    }


def test_two_tier_discovery_and_user_collision_namespacing(
    isolated_runtime_root: Path,
) -> None:
    """Bundled parts and user extensions are scanned; colliding user IDs get user: prefix."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    reindexed_counts: list[int] = []
    engine.catalog_reindexed.connect(reindexed_counts.append)

    engine.start()
    assert engine.is_running is True
    assert reindexed_counts and reindexed_counts[-1] > 50

    user_parts_dir = engine.get_user_parts_dir()
    assert (user_parts_dir / "track").is_dir()
    assert (user_parts_dir / "sets").is_dir()

    # Bundled Carrera 20577 must be present with bundled origin and computed slot arc lengths
    part_20577 = engine.get_part("20577")
    assert part_20577 is not None
    assert part_20577["origin"] == "bundled"
    assert part_20577["brand"] == "Carrera"
    assert part_20577["slots"][0]["arc_length_mm"] == pytest.approx(130.9, abs=0.1)
    assert part_20577["slots"][1]["arc_length_mm"] == pytest.approx(182.74, abs=0.1)

    # Lookup by qualified_id also works
    assert engine.get_part(part_20577["qualified_id"]) is not None
    assert engine.get_part("nonexistent_part") is None
    assert len(engine.get_connection_ports("20577")) == 2
    assert engine.get_connection_ports("nonexistent_part") == []

    # Sets are discovered and deduplicated
    sets = engine.get_sets()
    assert len(sets) >= 3
    assert any(s["set_number"] == "30018" for s in sets)

    # Add a brand-new user part, a colliding user part (20577), a user set, and malformed JSON
    custom_part = _make_valid_part("CUSTOM_99")
    (user_parts_dir / "track" / "custom_99.json").write_text(
        json.dumps(custom_part),
        encoding="utf-8",
    )
    colliding_part = _make_valid_part("20577")
    colliding_part["name"] = "User Custom 20577"
    (user_parts_dir / "track" / "override_20577.json").write_text(
        json.dumps(colliding_part),
        encoding="utf-8",
    )
    user_set = {
        "entity_type": "track_set",
        "set_number": "30018",
        "name": "User Remixed Set",
        "brand": "Carrera",
        "scale": "1:24",
    }
    (user_parts_dir / "sets" / "user_set.json").write_text(
        json.dumps(user_set),
        encoding="utf-8",
    )
    (user_parts_dir / "track" / "broken.json").write_text("{not valid json", encoding="utf-8")
    (user_parts_dir / "track" / "list.json").write_text("[1, 2, 3]", encoding="utf-8")

    new_count = engine.reload_catalog()
    # CUSTOM_99 adds 1 new part; colliding 20577 cleanly overrides the bundled 20577
    assert new_count == reindexed_counts[0] + 1

    user_custom = engine.get_part("CUSTOM_99")
    assert user_custom is not None
    assert user_custom["origin"] == "user"

    user_overridden = engine.get_part("20577")
    assert user_overridden is not None
    assert user_overridden["origin"] == "user"
    assert user_overridden["name"] == "User Custom 20577"

    user_sets = engine.get_sets({"origin": "user"})
    assert len(user_sets) == 1
    assert user_sets[0]["id"] == "30018"


def test_catalog_filtering_facets_and_selection(isolated_runtime_root: Path) -> None:
    """Catalog supports filtering by brand, scale, system, category, and free-text search."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    facets = engine.get_index_facets()
    assert "Carrera" in facets["brands"]
    assert "1:24" in facets["scales"]
    assert facets["categories"]

    carrera_curves = engine.get_catalog({"brand": "carrera", "scale": "1:24", "category": "curve"})
    assert carrera_curves
    assert all(p["brand"].lower() == "carrera" for p in carrera_curves)
    assert all("1:24" in p["scales"] for p in carrera_curves)

    digital_parts = engine.get_catalog({"system": "digital"})
    assert digital_parts
    assert all("digital" in [s.lower() for s in p["system_types"]] for p in digital_parts)

    search_hits = engine.get_catalog({"search": "20577"})
    assert len(search_hits) == 1
    assert search_hits[0]["part_number"] == "20577"

    # Empty / "All" criteria are ignored
    all_parts = engine.get_catalog({"brand": "All", "scale": None, "category": "*"})
    assert len(all_parts) == len(engine.get_catalog())

    selected_events: list[dict[str, Any]] = []
    engine.part_selected.connect(selected_events.append)
    selected = engine.select_part("20577")
    assert selected is not None
    assert engine.selected_part_id == "20577"
    assert len(selected_events) == 1
    assert engine.select_part("missing_id") is None


def test_four_layer_validator_valid_and_invalid_parts(isolated_runtime_root: Path) -> None:
    """Validator passes compliant bundled parts and catches Layer 1–4 topology errors."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    # Valid passive part (Carrera 20577) and active Layer 4 part (Carrera 30347)
    part_20577 = engine.get_part("20577")
    part_30347 = engine.get_part("30347")
    assert part_20577 is not None
    assert part_30347 is not None
    assert engine.validate_part(part_20577) == []
    assert engine.validate_part(part_30347) == []

    # Layer 1 failures
    bad_l1 = copy.deepcopy(_make_valid_part())
    bad_l1["surface"]["boundary_polygon"] = [{"x": 0.0, "y": 0.0}, {"x": 10.0, "y": 0.0}]
    bad_l1["surface"]["width_mm"] = -5.0
    bad_l1["surface"]["length_mm"] = 0.0
    bad_l1["surface"]["thickness_mm"] = 0.0
    l1_errors = engine.validate_part(bad_l1)
    assert any("boundary_polygon" in err for err in l1_errors)
    assert any("track width" in err for err in l1_errors)
    assert any("length_mm" in err for err in l1_errors)
    assert any("thickness_mm" in err for err in l1_errors)

    assert any("surface" in err for err in engine.validate_part({"ports": [], "slots": []}))

    # Layer 2 failures: duplicate port_id, non-unit normal, missing terminal coords
    bad_l2 = copy.deepcopy(_make_valid_part())
    bad_l2["ports"][1]["port_id"] = "PORT_A"
    bad_l2["ports"][0]["normal"] = {"dx": 3.0, "dy": 4.0}
    bad_l2["ports"][0]["terminals"][0]["position"] = {"x": 1.0}
    l2_errors = engine.validate_part(bad_l2)
    assert any("duplicate port_id" in err for err in l2_errors)
    assert any("unit length" in err for err in l2_errors)
    assert any("invalid position" in err for err in l2_errors)

    # Layer 3 failures: disconnected terminals and invalid geometry
    bad_l3 = copy.deepcopy(_make_valid_part())
    bad_l3["slots"][0]["start_terminal_id"] = "UNKNOWN_START"
    bad_l3["slots"][0]["end_terminal_id"] = "UNKNOWN_END"
    bad_l3["slots"][0]["geometry"] = {"type": "unsupported_curve"}
    l3_errors = engine.validate_part(bad_l3)
    assert any("start_terminal_id" in err for err in l3_errors)
    assert any("end_terminal_id" in err for err in l3_errors)
    assert any("invalid geometry" in err for err in l3_errors)

    # Layer 4 failures: invalid sensor slot, switch branch, default_slot, trigger_sensor
    bad_l4 = copy.deepcopy(_make_valid_part())
    bad_l4["interaction"] = {
        "sensors": [
            {
                "sensor_id": "S1",
                "sensor_type": "ir_optical",
                "position": {"x": 40.0, "y": 50.0},
                "monitored_slot_id": "NO_SUCH_SLOT",
            }
        ],
        "switches": [
            {
                "switch_id": "SW1",
                "default_slot_id": "MISSING_DEFAULT",
                "trigger_sensor_id": "UNKNOWN_SENSOR",
                "branches": [
                    {"state_name": "straight", "active_slot_id": "SLOT_L0"},
                    {"state_name": "divert", "active_slot_id": "UNKNOWN_BRANCH"},
                ],
            }
        ],
    }
    l4_errors = engine.validate_part(bad_l4)
    assert any("monitored_slot_id" in err for err in l4_errors)
    assert any("default_slot_id" in err for err in l4_errors)
    assert any("UNKNOWN_BRANCH" in err for err in l4_errors)
    assert any("trigger_sensor_id" in err for err in l4_errors)
