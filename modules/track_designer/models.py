"""Track piece geometry catalog, placed instances, and circuit graph model."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TrackBrand(Enum):
    """Supported physical slot car track system specifications."""

    CARRERA = "carrera"
    SCALEXTRIC = "scalextric"
    NINCO = "ninco"


class TrackPieceType(Enum):
    """Standard catalog of slot car track piece geometries."""

    STRAIGHT_STANDARD = "straight_standard"
    STRAIGHT_SHORT = "straight_short"
    CURVE_R1_45 = "curve_r1_45"
    CURVE_R2_45 = "curve_r2_45"
    CURVE_R3_22_5 = "curve_r3_22_5"
    CROSSOVER = "crossover"
    LANE_CHANGER = "lane_changer"


def normalize_angle_deg(angle_deg: float) -> float:
    """Normalize an angle in degrees to the half-open range ``[0.0, 360.0)``."""
    return angle_deg % 360.0


def angular_difference_deg(angle_a: float, angle_b: float) -> float:
    """Return the smallest absolute angular difference in degrees in ``[0.0, 180.0]``."""
    diff = abs(normalize_angle_deg(angle_a) - normalize_angle_deg(angle_b))
    return min(diff, 360.0 - diff)


@dataclass(frozen=True, slots=True)
class PortPose:
    """World-space position and orientation of a track piece connection port."""

    x: float
    y: float
    travel_angle_deg: float
    outward_angle_deg: float


@dataclass(frozen=True, slots=True)
class TrackPieceDefinition:
    """Physical geometry specification for a track piece type."""

    piece_type: TrackPieceType
    display_name: str
    length_mm: float
    radius_mm: float = 0.0
    angle_deg: float = 0.0
    lane_count: int = 2
    lane_spacing_mm: float = 99.0
    track_width_mm: float = 198.0
    brand: TrackBrand = TrackBrand.CARRERA
    swaps_lanes: bool = False

    @property
    def is_curved(self) -> bool:
        """Return True if this piece is a curved arc segment."""
        return self.angle_deg != 0.0 and self.radius_mm > 0.0

    def lane_offset_mm(self, lane_index: int) -> float:
        """Return signed lateral offset (mm) from centerline for 0-based ``lane_index``."""
        if lane_index < 0 or lane_index >= self.lane_count:
            msg = f"Invalid lane_index {lane_index} for {self.lane_count}-lane piece."
            raise ValueError(msg)
        center_idx = (self.lane_count - 1) / 2.0
        return (lane_index - center_idx) * self.lane_spacing_mm

    def lane_length_mm(self, lane_index: int) -> float:
        """Return physical slot length (mm) for 0-based ``lane_index``."""
        offset = self.lane_offset_mm(lane_index)
        if self.is_curved:
            # In Qt clockwise coordinates, positive angle turns toward +Y,
            # so positive lateral offset is toward the inside of the turn.
            lane_radius = max(1.0, self.radius_mm - offset)
            return abs(math.radians(self.angle_deg)) * lane_radius
        if self.swaps_lanes:
            return math.hypot(self.length_mm, self.lane_spacing_mm)
        return self.length_mm

    def end_pose_local(self) -> tuple[float, float, float]:
        """Return ``(dx, dy, dtheta_deg)`` of port 1 relative to port 0 at ``(0, 0, 0°)``."""
        if not self.is_curved:
            return (self.length_mm, 0.0, 0.0)
        theta = math.radians(self.angle_deg)
        dx = self.radius_mm * math.sin(theta)
        dy = self.radius_mm * (1.0 - math.cos(theta))
        return (dx, dy, self.angle_deg)


def _build_brand_catalog(
    brand: TrackBrand,
    straight_std: float,
    straight_short: float,
    r1_radius: float,
    r2_radius: float,
    r3_radius: float,
    lane_spacing: float,
    track_width: float,
) -> dict[TrackPieceType, TrackPieceDefinition]:
    return {
        TrackPieceType.STRAIGHT_STANDARD: TrackPieceDefinition(
            piece_type=TrackPieceType.STRAIGHT_STANDARD,
            display_name="Standard Straight",
            length_mm=straight_std,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
        ),
        TrackPieceType.STRAIGHT_SHORT: TrackPieceDefinition(
            piece_type=TrackPieceType.STRAIGHT_SHORT,
            display_name="Short Straight",
            length_mm=straight_short,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
        ),
        TrackPieceType.CURVE_R1_45: TrackPieceDefinition(
            piece_type=TrackPieceType.CURVE_R1_45,
            display_name="Curve R1 45°",
            length_mm=round(math.radians(45.0) * r1_radius, 2),
            radius_mm=r1_radius,
            angle_deg=45.0,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
        ),
        TrackPieceType.CURVE_R2_45: TrackPieceDefinition(
            piece_type=TrackPieceType.CURVE_R2_45,
            display_name="Curve R2 45°",
            length_mm=round(math.radians(45.0) * r2_radius, 2),
            radius_mm=r2_radius,
            angle_deg=45.0,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
        ),
        TrackPieceType.CURVE_R3_22_5: TrackPieceDefinition(
            piece_type=TrackPieceType.CURVE_R3_22_5,
            display_name="Curve R3 22.5°",
            length_mm=round(math.radians(22.5) * r3_radius, 2),
            radius_mm=r3_radius,
            angle_deg=22.5,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
        ),
        TrackPieceType.CROSSOVER: TrackPieceDefinition(
            piece_type=TrackPieceType.CROSSOVER,
            display_name="Crossover",
            length_mm=straight_std,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
            swaps_lanes=True,
        ),
        TrackPieceType.LANE_CHANGER: TrackPieceDefinition(
            piece_type=TrackPieceType.LANE_CHANGER,
            display_name="Lane Changer",
            length_mm=straight_std,
            lane_spacing_mm=lane_spacing,
            track_width_mm=track_width,
            brand=brand,
            swaps_lanes=False,
        ),
    }


TRACK_CATALOGS: dict[TrackBrand, dict[TrackPieceType, TrackPieceDefinition]] = {
    TrackBrand.CARRERA: _build_brand_catalog(
        brand=TrackBrand.CARRERA,
        straight_std=345.0,
        straight_short=115.0,
        r1_radius=300.0,
        r2_radius=498.0,
        r3_radius=696.0,
        lane_spacing=99.0,
        track_width=198.0,
    ),
    TrackBrand.SCALEXTRIC: _build_brand_catalog(
        brand=TrackBrand.SCALEXTRIC,
        straight_std=350.0,
        straight_short=175.0,
        r1_radius=216.0,
        r2_radius=372.0,
        r3_radius=528.0,
        lane_spacing=78.0,
        track_width=156.0,
    ),
    TrackBrand.NINCO: _build_brand_catalog(
        brand=TrackBrand.NINCO,
        straight_std=400.0,
        straight_short=200.0,
        r1_radius=250.0,
        r2_radius=430.0,
        r3_radius=610.0,
        lane_spacing=90.0,
        track_width=180.0,
    ),
}


def get_parts_manager_catalog(
    filter_criteria: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Query the loaded ``parts_manager`` module for universal track part definitions.

    Uses ``ModuleManager`` dynamically so ``track_designer`` maintains zero static
    imports on ``parts_manager``. Returns an empty list if ``parts_manager`` is not loaded.
    """
    from slotforge.modules.loader import get_module_manager

    parts_module = get_module_manager().get_module("parts_manager")
    if parts_module is None:
        return []
    engine = parts_module.get_engine()
    if engine is None or not hasattr(engine, "get_catalog"):
        return []
    result = engine.get_catalog(filter_criteria)
    return list(result) if isinstance(result, list) else []


