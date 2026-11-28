"""UI tests for TrackCanvas, TrackDesignerView, and TrackDesignerModule integration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QMouseEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QFileDialog, QMessageBox
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.palette import build_part_mime_data
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import ModuleMetadata
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _make_parts_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def test_canvas_grid_toggle_navigation_selection_and_shortcuts(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """TrackCanvas toggles grid, renders layers, zooms/pans, selects, and handles F/H/Delete."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)

    canvas = TrackCanvas(engine=td_engine)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    assert canvas.show_grid is True
    canvas.set_show_grid(False)
    assert canvas.show_grid is False
    canvas.set_show_grid(True)
    canvas.set_grid_spacing_mm(100.0)
    assert canvas.grid_spacing_mm == 100.0

    # Empty zoom_to_fit, center_view, and paint pass
    canvas.zoom_to_fit()
    canvas.center_view()
    assert canvas.compute_circuit_bounds() is None
    assert not canvas.grab().isNull()

    # Place a straight + curve, activate ghost preview, and force full paint pass
    piece = td_engine.place_at_track_head("20509")
    curve = td_engine.place_at_track_head("20571")
    assert piece is not None and curve is not None
    td_engine.set_ghost_candidate("20509")
    canvas.zoom_to_fit()
    assert canvas.compute_circuit_bounds() is not None
    assert not canvas.grab().isNull()
    td_engine.clear_ghost_candidate()

    # Hit test inside straight piece (99, 172.5)
    hit = canvas.hit_test_piece(QPointF(99.0, 172.5))
    assert hit is not None
    assert hit.instance_id == piece.instance_id

    # Click on piece selects it; click empty canvas clears selection
    vp_pt = canvas.mapFromScene(QPointF(99.0, 172.5))
    qtbot.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=vp_pt)
    assert td_engine.selected_piece_id == piece.instance_id

    empty_pt = canvas.mapFromScene(QPointF(-2000.0, -2000.0))
    qtbot.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=empty_pt)
    assert td_engine.selected_piece_id is None

    # Wheel zoom in & out
    zoom_before = canvas.zoom_factor
    wheel_in = QWheelEvent(
        QPointF(400.0, 300.0),
        QPointF(400.0, 300.0),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    canvas.wheelEvent(wheel_in)
    assert canvas.zoom_factor > zoom_before

    # Middle-mouse drag panning & Space key pan cursor toggle
    qtbot.keyPress(canvas, Qt.Key.Key_Space)
    qtbot.keyRelease(canvas, Qt.Key.Key_Space)
    press_mid = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(200.0, 200.0),
        QPointF(200.0, 200.0),
        Qt.MouseButton.MiddleButton,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move_mid = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(240.0, 230.0),
        QPointF(240.0, 230.0),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
    )
    rel_mid = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPointF(240.0, 230.0),
        QPointF(240.0, 230.0),
        Qt.MouseButton.MiddleButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(press_mid)
    canvas.mouseMoveEvent(move_mid)
    canvas.mouseReleaseEvent(rel_mid)

    # Right-click near open port PORT_A (99, 0) triggers context menu
    port_vp = canvas.mapFromScene(QPointF(99.0, 0.0))
    rclick = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(port_vp),
        QPointF(port_vp),
        Qt.MouseButton.RightButton,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
    )
    with patch("modules.track_designer.canvas.QMenu") as mock_menu_cls:
        canvas.mousePressEvent(rclick)
        mock_menu_cls.assert_called_once()
        mock_menu_cls.return_value.exec.assert_called_once()

    # Re-select and test H, F, and Delete keys on canvas
    td_engine.select_piece(piece.instance_id)
    head_before = td_engine.track_head
    assert head_before is not None

    qtbot.keyPress(canvas, Qt.Key.Key_H)
    assert td_engine.track_head is not None
    assert (td_engine.track_head.instance_id, td_engine.track_head.port_id) != (
        head_before.instance_id,
        head_before.port_id,
    )

    qtbot.keyPress(canvas, Qt.Key.Key_F)
    assert piece.is_flipped is True

    qtbot.keyPress(canvas, Qt.Key.Key_Delete)
    assert len(td_engine.graph) == 1


