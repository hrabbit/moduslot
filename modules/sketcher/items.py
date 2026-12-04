"""Graphics items and 2D vector geometry helpers for the Sketcher canvas."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, override

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

from modules.track_designer.models import transform_local_point

COLOR_CANVAS_BG = "#0B0F19"
COLOR_GRID_LINE = "#1E293B"
COLOR_ORIGIN_AXIS = "#334155"
COLOR_ORIGIN_CROSS = "#38BDF8"
COLOR_SPACE_STROKE = "#475569"
COLOR_SPACE_FILL = "#4755691A"
COLOR_SKETCH_STROKE = "#FF5722"
COLOR_SNAP_HALO = "#22C55E"
COLOR_CURVATURE_ALERT = "#EF4444"
COLOR_TRACK_ROADBED = "#1E293B"
COLOR_TRACK_BORDER = "#94A3B8"
COLOR_TRACK_SLOT = "#E2E8F0"

Z_ORIGIN = -10.0
Z_SPACE = 0.0
Z_SKETCH = 20.0
Z_CURVATURE_ALERT = 25.0
Z_TRACK = 30.0
Z_SNAP_HALO = 40.0


def bbox_extents(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
    """Return ``(min_x, min_y, max_x, max_y)`` bounding box of ``points`` in mm."""
    if not points:
        return (0.0, 0.0, 0.0, 0.0)
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def bbox_center(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Return ``(cx, cy)`` bounding-box center of ``points`` in mm."""
    if not points:
        return (0.0, 0.0)
    min_x, min_y, max_x, max_y = bbox_extents(points)
    return (0.5 * (min_x + max_x), 0.5 * (min_y + max_y))


def polyline_length(points: Sequence[tuple[float, float]], closed: bool = False) -> float:
    """Return total arc length in mm of an ordered 2D polyline."""
    n = len(points)
    if n < 2:
        return 0.0
    total = 0.0
    limit = n if closed else n - 1
    for i in range(limit):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += math.hypot(x2 - x1, y2 - y1)
    return total


