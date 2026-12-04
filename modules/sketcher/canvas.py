"""Space-gated freehand vector drafting canvas for the Sketcher module."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, override

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QWidget

from modules.sketcher.items import (
    COLOR_CANVAS_BG,
    COLOR_GRID_LINE,
    CurvatureAlertItem,
    FittedTrackOverlayItem,
    OriginCrosshairItem,
    SketchStrokeItem,
    SpaceBoundaryItem,
    bbox_center,
    bbox_extents,
    catmull_rom_smooth,
    point_to_segment_distance,
    rdp_simplify,
)

TOOL_PEN = "pen"
TOOL_ERASER = "eraser"
TOOL_PAN = "pan"

SPACE_GATE_WATERMARK = "Select a Space Diagram from the toolbar to begin sketching."
DEFAULT_GRID_SPACING_MM = 100
DEFAULT_LOOP_SNAP_MM = 30.0
DEFAULT_SMOOTHING_EPSILON_MM = 2.0
ERASER_HIT_RADIUS_MM = 15.0
ENDPOINT_REANCHOR_RADIUS_MM = 15.0


class SketcherCanvas(QGraphicsView):
    """Interactive 2D drafting canvas with Space-first drawing gate and magnetic loop snap."""

    sketch_changed = Signal()
    loop_closed_changed = Signal(bool)
    tool_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherCanvas")
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setBackgroundBrush(QBrush(QColor(COLOR_CANVAS_BG)))

        self._scene = QGraphicsScene(-10000.0, -10000.0, 20000.0, 20000.0, self)
        self.setScene(self._scene)

        self.origin_item = OriginCrosshairItem()
        self.space_item = SpaceBoundaryItem()
        self.stroke_item = SketchStrokeItem()
        self.curvature_item = CurvatureAlertItem()
        self.track_item = FittedTrackOverlayItem()

        for item in (
            self.origin_item,
            self.space_item,
            self.stroke_item,
            self.curvature_item,
            self.track_item,
        ):
            self._scene.addItem(item)

        self._active_tool: str = TOOL_PEN
        self._grid_visible: bool = True
        self._grid_spacing_mm: int = DEFAULT_GRID_SPACING_MM
        self._loop_snap_distance_mm: float = DEFAULT_LOOP_SNAP_MM
        self._smoothing_strength: float = DEFAULT_SMOOTHING_EPSILON_MM

        self._is_drawing: bool = False
        self._is_erasing: bool = False
        self._is_panning: bool = False
        self._pan_last_pos: QPointF = QPointF()
        self._raw_points: list[tuple[float, float]] = []
        self._continuing_from_start: bool = False

        self.centerOn(0.0, 0.0)

    # ------------------------------------------------------------------
    # Public Properties & Configuration
    # ------------------------------------------------------------------

    @property
    def active_tool(self) -> str:
        """Return the active interaction tool (``pen``, ``eraser``, or ``pan``)."""
        return self._active_tool

    @property
    def is_drawing_unlocked(self) -> bool:
        """Return True strictly when a valid Space diagram is loaded."""
        return self.space_item.has_space

    @property
    def watermark_visible(self) -> bool:
        """Return True when the space-gate watermark prompt is displayed."""
        return not self.space_item.has_space

    @property
    def grid_visible(self) -> bool:
        """Return True when the background measurement grid is visible."""
        return self._grid_visible

    @property
    def grid_spacing_mm(self) -> int:
        """Return the current grid spacing in millimeters."""
        return self._grid_spacing_mm

    @property
    def loop_snap_distance_mm(self) -> float:
        """Return the magnetic loop snap distance (mm) to ``P0``."""
        return self._loop_snap_distance_mm

    @property
    def smoothing_strength(self) -> float:
        """Return the RDP epsilon smoothing strength (mm)."""
        return self._smoothing_strength

    @property
    def stroke_points(self) -> list[tuple[float, float]]:
        """Return the current stroke points in scene mm."""
        return self.stroke_item.points

    @property
    def is_loop_closed(self) -> bool:
        """Return True when the current stroke forms a closed loop."""
        return self.stroke_item.is_closed

    def set_active_tool(self, tool: str) -> None:
        """Switch active canvas tool (``pen``, ``eraser``, ``pan``)."""
        if tool not in {TOOL_PEN, TOOL_ERASER, TOOL_PAN}:
            return
        self._active_tool = tool
        if tool == TOOL_PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif not self.is_drawing_unlocked:
            self.setCursor(Qt.CursorShape.ForbiddenCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.tool_changed.emit(tool)

    def set_grid_visible(self, visible: bool) -> None:
        """Show or hide the background measurement grid."""
        self._grid_visible = bool(visible)
        self.viewport().update()

    def set_grid_spacing_mm(self, spacing_mm: int) -> None:
        """Update background grid pitch (mm) and redraw."""
        self._grid_spacing_mm = max(10, int(spacing_mm))
        self.viewport().update()

    def set_loop_snap_distance_mm(self, distance_mm: float) -> None:
        """Update magnetic loop-snap radius (15..50 mm)."""
        self._loop_snap_distance_mm = max(5.0, min(100.0, float(distance_mm)))

    def set_smoothing_strength(self, strength: float) -> None:
        """Update RDP simplification epsilon (mm)."""
        self._smoothing_strength = max(0.5, min(10.0, float(strength)))

    def set_track_opacity(self, opacity: float) -> None:
        """Adjust modular track overlay opacity in ``[0.0, 1.0]``."""
        self.track_item.setOpacity(max(0.0, min(1.0, float(opacity))))

    # ------------------------------------------------------------------
    # Space & Layer Operations
    # ------------------------------------------------------------------

    def set_space_polygons(
        self,
        outer_polygons: Sequence[Sequence[tuple[float, float]]],
        hole_polygons: Sequence[Sequence[tuple[float, float]]] = (),
        name: str = "",
    ) -> None:
        """Load a Space boundary at ``(0, 0)``, unlock drafting, and Zoom to Fit."""
        if not outer_polygons:
            self.clear_space()
            return

        self.space_item.set_polygons(
            outer_polygons,
            hole_polygons=hole_polygons,
            name=name,
            center_at_origin=True,
        )

        # If strokes already exist when changing Space, center combined bbox at (0, 0)
        if self.stroke_item.points:
            combined = [
                pt for poly in self.space_item.outer_polygons for pt in poly
            ] + self.stroke_item.points
            cx, cy = bbox_center(combined)
            if abs(cx) > 1e-3 or abs(cy) > 1e-3:
                shifted_stroke = [(x - cx, y - cy) for x, y in self.stroke_item.points]
                self.stroke_item.set_stroke(shifted_stroke, closed=self.stroke_item.is_closed)

        self.set_active_tool(self._active_tool)
        self.zoom_to_fit(padding_px=40.0)
        self.viewport().update()

    def clear_space(self) -> None:
        """Remove active Space boundary and re-lock drafting behind the watermark."""
        self.space_item.clear_space()
        self.set_active_tool(self._active_tool)
        self.viewport().update()

    def set_stroke(self, points: Sequence[tuple[float, float]], closed: bool = False) -> None:
        """Programmatically set the vector sketch stroke and emit change signals."""
        self.curvature_item.clear_alerts()
        self.stroke_item.set_stroke(points, closed=closed)
        self.stroke_item.set_snap_halo(None)
        self.sketch_changed.emit()
        self.loop_closed_changed.emit(self.stroke_item.is_closed)

    def set_curvature_violations(self, violations: Sequence[Any]) -> None:
        """Display advisory red highlights for ``violations`` on the canvas."""
        self.curvature_item.set_violations(violations)

    def set_fitted_pieces(self, pieces: Sequence[Any]) -> None:
        """Render closed modular track pieces over the canvas."""
        self.track_item.set_pieces(pieces)

    def clear_lines(self) -> None:
        """Clear ONLY drawn strokes and curvature alerts (keeps generated track & space)."""
        self.stroke_item.clear_stroke()
        self.curvature_item.clear_alerts()
        self._raw_points.clear()
        self.sketch_changed.emit()
        self.loop_closed_changed.emit(False)

    def clear_track(self) -> None:
        """Clear ONLY generated modular track pieces (keeps drawn strokes & space)."""
        self.track_item.clear_pieces()

    def clear_all_content(self) -> None:
        """Clear both drawn strokes and generated track while keeping active Space."""
        self.clear_lines()
        self.clear_track()

    # ------------------------------------------------------------------
    # Viewport Navigation
    # ------------------------------------------------------------------

    def center_on_origin(self) -> None:
        """Center the viewport directly on scene origin ``(0, 0)``."""
        self.centerOn(0.0, 0.0)

    def zoom_to_fit(self, padding_px: float = 40.0) -> None:
        """Frame active Space boundary and drawn strokes with ``padding_px`` margin."""
        pts: list[tuple[float, float]] = []
        for poly in self.space_item.outer_polygons:
            pts.extend(poly)
        pts.extend(self.stroke_item.points)
        if not pts:
            self.center_on_origin()
            return

        min_x, min_y, max_x, max_y = bbox_extents(pts)
        w = max(100.0, max_x - min_x)
        h = max(100.0, max_y - min_y)
        margin_mm = max(40.0, padding_px * max(w, h) / max(200.0, float(self.viewport().width())))
        rect = QRectF(
            min_x - margin_mm,
            min_y - margin_mm,
            w + 2.0 * margin_mm,
            h + 2.0 * margin_mm,
        )
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    # ------------------------------------------------------------------
    # Background Grid & Watermark Painting
    # ------------------------------------------------------------------

    @override
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        if not self._grid_visible:
            return
        step = float(self._grid_spacing_mm)
        left = math.floor(rect.left() / step) * step
        top = math.floor(rect.top() / step) * step
        pen = QPen(QColor(COLOR_GRID_LINE), 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)

        x = left
        while x <= rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += step
        y = top
        while y <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += step

    @override
    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if self.is_drawing_unlocked:
            return

        painter.save()
        painter.resetTransform()
        vp = self.viewport().rect()
        font = QFont()
        font.setPointSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(vp, Qt.AlignmentFlag.AlignCenter, SPACE_GATE_WATERMARK)
        painter.restore()

    # ------------------------------------------------------------------
    # Mouse & Wheel Interaction
    # ------------------------------------------------------------------

    @override
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            factor = 1.15 if delta > 0 else (1.0 / 1.15)
            self.scale(factor, factor)
            event.accept()
            return
        super().wheelEvent(event)

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._active_tool == TOOL_PAN
        ):
            self._is_panning = True
            self._pan_last_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        # Space-First Drawing Gate: inhibit Pen and Eraser when no Space is selected
        if not self.is_drawing_unlocked:
            event.ignore()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        scene_pt = self.mapToScene(event.position().toPoint())
        pt = (float(scene_pt.x()), float(scene_pt.y()))

        if self._active_tool == TOOL_ERASER:
            self._is_erasing = True
            self.erase_at(pt)
            event.accept()
            return

        if self._active_tool == TOOL_PEN:
            self._begin_pen_stroke(pt)
            event.accept()
            return

        super().mousePressEvent(event)

    @override
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._is_panning:
            delta = event.position() - self._pan_last_pos
            self._pan_last_pos = event.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - delta.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - delta.y()))
            event.accept()
            return

        if not self.is_drawing_unlocked:
            event.ignore()
            return

        scene_pt = self.mapToScene(event.position().toPoint())
        pt = (float(scene_pt.x()), float(scene_pt.y()))

        if self._is_erasing and self._active_tool == TOOL_ERASER:
            self.erase_at(pt)
            event.accept()
            return

        if self._is_drawing and self._active_tool == TOOL_PEN:
            self._extend_pen_stroke(pt)
            event.accept()
            return

        # Hover open-endpoint magnetic cue in Pen mode
        if self._active_tool == TOOL_PEN and not self.stroke_item.is_closed:
            snap_ep = self._find_open_endpoint(pt)
            self.stroke_item.set_snap_halo(snap_ep)
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._is_panning:
            self._is_panning = False
            self.set_active_tool(self._active_tool)
            event.accept()
            return

        if self._is_erasing:
            self._is_erasing = False
            event.accept()
            return

        if self._is_drawing and event.button() == Qt.MouseButton.LeftButton:
            scene_pt = self.mapToScene(event.position().toPoint())
            self._finish_pen_stroke((float(scene_pt.x()), float(scene_pt.y())))
            event.accept()
            return

        super().mouseReleaseEvent(event)

    # ------------------------------------------------------------------
    # Freehand Pen & Eraser Geometry Helpers
    # ------------------------------------------------------------------

    def _find_open_endpoint(self, pt: tuple[float, float]) -> tuple[float, float] | None:
        pts = self.stroke_item.points
        if not pts or self.stroke_item.is_closed:
            return None
        for ep in (pts[0], pts[-1]):
            if math.hypot(pt[0] - ep[0], pt[1] - ep[1]) <= ENDPOINT_REANCHOR_RADIUS_MM:
                return ep
        return None

    def _begin_pen_stroke(self, pt: tuple[float, float]) -> None:
        self._is_drawing = True
        self._continuing_from_start = False
        self.curvature_item.clear_alerts()

        existing = self.stroke_item.points
        if existing and not self.stroke_item.is_closed:
            d_end = math.hypot(pt[0] - existing[-1][0], pt[1] - existing[-1][1])
            d_start = math.hypot(pt[0] - existing[0][0], pt[1] - existing[0][1])
            if d_end <= ENDPOINT_REANCHOR_RADIUS_MM:
                self._raw_points = list(existing)
                return
            if d_start <= ENDPOINT_REANCHOR_RADIUS_MM:
                self._raw_points = list(reversed(existing))
                self._continuing_from_start = True
                return

        self._raw_points = [pt]
        self.stroke_item.set_stroke(self._raw_points, closed=False)
        self.stroke_item.set_snap_halo(None)

    def _extend_pen_stroke(self, pt: tuple[float, float]) -> None:
        if not self._raw_points:
            return
        last = self._raw_points[-1]
        if math.hypot(pt[0] - last[0], pt[1] - last[1]) < 4.0:
            return

        p0 = self._raw_points[0]
        dist_p0 = math.hypot(pt[0] - p0[0], pt[1] - p0[1])
        if len(self._raw_points) >= 6 and dist_p0 <= self._loop_snap_distance_mm:
            self.stroke_item.set_snap_halo(p0)
            preview = [*self._raw_points, p0]
            self.stroke_item.set_stroke(preview, closed=False)
        else:
            self.stroke_item.set_snap_halo(None)
            self._raw_points.append(pt)
            self.stroke_item.set_stroke(self._raw_points, closed=False)

    def _finish_pen_stroke(self, release_pt: tuple[float, float]) -> None:
        self._is_drawing = False
        self.stroke_item.set_snap_halo(None)

        if len(self._raw_points) < 2:
            self._raw_points.clear()
            return

        p0 = self._raw_points[0]
        dist_p0 = math.hypot(release_pt[0] - p0[0], release_pt[1] - p0[1])
        closed = len(self._raw_points) >= 6 and dist_p0 <= self._loop_snap_distance_mm

        simplified = rdp_simplify(self._raw_points, epsilon_mm=self._smoothing_strength)
        if len(simplified) >= 3:
            smoothed = catmull_rom_smooth(simplified, closed=closed, samples_per_segment=4)
        else:
            smoothed = simplified

        self._raw_points = list(smoothed)
        self.stroke_item.set_stroke(smoothed, closed=closed)
        self.sketch_changed.emit()
        self.loop_closed_changed.emit(self.stroke_item.is_closed)

    def erase_at(self, pt: tuple[float, float], radius_mm: float = ERASER_HIT_RADIUS_MM) -> bool:
        """Trim stroke segment intersecting ``pt`` within ``radius_mm`` leaving open endpoints."""
        pts = self.stroke_item.points
        n = len(pts)
        if n < 2:
            return False

        seg_count = n if self.stroke_item.is_closed else n - 1
        hit_idx: int | None = None
        best_dist = radius_mm
        for i in range(seg_count):
            a = pts[i]
            b = pts[(i + 1) % n]
            d = point_to_segment_distance(pt, a, b)
            if d <= best_dist:
                best_dist = d
                hit_idx = i

        if hit_idx is None:
            return False

        self.curvature_item.clear_alerts()
        if self.stroke_item.is_closed:
            # Cut closed loop at hit_idx into a single clean open stroke
            reordered = pts[hit_idx + 1 :] + pts[: hit_idx + 1]
            # Drop the endpoints adjacent to the cut if enough points remain
            if len(reordered) > 4:
                reordered = reordered[1:-1]
            self.stroke_item.set_stroke(reordered, closed=False)
        else:
            # Keep the longer remaining side of the open stroke
            left = pts[: hit_idx + 1]
            right = pts[hit_idx + 1 :]
            kept = left if len(left) >= len(right) else right
            if len(kept) < 2:
                self.stroke_item.clear_stroke()
            else:
                self.stroke_item.set_stroke(kept, closed=False)

        self.sketch_changed.emit()
        self.loop_closed_changed.emit(self.stroke_item.is_closed)
        return True
