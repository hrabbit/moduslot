"""Interactive vector canvas for drawing and editing room/table boundaries."""

from __future__ import annotations

import math
from typing import override

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QUndoStack,
    QWheelEvent,
)
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QWidget

from modules.spaces.commands import (
    AddHandleCommand,
    AddSegmentCommand,
    AdjustSegmentPropertiesCommand,
    DeleteSegmentCommand,
    DissolveHandleCommand,
    HardDeleteHandleCommand,
    MoveHandleCommand,
    SplitSegmentCommand,
    WeldHandlesCommand,
)
from modules.spaces.geometry import (
    EPSILON,
    Point2D,
    distance_point_to_polyline,
    perpendicular_bow_offset,
)
from modules.spaces.models import SpaceDocument
from slotforge.core.theme import ThemeManager, get_theme_manager

TOOL_SELECT = "select"
TOOL_DRAW = "draw"

_SCENE_EXTENT = 25000.0
_HANDLE_RADIUS_PX = 9.0
_MIDPOINT_RADIUS_PX = 7.0
_HIT_TOLERANCE_PX = 14.0
_WELD_SNAP_PX = 18.0
_MIN_ZOOM = 0.04
_MAX_ZOOM = 12.0


class SpacesCanvas(QGraphicsView):
    """Interactive 2D CAD vector canvas supporting select/pan, pen drawing, arcs, and welding."""

    tool_mode_changed = Signal(str)
    segment_selected = Signal(str, str)
    handle_selected = Signal(str)
    selection_cleared = Signal()
    document_changed = Signal()

    def __init__(
        self,
        document: SpaceDocument | None = None,
        undo_stack: QUndoStack | None = None,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SpacesCanvas")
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
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._document: SpaceDocument = document if document is not None else SpaceDocument()
        self._undo_stack: QUndoStack = undo_stack if undo_stack is not None else QUndoStack(self)

        # Tool & grid configuration
        self._tool_mode: str = TOOL_SELECT
        self._show_grid: bool = True
        self._snap_to_grid: bool = True
        self._grid_spacing_mm: float = 100.0
        self._fill_color: QColor = QColor("#0284C7")
        self._stroke_color: QColor = QColor("#38BDF8")

        # Selection & interaction state
        self._selected_handle_id: str | None = None
        self._selected_segment_id: str | None = None
        self._selected_anchor_id: str | None = None
        self._draw_chain_handle_id: str | None = None
        self._hover_scene_pos: Point2D | None = None
        self._hover_handle_id: str | None = None
        self._weld_target_id: str | None = None

        self._dragging_handle_id: str | None = None
        self._drag_start_pos: Point2D | None = None
        self._dragging_bow_seg_id: str | None = None
        self._drag_start_bow: float = 0.0

        self._space_pressed: bool = False
        self._panning: bool = False
        self._pan_last_pos: QPointF | None = None

        # Initial zoom: ~0.25 px/mm so a 2m x 1.5m table fits comfortably
        self.scale(0.25, 0.25)
        self.centerOn(0.0, 0.0)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------
    # Properties & public configuration API
    # ------------------------------------------------------------------
    @property
    def document(self) -> SpaceDocument:
        """Return the active ``SpaceDocument``."""
        return self._document

    def set_document(self, document: SpaceDocument) -> None:
        """Bind a new ``SpaceDocument`` and reset selection/draw state."""
        self._document = document
        self._selected_handle_id = None
        self._selected_segment_id = None
        self._selected_anchor_id = None
        self._draw_chain_handle_id = None
        self._weld_target_id = None
        self.selection_cleared.emit()
        self.viewport().update()

    @property
    def undo_stack(self) -> QUndoStack:
        """Return the ``QUndoStack`` recording canvas edits."""
        return self._undo_stack

    @property
    def tool_mode(self) -> str:
        """Return active tool mode (``'select'`` or ``'draw'``)."""
        return self._tool_mode

    def set_tool_mode(self, mode: str) -> None:
        """Switch between ``TOOL_SELECT`` and ``TOOL_DRAW``."""
        normalized = TOOL_DRAW if mode == TOOL_DRAW else TOOL_SELECT
        if normalized == self._tool_mode:
            return
        self._tool_mode = normalized
        if normalized == TOOL_SELECT:
            self._draw_chain_handle_id = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self._selected_handle_id = None
            self._selected_segment_id = None
            self._selected_anchor_id = None
            self.selection_cleared.emit()
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.tool_mode_changed.emit(self._tool_mode)
        self.viewport().update()

    @property
    def show_grid(self) -> bool:
        """Return True if the background grid is visible."""
        return self._show_grid

    def set_show_grid(self, visible: bool) -> None:
        """Toggle visibility of the background reference grid."""
        self._show_grid = bool(visible)
        self.viewport().update()

    @property
    def snap_to_grid(self) -> bool:
        """Return True if snap-to-grid is enabled."""
        return self._snap_to_grid

    def set_snap_to_grid(self, enabled: bool) -> None:
        """Toggle snap-to-grid alignment."""
        self._snap_to_grid = bool(enabled)

    @property
    def grid_spacing_mm(self) -> float:
        """Return active grid spacing in millimeters."""
        return self._grid_spacing_mm

    def set_grid_spacing_mm(self, spacing_mm: float) -> None:
        """Set grid spacing in millimeters (minimum 5 mm)."""
        self._grid_spacing_mm = max(5.0, float(spacing_mm))
        self.viewport().update()

    @property
    def fill_color(self) -> QColor:
        """Return configured polygon interior fill color."""
        return QColor(self._fill_color)

    @property
    def stroke_color(self) -> QColor:
        """Return configured valid boundary stroke color."""
        return QColor(self._stroke_color)

    def set_colors(self, fill_hex: str, stroke_hex: str) -> None:
        """Update polygon fill and boundary stroke colors."""
        fill = QColor(fill_hex)
        stroke = QColor(stroke_hex)
        if fill.isValid():
            self._fill_color = fill
        if stroke.isValid():
            self._stroke_color = stroke
        self.viewport().update()

    @property
    def selected_handle_id(self) -> str | None:
        """Return ID of currently selected handle, if any."""
        return self._selected_handle_id

    @property
    def selected_segment_id(self) -> str | None:
        """Return ID of currently selected segment, if any."""
        return self._selected_segment_id

    @property
    def selected_anchor_id(self) -> str | None:
        """Return ID of the active anchor handle for the selected segment."""
        return self._selected_anchor_id

    def set_selected_anchor(self, handle_id: str) -> None:
        """Update the highlighted anchor handle for the currently selected segment."""
        self._selected_anchor_id = handle_id
        self.viewport().update()

    def snap_point(self, point: Point2D) -> Point2D:
        """Snap ``point`` to the active grid if ``snap_to_grid`` is enabled."""
        if not self._snap_to_grid:
            return point
        step = self._grid_spacing_mm
        return Point2D(
            round(point.x / step) * step,
            round(point.y / step) * step,
        )

    def _scene_units_per_px(self) -> float:
        scale_x = abs(self.transform().m11())
        return 1.0 / max(1e-6, scale_x)

    def _on_document_mutated(self) -> None:
        if self._selected_handle_id not in self._document.handles:
            self._selected_handle_id = None
        if self._selected_segment_id not in self._document.segments:
            self._selected_segment_id = None
            self._selected_anchor_id = None
        if self._draw_chain_handle_id not in self._document.handles:
            self._draw_chain_handle_id = None
        self.document_changed.emit()
        self.viewport().update()

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        self.viewport().update()

    # ------------------------------------------------------------------
    # View navigation helpers
    # ------------------------------------------------------------------
    def zoom_to_fit(self) -> None:
        """Fit all drawn space geometry into the viewport with padding."""
        if not self._document.handles:
            self.resetTransform()
            self.scale(0.25, 0.25)
            self.centerOn(0.0, 0.0)
            return
        min_pt, max_pt = self._document.bounding_box()
        width = max(200.0, max_pt.x - min_pt.x)
        height = max(200.0, max_pt.y - min_pt.y)
        pad_x = width * 0.2
        pad_y = height * 0.2
        rect = QRectF(
            min_pt.x - pad_x,
            min_pt.y - pad_y,
            width + pad_x * 2.0,
            height + pad_y * 2.0,
        )
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.viewport().update()

    def center_on_space(self) -> None:
        """Center the viewport on the bounding-box center of the space (or origin if empty)."""
        if not self._document.handles:
            self.centerOn(0.0, 0.0)
            return
        min_pt, max_pt = self._document.bounding_box()
        self.centerOn((min_pt.x + max_pt.x) * 0.5, (min_pt.y + max_pt.y) * 0.5)
        self.viewport().update()

    # ------------------------------------------------------------------
    # Hit testing
    # ------------------------------------------------------------------
    def hit_test_handle(
        self,
        scene_pos: Point2D,
        *,
        exclude_id: str | None = None,
        tolerance_px: float = _HIT_TOLERANCE_PX,
    ) -> str | None:
        """Return the closest handle ID within ``tolerance_px`` screen pixels."""
        tol_mm = tolerance_px * self._scene_units_per_px()
        best_id: str | None = None
        best_dist = tol_mm
        for hid, handle in self._document.handles.items():
            if hid == exclude_id:
                continue
            dist = scene_pos.distance(handle.position)
            if dist <= best_dist:
                best_dist = dist
                best_id = hid
        return best_id

    def hit_test_midpoint_handle(self, scene_pos: Point2D) -> str | None:
        """Return segment ID if ``scene_pos`` hits a visible midpoint bow handle."""
        tol_mm = _HIT_TOLERANCE_PX * self._scene_units_per_px()
        candidates: list[str] = []
        if self._selected_segment_id in self._document.segments:
            candidates.append(self._selected_segment_id)
        for sid, seg in self._document.segments.items():
            if seg.is_curve and sid not in candidates:
                candidates.append(sid)

        best_id: str | None = None
        best_dist = tol_mm
        for sid in candidates:
            seg = self._document.segments[sid]
            dist = scene_pos.distance(seg.midpoint_bow_position)
            if dist <= best_dist:
                best_dist = dist
                best_id = sid
        return best_id

    def hit_test_segment(self, scene_pos: Point2D) -> tuple[str, Point2D] | None:
        """Return ``(segment_id, closest_point)`` if ``scene_pos`` is near a segment."""
        tol_mm = _HIT_TOLERANCE_PX * self._scene_units_per_px()
        best_id: str | None = None
        best_pt: Point2D | None = None
        best_dist = tol_mm
        for sid, seg in self._document.segments.items():
            poly = seg.to_polyline(steps=24)
            pt, dist = distance_point_to_polyline(scene_pos, poly)
            if dist <= best_dist:
                best_dist = dist
                best_id = sid
                best_pt = pt
        if best_id is None or best_pt is None:
            return None
        return best_id, best_pt

    # ------------------------------------------------------------------
    # Selection & deletion helpers
    # ------------------------------------------------------------------
    def select_segment(self, segment_id: str, anchor_handle_id: str | None = None) -> None:
        """Programmatically select a segment and emit ``segment_selected``."""
        seg = self._document.segments.get(segment_id)
        if seg is None:
            return
        self._selected_handle_id = None
        self._selected_segment_id = segment_id
        self._selected_anchor_id = (
            anchor_handle_id
            if anchor_handle_id in (seg.handle_a_id, seg.handle_b_id)
            else seg.handle_a_id
        )
        self.segment_selected.emit(segment_id, self._selected_anchor_id)
        self.viewport().update()

    def delete_selected(self, *, hard: bool = False) -> bool:
        """Delete or dissolve the currently selected handle or segment."""
        if self._selected_handle_id and self._selected_handle_id in self._document.handles:
            hid = self._selected_handle_id
            if hard:
                self._undo_stack.push(
                    HardDeleteHandleCommand(
                        self._document,
                        hid,
                        on_changed=self._on_document_mutated,
                    )
                )
            else:
                self._undo_stack.push(
                    DissolveHandleCommand(
                        self._document,
                        hid,
                        on_changed=self._on_document_mutated,
                    )
                )
            self._selected_handle_id = None
            self.selection_cleared.emit()
            return True

        if self._selected_segment_id and self._selected_segment_id in self._document.segments:
            sid = self._selected_segment_id
            self._undo_stack.push(
                DeleteSegmentCommand(
                    self._document,
                    sid,
                    on_changed=self._on_document_mutated,
                )
            )
            self._selected_segment_id = None
            self._selected_anchor_id = None
            self.selection_cleared.emit()
            return True

        return False

    # ------------------------------------------------------------------
    # Mouse & keyboard events
    # ------------------------------------------------------------------
    def _event_scene_point(self, event: QMouseEvent) -> Point2D:
        scene_pt = self.mapToScene(event.position().toPoint())
        return Point2D(scene_pt.x(), scene_pt.y())

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        btn = event.button()
        if btn == Qt.MouseButton.MiddleButton or (
            btn == Qt.MouseButton.LeftButton and self._space_pressed
        ):
            self._panning = True
            self._pan_last_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if btn == Qt.MouseButton.RightButton:
            if self._tool_mode == TOOL_DRAW:
                self.set_tool_mode(TOOL_SELECT)
            event.accept()
            return

        if btn != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        scene_pos = self._event_scene_point(event)

        if self._tool_mode == TOOL_DRAW:
            self._handle_draw_click(scene_pos)
            event.accept()
            return

        # Select mode
        mid_seg_id = self.hit_test_midpoint_handle(scene_pos)
        if mid_seg_id is not None:
            seg = self._document.segments[mid_seg_id]
            self._dragging_bow_seg_id = mid_seg_id
            self._drag_start_bow = seg.bow_offset
            self.select_segment(mid_seg_id, self._selected_anchor_id or seg.handle_a_id)
            event.accept()
            return

        hit_hid = self.hit_test_handle(scene_pos)
        if hit_hid is not None:
            self._selected_handle_id = hit_hid
            self._selected_segment_id = None
            self._selected_anchor_id = None
            self._dragging_handle_id = hit_hid
            self._drag_start_pos = self._document.handles[hit_hid].position
            self.handle_selected.emit(hit_hid)
            self.viewport().update()
            event.accept()
            return

        hit_seg = self.hit_test_segment(scene_pos)
        if hit_seg is not None:
            seg_id, _pt = hit_seg
            seg = self._document.segments[seg_id]
            dist_a = scene_pos.distance(seg.point_a)
            dist_b = scene_pos.distance(seg.point_b)
            anchor_id = seg.handle_a_id if dist_a <= dist_b else seg.handle_b_id
            self.select_segment(seg_id, anchor_id)
            event.accept()
            return

        # Open canvas click clears selection
        self._selected_handle_id = None
        self._selected_segment_id = None
        self._selected_anchor_id = None
        self.selection_cleared.emit()
        self.viewport().update()
        event.accept()

    def _handle_draw_click(self, scene_pos: Point2D) -> None:
        """Process a left-click while in Draw (Pen) mode."""
        hit_hid = self.hit_test_handle(scene_pos, tolerance_px=_WELD_SNAP_PX)
        if hit_hid is not None:
            target = self._document.handles[hit_hid]
            if self._draw_chain_handle_id is None:
                if target.can_connect():
                    self._draw_chain_handle_id = hit_hid
                    self.viewport().update()
                return

            if hit_hid == self._draw_chain_handle_id:
                return

            if target.can_connect():
                src_handle = self._document.handles.get(self._draw_chain_handle_id)
                if src_handle is not None and src_handle.can_connect():
                    cmd = AddSegmentCommand(
                        self._document,
                        self._draw_chain_handle_id,
                        hit_hid,
                        on_changed=self._on_document_mutated,
                    )
                    self._undo_stack.push(cmd)
                    # If target is now degree 2 (closed loop / joined chain), finish chain
                    updated_target = self._document.handles.get(hit_hid)
                    if updated_target is None or not updated_target.can_connect():
                        self._draw_chain_handle_id = None
                    else:
                        self._draw_chain_handle_id = hit_hid
                self.viewport().update()
            return

        snapped = self.snap_point(scene_pos)
        connect_from = self._draw_chain_handle_id
        if connect_from is not None:
            src = self._document.handles.get(connect_from)
            if src is None or not src.can_connect():
                connect_from = None

        cmd_add = AddHandleCommand(
            self._document,
            snapped,
            connect_from_id=connect_from,
            on_changed=self._on_document_mutated,
        )
        self._undo_stack.push(cmd_add)
        self._draw_chain_handle_id = cmd_add.created_handle_id
        self.viewport().update()

    @override
    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            scene_pos = self._event_scene_point(event)
            if self.hit_test_handle(scene_pos) is None:
                hit_seg = self.hit_test_segment(scene_pos)
                if hit_seg is not None:
                    seg_id, closest_pt = hit_seg
                    cmd = SplitSegmentCommand(
                        self._document,
                        seg_id,
                        closest_pt,
                        on_changed=self._on_document_mutated,
                    )
                    self._undo_stack.push(cmd)
                    if cmd.created_handle_id is not None:
                        self._selected_handle_id = cmd.created_handle_id
                        self._selected_segment_id = None
                        self.handle_selected.emit(cmd.created_handle_id)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    @override
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning and self._pan_last_pos is not None:
            delta = event.position() - self._pan_last_pos
            self._pan_last_pos = event.position()
            hbar = self.horizontalScrollBar()
            vbar = self.verticalScrollBar()
            hbar.setValue(int(hbar.value() - delta.x()))
            vbar.setValue(int(vbar.value() - delta.y()))
            event.accept()
            return

        scene_pos = self._event_scene_point(event)

        if self._dragging_bow_seg_id is not None:
            seg = self._document.segments.get(self._dragging_bow_seg_id)
            if seg is not None:
                raw_bow = perpendicular_bow_offset(scene_pos, seg.point_a, seg.point_b)
                snap_zero_tol = 6.0 * self._scene_units_per_px()
                bow = 0.0 if abs(raw_bow) <= snap_zero_tol else raw_bow
                self._document.set_segment_bow(seg.id, bow)
                self.document_changed.emit()
                self.viewport().update()
            event.accept()
            return

        if self._dragging_handle_id is not None:
            hid = self._dragging_handle_id
            weld_candidate = self.hit_test_handle(
                scene_pos,
                exclude_id=hid,
                tolerance_px=_WELD_SNAP_PX,
            )
            if weld_candidate is not None and self._document.can_weld(hid, weld_candidate):
                self._weld_target_id = weld_candidate
                target_pos = self._document.handles[weld_candidate].position
                self._document.move_handle(hid, target_pos)
            else:
                self._weld_target_id = None
                self._document.move_handle(hid, self.snap_point(scene_pos))
            self.viewport().update()
            event.accept()
            return

        if self._tool_mode == TOOL_DRAW:
            hit_hid = self.hit_test_handle(scene_pos, tolerance_px=_WELD_SNAP_PX)
            if hit_hid is not None and self._document.handles[hit_hid].can_connect():
                self._hover_handle_id = hit_hid
                self._hover_scene_pos = self._document.handles[hit_hid].position
            else:
                self._hover_handle_id = None
                self._hover_scene_pos = self.snap_point(scene_pos)
            self.viewport().update()
        else:
            self._hover_handle_id = self.hit_test_handle(scene_pos)
            self.viewport().update()

        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self._pan_last_pos = None
            cursor = (
                Qt.CursorShape.CrossCursor
                if self._tool_mode == TOOL_DRAW
                else Qt.CursorShape.ArrowCursor
            )
            self.setCursor(cursor)
            event.accept()
            return

        if self._dragging_bow_seg_id is not None:
            seg_id = self._dragging_bow_seg_id
            orig_bow = self._drag_start_bow
            self._dragging_bow_seg_id = None
            seg = self._document.segments.get(seg_id)
            if seg is not None and abs(seg.bow_offset - orig_bow) > EPSILON:
                final_bow = seg.bow_offset
                self._undo_stack.push(
                    AdjustSegmentPropertiesCommand(
                        self._document,
                        seg_id,
                        seg.handle_a_id,
                        bow_offset=final_bow,
                        previous_bow_offset=orig_bow,
                        on_changed=self._on_document_mutated,
                    )
                )
            event.accept()
            return

        if self._dragging_handle_id is not None:
            hid = self._dragging_handle_id
            start_pos = self._drag_start_pos
            weld_target = self._weld_target_id
            self._dragging_handle_id = None
            self._drag_start_pos = None
            self._weld_target_id = None

            if weld_target is not None and self._document.can_weld(hid, weld_target):
                self._undo_stack.push(
                    WeldHandlesCommand(
                        self._document,
                        hid,
                        weld_target,
                        source_original_position=start_pos,
                        on_changed=self._on_document_mutated,
                    )
                )
                self._selected_handle_id = weld_target
                self.handle_selected.emit(weld_target)
            elif start_pos is not None and hid in self._document.handles:
                final_pos = self._document.handles[hid].position
                if not final_pos.is_close(start_pos):
                    self._undo_stack.push(
                        MoveHandleCommand(
                            self._document,
                            hid,
                            start_pos,
                            final_pos,
                            on_changed=self._on_document_mutated,
                        )
                    )
            self.viewport().update()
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

        if key == Qt.Key.Key_Escape:
            if self._tool_mode == TOOL_DRAW:
                self.set_tool_mode(TOOL_SELECT)
            else:
                self._selected_handle_id = None
                self._selected_segment_id = None
                self._selected_anchor_id = None
                self.selection_cleared.emit()
                self.viewport().update()
            event.accept()
            return

        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if self.delete_selected(hard=is_shift):
                event.accept()
                return

        super().keyPressEvent(event)

    @override
    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = False
            if not self._panning:
                cursor = (
                    Qt.CursorShape.CrossCursor
                    if self._tool_mode == TOOL_DRAW
                    else Qt.CursorShape.ArrowCursor
                )
                self.setCursor(cursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    @override
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        current_scale = abs(self.transform().m11())
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        new_scale = current_scale * factor
        if new_scale < _MIN_ZOOM:
            factor = _MIN_ZOOM / max(1e-6, current_scale)
        elif new_scale > _MAX_ZOOM:
            factor = _MAX_ZOOM / max(1e-6, current_scale)
        self.scale(factor, factor)
        event.accept()

    # ------------------------------------------------------------------
    # Painting (grid, origin crosshair, polygons, holes, handles)
    # ------------------------------------------------------------------
    @override
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        tokens = self._theme_manager.get_tokens()
        bg_color = QColor(tokens.get("bg_canvas", "#0B0F19"))
        painter.fillRect(rect, bg_color)

        if self._show_grid:
            step = self._grid_spacing_mm
            # Avoid drawing overly dense lines when zoomed far out
            px_per_step = step / self._scene_units_per_px()
            while px_per_step < 12.0:
                step *= 5.0
                px_per_step = step / self._scene_units_per_px()

            minor_color = QColor(tokens.get("border_subtle", "#1F2937"))
            minor_color.setAlpha(110)
            major_color = QColor(tokens.get("border_default", "#374151"))
            major_color.setAlpha(160)

            left = math.floor(rect.left() / step) * step
            right = math.ceil(rect.right() / step) * step
            top = math.floor(rect.top() / step) * step
            bottom = math.ceil(rect.bottom() / step) * step

            minor_pen = QPen(minor_color, 1.0)
            minor_pen.setCosmetic(True)
            major_pen = QPen(major_color, 1.0)
            major_pen.setCosmetic(True)

            major_step = step * 5.0
            x = left
            while x <= right:
                is_major = abs(round(x / major_step) * major_step - x) < 1e-3
                painter.setPen(major_pen if is_major else minor_pen)
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                x += step

            y = top
            while y <= bottom:
                is_major = abs(round(y / major_step) * major_step - y) < 1e-3
                painter.setPen(major_pen if is_major else minor_pen)
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
                y += step

        # Central origin crosshair at (0, 0)
        axis_color = QColor("#6B7280")
        axis_pen = QPen(axis_color, 1.25)
        axis_pen.setCosmetic(True)
        painter.setPen(axis_pen)
        painter.drawLine(QPointF(rect.left(), 0.0), QPointF(rect.right(), 0.0))
        painter.drawLine(QPointF(0.0, rect.top()), QPointF(0.0, rect.bottom()))

        # Subtle origin marker ring & X/Y ticks
        tick = 10.0 * self._scene_units_per_px()
        painter.drawEllipse(QPointF(0.0, 0.0), tick * 0.45, tick * 0.45)

    @staticmethod
    def _loop_to_painter_path(points: list[Point2D], *, closed: bool) -> QPainterPath:
        path = QPainterPath()
        if not points:
            return path
        path.moveTo(points[0].x, points[0].y)
        for pt in points[1:]:
            path.lineTo(pt.x, pt.y)
        if closed:
            path.closeSubpath()
        return path

    @override
    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        del rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        unit_px = self._scene_units_per_px()

        # 1. Render valid closed outer loops with Boolean hole subtraction
        valid_outers = [lp for lp in self._document.loops if lp.is_valid and not lp.is_hole]
        valid_holes = [lp for lp in self._document.loops if lp.is_valid and lp.is_hole]

        fill_rgba = QColor(self._fill_color)
        fill_rgba.setAlpha(68)
        stroke_pen = QPen(self._stroke_color, 2.2)
        stroke_pen.setCosmetic(True)

        for outer in valid_outers:
            outer_path = self._loop_to_painter_path(outer.to_polyline(), closed=True)
            for hole in valid_holes:
                if hole.parent_loop_id == outer.id:
                    hole_path = self._loop_to_painter_path(hole.to_polyline(), closed=True)
                    outer_path = outer_path.subtracted(hole_path)
            painter.setBrush(QBrush(fill_rgba))
            painter.setPen(stroke_pen)
            painter.drawPath(outer_path)

        # Stroke holes cleanly
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(stroke_pen)
        for hole in valid_holes:
            hole_path = self._loop_to_painter_path(hole.to_polyline(), closed=True)
            painter.drawPath(hole_path)

        # 2. Render invalid or open loops with red stroke + dashed alert overlay
        invalid_color = QColor("#E53935")
        invalid_pen = QPen(invalid_color, 2.4)
        invalid_pen.setCosmetic(True)
        alert_overlay_color = QColor("#E53935")
        alert_overlay_color.setAlpha(140)
        alert_dash_pen = QPen(alert_overlay_color, 5.0, Qt.PenStyle.DashLine)
        alert_dash_pen.setCosmetic(True)

        for loop in self._document.loops:
            if loop.is_valid:
                continue
            pts = loop.to_polyline()
            if len(pts) < 2:
                continue
            path = self._loop_to_painter_path(pts, closed=loop.is_closed)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(alert_dash_pen)
            painter.drawPath(path)
            painter.setPen(invalid_pen)
            painter.drawPath(path)

        # 3. Highlight selected segment & midpoint bow handles
        if self._selected_segment_id in self._document.segments:
            seg = self._document.segments[self._selected_segment_id]
            sel_path = self._loop_to_painter_path(seg.to_polyline(steps=32), closed=False)
            sel_pen = QPen(QColor("#38BDF8"), 3.6)
            sel_pen.setCosmetic(True)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(sel_pen)
            painter.drawPath(sel_path)

            # Chord-to-bow dashed normal guide
            chord_mid = seg.point_a.midpoint(seg.point_b)
            bow_pt = seg.midpoint_bow_position
            guide_pen = QPen(QColor("#94A3B8"), 1.2, Qt.PenStyle.DashLine)
            guide_pen.setCosmetic(True)
            painter.setPen(guide_pen)
            painter.drawLine(QPointF(chord_mid.x, chord_mid.y), QPointF(bow_pt.x, bow_pt.y))

        # Draw midpoint bow handles for curved segments and the selected segment
        mid_r = _MIDPOINT_RADIUS_PX * unit_px
        for sid, seg in self._document.segments.items():
            if not seg.is_curve and sid != self._selected_segment_id:
                continue
            bow_pt = seg.midpoint_bow_position
            diamond = QPolygonF(
                [
                    QPointF(bow_pt.x, bow_pt.y - mid_r),
                    QPointF(bow_pt.x + mid_r, bow_pt.y),
                    QPointF(bow_pt.x, bow_pt.y + mid_r),
                    QPointF(bow_pt.x - mid_r, bow_pt.y),
                ]
            )
            painter.setBrush(QBrush(QColor("#F59E0B")))
            bow_pen = QPen(QColor("#0B0F19"), 1.5)
            bow_pen.setCosmetic(True)
            painter.setPen(bow_pen)
            painter.drawPolygon(diamond)

        # 4. Draw mode rubber-band preview
        if (
            self._tool_mode == TOOL_DRAW
            and self._draw_chain_handle_id in self._document.handles
            and self._hover_scene_pos is not None
        ):
            start_pt = self._document.handles[self._draw_chain_handle_id].position
            rb_pen = QPen(QColor("#38BDF8"), 1.8, Qt.PenStyle.DashLine)
            rb_pen.setCosmetic(True)
            painter.setPen(rb_pen)
            painter.drawLine(
                QPointF(start_pt.x, start_pt.y),
                QPointF(self._hover_scene_pos.x, self._hover_scene_pos.y),
            )

        # 5. Render vertex handles (large, high-contrast, grabable)
        handle_r = _HANDLE_RADIUS_PX * unit_px
        halo_r = (_HANDLE_RADIUS_PX + 4.5) * unit_px
        for hid, handle in self._document.handles.items():
            center = QPointF(handle.position.x, handle.position.y)
            is_selected = hid == self._selected_handle_id
            is_anchor = hid == self._selected_anchor_id
            is_weld = hid == self._weld_target_id
            is_hover = hid == self._hover_handle_id

            if is_weld:
                weld_pen = QPen(QColor("#10B981"), 2.5)
                weld_pen.setCosmetic(True)
                painter.setPen(weld_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, halo_r, halo_r)
            elif is_selected or is_anchor or is_hover:
                halo_color = QColor("#38BDF8") if (is_selected or is_anchor) else QColor("#94A3B8")
                halo_pen = QPen(halo_color, 2.0)
                halo_pen.setCosmetic(True)
                painter.setPen(halo_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, halo_r, halo_r)

            fill = QColor("#38BDF8") if (is_selected or is_anchor) else QColor("#F9FAFB")
            border_color = QColor("#0284C7") if (is_selected or is_anchor) else QColor("#111827")
            border_pen = QPen(border_color, 2.0)
            border_pen.setCosmetic(True)
            painter.setBrush(QBrush(fill))
            painter.setPen(border_pen)
            painter.drawEllipse(center, handle_r, handle_r)

        painter.restore()
