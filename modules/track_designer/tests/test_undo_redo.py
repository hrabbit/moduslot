"""Tests for application-level QUndoStack (place, move, rotate, flip, delete) and Edit menu."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.commands import (
    DeletePartsCommand,
    FlipPartCommand,
    MovePartsCommand,
    PlacePartCommand,
    RotatePartsCommand,
)
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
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


def test_undo_redo_sequence_for_place_move_rotate_flip_and_delete(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Undo/redo cleanly reverts and reapplies place, move, rotate, flip, and delete commands."""
    parts_engine = _make_parts_engine(tmp_path)
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)

    stack = view.undo_stack
    assert stack.canUndo() is False
    assert stack.canRedo() is False
    assert view.action_undo.isEnabled() is False
    assert view.action_redo.isEnabled() is False

    # 1. Place
    place_cmd = PlacePartCommand(engine, "20571")
    stack.push(place_cmd)
    assert place_cmd.placed_piece is not None
    pid = place_cmd.placed_piece.instance_id
    assert len(engine.graph) == 1
    assert view.action_undo.isEnabled() is True
    assert "Place" in view.action_undo.text()

    # 2. Move
    stack.push(MovePartsCommand(engine, [pid], 120.0, 80.0))
    moved = engine.graph.get_piece(pid)
    assert moved is not None
    assert moved.position == pytest.approx((120.0, 80.0))

    # 3. Rotate
    stack.push(RotatePartsCommand(engine, [pid], 45.0))
    rotated = engine.graph.get_piece(pid)
    assert rotated is not None
    assert rotated.rotation_deg == pytest.approx(45.0)

    # 4. Flip
    stack.push(FlipPartCommand(engine, pid))
    flipped = engine.graph.get_piece(pid)
    assert flipped is not None
    assert flipped.is_flipped is True

    # 5. Delete
    stack.push(DeletePartsCommand(engine, [pid]))
    assert len(engine.graph) == 0

    # Undo all 5 steps in reverse order
    stack.undo()  # Undo Delete
    assert len(engine.graph) == 1
    p_after_undo_del = engine.graph.get_piece(pid)
    assert p_after_undo_del is not None
    assert p_after_undo_del.is_flipped is True

    stack.undo()  # Undo Flip
    p_after_undo_flip = engine.graph.get_piece(pid)
    assert p_after_undo_flip is not None
    assert p_after_undo_flip.is_flipped is False

    stack.undo()  # Undo Rotate
    p_after_undo_rot = engine.graph.get_piece(pid)
    assert p_after_undo_rot is not None
    assert p_after_undo_rot.rotation_deg == pytest.approx(0.0)

    stack.undo()  # Undo Move
    p_after_undo_move = engine.graph.get_piece(pid)
    assert p_after_undo_move is not None
    assert p_after_undo_move.position == pytest.approx((0.0, 0.0))

    stack.undo()  # Undo Place
    assert len(engine.graph) == 0
    assert stack.canUndo() is False
    assert stack.canRedo() is True
    assert view.action_redo.isEnabled() is True

    # Redo all 5 steps forward
    for _ in range(5):
        stack.redo()
    assert len(engine.graph) == 0
    assert stack.canRedo() is False
    assert stack.canUndo() is True


def test_edit_menu_injects_undo_and_redo_actions(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """TrackDesignerModule.get_menu_items() exposes Undo and Redo in Edit menu."""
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
    assert isinstance(module.view, TrackDesignerView)
    qtbot.addWidget(module.view)
    module.engine.set_parts_engine(parts_engine)

    menus = module.get_menu_items()
    assert "Edit" in menus
    edit_actions = menus["Edit"]
    assert module.view.action_undo in edit_actions
    assert module.view.action_redo in edit_actions
    assert module.view.action_undo.isEnabled() is False
    assert module.view.action_redo.isEnabled() is False

    # Trigger palette click -> pushes PlacePartCommand -> enables Undo
    module.view._on_palette_part_clicked("20509")
    assert module.view.action_undo.isEnabled() is True
    module.view.action_undo.trigger()
    assert len(module.engine.graph) == 0
    assert module.view.action_redo.isEnabled() is True
    module.view.action_redo.trigger()
    assert len(module.engine.graph) == 1

    module.teardown()
    db_manager.close_all()
