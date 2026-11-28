"""Tests for TrackDesignerView horizontal QSplitter layout and left Parts Palette toggle."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import PartsPaletteWidget
from modules.track_designer.view import PALETTE_MIN_WIDTH_PX, TrackDesignerView


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_view_splitter_places_palette_on_left_and_canvas_on_right(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """TrackDesignerView mounts PartsPaletteWidget on the left and TrackCanvas on the right."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    view.resize(1100, 700)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)

    splitter = view.workspace_splitter
    assert splitter.orientation() == Qt.Orientation.Horizontal
    assert splitter.count() == 2
    assert splitter.widget(0) is view.palette_widget
    assert splitter.widget(1) is view.canvas
    assert isinstance(view.palette_widget, PartsPaletteWidget)
    assert isinstance(view.canvas, TrackCanvas)
    assert view.palette_widget.minimumWidth() >= PALETTE_MIN_WIDTH_PX
    # Left palette sits strictly to the left of the canvas
    assert view.palette_widget.geometry().right() <= view.canvas.geometry().left() + 12


def test_toggle_palette_shows_and_hides_left_palette_pane(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """toggle_palette() toggles visibility both directly and via action_toggle_palette."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    view.resize(1000, 650)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)

    assert view.palette_widget.isVisible() is True
    assert view.action_toggle_palette.isChecked() is True

    # Toggle with None -> hides
    assert view.toggle_palette() is False
    assert view.palette_widget.isHidden() is True
    assert view.action_toggle_palette.isChecked() is False

    # Toggle with None -> shows
    assert view.toggle_palette() is True
    assert view.palette_widget.isHidden() is False
    assert view.action_toggle_palette.isChecked() is True

    # Explicit False / True via Ribbon action
    view.action_toggle_palette.setChecked(False)
    assert view.palette_widget.isHidden() is True
    view.action_toggle_palette.setChecked(True)
    assert view.palette_widget.isHidden() is False


def test_view_apply_layer_change_pushes_undoable_command(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """apply_layer_change() adjusts z_index via QUndoStack with full undo/redo support."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)

    p1 = engine.place_at_track_head("20509")
    p2 = engine.place_at_track_head("20509")
    assert p1 is not None and p2 is not None
    engine.select_piece(p1.instance_id)

    def _z(iid: str) -> int:
        piece = engine.graph.get_piece(iid)
        assert piece is not None
        return piece.z_index

    assert _z(p1.instance_id) == 0
    view.apply_layer_change("up")
    assert _z(p1.instance_id) == 1
    assert view.undo_stack.canUndo() is True

    view.apply_layer_change("top")
    assert _z(p1.instance_id) == 1

    view.apply_layer_change("bottom")
    assert _z(p1.instance_id) == -1

    view.apply_layer_change("down")
    assert _z(p1.instance_id) == -2

    view.undo_stack.undo()
    assert _z(p1.instance_id) == -1
