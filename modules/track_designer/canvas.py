"""Interactive 2D CAD layout canvas for the Track Designer module."""

from __future__ import annotations

import json
import math
from typing import Any, override

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QMenu, QWidget

from modules.parts_manager.geometry import geometry_from_dict
from modules.track_designer.engine import (
    DEFAULT_GRID_SPACING_MM,
    GhostPreview,
    TrackDesignerEngine,
)
from modules.track_designer.models import (
    OpenPortInfo,
    PlacedPiece,
    TrackHead,
    transform_local_point,
)
from slotforge.core.i18n import get_i18n
from slotforge.core.theme import ThemeManager, get_theme_manager

MIME_TYPE_SLOTFORGE_PART = "application/x-slotforge-part"

_SCENE_EXTENT = 25000.0
_MIN_ZOOM = 0.04
_MAX_ZOOM = 12.0
_PORT_CONTEXT_HIT_RADIUS_MM = 35.0
_DEFAULT_EMPTY_FIT_RECT = QRectF(-500.0, -500.0, 1000.0, 1000.0)


def _extract_boundary_points(part_def: dict[str, Any]) -> list[tuple[float, float]]:
    """Extract Layer 1 ``surface.boundary_polygon`` vertices in local mm."""
    surface = part_def.get("surface", {})
    if not isinstance(surface, dict):
        return []
    raw_poly = surface.get("boundary_polygon", [])
    if not isinstance(raw_poly, list):
        return []
    pts: list[tuple[float, float]] = []
    for vertex in raw_poly:
        if isinstance(vertex, dict) and "x" in vertex and "y" in vertex:
            pts.append((float(vertex["x"]), float(vertex["y"])))
    return pts


