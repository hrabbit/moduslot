"""Regression tests for cursor-anchored wheel zoom in TrackCanvas (Task 124)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QGraphicsView
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import _MAX_ZOOM, _MIN_ZOOM, TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine


def _make_canvas(qtbot: QtBot, tmp_path: Path) -> TrackCanvas:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    qtbot.waitExposed(canvas)
    return canvas


def _send_wheel(canvas: TrackCanvas, vp_pos: QPointF, angle_y: int) -> None:
    global_pos = canvas.viewport().mapToGlobal(vp_pos.toPoint())
    event = QWheelEvent(
        vp_pos,
        QPointF(global_pos),
        QPoint(0, 0),
        QPoint(0, angle_y),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    canvas.wheelEvent(event)


def test_canvas_zoom_anchors_and_generous_scene_rect(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """TrackCanvas configures AnchorUnderMouse for transform/resize and generous sceneRect."""
    canvas = _make_canvas(qtbot, tmp_path)
    assert canvas.transformationAnchor() == QGraphicsView.ViewportAnchor.AnchorUnderMouse
    assert canvas.resizeAnchor() == QGraphicsView.ViewportAnchor.AnchorUnderMouse
    rect = canvas.sceneRect()
    assert rect.left() <= -5000.0
    assert rect.right() >= 5000.0
    assert rect.top() <= -5000.0
    assert rect.bottom() >= 5000.0


def test_wheel_zoom_pins_off_center_cursor_scene_position(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Zooming in and out at an off-center viewport point keeps that scene point pinned."""
    canvas = _make_canvas(qtbot, tmp_path)
    cursor_vp = QPoint(150, 120)
    cursor_vp_f = QPointF(cursor_vp)

    initial_scene = canvas.mapToScene(cursor_vp)
    initial_center = canvas.mapToScene(canvas.viewport().rect().center())
    initial_zoom = canvas.zoom_factor

    # Zoom in 4 ticks at (150, 120)
    for _ in range(4):
        before = canvas.mapToScene(cursor_vp)
        prev_zoom = canvas.zoom_factor
        _send_wheel(canvas, cursor_vp_f, 120)
        after = canvas.mapToScene(cursor_vp)
        assert canvas.zoom_factor > prev_zoom
        # Viewport pixel tolerance (<= 1.5 px converted to scene units)
        tol_scene = 1.5 / canvas.zoom_factor
        assert after.x() == pytest.approx(before.x(), abs=tol_scene)
        assert after.y() == pytest.approx(before.y(), abs=tol_scene)

    assert canvas.zoom_factor > initial_zoom * 1.5
    # Verify the viewport center moved toward the off-center cursor rather than jumping to origin
    zoomed_center = canvas.mapToScene(canvas.viewport().rect().center())
    assert abs(zoomed_center.x() - initial_center.x()) > 10.0
    assert abs(zoomed_center.y() - initial_center.y()) > 10.0

    # Zoom back out 4 ticks at the same off-center viewport point
    for _ in range(4):
        before = canvas.mapToScene(cursor_vp)
        prev_zoom = canvas.zoom_factor
        _send_wheel(canvas, cursor_vp_f, -120)
        after = canvas.mapToScene(cursor_vp)
        assert canvas.zoom_factor < prev_zoom
        tol_scene = 1.5 / canvas.zoom_factor
        assert after.x() == pytest.approx(before.x(), abs=tol_scene)
        assert after.y() == pytest.approx(before.y(), abs=tol_scene)

    final_scene = canvas.mapToScene(cursor_vp)
    assert final_scene.x() == pytest.approx(initial_scene.x(), abs=5.0)
    assert final_scene.y() == pytest.approx(initial_scene.y(), abs=5.0)


def test_wheel_zoom_clamps_bounds_and_ignores_zero_or_panning(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Clamping at zoom limits, zero delta, or active panning never shifts the anchor."""
    canvas = _make_canvas(qtbot, tmp_path)
    cursor_vp = QPoint(180, 140)
    cursor_vp_f = QPointF(cursor_vp)

    # Zero delta wheel event is ignored
    before_zero = canvas.mapToScene(cursor_vp)
    zoom_zero = canvas.zoom_factor
    _send_wheel(canvas, cursor_vp_f, 0)
    assert canvas.zoom_factor == pytest.approx(zoom_zero)
    assert canvas.mapToScene(cursor_vp) == before_zero

    # Wheel event while panning is ignored
    canvas._panning = True
    _send_wheel(canvas, cursor_vp_f, 120)
    assert canvas.zoom_factor == pytest.approx(zoom_zero)
    canvas._panning = False

    # Zoom to max clamp and verify further zoom-in does not alter zoom or anchor
    canvas.resetTransform()
    canvas.scale(_MAX_ZOOM, _MAX_ZOOM)
    before_max = canvas.mapToScene(cursor_vp)
    _send_wheel(canvas, cursor_vp_f, 120)
    assert canvas.zoom_factor == pytest.approx(_MAX_ZOOM, rel=1e-5)
    assert canvas.mapToScene(cursor_vp) == before_max

    # Zoom to min clamp and verify further zoom-out does not alter zoom or anchor
    canvas.resetTransform()
    canvas.scale(_MIN_ZOOM, _MIN_ZOOM)
    before_min = canvas.mapToScene(cursor_vp)
    _send_wheel(canvas, cursor_vp_f, -120)
    assert canvas.zoom_factor == pytest.approx(_MIN_ZOOM, rel=1e-5)
    assert canvas.mapToScene(cursor_vp) == before_min
