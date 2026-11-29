"""Interactive Ruler / Measurement Tool controller with smart snapping and angle constraints."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPointF, Qt

from modules.parts_manager.geometry import geometry_from_dict
from modules.track_designer.placement import extract_port_specs
from modules.track_designer.ruler_overlay import (
    RulerMetrics,
    compute_ruler_metrics,
    format_status_telemetry,
)

if TYPE_CHECKING:
    from modules.track_designer.canvas import TrackCanvas

DEFAULT_RULER_SNAP_THRESHOLD = 15.0
_DRAG_LOCK_THRESHOLD = 4.0


class ToolMode(Enum):
    """Interactive tool modes supported by ``TrackCanvas``."""

    SELECT = "select"
    MEASURE = "measure"


class RulerState(Enum):
    """Finite state machine states for the CAD ruler tool."""

    IDLE = "idle"
    MEASURING = "measuring"
    PINNED = "pinned"


@dataclass(frozen=True)
class SnapResult:
    """Resolved snap coordinate and semantic anchor source."""

    point: QPointF
    snapped: bool
    source: str = "none"


def constrain_angle_45(origin: QPointF, target: QPointF) -> QPointF:
    """Constrain segment ``origin -> target`` to the nearest 45-degree increment."""
    dx = float(target.x() - origin.x())
    dy = float(target.y() - origin.y())
    dist = math.hypot(dx, dy)
    if dist <= 1e-9:
        return QPointF(origin)
    theta = math.atan2(dy, dx)
    step = math.pi / 4.0
    snapped_theta = round(theta / step) * step
    return QPointF(
        origin.x() + dist * math.cos(snapped_theta),
        origin.y() + dist * math.sin(snapped_theta),
    )


def project_point_to_segment(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> tuple[float, float, float]:
    """Project ``(px, py)`` onto segment ``AB`` returning ``(proj_x, proj_y, distance)``."""
    abx = bx - ax
    aby = by - ay
    len_sq = abx * abx + aby * aby
    if len_sq <= 1e-12:
        return ax, ay, math.hypot(px - ax, py - ay)
    t = ((px - ax) * abx + (py - ay) * aby) / len_sq
    t = max(0.0, min(1.0, t))
    proj_x = ax + t * abx
    proj_y = ay + t * aby
    return proj_x, proj_y, math.hypot(px - proj_x, py - proj_y)


def _extract_slot_endpoints(part_def: dict[str, Any]) -> list[tuple[float, float]]:
    """Return local start/end points of every Layer 3 slot centerline in ``part_def``."""
    slots = part_def.get("slots", [])
    if not isinstance(slots, list):
        return []
    endpoints: list[tuple[float, float]] = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        geom_raw = slot.get("geometry")
        if not isinstance(geom_raw, dict):
            continue
        try:
            evaluator = geometry_from_dict(geom_raw)
            p_start = evaluator.point_at(0.0)
            p_end = evaluator.point_at(1.0)
        except (KeyError, TypeError, ValueError):
            continue
        endpoints.append((float(p_start.x), float(p_start.y)))
        endpoints.append((float(p_end.x), float(p_end.y)))
    return endpoints


def _extract_boundary_bbox_corners(part_def: dict[str, Any]) -> list[tuple[float, float]]:
    """Return the 4 local bounding box corners of Layer 1 ``boundary_polygon``."""
    surface = part_def.get("surface", {})
    if not isinstance(surface, dict):
        return []
    raw_poly = surface.get("boundary_polygon", [])
    if not isinstance(raw_poly, list):
        return []
    xs: list[float] = []
    ys: list[float] = []
    for vertex in raw_poly:
        if isinstance(vertex, dict) and "x" in vertex and "y" in vertex:
            xs.append(float(vertex["x"]))
            ys.append(float(vertex["y"]))
    if not xs or not ys:
        return []
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    return [
        (min_x, min_y),
        (max_x, min_y),
        (max_x, max_y),
        (min_x, max_y),
    ]


class RulerTool:
    """State machine and smart snapping engine for the Track Designer CAD Ruler tool."""

    def __init__(self, snap_threshold_scene: float = DEFAULT_RULER_SNAP_THRESHOLD) -> None:
        self._state: RulerState = RulerState.IDLE
        self._origin: QPointF | None = None
        self._target: QPointF | None = None
        self._last_snap: SnapResult | None = None
        self._snap_threshold: float = max(1.0, float(snap_threshold_scene))
        self._press_scene_pos: QPointF | None = None
        self._dragged: bool = False

    @property
    def state(self) -> RulerState:
        """Return the current ``RulerState``."""
        return self._state

    @property
    def origin(self) -> QPointF | None:
        """Return the active origin anchor P1 in scene coordinates, or ``None``."""
        return QPointF(self._origin) if self._origin is not None else None

    @property
    def target(self) -> QPointF | None:
        """Return the active target anchor P2 in scene coordinates, or ``None``."""
        return QPointF(self._target) if self._target is not None else None

    @property
    def last_snap(self) -> SnapResult | None:
        """Return the most recent ``SnapResult`` evaluated by the tool."""
        return self._last_snap

    @property
    def snap_threshold_scene(self) -> float:
        """Return the snap proximity threshold in scene units."""
        return self._snap_threshold

    def metrics(self) -> RulerMetrics | None:
        """Return computed ``RulerMetrics`` when both anchors are set, else ``None``."""
        if self._origin is None or self._target is None:
            return None
        return compute_ruler_metrics(self._origin, self._target)

    def status_text(self, *, unit_system: str | None = None) -> str:
        """Return formatted status bar telemetry for the active measurement, or empty string."""
        if self._origin is None or self._target is None:
            return ""
        return format_status_telemetry(self._origin, self._target, unit_system=unit_system)

    def cancel(self) -> None:
        """Reset ruler state and clear active anchors."""
        self._state = RulerState.IDLE
        self._origin = None
        self._target = None
        self._last_snap = None
        self._press_scene_pos = None
        self._dragged = False

    def snap_point(self, scene_pos: QPointF, canvas: TrackCanvas) -> SnapResult:
        """Resolve smart snap anchors for ``scene_pos`` when snapping is enabled."""
        if not canvas.engine.snap_enabled:
            return SnapResult(point=QPointF(scene_pos), snapped=False, source="none")

        px = float(scene_pos.x())
        py = float(scene_pos.y())
        threshold = self._snap_threshold

        # 1. Track connection port centers & terminal pin positions (highest priority)
        best_port = self._find_nearest_port_or_terminal(px, py, canvas, threshold)
        if best_port is not None:
            return best_port

        # 2. Track piece bounding box corners & centerline endpoints
        best_piece = self._find_nearest_piece_anchor(px, py, canvas, threshold)
        if best_piece is not None:
            return best_piece

        # 3. Active Space underlay boundary vertices & wall edges
        best_space = self._find_nearest_space_anchor(px, py, canvas, threshold)
        if best_space is not None:
            return best_space

        # 4. Canvas grid intersections
        best_grid = self._find_nearest_grid_intersection(px, py, canvas, threshold)
        if best_grid is not None:
            return best_grid

        return SnapResult(point=QPointF(scene_pos), snapped=False, source="none")

    def _find_nearest_port_or_terminal(
        self,
        px: float,
        py: float,
        canvas: TrackCanvas,
        threshold: float,
    ) -> SnapResult | None:
        best_dist = threshold
        best_pt: tuple[float, float] | None = None
        best_source = "none"

        for piece in canvas.engine.graph.all_pieces():
            part_def = canvas.engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            for spec in extract_port_specs(part_def):
                wx, wy = piece.world_point(spec.position[0], spec.position[1])
                dist = math.hypot(px - wx, py - wy)
                if dist <= best_dist:
                    best_dist = dist
                    best_pt = (wx, wy)
                    best_source = "port"

                for _tid, _lane_idx, (tx, ty) in spec.terminals:
                    twx, twy = piece.world_point(tx, ty)
                    tdist = math.hypot(px - twx, py - twy)
                    if tdist < best_dist:
                        best_dist = tdist
                        best_pt = (twx, twy)
                        best_source = "terminal"

        if best_pt is None:
            return None
        return SnapResult(point=QPointF(best_pt[0], best_pt[1]), snapped=True, source=best_source)

    def _find_nearest_piece_anchor(
        self,
        px: float,
        py: float,
        canvas: TrackCanvas,
        threshold: float,
    ) -> SnapResult | None:
        best_dist = threshold
        best_pt: tuple[float, float] | None = None
        best_source = "none"

        for piece in canvas.engine.graph.all_pieces():
            part_def = canvas.engine.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            for lx, ly in _extract_slot_endpoints(part_def):
                wx, wy = piece.world_point(lx, ly)
                dist = math.hypot(px - wx, py - wy)
                if dist <= best_dist:
                    best_dist = dist
                    best_pt = (wx, wy)
                    best_source = "piece_centerline"

            for lx, ly in _extract_boundary_bbox_corners(part_def):
                wx, wy = piece.world_point(lx, ly)
                dist = math.hypot(px - wx, py - wy)
                if dist < best_dist:
                    best_dist = dist
                    best_pt = (wx, wy)
                    best_source = "piece_corner"

        if best_pt is None:
            return None
        return SnapResult(point=QPointF(best_pt[0], best_pt[1]), snapped=True, source=best_source)

    def _find_nearest_space_anchor(
        self,
        px: float,
        py: float,
        canvas: TrackCanvas,
        threshold: float,
    ) -> SnapResult | None:
        underlay = canvas.space_underlay
        if underlay is None or not underlay.is_valid:
            return None

        polygons = (*underlay.outer_polygons, *underlay.hole_polygons)

        # Vertices take precedence over wall edges
        best_v_dist = threshold
        best_v_pt: tuple[float, float] | None = None
        for poly in polygons:
            for vx, vy in poly:
                dist = math.hypot(px - vx, py - vy)
                if dist <= best_v_dist:
                    best_v_dist = dist
                    best_v_pt = (vx, vy)
        if best_v_pt is not None:
            return SnapResult(
                point=QPointF(best_v_pt[0], best_v_pt[1]),
                snapped=True,
                source="space_vertex",
            )

        best_e_dist = threshold
        best_e_pt: tuple[float, float] | None = None
        for poly in polygons:
            n = len(poly)
            if n < 2:
                continue
            for idx in range(n):
                ax, ay = poly[idx]
                bx, by = poly[(idx + 1) % n]
                proj_x, proj_y, dist = project_point_to_segment(px, py, ax, ay, bx, by)
                if dist <= best_e_dist:
                    best_e_dist = dist
                    best_e_pt = (proj_x, proj_y)
        if best_e_pt is not None:
            return SnapResult(
                point=QPointF(best_e_pt[0], best_e_pt[1]),
                snapped=True,
                source="space_edge",
            )
        return None

    def _find_nearest_grid_intersection(
        self,
        px: float,
        py: float,
        canvas: TrackCanvas,
        threshold: float,
    ) -> SnapResult | None:
        if not canvas.show_grid:
            return None
        spacing = canvas.grid_spacing_mm
        if spacing <= 1e-6:
            return None
        gx = round(px / spacing) * spacing
        gy = round(py / spacing) * spacing
        if math.hypot(px - gx, py - gy) <= threshold:
            return SnapResult(point=QPointF(gx, gy), snapped=True, source="grid")
        return None

    def _resolve_target(
        self,
        origin: QPointF,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifier,
        canvas: TrackCanvas,
    ) -> tuple[QPointF, SnapResult]:
        snap = self.snap_point(scene_pos, canvas)
        pt = snap.point
        if bool(modifiers & Qt.KeyboardModifier.ShiftModifier):
            pt = constrain_angle_45(origin, pt)
            snap = SnapResult(point=pt, snapped=snap.snapped, source=snap.source)
        return pt, snap

    def handle_mouse_press(
        self,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifier,
        canvas: TrackCanvas,
    ) -> None:
        """Process left-button press in ``ToolMode.MEASURE``."""
        if self._state in (RulerState.IDLE, RulerState.PINNED):
            snap = self.snap_point(scene_pos, canvas)
            self._origin = QPointF(snap.point)
            self._target = QPointF(snap.point)
            self._last_snap = snap
            self._state = RulerState.MEASURING
            self._press_scene_pos = QPointF(scene_pos)
            self._dragged = False
            return

        if self._state == RulerState.MEASURING and self._origin is not None:
            pt, snap = self._resolve_target(self._origin, scene_pos, modifiers, canvas)
            self._target = pt
            self._last_snap = snap
            self._state = RulerState.PINNED
            self._press_scene_pos = None
            self._dragged = False

    def handle_mouse_move(
        self,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifier,
        canvas: TrackCanvas,
    ) -> None:
        """Process cursor movement in ``ToolMode.MEASURE``."""
        if self._state == RulerState.MEASURING and self._origin is not None:
            if self._press_scene_pos is not None:
                moved = math.hypot(
                    scene_pos.x() - self._press_scene_pos.x(),
                    scene_pos.y() - self._press_scene_pos.y(),
                )
                if moved >= _DRAG_LOCK_THRESHOLD:
                    self._dragged = True
            pt, snap = self._resolve_target(self._origin, scene_pos, modifiers, canvas)
            self._target = pt
            self._last_snap = snap
            return

        self._last_snap = self.snap_point(scene_pos, canvas)

    def handle_mouse_release(
        self,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifier,
        canvas: TrackCanvas,
    ) -> None:
        """Process left-button release in ``ToolMode.MEASURE`` (locks drag measurements)."""
        if self._state == RulerState.MEASURING and self._dragged and self._origin is not None:
            pt, snap = self._resolve_target(self._origin, scene_pos, modifiers, canvas)
            self._target = pt
            self._last_snap = snap
            self._state = RulerState.PINNED
            self._press_scene_pos = None
            self._dragged = False
