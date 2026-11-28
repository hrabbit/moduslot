"""Tests for the layered ~/.slotforge/catalog/ user overlay, overrides, and UI indicators."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from pytestqt.qtbot import QtBot

from modules.parts_manager.catalog import USER_CATALOG_TIERS
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import PartsManagerView
from slotforge.services.event_bus import EventBus


def _make_user_part(
    part_number: str,
    *,
    name: str,
    brand: str,
    system_id: str,
    category: str = "Straight",
    is_assembly: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "2.5",
        "part_number": part_number,
        "name": name,
        "brand": brand,
        "system_id": system_id,
        "category": category,
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": 0.0},
                {"x": 180.0, "y": 0.0},
                {"x": 180.0, "y": 175.0},
                {"x": 0.0, "y": 175.0},
            ],
            "length_mm": 175.0,
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 90.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "width_mm": 180.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_A_L0",
                        "lane_index": 0,
                        "position": {"x": 45.0, "y": 0.0},
                    }
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 90.0, "y": 175.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "width_mm": 180.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": 45.0, "y": 175.0},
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
                    "p0": {"x": 45.0, "y": 0.0},
                    "p1": {"x": 45.0, "y": 175.0},
                },
            }
        ],
    }
    if is_assembly:
        payload["is_assembly"] = True
        payload["assembly_info"] = {
            "component_parts": [
                {"part_number": f"{part_number}-A", "instance_id": "A"},
                {"part_number": f"{part_number}-B", "instance_id": "B"},
            ],
            "joint_offsets_y": [87.5],
        }
    return payload


def test_user_catalog_auto_init_overlay_inheritance_and_overrides(
    isolated_runtime_root: Path,
) -> None:
    """User catalog auto-creates all 5 tiers, tags origins, resolves bundled FKs, and overrides."""
    bus = EventBus()
    engine = PartsManagerEngine(event_bus=bus)
    engine.start()

    user_catalog = engine.get_user_catalog_dir()
    assert user_catalog == isolated_runtime_root / "catalog"
    for tier in USER_CATALOG_TIERS:
        assert (user_catalog / tier).is_dir()

    # Bundled entities are tagged origin == "bundled"
    bundled_brand = engine.get_brand("carrera")
    assert bundled_brand is not None
    assert bundled_brand["origin"] == "bundled"
    bundled_system = engine.get_system("carrera_standard_124_132")
    assert bundled_system is not None
    assert bundled_system["origin"] == "bundled"
    bundled_part = engine.get_part("20577")
    assert bundled_part is not None
    assert bundled_part["origin"] == "bundled"

    # Drop custom Tier 1 Brand + Tier 2 System + Tier 3 Part + Tier 4 Assembly + Tier 5 Set
    (user_catalog / "brands" / "policar.json").write_text(
        json.dumps(
            {
                "schema_version": "2.5",
                "brand_id": "policar",
                "name": "Policar",
                "company_name": "Galileo Engineering S.r.l.",
                "ui_presentation": {"brand_color_primary": "#D91E18"},
            }
        ),
        encoding="utf-8",
    )
    (user_catalog / "systems" / "policar_132.json").write_text(
        json.dumps(
            {
                "schema_version": "2.5",
                "system_id": "policar_132",
                "brand_id": "policar",
                "name": "Policar 1:32 System",
                "scales": ["1:32"],
                "system_types": ["analogue", "digital"],
                "geometry_defaults": {
                    "track_width_mm": 180.0,
                    "lane_spacing_mm": 90.0,
                    "track_thickness_mm": 7.5,
                },
                "electrical_baseline": {
                    "nominal_supply_voltage_v": 12.0,
                    "max_recommended_current_a": 2.5,
                    "linear_rail_resistance_ohms_per_m": 0.11,
                    "joint_contact_resistance_ohms": 0.01,
                    "max_permissible_voltage_drop_v": 1.5,
                },
            }
        ),
        encoding="utf-8",
    )
    (user_catalog / "parts" / "policar_p001.json").write_text(
        json.dumps(
            _make_user_part(
                "P001",
                name="Policar 3D Printed Straight",
                brand="Policar",
                system_id="policar_132",
            )
        ),
        encoding="utf-8",
    )
    # User part referencing a BUNDLED system_id (cross-tier overlay inheritance)
    (user_catalog / "parts" / "custom_3d_carrera.json").write_text(
        json.dumps(
            _make_user_part(
                "PRINT_3D_01",
                name="Custom 3D Printed 175mm Straight",
                brand="Carrera",
                system_id="carrera_standard_124_132",
            )
        ),
        encoding="utf-8",
    )
    # User assembly in assemblies/
    (user_catalog / "assemblies" / "policar_asm.json").write_text(
        json.dumps(
            _make_user_part(
                "P_ASM_01",
                name="Policar Chicane Assembly",
                brand="Policar",
                system_id="policar_132",
                is_assembly=True,
            )
        ),
        encoding="utf-8",
    )
    # User set in sets/
    (user_catalog / "sets" / "policar_set.json").write_text(
        json.dumps(
            {
                "schema_version": "2.5",
                "entity_type": "set",
                "set_number": "POL_SET_01",
                "name": "Policar Home Club Set",
                "brand": "Policar",
                "brand_id": "policar",
                "system_id": "policar_132",
                "scales": ["1:32"],
                "system_types": ["analogue"],
                "inventory": [{"part_number": "P001", "quantity": 4}],
            }
        ),
        encoding="utf-8",
    )
    # Override bundled part 20577 cleanly
    (user_catalog / "parts" / "override_20577.json").write_text(
        json.dumps(
            _make_user_part(
                "20577",
                name="Custom Modified 20577",
                brand="Carrera",
                system_id="carrera_standard_124_132",
            )
        ),
        encoding="utf-8",
    )

    engine.reload_catalog()

    # 1. User brand, system, part, assembly, and set are discoverable and tagged origin == "user"
    policar = engine.get_brand("policar")
    assert policar is not None
    assert policar["origin"] == "user"

    pol_sys = engine.get_system("policar_132")
    assert pol_sys is not None
    assert pol_sys["origin"] == "user"

    pol_part = engine.get_part("P001")
    assert pol_part is not None
    assert pol_part["origin"] == "user"
    assert pol_part["resolved_brand"]["brand_id"] == "policar"
    assert pol_part["surface"]["track_width_mm"] == pytest.approx(180.0)

    assemblies = engine.get_assemblies({"origin": "user"})
    assert any(a["part_number"] == "P_ASM_01" for a in assemblies)

    pol_set = engine.get_set("POL_SET_01")
    assert pol_set is not None
    assert pol_set["origin"] == "user"

    # 2. User part referencing bundled system_id inherits all geometry & electrical defaults
    printed = engine.get_part("PRINT_3D_01")
    assert printed is not None
    assert printed["origin"] == "user"
    assert printed["resolved_brand"]["brand_id"] == "carrera"
    assert printed["resolved_system"]["system_id"] == "carrera_standard_124_132"
    assert printed["surface"]["track_width_mm"] == pytest.approx(198.0)
    assert printed["surface"]["lane_spacing_mm"] == pytest.approx(99.0)
    assert printed["surface"]["thickness_mm"] == pytest.approx(8.0)
    assert printed["electrical_baseline"]["linear_rail_resistance_ohms_per_m"] == pytest.approx(
        0.12
    )
    assert printed["electrical_baseline"]["joint_contact_resistance_ohms"] == pytest.approx(0.015)

    # 3. User override cleanly replaces bundled part 20577
    overridden = engine.get_part("20577")
    assert overridden is not None
    assert overridden["origin"] == "user"
    assert overridden["name"] == "Custom Modified 20577"


def test_missing_foreign_keys_emit_event_bus_log_without_crashing(
    isolated_runtime_root: Path,
) -> None:
    """Missing brand_id or system_id emits descriptive errors on EventBus.log_emitted."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    logs: list[tuple[str, str]] = []
    bus.log_emitted.connect(lambda lvl, msg: logs.append((lvl, msg)))

    engine = PartsManagerEngine(event_bus=bus)
    user_catalog = engine.ensure_user_catalog_directories()

    # System referencing missing brand_id
    (user_catalog / "systems" / "orphan_sys.json").write_text(
        json.dumps(
            {
                "schema_version": "2.5",
                "system_id": "orphan_sys",
                "brand_id": "missing_brand_xyz",
                "name": "Orphan System",
                "scales": ["1:32"],
                "system_types": ["analogue"],
                "geometry_defaults": {
                    "track_width_mm": 150.0,
                    "lane_spacing_mm": 75.0,
                    "track_thickness_mm": 8.0,
                },
                "electrical_baseline": {
                    "nominal_supply_voltage_v": 12.0,
                    "max_recommended_current_a": 2.0,
                    "linear_rail_resistance_ohms_per_m": 0.15,
                    "joint_contact_resistance_ohms": 0.02,
                    "max_permissible_voltage_drop_v": 2.0,
                },
            }
        ),
        encoding="utf-8",
    )
    # Part referencing missing system_id
    (user_catalog / "parts" / "orphan_part.json").write_text(
        json.dumps(
            _make_user_part(
                "ORPHAN_P1",
                name="Orphan Part",
                brand="Carrera",
                system_id="nonexistent_system_999",
            )
        ),
        encoding="utf-8",
    )

    count = engine.reload_catalog()
    assert count > 0
    assert any(
        lvl == "error" and "missing_brand_xyz" in msg and "orphan_sys" in msg for lvl, msg in logs
    )
    assert any(
        lvl == "error" and "nonexistent_system_999" in msg and "ORPHAN_P1" in msg
        for lvl, msg in logs
    )