def get_piece_catalog(
    brand: TrackBrand = TrackBrand.CARRERA,
) -> dict[TrackPieceType, TrackPieceDefinition]:
    """Return the track piece definition catalog for ``brand``.

    Enriches standard dimensions from ``parts_manager`` when loaded, falling back to
    built-in ``TRACK_CATALOGS`` defaults when running standalone.
    """
    catalog = dict(TRACK_CATALOGS[brand])
    external_parts = get_parts_manager_catalog({"brand": brand.value})
    if not external_parts:
        return catalog

    # Derive track width from the first matching catalog part with valid Layer 1 surface
    for part in external_parts:
        surface = part.get("surface")
        if not isinstance(surface, dict):
            continue
        width = float(surface.get("width_mm", 0.0))
        length = float(surface.get("length_mm", 0.0))
        category = str(part.get("category", "")).lower()
        name = str(part.get("name", "")).lower()
        if width > 0.0 and length > 0.0 and "straight" in category and "standard" in name:
            base = catalog[TrackPieceType.STRAIGHT_STANDARD]
            catalog[TrackPieceType.STRAIGHT_STANDARD] = TrackPieceDefinition(
                piece_type=base.piece_type,
                display_name=base.display_name,
                length_mm=length,
                radius_mm=base.radius_mm,
                angle_deg=base.angle_deg,
                lane_count=base.lane_count,
                lane_spacing_mm=round(width / max(1, base.lane_count), 2),
                track_width_mm=width,
                brand=brand,
                swaps_lanes=base.swaps_lanes,
            )
            break

    return catalog


