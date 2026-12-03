"""Non-destructive 4-layer interactive drafting canvas for Track Sketcher."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QUndoCommand,
    QUndoStack,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QWidget,
)

from modules.sketcher.solver import FittedPiece, OverpassInfo
from modules.sketcher.vision import evaluate_catmull_rom_spline
from modules.track_designer.models import transform_local_point
from modules.track_designer.space_selector import (
    SpaceUnderlayData,
    _point_in_polygon,
    load_space_underlay,
)

# Canonical 4-layer Z-ordering constants
Z_LAYER_SPACE = 0.0
Z_LAYER_BACKDROP_BEHIND = 1.0
Z_LAYER_SKETCH = 2.0
Z_LAYER_TRACK = 3.0
Z_LAYER_BACKDROP_OVERLAY = 4.0

# Theme palette tokens (high-contrast: slate space vs neon coral sketch vs charcoal track)
COLOR_CANVAS_BG = "#0B0F19"
COLOR_GRID_LINE = "#1F2937"
COLOR_SPACE_STROKE = "#64748B"
COLOR_SPACE_FILL = "#64748B"
COLOR_SKETCH_STROKE = "#FF5722"
COLOR_SKETCH_WARNING = "#F59E0B"
COLOR_NODE_FILL = "#FF5722"
COLOR_NODE_SELECTED = "#FACC15"
COLOR_TANGENT_LINE = "#94A3B8"
COLOR_TRACK_ROADBED = "#1E293B"
COLOR_TRACK_BORDER = "#64748B"
COLOR_TRACK_OVERPASS_BORDER = "#F59E0B"
COLOR_TRACK_OVERPASS_FILL = "#453315"
COLOR_TRACK_RAIL = "#CBD5E1"
COLOR_TRACK_SLOT = "#0F172A"

TOOL_SELECT = "select"
TOOL_PAN = "pan"
TOOL_PEN = "pen"
TOOL_ERASER = "eraser"
TOOL_OBSTACLE = "obstacle"
TOOL_FREEHAND = "freehand"
TOOL_SPLINE = "spline"
TOOL_POLYLINE = "polyline"
TOOL_CALIBRATE = "calibrate"

SKETCH_STROKE_WIDTH_PX = 3.5
ENDPOINT_SNAP_THRESHOLD_PX = 15.0
AUTO_CLOSE_SNAP_MM = 25.0
BOW_STRAIGHT_EPS_MM = 1.0


def _deduplicate_points(
    points: Sequence[tuple[float, float]],
    min_dist_mm: float = 8.0,
) -> list[tuple[float, float]]:
    """Remove consecutive micro-jitter points closer than ``min_dist_mm``."""
    if not points:
        return []
    out: list[tuple[float, float]] = [points[0]]
    for pt in points[1:]:
        if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) >= min_dist_mm:
            out.append(pt)
    if len(points) > 1 and out[-1] != points[-1]:
        out.append(points[-1])
    return out


def _rdp_simplify(
    points: Sequence[tuple[float, float]],
    epsilon_mm: float = 14.0,
) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker polyline simplification preserving organic curve shape."""
    if len(points) <= 2:
        return list(points)
    start = points[0]
    end = points[-1]
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    seg_len = math.hypot(dx, dy)
    max_dist = -1.0
    max_idx = 0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        if seg_len <= 1e-9:
            d = math.hypot(px - start[0], py - start[1])
        else:
            d = abs(dy * px - dx * py + end[0] * start[1] - end[1] * start[0]) / seg_len
        if d > max_dist:
            max_dist = d
            max_idx = i
    if max_dist > epsilon_mm:
        left = _rdp_simplify(points[: max_idx + 1], epsilon_mm)
        right = _rdp_simplify(points[max_idx:], epsilon_mm)
        return left[:-1] + right
    return [start, end]


@dataclass(frozen=True)
class BowSegmentSpec:
    """Analytical representation of a straight or circular-arc bowed sketch segment."""

    start: tuple[float, float]
    end: tuple[float, float]
    bow_offset_mm: float
    kind: str  # "straight" or "curve"
    length_mm: float
    radius_mm: float | None
    sweep_deg: float
    direction: int  # +1 CCW, -1 CW, 0 straight


def _chord_normal(
    a: tuple[float, float],
    b: tuple[float, float],
) -> tuple[float, float, float]:
    """Return ``(nx, ny, chord_len)`` unit normal perpendicular to ``a -> b``."""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    chord = math.hypot(dx, dy)
    if chord <= 1e-6:
        return (0.0, 0.0, 0.0)
    return (-dy / chord, dx / chord, chord)


def compute_bow_segment_spec(
    a: tuple[float, float],
    b: tuple[float, float],
    bow_mm: float,
) -> BowSegmentSpec:
    """Compute exact analytical straight or circular arc parameters for a bowed segment."""
    _nx, _ny, chord = _chord_normal(a, b)
    if chord <= 1e-6 or abs(bow_mm) <= BOW_STRAIGHT_EPS_MM:
        return BowSegmentSpec(
            start=a,
            end=b,
            bow_offset_mm=0.0,
            kind="straight",
            length_mm=chord,
            radius_mm=None,
            sweep_deg=0.0,
            direction=0,
        )
    h = abs(bow_mm)
    radius = (chord * chord) / (8.0 * h) + (h * 0.5)
    half_chord_ratio = max(-1.0, min(1.0, (chord * 0.5) / max(radius, 1e-6)))
    half_sweep = math.asin(half_chord_ratio)
    sweep_rad = 2.0 * (math.pi - half_sweep) if h > radius else 2.0 * half_sweep
    arc_len = radius * sweep_rad
    # Positive bow along left normal (-dy, dx) bows outward left => CW (-1) in screen coords
    direction = -1 if bow_mm > 0.0 else 1
    return BowSegmentSpec(
        start=a,
        end=b,
        bow_offset_mm=float(bow_mm),
        kind="curve",
        length_mm=arc_len,
        radius_mm=radius,
        sweep_deg=math.degrees(sweep_rad),
        direction=direction,
    )


def sample_bow_segment(
    a: tuple[float, float],
    b: tuple[float, float],
    bow_mm: float,
    steps: int = 20,
) -> list[tuple[float, float]]:
    """Sample points along a straight segment or circular bow arc from ``a`` to ``b``."""
    nx, ny, chord = _chord_normal(a, b)
    if chord <= 1e-6 or abs(bow_mm) <= BOW_STRAIGHT_EPS_MM:
        return [a, b]

    h = abs(bow_mm)
    sign = 1.0 if bow_mm > 0.0 else -1.0
    mx = 0.5 * (a[0] + b[0])
    my = 0.5 * (a[1] + b[1])
    radius = (chord * chord) / (8.0 * h) + (h * 0.5)
    center_offset = sign * (h - radius)
    cx = mx + nx * center_offset
    cy = my + ny * center_offset

    ang_a = math.atan2(a[1] - cy, a[0] - cx)
    ang_b = math.atan2(b[1] - cy, b[0] - cx)
    apex_x = mx + nx * bow_mm
    apex_y = my + ny * bow_mm
    ang_mid = math.atan2(apex_y - cy, apex_x - cx)

    # Determine signed sweep from ang_a to ang_b that passes through ang_mid
    ccw_total = (ang_b - ang_a) % (2.0 * math.pi)
    ccw_mid = (ang_mid - ang_a) % (2.0 * math.pi)
    sweep = ccw_total if ccw_mid <= ccw_total + 1e-6 else ccw_total - 2.0 * math.pi

    n_steps = max(4, int(steps))
    pts: list[tuple[float, float]] = []
    for k in range(n_steps + 1):
        ang = ang_a + sweep * (k / n_steps)
        pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    pts[0] = a
    pts[-1] = b
    return pts


