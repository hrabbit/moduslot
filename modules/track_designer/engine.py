"""Decoupled background computational engine for the Track Designer module."""

from __future__ import annotations

import copy
import math
import uuid
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.track_designer.models import (
    CircuitGraph,
    PlacedPiece,
    TrackBrand,
    TrackPieceType,
    get_parts_manager_catalog,
    get_piece_catalog,
    get_piece_definition,
    normalize_angle_deg,
)
from slotforge.modules.base import BaseEngine


class TrackDesignerEngine(BaseEngine):
    """Background engine managing circuit geometry, snapping, validation, and undo/redo.

    Runs inside an isolated worker ``QThread`` and never touches PySide6 GUI widgets.
    """

    circuit_updated = Signal(dict)

    def __init__(
        self,
        brand: TrackBrand = TrackBrand.CARRERA,
        max_history: int = 100,
        parts_engine: BaseEngine | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._brand = brand
        self._max_history = max_history
        self._parts_engine = parts_engine
        self._graph = CircuitGraph()
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []

    @property
    def parts_engine(self) -> BaseEngine | None:
        """Return the wired ``parts_manager`` engine, if available."""
        return self._parts_engine

    def set_parts_engine(self, parts_engine: BaseEngine | None) -> None:
        """Bind or update the ``parts_manager`` engine used for catalog lookups."""
        self._parts_engine = parts_engine

    @property
    def brand(self) -> TrackBrand:
        """Return the active track system brand specification."""
        return self._brand

    @property
    def can_undo(self) -> bool:
        """Return True if at least one undo snapshot is available."""
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        """Return True if at least one redo snapshot is available."""
        return bool(self._redo_stack)

    def _push_undo_snapshot(self) -> None:
        snapshot = copy.deepcopy(self._graph.to_dict())
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self._max_history:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _emit_circuit_update(self) -> None:
        validation = self.validate_circuit()
        payload = {
            "pieces": [piece.to_dict() for piece in self._graph.pieces.values()],
            "validation": validation,
            "can_undo": self.can_undo,
            "can_redo": self.can_redo,
        }
        self.circuit_updated.emit(payload)
        self.status_updated.emit(
            {
                "piece_count": validation["piece_count"],
                "is_closed_loop": validation["is_closed_loop"],
            }
        )

    def get_piece(self, piece_id: str) -> PlacedPiece | None:
        """Return a placed piece by ID, or ``None`` if not found."""
        return self._graph.get_piece(piece_id)

    def get_all_pieces(self) -> list[PlacedPiece]:
        """Return a list of all currently placed pieces."""
        return list(self._graph.pieces.values())

    def get_available_parts(
        self,
        filter_criteria: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return available track part definitions from ``parts_manager`` or built-in fallback."""
        criteria = dict(filter_criteria) if filter_criteria is not None else {}
        criteria.setdefault("brand", self._brand.value)
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_catalog"):
            result = self._parts_engine.get_catalog(criteria)
            if isinstance(result, list) and result:
                return list(result)
        catalog = get_parts_manager_catalog(criteria)
        if catalog:
            return catalog
        return [
            {
                "id": defn.piece_type.value,
                "name": defn.display_name,
                "brand": defn.brand.value,
                "surface": {
                    "width_mm": defn.track_width_mm,
                    "length_mm": defn.length_mm,
                },
            }
            for defn in get_piece_catalog(self._brand).values()
        ]

    def add_piece(
        self,
        piece_type: TrackPieceType,
        x: float,
        y: float,
        angle: float = 0.0,
    ) -> str:
        """Add a new track piece to the circuit and return its generated ``piece_id``."""
        self._push_undo_snapshot()
        piece_id = f"piece_{uuid.uuid4().hex[:8]}"
        piece = PlacedPiece(
            piece_id=piece_id,
            piece_type=piece_type,
            x=float(x),
            y=float(y),
            angle=normalize_angle_deg(float(angle)),
            brand=self._brand,
        )
        self._graph.add_piece(piece)
        self._emit_circuit_update()
        return piece_id

    def remove_piece(self, piece_id: str) -> bool:
        """Remove a piece by ID and detach its connections."""
        if self._graph.get_piece(piece_id) is None:
            return False
        self._push_undo_snapshot()
        removed = self._graph.remove_piece(piece_id)
        if removed:
            self._emit_circuit_update()
        return removed

    def move_piece(
        self,
        piece_id: str,
        new_x: float,
        new_y: float,
        new_angle: float,
    ) -> bool:
        """Update a piece's position and orientation in world mm / degrees."""
        piece = self._graph.get_piece(piece_id)
        if piece is None:
            return False

        self._push_undo_snapshot()
        piece.x = float(new_x)
        piece.y = float(new_y)
        piece.angle = normalize_angle_deg(float(new_angle))
        self._emit_circuit_update()
        return True

    def connect_pieces(
        self,
        piece_a_id: str,
        port_a: int,
        piece_b_id: str,
        port_b: int,
    ) -> bool:
        """Connect two piece ports reciprocally."""
        if piece_a_id == piece_b_id or port_a not in (0, 1) or port_b not in (0, 1):
            return False
        if self._graph.get_piece(piece_a_id) is None or self._graph.get_piece(piece_b_id) is None:
            return False

        self._push_undo_snapshot()
        connected = self._graph.connect(piece_a_id, port_a, piece_b_id, port_b)
        if connected:
            self._emit_circuit_update()
        return connected

    def disconnect_port(self, piece_id: str, port: int) -> bool:
        """Disconnect a single port on ``piece_id``."""
        piece = self._graph.get_piece(piece_id)
        if piece is None or port not in piece.connections:
            return False
        self._push_undo_snapshot()
        disconnected = self._graph.disconnect(piece_id, port)
        if disconnected:
            self._emit_circuit_update()
        return disconnected

    def clear_circuit(self) -> None:
        """Remove all pieces from the circuit."""
        if len(self._graph) == 0:
            return
        self._push_undo_snapshot()
        self._graph.clear()
        self._emit_circuit_update()

    def undo(self) -> bool:
        """Revert the circuit to the previous state in the undo stack."""
        if not self._undo_stack:
            return False
        self._redo_stack.append(copy.deepcopy(self._graph.to_dict()))
        previous = self._undo_stack.pop()
        self._graph = CircuitGraph.from_dict(previous)
        self._emit_circuit_update()
        return True

    def redo(self) -> bool:
        """Reapply the next state from the redo stack."""
        if not self._redo_stack:
            return False
        self._undo_stack.append(copy.deepcopy(self._graph.to_dict()))
        nxt = self._redo_stack.pop()
        self._graph = CircuitGraph.from_dict(nxt)
        self._emit_circuit_update()
        return True

    def find_snap_target(
        self,
        piece_id: str,
        x: float,
        y: float,
        angle: float,
        threshold_mm: float = 20.0,
    ) -> dict[str, Any] | None:
        """Find the closest open port within ``threshold_mm`` and return snapped pose.

        Returns a dict with ``x``, ``y``, ``angle``, ``moving_port``, ``target_piece_id``,
        ``target_port``, and ``distance_mm``, or ``None`` if no open port is within range.
        """
        existing = self._graph.get_piece(piece_id)
        if existing is None:
            return None

        candidate = PlacedPiece(
            piece_id=piece_id,
            piece_type=existing.piece_type,
            x=float(x),
            y=float(y),
            angle=normalize_angle_deg(float(angle)),
            brand=existing.brand,
        )
        defn = get_piece_definition(existing.piece_type, existing.brand)
        dx, dy, dtheta = defn.end_pose_local()

        best_match: dict[str, Any] | None = None
        best_dist = threshold_mm

        for target_id, target_port, target_pose in self._graph.get_open_ports():
            if target_id == piece_id:
                continue

            for moving_port in (0, 1):
                moving_pose = candidate.get_port_pose(moving_port)
                dist = math.hypot(moving_pose.x - target_pose.x, moving_pose.y - target_pose.y)
                if dist <= best_dist:
                    best_dist = dist
                    if moving_port == 0:
                        snapped_angle = normalize_angle_deg(target_pose.outward_angle_deg)
                        snapped_x = target_pose.x
                        snapped_y = target_pose.y
                    else:
                        snapped_angle = normalize_angle_deg(
                            target_pose.outward_angle_deg + 180.0 - dtheta
                        )
                        rad = math.radians(snapped_angle)
                        rot_x = dx * math.cos(rad) - dy * math.sin(rad)
                        rot_y = dx * math.sin(rad) + dy * math.cos(rad)
                        snapped_x = target_pose.x - rot_x
                        snapped_y = target_pose.y - rot_y

                    best_match = {
                        "x": round(snapped_x, 4),
                        "y": round(snapped_y, 4),
                        "angle": round(snapped_angle, 4),
                        "moving_port": moving_port,
                        "target_piece_id": target_id,
                        "target_port": target_port,
                        "distance_mm": round(dist, 2),
                    }

        return best_match

    def validate_circuit(
        self,
        position_tolerance_mm: float = 15.0,
        angle_tolerance_deg: float = 10.0,
    ) -> dict[str, Any]:
        """Validate circuit connectivity, lane lengths, and loop closure."""
        is_closed, gap_dist, angular_gap, warnings = self._graph.calculate_loop_closure(
            position_tolerance_mm=position_tolerance_mm,
            angle_tolerance_deg=angle_tolerance_deg,
        )
        return {
            "is_closed_loop": is_closed,
            "gap_distance_mm": gap_dist,
            "angular_gap_deg": angular_gap,
            "lane_lengths_mm": self._graph.calculate_lane_lengths(),
            "piece_count": len(self._graph),
            "bounding_box": self._graph.calculate_bounding_box(),
            "warnings": warnings,
        }

    def export_circuit(self) -> dict[str, Any]:
        """Serialize the current circuit layout and metadata to a dictionary."""
        data = self._graph.to_dict()
        data["brand"] = self._brand.value
        return data

    def import_circuit(self, data: dict[str, Any]) -> bool:
        """Deserialize a circuit layout from ``data`` and replace current state."""
        try:
            brand_val = data.get("brand", self._brand.value)
            new_brand = TrackBrand(str(brand_val))
            new_graph = CircuitGraph.from_dict(data)
        except (KeyError, TypeError, ValueError) as exc:
            self.error_occurred.emit(f"Failed to import circuit: {exc}")
            return False

        self._brand = new_brand
        self._graph = new_graph
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._emit_circuit_update()
        return True
