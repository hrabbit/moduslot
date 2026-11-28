"""Tests for Track Designer copy & paste (Ctrl+C / Ctrl+V), port latching, and undo/redo."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication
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


def test_copy_and_paste_single_piece_at_cursor_and_undo_redo(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Copying a single piece and pasting at coordinates creates a new selected piece with undo."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    qtbot.addWidget(canvas)

    sys_cb = QApplication.clipboard()
    if sys_cb is not None:
        sys_cb.clear()

    # Copy with empty selection is a no-op
    assert canvas.copy_selected_parts() is False
    assert canvas.paste_parts(QPointF(500.0, 500.0)) == []

    p1 = engine.place_at_track_head("20509")
    assert p1 is not None
    engine.select_piece(p1.instance_id)

    assert canvas.copy_selected_parts() is True
    pasted = canvas.paste_parts(QPointF(1200.0, 800.0))
    assert len(pasted) == 1
    assert len(engine.graph) == 2

    new_piece = pasted[0]
    assert new_piece.instance_id != p1.instance_id
    assert math.isclose(new_piece.position[0], 1200.0, abs_tol=1e-3)
    assert math.isclose(new_piece.position[1], 800.0, abs_tol=1e-3)
    assert engine.selected_piece_ids == frozenset({new_piece.instance_id})

    # Undo and Redo via QUndoStack
    assert undo_stack.canUndo() is True
    undo_stack.undo()
    assert len(engine.graph) == 1
    assert engine.selected_piece_ids == frozenset({p1.instance_id})

    undo_stack.redo()
    assert len(engine.graph) == 2


def test_copy_and_paste_multi_piece_group_preserves_internal_connections(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Copying a connected multi-piece group preserves relative offsets and internal links."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    qtbot.addWidget(canvas)

    p1 = engine.place_at_track_head("20509")
    p2 = engine.place_at_track_head("20509")
    assert p1 is not None and p2 is not None
    engine.select_pieces([p1.instance_id, p2.instance_id])

    assert canvas.copy_selected_parts() is True
    pasted = canvas.paste_parts(QPointF(2000.0, 1500.0))
    assert len(pasted) == 2
    assert len(engine.graph) == 4

    new_a, new_b = pasted[0], pasted[1]
    assert engine.selected_piece_ids == frozenset({new_a.instance_id, new_b.instance_id})
    # Internal connection between the two pasted pieces must be preserved
    assert new_b.instance_id in {t[0] for t in new_a.connected_ports.values()}
    assert new_a.instance_id in {t[0] for t in new_b.connected_ports.values()}

    # Relative offset matches original pair
    orig_dx = p2.position[0] - p1.position[0]
    orig_dy = p2.position[1] - p1.position[1]
    assert math.isclose(new_b.position[0] - new_a.position[0], orig_dx, abs_tol=1e-3)
    assert math.isclose(new_b.position[1] - new_a.position[1], orig_dy, abs_tol=1e-3)


def test_paste_near_open_port_snaps_magnetically_and_shortcuts_work(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Pasting within snap range latches onto the target open port; Ctrl+C/Ctrl+V work."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    p1 = engine.place_at_track_head("20509")
    assert p1 is not None
    part_def = engine.get_part_definition("20509")
    assert part_def is not None
    exit_port = next(
        p for p in engine.graph.get_open_ports(p1.instance_id, part_def) if p.port_id == "PORT_B"
    )

    engine.select_piece(p1.instance_id)
    qtbot.keyClick(canvas, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)

    # Paste within 6mm of PORT_B -> must snap and connect to p1
    pasted = canvas.paste_parts(QPointF(exit_port.world_pos[0] + 4.0, exit_port.world_pos[1] + 4.0))
    assert len(pasted) == 1
    snapped = pasted[0]
    assert p1.instance_id in {t[0] for t in snapped.connected_ports.values()}

    # Ctrl+V keyboard shortcut triggers paste
    before_count = len(engine.graph)
    qtbot.keyClick(canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert len(engine.graph) == before_count + 1

    # Clearing internal clipboard falls back to system QApplication.clipboard()
    canvas._clipboard = None
    fallback_pasted = canvas.paste_parts(QPointF(3000.0, 3000.0))
    assert len(fallback_pasted) == 1