def test_canvas_drag_enter_move_leave_and_drop_places_part(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging and dropping application/x-slotforge-part MIME data updates ghost and places."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)

    canvas = TrackCanvas(engine=td_engine)
    canvas.resize(600, 400)
    qtbot.addWidget(canvas)
    canvas.show()

    mime = build_part_mime_data("20509", "carrera_standard_124_132")

    # Drag enter with valid MIME
    enter_ev = QDragEnterEvent(
        QPoint(300, 200),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()

    # Drag move updates ghost preview
    move_ev = QDragMoveEvent(
        QPoint(310, 210),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragMoveEvent(move_ev)
    assert move_ev.isAccepted()
    assert td_engine.ghost_preview is not None

    # Drag leave clears ghost preview
    leave_ev = QDragLeaveEvent()
    canvas.dragLeaveEvent(leave_ev)
    assert td_engine.ghost_preview is None

    # Invalid MIME is ignored
    empty_mime = QMimeData()
    bad_enter = QDragEnterEvent(
        QPoint(300, 200),
        Qt.DropAction.CopyAction,
        empty_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(bad_enter)
    assert not bad_enter.isAccepted()

    # Drop places part
    drop_event = QDropEvent(
        QPointF(300.0, 200.0),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dropEvent(drop_event)
    assert drop_event.isAccepted()
    assert len(td_engine.graph) == 1


def test_track_designer_module_ribbon_menus_dock_and_dirty_lifecycle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """TrackDesignerModule exposes ribbon groups, toolbar actions, menus, dock, and save hooks."""
    del isolated_runtime_root
    parts_engine = _make_parts_engine(tmp_path)

    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    module = TrackDesignerModule(meta)
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module.initialize(event_bus, db_manager)

    assert isinstance(module.engine, TrackDesignerEngine)
    assert isinstance(module.view, TrackDesignerView)
    qtbot.addWidget(module.view)

    module.engine.set_parts_engine(parts_engine)
    module.view.palette.refresh_catalog()

    # Ribbon groups & toolbar actions
    groups = module.get_ribbon_groups()
    assert [g["title"] for g in groups] == ["View", "Edit", "Palette"]
    toolbar_items = module.get_toolbar_actions()
    assert len(toolbar_items) >= 8

    # Menu items
    menus = module.get_menu_items()
    assert "File" in menus
    assert "View" in menus
    assert len(menus["File"]) == 3
    assert len(menus["View"]) == 3
    assert module.get_menu_actions() == menus
    assert module.get_default_config()["grid_spacing_mm"] == 50.0

    # Dock widget & Dashboard card
    dock_info = module.get_dock_widget()
    assert dock_info is not None
    dock_title, dock_widget, dock_area = dock_info
    assert dock_title == "Parts Palette"
    assert dock_area == Qt.DockWidgetArea.RightDockWidgetArea
    assert dock_widget is module.view.palette_dock

    card = module.get_dashboard_widget()
    assert card is not None
    qtbot.addWidget(card)

    # Dirty state & prompt_save_dialog
    assert module.is_dirty() is False
    assert module.get_document_name() is None
    assert module.prompt_save_dialog() is True

    module.engine.place_at_track_head("20509")
    assert module.is_dirty() is True
    assert module.get_document_name() == "Untitled.json"

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
        assert module.prompt_save_dialog() is False
        assert module.view.new_track() is False

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
        assert module.prompt_save_dialog() is True

    save_file = tmp_path / "my_circuit.json"
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(save_file), "")):
        assert module.view.save_track_dialog() is True
    assert module.is_dirty() is False
    assert module.get_document_name() == "my_circuit.json"

    assert module.view.new_track() is True
    assert len(module.engine.graph) == 0

    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(save_file), "")):
        assert module.view.open_track_dialog() is True
    assert len(module.engine.graph) == 1

    # Toggle palette visibility action
    module.view.action_toggle_palette.setChecked(False)
    assert module.view.palette_dock.isHidden() is True
    module.view.action_toggle_palette.setChecked(True)

    # Clean teardown
    module.teardown()
    db_manager.close_all()
