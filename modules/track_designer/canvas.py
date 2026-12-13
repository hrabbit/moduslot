"""Interactive 2D CAD layout canvas for the Track Designer module."""

from __future__ import annotations

import contextlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import QByteArray, QMimeData, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QUndoStack,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPolygonItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsView,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from modules.parts_manager.geometry import geometry_from_dict
from modules.track_designer.commands import (
    DeletePartsCommand,
    FlipPartCommand,
    MovePartsCommand,
    PastePartsCommand,
    PlacePartCommand,
    RotatePartsCommand,
)
from modules.track_designer.engine import (
    DEFAULT_GRID_SPACING_MM,
    GhostPreview,
    TrackDesignerEngine,
)
from modules.track_designer.gap_indicator import (
    GAP_HIGHLIGHT_MAX_MM,
    GapIndicatorItem,
)
from modules.track_designer.health import (
    CircuitHealthState,
    FlowDirectionState,
    TrackModeState,
    compute_piece_forward_vector,
)
from modules.track_designer.io_marker import IoMarkerItem
from modules.track_designer.models import (
    OpenPortInfo,
    PlacedPiece,
    TrackHead,
    transform_local_point,
)
from modules.track_designer.power import (
    BoosterTapRecommendation,
    PowerSimulationResult,
)
from modules.track_designer.rotation_handle import (
    RotationHandleGeometry,
    compute_orbit_angle_deg,
    compute_rotation_handle_geometry,
    draw_rotation_handle,
    hit_test_rotation_handle,
    rotate_point_around,
)
from modules.track_designer.ruler_overlay import (
    DEFAULT_RULER_ACCENT,
    RulerOverlayItem,
    format_distance,
)
from modules.track_designer.ruler_tool import RulerTool, ToolMode
from modules.track_designer.snap_indicator import SnapIndicatorItem
from modules.track_designer.snapping import TerminalSnapCandidate
from modules.track_designer.space_selector import (
    SpaceUnderlayData,
    load_space_underlay,
    point_inside_space,
)
from moduslot.core.graphics import create_optimal_viewport
from moduslot.core.i18n import get_i18n
from moduslot.core.io_discovery import IoDiscoveryRegistry, get_io_registry
from moduslot.core.theme import ThemeManager, get_theme_manager

MIME_TYPE_MODUSLOT_PART = "application/x-moduslot-part"
MIME_TYPE_MODUSLOT_TRACK = "application/x-moduslot-track"


def _extract_part_mime_bytes(mime: QMimeData | None) -> bytes | None:
    """Return raw part MIME bytes from ``application/x-moduslot-part``."""
    if mime is None or not mime.hasFormat(MIME_TYPE_MODUSLOT_PART):
        return None
    return bytes(mime.data(MIME_TYPE_MODUSLOT_PART).data())


def _extract_track_mime_bytes(mime: QMimeData | None) -> bytes | None:
    """Return raw track MIME bytes from ``application/x-moduslot-track``."""
    if mime is None or not mime.hasFormat(MIME_TYPE_MODUSLOT_TRACK):
        return None
    return bytes(mime.data(MIME_TYPE_MODUSLOT_TRACK).data())


_SCENE_EXTENT = 25000.0
_MIN_ZOOM = 0.04
_MAX_ZOOM = 12.0
_PORT_CONTEXT_HIT_RADIUS_MM = 35.0
_DEFAULT_EMPTY_FIT_RECT = QRectF(-500.0, -500.0, 1000.0, 1000.0)
_DRAG_THRESHOLD_PX = 3.0
_GAP_PULSE_INTERVAL_MS = 80
_GAP_PULSE_MAX_TICKS = 30
_GAP_PULSE_REST_PHASE = 0.25
CIRCUIT_ANALYSIS_DEBOUNCE_MS = 150

# Immutable paint resources shared by every piece paint pass (no per-frame allocation)
_ASPHALT_BRUSH = QBrush(QColor("#2B2B2B"))
_PIECE_BORDER_COLOR = QColor("#4B5563")
_RAIL_PEN = QPen(QColor("#CBD5E1"), 2.4)
_CENTER_PEN = QPen(QColor("#E5E7EB"), 2.6, Qt.PenStyle.DashLine)
_TERMINAL_PIN_BRUSH = QBrush(QColor("#38BDF8"))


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
    num_samples: int = 48,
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

    min_steps = 48 if geom_raw.get("type") in ("cubic_bezier", "composite") else 2
    steps = max(min_steps, num_samples)
    for idx in range(steps):
        t = idx / (steps - 1)
        pt = evaluator.point_at(t)
        nrm = evaluator.normal_at(t)
        center.append((pt.x, pt.y))
        left_rail.append((pt.x + nrm.dx * half_inset, pt.y + nrm.dy * half_inset))
        right_rail.append((pt.x - nrm.dx * half_inset, pt.y - nrm.dy * half_inset))
    return center, left_rail, right_rail


def _world_polygon_for_piece(
    piece: PlacedPiece,
    part_def: dict[str, Any],
    *,
    offset: tuple[float, float] = (0.0, 0.0),
) -> QPolygonF:
    """Return the transformed world-space ``QPolygonF`` for ``piece``."""
    pts = _extract_boundary_points(part_def)
    if not pts:
        return QPolygonF()
    ox, oy = offset
    return QPolygonF(
        [QPointF(wx + ox, wy + oy) for wx, wy in (piece.world_point(lx, ly) for lx, ly in pts)]
    )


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
    """Decode ``application/x-moduslot-part`` JSON payload."""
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


@dataclass(frozen=True)
class SlotRenderPaths:
    """Pre-built world-space conductor rail and centerline paths for one guide slot."""

    slot_id: str
    rail_paths: tuple[QPainterPath, ...]
    center_path: QPainterPath | None


@dataclass(frozen=True)
class PieceRenderGeometry:
    """Pre-computed world-space vector geometry used to paint a placed track piece.

    Building this geometry (slot curve sampling and world transforms) is the expensive
    part of piece rendering, so it is computed once per geometry change and reused by
    every subsequent ``paint()`` call, keeping repaints during zoom/pan allocation-light.
    """

    polygon: QPolygonF
    slots: tuple[SlotRenderPaths, ...]


def _polyline_world_path(piece: PlacedPiece, pts: list[tuple[float, float]]) -> QPainterPath:
    path = QPainterPath()
    first = piece.world_point(*pts[0])
    path.moveTo(first[0], first[1])
    for lx, ly in pts[1:]:
        wx, wy = piece.world_point(lx, ly)
        path.lineTo(wx, wy)
    return path


def build_piece_render_geometry(
    piece: PlacedPiece, part_def: dict[str, Any]
) -> PieceRenderGeometry:
    """Return the pre-built ``PieceRenderGeometry`` for ``piece``."""
    polygon = _world_polygon_for_piece(piece, part_def)
    if polygon.isEmpty():
        return PieceRenderGeometry(polygon=polygon, slots=())
    slots_raw = part_def.get("slots", [])
    slot_paths: list[SlotRenderPaths] = []
    if isinstance(slots_raw, list):
        for idx, slot in enumerate(slots_raw):
            if not isinstance(slot, dict):
                continue
            slot_id = str(slot.get("slot_id") or f"SLOT_{idx}")
            center_pts, left_pts, right_pts = _sample_slot_polylines(slot, num_samples=48)
            rails = tuple(
                _polyline_world_path(piece, rail_pts)
                for rail_pts in (left_pts, right_pts)
                if len(rail_pts) >= 2
            )
            center = _polyline_world_path(piece, center_pts) if len(center_pts) >= 2 else None
            slot_paths.append(
                SlotRenderPaths(slot_id=slot_id, rail_paths=rails, center_path=center)
            )
    return PieceRenderGeometry(polygon=polygon, slots=tuple(slot_paths))


def _piece_geometry_key(piece: PlacedPiece) -> tuple[str, float, float, float, bool]:
    """Return a snapshot key identifying the world-space geometry of ``piece``."""
    return (
        piece.part_number,
        float(piece.position[0]),
        float(piece.position[1]),
        float(piece.rotation_deg),
        bool(piece.is_flipped),
    )