class SpaceUnderlayItem(QGraphicsItemGroup):
    """Layer 0: Room/table perimeter polygon loaded from the ``spaces`` module."""

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.setZValue(Z_LAYER_SPACE)
        self._data: SpaceUnderlayData | None = None
        self._children_items: list[QGraphicsPolygonItem] = []

    @property
    def underlay_data(self) -> SpaceUnderlayData | None:
        """Return the currently loaded ``SpaceUnderlayData``, or ``None``."""
        return self._data

    def clear_underlay(self) -> None:
        """Remove all rendered Space polygons."""
        for item in self._children_items:
            self.removeFromGroup(item)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._children_items.clear()
        self._data = None

    def load_from_path(self, path: Path | None) -> bool:
        """Load and render a Space JSON boundary file at Z-Layer 0."""
        self.clear_underlay()
        if path is None:
            return False
        data = load_space_underlay(path)
        if data is None or not data.is_valid:
            return False
        self.set_underlay_data(data)
        return True

    def set_underlay_data(self, data: SpaceUnderlayData | None) -> None:
        """Render pre-parsed ``SpaceUnderlayData`` polygons."""
        self.clear_underlay()
        if data is None or not data.is_valid:
            return
        self._data = data

        fill_color = QColor(COLOR_SPACE_FILL)
        fill_color.setAlpha(20)
        stroke_pen = QPen(QColor(COLOR_SPACE_STROKE), 1.5, Qt.PenStyle.DashLine)
        stroke_pen.setCosmetic(True)

        for poly_pts in data.outer_polygons:
            qpoly = QPolygonF([QPointF(x, y) for x, y in poly_pts])
            poly_item = QGraphicsPolygonItem(qpoly)
            poly_item.setPen(stroke_pen)
            poly_item.setBrush(QBrush(fill_color))
            poly_item.setZValue(Z_LAYER_SPACE)
            self.addToGroup(poly_item)
            self._children_items.append(poly_item)

        hole_fill = QColor(COLOR_CANVAS_BG)
        hole_fill.setAlpha(200)
        hole_pen = QPen(QColor(COLOR_SPACE_STROKE), 2.0, Qt.PenStyle.DashLine)
        hole_pen.setCosmetic(True)
        for hole_pts in data.hole_polygons:
            qpoly = QPolygonF([QPointF(x, y) for x, y in hole_pts])
            hole_item = QGraphicsPolygonItem(qpoly)
            hole_item.setPen(hole_pen)
            hole_item.setBrush(QBrush(hole_fill))
            hole_item.setZValue(Z_LAYER_SPACE + 0.1)
            self.addToGroup(hole_item)
            self._children_items.append(hole_item)

    def set_rectangular_boundary(self, width_mm: float, height_mm: float) -> None:
        """Render a rectangular table boundary ``(0..width_mm, 0..height_mm)``."""
        w = max(200.0, float(width_mm))
        h = max(200.0, float(height_mm))
        outer = ((0.0, 0.0), (w, 0.0), (w, h), (0.0, h))
        existing_holes = self._data.hole_polygons if self._data is not None else ()
        data = SpaceUnderlayData(
            name=f"{int(round(w))} x {int(round(h))} mm",
            path=Path(""),
            outer_polygons=(outer,),
            hole_polygons=existing_holes,
        )
        self.set_underlay_data(data)

    def add_obstacle_rect(
        self,
        cx: float,
        cy: float,
        width_mm: float = 250.0,
        height_mm: float = 250.0,
    ) -> None:
        """Add a rectangular keep-out obstacle hole to the active boundary."""
        hw = max(20.0, float(width_mm) * 0.5)
        hh = max(20.0, float(height_mm) * 0.5)
        hole = (
            (cx - hw, cy - hh),
            (cx + hw, cy - hh),
            (cx + hw, cy + hh),
            (cx - hw, cy + hh),
        )
        if self._data is None or not self._data.is_valid:
            outer = ((0.0, 0.0), (3000.0, 0.0), (3000.0, 1500.0), (0.0, 1500.0))
            data = SpaceUnderlayData(
                name="3000 x 1500 mm",
                path=Path(""),
                outer_polygons=(outer,),
                hole_polygons=(hole,),
            )
        else:
            data = SpaceUnderlayData(
                name=self._data.name,
                path=self._data.path,
                outer_polygons=self._data.outer_polygons,
                hole_polygons=(*self._data.hole_polygons, hole),
            )
        self.set_underlay_data(data)

    def contains_point(self, x: float, y: float) -> bool:
        """Return True if ``(x, y)`` lies inside the Space boundary and outside any holes."""
        if self._data is None or not self._data.is_valid:
            return True
        in_outer = any(_point_in_polygon(x, y, poly) for poly in self._data.outer_polygons)
        if not in_outer:
            return False
        in_hole = any(_point_in_polygon(x, y, hole) for hole in self._data.hole_polygons)
        return not in_hole


class BackdropImageItem(QGraphicsPixmapItem):
    """Layer 1 (or 4 in Onion-Skin mode): Persistent reference raster image."""

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.setZValue(Z_LAYER_BACKDROP_BEHIND)
        self._opacity_percent: int = 60
        self._onion_skin: bool = False
        self._image_path: Path | None = None
        self._mm_per_pixel: float = 2.0
        self.setOpacity(self._opacity_percent / 100.0)
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)

    @property
    def image_path(self) -> Path | None:
        """Return the loaded image file path, if any."""
        return self._image_path

    @property
    def opacity_percent(self) -> int:
        """Return backdrop opacity percentage (0..100)."""
        return self._opacity_percent

    @property
    def is_onion_skin(self) -> bool:
        """Return True when rendered above the fitted track layer (Z=4)."""
        return self._onion_skin

    @property
    def mm_per_pixel(self) -> float:
        """Return the calibrated millimeters-per-pixel scale factor."""
        return self._mm_per_pixel

    def load_image(self, path: Path | str, mm_per_pixel: float = 2.0) -> bool:
        """Load a raster image from disk into the persistent backdrop layer."""
        file_path = Path(path)
        pixmap = QPixmap(str(file_path))
        if pixmap.isNull():
            return False
        self._image_path = file_path
        self._mm_per_pixel = max(0.01, float(mm_per_pixel))
        self.setPixmap(pixmap)
        self.setScale(self._mm_per_pixel)
        self.setPos(0.0, 0.0)
        self.setRotation(0.0)
        self.setVisible(True)
        return True

    def set_pixmap_direct(self, pixmap: QPixmap, mm_per_pixel: float = 2.0) -> None:
        """Set a ``QPixmap`` directly (useful for testing or in-memory images)."""
        self._mm_per_pixel = max(0.01, float(mm_per_pixel))
        self.setPixmap(pixmap)
        self.setScale(self._mm_per_pixel)
        self.setVisible(not pixmap.isNull())

    def set_opacity_percent(self, percent: int) -> None:
        """Set backdrop opacity in the range ``0..100``."""
        clamped = max(0, min(100, int(percent)))
        self._opacity_percent = clamped
        self.setOpacity(clamped / 100.0)

    def set_onion_skin(self, enabled: bool) -> None:
        """Toggle Z-ordering between Behind Track (Z=1) and Onion-Skin Overlay (Z=4)."""
        self._onion_skin = bool(enabled)
        self.setZValue(Z_LAYER_BACKDROP_OVERLAY if self._onion_skin else Z_LAYER_BACKDROP_BEHIND)

    def apply_calibration(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        real_world_mm: float,
    ) -> float:
        """Rescale the backdrop so scene distance ``|p2 - p1|`` equals ``real_world_mm``.

        Returns the new ``mm_per_pixel`` scale factor.
        """
        scene_dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if scene_dist <= 1e-6 or real_world_mm <= 0.0:
            return self._mm_per_pixel
        ratio = float(real_world_mm) / scene_dist
        self._mm_per_pixel *= ratio
        self.setScale(self._mm_per_pixel)
        return self._mm_per_pixel


class SketchNodeHandle(QGraphicsEllipseItem):
    """Interactive circular anchor handle for a vector sketch control point."""

    HANDLE_RADIUS = 10.0

    def __init__(
        self,
        node_index: int,
        x: float,
        y: float,
        on_moved: Callable[[int, float, float], None],
        on_released: Callable[[int], None],
        parent: QGraphicsItem | None = None,
    ) -> None:
        r = self.HANDLE_RADIUS
        super().__init__(-r, -r, 2.0 * r, 2.0 * r, parent)
        self.node_index = node_index
        self._on_moved = on_moved
        self._on_released = on_released
        self._suppress_notify = False

        self.setPos(x, y)
        self.setZValue(Z_LAYER_SKETCH + 0.2)
        self.setBrush(QBrush(QColor(COLOR_NODE_FILL)))
        pen = QPen(QColor("#0B0F19"), 2.0)
        pen.setCosmetic(True)
        self.setPen(pen)

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def move_programmatically(self, x: float, y: float) -> None:
        """Move this handle and trigger the same update callback as a user drag."""
        self.setPos(x, y)
        self._on_moved(self.node_index, x, y)
        self._on_released(self.node_index)

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: object,
    ) -> object:
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self._suppress_notify
        ):
            pos = self.pos()
            self._on_moved(self.node_index, float(pos.x()), float(pos.y()))
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            selected = bool(value)
            self.setBrush(QBrush(QColor(COLOR_NODE_SELECTED if selected else COLOR_NODE_FILL)))
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._on_released(self.node_index)


