"""UI tests for PartsSpecificationsDock (Four-Layer Technical Blueprint tables)."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PASSIVE_LAYER4_TEXT, PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine


def test_dock_populates_carrera_20577_layers_1_to_4(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Selecting Carrera 20577 populates accurate numerical values and units across Layers 1–4."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()
    part_20577 = engine.get_part("20577")
    assert part_20577 is not None

    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    dock.set_part(part_20577)

    assert dock.current_part is part_20577
    assert "Carrera" in dock.part_title_label.text()
    assert "20577" in dock.part_title_label.text()
    assert dock.origin_badge.text() == "Bundled"
    assert "1:24" in dock.metadata_label.text()

    # Layer 1 checks
    l1_map = {
        dock.layer1_table.item(r, 0).text(): dock.layer1_table.item(r, 1).text()
        for r in range(dock.layer1_table.rowCount())
    }
    assert l1_map["Nominal Width"] == "198.0 mm"
    assert l1_map["Nominal Length"] == "156.6 mm"
    assert l1_map["Thickness"] == "8.0 mm"
    assert l1_map["Sweep Angle"] == "30.0°"
    assert l1_map["Boundary Vertices"] == "66"
    assert "ABS-Polymer" in l1_map["Material / Texture"]
    assert l1_map["Friction (μ)"] == "0.86"

    # Layer 2 checks
    assert dock.layer2_table.rowCount() == 2
    assert dock.layer2_table.item(0, 0).text() == "PORT_A"
    assert dock.layer2_table.item(0, 1).text() == "(299.00, 0.00)"
    assert dock.layer2_table.item(0, 2).text() == "(0.000, -1.000)"
    assert dock.layer2_table.item(0, 3).text() == "198.0 mm"
    assert "PORT_A_L0" in dock.layer2_table.item(0, 6).text()
    assert dock.layer2_table.item(1, 0).text() == "PORT_B"

    # Layer 3 checks
    assert dock.layer3_table.rowCount() == 2
    assert dock.layer3_table.item(0, 0).text() == "SLOT_INNER"
    assert dock.layer3_table.item(0, 1).text() == "arc"
    assert dock.layer3_table.item(0, 2).text() == "PORT_A_L0 → PORT_B_L0"
    assert dock.layer3_table.item(0, 3).text() == "130.90 mm"
    assert dock.layer3_table.item(0, 4).text() == "3.0 × 8.0 mm"
    assert dock.layer3_table.item(0, 5).text() == "12.0 mm"
    assert dock.layer3_table.item(0, 6).text() == "Yes"
    assert dock.layer3_table.item(1, 3).text() == "182.74 mm"

    # Layer 4 passive component badge
    assert dock.layer4_passive_badge.text() == PASSIVE_LAYER4_TEXT
    assert not dock.layer4_passive_badge.isHidden()
    assert dock.layer4_table.isHidden()


def test_dock_populates_active_layer4_and_user_badge_and_clear(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Active Layer 4 switches/sensors populate layer4_table; user origin and clear work."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()
    part_30347 = engine.get_part("30347")
    assert part_30347 is not None
    part_30347["origin"] = "user"

    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    dock.set_part(part_30347)

    assert dock.origin_badge.text() == "User"
    assert dock.layer4_passive_badge.isHidden()
    assert not dock.layer4_table.isHidden()
    assert dock.layer4_table.rowCount() == 4  # 2 sensors + 2 switches
    elem_types = [dock.layer4_table.item(r, 0).text() for r in range(dock.layer4_table.rowCount())]
    assert elem_types.count("Sensor") == 2
    assert elem_types.count("Switch") == 2

    dock.set_part(None)
    assert dock.current_part is None
    assert dock.part_title_label.text() == "No Part Selected"
    assert dock.layer1_table.rowCount() == 0
    assert not dock.layer4_passive_badge.isHidden()
