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

    # 3. Add a second sensor (output role) -> both appear in the list
    out_idx = dock.piece_sensor_role_combo.findData("start_lights")
    assert out_idx >= 0
    dock.piece_sensor_role_combo.setCurrentIndex(out_idx)
    qtbot.mouseClick(dock.btn_add_piece_sensor, Qt.MouseButton.LeftButton)
    assert dock.piece_sensors_list.count() == 2
    assert dock.selection_tabs.tabText(TrackPropertiesDock.SENSORS_TAB_INDEX) == "Sensors (2)"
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