def test_view_user_badge_open_catalog_folder_and_live_reload(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """View shows [ User ] badge, opens ~/.slotforge/catalog/, and hot-reloads on Ctrl+R."""
    bus = EventBus()
    engine = PartsManagerEngine(event_bus=bus)
    engine.reload_catalog()

    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    engine.catalog_reindexed.connect(view.on_catalog_reindexed)
    view.refresh_catalog_tree()

    # Reload Catalog has Ctrl+R shortcut; Open User Catalog Folder opens ~/.slotforge/catalog/
    assert view.action_reload_catalog.shortcut() == QKeySequence("Ctrl+R")
    assert view.action_open_user_catalog.text() == "Open User Catalog Folder"

    with patch("modules.parts_manager.view.QDesktopServices.openUrl", return_value=True) as mock_op:
        opened = view.open_user_catalog_folder()
        assert Path(opened) == isolated_runtime_root / "catalog"
        mock_op.assert_called_once()

    # Drop a new user part while app is running and trigger Reload Catalog
    user_catalog = engine.get_user_catalog_dir()
    (user_catalog / "parts" / "live_drop.json").write_text(
        json.dumps(
            _make_user_part(
                "LIVE_01",
                name="Hot Reloaded Straight",
                brand="Carrera",
                system_id="carrera_standard_124_132",
            )
        ),
        encoding="utf-8",
    )
    view.action_reload_catalog.trigger()

    view.search_input.setText("LIVE_01")
    assert view.catalog_count_label.text() == "1 parts"
    brand_item = view.catalog_tree.topLevelItem(0)
    assert brand_item is not None
    leaf = brand_item.child(0).child(0).child(0)
    assert leaf is not None
    assert "[ User ]" in leaf.text(0)
    assert leaf.data(0, Qt.ItemDataRole.UserRole + 3) == "user"
