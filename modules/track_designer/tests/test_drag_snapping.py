"""Tests for interactive palette drag-and-drop Layer 2 port snapping on TrackCanvas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QUndoStack
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import build_part_mime_data


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_palette_drag_within_snap_distance_shows_snapped_ghost_and_indicators(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging a palette part within snap range of an open port snaps ghost & terminal rings."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    anchor = engine.place_at_track_head("20509")
    assert anchor is not None
    anchor_def = engine.get_part_definition("20509")
    assert anchor_def is not None
    open_ports = engine.graph.get_open_ports(anchor.instance_id, anchor_def)
    exit_port = next(p for p in open_ports if p.port_id == "PORT_B")

    canvas.zoom_to_fit()
    near_scene = QPointF(exit_port.world_pos[0] + 5.0, exit_port.world_pos[1] + 5.0)
    near_vp = canvas.mapFromScene(near_scene)
    mime = build_part_mime_data("20509", "carrera_standard_124_132")

    # DragEnter immediately computes snapped ghost and emerald terminal snap indicators
    enter_ev = QDragEnterEvent(
        near_vp,
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()
    assert engine.ghost_preview is not None
    assert engine.ghost_preview.snap_candidate is not None
    assert len(canvas.snap_indicator_items) >= 2

    # DragMove near port maintains snap lock
    move_ev = QDragMoveEvent(
        near_vp,
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragMoveEvent(move_ev)
    assert move_ev.isAccepted()
    assert engine.ghost_preview is not None
    assert engine.ghost_preview.snap_candidate is not None
    assert engine.ghost_preview.snap_candidate.target_instance_id == anchor.instance_id
    assert engine.ghost_preview.snap_candidate.target_port_id == "PORT_B"
    assert not canvas.grab().isNull()

    # Drop locks piece into circuit graph, advances track head, and pushes onto QUndoStack
    drop_ev = QDropEvent(
        QPointF(near_vp),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dropEvent(drop_ev)
    assert drop_ev.isAccepted()
    assert engine.ghost_preview is None
    assert len(canvas.snap_indicator_items) == 0
    assert len(engine.graph) == 2
    assert undo_stack.count() == 1

    new_piece = next(p for p in engine.graph.all_pieces() if p.instance_id != anchor.instance_id)
    assert anchor.instance_id in {target[0] for target in new_piece.connected_ports.values()}
    assert engine.track_head is not None
    assert engine.track_head.instance_id == new_piece.instance_id


def test_palette_drag_outside_snap_distance_creates_independent_island_and_clears_on_leave(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging outside snap radius clears snap rings; dropping creates an independent island."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    anchor = engine.place_at_track_head("20509")
    assert anchor is not None
    canvas.zoom_to_fit()

    far_scene = QPointF(1500.0, 1500.0)
    far_vp = canvas.mapFromScene(far_scene)
    mime = build_part_mime_data("20509", "carrera_standard_124_132")

    move_ev = QDragMoveEvent(
        far_vp,
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragMoveEvent(move_ev)
    assert engine.ghost_preview is not None
    assert engine.ghost_preview.snap_candidate is None
    assert len(canvas.snap_indicator_items) == 0

    leave_ev = QDragLeaveEvent()
    canvas.dragLeaveEvent(leave_ev)
    assert engine.ghost_preview is None

    drop_ev = QDropEvent(
        QPointF(far_vp),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dropEvent(drop_ev)
    assert drop_ev.isAccepted()
    assert len(engine.graph) == 2

    island = next(p for p in engine.graph.all_pieces() if p.instance_id != anchor.instance_id)
    assert island.connected_ports == {}
    assert engine.track_head is not None
    assert engine.track_head.instance_id == island.instance_id

    # Undo removes dropped island cleanly
    undo_stack.undo()
    assert len(engine.graph) == 1
    undo_stack.redo()
    assert len(engine.graph) == 2
