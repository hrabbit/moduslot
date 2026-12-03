"""Tests for Universal Track Part Specification v2.5 Five-Tier Hierarchy & Carrera GO mapping."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.exporters.pdf_exporter import export_part_to_pdf
from modules.parts_manager.models import (
    SPEC_VERSION,
    Assembly,
    Brand,
    ElectricalLayer,
    TrackPart,
    TrackSet,
    TrackSystem,
)
from modules.parts_manager.validator import (
    get_assembly_schema_path,
    get_brand_schema_path,
    get_schema_path,
    get_trackset_schema_path,
    get_tracksystem_schema_path,
    load_assembly_schema,
    load_brand_schema,
    load_schema,
    load_trackset_schema,
    load_tracksystem_schema,
    validate_assembly,
    validate_brand,
    validate_track_part,
    validate_track_set,
    validate_track_system,
)


def _sample_assembly_dict(part_number: str = "30365_ASM") -> dict[str, Any]:
    return {
        "schema_version": "2.5",
        "part_number": part_number,
        "name": "Digital Curve Lane Changer Assembly",
        "brand": "Carrera",
        "system_id": "carrera_standard_124_132",
        "is_assembly": True,
        "scales": ["1:24", "1:32"],
        "system_types": ["digital"],
        "category": "Digital Lane Changer",
        "assembly_info": {
            "component_parts": [
                {"part_number": "30365-A", "instance_id": "SEG_A", "offset_y_mm": 0.0},
                {"part_number": "30365-B", "instance_id": "SEG_B", "offset_y_mm": 345.0},
            ],
            "joint_offsets_y": [345.0],
            "internal_joint_count": 1,
        },
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 198.0, "y": 0.0},
                {"x": 198.0, "y": 690.0},
                {"x": 0.0, "y": 690.0},
            ],
            "width_mm": 198.0,
            "length_mm": 690.0,
            "thickness_mm": 8.0,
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
                "position": {"x": 99.0, "y": 690.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 198.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 49.5, "y": 690.0},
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
                    "p1": {"x": 49.5, "y": 690.0},
                },
            }
        ],
    }


def _sample_set_dict() -> dict[str, Any]:
    return {
        "schema_version": "2.5",
        "entity_type": "set",
        "set_number": "62552",
        "name": "Carrera GO!!! DTM Speed Challenge Boxed Set",
        "brand": "Carrera",
        "brand_id": "carrera",
        "system_id": "carrera_go",
        "scales": ["1:43"],
        "system_types": ["analogue"],
        "packaging": {
            "box_length_mm": 580.0,
            "box_width_mm": 400.0,
            "box_height_mm": 100.0,
            "weight_g": 3600.0,
            "ean": "4007486625525",
        },
        "inventory": [
            {"part_number": "61602", "quantity": 6, "description": "Standard Straight 342mm"},
            {"part_number": "61609", "quantity": 4, "description": "Curve 1/90°"},
        ],
        "accessories": ["2x Carrera GO!!! Turbo Controllers"],
        "layouts": [{"name": "DTM Oval", "running_length_mm": 4900.0}],
    }


def test_v25_five_tier_schemas_and_dataclasses() -> None:
    """All five v2.5 JSON schemas (Tiers 1–5) load and dataclasses round-trip cleanly."""
    assert SPEC_VERSION == "2.5"

    # Verify all 5 bundled JSON schema files exist and declare v2.5 IDs
    for path_fn, load_fn, expected_id in (
        (get_brand_schema_path, load_brand_schema, "brand.v2.5.schema.json"),
        (get_tracksystem_schema_path, load_tracksystem_schema, "tracksystem.v2.5.schema.json"),
        (get_schema_path, load_schema, "track_part.v2.5.schema.json"),
        (get_assembly_schema_path, load_assembly_schema, "assembly.v2.5.schema.json"),
        (get_trackset_schema_path, load_trackset_schema, "track_set.v2.5.schema.json"),
    ):
        assert path_fn().is_file()
        schema = load_fn()
        assert expected_id in schema["$id"]

    # Tier 1: Brand
    brand_raw = {
        "schema_version": "2.5",
        "brand_id": "carrera",
        "name": "Carrera",
        "company_name": "Carrera Toys GmbH",
        "trademarks": ["Carrera", "Carrera GO!!!", "Carrera"],
        "headquarters": "Puch bei Hallein, Austria",
        "website": "https://www.carrera-toys.com",
        "ui_presentation": {"brand_color_primary": "#E2001A", "brand_color_secondary": "#FFFFFF"},
    }
    assert validate_brand(brand_raw) == []
    brand = Brand.from_dict(brand_raw)
    assert brand.brand_id == "carrera"
    assert brand.trademarks == ["Carrera", "Carrera GO!!!"]
    assert brand.to_dict()["trademarks"] == ["Carrera", "Carrera GO!!!"]

    # Tier 2: TrackSystem
    sys_raw = {
        "schema_version": "2.5",
        "system_id": "carrera_go",
        "brand_id": "carrera",
        "name": "Carrera GO!!!",
        "scales": ["1:43", "1:64"],
        "system_types": ["analogue", "digital"],
        "geometry_defaults": {
            "track_width_mm": 114.0,
            "lane_spacing_mm": 57.0,
            "track_thickness_mm": 8.0,
        },
        "electrical_baseline": {
            "nominal_supply_voltage_v": 14.8,
            "max_recommended_current_a": 0.7,
            "linear_rail_resistance_ohms_per_m": 0.24,
            "joint_contact_resistance_ohms": 0.03,
            "max_permissible_voltage_drop_v": 2.0,
        },
    }
    assert validate_track_system(sys_raw) == []
    system = TrackSystem.from_dict(sys_raw)
    assert system.brand_id == "carrera"
    assert system.system_id == "carrera_go"

    # Tier 3: TrackPart with optional Layer 4 ElectricalLayer
    part = TrackPart.from_dict(
        {
            "part_number": "61602",
            "name": "Standard Straight 342mm",
            "brand": "Carrera",
            "system_id": "carrera_go",
            "category": "Straight",
            "electrical": {"is_power_feed": False},
        },
        track_system=system,
    )
    assert part.system_id == "carrera_go"
    assert part.scales == ["1:43", "1:64"]
    assert isinstance(part.electrical, ElectricalLayer)
    assert part.is_assembly is False

    # Tier 4: Assembly
    asm_raw = _sample_assembly_dict()
    assert validate_assembly(asm_raw) == []
    asm = Assembly.from_dict(asm_raw)
    assert asm.is_assembly is True
    assert asm.system_id == "carrera_standard_124_132"
    assert len(asm.component_parts) == 2
    assert asm.joint_offsets_y == [345.0]
    asm_dumped = asm.to_dict()
    assert asm_dumped["is_assembly"] is True
    assert "assembly_info" in asm_dumped

    # Tier 4 validation error paths
    bad_asm: Any = "not-a-dict"
    assert validate_assembly(bad_asm)
    invalid_asm = _sample_assembly_dict()
    invalid_asm["is_assembly"] = False
    invalid_asm["system_id"] = ""
    invalid_asm["assembly_info"] = {"component_parts": ["only_one"], "joint_offsets_y": ["bad"]}
    asm_errs = validate_assembly(invalid_asm)
    assert any("is_assembly" in e for e in asm_errs)
    assert any("system_id" in e for e in asm_errs)
    assert any("component_parts" in e for e in asm_errs)
    assert any("joint_offsets_y" in e for e in asm_errs)

    # Tier 5: TrackSet
    set_raw = _sample_set_dict()
    assert validate_track_set(set_raw) == []
    track_set = TrackSet.from_dict(set_raw, track_system=system)
    assert track_set.entity_type == "set"
    assert track_set.brand_id == "carrera"
    assert track_set.system_id == "carrera_go"
    assert len(track_set.inventory) == 2
    set_dumped = track_set.to_dict()
    assert set_dumped["entity_type"] == "set"
    assert set_dumped["brand_id"] == "carrera"
    assert set_dumped["system_id"] == "carrera_go"

    # Tier 5 validation error paths
    bad_set: Any = "not-a-dict"
    assert validate_track_set(bad_set)
    invalid_set = {
        "entity_type": "invalid",
        "set_number": "",
        "name": "",
        "inventory": [{"part_number": "", "quantity": 0}],
        "packaging": {"box_length_mm": -10.0, "weight_g": "heavy"},
    }
    set_errs = validate_track_set(invalid_set)
    assert any("entity_type" in e for e in set_errs)
    assert any("set_number" in e for e in set_errs)
    assert any("brand" in e for e in set_errs)
    assert any("quantity" in e for e in set_errs)
    assert any("box_length_mm" in e for e in set_errs)
    assert any("weight_g" in e for e in set_errs)


def test_only_corporate_brands_registered_and_carrera_go_mapped_to_carrera(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Only carrera and scalextric are Tier 1 Brands; Carrera GO resolves under carrera."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    # 1. Only legitimate corporate manufacturers exist as Tier 1 Brand entities
    brands = engine.get_brands()
    brand_ids = {b["brand_id"] for b in brands}
    assert brand_ids == {"afx", "carrera", "scalextric"}
    assert "carrera_go" not in brand_ids
    assert not (engine.get_bundled_catalog_dir() / "brands" / "carrera_go.json").exists()

    # 2. Carrera GO is a Tier 2 TrackSystem linking upward to brand_id == "carrera"
    go_system = engine.get_system("carrera_go")
    assert go_system is not None
    assert go_system["brand_id"] == "carrera"
    assert go_system["name"] == "Carrera GO!!!"
    assert go_system["scales"] == ["1:43", "1:64"]
    assert go_system["geometry_defaults"]["track_width_mm"] == pytest.approx(114.0)
    assert go_system["geometry_defaults"]["lane_spacing_mm"] == pytest.approx(57.0)
    assert go_system["geometry_defaults"]["track_thickness_mm"] == pytest.approx(8.0)

    carrera_systems = {s["system_id"] for s in engine.get_systems(brand_id="carrera")}
    assert carrera_systems == {"carrera_standard_124_132", "carrera_go"}

    # 3. Bundled Carrera GO parts resolve to brand_id="carrera" and system_id="carrera_go"
    part_61602 = engine.get_part("61602")
    assert part_61602 is not None
    assert part_61602["brand"] == "Carrera"
    assert part_61602["brand_id"] == "carrera"
    assert part_61602["system_id"] == "carrera_go"
    assert part_61602["resolved_brand"]["brand_id"] == "carrera"
    assert part_61602["resolved_system"]["name"] == "Carrera GO!!!"
    assert validate_track_part(part_61602) == []

    # 4. Bundled Carrera GO Tier 5 boxed set links to brand_id="carrera" & system_id="carrera_go"
    set_62552 = engine.get_set("62552")
    assert set_62552 is not None
    assert set_62552["entity_type"] == "set"
    assert set_62552["brand"] == "Carrera"
    assert set_62552["brand_id"] == "carrera"
    assert set_62552["system_id"] == "carrera_go"
    assert engine.validate_set(set_62552) == []

    # 5. Legacy fallback: "brand": "Carrera GO!!!" without system_id maps to carrera/carrera_go
    user_track_dir = engine.get_user_catalog_dir() / "parts" / "track"
    legacy_go = {
        "part_number": "LEGACY_GO_01",
        "name": "Legacy GO Straight",
        "brand": "Carrera GO!!!",
        "scales": ["1:43"],
        "system_types": ["analogue"],
        "category": "Straight",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 114.0, "y": 0.0},
                {"x": 114.0, "y": 342.0},
                {"x": 0.0, "y": 342.0},
            ],
            "length_mm": 342.0,
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 57.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": 114.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_A_L0",
                        "lane_index": 0,
                        "position": {"x": 28.5, "y": 0.0},
                    }
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 57.0, "y": 342.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 114.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 28.5, "y": 342.0},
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
                    "p0": {"x": 28.5, "y": 0.0},
                    "p1": {"x": 28.5, "y": 342.0},
                },
            }
        ],
    }
    (user_track_dir / "legacy_go_01.json").write_text(json.dumps(legacy_go), encoding="utf-8")

    # Also drop a Tier 4 Assembly into user catalog to verify engine.get_assemblies()
    asm_dict = _sample_assembly_dict("USER_ASM_01")
    (user_track_dir / "user_asm_01.json").write_text(json.dumps(asm_dict), encoding="utf-8")

    engine.reload_catalog()

    resolved_legacy = engine.get_part("LEGACY_GO_01")
    assert resolved_legacy is not None
    assert resolved_legacy["brand"] == "Carrera"
    assert resolved_legacy["brand_id"] == "carrera"
    assert resolved_legacy["system_id"] == "carrera_go"
    assert resolved_legacy["resolved_brand"]["brand_id"] == "carrera"
    assert resolved_legacy["resolved_system"]["system_id"] == "carrera_go"

    assemblies = engine.get_assemblies()
    assert any(a["part_number"] == "USER_ASM_01" for a in assemblies)
    assert engine.validate_part(asm_dict) == []

    # 6. Export Carrera GO part to PDF cleanly
    go_pdf = tmp_path / "carrera_go_61602.pdf"
    assert export_part_to_pdf(part_61602, go_pdf) is True
    assert go_pdf.is_file()
    assert go_pdf.read_bytes().startswith(b"%PDF")