class TrackPieceGraphicsItem(QGraphicsItem):
    """Selectable, movable ``QGraphicsItem`` representing a placed track piece.

    Rendering contract (Task 84):
      * ``paint()``, ``boundingRect()`` and ``shape()`` are pure: they never call
        ``prepareGeometryChange()``, ``update()`` or touch the scene.
      * All vector geometry is pre-built in :meth:`sync_geometry`, which only invalidates
        the item when its world geometry or open-terminal pins actually change.
      * Item pixmap caching is disabled (``NoCache``). ``ItemCoordinateCache`` allocates
        one mm-resolution pixmap per piece inside the 10 MB global ``QPixmapCache``; as
        soon as a layout exceeds that budget every frame evicts and re-renders every
        piece pixmap, pegging a CPU core at 100%. Painting the pre-built paths directly
        is cheaper, resolution-independent and has a constant memory footprint.
    """

    def __init__(
        self,
        piece: PlacedPiece,
        part_def: dict[str, Any],
        canvas: TrackCanvas,
    ) -> None:
        super().__init__()
        self._instance_id = piece.instance_id
        self._piece = piece
        self._part_def = part_def
        self._canvas = canvas
        self._geometry_key = _piece_geometry_key(piece)
        self._render_geometry = build_piece_render_geometry(piece, part_def)
        self._world_poly = self._render_geometry.polygon
        self._shape_path = self._build_shape_path(self._world_poly)
        self._bounding_rect = self._compute_bounding_rect(self._world_poly)
        self._open_terminal_positions = self._compute_open_terminal_positions()

        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        )
        self.setCacheMode(QGraphicsItem.CacheMode.NoCache)
        self.setZValue(float(piece.z_index))

    @staticmethod
    def _build_shape_path(poly: QPolygonF) -> QPainterPath:
        path = QPainterPath()
        if not poly.isEmpty():
            path.addPolygon(poly)
            path.closeSubpath()
        return path

    @staticmethod
    def _compute_bounding_rect(poly: QPolygonF) -> QRectF:
        if poly.isEmpty():
            return QRectF()
        return poly.boundingRect().adjusted(-40.0, -40.0, 40.0, 40.0)

    def _compute_open_terminal_positions(self) -> tuple[tuple[float, float], ...]:
        terminals = self._canvas.engine.graph.get_open_terminals(self._instance_id, self._part_def)
        return tuple((float(t.world_pos[0]), float(t.world_pos[1])) for t in terminals)

    @property
    def instance_id(self) -> str:
        """Return the ``PlacedPiece.instance_id`` represented by this item."""
        return self._instance_id

    @property
    def render_geometry(self) -> PieceRenderGeometry:
        """Return the pre-built world-space ``PieceRenderGeometry``."""
        return self._render_geometry

    @property
    def open_terminal_positions(self) -> tuple[tuple[float, float], ...]:
        """Return cached world positions of unconnected Layer 2 terminal pins."""
        return self._open_terminal_positions

    def sync_geometry(self, piece: PlacedPiece, part_def: dict[str, Any]) -> bool:
        """Refresh cached geometry from ``piece``; return True when geometry changed.

        ``prepareGeometryChange()`` is only issued when the piece's world geometry really
        changed, and ``update()`` only when something visible changed, so unrelated
        circuit edits never invalidate untouched pieces.
        """
        key = _piece_geometry_key(piece)
        geometry_changed = key != self._geometry_key or (
            part_def is not self._part_def and part_def != self._part_def
        )
        self._piece = piece
        self._part_def = part_def
        if geometry_changed:
            self.prepareGeometryChange()
            self._geometry_key = key
            self._render_geometry = build_piece_render_geometry(piece, part_def)
            self._world_poly = self._render_geometry.polygon
            self._shape_path = self._build_shape_path(self._world_poly)
            self._bounding_rect = self._compute_bounding_rect(self._world_poly)
        if not self.pos().isNull():
            self.setPos(0.0, 0.0)
        z_value = float(piece.z_index)
        if self.zValue() != z_value:
            self.setZValue(z_value)
        terminals = self._compute_open_terminal_positions()
        terminals_changed = terminals != self._open_terminal_positions
        self._open_terminal_positions = terminals
        if geometry_changed or terminals_changed:
            self.update()
        return geometry_changed

    @override
    def boundingRect(self) -> QRectF:
        return QRectF(self._bounding_rect)

    @override
    def shape(self) -> QPainterPath:
        return self._shape_path

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        self._canvas.paint_piece_geometry(
            painter,
            self._instance_id,
            self._render_geometry,
            self._open_terminal_positions,
            is_selected=(self._instance_id in self._canvas.engine.selected_piece_ids),
            tokens=self._canvas.theme_tokens,
        )

    @override
    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._canvas.engine.select_connected_island(self._instance_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


PlacedTrackItem = TrackPieceGraphicsItem


class TrackCanvas(QGraphicsView):
    """Interactive 2D CAD canvas for rendering, selecting, moving, and rotating track circuits."""

    grid_toggled = Signal(bool)
    zoom_changed = Signal(float)
    tool_mode_changed = Signal(object)
    measurement_status_changed = Signal(str)

    def __init__(
        self,
        engine: TrackDesignerEngine,
        theme_manager: ThemeManager | None = None,
        undo_stack: QUndoStack | None = None,
        grid_spacing_mm: float = DEFAULT_GRID_SPACING_MM,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackCanvas")
        self._engine = engine
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        # Design tokens are resolved once and refreshed on ``theme_changed``: resolving them
        # rescans the user themes directory on disk, which must never happen per paint.
        self._theme_tokens: dict[str, str] = self._theme_manager.get_tokens()
        self._undo_stack: QUndoStack | None = None
        self.set_undo_stack(undo_stack)

        self._scene = QGraphicsScene(
            -_SCENE_EXTENT,
            -_SCENE_EXTENT,
            _SCENE_EXTENT * 2.0,
            _SCENE_EXTENT * 2.0,
            self,
        )
        self.setScene(self._scene)

        # Enable GPU-accelerated OpenGL 2D rendering with 4x MSAA + VSync when supported;
        # otherwise keep the default Qt software viewport to avoid QRhiGles2 failures.
        viewport = create_optimal_viewport(prefer_opengl=True, samples=4)
        if viewport is not None:
            self.setViewport(viewport)

        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setOptimizationFlags(
            QGraphicsView.OptimizationFlag.DontSavePainterState
            | QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing
        )
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._show_grid: bool = True
        self._grid_spacing_mm: float = max(5.0, float(grid_spacing_mm))
        self._panning: bool = False
        self._space_pressed: bool = False
        self._pan_last_pos: QPointF | None = None

        # Scene item registries synced with TrackCircuitGraph and active snap candidates
        self._piece_items: dict[str, TrackPieceGraphicsItem] = {}
        self._io_marker_items: dict[str, IoMarkerItem] = {}
        self._io_registry: IoDiscoveryRegistry = get_io_registry()
        self._io_registry.io_event_received.connect(self._on_io_event_received)
        self._snap_indicator_items: list[SnapIndicatorItem] = []

        # Visual open-circuit gap highlighter & electrical power overlay state
        self._gap_indicator_item: GapIndicatorItem | None = None
        # The gap beacon pulse is a *bounded* attention animation: it runs for
        # ``_GAP_PULSE_MAX_TICKS`` frames and then rests, so an open circuit never keeps
        # the event loop (and a CPU core) busy while the user is idle.
        self._gap_pulse_phase: float = 0.0
        self._gap_pulse_ticks_remaining: int = 0
        self._gap_pulse_timer = QTimer(self)
        self._gap_pulse_timer.setInterval(_GAP_PULSE_INTERVAL_MS)
        self._gap_pulse_timer.timeout.connect(self._on_gap_pulse_tick)

        # Trailing-edge debounce for heavy circuit health / power analysis so bursts of
        # edits (placement, paste, undo storms) never run the solvers on every change.
        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(CIRCUIT_ANALYSIS_DEBOUNCE_MS)
        self._analysis_timer.timeout.connect(self._run_deferred_circuit_analysis)
        self._power_overlay_enabled: bool = False
        self._power_simulation: PowerSimulationResult | None = None

        # Group drag state
        self._dragging_pieces: bool = False
        self._drag_press_view_pos: QPointF | None = None
        self._drag_start_scene_pos: QPointF | None = None
        self._drag_piece_ids: list[str] = []
        self._drag_delta: tuple[float, float] = (0.0, 0.0)
        self._drag_snap_match: TerminalSnapCandidate | None = None

        # Rubber-band selection state
        self._rubber_banding: bool = False
        self._rubber_band_origin_scene: QPointF | None = None
        self._rubber_band_rect_scene: QRectF | None = None
        self._rubber_band_additive: bool = False
        self._rubber_band_initial_selection: set[str] = set()

        # Rotation handle & properties ghost preview state
        self._rotating_handle: bool = False
        self._rotation_pivot: QPointF | None = None
        self._rotation_start_scene_pos: QPointF | None = None
        self._rotation_preview_delta_deg: float | None = None

        # Clipboard & Space boundary underlay state
        self._clipboard: dict[str, Any] | None = None
        self._space_underlay: SpaceUnderlayData | None = None
        self._space_underlay_items: list[QGraphicsPolygonItem] = []
        self._space_hole_items: list[QGraphicsPolygonItem] = []
        self._overhanging_piece_ids: set[str] = set()
        self._flow_state: FlowDirectionState = FlowDirectionState()
        self._prev_conflict_ids: frozenset[str] = frozenset()
        self._mode_state: TrackModeState = TrackModeState()
        self._prev_mode_conflict_ids: frozenset[str] = frozenset()

        # Interactive CAD Ruler / Measurement Tool state
        self._tool_mode: ToolMode = ToolMode.SELECT
        self._ruler_tool: RulerTool = RulerTool()
        self._ruler_overlay: RulerOverlayItem | None = None

        # Initial scale: 0.35 px/mm so standard 345mm straights are crisp and readable
        self.scale(0.35, 0.35)
        self.centerOn(0.0, 0.0)

        self._engine.circuit_changed.connect(self._sync_scene_items)
        self._engine.track_head_changed.connect(self._schedule_redraw)
        self._engine.selection_changed.connect(self._sync_selection_state)
        self._engine.ghost_preview_changed.connect(self._on_ghost_preview_changed)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

        self._rebuild_background_grid_brush()
        self._sync_scene_items()

    # ------------------------------------------------------------------
    # Public Configuration & Navigation API
    # ------------------------------------------------------------------
    @property
    def engine(self) -> TrackDesignerEngine:
        """Return the bound ``TrackDesignerEngine``."""
        return self._engine

    @property
    def theme_manager(self) -> ThemeManager:
        """Return the bound ``ThemeManager``."""
        return self._theme_manager

    @property
    def theme_tokens(self) -> dict[str, str]:
        """Return the cached design token dictionary used by all paint passes."""
        return self._theme_tokens

    @property
    def undo_stack(self) -> QUndoStack | None:
        """Return the bound ``QUndoStack``, if any."""
        return self._undo_stack

    def set_undo_stack(self, undo_stack: QUndoStack | None) -> None:
        """Bind or clear the ``QUndoStack`` used for canvas edit commands."""
        if self._undo_stack is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._undo_stack.indexChanged.disconnect(self._on_undo_stack_index_changed)
        self._undo_stack = undo_stack
        if self._undo_stack is not None:
            self._undo_stack.indexChanged.connect(self._on_undo_stack_index_changed)

    def _on_undo_stack_index_changed(self, _index: int) -> None:
        """Reconcile circuit topology after any undo/redo stack transition."""
        if self._engine.reconcile_topology() > 0:
            self._engine.circuit_changed.emit()

    @property
    def piece_items(self) -> dict[str, TrackPieceGraphicsItem]:
        """Return the live ``instance_id -> TrackPieceGraphicsItem`` scene mapping."""
        return self._piece_items

    @property
    def flow_state(self) -> FlowDirectionState:
        """Return the latest resolved ``FlowDirectionState`` for the canvas."""
        return self._flow_state

    @property
    def flow_arrow_instance_ids(self) -> tuple[str, ...]:
        """Return all start-grid/powerbase instance IDs displaying flow arrows."""
        return self._flow_state.anchor_instance_ids

    @property
    def conflicting_flow_piece_ids(self) -> frozenset[str]:
        """Return instance IDs currently highlighted for directional conflicts."""
        return self._flow_state.conflicting_instance_ids

    @property
    def mode_state(self) -> TrackModeState:
        """Return the latest resolved ``TrackModeState`` for the canvas."""
        return self._mode_state

    @property
    def conflicting_mode_piece_ids(self) -> frozenset[str]:
        """Return instance IDs currently highlighted for analog/digital mode conflicts."""
        return self._mode_state.conflicting_instance_ids

    @property
    def snap_indicator_items(self) -> list[SnapIndicatorItem]:
        """Return all active Layer 2 ``SnapIndicatorItem`` scene items."""
        return list(self._snap_indicator_items)

    @property
    def gap_indicator_item(self) -> GapIndicatorItem | None:
        """Return the active open-circuit ``GapIndicatorItem``, or ``None``."""
        return self._gap_indicator_item

    @property
    def power_overlay_enabled(self) -> bool:
        """Return True when the electrical voltage drop heatmap overlay is active."""
        return self._power_overlay_enabled

    @property
    def power_simulation(self) -> PowerSimulationResult | None:
        """Return the latest ``PowerSimulationResult`` cached for overlay rendering."""
        return self._power_simulation

    def set_power_overlay_enabled(self, enabled: bool) -> None:
        """Enable or disable the Layer 3 electrical power heatmap overlay."""
        flag = bool(enabled)
        if self._power_overlay_enabled == flag:
            return
        self._power_overlay_enabled = flag
        self._sync_power_overlay()
        for item in self._piece_items.values():
            item.update()
        self.viewport().update()

    def _on_gap_pulse_tick(self) -> None:
        if not shiboken6.isValid(self) or not self.isVisible():
            if shiboken6.isValid(self._gap_pulse_timer):
                self._gap_pulse_timer.stop()
            return
        if self._gap_indicator_item is None or not shiboken6.isValid(self._gap_indicator_item):
            self._gap_pulse_timer.stop()
            return
        self._gap_pulse_ticks_remaining -= 1
        if self._gap_pulse_ticks_remaining <= 0:
            self._gap_pulse_timer.stop()
            self._gap_pulse_phase = _GAP_PULSE_REST_PHASE
        else:
            self._gap_pulse_phase = (self._gap_pulse_phase + 0.05) % 1.0
        self._gap_indicator_item.set_pulse_phase(self._gap_pulse_phase)

    @property
    def gap_pulse_active(self) -> bool:
        """Return True while the bounded gap beacon pulse animation is running."""
        return shiboken6.isValid(self._gap_pulse_timer) and self._gap_pulse_timer.isActive()

    def start_gap_pulse(self) -> bool:
        """Run one bounded pulse burst on the active gap indicator; return True if started."""
        if self._gap_indicator_item is None or not self.isVisible():
            return False
        self._gap_pulse_ticks_remaining = _GAP_PULSE_MAX_TICKS
        self._gap_pulse_timer.start()
        return True

    def _clear_gap_indicator(self) -> None:
        if shiboken6.isValid(self._gap_pulse_timer):
            self._gap_pulse_timer.stop()
        if self._gap_indicator_item is not None:
            if (
                shiboken6.isValid(self._gap_indicator_item)
                and self._gap_indicator_item.scene() is self._scene
            ):
                self._scene.removeItem(self._gap_indicator_item)
            self._gap_indicator_item = None

    @override
    def hideEvent(self, event: Any) -> None:
        if shiboken6.isValid(self._gap_pulse_timer):
            self._gap_pulse_timer.stop()
        super().hideEvent(event)

    def _sync_gap_indicator(self) -> None:
        report = self._engine.evaluate_circuit_health()
        if (
            report.state == CircuitHealthState.OPEN_CIRCUIT
            and report.gap_pair is not None
            and report.gap_mm <= GAP_HIGHLIGHT_MAX_MM
        ):
            pa, pb = report.gap_pair
            self._clear_gap_indicator()
            indicator = GapIndicatorItem(pa, pb, report.gap_mm, report.angle_deflection_deg)
            self._gap_pulse_phase = _GAP_PULSE_REST_PHASE
            indicator.set_pulse_phase(self._gap_pulse_phase)
            self._scene.addItem(indicator)
            self._gap_indicator_item = indicator
            self.start_gap_pulse()
        else:
            self._clear_gap_indicator()

    def _sync_power_overlay(self) -> None:
        if self._power_overlay_enabled:
            self._power_simulation = self._engine.evaluate_power_distribution()
        else:
            self._power_simulation = None

    def locate_gap(self) -> bool:
        """Center and zoom the viewport onto the active open circuit gap."""
        report = self._engine.evaluate_circuit_health()
        if report.is_closed or report.gap_midpoint is None:
            return False
        mx, my = report.gap_midpoint
        target = QPointF(mx, my)
        current_zoom = self.zoom_factor
        desired_zoom = 0.65
        if current_zoom < desired_zoom:
            factor = desired_zoom / max(current_zoom, 1e-4)
            self.scale(factor, factor)
        self.centerOn(target)
        self.start_gap_pulse()
        self.viewport().update()
        return True

    @property
    def tool_mode(self) -> ToolMode:
        """Return the active interactive canvas ``ToolMode`` (``SELECT`` or ``MEASURE``)."""
        return self._tool_mode

    @property
    def ruler_tool(self) -> RulerTool:
        """Return the CAD ``RulerTool`` controller."""
        return self._ruler_tool

    @property
    def ruler_overlay(self) -> RulerOverlayItem | None:
        """Return the active ``RulerOverlayItem`` on the scene, or ``None``."""
        return self._ruler_overlay

    def _default_cursor_for_mode(self) -> Qt.CursorShape:
        if self._space_pressed:
            return Qt.CursorShape.OpenHandCursor
        if self._tool_mode == ToolMode.MEASURE:
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    def _apply_mode_cursor(self) -> None:
        cursor = self._default_cursor_for_mode()
        self.setCursor(cursor)
        self.viewport().setCursor(cursor)

    def _ensure_ruler_overlay(self) -> RulerOverlayItem:
        if self._ruler_overlay is None:
            accent = self._theme_tokens.get("accent_primary", DEFAULT_RULER_ACCENT)
            self._ruler_overlay = RulerOverlayItem(accent_color=accent)
            self._scene.addItem(self._ruler_overlay)
        elif self._ruler_overlay.scene() is not self._scene:
            self._scene.addItem(self._ruler_overlay)
        return self._ruler_overlay

    def _sync_ruler_overlay(self) -> None:
        origin = self._ruler_tool.origin
        target = self._ruler_tool.target
        last_snap = self._ruler_tool.last_snap

        if origin is not None and target is not None:
            overlay = self._ensure_ruler_overlay()
            overlay.set_points(origin, target)
            if last_snap is not None and last_snap.snapped:
                overlay.set_snap_indicator(last_snap.point, last_snap.source)
            else:
                overlay.set_snap_indicator(None)
            self.measurement_status_changed.emit(self._ruler_tool.status_text())
        elif self._tool_mode == ToolMode.MEASURE:
            if last_snap is not None and last_snap.snapped:
                overlay = self._ensure_ruler_overlay()
                overlay.set_points(None, None)
                overlay.set_snap_indicator(last_snap.point, last_snap.source)
            elif self._ruler_overlay is not None:
                self._ruler_overlay.clear()
            if last_snap is not None:
                pt = last_snap.point
                x_txt = format_distance(pt.x())
                y_txt = format_distance(pt.y())
                self.measurement_status_changed.emit(f"📏 X: {x_txt} | Y: {y_txt}")
        self.viewport().update()

    def clear_ruler_measurement(self) -> None:
        """Clear any active or pinned ruler measurement and remove its scene overlay."""
        self._ruler_tool.cancel()
        if self._ruler_overlay is not None:
            if self._ruler_overlay.scene() is self._scene:
                self._scene.removeItem(self._ruler_overlay)
            self._ruler_overlay = None
        self.measurement_status_changed.emit("")
        self.viewport().update()

    def set_tool_mode(self, mode: ToolMode) -> None:
        """Switch canvas interaction mode between ``ToolMode.SELECT`` and ``ToolMode.MEASURE``."""
        if not isinstance(mode, ToolMode):
            mode = ToolMode(str(mode))
        if mode == self._tool_mode:
            self._apply_mode_cursor()
            return

        self._tool_mode = mode
        if mode == ToolMode.MEASURE:
            self._dragging_pieces = False
            self._drag_press_view_pos = None
            self._drag_start_scene_pos = None
            self._rubber_banding = False
            self._rotating_handle = False
            self._ensure_ruler_overlay()
            self._apply_mode_cursor()
        else:
            self.clear_ruler_measurement()
            self._apply_mode_cursor()

        self.tool_mode_changed.emit(self._tool_mode)
        self.viewport().update()

    def cancel_ruler_mode(self) -> None:
        """Cancel any active/pinned measurement and return to ``ToolMode.SELECT``."""
        self.clear_ruler_measurement()
        if self._tool_mode != ToolMode.SELECT:
            self.set_tool_mode(ToolMode.SELECT)

    @property
    def space_underlay(self) -> SpaceUnderlayData | None:
        """Return the active Space boundary underlay data, or ``None``."""
        return self._space_underlay

    @property
    def space_underlay_items(self) -> list[QGraphicsPolygonItem]:
        """Return the scene ``QGraphicsPolygonItem``s representing the active Space underlay."""
        return list(self._space_underlay_items)

    @property
    def overhanging_piece_ids(self) -> frozenset[str]:
        """Return ``instance_id``s of pieces overhanging the active Space boundary."""
        return frozenset(self._overhanging_piece_ids)

    def _clear_space_underlay_items(self) -> None:
        """Remove all Space boundary and cutout ``QGraphicsPolygonItem``s from the scene."""
        for item in self._space_underlay_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._space_underlay_items.clear()
        for item in self._space_hole_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._space_hole_items.clear()

    def _style_space_underlay_items(self) -> None:
        """Apply theme-derived fill and dashed border pens to active Space underlay items."""
        tokens = self._theme_tokens
        fill_color = QColor(tokens.get("bg_surface", "#111827"))
        fill_color.setAlpha(51)  # ~20% alpha
        border_color = QColor(tokens.get("accent_electric", tokens.get("border_subtle", "#38BDF8")))
        border_color.setAlpha(185)
        outer_pen = QPen(border_color, 2.0, Qt.PenStyle.DashLine)
        outer_pen.setCosmetic(True)
        outer_brush = QBrush(fill_color)

        for item in self._space_underlay_items:
            item.setBrush(outer_brush)
            item.setPen(outer_pen)

        hole_fill = QColor(tokens.get("bg_canvas", "#0B0F19"))
        hole_fill.setAlpha(210)
        hole_border = QColor("#F59E0B")
        hole_border.setAlpha(180)
        hole_pen = QPen(hole_border, 1.6, Qt.PenStyle.DotLine)
        hole_pen.setCosmetic(True)
        hole_brush = QBrush(hole_fill)

        for item in self._space_hole_items:
            item.setBrush(hole_brush)
            item.setPen(hole_pen)

    def _rebuild_space_underlay_items(self) -> None:
        """Instantiate ``QGraphicsPolygonItem``s at ``Z = -1000`` for the active Space underlay."""
        self._clear_space_underlay_items()
        if self._space_underlay is None or not self._space_underlay.is_valid:
            return

        for poly_pts in self._space_underlay.outer_polygons:
            qpoly = QPolygonF([QPointF(x, y) for x, y in poly_pts])
            poly_item = QGraphicsPolygonItem(qpoly)
            poly_item.setZValue(-1000.0)
            poly_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self._scene.addItem(poly_item)
            self._space_underlay_items.append(poly_item)

        for hole_pts in self._space_underlay.hole_polygons:
            qhole = QPolygonF([QPointF(x, y) for x, y in hole_pts])
            hole_item = QGraphicsPolygonItem(qhole)
            hole_item.setZValue(-999.5)
            hole_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self._scene.addItem(hole_item)
            self._space_hole_items.append(hole_item)

        self._style_space_underlay_items()

    def set_space_underlay_data(self, underlay: SpaceUnderlayData | None) -> bool:
        """Apply an in-memory ``SpaceUnderlayData`` directly onto the canvas."""
        if underlay is None or not underlay.is_valid:
            self._space_underlay = None
            self._clear_space_underlay_items()
            self._overhanging_piece_ids.clear()
            self.viewport().update()
            return underlay is None
        self._space_underlay = underlay
        self._rebuild_space_underlay_items()
        self._recompute_space_overhangs()
        self._sync_gap_indicator()
        self._sync_power_overlay()
        self.viewport().update()
        return True

    def set_space_underlay(self, space_path: Path | None) -> bool:
        """Load and render a Space boundary underlay, or clear when ``space_path`` is None."""
        if space_path is None:
            self._space_underlay = None
            self._clear_space_underlay_items()
            self._overhanging_piece_ids.clear()
            self.viewport().update()
            return True
        loaded = load_space_underlay(space_path)
        if loaded is None or not loaded.is_valid:
            self._space_underlay = None
            self._clear_space_underlay_items()
            self._overhanging_piece_ids.clear()
            self.viewport().update()
            return False
        self._space_underlay = loaded
        self._rebuild_space_underlay_items()
        self._recompute_space_overhangs()
        self._sync_gap_indicator()
        self._sync_power_overlay()
        self.viewport().update()
        return True

    def _recompute_space_overhangs(self) -> None:
        """Detect placed track pieces extending outside the active Space boundary."""
        prev_overhangs = set(self._overhanging_piece_ids)
        self._overhanging_piece_ids.clear()
        if self._space_underlay is not None and self._space_underlay.is_valid:
            for piece in self._engine.graph.all_pieces():
                part_def = self._engine.get_part_definition(piece.part_number)
                if part_def is None:
                    continue
                pts = _extract_boundary_points(part_def)
                if not pts:
                    continue
                for lx, ly in pts:
                    wx, wy = piece.world_point(lx, ly)
                    if not point_inside_space(wx, wy, self._space_underlay):
                        self._overhanging_piece_ids.add(piece.instance_id)
                        break
        changed_ids = prev_overhangs ^ self._overhanging_piece_ids
        for iid in changed_ids:
            item = self._piece_items.get(iid)
            if item is not None:
                item.update()

    def copy_selected_parts(self) -> bool:
        """Copy selected track pieces and internal connections to internal & system clipboard."""
        payload = self._engine.serialize_pieces_for_clipboard()
        if payload is None:
            return False
        self._clipboard = payload
        sys_clipboard = QApplication.clipboard()
        if sys_clipboard is not None:
            mime = QMimeData()
            mime.setData(
                MIME_TYPE_MODUSLOT_TRACK,
                QByteArray(json.dumps(payload).encode("utf-8")),
            )
            sys_clipboard.setMimeData(mime)
        return True

    def _read_clipboard_payload(self) -> dict[str, Any] | None:
        if isinstance(self._clipboard, dict) and self._clipboard.get("pieces"):
            return self._clipboard
        sys_clipboard = QApplication.clipboard()
        if sys_clipboard is not None:
            raw_bytes = _extract_track_mime_bytes(sys_clipboard.mimeData())
            if raw_bytes is not None:
                try:
                    raw = json.loads(raw_bytes.decode("utf-8"))
                    if isinstance(raw, dict) and raw.get("pieces"):
                        return raw
                except (UnicodeDecodeError, json.JSONDecodeError):
                    return None
        return None

    def paste_parts(self, target_scene_pos: QPointF | None = None) -> list[PlacedPiece]:
        """Paste clipboard parts at cursor (or ``target_scene_pos``), snapping to open ports."""
        payload = self._read_clipboard_payload()
        if payload is None:
            return []

        if target_scene_pos is not None:
            anchor = (float(target_scene_pos.x()), float(target_scene_pos.y()))
        else:
            vp_pos = self.viewport().mapFromGlobal(QCursor.pos())
            if self.viewport().rect().contains(vp_pos):
                scene_pt = self.mapToScene(vp_pos)
                anchor = (float(scene_pt.x()), float(scene_pt.y()))
            else:
                anchor = (0.0, 0.0)

        if self._undo_stack is not None:
            cmd = PastePartsCommand(self._engine, payload, anchor)
            self._undo_stack.push(cmd)
            return list(cmd.pasted_pieces)
        return self._engine.paste_pieces(payload, anchor)

    def _sync_snap_indicators(
        self,
        snap_points: Sequence[tuple[float, float]] = (),
        *,
        snap_candidate: TerminalSnapCandidate | None = None,
    ) -> None:
        """Synchronize ``SnapIndicatorItem`` scene items strictly to mating terminal pins."""
        for existing in self._snap_indicator_items:
            self._scene.removeItem(existing)
        self._snap_indicator_items.clear()

        if snap_candidate is not None and snap_candidate.all_mated_terminals:
            for mate in snap_candidate.all_mated_terminals:
                indicator = SnapIndicatorItem(
                    mate.world_pos[0],
                    mate.world_pos[1],
                    terminal_id=mate.target_terminal_id,
                    port_id=mate.target_port_id,
                    instance_id=mate.target_instance_id,
                )
                self._scene.addItem(indicator)
                self._snap_indicator_items.append(indicator)
            return

        for wx, wy in snap_points:
            indicator = SnapIndicatorItem(wx, wy)
            self._scene.addItem(indicator)
            self._snap_indicator_items.append(indicator)

    def _on_ghost_preview_changed(self, ghost: GhostPreview | None = None) -> None:
        if self._dragging_pieces and self._drag_snap_match is not None:
            self.viewport().update()
            return
        if ghost is None:
            self._sync_snap_indicators(())
        elif ghost.snap_candidate is not None:
            self._sync_snap_indicators(snap_candidate=ghost.snap_candidate)
        else:
            self._sync_snap_indicators(ghost.snap_points)
        self.viewport().update()

    @property
    def rotation_preview_delta_deg(self) -> float | None:
        """Return the active rotation ghost delta in degrees, or ``None``."""
        return self._rotation_preview_delta_deg

    def set_rotation_preview_delta(self, delta_deg: float) -> None:
        """Render a real-time rotated ghost outline for the active selection."""
        self._rotation_preview_delta_deg = float(delta_deg)
        self.viewport().update()

    def clear_rotation_preview(self) -> None:
        """Clear any active rotation ghost outline."""
        if self._rotation_preview_delta_deg is not None:
            self._rotation_preview_delta_deg = None
            self.viewport().update()

    @property
    def show_grid(self) -> bool:
        """Return True when the coordinate background grid is visible."""
        return self._show_grid

    def set_show_grid(self, visible: bool) -> None:
        """Toggle visibility of the background coordinate grid."""
        flag = bool(visible)
        if flag != self._show_grid:
            self._show_grid = flag
            self._rebuild_background_grid_brush()
            self.grid_toggled.emit(self._show_grid)
            self.viewport().update()

    @property
    def grid_spacing_mm(self) -> float:
        """Return the grid line spacing in millimeters."""
        return self._grid_spacing_mm

    def set_grid_spacing_mm(self, spacing_mm: float) -> None:
        """Configure the coordinate grid spacing in millimeters."""
        self._grid_spacing_mm = max(5.0, float(spacing_mm))
        self._rebuild_background_grid_brush()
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

    def compute_selection_bounds(self) -> QRectF | None:
        """Return the combined world-space bounding rect of all selected pieces."""
        selected_ids = self._engine.selected_piece_ids
        if not selected_ids:
            return None
        combined = QRectF()
        for iid in selected_ids:
            piece = self._engine.graph.get_piece(iid)
            if piece is None:
                continue
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            offset = (
                self._drag_delta
                if (self._dragging_pieces and iid in self._drag_piece_ids)
                else (0.0, 0.0)
            )
            poly = _world_polygon_for_piece(piece, part_def, offset=offset)
            if poly.isEmpty():
                continue
            rect = poly.boundingRect()
            combined = rect if combined.isEmpty() else combined.united(rect)
        return None if combined.isEmpty() else combined

    def get_rotation_handle_geometry(self) -> RotationHandleGeometry | None:
        """Return the active selection's ``RotationHandleGeometry``, or ``None``."""
        bounds = self.compute_selection_bounds()
        if bounds is None or bounds.isEmpty():
            return None
        return compute_rotation_handle_geometry(bounds, self.zoom_factor)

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

    def _sync_scene_items(self, *_args: object) -> None:
        """Synchronize ``TrackPieceGraphicsItem`` objects in the scene with ``engine.graph``."""
        live_ids = set(self._engine.graph.pieces.keys())
        for stale_id in list(self._piece_items.keys()):
            if stale_id not in live_ids:
                item = self._piece_items.pop(stale_id)
                self._scene.removeItem(item)

        selected_ids = self._engine.selected_piece_ids
        for piece in self._engine.graph.all_pieces():
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            existing = self._piece_items.get(piece.instance_id)
            if existing is None:
                item = TrackPieceGraphicsItem(piece, part_def, self)
                self._scene.addItem(item)
                self._piece_items[piece.instance_id] = item
                existing = item
            else:
                existing.sync_geometry(piece, part_def)
            should_select = piece.instance_id in selected_ids
            if existing.isSelected() != should_select:
                existing.setSelected(should_select)

        if not self._dragging_pieces:
            self._recompute_space_overhangs()
            self.schedule_circuit_analysis()
        self._sync_flow_state()
        self._sync_io_markers()
        self.viewport().update()

    def _sync_flow_state(self) -> None:
        """Refresh flow/mode state, piece error tooltips, and conflict repaints."""
        from moduslot.core.i18n import get_i18n

        i18n = get_i18n()
        self._flow_state = self._engine.evaluate_flow_direction()
        self._mode_state = self._engine.evaluate_track_mode()
        new_flow_conflicts = self._flow_state.conflicting_instance_ids
        new_mode_conflicts = self._mode_state.conflicting_instance_ids
        changed_conflicts = (self._prev_conflict_ids ^ new_flow_conflicts) | (
            self._prev_mode_conflict_ids ^ new_mode_conflicts
        )
        self._prev_conflict_ids = new_flow_conflicts
        self._prev_mode_conflict_ids = new_mode_conflicts

        conflict_tip = i18n.t(
            "track_designer.flow.conflict_tooltip",
            default="Conflicting flow direction with other directional parts",
        )
        mode_conflict_tip = i18n.t(
            "track_designer.mode.conflict_tooltip",
            default="Incompatible analog and digital-only track parts on the same layout",
        )
        locked_tip = i18n.t(
            "track_designer.flow.locked_tooltip",
            default="Flow direction locked by directional track pieces",
        )
        for iid, item in self._piece_items.items():
            tips: list[str] = []
            if iid in new_flow_conflicts:
                tips.append(conflict_tip)
            if iid in new_mode_conflicts:
                tips.append(mode_conflict_tip)
            if tips:
                item.setToolTip("\n".join(tips))
            elif iid in self._flow_state.anchor_instance_ids and self._flow_state.is_locked:
                item.setToolTip(locked_tip)
            else:
                item.setToolTip("")
            if iid in changed_conflicts:
                item.update()

    @property
    def io_marker_items(self) -> dict[str, IoMarkerItem]:
        """Return mapping of ``node_id -> IoMarkerItem`` currently on the scene."""
        return self._io_marker_items

    def _sync_io_markers(self) -> None:
        """Keep ``IoMarkerItem`` overlays synchronized with ``engine.graph.io_nodes``."""
        live_nodes = self._engine.graph.io_nodes
        for stale_id in list(self._io_marker_items.keys()):
            if stale_id not in live_nodes:
                item = self._io_marker_items.pop(stale_id)
                self._scene.removeItem(item)

        selected_io_id = self._engine.selected_io_node_id
        stagger_counts: dict[tuple[str, str, float], int] = {}
        for node_id, node in live_nodes.items():
            if node.is_global or not node.instance_id:
                stale = self._io_marker_items.pop(node_id, None)
                if stale is not None:
                    self._scene.removeItem(stale)
                continue
            piece = self._engine.graph.get_piece(node.instance_id)
            if piece is None:
                stale = self._io_marker_items.pop(node_id, None)
                if stale is not None:
                    self._scene.removeItem(stale)
                continue
            part_def = self._engine.get_part_definition(piece.part_number)
            marker = self._io_marker_items.get(node_id)
            if marker is None:
                marker = IoMarkerItem(node)
                self._scene.addItem(marker)
                self._io_marker_items[node_id] = marker
            bucket = (
                node.instance_id,
                node.lane or "all",
                round(float(node.offset_mm if node.offset_mm is not None else 0.0), 1),
            )
            stagger_idx = stagger_counts.get(bucket, 0)
            stagger_counts[bucket] = stagger_idx + 1
            marker.update_node(node, piece, part_def, stagger_index=stagger_idx)
            should_sel = node_id == selected_io_id
            if marker.isSelected() != should_sel:
                marker.setSelected(should_sel)

    def _on_io_event_received(self, endpoint_key: str, _payload: dict[str, Any]) -> None:
        """Flash any bound input ``IoMarkerItem`` whose endpoint fires an MQTT event."""
        for node_id, node in self._engine.graph.io_nodes.items():
            if node.direction == "input" and node.bound_endpoint == endpoint_key:
                marker = self._io_marker_items.get(node_id)
                if marker is not None:
                    marker.trigger_pulse(600)

    def schedule_circuit_analysis(self) -> None:
        """(Re)start the trailing debounce timer for gap & power overlay analysis."""
        self._analysis_timer.start()

    @property
    def circuit_analysis_pending(self) -> bool:
        """Return True while a debounced circuit analysis pass is queued."""
        return self._analysis_timer.isActive()

    def flush_circuit_analysis(self) -> bool:
        """Run any pending debounced analysis immediately; return True if one ran."""
        if not self._analysis_timer.isActive():
            return False
        self._analysis_timer.stop()
        self._run_deferred_circuit_analysis()
        return True

    def _run_deferred_circuit_analysis(self) -> None:
        """Evaluate circuit health gap beacons and power heatmap once edits settle."""
        if not shiboken6.isValid(self):
            return
        if self._dragging_pieces:
            self._analysis_timer.start()
            return
        self._sync_gap_indicator()
        self._sync_power_overlay()
        if self._power_overlay_enabled:
            for item in self._piece_items.values():
                item.update()
        self.viewport().update()

    def _sync_selection_state(self, *_args: object) -> None:
        selected_ids = self._engine.selected_piece_ids
        for iid, item in self._piece_items.items():
            should_select = iid in selected_ids
            if item.isSelected() != should_select:
                item.setSelected(should_select)
                item.update()
        if not selected_ids:
            self._rotation_preview_delta_deg = None
        self.viewport().update()

    def _schedule_redraw(self, *_args: object) -> None:
        self.viewport().update()

    def _on_theme_changed(self, *_args: object) -> None:
        self._theme_tokens = self._theme_manager.get_tokens()
        self._rebuild_background_grid_brush()
        self._style_space_underlay_items()
        if self._ruler_overlay is not None:
            tokens = self._theme_tokens
            self._ruler_overlay.set_accent_color(tokens.get("accent_primary", DEFAULT_RULER_ACCENT))
        for item in self._piece_items.values():
            item.update()
        self.viewport().update()

    def _rebuild_background_grid_brush(self) -> None:
        """Pre-render a tiled grid ``QPixmap`` brush once for GPU-accelerated background fills.

        Only invoked when grid visibility, spacing or theme tokens change, never per frame.
        """
        tokens = self._theme_tokens
        bg_color = QColor(tokens.get("bg_canvas", "#0B0F19"))
        if not self._show_grid:
            self.setBackgroundBrush(QBrush(bg_color))
            return

        grid_px = max(5, int(round(self._grid_spacing_mm)))
        tile_cells = 5 if grid_px <= 100 else 1
        tile_size = grid_px * tile_cells

        grid_pixmap = QPixmap(tile_size, tile_size)
        grid_pixmap.fill(bg_color)

        minor_color = QColor(tokens.get("border_subtle", "#374151"))
        minor_color.setAlpha(75)
        major_color = QColor(tokens.get("border_subtle", "#374151"))
        major_color.setAlpha(155)

        painter = QPainter(grid_pixmap)
        try:
            minor_pen = QPen(minor_color, 1.0)
            painter.setPen(minor_pen)
            for idx in range(1, tile_cells):
                offset = idx * grid_px
                painter.drawLine(offset, 0, offset, tile_size)
                painter.drawLine(0, offset, tile_size, offset)

            major_pen = QPen(major_color, 1.5)
            painter.setPen(major_pen)
            painter.drawLine(0, 0, 0, tile_size)
            painter.drawLine(0, 0, tile_size, 0)
        finally:
            painter.end()

        self.setBackgroundBrush(QBrush(grid_pixmap))

    # ------------------------------------------------------------------
    # Painting: Background Grid, Origin Crosshair, Pieces, Ghost & Overlays
    # ------------------------------------------------------------------
    @override
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        painter.fillRect(rect, self.backgroundBrush())
        self._draw_origin_crosshair(painter, self._theme_tokens)
        painter.restore()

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
        tokens = self._theme_tokens

        ghost = self._engine.ghost_preview
        if ghost is not None:
            self._draw_ghost_preview(painter, ghost, tokens)

        if (
            self._rotation_preview_delta_deg is not None
            and abs(self._rotation_preview_delta_deg) > 1e-6
        ):
            self._draw_rotation_ghost(painter, self._rotation_preview_delta_deg, tokens)

        if self._drag_snap_match is not None:
            self._draw_drag_snap_ghost(painter, self._drag_snap_match, tokens)

        head = self._engine.track_head
        if head is not None:
            self._draw_track_head(painter, head, tokens)

        handle_geom = self.get_rotation_handle_geometry()
        if handle_geom is not None and not self._dragging_pieces:
            draw_rotation_handle(
                painter,
                handle_geom,
                self.zoom_factor,
                tokens,
                active=self._rotating_handle,
                preview_delta_deg=self._rotation_preview_delta_deg,
            )

        if self._rubber_banding and self._rubber_band_rect_scene is not None:
            self._draw_rubber_band(painter, self._rubber_band_rect_scene, tokens)

        if (
            self._power_overlay_enabled
            and self._power_simulation is not None
            and self._power_simulation.available
            and self._power_simulation.booster_taps
        ):
            self._draw_booster_tap_markers(painter, self._power_simulation.booster_taps)

        if self._flow_state.anchor_instance_ids:
            self._draw_flow_direction_arrows(painter, tokens)

    def _draw_placed_piece(
        self,
        painter: QPainter,
        piece: PlacedPiece,
        part_def: dict[str, Any],
        *,
        is_selected: bool,
        tokens: dict[str, str],
    ) -> None:
        """Build geometry for ``piece`` on the fly and paint it (non-item render path)."""
        geometry = build_piece_render_geometry(piece, part_def)
        open_terminals = self._engine.graph.get_open_terminals(piece.instance_id, part_def)
        self.paint_piece_geometry(
            painter,
            piece.instance_id,
            geometry,
            tuple((float(t.world_pos[0]), float(t.world_pos[1])) for t in open_terminals),
            is_selected=is_selected,
            tokens=tokens,
        )

    def paint_piece_geometry(
        self,
        painter: QPainter,
        instance_id: str,
        geometry: PieceRenderGeometry,
        open_terminal_positions: Sequence[tuple[float, float]],
        *,
        is_selected: bool,
        tokens: dict[str, str],
    ) -> None:
        """Paint pre-built ``PieceRenderGeometry``. Pure: never invalidates scene state."""
        poly = geometry.polygon
        if poly.isEmpty():
            return

        painter.save()
        # Layer 1: Roadbed boundary polygon (textured dark asphalt #2B2B2B + edge border)
        border_color = (
            QColor(tokens.get("accent_electric", "#38BDF8")) if is_selected else _PIECE_BORDER_COLOR
        )
        border_width = 6.0 if is_selected else 2.5
        painter.setBrush(_ASPHALT_BRUSH)
        painter.setPen(QPen(border_color, border_width))
        painter.drawPolygon(poly)

        # Layer 3: Guide slot centerlines (#E5E7EB dashed) & metallic silver conductor rails
        power_seg_map = (
            self._power_simulation.segment_map
            if (
                self._power_overlay_enabled
                and self._power_simulation is not None
                and self._power_simulation.available
            )
            else None
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for slot in geometry.slots:
            power_seg = (
                power_seg_map.get((instance_id, slot.slot_id))
                if power_seg_map is not None
                else None
            )
            for path in slot.rail_paths:
                painter.setPen(_RAIL_PEN)
                painter.drawPath(path)
                if power_seg is not None:
                    glow_color = QColor(power_seg.color_hex)
                    halo_color = QColor(glow_color)
                    halo_color.setAlpha(70)
                    painter.setPen(
                        QPen(
                            halo_color,
                            14.0,
                            Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin,
                        )
                    )
                    painter.drawPath(path)
                    core_color = QColor(glow_color)
                    core_color.setAlpha(190)
                    painter.setPen(
                        QPen(
                            core_color,
                            7.0,
                            Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin,
                        )
                    )
                    painter.drawPath(path)
            if slot.center_path is not None:
                painter.setPen(_CENTER_PEN)
                painter.drawPath(slot.center_path)

        # Layer 2: Open discrete SlotTerminal pins only (never roadbed centers / port origins)
        if open_terminal_positions:
            pin_radius = 6.0
            painter.setBrush(_TERMINAL_PIN_BRUSH)
            painter.setPen(Qt.PenStyle.NoPen)
            for tx, ty in open_terminal_positions:
                painter.drawEllipse(QPointF(tx, ty), pin_radius, pin_radius)

        # Space boundary overhang warning highlight
        if instance_id in self._overhanging_piece_ids:
            warn_fill = QColor("#EF4444")
            warn_fill.setAlpha(95)
            painter.setBrush(QBrush(warn_fill))
            painter.setPen(QPen(QColor("#EF4444"), 4.5))
            painter.drawPolygon(poly)

        # Directional or analog/digital mode conflict error highlight
        if (
            instance_id in self._flow_state.conflicting_instance_ids
            or instance_id in self._mode_state.conflicting_instance_ids
        ):
            danger = QColor(tokens.get("accent_danger", "#EF4444"))
            err_fill = QColor(danger)
            err_fill.setAlpha(105)
            painter.setBrush(QBrush(err_fill))
            painter.setPen(QPen(danger, 6.0))
            painter.drawPolygon(poly)

        painter.restore()

    def _draw_flow_direction_arrows(
        self,
        painter: QPainter,
        tokens: dict[str, str],
    ) -> None:
        """Render prominent high-contrast flow arrows over every start-grid/powerbase piece."""
        state = self._flow_state
        if not state.anchor_instance_ids:
            return

        if state.has_conflict:
            arrow_color = QColor(tokens.get("accent_danger", "#EF4444"))
        elif state.is_locked:
            arrow_color = QColor(tokens.get("accent_electric", "#38BDF8"))
        else:
            arrow_color = QColor(tokens.get("accent_success", "#10B981"))

        halo_color = QColor(tokens.get("bg_canvas", "#0B0F19"))
        halo_color.setAlpha(215)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for anchor_id in state.anchor_instance_ids:
            piece = self._engine.graph.get_piece(anchor_id)
            if piece is None:
                continue
            part_def = self._engine.get_part_definition(piece.part_number)
            (cx, cy), (fx, fy), length_mm = compute_piece_forward_vector(piece, part_def)
            if self._dragging_pieces and anchor_id in self._drag_piece_ids:
                cx += self._drag_delta[0]
                cy += self._drag_delta[1]

            local_dir = state.anchor_directions.get(anchor_id, state.direction)
            if local_dir == "reverse":
                fx, fy = -fx, -fy

            # Perpendicular unit vector
            px, py = -fy, fx
            arrow_len = max(90.0, min(length_mm * 0.58, 220.0))
            half_len = arrow_len * 0.5
            shaft_half_w = max(12.0, arrow_len * 0.11)
            head_half_w = max(28.0, arrow_len * 0.27)
            head_len = max(36.0, arrow_len * 0.36)

            tail_x = cx - fx * half_len
            tail_y = cy - fy * half_len
            tip_x = cx + fx * half_len
            tip_y = cy + fy * half_len
            neck_x = tip_x - fx * head_len
            neck_y = tip_y - fy * head_len

            arrow_poly = QPolygonF(
                [
                    QPointF(tail_x + px * shaft_half_w, tail_y + py * shaft_half_w),
                    QPointF(neck_x + px * shaft_half_w, neck_y + py * shaft_half_w),
                    QPointF(neck_x + px * head_half_w, neck_y + py * head_half_w),
                    QPointF(tip_x, tip_y),
                    QPointF(neck_x - px * head_half_w, neck_y - py * head_half_w),
                    QPointF(neck_x - px * shaft_half_w, neck_y - py * shaft_half_w),
                    QPointF(tail_x - px * shaft_half_w, tail_y - py * shaft_half_w),
                ]
            )
            painter.setPen(
                QPen(
                    halo_color,
                    6.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.setBrush(QBrush(arrow_color))
            painter.drawPolygon(arrow_poly)

            # Subtle badge dot at arrow center when locked or in conflict
            if state.is_locked or state.has_conflict:
                badge_r = max(11.0, arrow_len * 0.09)
                painter.setPen(QPen(arrow_color, 2.5))
                painter.setBrush(QBrush(halo_color))
                painter.drawEllipse(QPointF(cx, cy), badge_r, badge_r)
                badge_font = QFont()
                badge_font.setPixelSize(max(12, int(badge_r * 1.25)))
                badge_font.setBold(True)
                painter.setFont(badge_font)
                painter.setPen(QPen(arrow_color))
                symbol = "!" if state.has_conflict else "L"
                painter.drawText(
                    QRectF(cx - badge_r, cy - badge_r, badge_r * 2.0, badge_r * 2.0),
                    Qt.AlignmentFlag.AlignCenter,
                    symbol,
                )
        painter.restore()

    def _draw_booster_tap_markers(
        self,
        painter: QPainter,
        booster_taps: Sequence[BoosterTapRecommendation],
    ) -> None:
        """Render glowing booster tap recommendation markers at high-drop joints."""
        scale = max(self.zoom_factor, 1e-4)
        pin_r = max(10.0, 10.0 / scale)
        coral = QColor("#EF4444")
        amber = QColor("#F59E0B")
        halo = QColor("#EF4444")
        halo.setAlpha(75)
        bg = QColor("#111827")
        bg.setAlpha(232)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for tap in booster_taps:
            pt = QPointF(tap.world_pos[0], tap.world_pos[1])
            painter.setBrush(QBrush(halo))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(pt, pin_r * 1.5, pin_r * 1.5)

            painter.setBrush(QBrush(coral))
            painter.setPen(QPen(amber, max(1.5, 2.0 / scale)))
            painter.drawEllipse(pt, pin_r * 0.65, pin_r * 0.65)

            painter.save()
            painter.translate(pt)
            painter.scale(1.0 / scale, 1.0 / scale)
            font = QFont()
            font.setPointSize(8)
            font.setBold(True)
            painter.setFont(font)
            label = "⚡ Booster Tap Recommended"
            fm = QFontMetricsF(font)
            rect = fm.boundingRect(label)
            pill_w = rect.width() + 14.0
            pill_h = rect.height() + 8.0
            pill_rect = QRectF(-pill_w * 0.5, -pill_h - 14.0, pill_w, pill_h)
            painter.setBrush(QBrush(bg))
            painter.setPen(QPen(coral, 1.4))
            painter.drawRoundedRect(pill_rect, 5.0, 5.0)
            painter.setPen(QPen(QColor("#FEE2E2")))
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()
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

        # Render Layer 3 guide slot centerlines inside the ghost so slot alignment is obvious
        slots = ghost.part_def.get("slots", [])
        if isinstance(slots, list):
            slot_color = QColor("#10B981") if ghost.snap_points else accent
            slot_pen = QPen(slot_color, max(1.2, 1.5 / scale), Qt.PenStyle.DashLine)
            tx, ty = ghost.position
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                center_pts, _l, _r = _sample_slot_polylines(slot, num_samples=36)
                if len(center_pts) >= 2:
                    cpath = QPainterPath()
                    first = transform_local_point(
                        center_pts[0][0],
                        center_pts[0][1],
                        tx,
                        ty,
                        ghost.rotation_deg,
                        ghost.is_flipped,
                    )
                    cpath.moveTo(first[0], first[1])
                    for lx, ly in center_pts[1:]:
                        wx, wy = transform_local_point(
                            lx,
                            ly,
                            tx,
                            ty,
                            ghost.rotation_deg,
                            ghost.is_flipped,
                        )
                        cpath.lineTo(wx, wy)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(slot_pen)
                    painter.drawPath(cpath)
        painter.restore()

    def _draw_rotation_ghost(
        self,
        painter: QPainter,
        delta_deg: float,
        tokens: dict[str, str],
    ) -> None:
        selected_ids = self._engine.selected_piece_ids
        if not selected_ids:
            return
        pivot = self._engine.compute_group_center(selected_ids)
        if pivot is None:
            return
        cx, cy = pivot
        scale = max(self.zoom_factor, 1e-4)
        ghost_color = QColor("#F59E0B")
        fill_color = QColor(tokens.get("accent_electric", "#38BDF8"))
        fill_color.setAlpha(35)

        painter.save()
        painter.setBrush(QBrush(fill_color))
        painter.setPen(QPen(ghost_color, 1.8 / scale, Qt.PenStyle.DashLine))
        for iid in selected_ids:
            piece = self._engine.graph.get_piece(iid)
            if piece is None:
                continue
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            pts = _extract_boundary_points(part_def)
            if not pts:
                continue
            rotated_poly = QPolygonF(
                [
                    QPointF(*rotate_point_around(wx, wy, cx, cy, delta_deg))
                    for wx, wy in (piece.world_point(lx, ly) for lx, ly in pts)
                ]
            )
            painter.drawPolygon(rotated_poly)
        painter.restore()

    def _draw_drag_snap_ghost(
        self,
        painter: QPainter,
        snap_match: TerminalSnapCandidate,
        tokens: dict[str, str],
    ) -> None:
        """Render a semi-transparent ghost outline of dragged piece(s) locked to the snap pose."""
        if not self._drag_piece_ids:
            return
        if len(self._drag_piece_ids) == 1:
            piece = self._engine.graph.get_piece(self._drag_piece_ids[0])
            if piece is None:
                return
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                return
            preview = GhostPreview(
                part_number=piece.part_number,
                part_def=part_def,
                position=snap_match.position,
                rotation_deg=snap_match.rotation_deg,
                is_flipped=piece.is_flipped,
                snap_candidate=snap_match,
                snap_points=snap_match.snap_points,
            )
            self._draw_ghost_preview(painter, preview, tokens)
            return

        total_dx = self._drag_delta[0] + snap_match.delta[0]
        total_dy = self._drag_delta[1] + snap_match.delta[1]
        for iid in self._drag_piece_ids:
            piece = self._engine.graph.get_piece(iid)
            if piece is None:
                continue
            part_def = self._engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            preview = GhostPreview(
                part_number=piece.part_number,
                part_def=part_def,
                position=(piece.position[0] + total_dx, piece.position[1] + total_dy),
                rotation_deg=piece.rotation_deg,
                is_flipped=piece.is_flipped,
                snap_candidate=snap_match,
                snap_points=snap_match.snap_points,
            )
            self._draw_ghost_preview(painter, preview, tokens)

    def _draw_rubber_band(
        self,
        painter: QPainter,
        rect: QRectF,
        tokens: dict[str, str],
    ) -> None:
        scale = max(self.zoom_factor, 1e-4)
        accent = QColor(tokens.get("accent_electric", "#38BDF8"))
        fill = QColor(accent)
        fill.setAlpha(40)

        painter.save()
        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(accent, 1.5 / scale, Qt.PenStyle.DashLine))
        painter.drawRect(rect)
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
    # Command Dispatch Helpers (UndoStack-aware)
    # ------------------------------------------------------------------
    def _push_or_run_move(
        self,
        instance_ids: list[str],
        dx: float,
        dy: float,
        snap_match: TerminalSnapCandidate | None,
    ) -> None:
        if self._undo_stack is not None:
            self._undo_stack.push(
                MovePartsCommand(
                    self._engine,
                    instance_ids,
                    dx,
                    dy,
                    snap_match=snap_match,
                )
            )
        else:
            self._engine.move_pieces(instance_ids, dx, dy, snap_match=snap_match)

    def _push_or_run_rotate(
        self,
        instance_ids: list[str],
        delta_deg: float,
        center: tuple[float, float] | None = None,
    ) -> None:
        if self._undo_stack is not None:
            self._undo_stack.push(
                RotatePartsCommand(
                    self._engine,
                    instance_ids,
                    delta_deg,
                    center=center,
                )
            )
        else:
            self._engine.rotate_pieces(instance_ids, delta_deg, center=center)

    def _push_or_run_delete(self) -> None:
        ids = list(self._engine.selected_piece_ids)
        if not ids:
            return
        if self._undo_stack is not None:
            self._undo_stack.push(DeletePartsCommand(self._engine, ids))
        else:
            self._engine.delete_selected()

    def _push_or_run_flip(self) -> None:
        if self._engine.ghost_preview is not None:
            self._engine.flip_active()
            return
        primary = self._engine.selected_piece_id
        if primary is None:
            self._engine.flip_active()
            return
        if self._undo_stack is not None:
            self._undo_stack.push(FlipPartCommand(self._engine, primary))
        else:
            self._engine.flip_active()

    def _push_or_run_drop(self, part_number: str, x: float, y: float) -> None:
        if self._undo_stack is not None:
            self._undo_stack.push(
                PlacePartCommand(
                    self._engine,
                    part_number,
                    drop_position=(x, y),
                )
            )
        else:
            self._engine.place_at_position(part_number, x, y)

    # ------------------------------------------------------------------
    # Mouse, Wheel, Keyboard & Context Menu Interaction
    # ------------------------------------------------------------------
    @override
    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._panning:
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        current_zoom = self.zoom_factor
        raw_factor = 1.15 if delta > 0 else (1.0 / 1.15)
        target_zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, current_zoom * raw_factor))
        if math.isclose(target_zoom, current_zoom, rel_tol=1e-6, abs_tol=1e-9):
            event.accept()
            return

        applied_factor = target_zoom / current_zoom
        mouse_pt = event.position().toPoint()
        old_scene_pos = self.mapToScene(mouse_pt)

        prev_anchor = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        try:
            self.scale(applied_factor, applied_factor)
            new_vp_pos = self.mapFromScene(old_scene_pos)
            delta_vp = new_vp_pos - mouse_pt
            hbar = self.horizontalScrollBar()
            vbar = self.verticalScrollBar()
            if hbar is not None and delta_vp.x() != 0:
                hbar.setValue(hbar.value() + delta_vp.x())
            if vbar is not None and delta_vp.y() != 0:
                vbar.setValue(vbar.value() + delta_vp.y())
        finally:
            self.setTransformationAnchor(prev_anchor)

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

        if self._tool_mode == ToolMode.MEASURE:
            if event.button() == Qt.MouseButton.LeftButton:
                self._ruler_tool.handle_mouse_press(scene_pos, event.modifiers(), self)
                self._sync_ruler_overlay()
                event.accept()
                return
            if event.button() == Qt.MouseButton.RightButton:
                self.cancel_ruler_mode()
                event.accept()
                return

        if event.button() == Qt.MouseButton.LeftButton:
            # 0. Check I/O marker hit before pieces
            for scene_item in self._scene.items(scene_pos):
                if isinstance(scene_item, IoMarkerItem):
                    self._engine.select_io_node(scene_item.node_id)
                    self._sync_io_markers()
                    event.accept()
                    return

            # 1. Check rotation handle hit first
            handle_geom = self.get_rotation_handle_geometry()
            if handle_geom is not None and hit_test_rotation_handle(handle_geom, scene_pos):
                self._rotating_handle = True
                self._rotation_pivot = handle_geom.pivot
                self._rotation_start_scene_pos = scene_pos
                self._rotation_preview_delta_deg = 0.0
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.viewport().update()
                event.accept()
                return

            # 2. Check track piece hit
            hit = self.hit_test_piece(scene_pos)
            self._engine.select_io_node(None)
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if hit is not None:
                if shift_held:
                    self._engine.toggle_piece_selection(hit.instance_id)
                elif hit.instance_id not in self._engine.selected_piece_ids:
                    self._engine.select_piece(hit.instance_id, (scene_pos.x(), scene_pos.y()))

                # Begin potential group drag for all currently selected pieces
                if self._engine.selected_piece_ids:
                    self._dragging_pieces = False
                    self._drag_press_view_pos = event.position()
                    self._drag_start_scene_pos = scene_pos
                    self._drag_piece_ids = list(self._engine.selected_piece_ids)
                    self._drag_delta = (0.0, 0.0)
                    self._drag_snap_match = None
                event.accept()
                return

            # 3. Empty canvas click: start rubber-band selection
            self._rubber_banding = True
            self._rubber_band_origin_scene = scene_pos
            self._rubber_band_rect_scene = QRectF(scene_pos, scene_pos)
            self._rubber_band_additive = shift_held
            self._rubber_band_initial_selection = set(self._engine.selected_piece_ids)
            if not shift_held:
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

    @override
    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            scene_pos = self.mapToScene(event.position().toPoint())
            hit = self.hit_test_piece(scene_pos)
            if hit is not None:
                self._drag_press_view_pos = None
                self._drag_start_scene_pos = None
                self._dragging_pieces = False
                self._engine.select_connected_island(hit.instance_id)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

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

        scene_pos = self.mapToScene(event.position().toPoint())

        if self._tool_mode == ToolMode.MEASURE:
            self._ruler_tool.handle_mouse_move(scene_pos, event.modifiers(), self)
            self._sync_ruler_overlay()
            event.accept()
            return

        if (
            self._rotating_handle
            and self._rotation_pivot is not None
            and self._rotation_start_scene_pos is not None
        ):
            free_rot = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._rotation_preview_delta_deg = compute_orbit_angle_deg(
                self._rotation_pivot,
                self._rotation_start_scene_pos,
                scene_pos,
                free_rotation=free_rot,
            )
            self.viewport().update()
            event.accept()
            return

        if self._drag_press_view_pos is not None and self._drag_start_scene_pos is not None:
            view_dist = math.hypot(
                event.position().x() - self._drag_press_view_pos.x(),
                event.position().y() - self._drag_press_view_pos.y(),
            )
            if not self._dragging_pieces and view_dist >= _DRAG_THRESHOLD_PX:
                self._dragging_pieces = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging_pieces:
                dx = scene_pos.x() - self._drag_start_scene_pos.x()
                dy = scene_pos.y() - self._drag_start_scene_pos.y()
                self._drag_delta = (dx, dy)
                for iid in self._drag_piece_ids:
                    item = self._piece_items.get(iid)
                    if item is not None:
                        item.setPos(dx, dy)
                self._drag_snap_match = self._engine.find_snap_for_group(
                    self._drag_piece_ids,
                    dx=dx,
                    dy=dy,
                )
                if self._drag_snap_match is not None:
                    self._sync_snap_indicators(snap_candidate=self._drag_snap_match)
                else:
                    self._sync_snap_indicators(())
                self.viewport().update()
            event.accept()
            return

        if self._rubber_banding and self._rubber_band_origin_scene is not None:
            rect = QRectF(self._rubber_band_origin_scene, scene_pos).normalized()
            self._rubber_band_rect_scene = rect
            self._apply_rubber_band_selection(rect)
            self.viewport().update()
            event.accept()
            return

        super().mouseMoveEvent(event)

    def _apply_rubber_band_selection(self, scene_rect: QRectF) -> None:
        """Select all track pieces intersecting ``scene_rect`` via ``IntersectsItemShape``."""
        hit_items = self._scene.items(
            scene_rect,
            Qt.ItemSelectionMode.IntersectsItemShape,
        )
        touched_ids = {
            item.instance_id for item in hit_items if isinstance(item, TrackPieceGraphicsItem)
        }
        if self._rubber_band_additive:
            combined = self._rubber_band_initial_selection ^ touched_ids
        else:
            combined = touched_ids
        if combined != self._engine.selected_piece_ids:
            self._engine.select_pieces(combined)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.LeftButton,
        ):
            self._panning = False
            self._pan_last_pos = None
            self._apply_mode_cursor()
            event.accept()
            return

        if self._tool_mode == ToolMode.MEASURE and event.button() == Qt.MouseButton.LeftButton:
            scene_pos = self.mapToScene(event.position().toPoint())
            self._ruler_tool.handle_mouse_release(scene_pos, event.modifiers(), self)
            self._sync_ruler_overlay()
            event.accept()
            return

        if self._rotating_handle and event.button() == Qt.MouseButton.LeftButton:
            delta_deg = self._rotation_preview_delta_deg or 0.0
            pivot = self._rotation_pivot
            self._rotating_handle = False
            self._rotation_pivot = None
            self._rotation_start_scene_pos = None
            self._rotation_preview_delta_deg = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if abs(delta_deg) > 1e-6 and self._engine.selected_piece_ids:
                center = (pivot.x(), pivot.y()) if pivot is not None else None
                self._push_or_run_rotate(
                    list(self._engine.selected_piece_ids),
                    delta_deg,
                    center=center,
                )
            self.viewport().update()
            event.accept()
            return

        if self._drag_press_view_pos is not None and event.button() == Qt.MouseButton.LeftButton:
            was_dragging = self._dragging_pieces
            dx, dy = self._drag_delta
            drag_ids = list(self._drag_piece_ids)
            snap_match = self._drag_snap_match

            # Reset temporary visual item offsets before committing to engine
            for iid in drag_ids:
                item = self._piece_items.get(iid)
                if item is not None:
                    item.setPos(0.0, 0.0)

            self._dragging_pieces = False
            self._drag_press_view_pos = None
            self._drag_start_scene_pos = None
            self._drag_piece_ids = []
            self._drag_delta = (0.0, 0.0)
            self._drag_snap_match = None
            self._sync_snap_indicators(())
            self.setCursor(Qt.CursorShape.ArrowCursor)

            if was_dragging and (abs(dx) > 1e-6 or abs(dy) > 1e-6 or snap_match is not None):
                self._push_or_run_move(drag_ids, dx, dy, snap_match)
            self.viewport().update()
            event.accept()
            return

        if self._rubber_banding and event.button() == Qt.MouseButton.LeftButton:
            rect = self._rubber_band_rect_scene
            if rect is not None and (rect.width() > 1e-3 or rect.height() > 1e-3):
                self._apply_rubber_band_selection(rect)
            self._rubber_banding = False
            self._rubber_band_origin_scene = None
            self._rubber_band_rect_scene = None
            self._rubber_band_additive = False
            self._rubber_band_initial_selection = set()
            self.viewport().update()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_C:
            self.copy_selected_parts()
            event.accept()
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_V:
            self.paste_parts()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and (
            self._tool_mode == ToolMode.MEASURE or self._ruler_overlay is not None
        ):
            self.cancel_ruler_mode()
            event.accept()
            return
        if (
            key == Qt.Key.Key_M
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            and not event.isAutoRepeat()
        ):
            next_mode = ToolMode.SELECT if self._tool_mode == ToolMode.MEASURE else ToolMode.MEASURE
            self.set_tool_mode(next_mode)
            event.accept()
            return
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if key == Qt.Key.Key_F:
            self._push_or_run_flip()
            event.accept()
            return
        if (
            key == Qt.Key.Key_R
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            and self._engine.selected_piece_ids
        ):
            step_deg = -15.0 if (mods & Qt.KeyboardModifier.ShiftModifier) else 15.0
            self._push_or_run_rotate(list(self._engine.selected_piece_ids), step_deg)
            event.accept()
            return
        if (
            key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            and self._engine.selected_piece_ids
        ):
            step_mm = 10.0 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1.0
            nudge_map = {
                Qt.Key.Key_Left: (-step_mm, 0.0),
                Qt.Key.Key_Right: (step_mm, 0.0),
                Qt.Key.Key_Up: (0.0, -step_mm),
                Qt.Key.Key_Down: (0.0, step_mm),
            }
            dx, dy = nudge_map[key]
            self._push_or_run_move(list(self._engine.selected_piece_ids), dx, dy, None)
            event.accept()
            return
        if key == Qt.Key.Key_H:
            self._engine.toggle_track_head()
            event.accept()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._push_or_run_delete()
            event.accept()
            return
        super().keyPressEvent(event)

    @override
    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = False
            if not self._panning:
                self._apply_mode_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    # ------------------------------------------------------------------
    # Drag-and-Drop from Parts Palette
    # ------------------------------------------------------------------
    @override
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        raw_bytes = _extract_part_mime_bytes(event.mimeData())
        if raw_bytes is None:
            event.ignore()
            return
        payload = _decode_part_mime(raw_bytes)
        if payload is not None:
            scene_pos = self.mapToScene(event.position().toPoint())
            self._engine.set_drag_ghost(payload["part_number"], scene_pos.x(), scene_pos.y())
        event.acceptProposedAction()

    @override
    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        raw_bytes = _extract_part_mime_bytes(event.mimeData())
        if raw_bytes is None:
            event.ignore()
            return
        payload = _decode_part_mime(raw_bytes)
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
        raw_bytes = _extract_part_mime_bytes(event.mimeData())
        if raw_bytes is None:
            event.ignore()
            return
        payload = _decode_part_mime(raw_bytes)
        self._engine.clear_ghost_candidate()
        if payload is None:
            event.ignore()
            return
        scene_pos = self.mapToScene(event.position().toPoint())
        self._push_or_run_drop(payload["part_number"], scene_pos.x(), scene_pos.y())
        event.acceptProposedAction()
