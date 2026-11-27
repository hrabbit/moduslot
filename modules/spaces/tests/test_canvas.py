"""UI and interaction tests for SpacesCanvas (tool modes, drawing, dragging, welding, snap)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QUndoStack
from pytestqt.qtbot import QtBot

from modules.spaces.canvas import TOOL_DRAW, TOOL_SELECT, SpacesCanvas
from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument


def _viewport_pos(canvas: SpacesCanvas, pt: Point2D) -> QPointF:
    return QPointF(canvas.mapFromScene(pt.x, pt.y))


def _mouse_event(
    event_type: QMouseEvent.Type,
    pos: QPointF,
    button: Qt.MouseButton,
    buttons: Qt.MouseButton | None = None,
) -> QMouseEvent:
    active_buttons = buttons if buttons is not None else button
    return QMouseEvent(
        event_type,
        pos,
        pos,
        button,
        active_buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def test_tool_mode_switching_via_right_click_and_escape(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    canvas = SpacesCanvas(document=doc, undo_stack=QUndoStack())
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()

    modes: list[str] = []
    canvas.tool_mode_changed.connect(modes.append)

    assert canvas.tool_mode == TOOL_SELECT
    canvas.set_tool_mode(TOOL_DRAW)
    assert canvas.tool_mode == TOOL_DRAW

    # Right-clicking open canvas exits Draw mode back to Select
    right_click = _mouse_event(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(200.0, 200.0),
        Qt.MouseButton.RightButton,
    )
    canvas.mousePressEvent(right_click)
    assert canvas.tool_mode == TOOL_SELECT

    # Escape also exits Draw mode back to Select
    canvas.set_tool_mode(TOOL_DRAW)
    assert canvas.tool_mode == TOOL_DRAW
    esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    canvas.keyPressEvent(esc)
    assert canvas.tool_mode == TOOL_SELECT
    assert modes == [TOOL_DRAW, TOOL_SELECT, TOOL_DRAW, TOOL_SELECT]


def test_draw_mode_snap_to_grid_and_close_loop(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    stack = QUndoStack()
    canvas = SpacesCanvas(document=doc, undo_stack=stack)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.set_grid_spacing_mm(100.0)
    canvas.set_snap_to_grid(True)
    canvas.set_tool_mode(TOOL_DRAW)

    # Click 3 points (slightly off-grid to verify snap) and then click first point to close loop
    pts = [
        Point2D(12.0, -8.0),
        Point2D(408.0, 5.0),
        Point2D(395.0, 309.0),
        Point2D(0.0, 0.0),
    ]
    for pt in pts:
        vpos = _viewport_pos(canvas, pt)
        canvas.mousePressEvent(
            _mouse_event(QMouseEvent.Type.MouseButtonPress, vpos, Qt.MouseButton.LeftButton)
        )

    assert len(doc.handles) == 3
    assert len(doc.segments) == 3
    assert len(doc.loops) == 1
    assert doc.loops[0].is_closed is True
    assert doc.loops[0].is_valid is True

    # Verify snapped coordinates are exact multiples of 100mm
    for h in doc.handles.values():
        assert h.position.x % 100.0 == 0.0
        assert h.position.y % 100.0 == 0.0

    # Undo/Redo works cleanly
    stack.undo()
    assert len(doc.segments) == 2
    assert doc.loops[0].is_closed is False
    stack.redo()
    assert len(doc.segments) == 3
    assert doc.loops[0].is_closed is True


def test_handle_dragging_double_click_split_and_keyboard_delete(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(400.0, 0.0))
    h3 = doc.add_handle(Point2D(400.0, 400.0))
    h4 = doc.add_handle(Point2D(0.0, 400.0))
    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)
    doc.add_segment(h4.id, h1.id)

    stack = QUndoStack()
    canvas = SpacesCanvas(document=doc, undo_stack=stack)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.zoom_to_fit()
    canvas.set_snap_to_grid(False)

    # Drag h2 from (400, 0) to (500, 0)
    start_vp = _viewport_pos(canvas, Point2D(400.0, 0.0))
    end_vp = _viewport_pos(canvas, Point2D(500.0, 0.0))
    canvas.mousePressEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonPress, start_vp, Qt.MouseButton.LeftButton)
    )
    canvas.mouseMoveEvent(
        _mouse_event(
            QMouseEvent.Type.MouseMove, end_vp, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton
        )
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            end_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )
    assert doc.handles[h2.id].position.x > 450.0

    # Double-click midpoint of bottom segment (h4 -> h3) to subdivide
    mid_vp = _viewport_pos(canvas, Point2D(200.0, 400.0))
    canvas.mouseDoubleClickEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonDblClick, mid_vp, Qt.MouseButton.LeftButton)
    )
    assert len(doc.handles) == 5
    assert len(doc.segments) == 5

    # Delete selected handle -> dissolves it back to 4 handles
    del_key = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    canvas.keyPressEvent(del_key)
    assert len(doc.handles) == 4
    assert len(doc.segments) == 4

    # Shift + Delete on handle -> hard delete opens boundary
    h1_vp = _viewport_pos(canvas, Point2D(0.0, 0.0))
    canvas.mousePressEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonPress, h1_vp, Qt.MouseButton.LeftButton)
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            h1_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )
    shift_del = QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier
    )
    canvas.keyPressEvent(shift_del)
    assert len(doc.handles) == 3
    assert len(doc.segments) == 2
    assert doc.loops[0].is_closed is False


def test_canvas_midpoint_bow_drag_and_grid_toggles(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(400.0, 0.0))
    seg = doc.add_segment(h1.id, h2.id)

    stack = QUndoStack()
    canvas = SpacesCanvas(document=doc, undo_stack=stack)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.zoom_to_fit()

    canvas.select_segment(seg.id, h1.id)
    assert canvas.selected_segment_id == seg.id

    # Drag midpoint bow handle perpendicularly downward/upward
    mid_vp = _viewport_pos(canvas, Point2D(200.0, 0.0))
    bow_vp = _viewport_pos(canvas, Point2D(200.0, 100.0))
    canvas.mousePressEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonPress, mid_vp, Qt.MouseButton.LeftButton)
    )
    canvas.mouseMoveEvent(
        _mouse_event(
            QMouseEvent.Type.MouseMove, bow_vp, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton
        )
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            bow_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )

    assert doc.segments[seg.id].is_curve is True
    assert abs(doc.segments[seg.id].bow_offset) > 50.0

    # Grid & color helpers
    canvas.set_show_grid(False)
    assert canvas.show_grid is False
    canvas.set_colors("#10B981", "#34D399")
    assert canvas.fill_color.name().upper() == "#10B981"
    assert canvas.stroke_color.name().upper() == "#34D399"
    canvas.center_on_space()


def test_canvas_drag_weld_pan_zoom_segment_delete_and_paint(qtbot: QtBot) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent

    doc = SpaceDocument()
    # Open 3-segment chain where h4 can be dragged onto h1 to weld and close loop
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(400.0, 0.0))
    h3 = doc.add_handle(Point2D(400.0, 400.0))
    h4 = doc.add_handle(Point2D(0.0, 400.0))
    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)

    stack = QUndoStack()
    canvas = SpacesCanvas(document=doc, undo_stack=stack)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.zoom_to_fit()
    canvas.set_snap_to_grid(False)

    # Paint open invalid loop
    canvas.viewport().repaint()

    # Drag h4 onto h1 to weld
    h4_vp = _viewport_pos(canvas, Point2D(0.0, 400.0))
    h1_vp = _viewport_pos(canvas, Point2D(0.0, 0.0))
    canvas.mousePressEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonPress, h4_vp, Qt.MouseButton.LeftButton)
    )
    canvas.mouseMoveEvent(
        _mouse_event(
            QMouseEvent.Type.MouseMove,
            h1_vp,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            h1_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )
    assert len(doc.handles) == 3
    assert doc.loops[0].is_closed is True
    assert doc.loops[0].is_valid is True
    canvas.viewport().repaint()

    # Click segment to select, then Delete key removes segment preserving handles
    seg_mid_vp = _viewport_pos(canvas, Point2D(200.0, 0.0))
    canvas.mousePressEvent(
        _mouse_event(QMouseEvent.Type.MouseButtonPress, seg_mid_vp, Qt.MouseButton.LeftButton)
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            seg_mid_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
    )
    assert canvas.selected_segment_id is not None
    canvas.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    )
    assert len(doc.segments) == 2
    assert len(doc.handles) == 3

    # Middle-mouse pan & Space pan
    canvas.mousePressEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(100.0, 100.0),
            Qt.MouseButton.MiddleButton,
        )
    )
    canvas.mouseMoveEvent(
        _mouse_event(
            QMouseEvent.Type.MouseMove,
            QPointF(140.0, 130.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.MiddleButton,
        )
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(140.0, 130.0),
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.NoButton,
        )
    )

    canvas.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    )
    canvas.keyReleaseEvent(
        QKeyEvent(QKeyEvent.Type.KeyRelease, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
    )

    # Wheel zoom in and out
    before_scale = canvas.transform().m11()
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
    assert canvas.transform().m11() > before_scale

    wheel_out = QWheelEvent(
        QPointF(400.0, 300.0),
        QPointF(400.0, 300.0),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    canvas.wheelEvent(wheel_out)

    # Open canvas click clears selection
    canvas.mousePressEvent(
        _mouse_event(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            Qt.MouseButton.LeftButton,
        )
    )
    assert canvas.selected_handle_id is None
    assert canvas.selected_segment_id is None