class MidpointBowHandle(QGraphicsEllipseItem):
    """Interactive midpoint bow handle constrained perpendicularly to its segment chord."""

    HANDLE_RADIUS = 7.0

    def __init__(
        self,
        segment_index: int,
        point_a: tuple[float, float],
        point_b: tuple[float, float],
        bow_offset_mm: float,
        on_bow_changed: Callable[[int, float], None],
        on_released: Callable[[int], None],
        parent: QGraphicsItem | None = None,
    ) -> None:
        r = self.HANDLE_RADIUS
        super().__init__(-r, -r, 2.0 * r, 2.0 * r, parent)
        self.segment_index = segment_index
        self._a = point_a
        self._b = point_b
        self._bow_offset_mm = float(bow_offset_mm)
        self._on_bow_changed = on_bow_changed
        self._on_released = on_released
        self._suppress_notify = False

        self.setZValue(Z_LAYER_SKETCH + 0.25)
        self.setBrush(QBrush(QColor("#0F172A")))
        pen = QPen(QColor(COLOR_SKETCH_STROKE), 2.0)
        pen.setCosmetic(True)
        self.setPen(pen)

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._sync_pos_from_bow()

    @property
    def bow_offset_mm(self) -> float:
        """Return the current signed perpendicular bow offset in millimeters."""
        return self._bow_offset_mm

    def _sync_pos_from_bow(self) -> None:
        nx, ny, _chord = _chord_normal(self._a, self._b)
        mx = 0.5 * (self._a[0] + self._b[0])
        my = 0.5 * (self._a[1] + self._b[1])
        self._suppress_notify = True
        try:
            self.setPos(mx + nx * self._bow_offset_mm, my + ny * self._bow_offset_mm)
        finally:
            self._suppress_notify = False

    def set_bow_programmatically(self, bow_mm: float) -> None:
        """Update bow offset programmatically and notify the parent sketch item."""
        self._bow_offset_mm = float(bow_mm)
        self._sync_pos_from_bow()
        self._on_bow_changed(self.segment_index, self._bow_offset_mm)
        self._on_released(self.segment_index)

    def itemChange(
        self,
        change: QGraphicsItem.GraphicsItemChange,
        value: object,
    ) -> object:
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionChange
            and not self._suppress_notify
            and isinstance(value, QPointF)
        ):
            nx, ny, chord = _chord_normal(self._a, self._b)
            mx = 0.5 * (self._a[0] + self._b[0])
            my = 0.5 * (self._a[1] + self._b[1])
            if chord > 1e-6:
                proj = (float(value.x()) - mx) * nx + (float(value.y()) - my) * ny
                self._bow_offset_mm = proj
                return QPointF(mx + nx * proj, my + ny * proj)
        elif (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self._suppress_notify
        ):
            self._on_bow_changed(self.segment_index, self._bow_offset_mm)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        self._on_released(self.segment_index)


