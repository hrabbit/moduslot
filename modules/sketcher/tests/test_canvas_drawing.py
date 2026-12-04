"""Tests for freehand stroke creation, RDP/Catmull-Rom smoothing, loop snap, and eraser."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import TOOL_ERASER, TOOL_PAN, TOOL_PEN, SketcherCanvas
from modules.sketcher.items import (
    COLOR_SKETCH_STROKE,
    catmull_rom_smooth,
    rdp_simplify,
)


def _send_mouse(
    canvas: SketcherCanvas,
    ev_type: QMouseEvent.Type,
    scene_xy: tuple[float, float],
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    vp_pt = canvas.mapFromScene(QPointF(scene_xy[0], scene_xy[1]))
    ev = QMouseEvent(
        ev_type,
        QPointF(vp_pt),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    if ev_type == QMouseEvent.Type.MouseButtonPress:
        canvas.mousePressEvent(ev)
    elif ev_type == QMouseEvent.Type.MouseMove:
        canvas.mouseMoveEvent(ev)
    else:
        canvas.mouseReleaseEvent(ev)


def test_rdp_and_catmull_rom_smoothing() -> None:
    """RDP reduces collinear clutter while Catmull-Rom produces smooth dense points."""
    noisy = [(float(i * 10), 0.2 * math.sin(i)) for i in range(20)]
    reduced = rdp_simplify(noisy, epsilon_mm=2.0)
    assert len(reduced) == 2
    assert reduced[0] == noisy[0]
    assert reduced[-1] == noisy[-1]

    square = [(0.0, 0.0), (200.0, 0.0), (200.0, 200.0), (0.0, 200.0)]
    smooth = catmull_rom_smooth(square, closed=True, samples_per_segment=4)
    assert len(smooth) == 16


def test_freehand_loop_closure_snapping_and_eraser_trimming(qtbot: QtBot) -> None:
    """Dragging back within 30 mm of P0 snaps closed with green halo; eraser cuts open."""
    canvas = SketcherCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.set_space_polygons(
        [[(-1200.0, -600.0), (1200.0, -600.0), (1200.0, 600.0), (-1200.0, 600.0)]],
        name="Table",
    )

    assert canvas.stroke_item.stroke_pen.color().name().upper() == COLOR_SKETCH_STROKE
    assert canvas.stroke_item.stroke_pen.widthF() == 3.5

    closed_signals: list[bool] = []
    canvas.loop_closed_changed.connect(closed_signals.append)

    # Draw a closed oval returning within 10 mm of P0
    oval_pts = [
        (400.0 * math.cos(2.0 * math.pi * i / 20.0), 200.0 * math.sin(2.0 * math.pi * i / 20.0))
        for i in range(20)
    ]
    canvas.set_active_tool(TOOL_PEN)
    _send_mouse(canvas, QMouseEvent.Type.MouseButtonPress, oval_pts[0])
    for pt in oval_pts[1:]:
        _send_mouse(
            canvas,
            QMouseEvent.Type.MouseMove,
            pt,
            button=Qt.MouseButton.NoButton,
            buttons=Qt.MouseButton.LeftButton,
        )
    # Drag close to P0 -> triggers magnetic green snap halo
    near_p0 = (oval_pts[0][0] + 5.0, oval_pts[0][1] + 5.0)
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseMove,
        near_p0,
        button=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.LeftButton,
    )
    assert canvas.stroke_item.snap_halo_visible is True

    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseButtonRelease,
        near_p0,
        button=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.NoButton,
    )
    assert canvas.is_loop_closed is True
    assert closed_signals[-1] is True
    assert len(canvas.stroke_points) >= 12

    # Switch to Eraser and cut a segment -> opens loop with clean endpoint handles
    canvas.set_active_tool(TOOL_ERASER)
    cut_target = canvas.stroke_points[len(canvas.stroke_points) // 2]
    assert canvas.erase_at(cut_target) is True
    assert canvas.is_loop_closed is False
    assert closed_signals[-1] is False

    # Grid toggle & Pan tool
    canvas.set_grid_visible(False)
    assert canvas.grid_visible is False
    canvas.set_grid_spacing_mm(50)
    assert canvas.grid_spacing_mm == 50
    canvas.set_active_tool(TOOL_PAN)
    assert canvas.active_tool == TOOL_PAN

    # Pan drag and wheel zoom
    _send_mouse(canvas, QMouseEvent.Type.MouseButtonPress, (0.0, 0.0))
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseMove,
        (50.0, 30.0),
        button=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.LeftButton,
    )
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseButtonRelease,
        (50.0, 30.0),
        button=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.NoButton,
    )

    # Open-endpoint re-anchoring in Pen mode + erasing an open stroke
    canvas.set_active_tool(TOOL_PEN)
    canvas.set_stroke([(0.0, 0.0), (200.0, 0.0), (200.0, 100.0)], closed=False)
    ep = canvas.stroke_points[-1]
    # Hover near open endpoint shows snap halo
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseMove,
        (ep[0] + 3.0, ep[1]),
        button=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.NoButton,
    )
    assert canvas.stroke_item.snap_halo_visible is True
    # Continue stroke from open endpoint
    _send_mouse(canvas, QMouseEvent.Type.MouseButtonPress, ep)
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseMove,
        (200.0, 200.0),
        button=Qt.MouseButton.NoButton,
        buttons=Qt.MouseButton.LeftButton,
    )
    _send_mouse(
        canvas,
        QMouseEvent.Type.MouseButtonRelease,
        (200.0, 200.0),
        button=Qt.MouseButton.LeftButton,
        buttons=Qt.MouseButton.NoButton,
    )
    assert len(canvas.stroke_points) >= 3

    # Erase open stroke segment + changing Space while strokes exist recenters combined bbox
    assert canvas.erase_at((100.0, 0.0)) is True
    canvas.set_space_polygons(
        [[(0.0, 0.0), (2000.0, 0.0), (2000.0, 1000.0), (0.0, 1000.0)]],
        hole_polygons=[[(800.0, 400.0), (1000.0, 400.0), (1000.0, 600.0), (800.0, 600.0)]],
        name="With Hole",
    )
    assert canvas.space_item.space_name == "With Hole"
    assert canvas.space_item.bounds() is not None
    canvas.center_on_origin()
    canvas.set_track_opacity(0.6)
    assert canvas.track_item.opacity() == 0.6
    canvas.repaint()
