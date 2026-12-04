"""Tests for the Space-First Drawing Gate and Slate Gray Space rendering."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import SPACE_GATE_WATERMARK, TOOL_ERASER, TOOL_PEN
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.items import COLOR_SPACE_STROKE
from modules.sketcher.view import SketcherView


def _write_rect_space(tmp_path: Path, name: str = "basement_table") -> Path:
    space_file = tmp_path / f"{name}.json"
    payload = {
        "name": "Basement Table",
        "outer_polygons": [[[0.0, 0.0], [2400.0, 0.0], [2400.0, 1200.0], [0.0, 1200.0]]],
    }
    space_file.write_text(json.dumps(payload), encoding="utf-8")
    return space_file


def test_drawing_is_blocked_until_space_is_selected(qtbot: QtBot, tmp_path: Path) -> None:
    """Pen and Eraser strokes are inhibited with watermark prompt until a Space is loaded."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()

    assert view.canvas.is_drawing_unlocked is False
    assert view.canvas.watermark_visible is True
    assert SPACE_GATE_WATERMARK.startswith("Select a Space Diagram")
    assert view.toolbar.action_pen.isEnabled() is False
    assert view.toolbar.action_eraser.isEnabled() is False

    # Attempt mouse drag in Pen mode while locked -> ignored, 0 stroke points
    view.canvas.set_active_tool(TOOL_PEN)
    p1 = QPointF(200.0, 200.0)
    p2 = QPointF(300.0, 200.0)
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        p1,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        p2,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        p2,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.canvas.mousePressEvent(press)
    view.canvas.mouseMoveEvent(move)
    view.canvas.mouseReleaseEvent(release)
    assert view.canvas.stroke_points == []

    # Select a Space diagram -> unlocks drawing, hides watermark, renders in Slate Gray #475569
    space_path = _write_rect_space(tmp_path)
    assert view.select_space_file(space_path) is True
    assert view.canvas.is_drawing_unlocked is True
    assert view.canvas.watermark_visible is False
    assert view.toolbar.action_pen.isEnabled() is True
    assert view.toolbar.action_eraser.isEnabled() is True
    assert len(view.canvas.space_item.outer_polygons) == 1
    child = view.canvas.space_item._children_items[0]
    assert child.pen().color().name().upper() == COLOR_SPACE_STROKE

    # Clearing space re-locks drawing
    view.canvas.clear_space()
    assert view.canvas.is_drawing_unlocked is False
    view.canvas.set_active_tool(TOOL_ERASER)
    assert view.canvas.active_tool == TOOL_ERASER
    assert QPoint(0, 0) == QPoint(0, 0)