class VectorSketchItem(QGraphicsPathItem):
    """Layer 2: Editable Spaces-style vector stroke with anchor nodes and midpoint bow handles."""

    def __init__(
        self,
        on_changed: Callable[[], None] | None = None,
        on_node_released: Callable[[], None] | None = None,
        space_checker: Callable[[float, float], bool] | None = None,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self.setZValue(Z_LAYER_SKETCH)
        self._nodes: list[tuple[float, float]] = []
        self._bow_offsets: list[float] = []
        self._closed: bool = True
        self._smooth: bool = False
        self._handles: list[SketchNodeHandle] = []
        self._bow_handles: list[MidpointBowHandle] = []
        self._tangent_lines: list[QGraphicsLineItem] = []
        self._warning_path_item = QGraphicsPathItem(self)
        self._warning_path_item.setZValue(Z_LAYER_SKETCH + 0.05)

        self._on_changed = on_changed
        self._on_node_released = on_node_released
        self._space_checker = space_checker
        self._has_boundary_violation: bool = False

        pen = QPen(
            QColor(COLOR_SKETCH_STROKE),
            SKETCH_STROKE_WIDTH_PX,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))

        warn_pen = QPen(QColor(COLOR_SKETCH_WARNING), 4.0)
        warn_pen.setCosmetic(True)
        self._warning_path_item.setPen(warn_pen)

    @property
    def nodes(self) -> list[tuple[float, float]]:
        """Return a copy of the current anchor node coordinates."""
        return list(self._nodes)

    @property
    def handles(self) -> list[SketchNodeHandle]:
        """Return the active ``SketchNodeHandle`` items."""
        return list(self._handles)

    @property
    def bow_offsets(self) -> list[float]:
        """Return a copy of per-segment perpendicular bow offsets in millimeters."""
        return list(self._bow_offsets)

    @property
    def bow_handles(self) -> list[MidpointBowHandle]:
        """Return the active ``MidpointBowHandle`` items."""
        return list(self._bow_handles)

    @property
    def is_closed(self) -> bool:
        """Return True if the vector sketch forms a closed loop."""
        return self._closed

    @property
    def has_boundary_violation(self) -> bool:
        """Return True if any portion of the sketch exceeds the active Space boundary."""
        return self._has_boundary_violation

    def _expected_edge_count(self) -> int:
        n = len(self._nodes)
        if n < 2:
            return 0
        return n if self._closed else n - 1

    def _sync_bow_length(self) -> None:
        expected = self._expected_edge_count()
        if len(self._bow_offsets) < expected:
            self._bow_offsets.extend([0.0] * (expected - len(self._bow_offsets)))
        elif len(self._bow_offsets) > expected:
            self._bow_offsets = self._bow_offsets[:expected]

    def set_segment_bow(self, segment_index: int, bow_mm: float) -> bool:
        """Set the perpendicular bow offset for ``segment_index`` and repaint."""
        self._sync_bow_length()
        if not (0 <= segment_index < len(self._bow_offsets)):
            return False
        self._bow_offsets[segment_index] = float(bow_mm)
        self._smooth = False
        self._rebuild_handles()
        self._rebuild_path()
        if self._on_changed is not None:
            self._on_changed()
        return True

    def get_analytical_segments(self) -> list[BowSegmentSpec]:
        """Return analytical straight/arc ``BowSegmentSpec`` entries for all segments."""
        n = len(self._nodes)
        edge_count = self._expected_edge_count()
        if edge_count == 0:
            return []
        self._sync_bow_length()
        specs: list[BowSegmentSpec] = []
        for i in range(edge_count):
            a = self._nodes[i]
            b = self._nodes[(i + 1) % n]
            specs.append(compute_bow_segment_spec(a, b, self._bow_offsets[i]))
        return specs

    def clear_sketch(self) -> None:
        """Remove all sketch nodes, bow offsets, handles, and paths."""
        self._nodes.clear()
        self._bow_offsets.clear()
        self._rebuild_handles()
        self.setPath(QPainterPath())
        self._warning_path_item.setPath(QPainterPath())
        self._has_boundary_violation = False
        if self._on_changed is not None:
            self._on_changed()

    def set_nodes(
        self,
        nodes: Sequence[tuple[float, float]],
        closed: bool = True,
        smooth: bool = True,
        notify: bool = True,
        bow_offsets: Sequence[float] | None = None,
    ) -> None:
        """Replace anchor nodes, rebuild interactive handles, and repaint."""
        self._nodes = [(float(x), float(y)) for x, y in nodes]
        self._closed = bool(closed)
        self._smooth = bool(smooth)
        if bow_offsets is not None:
            self._bow_offsets = [float(b) for b in bow_offsets]
        else:
            self._bow_offsets = [0.0] * self._expected_edge_count()
        self._sync_bow_length()
        self._rebuild_handles()
        self._rebuild_path()
        if notify and self._on_changed is not None:
            self._on_changed()

    def append_node(self, x: float, y: float) -> int:
        """Append a new anchor node and return its index."""
        self._nodes.append((float(x), float(y)))
        self._sync_bow_length()
        self._rebuild_handles()
        self._rebuild_path()
        if self._on_changed is not None:
            self._on_changed()
        return len(self._nodes) - 1

    def insert_node_on_nearest_edge(self, x: float, y: float) -> int | None:
        """Insert a new anchor node on the edge nearest to ``(x, y)`` (splits segment)."""
        n = len(self._nodes)
        if n < 2:
            return self.append_node(x, y)

        self._sync_bow_length()
        best_edge = 0
        best_dist = float("inf")
        edge_count = self._expected_edge_count()
        for i in range(edge_count):
            a = self._nodes[i]
            b = self._nodes[(i + 1) % n]
            seg_pts = sample_bow_segment(a, b, self._bow_offsets[i], steps=16)
            for j in range(len(seg_pts) - 1):
                ax, ay = seg_pts[j]
                bx, by = seg_pts[j + 1]
                dx, dy = bx - ax, by - ay
                len_sq = dx * dx + dy * dy
                t = (
                    0.0
                    if len_sq <= 1e-9
                    else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / len_sq))
                )
                px, py = ax + t * dx, ay + t * dy
                d = math.hypot(x - px, y - py)
                if d < best_dist:
                    best_dist = d
                    best_edge = i

        insert_idx = best_edge + 1
        self._nodes.insert(insert_idx, (float(x), float(y)))
        # Split bowed edge into two clean segments with independent midpoint bow handles
        self._bow_offsets[best_edge : best_edge + 1] = [0.0, 0.0]
        self._sync_bow_length()
        self._rebuild_handles()
        self._rebuild_path()
        if self._on_changed is not None:
            self._on_changed()
        if self._on_node_released is not None:
            self._on_node_released()
        return insert_idx

    def node_degree(self, index: int) -> int:
        """Return topological degree (0, 1, or 2) of node ``index``."""
        n = len(self._nodes)
        if not (0 <= index < n) or n < 2:
            return 0
        if self._closed:
            return 2
        if index == 0 or index == n - 1:
            return 1
        return 2

    def delete_node(self, index: int, *, hard_delete: bool = False) -> bool:
        """Degree-aware node deletion: dissolve (Delete) vs hard-delete (Shift+Delete)."""
        n = len(self._nodes)
        if not (0 <= index < n):
            return False

        deg = self.node_degree(index)
        self._sync_bow_length()

        if deg <= 1:
            # Endpoint node (Degree 1): remove node and its attached segment
            self._nodes.pop(index)
            if self._bow_offsets:
                self._bow_offsets.pop(0 if index == 0 else -1)
            if len(self._nodes) < 3:
                self._closed = False
        elif not hard_delete:
            # Degree 2 dissolve: remove node and collapse adjacent nodes into one segment
            self._nodes.pop(index)
            if len(self._nodes) < 3:
                self._closed = False
            self._bow_offsets = [0.0] * self._expected_edge_count()
        elif self._closed:
            # Degree 2 hard-delete on closed loop: remove node & attached segments -> opens loop
            remaining = self._nodes[index + 1 :] + self._nodes[:index]
            self._nodes = remaining
            self._closed = False
            self._bow_offsets = [0.0] * self._expected_edge_count()
        else:
            # Degree 2 hard-delete on open chain: remove node & both attached segments
            left = self._nodes[:index]
            right = self._nodes[index + 1 :]
            self._nodes = left if len(left) >= len(right) else right
            if len(self._nodes) < 2:
                self._nodes = []
            self._closed = False
            self._bow_offsets = [0.0] * self._expected_edge_count()

        self._sync_bow_length()
        self._rebuild_handles()
        self._rebuild_path()
        if self._on_changed is not None:
            self._on_changed()
        if self._on_node_released is not None:
            self._on_node_released()
        return True

    def remove_node(self, index: int) -> bool:
        """Dissolve/remove anchor node at ``index`` if valid."""
        return self.delete_node(index, hard_delete=False)

    def remove_selected_nodes(self, *, hard_delete: bool = False) -> int:
        """Delete all currently selected anchor nodes using degree-aware rules."""
        selected_indices = sorted(
            (h.node_index for h in self._handles if h.isSelected()),
            reverse=True,
        )
        if not selected_indices:
            return 0
        removed = 0
        for idx in selected_indices:
            if self.delete_node(idx, hard_delete=hard_delete):
                removed += 1
        return removed

    def get_evaluated_curve(self, samples_per_segment: int = 12) -> list[tuple[float, float]]:
        """Return dense ``(x, y)`` curve samples along bowed arcs, spline, or polyline."""
        n = len(self._nodes)
        if n < 2:
            return list(self._nodes)
        self._sync_bow_length()
        has_bows = any(abs(b) > BOW_STRAIGHT_EPS_MM for b in self._bow_offsets)
        if has_bows or not self._smooth:
            edge_count = self._expected_edge_count()
            pts: list[tuple[float, float]] = []
            for i in range(edge_count):
                a = self._nodes[i]
                b = self._nodes[(i + 1) % n]
                seg = sample_bow_segment(a, b, self._bow_offsets[i], steps=samples_per_segment)
                if pts:
                    pts.extend(seg[1:])
                else:
                    pts.extend(seg)
            if self._closed and len(pts) > 1:
                pts.pop()  # Avoid duplicating closing point
            return pts
        if self._smooth and n >= 3:
            return evaluate_catmull_rom_spline(
                self._nodes,
                closed=self._closed,
                samples_per_segment=samples_per_segment,
            )
        return list(self._nodes)

    def refresh_boundary_check(self) -> bool:
        """Re-evaluate Space boundary violations and update amber warning overlay."""
        self._rebuild_path()
        return self._has_boundary_violation

    def _handle_moved(self, index: int, x: float, y: float) -> None:
        if 0 <= index < len(self._nodes):
            self._nodes[index] = (x, y)
            self._sync_bow_handles_positions()
            self._rebuild_path()
            self._rebuild_tangents()
            if self._on_changed is not None:
                self._on_changed()

    def _bow_handle_moved(self, segment_index: int, bow_mm: float) -> None:
        self._sync_bow_length()
        if 0 <= segment_index < len(self._bow_offsets):
            self._bow_offsets[segment_index] = float(bow_mm)
            self._smooth = False
            self._rebuild_path()
            if self._on_changed is not None:
                self._on_changed()

    def _sync_bow_handles_positions(self) -> None:
        n = len(self._nodes)
        edge_count = self._expected_edge_count()
        if len(self._bow_handles) != edge_count:
            return
        for i, bh in enumerate(self._bow_handles):
            bh._a = self._nodes[i]
            bh._b = self._nodes[(i + 1) % n]
            bh._sync_pos_from_bow()

    def _handle_released(self, _index: int) -> None:
        if self._on_node_released is not None:
            self._on_node_released()

    def _rebuild_handles(self) -> None:
        scene = self.scene()
        for h in self._handles:
            if scene is not None:
                scene.removeItem(h)
        self._handles.clear()

        for bh in self._bow_handles:
            if scene is not None:
                scene.removeItem(bh)
        self._bow_handles.clear()

        for idx, (x, y) in enumerate(self._nodes):
            handle = SketchNodeHandle(
                node_index=idx,
                x=x,
                y=y,
                on_moved=self._handle_moved,
                on_released=self._handle_released,
                parent=self,
            )
            self._handles.append(handle)

        n = len(self._nodes)
        edge_count = self._expected_edge_count()
        self._sync_bow_length()
        for seg_idx in range(edge_count):
            a = self._nodes[seg_idx]
            b = self._nodes[(seg_idx + 1) % n]
            bh = MidpointBowHandle(
                segment_index=seg_idx,
                point_a=a,
                point_b=b,
                bow_offset_mm=self._bow_offsets[seg_idx],
                on_bow_changed=self._bow_handle_moved,
                on_released=self._handle_released,
                parent=self,
            )
            self._bow_handles.append(bh)

        self._rebuild_tangents()

    def _rebuild_tangents(self) -> None:
        scene = self.scene()
        for line in self._tangent_lines:
            if scene is not None:
                scene.removeItem(line)
        self._tangent_lines.clear()

        n = len(self._nodes)
        if not self._smooth or n < 3:
            return

        tan_pen = QPen(QColor(COLOR_TANGENT_LINE), 1.0, Qt.PenStyle.DotLine)
        tan_pen.setCosmetic(True)

        for i in range(n):
            if not self._closed and (i == 0 or i == n - 1):
                continue
            p_prev = self._nodes[(i - 1) % n]
            p_curr = self._nodes[i]
            p_next = self._nodes[(i + 1) % n]
            tx = (p_next[0] - p_prev[0]) * 0.12
            ty = (p_next[1] - p_prev[1]) * 0.12
            line = QGraphicsLineItem(
                p_curr[0] - tx,
                p_curr[1] - ty,
                p_curr[0] + tx,
                p_curr[1] + ty,
                self,
            )
            line.setPen(tan_pen)
            line.setZValue(Z_LAYER_SKETCH + 0.1)
            self._tangent_lines.append(line)

    def _rebuild_path(self) -> None:
        pts = self.get_evaluated_curve(samples_per_segment=10)
        path = QPainterPath()
        warn_path = QPainterPath()
        violation = False

        if len(pts) >= 2:
            path.moveTo(pts[0][0], pts[0][1])
            for x, y in pts[1:]:
                path.lineTo(x, y)
            if self._closed:
                path.closeSubpath()

            if self._space_checker is not None:
                ring = [*pts, pts[0]] if self._closed else pts
                for i in range(len(ring) - 1):
                    p0 = ring[i]
                    p1 = ring[i + 1]
                    if not (
                        self._space_checker(p0[0], p0[1]) and self._space_checker(p1[0], p1[1])
                    ):
                        violation = True
                        warn_path.moveTo(p0[0], p0[1])
                        warn_path.lineTo(p1[0], p1[1])

        self._has_boundary_violation = violation
        self.setPath(path)
        self._warning_path_item.setPath(warn_path)


