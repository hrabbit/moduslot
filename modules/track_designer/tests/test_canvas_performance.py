"""Performance and hardware-acceleration tests for TrackCanvas and PlacedTrackItem."""

from __future__ import annotations

from pathlib import Path
from typing import override
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QSurfaceFormat, QWheelEvent
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QGraphicsItem, QGraphicsView, QWidget
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer import canvas as canvas_module
from modules.track_designer.canvas import PlacedTrackItem, TrackCanvas, TrackPieceGraphicsItem
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView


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
    """TrackCanvas safely falls back to software QWidget when OpenGL is unavailable, and uses
    QOpenGLWidget (MSAA + VSync) when OpenGL is available."""
    engine = _make_engine(tmp_path)

    # 1a. Safe software fallback when create_optimal_viewport() returns None (e.g. offscreen/no GL)
    with patch.object(canvas_module, "create_optimal_viewport", return_value=None):
        canvas = TrackCanvas(engine=engine)
        qtbot.addWidget(canvas)
        viewport = canvas.viewport()
        assert isinstance(viewport, QWidget)
        assert not isinstance(viewport, QOpenGLWidget)
        canvas.show()

        # SmartViewportUpdate & optimization flags still enabled on software viewport
        assert canvas.viewportUpdateMode() == QGraphicsView.ViewportUpdateMode.SmartViewportUpdate
        flags = canvas.optimizationFlags()
        assert bool(flags & QGraphicsView.OptimizationFlag.DontSavePainterState)
        assert bool(flags & QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing)

        # Pre-rendered tiled background grid pixmap brush
        assert not canvas.backgroundBrush().texture().isNull()
        canvas.set_show_grid(False)
        assert canvas.backgroundBrush().texture().isNull()
        canvas.set_show_grid(True)
        assert not canvas.backgroundBrush().texture().isNull()

        # PlacedTrackItem paints pre-built vector paths with NoCache (no QPixmapCache thrash)
        assert PlacedTrackItem is TrackPieceGraphicsItem
        piece = engine.place_at_track_head("20509")
        assert piece is not None
        item = canvas.piece_items[piece.instance_id]
        assert item.cacheMode() == QGraphicsItem.CacheMode.NoCache
        assert not item.render_geometry.polygon.isEmpty()
        assert item.render_geometry.slots

    # 1b. Hardware OpenGL viewport applied when create_optimal_viewport() returns QOpenGLWidget
    gl_format = QSurfaceFormat()
    gl_format.setSamples(4)
    gl_format.setSwapInterval(1)
    gl_widget = QOpenGLWidget()
    gl_widget.setFormat(gl_format)
    with patch.object(canvas_module, "create_optimal_viewport", return_value=gl_widget):
        gl_canvas = TrackCanvas(engine=engine)
        qtbot.addWidget(gl_canvas)
        gl_vp = gl_canvas.viewport()
        assert isinstance(gl_vp, QOpenGLWidget)
        assert gl_vp.format().samples() == 4
        assert gl_vp.format().swapInterval() == 1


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
        # Drop schedules a single trailing-debounced analysis pass instead of running inline
        assert spy_health.call_count == 0
        assert canvas.circuit_analysis_pending is True
        assert canvas.flush_circuit_analysis() is True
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


