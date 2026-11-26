"""Interactive 2D QGraphicsScene/QGraphicsView canvas and properties dock for Track Designer."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QGroupBox,
    QLabel,
    QStyleOptionGraphicsItem,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import (
    PlacedPiece,
    TrackPieceDefinition,
    TrackPieceType,
    get_piece_catalog,
)
from slotforge.core import paths
from slotforge.modules.base import BaseView
from slotforge.ui.icons import get_icon_manager

DEFAULT_GRID_SPACING_MM = 50.0
DEFAULT_SNAP_THRESHOLD_MM = 20.0
MIN_ZOOM_FACTOR = 0.1
MAX_ZOOM_FACTOR = 5.0


def _build_piece_outline_path(defn: TrackPieceDefinition) -> QPainterPath:
    """Build the closed 2D outline ``QPainterPath`` in local piece coordinates (mm)."""
    half_w = defn.track_width_mm / 2.0
    path = QPainterPath()

    if not defn.is_curved:
        path.addRect(QRectF(0.0, -half_w, defn.length_mm, defn.track_width_mm))
        return path

    steps = 24
    r_outer = defn.radius_mm + half_w
    r_inner = max(1.0, defn.radius_mm - half_w)

    outer_pts: list[QPointF] = []
    inner_pts: list[QPointF] = []
    for step in range(steps + 1):
        theta = math.radians(defn.angle_deg * (step / steps))
        outer_pts.append(
            QPointF(r_outer * math.sin(theta), defn.radius_mm - r_outer * math.cos(theta))
        )
        inner_pts.append(
            QPointF(r_inner * math.sin(theta), defn.radius_mm - r_inner * math.cos(theta))
        )

    path.moveTo(outer_pts[0])
    for pt in outer_pts[1:]:
        path.lineTo(pt)
    for pt in reversed(inner_pts):
        path.lineTo(pt)
    path.closeSubpath()
    return path


def _build_lane_paths(defn: TrackPieceDefinition) -> list[QPainterPath]:
    """Build individual slot lane centerline paths in local piece coordinates (mm)."""
    paths_list: list[QPainterPath] = []
    for lane_idx in range(defn.lane_count):
        offset = defn.lane_offset_mm(lane_idx)
        lane_path = QPainterPath()

        if not defn.is_curved:
            if defn.swaps_lanes:
                other_offset = -offset
                lane_path.moveTo(0.0, offset)
                lane_path.cubicTo(
                    defn.length_mm * 0.4,
                    offset,
                    defn.length_mm * 0.6,
                    other_offset,
                    defn.length_mm,
                    other_offset,
                )
            else:
                lane_path.moveTo(0.0, offset)
                lane_path.lineTo(defn.length_mm, offset)
        else:
            steps = 20
            r_lane = max(1.0, defn.radius_mm - offset)
            for step in range(steps + 1):
                theta = math.radians(defn.angle_deg * (step / steps))
                pt = QPointF(r_lane * math.sin(theta), defn.radius_mm - r_lane * math.cos(theta))
                if step == 0:
                    lane_path.moveTo(pt)
                else:
                    lane_path.lineTo(pt)

        paths_list.append(lane_path)
    return paths_list


class TrackPieceItem(QGraphicsPathItem):
    """Visual 2D representation of a placed slot car track piece."""

    def __init__(self, piece: PlacedPiece, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.piece_id = piece.piece_id
        self.piece_type = piece.piece_type
        self._definition = piece.definition
        self._connected_ports: set[int] = set(piece.connections.keys())
        self._lane_paths = _build_lane_paths(self._definition)

        self.setPath(_build_piece_outline_path(self._definition))
        self.setPos(piece.x, piece.y)
        self.setRotation(piece.angle)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setToolTip(f"{self._definition.display_name} ({self.piece_id})")

    def sync_from_piece(self, piece: PlacedPiece) -> None:
        """Update visual transform and connection indicators from model state."""
        self._connected_ports = set(piece.connections.keys())
        self.setPos(piece.x, piece.y)
        self.setRotation(piece.angle)
        self.update()

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Render track body, borders, individual lane centerlines, and port markers."""
        del option, widget
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        border_color = QColor("#38BDF8") if self.isSelected() else QColor("#4B5563")
        border_width = 4.0 if self.isSelected() else 2.5
        painter.setPen(QPen(border_color, border_width))
        painter.setBrush(QBrush(QColor("#1F2937")))
        painter.drawPath(self.path())

        lane_pen = QPen(QColor("#9CA3AF"), 2.0, Qt.PenStyle.DashLine)
        painter.setPen(lane_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for lane_path in self._lane_paths:
            painter.drawPath(lane_path)

        # Draw port 0 (start) and port 1 (end) connection indicators
        dx, dy, _dtheta = self._definition.end_pose_local()
        port_positions = [(0, QPointF(0.0, 0.0)), (1, QPointF(dx, dy))]
        for port_idx, pt in port_positions:
            color = QColor("#10B981") if port_idx in self._connected_ports else QColor("#38BDF8")
            painter.setPen(QPen(QColor("#0B0F19"), 1.5))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(pt, 7.0, 7.0)

        painter.restore()


class TrackGraphicsScene(QGraphicsScene):
    """2D CAD scene with configurable mm grid and magnetic port snapping."""

    piece_moved = Signal(str, float, float, float)

    def __init__(
        self,
        engine: TrackDesignerEngine,
        grid_spacing_mm: float = DEFAULT_GRID_SPACING_MM,
        snap_threshold_mm: float = DEFAULT_SNAP_THRESHOLD_MM,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._grid_spacing_mm = max(5.0, float(grid_spacing_mm))
        self._snap_threshold_mm = max(1.0, float(snap_threshold_mm))
        self._snap_enabled = True
        self._items_by_id: dict[str, TrackPieceItem] = {}
        self.setSceneRect(-5000.0, -5000.0, 10000.0, 10000.0)

    @property
    def snap_enabled(self) -> bool:
        """Return True while magnetic port snapping is enabled."""
        return self._snap_enabled

    @snap_enabled.setter
    def snap_enabled(self, enabled: bool) -> None:
        self._snap_enabled = bool(enabled)

    @property
    def grid_spacing_mm(self) -> float:
        """Return the active grid spacing in millimeters."""
        return self._grid_spacing_mm

    @grid_spacing_mm.setter
    def grid_spacing_mm(self, spacing_mm: float) -> None:
        self._grid_spacing_mm = max(5.0, float(spacing_mm))
        self.update()

    @property
    def snap_threshold_mm(self) -> float:
        """Return the magnetic snap capture radius in millimeters."""
        return self._snap_threshold_mm

    @snap_threshold_mm.setter
    def snap_threshold_mm(self, threshold_mm: float) -> None:
        self._snap_threshold_mm = max(1.0, float(threshold_mm))

    def get_piece_item(self, piece_id: str) -> TrackPieceItem | None:
        """Return the graphics item for ``piece_id``, or ``None``."""
        return self._items_by_id.get(piece_id)

    def sync_pieces(self, pieces: list[PlacedPiece]) -> None:
        """Synchronize graphics items with the engine's authoritative piece list."""
        current_ids = {piece.piece_id for piece in pieces}

        for stale_id in list(self._items_by_id.keys()):
            if stale_id not in current_ids:
                item = self._items_by_id.pop(stale_id)
                self.removeItem(item)

        for piece in pieces:
            existing = self._items_by_id.get(piece.piece_id)
            if existing is None:
                item = TrackPieceItem(piece)
                self.addItem(item)
                self._items_by_id[piece.piece_id] = item
            else:
                existing.sync_from_piece(piece)

    def compute_snap_for_piece(
        self,
        piece_id: str,
        x: float,
        y: float,
        angle: float,
    ) -> dict[str, Any] | None:
        """Query the engine for a magnetic snap target within ``snap_threshold_mm``."""
        return self._engine.find_snap_target(
            piece_id=piece_id,
            x=x,
            y=y,
            angle=angle,
            threshold_mm=self._snap_threshold_mm,
        )

    def commit_item_move(self, piece_id: str) -> dict[str, Any] | None:
        """Apply magnetic snapping (if within threshold) and persist piece movement."""
        item = self._items_by_id.get(piece_id)
        if item is None:
            return None

        pos = item.pos()
        angle = item.rotation()
        snap = (
            self.compute_snap_for_piece(piece_id, pos.x(), pos.y(), angle)
            if self._snap_enabled
            else None
        )

        if snap is not None:
            new_x = float(snap["x"])
            new_y = float(snap["y"])
            new_angle = float(snap["angle"])
            self._engine.move_piece(piece_id, new_x, new_y, new_angle)
            self._engine.connect_pieces(
                piece_id,
                int(snap["moving_port"]),
                str(snap["target_piece_id"]),
                int(snap["target_port"]),
            )
            self.piece_moved.emit(piece_id, new_x, new_y, new_angle)
            return snap

        self._engine.move_piece(piece_id, pos.x(), pos.y(), angle)
        self.piece_moved.emit(piece_id, pos.x(), pos.y(), angle)
        return None

    def mouseReleaseEvent(self, event: Any) -> None:
        """Commit position updates and trigger magnetic snapping when releasing dragged items."""
        super().mouseReleaseEvent(event)
        for item in self.selectedItems():
            if isinstance(item, TrackPieceItem):
                model_piece = self._engine.get_piece(item.piece_id)
                if model_piece is not None and (
                    abs(item.pos().x() - model_piece.x) > 0.01
                    or abs(item.pos().y() - model_piece.y) > 0.01
                ):
                    self.commit_item_move(item.piece_id)

    def drawBackground(self, painter: QPainter, rect: QRectF | Any) -> None:
        """Render the dark canvas background with minor and major millimeter grid lines."""
        painter.fillRect(rect, QColor("#0B0F19"))

        spacing = self._grid_spacing_mm
        left = math.floor(rect.left() / spacing) * spacing
        top = math.floor(rect.top() / spacing) * spacing
        major_step = spacing * 5.0

        minor_pen = QPen(QColor("#111827"), 1.0)
        major_pen = QPen(QColor("#1F2937"), 1.5)

        x = left
        while x <= rect.right():
            is_major_x = math.isclose(x % major_step, 0.0, abs_tol=1e-6)
            painter.setPen(major_pen if is_major_x else minor_pen)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += spacing

        y = top
        while y <= rect.bottom():
            is_major_y = math.isclose(y % major_step, 0.0, abs_tol=1e-6)
            painter.setPen(major_pen if is_major_y else minor_pen)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += spacing


class TrackCanvasView(QGraphicsView):
    """Interactive QGraphicsView supporting smooth panning and wheel zooming."""

    def __init__(self, scene: TrackGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setObjectName("TrackCanvasView")
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self._zoom_factor = 1.0

    @property
    def zoom_factor(self) -> float:
        """Return the current cumulative zoom scale factor."""
        return self._zoom_factor

    def set_pan_mode(self, enabled: bool) -> None:
        """Toggle between ``ScrollHandDrag`` panning and ``RubberBandDrag`` selection."""
        if enabled:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        else:
            self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)

    def apply_zoom(self, factor: float) -> None:
        """Scale the view by ``factor``, clamped to ``[MIN_ZOOM_FACTOR, MAX_ZOOM_FACTOR]``."""
        target = max(MIN_ZOOM_FACTOR, min(MAX_ZOOM_FACTOR, self._zoom_factor * factor))
        delta = target / self._zoom_factor
        self.scale(delta, delta)
        self._zoom_factor = target

    def reset_zoom(self) -> None:
        """Reset canvas zoom transform to 1.0x."""
        self.resetTransform()
        self._zoom_factor = 1.0

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom smoothly in or out on mouse wheel scroll."""
        delta_y = event.angleDelta().y()
        if delta_y > 0:
            self.apply_zoom(1.15)
        elif delta_y < 0:
            self.apply_zoom(1.0 / 1.15)
        event.accept()


class TrackPropertiesPanel(QWidget):
    """Right Properties Dock panel displaying selected piece info and circuit statistics."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TrackPropertiesPanel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Selected piece section
        piece_group = QGroupBox("Selected Piece", self)
        piece_form = QFormLayout(piece_group)
        self.piece_id_label = QLabel("None", piece_group)
        self.piece_type_label = QLabel("-", piece_group)
        self.piece_coords_label = QLabel("-", piece_group)
        self.piece_angle_label = QLabel("-", piece_group)

        piece_form.addRow("ID:", self.piece_id_label)
        piece_form.addRow("Type:", self.piece_type_label)
        piece_form.addRow("Position:", self.piece_coords_label)
        piece_form.addRow("Angle:", self.piece_angle_label)

        # Circuit statistics section
        stats_group = QGroupBox("Circuit Statistics", self)
        stats_form = QFormLayout(stats_group)
        self.total_pieces_label = QLabel("0", stats_group)
        self.lane1_length_label = QLabel("0.00 m", stats_group)
        self.lane2_length_label = QLabel("0.00 m", stats_group)
        self.loop_status_label = QLabel("Open Loop", stats_group)
        self.loop_status_label.setObjectName("LoopStatusIndicator")
        self.gap_label = QLabel("0.0 mm", stats_group)

        stats_form.addRow("Total Pieces:", self.total_pieces_label)
        stats_form.addRow("Lane 1 Length:", self.lane1_length_label)
        stats_form.addRow("Lane 2 Length:", self.lane2_length_label)
        stats_form.addRow("Loop Closure:", self.loop_status_label)
        stats_form.addRow("Closure Gap:", self.gap_label)

        layout.addWidget(piece_group)
        layout.addWidget(stats_group)
        layout.addStretch(1)

        self._apply_loop_indicator(is_closed=False)

    def _apply_loop_indicator(self, is_closed: bool) -> None:
        if is_closed:
            self.loop_status_label.setText("Closed Loop")
            self.loop_status_label.setStyleSheet(
                "color: #10B981; font-weight: bold; background-color: transparent;"
            )
        else:
            self.loop_status_label.setText("Open Loop")
            self.loop_status_label.setStyleSheet(
                "color: #EF4444; font-weight: bold; background-color: transparent;"
            )

    def update_selected_piece(self, piece: PlacedPiece | None) -> None:
        """Refresh the Selected Piece section for ``piece`` (or clear if ``None``)."""
        if piece is None:
            self.piece_id_label.setText("None")
            self.piece_type_label.setText("-")
            self.piece_coords_label.setText("-")
            self.piece_angle_label.setText("-")
            return

        self.piece_id_label.setText(piece.piece_id)
        self.piece_type_label.setText(piece.definition.display_name)
        self.piece_coords_label.setText(f"({piece.x:.1f}, {piece.y:.1f}) mm")
        self.piece_angle_label.setText(f"{piece.angle:.1f}°")

    def update_circuit_stats(self, validation: dict[str, Any]) -> None:
        """Refresh circuit statistics and green/red loop closure indicator."""
        piece_count = int(validation.get("piece_count", 0))
        lane_lengths = validation.get("lane_lengths_mm", {})
        lane1_mm = float(lane_lengths.get(1, 0.0))
        lane2_mm = float(lane_lengths.get(2, 0.0))
        is_closed = bool(validation.get("is_closed_loop", False))
        gap_mm = float(validation.get("gap_distance_mm", 0.0))

        self.total_pieces_label.setText(str(piece_count))
        self.lane1_length_label.setText(f"{lane1_mm / 1000.0:.2f} m ({lane1_mm:.0f} mm)")
        self.lane2_length_label.setText(f"{lane2_mm / 1000.0:.2f} m ({lane2_mm:.0f} mm)")
        self.gap_label.setText(f"{gap_mm:.1f} mm")
        self._apply_loop_indicator(is_closed=is_closed)


class TrackDesignerView(BaseView):
    """Primary visual canvas for the Track Designer module."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("TrackDesignerView")
        self._track_engine = engine
        self._dirty = False
        self._suppress_dirty = False
        self._last_validation: dict[str, Any] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.scene = TrackGraphicsScene(engine=engine, parent=self)
        self.canvas = TrackCanvasView(self.scene, parent=self)
        layout.addWidget(self.canvas)

        self.properties_panel = TrackPropertiesPanel()
        self._build_ribbon_controls()

        self.scene.selectionChanged.connect(self._on_selection_changed)
        self._track_engine.circuit_updated.connect(self._on_circuit_updated)
        self._refresh_from_engine(mark_dirty=False)

    def _build_ribbon_controls(self) -> None:
        self.catalog_combo = QComboBox()
        self.catalog_combo.setObjectName("TrackCatalogSelector")
        catalog = get_piece_catalog(self._track_engine.brand)
        for piece_type, defn in catalog.items():
            self.catalog_combo.addItem(defn.display_name, piece_type)

        self.add_piece_action = QAction("Add Piece", self)
        self.add_piece_action.triggered.connect(self.add_selected_catalog_piece)

        self.select_tool_action = QAction("Select", self)
        self.select_tool_action.setCheckable(True)
        self.select_tool_action.setChecked(True)
        self.select_tool_action.setProperty("sf_icon_name", "tool_select")
        self.select_tool_action.triggered.connect(self._activate_select_tool)

        self.draw_track_action = QAction("Draw Track", self)
        self.draw_track_action.setProperty("sf_icon_name", "tool_draw")
        self.draw_track_action.triggered.connect(self.add_selected_catalog_piece)

        self.snap_pieces_action = QAction("Snap Pieces", self)
        self.snap_pieces_action.setCheckable(True)
        self.snap_pieces_action.setChecked(True)
        self.snap_pieces_action.setProperty("sf_icon_name", "tool_snap")
        self.snap_pieces_action.toggled.connect(self._toggle_snap_pieces)

        self.zoom_in_action = QAction("Zoom In", self)
        self.zoom_in_action.setProperty("sf_icon_name", "zoom_in")
        self.zoom_in_action.triggered.connect(lambda: self.canvas.apply_zoom(1.2))

        self.zoom_out_action = QAction("Zoom Out", self)
        self.zoom_out_action.setProperty("sf_icon_name", "zoom_out")
        self.zoom_out_action.triggered.connect(lambda: self.canvas.apply_zoom(1.0 / 1.2))

        self.fit_view_action = QAction("Fit View", self)
        self.fit_view_action.setProperty("sf_icon_name", "zoom_fit")
        self.fit_view_action.triggered.connect(self.fit_view)

        self.pan_tool_action = QAction("Pan", self)
        self.pan_tool_action.setCheckable(True)
        self.pan_tool_action.triggered.connect(self._activate_pan_tool)

        self.rotate_ccw_action = QAction("Rotate -45°", self)
        self.rotate_ccw_action.triggered.connect(lambda: self.rotate_selected(-45.0))

        self.rotate_cw_action = QAction("Rotate +45°", self)
        self.rotate_cw_action.triggered.connect(lambda: self.rotate_selected(45.0))

        self.delete_action = QAction("Delete", self)
        self.delete_action.triggered.connect(self.delete_selected)

        self.validate_action = QAction("Validate Loop", self)
        self.validate_action.triggered.connect(self.run_validation)

        self.clear_action = QAction("Clear", self)
        self.clear_action.setProperty("sf_icon_name", "delete")
        self.clear_action.triggered.connect(self.clear_all)

        self._ribbon_items: list[QAction | QWidget] = [
            self.catalog_combo,
            self.add_piece_action,
            self.select_tool_action,
            self.pan_tool_action,
            self.rotate_ccw_action,
            self.rotate_cw_action,
            self.delete_action,
            self.validate_action,
            self.clear_action,
        ]
        self._apply_ribbon_icons()
        get_icon_manager().icons_updated.connect(self._apply_ribbon_icons)

    def _apply_ribbon_icons(self) -> None:
        if not shiboken6.isValid(self):
            return
        icon_mgr = get_icon_manager()
        self.add_piece_action.setIcon(icon_mgr.get_icon("tool_draw"))
        self.select_tool_action.setIcon(icon_mgr.get_icon("tool_select"))
        self.draw_track_action.setIcon(icon_mgr.get_icon("tool_draw"))
        self.snap_pieces_action.setIcon(icon_mgr.get_icon("tool_snap"))
        self.zoom_in_action.setIcon(icon_mgr.get_icon("zoom_in"))
        self.zoom_out_action.setIcon(icon_mgr.get_icon("zoom_out"))
        self.fit_view_action.setIcon(icon_mgr.get_icon("zoom_fit"))
        self.pan_tool_action.setIcon(icon_mgr.get_icon("tool_snap"))
        self.rotate_ccw_action.setIcon(icon_mgr.get_icon("undo"))
        self.rotate_cw_action.setIcon(icon_mgr.get_icon("redo"))
        self.delete_action.setIcon(icon_mgr.get_icon("delete"))
        self.validate_action.setIcon(icon_mgr.get_icon("validate_schema"))
        self.clear_action.setIcon(icon_mgr.get_icon("delete"))

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return contextual actions and catalog selector for the 76px Ribbon."""
        return list(self._ribbon_items)

    def get_dock_widget(self) -> QWidget | None:
        """Return the 280px Right Properties Dock panel."""
        return self.properties_panel

    def is_dirty(self) -> bool:
        """Return True if the circuit has unsaved modifications."""
        return self._dirty

    def _activate_select_tool(self) -> None:
        self.select_tool_action.setChecked(True)
        self.pan_tool_action.setChecked(False)
        self.canvas.set_pan_mode(False)

    def _activate_pan_tool(self) -> None:
        self.pan_tool_action.setChecked(True)
        self.select_tool_action.setChecked(False)
        self.canvas.set_pan_mode(True)

    def _toggle_snap_pieces(self, checked: bool) -> None:
        self.scene.snap_enabled = checked

    def fit_view(self) -> None:
        """Fit all placed track pieces within the canvas viewport, or reset zoom if empty."""
        items_rect = self.scene.itemsBoundingRect()
        if items_rect.isNull() or items_rect.isEmpty():
            self.canvas.reset_zoom()
            return
        self.canvas.fitInView(
            items_rect.adjusted(-40.0, -40.0, 40.0, 40.0),
            Qt.AspectRatioMode.KeepAspectRatio,
        )

    def add_selected_catalog_piece(self) -> str:
        """Add an instance of the currently selected catalog piece onto the canvas."""
        piece_type = self.catalog_combo.currentData()
        if not isinstance(piece_type, TrackPieceType):
            piece_type = TrackPieceType.STRAIGHT_STANDARD

        # Place near the last open port if one exists, otherwise at origin
        pieces = self._track_engine.get_all_pieces()
        if pieces:
            last_piece = pieces[-1]
            port1 = last_piece.get_port_pose(1)
            piece_id = self._track_engine.add_piece(
                piece_type=piece_type,
                x=port1.x,
                y=port1.y,
                angle=port1.travel_angle_deg,
            )
            self._track_engine.connect_pieces(last_piece.piece_id, 1, piece_id, 0)
            return piece_id

        return self._track_engine.add_piece(piece_type=piece_type, x=0.0, y=0.0, angle=0.0)

    def _get_selected_piece_ids(self) -> list[str]:
        return [
            item.piece_id for item in self.scene.selectedItems() if isinstance(item, TrackPieceItem)
        ]

    def rotate_selected(self, delta_deg: float) -> int:
        """Rotate all selected pieces by ``delta_deg`` degrees."""
        rotated = 0
        for piece_id in self._get_selected_piece_ids():
            piece = self._track_engine.get_piece(piece_id)
            if piece is not None:
                self._track_engine.move_piece(
                    piece_id,
                    piece.x,
                    piece.y,
                    piece.angle + delta_deg,
                )
                rotated += 1
        return rotated

    def delete_selected(self) -> int:
        """Remove all currently selected pieces from the circuit."""
        deleted = 0
        for piece_id in self._get_selected_piece_ids():
            if self._track_engine.remove_piece(piece_id):
                deleted += 1
        return deleted

    def clear_all(self) -> None:
        """Clear all pieces from the circuit."""
        self._track_engine.clear_circuit()

    def run_validation(self) -> dict[str, Any]:
        """Run circuit validation and update the properties dock indicator."""
        result = self._track_engine.validate_circuit()
        self._last_validation = result
        self.properties_panel.update_circuit_stats(result)
        return result

    def _on_selection_changed(self) -> None:
        selected_ids = self._get_selected_piece_ids()
        if len(selected_ids) == 1:
            piece = self._track_engine.get_piece(selected_ids[0])
            self.properties_panel.update_selected_piece(piece)
        else:
            self.properties_panel.update_selected_piece(None)

    def _on_circuit_updated(self, payload: dict[str, Any]) -> None:
        validation = payload.get("validation")
        if isinstance(validation, dict):
            self._last_validation = validation
        self._refresh_from_engine(mark_dirty=not self._suppress_dirty)

    def _refresh_from_engine(self, mark_dirty: bool) -> None:
        pieces = self._track_engine.get_all_pieces()
        self.scene.sync_pieces(pieces)
        validation = self._last_validation or self._track_engine.validate_circuit()
        self.properties_panel.update_circuit_stats(validation)
        self._on_selection_changed()
        if mark_dirty:
            self._dirty = True

    @staticmethod
    def default_tracks_dir() -> Path:
        """Return the default tracks document directory ``~/.slotforge/documents/tracks/``."""
        tracks_dir = paths.get_documents_dir() / "tracks"
        tracks_dir.mkdir(parents=True, exist_ok=True)
        return tracks_dir

    def save_document(self, path: Path) -> bool:
        """Serialize the active track layout to a JSON file and reset dirty state."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = self._track_engine.export_circuit()
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            self._dirty = False
            return True
        except OSError:
            return False

    def load_document(self, path: Path) -> bool:
        """Load a track layout from a JSON file and reset dirty state."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False

        if not isinstance(raw, dict):
            return False

        self._suppress_dirty = True
        try:
            loaded = self._track_engine.import_circuit(raw)
        finally:
            self._suppress_dirty = False

        if loaded:
            self._dirty = False
        return loaded