class FittedTrackOverlayGroup(QGraphicsItemGroup):
    """Layer 3: Fitted discrete catalog track pieces (ghost or full CAD mode) + overpass badges."""

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.setZValue(Z_LAYER_TRACK)
        self._ghost_mode: bool = False
        self._pieces: list[FittedPiece] = []
        self._overpasses: list[OverpassInfo] = []
        self._has_gap_bridge: bool = False
        self._child_items: list[QGraphicsItem] = []

    @property
    def ghost_mode(self) -> bool:
        """Return True when rendered as semi-transparent ghost CAD."""
        return self._ghost_mode

    @property
    def pieces(self) -> list[FittedPiece]:
        """Return the currently rendered fitted pieces."""
        return list(self._pieces)

    @property
    def overpasses(self) -> list[OverpassInfo]:
        """Return the currently rendered overpass crossover annotations."""
        return list(self._overpasses)

    @property
    def has_gap_bridge(self) -> bool:
        """Return True when an unclosed dashed amber gap bridging vector is rendered."""
        return self._has_gap_bridge

    def set_ghost_mode(self, ghost: bool) -> None:
        """Switch between semi-transparent ghost mode and full opaque CAD rendering."""
        self._ghost_mode = bool(ghost)
        self.setOpacity(0.65 if self._ghost_mode else 1.0)

    def clear_pieces(self) -> None:
        """Remove all Layer 3 piece graphics without touching other layers."""
        for item in self._child_items:
            self.removeFromGroup(item)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._child_items.clear()
        self._pieces.clear()
        self._overpasses.clear()
        self._has_gap_bridge = False

    def set_fitted_pieces(
        self,
        pieces: Sequence[FittedPiece],
        ghost_mode: bool | None = None,
        overpasses: Sequence[OverpassInfo] | None = None,
        is_closed: bool = True,
        open_gap_endpoints: tuple[tuple[float, float], tuple[float, float]] | None = None,
    ) -> None:
        """Replace Layer 3 items with rendered graphics for ``pieces`` and ``overpasses``."""
        self.clear_pieces()
        if ghost_mode is not None:
            self._ghost_mode = bool(ghost_mode)
        self.setOpacity(0.65 if self._ghost_mode else 1.0)
        self._pieces = list(pieces)
        self._overpasses = list(overpasses) if overpasses is not None else []

        overpass_piece_indices: set[int] = set()
        for ov in self._overpasses:
            overpass_piece_indices.add(ov.piece_indices[0])
            overpass_piece_indices.add(ov.piece_indices[1])

        road_fill = QColor(COLOR_TRACK_ROADBED)
        road_border = QPen(QColor(COLOR_TRACK_BORDER), 2.0)
        road_border.setCosmetic(True)

        overpass_fill = QColor(COLOR_TRACK_OVERPASS_FILL)
        overpass_border = QPen(QColor(COLOR_TRACK_OVERPASS_BORDER), 2.5)
        overpass_border.setCosmetic(True)

        slot_pen = QPen(QColor(COLOR_TRACK_RAIL), 1.5, Qt.PenStyle.DashLine)
        slot_pen.setCosmetic(True)

        for idx, piece in enumerate(self._pieces):
            is_overpass = idx in overpass_piece_indices
            part_def = piece.part_def
            surface = part_def.get("surface", {}) if isinstance(part_def, dict) else {}
            raw_poly = surface.get("boundary_polygon", []) if isinstance(surface, dict) else []

            if isinstance(raw_poly, list) and len(raw_poly) >= 3:
                world_pts = [
                    QPointF(
                        *transform_local_point(
                            float(pt.get("x", 0.0)),
                            float(pt.get("y", 0.0)),
                            piece.position[0],
                            piece.position[1],
                            piece.rotation_deg,
                            piece.is_flipped,
                        )
                    )
                    for pt in raw_poly
                    if isinstance(pt, dict)
                ]
                poly_item = QGraphicsPolygonItem(QPolygonF(world_pts))
                poly_item.setBrush(QBrush(overpass_fill if is_overpass else road_fill))
                poly_item.setPen(overpass_border if is_overpass else road_border)
                poly_item.setZValue(Z_LAYER_TRACK + (0.05 if is_overpass else 0.0))
                self.addToGroup(poly_item)
                self._child_items.append(poly_item)

            # Render Layer 3 slot centerlines
            raw_slots = part_def.get("slots", []) if isinstance(part_def, dict) else []
            if isinstance(raw_slots, list):
                slot_path = QPainterPath()
                for slot in raw_slots:
                    geom = slot.get("geometry") if isinstance(slot, dict) else None
                    if not isinstance(geom, dict):
                        continue
                    gtype = geom.get("type")
                    if gtype == "line":
                        p0 = geom.get("p0", {})
                        p1 = geom.get("p1", {})
                        w0 = transform_local_point(
                            float(p0.get("x", 0.0)),
                            float(p0.get("y", 0.0)),
                            piece.position[0],
                            piece.position[1],
                            piece.rotation_deg,
                            piece.is_flipped,
                        )
                        w1 = transform_local_point(
                            float(p1.get("x", 0.0)),
                            float(p1.get("y", 0.0)),
                            piece.position[0],
                            piece.position[1],
                            piece.rotation_deg,
                            piece.is_flipped,
                        )
                        slot_path.moveTo(w0[0], w0[1])
                        slot_path.lineTo(w1[0], w1[1])
                    elif gtype == "arc":
                        center = geom.get("center", {})
                        cx = float(center.get("x", 0.0))
                        cy = float(center.get("y", 0.0))
                        rad = float(geom.get("radius", 0.0))
                        start_deg = float(geom.get("start_angle_deg", 0.0))
                        sweep_deg = float(geom.get("sweep_angle_deg", 0.0))
                        steps = max(8, int(abs(sweep_deg) / 4.0))
                        for k in range(steps + 1):
                            ang = math.radians(start_deg + sweep_deg * (k / steps))
                            lx = cx + rad * math.cos(ang)
                            ly = cy + rad * math.sin(ang)
                            wx, wy = transform_local_point(
                                lx,
                                ly,
                                piece.position[0],
                                piece.position[1],
                                piece.rotation_deg,
                                piece.is_flipped,
                            )
                            if k == 0:
                                slot_path.moveTo(wx, wy)
                            else:
                                slot_path.lineTo(wx, wy)

                if not slot_path.isEmpty():
                    slot_item = QGraphicsPathItem(slot_path)
                    slot_item.setPen(slot_pen)
                    slot_item.setZValue(Z_LAYER_TRACK + 0.1)
                    self.addToGroup(slot_item)
                    self._child_items.append(slot_item)

        # Render on-canvas overpass callout badges: [ Overpass: {angle}° ]
        badge_bg = QColor("#111827")
        badge_bg.setAlpha(230)
        badge_pen = QPen(QColor(COLOR_TRACK_OVERPASS_BORDER), 1.5)
        badge_pen.setCosmetic(True)
        badge_font = QFont("monospace", 9)
        badge_font.setBold(True)

        for ov in self._overpasses:
            label_text = f"[ Overpass: {round(ov.angle_deg)}° ]"
            text_item = QGraphicsSimpleTextItem(label_text)
            text_item.setFont(badge_font)
            text_item.setBrush(QBrush(QColor("#FBBF24")))
            text_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            text_rect = text_item.boundingRect()
            pad_x, pad_y = 6.0, 3.0
            bg_rect = QGraphicsRectItem(
                -pad_x,
                -pad_y,
                text_rect.width() + 2.0 * pad_x,
                text_rect.height() + 2.0 * pad_y,
            )
            bg_rect.setBrush(QBrush(badge_bg))
            bg_rect.setPen(badge_pen)
            bg_rect.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            bg_rect.setPos(ov.position[0], ov.position[1])
            bg_rect.setZValue(Z_LAYER_TRACK + 0.5)
            text_item.setPos(ov.position[0], ov.position[1])
            text_item.setZValue(Z_LAYER_TRACK + 0.6)
            self.addToGroup(bg_rect)
            self.addToGroup(text_item)
            self._child_items.append(bg_rect)
            self._child_items.append(text_item)

        # Render subtle dashed amber bridging vector when circuit did not close within tolerance
        if not is_closed and open_gap_endpoints is not None:
            p_exit, p_entry = open_gap_endpoints
            bridge_pen = QPen(
                QColor(COLOR_TRACK_OVERPASS_BORDER),
                3.0,
                Qt.PenStyle.DashLine,
                Qt.PenCapStyle.RoundCap,
            )
            bridge_pen.setCosmetic(True)
            bridge_line = QGraphicsLineItem(p_exit[0], p_exit[1], p_entry[0], p_entry[1])
            bridge_line.setPen(bridge_pen)
            bridge_line.setZValue(Z_LAYER_TRACK + 0.4)
            self.addToGroup(bridge_line)
            self._child_items.append(bridge_line)
            self._has_gap_bridge = True


