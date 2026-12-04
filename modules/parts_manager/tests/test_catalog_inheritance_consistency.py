"""Automated Tier 2 TrackSystem property inheritance & catalog consistency audit tests."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.models import TrackPart, TrackSystem, apply_system_defaults
from modules.parts_manager.validator import validate_track_part, validate_track_system


def _load_lib_module(filename: str) -> Any:
    path = Path(__file__).resolve().parent.parent / "libs" / "engine" / filename
    mod_name = f"_test_lib_{path.stem}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


# Documented specialized structural width overrides per TrackSystem.
_ALLOWED_WIDTH_OVERRIDES: dict[str, dict[str, float]] = {
    "scalextric_sport_132": {
        "C7016 (CC)": 78.0,  # Single-lane pit lane straight
        "C7017": 78.0,  # Single-lane pit lane curve
        "C8228 (BD)": 45.0,  # Outer track border (non-slotted)
        "C8210": 409.0,  # 90-degree crossover footprint
    },
    "carrera_standard_124_132": {
        "20587": 345.0,  # 90-degree crossing footprint
        "30341": 99.0,  # Single-lane pit lane straight
        "30356-IN": 297.0,  # Pit lane entry adapter (3-lane wide)
        "30356-OUT": 297.0,  # Pit lane exit adapter (3-lane wide)
        "30373-B": 144.0,  # Narrowed hairpin/chicane section
    },
    "afx_ho_164": {
        "AFX-70611": 228.6,  # 90-degree intersection footprint
        "AFX-70614": 152.4,  # Monolithic dual-roadbed 15" hairpin turnaround (2 x 76.2 mm)
        "AFX-70617-LR": 152.4,  # 9x6" left-to-right chicane footprint (76.2 mm + 76.2 mm offset)
        "AFX-70617-RL": 152.4,  # 9x6" right-to-left chicane footprint (76.2 mm + 76.2 mm offset)
    },
}


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def test_all_bundled_track_systems_have_complete_tier2_defaults(tmp_path: Path) -> None:
    """Every bundled TrackSystem defines valid slot_profile, conductor_rails, and surface_finish."""
    engine = _make_engine(tmp_path)
    systems = {s["system_id"]: s for s in engine.get_systems()}
    assert {"scalextric_sport_132", "carrera_standard_124_132", "carrera_go"} <= set(systems)

    for sys_id, sys_dict in systems.items():
        assert validate_track_system(sys_dict) == [], f"Invalid TrackSystem {sys_id}"
        geom = sys_dict["geometry_defaults"]
        assert "slot_profile" in geom
        assert float(geom["slot_profile"]["slot_width_mm"]) > 0.0
        assert float(geom["slot_profile"]["slot_depth_mm"]) > 0.0
        assert "conductor_rails" in geom
        assert float(geom["conductor_rails"]["rail_width_mm"]) > 0.0
        assert float(geom["conductor_rails"]["rail_inset_from_slot_edge_mm"]) > 0.0
        assert "latch_mechanism" in geom
        assert "surface_finish" in geom
        assert float(geom["surface_finish"]["friction_coefficient"]) > 0.0

    scx = systems["scalextric_sport_132"]
    scx_geom = scx["geometry_defaults"]
    assert scx_geom["track_width_mm"] == pytest.approx(156.0)
    assert scx_geom["lane_spacing_mm"] == pytest.approx(78.0)
    assert scx_geom["track_thickness_mm"] == pytest.approx(8.0)
    assert scx_geom["slot_profile"]["slot_width_mm"] == pytest.approx(2.5)
    assert scx_geom["slot_profile"]["slot_depth_mm"] == pytest.approx(7.0)
    assert scx_geom["conductor_rails"]["rail_width_mm"] == pytest.approx(2.0)
    assert scx_geom["conductor_rails"]["rail_inset_from_slot_edge_mm"] == pytest.approx(6.0)
    assert scx_geom["surface_finish"]["friction_coefficient"] == pytest.approx(0.88)
    assert scx["electrical_baseline"]["nominal_supply_voltage_v"] == pytest.approx(14.8)


def test_universal_system_resolution_for_all_registered_parts(tmp_path: Path) -> None:
    """Every track part with a registered brand/system resolves to a valid Tier 2 TrackSystem."""
    engine = _make_engine(tmp_path)
    valid_system_ids = {s["system_id"] for s in engine.get_systems()}
    registered_brand_names = {b["name"].strip().lower() for b in engine.get_brands()}

    catalog = engine.get_catalog()
    assert len(catalog) > 0

    for part in catalog:
        part_id = part["part_number"]
        sys_id = part.get("system_id")
        brand_lower = str(part.get("brand", "")).strip().lower()

        if brand_lower in registered_brand_names:
            assert sys_id is not None, f"Part '{part_id}' ({part['brand']}) is missing system_id"

        if sys_id is not None:
            assert sys_id in valid_system_ids, (
                f"Part '{part_id}' references unknown system_id '{sys_id}'"
            )
            assert isinstance(part.get("resolved_system"), dict), (
                f"Part '{part_id}' did not populate resolved_system for '{sys_id}'"
            )
            assert part["resolved_system"]["system_id"] == sys_id
            if part.get("slots"):
                assert validate_track_part(part, allow_legacy=True) == []


def test_inheritance_parity_across_all_parts_per_system(tmp_path: Path) -> None:
    """All slotted pieces in a TrackSystem resolve to strictly identical slot/rail geometry."""
    engine = _make_engine(tmp_path)
    systems = {s["system_id"]: s for s in engine.get_systems()}

    for sys_id, sys_dict in systems.items():
        expected_sw = float(sys_dict["geometry_defaults"]["slot_profile"]["slot_width_mm"])
        expected_sd = float(sys_dict["geometry_defaults"]["slot_profile"]["slot_depth_mm"])
        expected_inset = float(
            sys_dict["geometry_defaults"]["conductor_rails"]["rail_inset_from_slot_edge_mm"]
        )

        system_parts = engine.get_catalog({"system_id": sys_id})
        assert len(system_parts) > 0, f"No parts found for system '{sys_id}'"

        observed_profiles: set[tuple[float, float, float]] = set()
        for part in system_parts:
            part_id = part["part_number"]
            for slot in part.get("slots", []):
                profile = slot.get("profile")
                assert isinstance(profile, dict), f"{part_id} slot missing resolved profile"
                sw = float(profile["slot_width_mm"])
                sd = float(profile["slot_depth_mm"])
                inset = float(profile["rail_inset_mm"])
                assert sw == pytest.approx(expected_sw, abs=0.0), (
                    f"{part_id} slot_width_mm mismatch: {sw} != {expected_sw}"
                )
                assert sd == pytest.approx(expected_sd, abs=0.0), (
                    f"{part_id} slot_depth_mm mismatch: {sd} != {expected_sd}"
                )
                assert inset == pytest.approx(expected_inset, abs=0.0), (
                    f"{part_id} rail_inset_mm mismatch: {inset} != {expected_inset}"
                )
                observed_profiles.add((sw, sd, inset))

        assert observed_profiles == {(expected_sw, expected_sd, expected_inset)}


def test_scalextric_seam_parity_between_straights_curves_chicanes_crossovers(
    tmp_path: Path,
) -> None:
    """Zero discrepancy (Δ = 0.0 mm) across C8205, C8206, C8278, C8201, C8246 G/H, C8203, C8210."""
    engine = _make_engine(tmp_path)
    part_ids = [
        "C8205",  # Standard Straight
        "C8206 (C)",  # Radius 2 45° Curve
        "C8278 (V)",  # Radius 1 22.5° Curve
        "C8201 (J)",  # Radius 1 90° Chicane Squeeze
        "C8246 (G)",  # Side Swipe Chicane Entry
        "C8246 (H)",  # Side Swipe Chicane Exit
        "C8203 (E)",  # Radius 2 Racing Curve Crossover 90°
        "C8210",  # 90° Crossover
    ]

    parts = [engine.get_part(pid) for pid in part_ids]
    assert all(p is not None for p in parts)

    ref = parts[0]
    assert ref is not None
    ref_profile = ref["slots"][0]["profile"]
    assert ref_profile["slot_width_mm"] == pytest.approx(2.5)
    assert ref_profile["slot_depth_mm"] == pytest.approx(7.0)
    assert ref_profile["rail_inset_mm"] == pytest.approx(6.0)
    assert ref["surface"]["thickness_mm"] == pytest.approx(8.0)
    assert ref["surface"]["friction_coefficient"] == pytest.approx(0.88)

    for part in parts[1:]:
        assert part is not None
        assert part["surface"]["thickness_mm"] == pytest.approx(8.0)
        for slot in part["slots"]:
            prof = slot["profile"]
            assert abs(prof["slot_width_mm"] - ref_profile["slot_width_mm"]) == 0.0
            assert abs(prof["slot_depth_mm"] - ref_profile["slot_depth_mm"]) == 0.0
            assert abs(prof["rail_inset_mm"] - ref_profile["rail_inset_mm"]) == 0.0


def test_catalog_override_audit_no_redundant_leaf_slot_profiles(tmp_path: Path) -> None:
    """Raw catalog JSONs under registered systems must not redundantly hardcode slot profiles."""
    engine = _make_engine(tmp_path)
    systems = {s["system_id"]: s for s in engine.get_systems()}
    parts_dir = engine.get_bundled_parts_dir() / "track"

    for json_path in sorted(parts_dir.glob("*.json")):
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        if raw.get("entity_type") in ("set", "track_set") or (
            "set_number" in raw and "surface" not in raw
        ):
            continue
        sys_id = raw.get("system_id")
        if sys_id not in systems:
            continue

        part_id = str(raw.get("part_number") or json_path.stem)
        # 1. No redundant leaf slot.profile overrides on standard catalog parts
        for slot in raw.get("slots", []):
            assert "profile" not in slot, (
                f"{json_path.name} ({part_id}) redundantly defines leaf slot.profile; "
                "must inherit from Tier 2 TrackSystem."
            )

        # 2. Any width_mm differing from TrackSystem default must be documented
        sys_width = float(systems[sys_id]["geometry_defaults"]["track_width_mm"])
        raw_width = raw.get("surface", {}).get("width_mm")
        if raw_width is not None and float(raw_width) != pytest.approx(sys_width):
            allowed = _ALLOWED_WIDTH_OVERRIDES.get(sys_id, {})
            assert part_id in allowed, (
                f"{json_path.name} ({part_id}) overrides width_mm={raw_width} "
                f"(system default {sys_width}) without documented structural justification."
            )
            assert float(raw_width) == pytest.approx(allowed[part_id])


def test_cascading_inheritance_and_explicit_override_preservation() -> None:
    """TrackPart.from_dict, apply_system_defaults, and libs.engine.loader cascade & preserve."""
    sys_payload: dict[str, Any] = {
        "schema_version": "2.5",
        "system_id": "test_sys",
        "brand_id": "test_brand",
        "name": "Test System",
        "scales": ["1:32"],
        "system_types": ["analogue", "digital"],
        "geometry_defaults": {
            "track_width_mm": 156.0,
            "lane_spacing_mm": 78.0,
            "track_thickness_mm": 8.0,
            "slot_profile": {"slot_width_mm": 2.5, "slot_depth_mm": 7.0},
            "conductor_rails": {
                "rail_width_mm": 2.0,
                "rail_inset_from_slot_edge_mm": 6.0,
                "material": "plated_steel",
            },
            "latch_mechanism": {"type": "tab_and_socket", "gender_pairing": "both"},
            "surface_finish": {
                "material": "ABS-Polymer",
                "color_hex": "#2B2B2B",
                "texture": "textured_asphalt",
                "friction_coefficient": 0.88,
            },
        },
        "electrical_baseline": {
            "nominal_supply_voltage_v": 14.8,
            "linear_rail_resistance_ohms_per_m": 0.15,
            "joint_contact_resistance_ohms": 0.02,
            "max_recommended_current_a": 3.0,
            "max_permissible_voltage_drop_v": 2.0,
        },
    }
    track_system = TrackSystem.from_dict(sys_payload)

    # Minimal part omitting slot.profile, thickness, finish, latch_type, and electrical defaults
    raw_part: dict[str, Any] = {
        "part_number": "TEST-1",
        "name": "Test Straight",
        "brand": "Test",
        "system_id": "test_sys",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 78.0, "y": 0.0},
                {"x": 78.0, "y": 175.0},
                {"x": 0.0, "y": 175.0},
            ],
            "width_mm": 78.0,  # Explicit single-lane override!
        },
        "ports": [
            {
                "port_id": "P1",
                "position": {"x": 39.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": 78.0,
                "terminals": [],
            }
        ],
        "slots": [
            {
                "slot_id": "S0",
                "start_terminal_id": "T0",
                "end_terminal_id": "T1",
                "geometry": {
                    "type": "line",
                    "p0": {"x": 39.0, "y": 0.0},
                    "p1": {"x": 39.0, "y": 175.0},
                },
            }
        ],
        "electrical": {"is_power_feed": True, "feed_type": "analogue_dc"},
    }

    # 1. TrackPart.from_dict preserves width override and inherits everything else
    model_part = TrackPart.from_dict(raw_part, track_system=track_system)
    assert model_part.surface["width_mm"] == pytest.approx(78.0)
    assert model_part.surface["track_width_mm"] == pytest.approx(78.0)
    assert model_part.surface["thickness_mm"] == pytest.approx(8.0)
    assert model_part.surface["friction_coefficient"] == pytest.approx(0.88)
    assert model_part.surface["finish"]["color_hex"] == "#2B2B2B"
    assert model_part.ports[0]["latch_type"] == "both"
    assert model_part.slots[0]["profile"]["slot_width_mm"] == pytest.approx(2.5)
    assert model_part.slots[0]["profile"]["slot_depth_mm"] == pytest.approx(7.0)
    assert model_part.slots[0]["profile"]["rail_inset_mm"] == pytest.approx(6.0)
    assert model_part.electrical is not None
    assert model_part.electrical.supply_voltage_v == pytest.approx(14.8)
    assert model_part.electrical.max_current_a == pytest.approx(3.0)

    # 2. apply_system_defaults returns accurate inherited provenance keys
    mutable_copy = json.loads(json.dumps(raw_part))
    inherited_keys = apply_system_defaults(mutable_copy, track_system)
    assert "slots.profile.slot_width_mm" in inherited_keys
    assert "slots.profile.slot_depth_mm" in inherited_keys
    assert "slots.profile.rail_inset_mm" in inherited_keys
    assert "surface.thickness_mm" in inherited_keys
    assert "surface.friction_coefficient" in inherited_keys
    assert "electrical.supply_voltage_v" in inherited_keys

    # 3. Standalone libs.engine.models & libs.engine.loader also cascade identically
    lib_models = _load_lib_module("models.py")
    lib_loader = _load_lib_module("loader.py")
    lib_sys = lib_models.TrackSystem.from_dict(sys_payload)
    lib_part = lib_models.TrackPart.from_dict(raw_part, track_system=lib_sys)
    assert lib_part.surface is not None
    assert lib_part.surface.width_mm == pytest.approx(78.0)
    assert lib_part.surface.thickness_mm == pytest.approx(8.0)
    assert lib_part.surface.finish["friction_coefficient"] == pytest.approx(0.88)
    assert lib_part.slots[0].profile["slot_width_mm"] == pytest.approx(2.5)
    assert lib_part.slots[0].profile["slot_depth_mm"] == pytest.approx(7.0)
    assert lib_part.slots[0].profile["rail_inset_mm"] == pytest.approx(6.0)

    loader = lib_loader.CatalogLoader()
    resolved = loader.resolve_part(raw_part, {"test_sys": sys_payload})
    assert resolved["slots"][0]["profile"]["rail_inset_mm"] == pytest.approx(6.0)
    assert resolved["surface"]["thickness_mm"] == pytest.approx(8.0)
    assert resolved["surface"]["friction_coefficient"] == pytest.approx(0.88)
    assert lib_loader.resolve_part_inheritance(raw_part, None)["surface"][
        "width_mm"
    ] == pytest.approx(78.0)