def _sample_slot_polylines(
    slot: dict[str, Any],
    num_samples: int = 32,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    """Sample slot centerline and left/right conductor rails in local mm."""
    geom_raw = slot.get("geometry")
    if not isinstance(geom_raw, dict):
        return [], [], []
    try:
        evaluator = geometry_from_dict(geom_raw)
    except (KeyError, TypeError, ValueError):
        return [], [], []

    profile = slot.get("profile", {})
    inset = float(profile.get("rail_inset_mm", 6.0)) if isinstance(profile, dict) else 6.0
    half_inset = 0.5 * inset

    center: list[tuple[float, float]] = []
    left_rail: list[tuple[float, float]] = []
    right_rail: list[tuple[float, float]] = []

    steps = max(2, num_samples)
    for idx in range(steps):
        t = idx / (steps - 1)
        pt = evaluator.point_at(t)
        nrm = evaluator.normal_at(t)
        center.append((pt.x, pt.y))
        left_rail.append((pt.x + nrm.dx * half_inset, pt.y + nrm.dy * half_inset))
        right_rail.append((pt.x - nrm.dx * half_inset, pt.y - nrm.dy * half_inset))
    return center, left_rail, right_rail


def _world_polygon_for_piece(piece: PlacedPiece, part_def: dict[str, Any]) -> QPolygonF:
    """Return the transformed world-space ``QPolygonF`` for ``piece``."""
    pts = _extract_boundary_points(part_def)
    if not pts:
        return QPolygonF()
    return QPolygonF([QPointF(*piece.world_point(lx, ly)) for lx, ly in pts])


def _world_polygon_for_ghost(ghost: GhostPreview) -> QPolygonF:
    """Return the transformed world-space ``QPolygonF`` for ``ghost``."""
    pts = _extract_boundary_points(ghost.part_def)
    if not pts:
        return QPolygonF()
    tx, ty = ghost.position
    return QPolygonF(
        [
            QPointF(*transform_local_point(lx, ly, tx, ty, ghost.rotation_deg, ghost.is_flipped))
            for lx, ly in pts
        ]
    )


def _decode_part_mime(raw_bytes: bytes) -> dict[str, str] | None:
    """Decode ``application/x-slotforge-part`` JSON payload."""
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    part_number = str(data.get("part_number", "")).strip()
    if not part_number:
        return None
    return {
        "part_number": part_number,
        "system_id": str(data.get("system_id", "")).strip(),
    }


class TrackCanvas(QGraphicsView):
    """Interactive 2D CAD canvas for rendering, selecting, and placing track circuits."""

    grid_toggled = Signal(bool)
    zoom_changed = Signal(float)

    def __init__(
        self,
        engine: TrackDesignerEngine,
        theme_manager: ThemeManager | None = None,
        grid_spacing_mm: float = DEFAULT_GRID_SPACING_MM,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackCanvas")
        self._engine = engine
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()

        self._scene = QGraphicsScene(
            -_SCENE_EXTENT,
            -_SCENE_EXTENT,
            _SCENE_EXTENT * 2.0,
            _SCENE_EXTENT * 2.0,
            self,
        )
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._show_grid: bool = True
        self._grid_spacing_mm: float = max(5.0, float(grid_spacing_mm))
        self._panning: bool = False
        self._space_pressed: bool = False
        self._pan_last_pos: QPointF | None = None

        # Initial scale: 0.35 px/mm so standard 345mm straights are crisp and readable
        self.scale(0.35, 0.35)
        self.centerOn(0.0, 0.0)

        self._engine.circuit_changed.connect(self._schedule_redraw)
        self._engine.track_head_changed.connect(self._schedule_redraw)
        self._engine.selection_changed.connect(self._schedule_redraw)
        self._engine.ghost_preview_changed.connect(self._schedule_redraw)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------
    # Public Configuration & Navigation API
    # ------------------------------------------------------------------
    @property
    def engine(self) -> TrackDesignerEngine:
        """Return the bound ``TrackDesignerEngine``."""
        return self._engine

    @property
    def show_grid(self) -> bool:
        """Return True when the coordinate background grid is visible."""
        return self._show_grid

    def set_show_grid(self, visible: bool) -> None:
        """Toggle visibility of the background coordinate grid."""
        flag = bool(visible)
        if flag != self._show_grid:
            self._show_grid = flag
            self.grid_toggled.emit(self._show_grid)
            self.viewport().update()

    @property
    def grid_spacing_mm(self) -> float:
        """Return the grid line spacing in millimeters."""
        return self._grid_spacing_mm

    def set_grid_spacing_mm(self, spacing_mm: float) -> None:
        """Configure the coordinate grid spacing in millimeters."""
        self._grid_spacing_mm = max(5.0, float(spacing_mm))
        self.viewport().update()

    @property
    def zoom_factor(self) -> float:
        """Return the current horizontal viewport scale factor."""
        return float(self.transform().m11())

    def center_view(self) -> None:
        """Center the viewport on the ``(0, 0)`` origin crosshair."""
        self.centerOn(0.0, 0.0)
        self.viewport().update()

    def zoom_to_fit(self) -> None:
        """Fit all placed track pieces (or default origin region) into the viewport."""
        bounds = self.compute_circuit_bounds()
        if bounds is None or bounds.isEmpty():
            target = _DEFAULT_EMPTY_FIT_RECT
        else:
            margin = max(80.0, max(bounds.width(), bounds.height()) * 0.12)
            target = bounds.adjusted(-margin, -margin, margin, margin)
        self.fitInView(target, Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom_factor)
        self.viewport().update()

    def compute_circuit_bounds(self) -> QRectF | None:
        """Return the combined world-space bounding rect of all placed pieces."""
        combined = QRectF()
        for piece in self._engine.graph.all_pieces():
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            poly = _world_polygon_for_piece(piece, part_def)
            if poly.isEmpty():
                continue
            rect = poly.boundingRect()
            combined = rect if combined.isEmpty() else combined.united(rect)
        return None if combined.isEmpty() else combined

    def hit_test_piece(self, scene_pos: QPointF) -> PlacedPiece | None:
        """Return the topmost ``PlacedPiece`` containing ``scene_pos``, or ``None``."""
        pieces = self._engine.graph.all_pieces()
        for piece in reversed(pieces):
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            poly = _world_polygon_for_piece(piece, part_def)
            if not poly.isEmpty() and poly.containsPoint(scene_pos, Qt.FillRule.OddEvenFill):
                return piece
        return None

    def _schedule_redraw(self, *_args: object) -> None:
        self.viewport().update()

    def _on_theme_changed(self, *_args: object) -> None:
        self.viewport().update()

    # ------------------------------------------------------------------
    # Painting: Background Grid, Origin Crosshair, Pieces, Ghost & Head
    # ------------------------------------------------------------------
    @override
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        tokens = self._theme_manager.get_tokens()
        bg_color = QColor(tokens.get("bg_canvas", "#0B0F19"))
        painter.fillRect(rect, bg_color)

        if self._show_grid:
            self._draw_grid(painter, rect, tokens)

        self._draw_origin_crosshair(painter, tokens)

    def _draw_grid(self, painter: QPainter, rect: QRectF, tokens: dict[str, str]) -> None:
        step = self._grid_spacing_mm
        scale = max(self.zoom_factor, 1e-4)
        # Adapt minor step if zoomed very far out so grid lines remain legible
        while step * scale < 10.0:
            step *= 2.0

        minor_color = QColor(tokens.get("border_subtle", "#374151"))
        minor_color.setAlpha(75)
        major_color = QColor(tokens.get("border_subtle", "#374151"))
        major_color.setAlpha(155)

        left = math.floor(rect.left() / step) * step
        right = math.ceil(rect.right() / step) * step
        top = math.floor(rect.top() / step) * step
        bottom = math.ceil(rect.bottom() / step) * step

        minor_pen = QPen(minor_color, 0.0)
        major_pen = QPen(major_color, 0.0)
        major_every = step * 5.0

        x = left
        while x <= right:
            is_major = abs(x % major_every) < 1e-3 or abs(major_every - (x % major_every)) < 1e-3
            painter.setPen(major_pen if is_major else minor_pen)
            painter.drawLine(QPointF(x, top), QPointF(x, bottom))
            x += step

        y = top
        while y <= bottom:
            is_major = abs(y % major_every) < 1e-3 or abs(major_every - (y % major_every)) < 1e-3
            painter.setPen(major_pen if is_major else minor_pen)
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            y += step

    def _draw_origin_crosshair(self, painter: QPainter, tokens: dict[str, str]) -> None:
        scale = max(self.zoom_factor, 1e-4)
        arm = 60.0 / scale
        accent_x = QColor("#EF4444")
        accent_y = QColor("#10B981")
        center_color = QColor(tokens.get("accent_electric", "#38BDF8"))

        painter.save()
        x_pen = QPen(accent_x, 1.5 / scale)
        painter.setPen(x_pen)
        painter.drawLine(QPointF(-arm * 0.4, 0.0), QPointF(arm, 0.0))

        y_pen = QPen(accent_y, 1.5 / scale)
        painter.setPen(y_pen)
        painter.drawLine(QPointF(0.0, -arm * 0.4), QPointF(0.0, arm))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(center_color))
        r = 3.5 / scale
        painter.drawEllipse(QPointF(0.0, 0.0), r, r)

        # Axis labels (+X, +Y) drawn in screen-constant font size
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.save()
        painter.scale(1.0 / scale, 1.0 / scale)
        painter.setPen(accent_x)
        painter.drawText(QPointF(arm * scale + 4.0, -4.0), "+X")
        painter.setPen(accent_y)
        painter.drawText(QPointF(5.0, arm * scale + 12.0), "+Y")
        painter.restore()
        painter.restore()

    @override
    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        del rect
        tokens = self._theme_manager.get_tokens()
        selected_id = self._engine.selected_piece_id

        for piece in self._engine.graph.all_pieces():
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            self._draw_placed_piece(
                painter,
                piece,
                part_def,
                is_selected=(piece.instance_id == selected_id),
                tokens=tokens,
            )

        ghost = self._engine.ghost_preview
        if ghost is not None:
            self._draw_ghost_preview(painter, ghost, tokens)

        head = self._engine.track_head
        if head is not None:
            self._draw_track_head(painter, head, tokens)

    def _draw_placed_piece(
        self,
        painter: QPainter,
        piece: PlacedPiece,
        part_def: dict[str, Any],
        *,
        is_selected: bool,
        tokens: dict[str, str],
    ) -> None:
        scale = max(self.zoom_factor, 1e-4)
        poly = _world_polygon_for_piece(piece, part_def)
        if poly.isEmpty():
            return

        painter.save()
        # Layer 1: Roadbed boundary polygon (textured dark asphalt #2B2B2B + edge border)
        asphalt_color = QColor("#2B2B2B")
        border_color = (
            QColor(tokens.get("accent_electric", "#38BDF8")) if is_selected else QColor("#4B5563")
        )
        border_width = (2.6 if is_selected else 1.2) / scale

        painter.setBrush(QBrush(asphalt_color))
        painter.setPen(QPen(border_color, border_width))
        painter.drawPolygon(poly)

        # Layer 3: Guide slot centerlines (#E5E7EB dashed) & metallic silver conductor rails
        slots = part_def.get("slots", [])
        if isinstance(slots, list):
            rail_pen = QPen(QColor("#CBD5E1"), max(1.0, 1.1 / scale))
            center_pen = QPen(QColor("#E5E7EB"), max(1.2, 1.4 / scale), Qt.PenStyle.DashLine)
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                center_pts, left_pts, right_pts = _sample_slot_polylines(slot, num_samples=28)
                for rail_pts in (left_pts, right_pts):
                    if len(rail_pts) >= 2:
                        path = QPainterPath()
                        first = piece.world_point(*rail_pts[0])
                        path.moveTo(first[0], first[1])
                        for lx, ly in rail_pts[1:]:
                            wx, wy = piece.world_point(lx, ly)
                            path.lineTo(wx, wy)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.setPen(rail_pen)
                        painter.drawPath(path)

                if len(center_pts) >= 2:
                    cpath = QPainterPath()
                    first = piece.world_point(*center_pts[0])
                    cpath.moveTo(first[0], first[1])
                    for lx, ly in center_pts[1:]:
                        wx, wy = piece.world_point(lx, ly)
                        cpath.lineTo(wx, wy)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(center_pen)
                    painter.drawPath(cpath)

        # Layer 2: Open connection ports with outward normal vector & terminal pin markers
        open_ports = self._engine.graph.get_open_ports(piece.instance_id, part_def)
        open_port_ids = {p.port_id for p in open_ports}
        raw_ports = part_def.get("ports", [])
        if isinstance(raw_ports, list):
            port_color = QColor("#F59E0B")
            normal_pen = QPen(port_color, max(1.2, 1.5 / scale))
            pin_radius = max(2.0, 3.0 / scale)
            normal_len = max(14.0, 18.0 / scale)

            for port in raw_ports:
                if not isinstance(port, dict):
                    continue
                port_id = str(port.get("port_id", ""))
                if port_id not in open_port_ids:
                    continue
                pos = port.get("position", {})
                nrm = port.get("normal", {})
                if isinstance(pos, dict) and isinstance(nrm, dict):
                    wx, wy = piece.world_point(float(pos.get("x", 0.0)), float(pos.get("y", 0.0)))
                    wnx, wny = piece.world_normal(
                        float(nrm.get("dx", 0.0)), float(nrm.get("dy", -1.0))
                    )
                    painter.setPen(normal_pen)
                    painter.drawLine(
                        QPointF(wx, wy),
                        QPointF(wx + wnx * normal_len, wy + wny * normal_len),
                    )
                    painter.setBrush(QBrush(port_color))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(QPointF(wx, wy), pin_radius, pin_radius)

                terminals = port.get("terminals", [])
                if isinstance(terminals, list):
                    painter.setBrush(QBrush(QColor("#38BDF8")))
                    painter.setPen(Qt.PenStyle.NoPen)
                    for term in terminals:
                        if isinstance(term, dict) and isinstance(term.get("position"), dict):
                            tpos = term["position"]
                            tx, ty = piece.world_point(
                                float(tpos.get("x", 0.0)), float(tpos.get("y", 0.0))
                            )
                            painter.drawEllipse(
                                QPointF(tx, ty), pin_radius * 0.75, pin_radius * 0.75
                            )

        painter.restore()

    def _draw_ghost_preview(
        self,
        painter: QPainter,
        ghost: GhostPreview,
        tokens: dict[str, str],
    ) -> None:
        poly = _world_polygon_for_ghost(ghost)
        if poly.isEmpty():
            return
        scale = max(self.zoom_factor, 1e-4)
        accent = QColor(tokens.get("accent_electric", "#38BDF8"))
        fill_color = QColor(accent)
        fill_color.setAlpha(45)

        painter.save()
        painter.setBrush(QBrush(fill_color))
        painter.setPen(QPen(accent, 2.0 / scale, Qt.PenStyle.DashLine))
        painter.drawPolygon(poly)
        painter.restore()

    def _draw_track_head(
        self,
        painter: QPainter,
        head: TrackHead,
        tokens: dict[str, str],
    ) -> None:
        scale = max(self.zoom_factor, 1e-4)
        px, py = head.world_pos
        nx, ny = head.world_normal
        # Perpendicular unit vector
        tx, ty = -ny, nx

        arrow_len = max(24.0, 26.0 / scale)
        arrow_half_w = max(12.0, 13.0 / scale)
        tip = QPointF(px + nx * arrow_len, py + ny * arrow_len)
        left_wing = QPointF(px + tx * arrow_half_w, py + ty * arrow_half_w)
        right_wing = QPointF(px - tx * arrow_half_w, py - ty * arrow_half_w)
        notch = QPointF(px + nx * (arrow_len * 0.25), py + ny * (arrow_len * 0.25))

        chevron = QPolygonF([tip, left_wing, notch, right_wing])
        accent = QColor(tokens.get("accent_electric", "#38BDF8"))

        painter.save()
        painter.setBrush(QBrush(accent))
        painter.setPen(QPen(QColor("#FFFFFF"), 1.6 / scale))
        painter.drawPolygon(chevron)
        painter.restore()

    # ------------------------------------------------------------------
    # Mouse, Wheel, Keyboard & Context Menu Interaction
    # ------------------------------------------------------------------
    @override
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        new_zoom = self.zoom_factor * factor
        if _MIN_ZOOM <= new_zoom <= _MAX_ZOOM:
            self.scale(factor, factor)
            self.zoom_changed.emit(self.zoom_factor)
        event.accept()

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_pressed
        ):
            self._panning = True
            self._pan_last_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        scene_pos = self.mapToScene(event.position().toPoint())

        if event.button() == Qt.MouseButton.LeftButton:
            hit = self.hit_test_piece(scene_pos)
            if hit is not None:
                self._engine.select_piece(hit.instance_id, (scene_pos.x(), scene_pos.y()))
            else:
                self._engine.select_piece(None)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton:
            near_port = self._engine.find_nearest_open_port(
                scene_pos.x(),
                scene_pos.y(),
                max_distance_mm=_PORT_CONTEXT_HIT_RADIUS_MM,
            )
            if near_port is not None:
                self._show_port_context_menu(event, near_port)
                event.accept()
                return

        super().mousePressEvent(event)

    def _show_port_context_menu(self, event: QMouseEvent, port: OpenPortInfo) -> None:
        i18n = get_i18n()
        menu = QMenu(self)
        label = i18n.tr("track_designer.context.set_track_head", default="Set as Track Head")
        action = menu.addAction(label)
        action.triggered.connect(
            lambda: self._engine.set_track_head(port.instance_id, port.port_id)
        )
        menu.exec(event.globalPosition().toPoint())

    @override
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning and self._pan_last_pos is not None:
            delta = event.position() - self._pan_last_pos
            self._pan_last_pos = event.position()
            h_bar = self.horizontalScrollBar()
            v_bar = self.verticalScrollBar()
            h_bar.setValue(int(h_bar.value() - delta.x()))
            v_bar.setValue(int(v_bar.value() - delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        ):
            self._panning = False
            self._pan_last_pos = None
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if self._space_pressed else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if key == Qt.Key.Key_F:
            self._engine.flip_active()
            event.accept()
            return
        if key == Qt.Key.Key_H:
            self._engine.toggle_track_head()
            event.accept()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._engine.delete_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    @override
    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = False
            if not self._panning:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    # ------------------------------------------------------------------
    # Drag-and-Drop from Parts Palette
    # ------------------------------------------------------------------
    @override
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(MIME_TYPE_SLOTFORGE_PART):
            event.acceptProposedAction()
            return
        event.ignore()

    @override
    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if not event.mimeData().hasFormat(MIME_TYPE_SLOTFORGE_PART):
            event.ignore()
            return
        payload = _decode_part_mime(bytes(event.mimeData().data(MIME_TYPE_SLOTFORGE_PART).data()))
        if payload is not None:
            scene_pos = self.mapToScene(event.position().toPoint())
            self._engine.set_drag_ghost(payload["part_number"], scene_pos.x(), scene_pos.y())
        event.acceptProposedAction()

    @override
    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._engine.clear_ghost_candidate()
        event.accept()

    @override
    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasFormat(MIME_TYPE_SLOTFORGE_PART):
            event.ignore()
            return
        payload = _decode_part_mime(bytes(event.mimeData().data(MIME_TYPE_SLOTFORGE_PART).data()))
        self._engine.clear_ghost_candidate()
        if payload is None:
            event.ignore()
            return
        scene_pos = self.mapToScene(event.position().toPoint())
        self._engine.place_at_position(payload["part_number"], scene_pos.x(), scene_pos.y())
        event.acceptProposedAction()
