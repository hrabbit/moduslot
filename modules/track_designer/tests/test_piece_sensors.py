"""Tests for piece-level multi-sensor management and dynamic Layer 3 slots (Task 127)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.io_marker import get_available_slots
from modules.track_designer.view import TrackDesignerView
from moduslot.core.io_discovery import get_io_registry, reset_io_registry


def _make_part_def(part_number: str, slot_count: int, length_mm: float = 350.0) -> dict[str, Any]:
    slots = [
        {
            "slot_id": f"L{i}",
            "name": f"Slot {i + 1}",
            "start_terminal_id": f"A_L{i}",
            "end_terminal_id": f"B_L{i}",
            "arc_length_mm": length_mm,
        }
        for i in range(slot_count)
    ]
    terms_a = [
        {
            "terminal_id": f"A_L{i}",
            "position": {"x": (i - (slot_count - 1) / 2.0) * 40.0, "y": 0.0},
        }
        for i in range(slot_count)
    ]
    terms_b = [
        {
            "terminal_id": f"B_L{i}",
            "position": {"x": (i - (slot_count - 1) / 2.0) * 40.0, "y": length_mm},
        }
        for i in range(slot_count)
    ]
    return {
        "part_number": part_number,
        "name": f"{slot_count}-Lane Piece",
        "category": "Straight",
        "surface": {"length_mm": length_mm, "width_mm": slot_count * 40.0},
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "terminals": terms_a,
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 0.0, "y": length_mm},
                "normal": {"dx": 0.0, "dy": 1.0},
                "terminals": terms_b,
            },
        ],
        "slots": slots,
    }


def test_get_available_slots_reflects_part_layer3_slot_count() -> None:
    """get_available_slots dynamically handles 1-slot, 2-slot, and 4-slot parts."""
    assert len(get_available_slots(_make_part_def("PIT1", 1, 175.0))) == 1
    assert len(get_available_slots(_make_part_def("STR2", 2, 350.0))) == 2
    slots4 = get_available_slots(_make_part_def("STR4", 4, 350.0))
    assert len(slots4) == 4
    assert [s["label"] for s in slots4] == ["Slot 1", "Slot 2", "Slot 3", "Slot 4"]


def test_piece_properties_adds_multiple_sensors_and_syncs_dynamic_slots_and_bindings(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Selecting a piece shows I/O section, allows multiple sensors, dynamic slots, and bindings."""
    reset_io_registry()
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)

    custom_defs = {
        "PIT1": _make_part_def("PIT1", 1, 175.0),
        "STR4": _make_part_def("STR4", 4, 420.0),
    }
    orig_lookup = engine.get_part_definition
    monkeypatch.setattr(
        engine,
        "get_part_definition",
        lambda pn: custom_defs.get(pn) or orig_lookup(pn),
    )

    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    # Place a 4-lane piece and select it
    piece = engine.place_at_position("STR4", 0.0, 0.0, snap=False)
    assert piece is not None
    engine.select_piece(piece.instance_id)

    dock = view.properties_widget
    dock.show()
    assert dock.selection_tabs.count() == 2
    assert dock.selection_tabs.tabText(dock.PROPERTIES_TAB_INDEX) == "Properties"
    assert dock.selection_tabs.tabText(dock.SENSORS_TAB_INDEX) == "Sensors"
    dock.selection_tabs.setCurrentIndex(dock.SENSORS_TAB_INDEX)
    assert dock.btn_add_piece_sensor.text() == "+ Add Sensor"

    # Add two sensors to the same piece via the Sensors tab button
    qtbot.mouseClick(dock.btn_add_piece_sensor, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dock.btn_add_piece_sensor, Qt.MouseButton.LeftButton)

    attached = [n for n in engine.list_io_nodes() if n.instance_id == piece.instance_id]
    assert len(attached) == 2
    assert dock.selection_tabs.tabText(dock.SENSORS_TAB_INDEX) == "Sensors (2)"
    assert dock.piece_sensors_list.count() == 2

    # Canvas creates both markers with deterministic stagger (distinct positions)
    m0 = view.canvas._io_marker_items[attached[0].node_id]
    m1 = view.canvas._io_marker_items[attached[1].node_id]
    assert m0.pos() != m1.pos()

    # Select first marker -> stays in Selection page on Sensors tab with All + 4 dynamic slots
    engine.select_io_node(attached[0].node_id)
    assert dock.mode_stack.currentIndex() == dock.SELECTION_PAGE_INDEX
    assert dock.selection_tabs.currentIndex() == dock.SENSORS_TAB_INDEX
    assert dock.io_lane_combo.count() == 5  # All + Slot 1..4
    assert dock.io_offset_spin.maximum() == 420.0

    # Bind endpoint -> active track bindings sync to IoDiscoveryRegistry
    engine.update_io_node(
        attached[0].node_id,
        {
            "label": "Sector 1 Gate",
            "lane": "L2",
            "offset_mm": 210.0,
            "bound_endpoint": "esp32_relay/esp32_v1/sector_1",
        },
    )
    view.sync_active_track_bindings()
    registry = get_io_registry()
    bindings = registry.get_bindings_for_endpoint("esp32_relay/esp32_v1/sector_1")
    assert len(bindings) == 1
    assert bindings[0].marker_label == "Sector 1 Gate"
    assert bindings[0].part_number == "STR4"
    assert bindings[0].slot_label == "Slot 3"
    assert bindings[0].offset_mm == 210.0

    # Switching back to Properties tab works cleanly
    dock.selection_tabs.setCurrentIndex(dock.PROPERTIES_TAB_INDEX)
    assert dock.selection_tabs.currentIndex() == dock.PROPERTIES_TAB_INDEX

    # Place a 1-lane pit piece and verify its marker exposes only All + Slot 1 (max 175 mm)
    pit_piece = engine.place_at_position("PIT1", 500.0, 0.0, snap=False)
    assert pit_piece is not None
    pit_node = engine.add_io_node(pit_piece.instance_id, role="pit_entry")
    assert pit_node is not None
    engine.select_io_node(pit_node.node_id)
    assert dock.io_lane_combo.count() == 2  # All + Slot 1
    assert dock.io_offset_spin.maximum() == 175.0

    # Exercise format_slot_label and IoMarkerItem paint/pulse rendering
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionGraphicsItem

    from modules.track_designer.io_marker import format_slot_label

    assert format_slot_label("all", custom_defs["STR4"]) == "All"
    assert format_slot_label("0", custom_defs["STR4"]) == "Slot 1"
    assert format_slot_label("L3", custom_defs["STR4"]) == "Slot 4"
    assert format_slot_label("custom_slot", None) == "custom_slot"

    m0.trigger_pulse(60)
    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        m0.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()

    reset_io_registry()
