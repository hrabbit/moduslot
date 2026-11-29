"""Performance and hardware-acceleration tests for TrackCanvas and PlacedTrackItem."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QGraphicsItem, QGraphicsView
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import PlacedTrackItem, TrackCanvas, TrackPieceGraphicsItem
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_canvas_uses_opengl_viewport_smart_update_and_item_coordinate_cache(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """TrackCanvas enables QOpenGLWidget viewport, SmartViewportUpdate, and ItemCoordinateCache."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)

    # 1. OpenGL hardware viewport configured with 4x MSAA
    viewport = canvas.viewport()
    assert isinstance(viewport, QOpenGLWidget)
    assert viewport.format().samples() == 4
    canvas.show()

    # 2. SmartViewportUpdate & optimization flags
    assert canvas.viewportUpdateMode() == QGraphicsView.ViewportUpdateMode.SmartViewportUpdate
    flags = canvas.optimizationFlags()
    assert bool(flags & QGraphicsView.OptimizationFlag.DontSavePainterState)
    assert bool(flags & QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing)

    # 3. Pre-rendered tiled background grid pixmap brush
    assert not canvas.backgroundBrush().texture().isNull()
    canvas.set_show_grid(False)
    assert canvas.backgroundBrush().texture().isNull()
    canvas.set_show_grid(True)
    assert not canvas.backgroundBrush().texture().isNull()

    # 4. PlacedTrackItem / TrackPieceGraphicsItem uses ItemCoordinateCache
    assert PlacedTrackItem is TrackPieceGraphicsItem
    piece = engine.place_at_track_head("20509")
    assert piece is not None
    item = canvas.piece_items[piece.instance_id]
    assert item.cacheMode() == QGraphicsItem.CacheMode.ItemCoordinateCache


def test_canvas_defers_heavy_health_analysis_during_piece_drag(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging a piece updates position/snap only and defers health evaluation until drop."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()

    piece = engine.place_at_track_head("20509")
    assert piece is not None
    canvas.zoom_to_fit()

    start_vp = canvas.mapFromScene(QPointF(99.0, 172.5))
    mid_vp = QPointF(start_vp.x() + 25.0, start_vp.y() + 15.0)
    end_vp = QPointF(start_vp.x() + 60.0, start_vp.y() + 30.0)

    press_ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(start_vp),
        QPointF(start_vp),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move_ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        mid_vp,
        mid_vp,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release_ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        end_vp,
        end_vp,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )

    with patch.object(
        engine,
        "evaluate_circuit_health",
        wraps=engine.evaluate_circuit_health,
    ) as spy_health:
        canvas.mousePressEvent(press_ev)
        canvas.mouseMoveEvent(move_ev)
        assert spy_health.call_count == 0

        canvas.mouseReleaseEvent(release_ev)
        assert spy_health.call_count >= 1


def test_canvas_renders_cached_items_grid_and_foreground_overlays(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """TrackCanvas.render() cleanly paints cached pieces, tiled grid, and foreground overlays."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(640, 480)
    qtbot.addWidget(canvas)

    p1 = engine.place_at_track_head("20509")
    p2 = engine.place_at_track_head("20571")
    assert p1 is not None and p2 is not None
    engine.select_piece(p1.instance_id)
    engine.set_ghost_candidate("20509")
    canvas.set_rotation_preview_delta(30.0)
    canvas._rubber_banding = True
    canvas._rubber_band_rect_scene = QRectF(0.0, 0.0, 150.0, 150.0)
    canvas.zoom_to_fit()

    def _render_frame() -> QImage:
        img = QImage(640, 480, QImage.Format.Format_ARGB32)
        painter = QPainter(img)
        try:
            canvas.render(painter)
        finally:
            painter.end()
        return img

    img1 = _render_frame()
    assert not img1.isNull()

    # Toggle grid spacing & theme change to exercise brush/cache invalidation
    canvas.set_grid_spacing_mm(120.0)
    canvas._on_theme_changed()
    canvas.clear_rotation_preview()
    canvas._rubber_banding = False
    canvas._rubber_band_rect_scene = None
    engine.clear_ghost_candidate()

    img2 = _render_frame()
    assert not img2.isNull()