class _SketchSnapshotCommand(QUndoCommand):
    """Reversible undo/redo snapshot of sketch nodes and closed state."""

    def __init__(
        self,
        sketch_layer: VectorSketchItem,
        before_nodes: list[tuple[float, float]],
        before_closed: bool,
        after_nodes: list[tuple[float, float]],
        after_closed: bool,
        smooth: bool = True,
        description: str = "Edit Sketch",
    ) -> None:
        super().__init__(description)
        self._sketch_layer = sketch_layer
        self._before_nodes = list(before_nodes)
        self._before_closed = before_closed
        self._after_nodes = list(after_nodes)
        self._after_closed = after_closed
        self._smooth = smooth
        self._first_redo = True

    def undo(self) -> None:
        self._sketch_layer.set_nodes(
            self._before_nodes,
            closed=self._before_closed,
            smooth=self._smooth,
        )

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        self._sketch_layer.set_nodes(
            self._after_nodes,
            closed=self._after_closed,
            smooth=self._smooth,
        )


class SketcherCanvas(QGraphicsView):
    """Multi-layer interactive drafting canvas hosting Space, Backdrop, Sketch, and Track layers."""

    sketch_modified = Signal()
    node_released = Signal()
    calibration_points_ready = Signal(tuple, tuple)
    space_violation_changed = Signal(bool)
    tool_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(-5000.0, -5000.0, 10000.0, 10000.0)
        self.setScene(self._scene)

        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor(COLOR_CANVAS_BG)))

        # Construct the 4 explicit Z-layers
        self.space_layer = SpaceUnderlayItem()
        self.backdrop_layer = BackdropImageItem()
        self.sketch_layer = VectorSketchItem(
            on_changed=self._on_sketch_changed,
            on_node_released=self._on_node_released,
            space_checker=self.space_layer.contains_point,
        )
        self.track_layer = FittedTrackOverlayGroup()

        self._scene.addItem(self.space_layer)
        self._scene.addItem(self.backdrop_layer)
        self._scene.addItem(self.sketch_layer)
        self._scene.addItem(self.track_layer)

        # Glowing endpoint snap indicator ring
        self._snap_indicator = QGraphicsEllipseItem(-14.0, -14.0, 28.0, 28.0)
        snap_pen = QPen(QColor("#FACC15"), 2.5)
        snap_pen.setCosmetic(True)
        self._snap_indicator.setPen(snap_pen)
        snap_brush = QColor("#FACC15")
        snap_brush.setAlpha(64)
        self._snap_indicator.setBrush(QBrush(snap_brush))
        self._snap_indicator.setZValue(Z_LAYER_SKETCH + 0.4)
        self._snap_indicator.setVisible(False)
        self._scene.addItem(self._snap_indicator)

        # Live rubberband guide line for click-to-point drafting
        self._rubberband_line = QGraphicsLineItem()
        rb_pen = QPen(QColor(COLOR_SKETCH_STROKE), 2.0, Qt.PenStyle.DashLine)
        rb_pen.setCosmetic(True)
        self._rubberband_line.setPen(rb_pen)
        self._rubberband_line.setZValue(Z_LAYER_SKETCH + 0.35)
        self._rubberband_line.setVisible(False)
        self._scene.addItem(self._rubberband_line)

        self.setMouseTracking(True)
        self._active_tool: str = TOOL_PEN
        self._eraser_radius_mm: float = 80.0
        self._drawing_active: bool = False
        self._draw_from_start: bool = False
        self._freehand_active: bool = False
        self._freehand_raw: list[tuple[float, float]] = []
        self._freehand_before: tuple[list[tuple[float, float]], bool] = ([], False)
        self._extending_from_start: bool = False
        self._extending_existing: bool = False
        self._calibration_points: list[tuple[float, float]] = []
        self._panning: bool = False
        self._pan_start: QPointF = QPointF()
        self.undo_stack = QUndoStack(self)
        self.track_layer.setOpacity(0.85)

        # Fit reasonable initial view (approx 3.0m x 1.5m)
        self.fitInView(QRectF(-200.0, -200.0, 3400.0, 1900.0), Qt.AspectRatioMode.KeepAspectRatio)

    @property
    def active_tool(self) -> str:
        """Return the currently active drafting tool name."""
        return self._active_tool

    @property
    def eraser_radius_mm(self) -> float:
        """Return the active eraser radius in millimeters."""
        return self._eraser_radius_mm

    def set_eraser_radius(self, radius_mm: float) -> None:
        """Update the eraser hit radius in millimeters."""
        self._eraser_radius_mm = max(15.0, float(radius_mm))

    def set_active_tool(self, tool: str) -> None:
        """Switch active drafting tool (pen, eraser, pan, freehand, spline, polyline, calibrate)."""
        prev = self._active_tool
        self._active_tool = tool
        self._calibration_points.clear()
        self._snap_indicator.setVisible(False)
        if tool != TOOL_PEN:
            self._drawing_active = False
            self._rubberband_line.setVisible(False)
        if tool in {
            TOOL_CALIBRATE,
            TOOL_PEN,
            TOOL_ERASER,
            TOOL_FREEHAND,
            TOOL_SPLINE,
            TOOL_POLYLINE,
        }:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif tool == TOOL_PAN:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        if prev != tool:
            self.tool_changed.emit(tool)

    def set_track_opacity(self, opacity: float) -> None:
        """Adjust opacity (``0.0..1.0``) of all Layer 3 placed modular track pieces."""
        clamped = max(0.0, min(1.0, float(opacity)))
        self.track_layer.setOpacity(clamped)

    def clear_fitted_track(self) -> None:
        """Purge only Z-Layer 3 fitted track pieces without altering sketch or space layers."""
        self.track_layer.clear_pieces()

    def clear_drawn_lines(self) -> None:
        """Purge only Z-Layer 2 hand-drawn strokes without altering track, space, or backdrop."""
        self._drawing_active = False
        self._rubberband_line.setVisible(False)
        self.sketch_layer.clear_sketch()

    def find_snap_endpoint(
        self,
        scene_pos: tuple[float, float],
        threshold_px: float = ENDPOINT_SNAP_THRESHOLD_PX,
    ) -> tuple[int, tuple[float, float]] | None:
        """Return ``(node_idx, (x, y))`` if ``scene_pos`` is within ``threshold_px`` of an end."""
        nodes = self.sketch_layer.nodes
        if not nodes or self.sketch_layer.is_closed:
            return None
        candidate_indices = [0] if len(nodes) == 1 else [0, len(nodes) - 1]
        cursor_vp = self.mapFromScene(QPointF(scene_pos[0], scene_pos[1]))
        best: tuple[int, tuple[float, float]] | None = None
        best_dist = float(threshold_px) + 1e-6
        for idx in candidate_indices:
            nx, ny = nodes[idx]
            node_vp = self.mapFromScene(QPointF(nx, ny))
            px_dist = math.hypot(cursor_vp.x() - node_vp.x(), cursor_vp.y() - node_vp.y())
            if px_dist <= best_dist:
                best_dist = px_dist
                best = (idx, (nx, ny))
        return best

    @staticmethod
    def _point_to_segment_distance(
        px: float,
        py: float,
        ax: float,
        ay: float,
        bx: float,
        by: float,
    ) -> float:
        """Return Euclidean distance from ``(px, py)`` to closed segment ``(a, b)``."""
        dx, dy = bx - ax, by - ay
        len_sq = dx * dx + dy * dy
        if len_sq <= 1e-9:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))

    def erase_at(self, x: float, y: float) -> bool:
        """Erase a vertex handle or cut/trim a stroke segment intersecting ``(x, y)``."""
        if self.erase_nodes_near(x, y) > 0:
            return True

        before = self.sketch_layer.nodes
        n = len(before)
        if n < 2:
            return False
        before_closed = self.sketch_layer.is_closed
        edge_count = n if before_closed else n - 1
        hit_edge: int | None = None
        best_dist = self._eraser_radius_mm
        for i in range(edge_count):
            ax, ay = before[i]
            bx, by = before[(i + 1) % n]
            d = self._point_to_segment_distance(x, y, ax, ay, bx, by)
            if d <= best_dist:
                best_dist = d
                hit_edge = i

        if hit_edge is None:
            return False

        if before_closed:
            # Cutting an edge of a closed loop opens the loop cleanly along that edge
            rotated = before[hit_edge + 1 :] + before[: hit_edge + 1]
            self.sketch_layer.set_nodes(rotated, closed=False, smooth=True)
            self.undo_stack.push(
                _SketchSnapshotCommand(
                    self.sketch_layer,
                    before,
                    before_closed,
                    rotated,
                    False,
                    description="Cut Closed Loop Segment",
                )
            )
            return True

        # Open stroke: trim the shorter side at the cut segment
        left_part = before[: hit_edge + 1]
        right_part = before[hit_edge + 1 :]
        remaining = left_part if len(left_part) >= len(right_part) else right_part
        if len(remaining) < 2:
            remaining = []
        self.sketch_layer.set_nodes(remaining, closed=False, smooth=True)
        self.undo_stack.push(
            _SketchSnapshotCommand(
                self.sketch_layer,
                before,
                before_closed,
                remaining,
                False,
                description="Trim Stroke Segment",
            )
        )
        return True

    def set_rectangular_boundary(self, width_mm: float, height_mm: float) -> None:
        """Set a rectangular Space boundary preset on Layer 0 and refresh violation checks."""
        self.space_layer.set_rectangular_boundary(width_mm, height_mm)
        violation = self.sketch_layer.refresh_boundary_check()
        self.space_violation_changed.emit(violation)

    def add_obstacle(
        self,
        cx: float | None = None,
        cy: float | None = None,
        width_mm: float = 250.0,
        height_mm: float = 250.0,
    ) -> None:
        """Add a rectangular keep-out obstacle inside the current table boundary."""
        if cx is None or cy is None:
            rect = self.space_layer.boundingRect()
            center = (
                rect.center() if rect.isValid() and not rect.isEmpty() else QPointF(1500.0, 750.0)
            )
            cx = float(center.x())
            cy = float(center.y())
        self.space_layer.add_obstacle_rect(cx, cy, width_mm=width_mm, height_mm=height_mm)
        violation = self.sketch_layer.refresh_boundary_check()
        self.space_violation_changed.emit(violation)

    def erase_nodes_near(self, x: float, y: float) -> int:
        """Erase any sketch anchor nodes within ``eraser_radius_mm`` of ``(x, y)``."""
        before = self.sketch_layer.nodes
        if not before:
            return 0
        before_closed = self.sketch_layer.is_closed
        remaining = [
            pt for pt in before if math.hypot(pt[0] - x, pt[1] - y) > self._eraser_radius_mm
        ]
        removed = len(before) - len(remaining)
        if removed > 0:
            after_closed = before_closed and len(remaining) >= 3
            self.sketch_layer.set_nodes(remaining, closed=after_closed, smooth=True)
            self.undo_stack.push(
                _SketchSnapshotCommand(
                    self.sketch_layer,
                    before,
                    before_closed,
                    remaining,
                    after_closed,
                    description="Erase Stroke",
                )
            )
        return removed

    def set_space_underlay(self, path: Path | None) -> bool:
        """Load a Space boundary underlay into Layer 0 and refresh violation checks."""
        ok = self.space_layer.load_from_path(path)
        violation = self.sketch_layer.refresh_boundary_check()
        self.space_violation_changed.emit(violation)
        return ok

    def set_backdrop_image(self, path: Path | str, mm_per_pixel: float = 2.0) -> bool:
        """Load a persistent reference image into Layer 1."""
        return self.backdrop_layer.load_image(path, mm_per_pixel=mm_per_pixel)

    def set_backdrop_opacity(self, percent: int) -> None:
        """Adjust reference image opacity (0..100%)."""
        self.backdrop_layer.set_opacity_percent(percent)

    def set_onion_skin(self, enabled: bool) -> None:
        """Toggle reference image Z-ordering between Z=1 (Behind) and Z=4 (Onion-Skin Overlay)."""
        self.backdrop_layer.set_onion_skin(enabled)

    def set_fitted_pieces(
        self,
        pieces: Sequence[FittedPiece],
        ghost_mode: bool | None = None,
        overpasses: Sequence[OverpassInfo] | None = None,
        is_closed: bool = True,
        open_gap_endpoints: tuple[tuple[float, float], tuple[float, float]] | None = None,
    ) -> None:
        """Replace Layer 3 fitted track pieces without altering Layers 0, 1, or 2."""
        self.track_layer.set_fitted_pieces(
            pieces,
            ghost_mode=ghost_mode,
            overpasses=overpasses,
            is_closed=is_closed,
            open_gap_endpoints=open_gap_endpoints,
        )

    def clear_sketch(self) -> None:
        """Clear Layer 2 sketch nodes and Layer 3 fitted pieces (preserves Layers 0 and 1)."""
        self.sketch_layer.clear_sketch()
        self.track_layer.clear_pieces()

    def center_on_origin(self) -> None:
        """Translate the viewport to center on scene origin ``(0, 0)``."""
        self.centerOn(0.0, 0.0)

    def zoom_to_fit(self, margin_px: float = 40.0) -> None:
        """Fit space boundary, drawn strokes, and fitted track into viewport with margin."""
        rect = QRectF()
        for layer in (self.space_layer, self.sketch_layer, self.track_layer):
            br = layer.sceneBoundingRect()
            if br.isValid() and not br.isEmpty():
                rect = br if rect.isEmpty() else rect.united(br)
        if rect.isEmpty() and not self.backdrop_layer.pixmap().isNull():
            rect = self.backdrop_layer.sceneBoundingRect()
        if rect.isEmpty():
            rect = self._scene.itemsBoundingRect()
        if rect.isValid() and not rect.isEmpty():
            # Convert pixel margin into approximate scene-space padding
            vp_w = max(1, self.viewport().width())
            vp_h = max(1, self.viewport().height())
            pad_x = max(80.0, rect.width() * (margin_px / vp_w))
            pad_y = max(80.0, rect.height() * (margin_px / vp_h))
            rect.adjust(-pad_x, -pad_y, pad_x, pad_y)
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def center_and_fit_workspace(self) -> None:
        """Center the combined workspace (space + strokes) and trigger Zoom to Fit."""
        self.zoom_to_fit(margin_px=40.0)

    def _on_sketch_changed(self) -> None:
        self.sketch_modified.emit()
        self.space_violation_changed.emit(self.sketch_layer.has_boundary_violation)

    def _on_node_released(self) -> None:
        self.node_released.emit()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        grid_step = 100.0
        left = math.floor(rect.left() / grid_step) * grid_step
        top = math.floor(rect.top() / grid_step) * grid_step

        pen = QPen(QColor(COLOR_GRID_LINE), 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)

        x = left
        while x <= rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += grid_step
        y = top
        while y <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += grid_step

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        self.scale(factor, factor)
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # Right-click exits Draw mode cleanly to Pointer / Select mode (V)
        if event.button() == Qt.MouseButton.RightButton and self._active_tool == TOOL_PEN:
            self._drawing_active = False
            self._rubberband_line.setVisible(False)
            self.set_active_tool(TOOL_PAN)
            event.accept()
            return

        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._active_tool == TOOL_PAN
        ):
            # Allow direct manipulation of handles in Pointer / Pan mode
            hit_item = self.itemAt(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton and isinstance(
                hit_item, (SketchNodeHandle, MidpointBowHandle)
            ):
                super().mousePressEvent(event)
                return
            self._panning = True
            self._pan_start = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        scene_pos = self.mapToScene(event.position().toPoint())

        if event.button() == Qt.MouseButton.LeftButton and self._active_tool == TOOL_CALIBRATE:
            self._calibration_points.append((float(scene_pos.x()), float(scene_pos.y())))
            if len(self._calibration_points) >= 2:
                p1, p2 = self._calibration_points[0], self._calibration_points[1]
                self._calibration_points.clear()
                self.calibration_points_ready.emit(p1, p2)
            event.accept()
            return

        # Let midpoint bow handles capture left-clicks for direct arc dragging
        hit_item = self.itemAt(event.position().toPoint())
        if isinstance(hit_item, MidpointBowHandle) and self._active_tool != TOOL_ERASER:
            super().mousePressEvent(event)
            return

        # Fluid freehand drawing in Draw Mode (TOOL_PEN): press+drag captures continuous stroke;
        # single click without drag places/closes precision anchor points cleanly.
        if event.button() == Qt.MouseButton.LeftButton and self._active_tool == TOOL_PEN:
            px, py = float(scene_pos.x()), float(scene_pos.y())
            self._freehand_active = True
            self._extending_existing = False
            self._extending_from_start = False
            self._freehand_before = (self.sketch_layer.nodes, self.sketch_layer.is_closed)
            self._freehand_raw = [(px, py)]
            event.accept()
            return

        # Let existing anchor handles capture left-clicks for direct manipulation
        if isinstance(hit_item, SketchNodeHandle) and self._active_tool != TOOL_ERASER:
            super().mousePressEvent(event)
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._active_tool == TOOL_ERASER:
                self.erase_at(float(scene_pos.x()), float(scene_pos.y()))
                event.accept()
                return

            if self._active_tool == TOOL_FREEHAND:
                self._freehand_active = True
                self._extending_existing = False
                self._extending_from_start = False
                self._freehand_before = (self.sketch_layer.nodes, self.sketch_layer.is_closed)
                self._freehand_raw = [(float(scene_pos.x()), float(scene_pos.y()))]
                event.accept()
                return

            if self._active_tool in {TOOL_SPLINE, TOOL_POLYLINE}:
                smooth = self._active_tool == TOOL_SPLINE
                before_nodes = self.sketch_layer.nodes
                before_closed = self.sketch_layer.is_closed
                nodes = list(before_nodes)
                nodes.append((float(scene_pos.x()), float(scene_pos.y())))
                after_closed = len(nodes) >= 3
                self.sketch_layer.set_nodes(nodes, closed=after_closed, smooth=smooth)
                self.undo_stack.push(
                    _SketchSnapshotCommand(
                        self.sketch_layer,
                        before_nodes,
                        before_closed,
                        nodes,
                        after_closed,
                        smooth=smooth,
                        description="Add Sketch Node",
                    )
                )
                self.node_released.emit()
                event.accept()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - delta.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - delta.y()))
            event.accept()
            return

        if self._freehand_active and self._active_tool in {TOOL_FREEHAND, TOOL_PEN}:
            scene_pos = self.mapToScene(event.position().toPoint())
            pt = (float(scene_pos.x()), float(scene_pos.y()))
            if (
                not self._freehand_raw
                or math.hypot(
                    pt[0] - self._freehand_raw[-1][0],
                    pt[1] - self._freehand_raw[-1][1],
                )
                >= 6.0
            ):
                self._freehand_raw.append(pt)
                preview_nodes = self._merge_extended_stroke(self._freehand_raw)
                self.sketch_layer.set_nodes(
                    preview_nodes,
                    closed=False,
                    smooth=False,
                    notify=False,
                )
                # Show snap-glow indicator when approaching stroke start point (<= 25 mm)
                if (
                    len(self._freehand_raw) >= 4
                    and math.hypot(
                        pt[0] - self._freehand_raw[0][0],
                        pt[1] - self._freehand_raw[0][1],
                    )
                    <= AUTO_CLOSE_SNAP_MM
                ):
                    self._snap_indicator.setPos(self._freehand_raw[0][0], self._freehand_raw[0][1])
                    self._snap_indicator.setVisible(True)
                else:
                    self._snap_indicator.setVisible(False)
            event.accept()
            return

        if self._active_tool == TOOL_PEN:
            scene_pos = self.mapToScene(event.position().toPoint())
            px, py = float(scene_pos.x()), float(scene_pos.y())
            snap = self.find_snap_endpoint((px, py))
            if snap is not None:
                _, (sx, sy) = snap
                self._snap_indicator.setPos(sx, sy)
                self._snap_indicator.setVisible(True)
                target_x, target_y = sx, sy
            else:
                self._snap_indicator.setVisible(False)
                target_x, target_y = px, py
            if self._drawing_active and self.sketch_layer.nodes:
                anchor = (
                    self.sketch_layer.nodes[0]
                    if self._draw_from_start
                    else self.sketch_layer.nodes[-1]
                )
                self._rubberband_line.setLine(anchor[0], anchor[1], target_x, target_y)
                self._rubberband_line.setVisible(True)

        if self._active_tool == TOOL_ERASER and bool(event.buttons() & Qt.MouseButton.LeftButton):
            scene_pos = self.mapToScene(event.position().toPoint())
            self.erase_at(float(scene_pos.x()), float(scene_pos.y()))
            event.accept()
            return

        super().mouseMoveEvent(event)

    def _merge_extended_stroke(
        self,
        new_pts: list[tuple[float, float]],
    ) -> list[tuple[float, float]]:
        """Merge a newly drawn extension segment onto an existing open stroke."""
        if not self._extending_existing:
            return list(new_pts)
        base = list(self._freehand_before[0])
        tail = new_pts[1:]
        if not tail:
            return base
        if self._extending_from_start:
            return list(reversed(tail)) + base
        return base + tail

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in {
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        }:
            self._panning = False
            self.set_active_tool(self._active_tool)
            event.accept()
            return

        if self._freehand_active and event.button() == Qt.MouseButton.LeftButton:
            self._freehand_active = False
            if self._extending_existing:
                merged = self._merge_extended_stroke(self._freehand_raw)
                if len(merged) >= 3:
                    end_dist = math.hypot(
                        merged[-1][0] - merged[0][0],
                        merged[-1][1] - merged[0][1],
                    )
                    is_closed = end_dist <= 150.0
                    self.sketch_layer.set_nodes(merged, closed=is_closed, smooth=True)
                    self.undo_stack.push(
                        _SketchSnapshotCommand(
                            self.sketch_layer,
                            self._freehand_before[0],
                            self._freehand_before[1],
                            merged,
                            is_closed,
                            smooth=True,
                            description="Extend Track Stroke",
                        )
                    )
                    self.node_released.emit()
                self._extending_existing = False
            elif len(self._freehand_raw) >= 3:
                # 1. Distance deduplication -> 2. RDP simplification -> 3. Catmull-Rom spline
                deduped = _deduplicate_points(self._freehand_raw, min_dist_mm=8.0)
                end_dist = math.hypot(
                    deduped[-1][0] - deduped[0][0],
                    deduped[-1][1] - deduped[0][1],
                )
                is_closed = end_dist <= AUTO_CLOSE_SNAP_MM
                if is_closed and len(deduped) > 3:
                    # Drop redundant closing tail vertex before RDP so closed spline is seamless
                    simplified = _rdp_simplify(deduped[:-1], epsilon_mm=14.0)
                else:
                    simplified = _rdp_simplify(deduped, epsilon_mm=14.0)
                if len(simplified) < 3:
                    simplified = deduped
                self.sketch_layer.set_nodes(simplified, closed=is_closed, smooth=True)
                if is_closed:
                    self._snap_indicator.setPos(simplified[0][0], simplified[0][1])
                    self._snap_indicator.setVisible(True)
                else:
                    self._snap_indicator.setVisible(False)
                self.undo_stack.push(
                    _SketchSnapshotCommand(
                        self.sketch_layer,
                        self._freehand_before[0],
                        self._freehand_before[1],
                        simplified,
                        is_closed,
                        smooth=True,
                        description="Draw Freehand Track",
                    )
                )
                self.node_released.emit()
            elif len(self._freehand_raw) == 1 and self._active_tool == TOOL_PEN:
                # Single click without drag places/closes precision anchor points cleanly
                pt = self._freehand_raw[0]
                before_nodes, before_closed = self._freehand_before
                snap = self.find_snap_endpoint(pt)
                if snap is not None and len(before_nodes) >= 3 and not before_closed:
                    self.sketch_layer.set_nodes(before_nodes, closed=True, smooth=False)
                    self._drawing_active = False
                    self._rubberband_line.setVisible(False)
                    self._snap_indicator.setVisible(False)
                    self.undo_stack.push(
                        _SketchSnapshotCommand(
                            self.sketch_layer,
                            before_nodes,
                            before_closed,
                            before_nodes,
                            True,
                            smooth=False,
                            description="Close Track Loop",
                        )
                    )
                else:
                    nodes = [pt] if before_closed or not before_nodes else [*before_nodes, pt]
                    self.sketch_layer.set_nodes(nodes, closed=False, smooth=False)
                    self._drawing_active = True
                    self.undo_stack.push(
                        _SketchSnapshotCommand(
                            self.sketch_layer,
                            before_nodes,
                            before_closed,
                            nodes,
                            False,
                            smooth=False,
                            description="Add Anchor Point",
                        )
                    )
                self.node_released.emit()
            self._freehand_raw.clear()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and len(self.sketch_layer.nodes) >= 2:
            scene_pos = self.mapToScene(event.position().toPoint())
            self.sketch_layer.insert_node_on_nearest_edge(
                float(scene_pos.x()),
                float(scene_pos.y()),
            )
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._active_tool == TOOL_PEN:
            self._drawing_active = False
            self._rubberband_line.setVisible(False)
            self.set_active_tool(TOOL_PAN)
            event.accept()
            return
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            hard_delete = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            removed = self.sketch_layer.remove_selected_nodes(hard_delete=hard_delete)
            if removed > 0:
                event.accept()
                return
        super().keyPressEvent(event)