class _PaintEventCounter(QObject):
    """Event filter counting ``QEvent.Paint`` deliveries to a watched widget."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Paint:
            self.count += 1
        return super().eventFilter(watched, event)


def _build_idle_view_with_loop(
    qtbot: QtBot, tmp_path: Path
) -> tuple[TrackDesignerView, QGraphicsView]:
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    view.resize(1024, 768)
    qtbot.addWidget(view)
    for part_number in ("20509", "20571", "20571", "20509", "20571", "20571", "20509"):
        assert engine.place_at_track_head(part_number) is not None
    assert len(view.canvas.piece_items) == 7
    view.show()
    qtbot.waitExposed(view)
    view.canvas.zoom_to_fit()
    # A raster mirror view of the same scene guarantees item ``paint()`` passes are
    # observable even where the OpenGL viewport cannot rasterize (headless CI).
    mirror = QGraphicsView(view.canvas.scene())
    mirror.resize(400, 300)
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.waitExposed(mirror)
    mirror.fitInView(view.canvas.scene().itemsBoundingRect())
    # Let debounced analysis run and the bounded gap beacon pulse burst finish.
    qtbot.waitUntil(
        lambda: not view.circuit_analysis_pending and not view.canvas.gap_pulse_active,
        timeout=5000,
    )
    qtbot.wait(100)
    return view, mirror


def _count_idle_paints(
    qtbot: QtBot, view: TrackDesignerView, mirror: QGraphicsView, idle_ms: int
) -> tuple[int, int]:
    """Return (viewport paint events, piece item paint calls) during ``idle_ms`` of idling."""
    canvas = view.canvas
    counter = _PaintEventCounter()
    canvas.viewport().installEventFilter(counter)
    mirror.viewport().installEventFilter(counter)
    try:
        with patch.object(
            canvas, "paint_piece_geometry", wraps=canvas.paint_piece_geometry
        ) as spy_paint:
            qtbot.wait(idle_ms)
            return counter.count, spy_paint.call_count
    finally:
        canvas.viewport().removeEventFilter(counter)
        mirror.viewport().removeEventFilter(counter)


def test_idle_view_with_track_loop_quiesces_without_continuous_repaint(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """An idle TrackDesignerView with a placed loop issues zero repaints (0% idle CPU)."""
    view, mirror = _build_idle_view_with_loop(qtbot, tmp_path)
    canvas = view.canvas

    # No timers left running that could keep the event loop busy while idle
    assert canvas.gap_pulse_active is False
    assert view.circuit_analysis_pending is False

    viewport_paints, item_paints = _count_idle_paints(qtbot, view, mirror, 500)
    assert viewport_paints == 0
    assert item_paints == 0


def test_zooming_does_not_invalidate_item_geometry_and_requiesces(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Wheel zoom in/out repaints via the view transform only, never rebuilding geometry."""
    view, mirror = _build_idle_view_with_loop(qtbot, tmp_path)
    canvas = view.canvas
    rects_before = {iid: item.boundingRect() for iid, item in canvas.piece_items.items()}
    brush_key_before = canvas.backgroundBrush().texture().cacheKey()

    def _wheel(delta: int) -> None:
        center = QPointF(canvas.viewport().width() / 2.0, canvas.viewport().height() / 2.0)
        ev = QWheelEvent(
            center,
            QPointF(canvas.mapToGlobal(center.toPoint())),
            QPoint(0, 0),
            QPoint(0, delta),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        canvas.wheelEvent(ev)

    with (
        patch(
            "modules.track_designer.canvas.build_piece_render_geometry",
            wraps=canvas_module.build_piece_render_geometry,
        ) as spy_build,
        patch.object(
            TrackPieceGraphicsItem,
            "prepareGeometryChange",
            autospec=True,
            side_effect=QGraphicsItem.prepareGeometryChange,
        ) as spy_prepare,
        patch.object(canvas, "_rebuild_background_grid_brush") as spy_grid,
    ):
        zoom_start = canvas.zoom_factor
        for _ in range(6):
            _wheel(120)
            qtbot.wait(5)
        assert canvas.zoom_factor > zoom_start
        for _ in range(6):
            _wheel(-120)
            qtbot.wait(5)
        assert spy_build.call_count == 0
        assert spy_prepare.call_count == 0
        assert spy_grid.call_count == 0

    assert canvas.backgroundBrush().texture().cacheKey() == brush_key_before
    for iid, item in canvas.piece_items.items():
        assert item.boundingRect() == rects_before[iid]

    # After zooming stops, the scene returns to a fully quiesced state
    qtbot.wait(100)
    viewport_paints, item_paints = _count_idle_paints(qtbot, view, mirror, 500)
    assert viewport_paints == 0
    assert item_paints == 0


def test_sync_geometry_skips_invalidation_when_piece_unchanged(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Re-syncing an unchanged piece never calls prepareGeometryChange()/rebuilds paths."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)
    piece = engine.place_at_track_head("20509")
    assert piece is not None
    item = canvas.piece_items[piece.instance_id]
    part_def = engine.get_part_definition(piece.part_number)
    assert part_def is not None
    geometry_before = item.render_geometry

    with patch.object(
        TrackPieceGraphicsItem,
        "prepareGeometryChange",
        autospec=True,
        side_effect=QGraphicsItem.prepareGeometryChange,
    ) as spy_prepare:
        assert item.sync_geometry(piece, part_def) is False
        assert spy_prepare.call_count == 0
    assert item.render_geometry is geometry_before