def point_to_segment_distance(
    pt: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    """Return Euclidean distance from ``pt`` to finite line segment ``a-b``."""
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def rdp_simplify(
    points: Sequence[tuple[float, float]],
    epsilon_mm: float = 2.0,
) -> list[tuple[float, float]]:
    """Reduce point count using the Ramer-Douglas-Peucker algorithm."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) <= 2 or epsilon_mm <= 0.0:
        return pts

    start, end = pts[0], pts[-1]
    max_dist = -1.0
    max_idx = 0
    for idx in range(1, len(pts) - 1):
        d = point_to_segment_distance(pts[idx], start, end)
        if d > max_dist:
            max_dist = d
            max_idx = idx

    if max_dist > epsilon_mm:
        left = rdp_simplify(pts[: max_idx + 1], epsilon_mm)
        right = rdp_simplify(pts[max_idx:], epsilon_mm)
        return left[:-1] + right
    return [start, end]


def catmull_rom_smooth(
    points: Sequence[tuple[float, float]],
    closed: bool = False,
    samples_per_segment: int = 6,
) -> list[tuple[float, float]]:
    """Interpolate a smooth Catmull-Rom spline through ``points``."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    n = len(pts)
    if n < 3 or samples_per_segment <= 1:
        return pts

    out: list[tuple[float, float]] = []
    seg_count = n if closed else n - 1
    for i in range(seg_count):
        if closed:
            p0 = pts[(i - 1) % n]
            p1 = pts[i]
            p2 = pts[(i + 1) % n]
            p3 = pts[(i + 2) % n]
        else:
            p0 = pts[max(0, i - 1)]
            p1 = pts[i]
            p2 = pts[min(n - 1, i + 1)]
            p3 = pts[min(n - 1, i + 2)]

        steps = samples_per_segment if (closed or i < seg_count - 1) else samples_per_segment + 1
        for k in range(steps):
            t = k / float(samples_per_segment)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                (2.0 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2.0 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    return out


class OriginCrosshairItem(QGraphicsItem):
    """Crisp origin ``(0, 0)`` crosshair and subtle infinite-feel axis guide lines."""

    def __init__(self, extent_mm: float = 5000.0) -> None:
        super().__init__()
        self._extent = float(extent_mm)
        self.setZValue(Z_ORIGIN)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    @override
    def boundingRect(self) -> QRectF:
        return QRectF(-self._extent, -self._extent, 2.0 * self._extent, 2.0 * self._extent)

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        axis_pen = QPen(QColor(COLOR_ORIGIN_AXIS), 1.0)
        axis_pen.setCosmetic(True)
        painter.setPen(axis_pen)
        painter.drawLine(QPointF(-self._extent, 0.0), QPointF(self._extent, 0.0))
        painter.drawLine(QPointF(0.0, -self._extent), QPointF(0.0, self._extent))

        cross_pen = QPen(QColor(COLOR_ORIGIN_CROSS), 2.0)
        cross_pen.setCosmetic(True)
        painter.setPen(cross_pen)
        painter.drawLine(QPointF(-24.0, 0.0), QPointF(24.0, 0.0))
        painter.drawLine(QPointF(0.0, -24.0), QPointF(0.0, 24.0))


class SpaceBoundaryItem(QGraphicsItemGroup):
    """Table/room space boundary rendered in neutral Slate Gray ``#475569``."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(Z_SPACE)
        self._children_items: list[QGraphicsPolygonItem] = []
        self._outer_polygons: list[list[tuple[float, float]]] = []
        self._hole_polygons: list[list[tuple[float, float]]] = []
        self._space_name: str = ""

    @property
    def has_space(self) -> bool:
        """Return True when a valid Space boundary polygon is currently loaded."""
        return bool(self._outer_polygons)

    @property
    def space_name(self) -> str:
        """Return the loaded Space display name."""
        return self._space_name

    @property
    def outer_polygons(self) -> list[list[tuple[float, float]]]:
        """Return the loaded outer boundary polygons in scene mm coordinates."""
        return [list(poly) for poly in self._outer_polygons]

    def bounds(self) -> tuple[float, float, float, float] | None:
        """Return ``(min_x, min_y, max_x, max_y)`` of the loaded Space, or ``None``."""
        pts = [pt for poly in self._outer_polygons for pt in poly]
        if not pts:
            return None
        return bbox_extents(pts)

    def clear_space(self) -> None:
        """Remove all rendered Space polygon items."""
        for item in self._children_items:
            self.removeFromGroup(item)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._children_items.clear()
        self._outer_polygons.clear()
        self._hole_polygons.clear()
        self._space_name = ""

    def set_polygons(
        self,
        outer_polygons: Sequence[Sequence[tuple[float, float]]],
        hole_polygons: Sequence[Sequence[tuple[float, float]]] = (),
        name: str = "",
        center_at_origin: bool = True,
    ) -> None:
        """Render ``outer_polygons`` and ``hole_polygons`` in Slate Gray ``#475569``."""
        self.clear_space()
        all_outer = [[(float(p[0]), float(p[1])) for p in poly] for poly in outer_polygons if poly]
        if not all_outer:
            return

        dx, dy = 0.0, 0.0
        if center_at_origin:
            cx, cy = bbox_center([pt for poly in all_outer for pt in poly])
            dx, dy = -cx, -cy

        self._outer_polygons = [[(x + dx, y + dy) for x, y in poly] for poly in all_outer]
        self._hole_polygons = [
            [(float(p[0]) + dx, float(p[1]) + dy) for p in poly] for poly in hole_polygons if poly
        ]
        self._space_name = name

        stroke_pen = QPen(QColor(COLOR_SPACE_STROKE), 2.0, Qt.PenStyle.DashLine)
        stroke_pen.setCosmetic(True)
        fill_color = QColor("#475569")
        fill_color.setAlpha(26)  # #4755691A

        for poly in self._outer_polygons:
            qpoly = QPolygonF([QPointF(x, y) for x, y in poly])
            item = QGraphicsPolygonItem(qpoly)
            item.setPen(stroke_pen)
            item.setBrush(QBrush(fill_color))
            item.setZValue(Z_SPACE)
            self.addToGroup(item)
            self._children_items.append(item)

        hole_fill = QColor(COLOR_CANVAS_BG)
        hole_fill.setAlpha(210)
        for hole in self._hole_polygons:
            qpoly = QPolygonF([QPointF(x, y) for x, y in hole])
            item = QGraphicsPolygonItem(qpoly)
            item.setPen(stroke_pen)
            item.setBrush(QBrush(hole_fill))
            item.setZValue(Z_SPACE + 0.1)
            self.addToGroup(item)
            self._children_items.append(item)


class SketchStrokeItem(QGraphicsItemGroup):
    """High-visibility coral/orange ``#FF5722`` freehand vector stroke with snap halo."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(Z_SKETCH)
        self._points: list[tuple[float, float]] = []
        self._is_closed: bool = False

        self._stroke_pen = QPen(QColor(COLOR_SKETCH_STROKE), 3.5)
        self._stroke_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._stroke_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._stroke_pen.setCosmetic(True)

        self._path_item = QGraphicsPathItem()
        self._path_item.setPen(self._stroke_pen)
        self._path_item.setZValue(Z_SKETCH)
        self.addToGroup(self._path_item)

        self._start_handle = QGraphicsEllipseItem(-6.0, -6.0, 12.0, 12.0)
        self._start_handle.setBrush(QBrush(QColor("#F8FAFC")))
        start_pen = QPen(QColor(COLOR_SKETCH_STROKE), 2.0)
        start_pen.setCosmetic(True)
        self._start_handle.setPen(start_pen)
        self._start_handle.setZValue(Z_SKETCH + 1.0)
        self._start_handle.setVisible(False)
        self.addToGroup(self._start_handle)

        self._end_handle = QGraphicsEllipseItem(-5.0, -5.0, 10.0, 10.0)
        self._end_handle.setBrush(QBrush(QColor("#F8FAFC")))
        self._end_handle.setPen(start_pen)
        self._end_handle.setZValue(Z_SKETCH + 1.0)
        self._end_handle.setVisible(False)
        self.addToGroup(self._end_handle)

        self._snap_halo = QGraphicsEllipseItem(-18.0, -18.0, 36.0, 36.0)
        halo_color = QColor(COLOR_SNAP_HALO)
        halo_pen = QPen(halo_color, 2.5)
        halo_pen.setCosmetic(True)
        halo_fill = QColor(COLOR_SNAP_HALO)
        halo_fill.setAlpha(60)
        self._snap_halo.setPen(halo_pen)
        self._snap_halo.setBrush(QBrush(halo_fill))
        self._snap_halo.setZValue(Z_SNAP_HALO)
        self._snap_halo.setVisible(False)
        self.addToGroup(self._snap_halo)

    @property
    def points(self) -> list[tuple[float, float]]:
        """Return a copy of the stroke polyline points in scene mm."""
        return list(self._points)

    @property
    def is_closed(self) -> bool:
        """Return True when the stroke forms a closed loop."""
        return self._is_closed

    @property
    def stroke_pen(self) -> QPen:
        """Return the configured stroke ``QPen``."""
        return self._stroke_pen

    @property
    def snap_halo_visible(self) -> bool:
        """Return True when the green magnetic snap halo is currently visible."""
        return self._snap_halo.isVisible()

    def set_stroke(self, points: Sequence[tuple[float, float]], closed: bool = False) -> None:
        """Update the rendered stroke polyline and endpoint handles."""
        self._points = [(float(p[0]), float(p[1])) for p in points]
        self._is_closed = bool(closed) and len(self._points) >= 3
        self._rebuild_path()

    def set_snap_halo(self, pos: tuple[float, float] | None) -> None:
        """Show or hide the green magnetic snap halo at ``pos``."""
        if pos is None:
            self._snap_halo.setVisible(False)
        else:
            self._snap_halo.setPos(QPointF(pos[0], pos[1]))
            self._snap_halo.setVisible(True)

    def clear_stroke(self) -> None:
        """Clear all stroke points, handles, and snap halo."""
        self._points.clear()
        self._is_closed = False
        self._path_item.setPath(QPainterPath())
        self._start_handle.setVisible(False)
        self._end_handle.setVisible(False)
        self._snap_halo.setVisible(False)

    def _rebuild_path(self) -> None:
        path = QPainterPath()
        if self._points:
            path.moveTo(QPointF(self._points[0][0], self._points[0][1]))
            for x, y in self._points[1:]:
                path.lineTo(QPointF(x, y))
            if self._is_closed:
                path.closeSubpath()

        self._path_item.setPath(path)

        if self._points:
            p0 = self._points[0]
            self._start_handle.setPos(QPointF(p0[0], p0[1]))
            self._start_handle.setVisible(True)
            if not self._is_closed and len(self._points) >= 2:
                pn = self._points[-1]
                self._end_handle.setPos(QPointF(pn[0], pn[1]))
                self._end_handle.setVisible(True)
            else:
                self._end_handle.setVisible(False)
        else:
            self._start_handle.setVisible(False)
            self._end_handle.setVisible(False)


class CurvatureAlertItem(QGraphicsItemGroup):
    """Advisory bright red ``#EF4444`` highlight overlay for overly tight sketched turns."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(Z_CURVATURE_ALERT)
        self._segment_items: list[QGraphicsPathItem] = []

    @property
    def alert_count(self) -> int:
        """Return the number of currently highlighted curvature violation segments."""
        return len(self._segment_items)

    def clear_alerts(self) -> None:
        """Remove all advisory curvature alert overlays."""
        for item in self._segment_items:
            self.removeFromGroup(item)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._segment_items.clear()

    def set_violations(self, violations: Sequence[Any]) -> None:
        """Render glowing red segments with hover tooltips for each ``CurvatureViolation``."""
        self.clear_alerts()
        alert_pen = QPen(QColor(COLOR_CURVATURE_ALERT), 5.5)
        alert_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        alert_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        alert_pen.setCosmetic(True)

        for violation in violations:
            pts = getattr(violation, "segment_points", ())
            if len(pts) < 2:
                continue
            path = QPainterPath()
            path.moveTo(QPointF(pts[0][0], pts[0][1]))
            for x, y in pts[1:]:
                path.lineTo(QPointF(x, y))
            item = QGraphicsPathItem(path)
            item.setPen(alert_pen)
            item.setToolTip(str(getattr(violation, "tooltip", "")))
            item.setZValue(Z_CURVATURE_ALERT)
            self.addToGroup(item)
            self._segment_items.append(item)


class FittedTrackOverlayItem(QGraphicsItemGroup):
    """Renders closed modular track pieces centered over the sketch at configurable opacity."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(Z_TRACK)
        self.setOpacity(0.85)
        self._pieces: list[Any] = []
        self._children_items: list[QGraphicsItem] = []

    @property
    def pieces(self) -> list[Any]:
        """Return currently rendered ``FittedPiece`` items."""
        return list(self._pieces)

    def clear_pieces(self) -> None:
        """Remove all rendered modular track pieces."""
        for item in self._children_items:
            self.removeFromGroup(item)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._children_items.clear()
        self._pieces.clear()

    def set_pieces(self, pieces: Sequence[Any]) -> None:
        """Render ``pieces`` roadbed polygons and guide slot centerlines."""
        self.clear_pieces()
        self._pieces = list(pieces)

        roadbed_brush = QBrush(QColor(COLOR_TRACK_ROADBED))
        border_pen = QPen(QColor(COLOR_TRACK_BORDER), 1.2)
        border_pen.setCosmetic(True)
        slot_pen = QPen(QColor(COLOR_TRACK_SLOT), 1.0)
        slot_pen.setCosmetic(True)

        for piece in self._pieces:
            part_def = getattr(piece, "part_def", {}) or {}
            surface = part_def.get("surface", {}) if isinstance(part_def, dict) else {}
            raw_poly = surface.get("boundary_polygon", []) if isinstance(surface, dict) else []
            pos = getattr(piece, "position", (0.0, 0.0))
            rot = float(getattr(piece, "rotation_deg", 0.0))
            flipped = bool(getattr(piece, "is_flipped", False))

            if isinstance(raw_poly, list) and len(raw_poly) >= 3:
                world_pts = [
                    QPointF(
                        *transform_local_point(
                            float(pt.get("x", 0.0)),
                            float(pt.get("y", 0.0)),
                            pos[0],
                            pos[1],
                            rot,
                            flipped,
                        )
                    )
                    for pt in raw_poly
                    if isinstance(pt, dict)
                ]
                if len(world_pts) >= 3:
                    poly_item = QGraphicsPolygonItem(QPolygonF(world_pts))
                    poly_item.setBrush(roadbed_brush)
                    poly_item.setPen(border_pen)
                    poly_item.setZValue(Z_TRACK)
                    self.addToGroup(poly_item)
                    self._children_items.append(poly_item)

            # Render entry-to-exit guide line for crisp visual clarity
            ports = part_def.get("ports", []) if isinstance(part_def, dict) else []
            if isinstance(ports, list) and len(ports) >= 2:
                p0 = ports[0].get("position", {})
                p1 = ports[1].get("position", {})
                w0 = transform_local_point(
                    float(p0.get("x", 0.0)),
                    float(p0.get("y", 0.0)),
                    pos[0],
                    pos[1],
                    rot,
                    flipped,
                )
                w1 = transform_local_point(
                    float(p1.get("x", 0.0)),
                    float(p1.get("y", 0.0)),
                    pos[0],
                    pos[1],
                    rot,
                    flipped,
                )
                path = QPainterPath()
                path.moveTo(QPointF(w0[0], w0[1]))
                path.lineTo(QPointF(w1[0], w1[1]))
                line_item = QGraphicsPathItem(path)
                line_item.setPen(slot_pen)
                line_item.setZValue(Z_TRACK + 0.1)
                self.addToGroup(line_item)
                self._children_items.append(line_item)
