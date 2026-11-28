"""Tests for single-piece and multi-selection group drag movement & magnetic port snap."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QUndoStack
from PySide6.QtWidgets import QGraphicsItem
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def _drag_canvas(canvas: TrackCanvas, start_scene: QPointF, end_scene: QPointF) -> None:
    p_start = QPointF(canvas.mapFromScene(start_scene))
    p_end = QPointF(canvas.mapFromScene(end_scene))
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        p_start,
        p_start,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        p_end,
        p_end,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        p_end,
        p_end,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(press)
    canvas.mouseMoveEvent(move)
    canvas.mouseReleaseEvent(release)


def test_single_piece_drag_changes_world_coordinates_and_item_flags(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Track piece items are movable/selectable and dragging updates world coordinates."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    piece = engine.place_at_track_head("20509")
    assert piece is not None
    item = canvas.piece_items[piece.instance_id]
    assert bool(item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
    assert bool(item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)

    orig_x, orig_y = piece.position
    _drag_canvas(canvas, QPointF(99.0, 172.5), QPointF(299.0, 272.5))

    updated = engine.graph.get_piece(piece.instance_id)
    assert updated is not None
    assert updated.position[0] == pytest.approx(orig_x + 200.0, abs=4.0)
    assert updated.position[1] == pytest.approx(orig_y + 100.0, abs=4.0)
    assert undo_stack.count() == 1


def test_multi_selection_group_drag_translates_all_pieces_equally(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging when multiple pieces are selected moves all of them by the same (dx, dy)."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()

    p1 = engine.place_at_position("20509", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("20509", 400.0, 0.0, snap=False)
    assert p1 is not None and p2 is not None

    engine.select_pieces([p1.instance_id, p2.instance_id])
    p1_before = p1.position
    p2_before = p2.position

    _drag_canvas(canvas, QPointF(99.0, 172.5), QPointF(249.0, 322.5))

    p1_after = engine.graph.get_piece(p1.instance_id)
    p2_after = engine.graph.get_piece(p2.instance_id)
    assert p1_after is not None and p2_after is not None

    dx1 = p1_after.position[0] - p1_before[0]
    dy1 = p1_after.position[1] - p1_before[1]
    dx2 = p2_after.position[0] - p2_before[0]
    dy2 = p2_after.position[1] - p2_before[1]

    assert dx1 == pytest.approx(150.0, abs=4.0)
    assert dy1 == pytest.approx(150.0, abs=4.0)
    assert dx2 == pytest.approx(dx1, abs=1e-5)
    assert dy2 == pytest.approx(dy1, abs=1e-5)


def test_group_drag_magnetic_snap_connects_ports_on_release(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging a piece within 25mm of an open port highlights and snaps into place on release."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()

    anchor = engine.place_at_position("20509", 0.0, 0.0, snap=False)
    # Place second straight 15mm below anchor's PORT_B (y=345 -> place at y=360)
    mover = engine.place_at_position("20509", 0.0, 420.0, snap=False)
    assert anchor is not None and mover is not None
    assert mover.connected_ports == {}

    engine.select_piece(mover.instance_id)
    # Drag mover upward by ~70mm so its PORT_A approaches anchor PORT_B (within 25mm)
    _drag_canvas(canvas, QPointF(99.0, 592.5), QPointF(99.0, 522.5))

    moved = engine.graph.get_piece(mover.instance_id)
    assert moved is not None
    assert moved.connected_ports.get("PORT_A") == (anchor.instance_id, "PORT_B")
    assert moved.position[0] == pytest.approx(0.0, abs=1e-4)
    assert moved.position[1] == pytest.approx(345.0, abs=1e-4)
