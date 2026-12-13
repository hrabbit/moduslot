"""Tests for Track Properties Sensors tab and toolbar Add I/O Marker removal (Task 132)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.view import TrackDesignerView
from moduslot.modules.base import ModuleMetadata


def test_toolbar_does_not_contain_add_io_marker_action(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Add I/O Marker button is removed from TrackDesigner's toolbar."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)

    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        api_version="1.0.0",
        has_view=True,
    )
    mod = TrackDesignerModule(meta)
    mod._view = view
    mod._engine = engine

    toolbar_items = mod.get_toolbar_actions()
    action_texts = [item.text() for item in toolbar_items if isinstance(item, QAction)]
    assert "Add I/O Marker" not in action_texts
    assert not hasattr(view, "action_add_io_marker")
    assert not hasattr(view.canvas, "set_io_marker_mode")


def test_properties_sensors_tab_inline_add_edit_canvas_sync_and_delete(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Selecting a piece shows Properties & Sensors tabs with inline multi-sensor management."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    piece = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert piece is not None
    engine.select_piece(piece.instance_id)

    dock = view.properties_widget
    dock.show()
    dock.show()

    # 1. Tab structure: Properties and Sensors tabs exist; empty state initially
    assert dock.mode_stack.currentIndex() == TrackPropertiesDock.SELECTION_PAGE_INDEX
    assert dock.selection_tabs.count() == 2
    assert dock.selection_tabs.tabText(TrackPropertiesDock.PROPERTIES_TAB_INDEX) == "Properties"
    assert dock.selection_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors"

    dock.selection_tabs.setCurrentIndex(TrackPropertiesDock.SENSORS_TAB_INDEX)
    assert dock.piece_sensors_list.count() == 0
    assert dock.sensor_detail_container.isEnabled() is False
    assert dock.no_sensors_label.isHidden() is False

    # 2. Clicking + Add Sensor creates, selects, and enables inline editing immediately
    qtbot.mouseClick(dock.btn_add_piece_sensor, Qt.MouseButton.LeftButton)
    assert dock.piece_sensors_list.count() == 1
    assert dock.selection_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (1)"
    assert dock.sensor_detail_container.isEnabled() is True
    assert dock.no_sensors_label.isHidden() is True

    dock.io_label_edit.setText("Sector 1 Entry")
    dock.io_label_edit.editingFinished.emit()
    dock.io_offset_spin.setValue(120.0)

    nodes = engine.list_io_nodes()
    assert len(nodes) == 1
    first_id = nodes[0].node_id
    assert nodes[0].label == "Sector 1 Entry"
    assert nodes[0].offset_mm == 120.0

    # 3. Top Role dropdown is removed; clicking + Add Sensor adds a default sensor and
    #    allows changing Role in the inline configuration form below.
    assert not hasattr(dock, "piece_sensor_role_combo")
    qtbot.mouseClick(dock.btn_add_piece_sensor, Qt.MouseButton.LeftButton)
    assert dock.piece_sensors_list.count() == 2
    assert dock.selection_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (2)"
    out_idx = dock.io_role_combo.findData("start_lights")
    assert out_idx >= 0
    dock.io_role_combo.setCurrentIndex(out_idx)
    assert dock.io_output_test_container.isHidden() is False

    # 4. Selecting the first canvas IoMarkerItem switches to Sensors tab and selects it in the list
    dock.selection_tabs.setCurrentIndex(TrackPropertiesDock.PROPERTIES_TAB_INDEX)
    engine.select_io_node(first_id)
    assert dock.selection_tabs.currentIndex() == TrackPropertiesDock.SENSORS_TAB_INDEX
    current_item = dock.piece_sensors_list.currentItem()
    assert current_item is not None
    assert current_item.data(Qt.ItemDataRole.UserRole) == first_id
    assert dock.io_label_edit.text() == "Sector 1 Entry"

    # 5. Clicking Delete Sensor removes only the selected sensor and keeps the remaining one
    qtbot.mouseClick(dock.btn_io_delete, Qt.MouseButton.LeftButton)
    assert dock.piece_sensors_list.count() == 1
    assert dock.selection_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (1)"
    assert engine.get_io_node(first_id) is None


def test_sensors_tab_supports_race_control_car_control_and_position_tower_roles(
    tmp_path: Path,
) -> None:
    """New output roles serialize cleanly in io_nodes and resolve as output direction."""
    from modules.track_designer.models import (
        ALL_IO_ROLES,
        IoNode,
        TrackCircuitGraph,
        io_direction_for_role,
    )
    from modules.track_designer.persistence import TrackSerializer

    for role in ("race_control", "car_control", "position_tower"):
        assert role in ALL_IO_ROLES
        assert io_direction_for_role(role) == "output"

    graph = TrackCircuitGraph()
    for idx, role in enumerate(("race_control", "car_control", "position_tower"), start=1):
        graph.add_io_node(
            IoNode(
                node_id=f"io_{idx}",
                label=f"Test {role}",
                direction="output",
                role=role,
                instance_id="piece_1",
                bound_endpoint=f"carrera_digital/cu_1/{role}",
            )
        )

    save_path = tmp_path / "io_roles_layout.json"
    TrackSerializer.save(graph, save_path)
    loaded = TrackSerializer.load(save_path)
    assert [n.role for n in loaded.io_nodes.values()] == [
        "race_control",
        "car_control",
        "position_tower",
    ]
    assert all(n.direction == "output" for n in loaded.io_nodes.values())


def test_global_track_sensors_tab_crud_undo_and_serialization(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Global Track Sensors tab supports add/edit/bind/test/delete, undo/redo, and round-trip."""
    import json

    from modules.track_designer.persistence import TrackSerializer
    from moduslot.core.io_discovery import (
        IoDeviceManifest,
        IoEndpoint,
        discovery_topic,
        get_io_registry,
    )
    from moduslot.services.mqtt_service import MqttMessage

    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.show()
    dock = view.properties_widget
    dock.show()

    registry = get_io_registry()
    manifest = IoDeviceManifest(
        module_id="esp32_relay",
        device_id="esp32_global_1",
        device_name="Track Controller",
        hardware_type="esp32_relay",
        endpoints=[
            IoEndpoint(
                endpoint_id="marshal_btn",
                label="Marshal Button",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="start_gantry",
                label="Start Gantry",
                direction="output",
                kind="lights",
                commands=["red_1", "green"],
            ),
        ],
    )
    registry._on_mqtt_message(
        MqttMessage(
            timestamp="2026-12-13T00:00:00Z",
            direction="rx",
            topic=discovery_topic("esp32_relay", "esp32_global_1"),
            payload=json.dumps(manifest.to_dict()),
            retain=True,
        )
    )

    piece = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert piece is not None
    engine.add_io_node(piece.instance_id, role="lap_gate", label="Piece Gate")
    engine.select_piece(None)
    engine.select_io_node(None)

    assert dock.mode_stack.currentIndex() == TrackPropertiesDock.GLOBAL_PAGE_INDEX
    assert dock.global_tabs.count() == 2
    assert dock.global_tabs.tabText(TrackPropertiesDock.PROPERTIES_TAB_INDEX) == "Properties"
    assert dock.global_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors"

    dock.global_tabs.setCurrentIndex(TrackPropertiesDock.SENSORS_TAB_INDEX)
    assert dock.btn_add_global_sensor.text() == "+ Add Sensor"

    qtbot.mouseClick(dock.btn_add_global_sensor, Qt.MouseButton.LeftButton)
    assert dock.global_sensors_list.count() == 1
    assert dock.global_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (1)"

    dock.global_io_label_edit.setText("Main Start Lights")
    dock.global_io_label_edit.editingFinished.emit()
    gantry_idx = dock.global_io_endpoint_combo.findData("esp32_relay/esp32_global_1/start_gantry")
    assert gantry_idx >= 0
    dock.global_io_endpoint_combo.setCurrentIndex(gantry_idx)
    assert dock.global_io_output_test_container.isHidden() is False
    qtbot.mouseClick(dock.btn_global_io_test_output, Qt.MouseButton.LeftButton)

    qtbot.mouseClick(dock.btn_add_global_sensor, Qt.MouseButton.LeftButton)
    assert dock.global_sensors_list.count() == 2
    assert dock.global_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (2)"

    marshal_role_idx = dock.global_io_role_combo.findData("marshal_pause")
    assert marshal_role_idx >= 0
    dock.global_io_role_combo.setCurrentIndex(marshal_role_idx)
    dock.global_io_label_edit.setText("Track Marshal Pause")
    dock.global_io_label_edit.editingFinished.emit()
    marshal_ep_idx = dock.global_io_endpoint_combo.findData(
        "esp32_relay/esp32_global_1/marshal_btn"
    )
    assert marshal_ep_idx >= 0
    dock.global_io_endpoint_combo.setCurrentIndex(marshal_ep_idx)
    assert dock.global_io_output_test_container.isHidden() is True

    # Canvas renders only piece-anchored IoMarkerItems, skipping global nodes
    view.canvas._sync_io_markers()
    assert len(view.canvas.io_marker_items) == 1

    # Serialize & deserialize via TrackSerializer: global nodes round-trip with instance_id=None
    save_path = tmp_path / "global_sensors_layout.json"
    TrackSerializer.save(engine.graph, save_path)
    payload = json.loads(save_path.read_text(encoding="utf-8"))
    global_dicts = [n for n in payload["io_nodes"] if n.get("instance_id") is None]
    assert len(global_dicts) == 2
    assert {g["role"] for g in global_dicts} == {"start_lights", "marshal_pause"}
    assert all(
        g["scope"] == "global" and g["lane"] is None and g["offset_mm"] is None
        for g in global_dicts
    )

    restored = TrackSerializer.load(save_path)
    restored_globals = [n for n in restored.io_nodes.values() if n.is_global]
    assert len(restored_globals) == 2
    assert {n.bound_endpoint for n in restored_globals} == {
        "esp32_relay/esp32_global_1/start_gantry",
        "esp32_relay/esp32_global_1/marshal_btn",
    }

    # Delete a global node and verify Undo/Redo restores and re-deletes it cleanly
    qtbot.mouseClick(dock.btn_global_io_delete, Qt.MouseButton.LeftButton)
    assert dock.global_sensors_list.count() == 1
    view.undo_stack.undo()
    assert dock.global_sensors_list.count() == 2
    view.undo_stack.redo()
    assert dock.global_sensors_list.count() == 1