def get_piece_definition(
    piece_type: TrackPieceType,
    brand: TrackBrand = TrackBrand.CARRERA,
) -> TrackPieceDefinition:
    """Return the ``TrackPieceDefinition`` for ``piece_type`` and ``brand``."""
    return get_piece_catalog(brand)[piece_type]


@dataclass
class PlacedPiece:
    """An individual track piece placed on the 2D layout canvas."""

    piece_id: str
    piece_type: TrackPieceType
    x: float
    y: float
    angle: float = 0.0
    brand: TrackBrand = TrackBrand.CARRERA
    connections: dict[int, tuple[str, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.angle = normalize_angle_deg(self.angle)

    @property
    def definition(self) -> TrackPieceDefinition:
        """Return the physical geometry definition for this placed piece."""
        return get_piece_definition(self.piece_type, self.brand)

    def local_to_world(self, local_x: float, local_y: float) -> tuple[float, float]:
        """Transform a local piece coordinate ``(local_x, local_y)`` to world mm."""
        rad = math.radians(self.angle)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        world_x = self.x + (local_x * cos_a - local_y * sin_a)
        world_y = self.y + (local_x * sin_a + local_y * cos_a)
        return (world_x, world_y)

    def get_port_pose(self, port: int) -> PortPose:
        """Return world-space ``PortPose`` for port ``0`` (start) or ``1`` (end)."""
        if port == 0:
            return PortPose(
                x=self.x,
                y=self.y,
                travel_angle_deg=self.angle,
                outward_angle_deg=normalize_angle_deg(self.angle + 180.0),
            )
        if port == 1:
            dx, dy, dtheta = self.definition.end_pose_local()
            end_x, end_y = self.local_to_world(dx, dy)
            end_angle = normalize_angle_deg(self.angle + dtheta)
            return PortPose(
                x=end_x,
                y=end_y,
                travel_angle_deg=end_angle,
                outward_angle_deg=end_angle,
            )
        msg = f"Invalid port index {port}; expected 0 or 1."
        raise ValueError(msg)

    def bounding_box(self) -> tuple[float, float, float, float]:
        """Return ``(min_x, min_y, max_x, max_y)`` in world mm."""
        defn = self.definition
        half_w = defn.track_width_mm / 2.0
        sample_points: list[tuple[float, float]] = []

        if defn.is_curved:
            steps = 8
            for step in range(steps + 1):
                frac = step / steps
                theta = math.radians(defn.angle_deg * frac)
                for r_offset in (-half_w, half_w):
                    r = defn.radius_mm + r_offset
                    lx = r * math.sin(theta)
                    ly = defn.radius_mm - r * math.cos(theta)
                    sample_points.append(self.local_to_world(lx, ly))
        else:
            for lx in (0.0, defn.length_mm):
                for ly in (-half_w, half_w):
                    sample_points.append(self.local_to_world(lx, ly))

        xs = [pt[0] for pt in sample_points]
        ys = [pt[1] for pt in sample_points]
        return (min(xs), min(ys), max(xs), max(ys))

    def to_dict(self) -> dict[str, Any]:
        """Serialize this placed piece to a JSON-compatible dictionary."""
        return {
            "piece_id": self.piece_id,
            "piece_type": self.piece_type.value,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "angle": round(self.angle, 4),
            "brand": self.brand.value,
            "connections": {
                str(port): [target_id, target_port]
                for port, (target_id, target_port) in sorted(self.connections.items())
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlacedPiece:
        """Deserialize a ``PlacedPiece`` from a dictionary."""
        raw_connections = data.get("connections", {})
        connections: dict[int, tuple[str, int]] = {}
        if isinstance(raw_connections, dict):
            for port_key, target in raw_connections.items():
                if isinstance(target, (list, tuple)) and len(target) == 2:
                    connections[int(port_key)] = (str(target[0]), int(target[1]))

        return cls(
            piece_id=str(data["piece_id"]),
            piece_type=TrackPieceType(str(data["piece_type"])),
            x=float(data["x"]),
            y=float(data["y"]),
            angle=float(data.get("angle", 0.0)),
            brand=TrackBrand(str(data.get("brand", TrackBrand.CARRERA.value))),
            connections=connections,
        )


class CircuitGraph:
    """Graph model of interconnected slot car track pieces."""

    def __init__(self) -> None:
        self._pieces: dict[str, PlacedPiece] = {}

    @property
    def pieces(self) -> dict[str, PlacedPiece]:
        """Return mapping of ``piece_id`` to ``PlacedPiece``."""
        return self._pieces

    def __len__(self) -> int:
        return len(self._pieces)

    def add_piece(self, piece: PlacedPiece) -> None:
        """Register a placed piece in the circuit graph."""
        self._pieces[piece.piece_id] = piece

    def get_piece(self, piece_id: str) -> PlacedPiece | None:
        """Return the ``PlacedPiece`` for ``piece_id``, or ``None``."""
        return self._pieces.get(piece_id)

    def remove_piece(self, piece_id: str) -> bool:
        """Remove a piece and detach all reciprocal connections."""
        piece = self._pieces.pop(piece_id, None)
        if piece is None:
            return False

        for _port, (other_id, other_port) in list(piece.connections.items()):
            other = self._pieces.get(other_id)
            if other is not None and other.connections.get(other_port) == (piece_id, _port):
                del other.connections[other_port]
        piece.connections.clear()
        return True

    def clear(self) -> None:
        """Remove all pieces from the circuit graph."""
        self._pieces.clear()

    def disconnect(self, piece_id: str, port: int) -> bool:
        """Detach any connection on ``(piece_id, port)`` and its reciprocal peer."""
        piece = self._pieces.get(piece_id)
        if piece is None or port not in piece.connections:
            return False

        other_id, other_port = piece.connections.pop(port)
        other = self._pieces.get(other_id)
        if other is not None and other.connections.get(other_port) == (piece_id, port):
            del other.connections[other_port]
        return True

    def connect(self, piece_a_id: str, port_a: int, piece_b_id: str, port_b: int) -> bool:
        """Connect ``(piece_a_id, port_a)`` to ``(piece_b_id, port_b)`` reciprocally."""
        if piece_a_id == piece_b_id:
            return False
        if port_a not in (0, 1) or port_b not in (0, 1):
            return False

        piece_a = self._pieces.get(piece_a_id)
        piece_b = self._pieces.get(piece_b_id)
        if piece_a is None or piece_b is None:
            return False

        self.disconnect(piece_a_id, port_a)
        self.disconnect(piece_b_id, port_b)

        piece_a.connections[port_a] = (piece_b_id, port_b)
        piece_b.connections[port_b] = (piece_a_id, port_a)
        return True

    def get_open_ports(self) -> list[tuple[str, int, PortPose]]:
        """Return all unconnected ``(piece_id, port_index, PortPose)`` tuples."""
        open_ports: list[tuple[str, int, PortPose]] = []
        for piece_id, piece in self._pieces.items():
            for port in (0, 1):
                if port not in piece.connections:
                    open_ports.append((piece_id, port, piece.get_port_pose(port)))
        return open_ports

    def connected_components(self) -> list[set[str]]:
        """Return connected components of piece IDs in the circuit graph."""
        visited: set[str] = set()
        components: list[set[str]] = []

        for start_id in self._pieces:
            if start_id in visited:
                continue
            component: set[str] = set()
            queue: deque[str] = deque([start_id])
            visited.add(start_id)
            while queue:
                current_id = queue.popleft()
                component.add(current_id)
                current = self._pieces[current_id]
                for other_id, _other_port in current.connections.values():
                    if other_id in self._pieces and other_id not in visited:
                        visited.add(other_id)
                        queue.append(other_id)
            components.append(component)

        return components

    def calculate_lane_lengths(self) -> dict[int, float]:
        """Calculate total track length (mm) for each 1-indexed lane."""
        if not self._pieces:
            return {1: 0.0, 2: 0.0}

        max_lanes = max(piece.definition.lane_count for piece in self._pieces.values())
        totals: dict[int, float] = dict.fromkeys(range(1, max_lanes + 1), 0.0)

        for piece in self._pieces.values():
            defn = piece.definition
            for lane_idx in range(defn.lane_count):
                totals[lane_idx + 1] += defn.lane_length_mm(lane_idx)

        return {lane: round(length, 2) for lane, length in totals.items()}

    def calculate_bounding_box(self) -> tuple[float, float, float, float]:
        """Return ``(min_x, min_y, max_x, max_y)`` enclosing all placed pieces."""
        if not self._pieces:
            return (0.0, 0.0, 0.0, 0.0)

        boxes = [piece.bounding_box() for piece in self._pieces.values()]
        return (
            round(min(b[0] for b in boxes), 2),
            round(min(b[1] for b in boxes), 2),
            round(max(b[2] for b in boxes), 2),
            round(max(b[3] for b in boxes), 2),
        )

    def _max_connected_seam_gap(self) -> tuple[float, float]:
        max_dist = 0.0
        max_angle = 0.0
        seen_edges: set[frozenset[tuple[str, int]]] = set()

        for piece_id, piece in self._pieces.items():
            for port, (other_id, other_port) in piece.connections.items():
                edge = frozenset({(piece_id, port), (other_id, other_port)})
                if edge in seen_edges:
                    continue
                seen_edges.add(edge)
                other = self._pieces.get(other_id)
                if other is None:
                    continue
                pose_a = piece.get_port_pose(port)
                pose_b = other.get_port_pose(other_port)
                dist = math.hypot(pose_a.x - pose_b.x, pose_a.y - pose_b.y)
                angle_err = abs(
                    angular_difference_deg(pose_a.outward_angle_deg, pose_b.outward_angle_deg)
                    - 180.0
                )
                max_dist = max(max_dist, dist)
                max_angle = max(max_angle, angle_err)

        return (round(max_dist, 2), round(max_angle, 2))

    def calculate_loop_closure(
        self,
        position_tolerance_mm: float = 15.0,
        angle_tolerance_deg: float = 10.0,
    ) -> tuple[bool, float, float, list[str]]:
        """Evaluate whether the circuit forms a closed loop within physical tolerances.

        Returns ``(is_closed_loop, gap_distance_mm, angular_gap_deg, warnings)``.
        """
        warnings: list[str] = []
        if not self._pieces:
            return (False, 0.0, 0.0, ["Circuit has no track pieces."])

        components = self.connected_components()
        if len(components) > 1:
            warnings.append(f"Circuit contains {len(components)} disconnected segments.")

        open_ports = self.get_open_ports()

        if not open_ports:
            seam_dist, seam_angle = self._max_connected_seam_gap()
            if len(components) > 1:
                return (False, seam_dist, seam_angle, warnings)
            if seam_dist > position_tolerance_mm or seam_angle > angle_tolerance_deg:
                warnings.append(
                    f"Connected seam misalignment: {seam_dist:.1f}mm / {seam_angle:.1f}°."
                )
                return (False, seam_dist, seam_angle, warnings)
            return (True, seam_dist, seam_angle, warnings)

        if len(open_ports) == 2 and len(components) == 1:
            _id_a, _port_a, pose_a = open_ports[0]
            _id_b, _port_b, pose_b = open_ports[1]
            gap_dist = round(math.hypot(pose_a.x - pose_b.x, pose_a.y - pose_b.y), 2)
            angle_gap = round(
                abs(
                    angular_difference_deg(pose_a.outward_angle_deg, pose_b.outward_angle_deg)
                    - 180.0
                ),
                2,
            )
            if (
                len(self._pieces) >= 2
                and gap_dist <= position_tolerance_mm
                and angle_gap <= angle_tolerance_deg
            ):
                return (True, gap_dist, angle_gap, warnings)
            warnings.append(
                f"Open loop gap: {gap_dist:.1f}mm distance, {angle_gap:.1f}° angular offset."
            )
            return (False, gap_dist, angle_gap, warnings)

        # Multiple open ports across one or more segments: compute closest pair gap.
        min_gap = float("inf")
        min_angle = 180.0
        for idx in range(len(open_ports)):
            for jdx in range(idx + 1, len(open_ports)):
                piece_i, _port_i, pose_i = open_ports[idx]
                piece_j, _port_j, pose_j = open_ports[jdx]
                if piece_i == piece_j:
                    continue
                dist = math.hypot(pose_i.x - pose_j.x, pose_i.y - pose_j.y)
                if dist < min_gap:
                    min_gap = dist
                    min_angle = abs(
                        angular_difference_deg(pose_i.outward_angle_deg, pose_j.outward_angle_deg)
                        - 180.0
                    )

        gap_val = 0.0 if math.isinf(min_gap) else round(min_gap, 2)
        angle_val = 0.0 if math.isinf(min_gap) else round(min_angle, 2)
        warnings.append(f"Circuit has {len(open_ports)} unconnected terminal ports.")
        return (False, gap_val, angle_val, warnings)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full circuit graph to a dictionary."""
        return {
            "version": 1,
            "pieces": [piece.to_dict() for piece in self._pieces.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CircuitGraph:
        """Deserialize a ``CircuitGraph`` from a dictionary."""
        graph = cls()
        raw_pieces = data.get("pieces", [])
        if not isinstance(raw_pieces, list):
            msg = "Circuit 'pieces' field must be a list."
            raise ValueError(msg)

        for raw_piece in raw_pieces:
            if not isinstance(raw_piece, dict):
                msg = "Each piece entry must be a JSON object."
                raise ValueError(msg)
            graph.add_piece(PlacedPiece.from_dict(raw_piece))

        # Prune any dangling connections pointing to nonexistent piece IDs
        for piece in graph.pieces.values():
            for port, (other_id, _other_port) in list(piece.connections.items()):
                if other_id not in graph.pieces:
                    del piece.connections[port]

        return graph
