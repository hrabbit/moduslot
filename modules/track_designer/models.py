"""Data models and circuit topology graph for the Track Designer module."""

from __future__ import annotations

import copy
import math
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QPointF

PartLookupFn = Callable[[str], dict[str, Any] | None]


def transform_local_point(
    lx: float,
    ly: float,
    tx: float,
    ty: float,
    rotation_deg: float,
    is_flipped: bool = False,
) -> tuple[float, float]:
    """Transform a piece-local ``(lx, ly)`` coordinate into canvas world space."""
    mx = -lx if is_flipped else lx
    my = ly
    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    wx = mx * cos_a - my * sin_a + tx
    wy = mx * sin_a + my * cos_a + ty
    return (wx, wy)


def transform_local_normal(
    ndx: float,
    ndy: float,
    rotation_deg: float,
    is_flipped: bool = False,
) -> tuple[float, float]:
    """Transform a piece-local outward unit normal into canvas world space."""
    mnx = -ndx if is_flipped else ndx
    mny = ndy
    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    wnx = mnx * cos_a - mny * sin_a
    wny = mnx * sin_a + mny * cos_a
    length = math.hypot(wnx, wny)
    if length > 1e-9:
        wnx /= length
        wny /= length
    return (wnx, wny)


def compute_mated_transform(
    local_port_pos: tuple[float, float],
    local_port_normal: tuple[float, float],
    target_world_pos: tuple[float, float],
    target_world_normal: tuple[float, float],
    is_flipped: bool = False,
) -> tuple[tuple[float, float], float]:
    """Compute ``((tx, ty), rotation_deg)`` mating a local port to a world target port.

    The mated port's world position equals ``target_world_pos`` and its outward world
    normal equals ``-target_world_normal`` (anti-parallel).
    """
    lx, ly = local_port_pos
    ndx, ndy = local_port_normal
    px, py = target_world_pos
    nx, ny = target_world_normal

    mnx = -ndx if is_flipped else ndx
    mny = ndy
    local_angle = math.atan2(mny, mnx)
    target_angle = math.atan2(-ny, -nx)
    rotation_deg = math.degrees(target_angle - local_angle) % 360.0

    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    mx = -lx if is_flipped else lx
    my = ly
    rx = mx * cos_a - my * sin_a
    ry = mx * sin_a + my * cos_a

    tx = px - rx
    ty = py - ry
    return ((tx, ty), rotation_deg)


@dataclass
class OpenPortInfo:
    """World-space descriptor for an unconnected port on a placed track piece."""

    instance_id: str
    port_id: str
    world_pos: tuple[float, float]
    world_normal: tuple[float, float]


@dataclass
class TrackHead:
    """Active directional building head located at a specific open port."""

    instance_id: str
    port_id: str
    world_pos: tuple[float, float]
    world_normal: tuple[float, float]


@dataclass
class PlacedPiece:
    """An instantiated catalog track piece placed on the 2D layout canvas."""

    part_number: str
    system_id: str = ""
    brand_id: str = ""
    position: tuple[float, float] = (0.0, 0.0)
    rotation_deg: float = 0.0
    is_flipped: bool = False
    z_index: int = 0
    instance_id: str = field(default_factory=lambda: f"piece_{uuid.uuid4().hex[:8]}")
    connected_ports: dict[str, tuple[str, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.position, QPointF):
            self.position = (float(self.position.x()), float(self.position.y()))
        else:
            self.position = (float(self.position[0]), float(self.position[1]))
        self.rotation_deg = float(self.rotation_deg) % 360.0
        self.is_flipped = bool(self.is_flipped)
        self.z_index = int(self.z_index)

    @property
    def qpoint(self) -> QPointF:
        """Return ``position`` as a ``QPointF``."""
        return QPointF(self.position[0], self.position[1])

    def world_point(self, lx: float, ly: float) -> tuple[float, float]:
        """Transform a local point on this piece into canvas world coordinates."""
        return transform_local_point(
            lx,
            ly,
            self.position[0],
            self.position[1],
            self.rotation_deg,
            self.is_flipped,
        )

    def world_normal(self, ndx: float, ndy: float) -> tuple[float, float]:
        """Transform a local outward normal on this piece into canvas world coordinates."""
        return transform_local_normal(ndx, ndy, self.rotation_deg, self.is_flipped)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this placed piece into a JSON-compatible dictionary."""
        return {
            "instance_id": self.instance_id,
            "part_number": self.part_number,
            "system_id": self.system_id,
            "brand_id": self.brand_id,
            "position": [self.position[0], self.position[1]],
            "rotation_deg": self.rotation_deg,
            "is_flipped": self.is_flipped,
            "z_index": self.z_index,
            "connected_ports": {
                port_id: [other_id, other_port]
                for port_id, (other_id, other_port) in self.connected_ports.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlacedPiece:
        """Deserialize a ``PlacedPiece`` from a dictionary."""
        raw_pos = data.get("position", [0.0, 0.0])
        if isinstance(raw_pos, dict):
            pos = (float(raw_pos.get("x", 0.0)), float(raw_pos.get("y", 0.0)))
        elif isinstance(raw_pos, (list, tuple)) and len(raw_pos) >= 2:
            pos = (float(raw_pos[0]), float(raw_pos[1]))
        else:
            pos = (0.0, 0.0)

        raw_conns = data.get("connected_ports", {})
        connected_ports: dict[str, tuple[str, str]] = {}
        if isinstance(raw_conns, dict):
            for local_port, target in raw_conns.items():
                if isinstance(target, (list, tuple)) and len(target) == 2:
                    connected_ports[str(local_port)] = (str(target[0]), str(target[1]))

        return cls(
            instance_id=str(data.get("instance_id") or f"piece_{uuid.uuid4().hex[:8]}"),
            part_number=str(data.get("part_number", "")),
            system_id=str(data.get("system_id", "")),
            brand_id=str(data.get("brand_id", "")),
            position=pos,
            rotation_deg=float(data.get("rotation_deg", 0.0)),
            is_flipped=bool(data.get("is_flipped", False)),
            z_index=int(data.get("z_index", 0)),
            connected_ports=connected_ports,
        )


class TrackCircuitGraph:
    """Graph of ``PlacedPiece`` entities forming one or more track islands."""

    def __init__(self) -> None:
        self._pieces: dict[str, PlacedPiece] = {}
        self._seq: int = 0

    def next_instance_id(self) -> str:
        """Generate a unique sequential instance identifier (``piece_1``, ``piece_2``, ...)."""
        self._seq += 1
        candidate = f"piece_{self._seq}"
        while candidate in self._pieces:
            self._seq += 1
            candidate = f"piece_{self._seq}"
        return candidate

    def __len__(self) -> int:
        return len(self._pieces)

    @property
    def pieces(self) -> dict[str, PlacedPiece]:
        """Return the internal mapping of ``instance_id -> PlacedPiece``."""
        return self._pieces

    def all_pieces(self) -> list[PlacedPiece]:
        """Return all placed pieces sorted by ``z_index`` then insertion order."""
        return sorted(self._pieces.values(), key=lambda p: p.z_index)

    def get_piece(self, instance_id: str) -> PlacedPiece | None:
        """Return the ``PlacedPiece`` for ``instance_id``, or ``None``."""
        return self._pieces.get(instance_id)

    def add_piece(self, piece: PlacedPiece) -> PlacedPiece:
        """Insert ``piece`` into the circuit graph."""
        self._pieces[piece.instance_id] = piece
        return piece

    def remove_piece(self, instance_id: str) -> PlacedPiece | None:
        """Remove ``instance_id`` and cleanly unlink any connected neighbor ports."""
        piece = self._pieces.pop(instance_id, None)
        if piece is None:
            return None
        for other_id, other_port in list(piece.connected_ports.values()):
            other = self._pieces.get(other_id)
            if other is not None and other.connected_ports.get(other_port) == (
                instance_id,
                next(
                    (
                        lp
                        for lp, target in piece.connected_ports.items()
                        if target == (other_id, other_port)
                    ),
                    "",
                ),
            ):
                del other.connected_ports[other_port]
        piece.connected_ports.clear()
        return piece

    def clear(self) -> None:
        """Remove all pieces from the circuit graph."""
        self._pieces.clear()
        self._seq = 0

    def connect_ports(
        self,
        instance_a: str,
        port_a: str,
        instance_b: str,
        port_b: str,
    ) -> bool:
        """Bidirectionally mate ``(instance_a, port_a)`` with ``(instance_b, port_b)``."""
        piece_a = self._pieces.get(instance_a)
        piece_b = self._pieces.get(instance_b)
        if piece_a is None or piece_b is None or instance_a == instance_b:
            return False
        piece_a.connected_ports[port_a] = (instance_b, port_b)
        piece_b.connected_ports[port_b] = (instance_a, port_a)
        return True

    def disconnect_port(self, instance_id: str, port_id: str) -> bool:
        """Disconnect ``(instance_id, port_id)`` and its reciprocal mate."""
        piece = self._pieces.get(instance_id)
        if piece is None or port_id not in piece.connected_ports:
            return False
        other_id, other_port = piece.connected_ports.pop(port_id)
        other = self._pieces.get(other_id)
        if other is not None and other.connected_ports.get(other_port) == (instance_id, port_id):
            del other.connected_ports[other_port]
        return True

    def get_open_ports(
        self,
        instance_id: str,
        part_def: dict[str, Any] | None,
    ) -> list[OpenPortInfo]:
        """Return all unconnected ports on ``instance_id`` in world coordinates."""
        piece = self._pieces.get(instance_id)
        if piece is None or not isinstance(part_def, dict):
            return []
        raw_ports = part_def.get("ports", [])
        if not isinstance(raw_ports, list):
            return []

        open_ports: list[OpenPortInfo] = []
        for port in raw_ports:
            if not isinstance(port, dict):
                continue
            port_id = str(port.get("port_id", "")).strip()
            if not port_id or port_id in piece.connected_ports:
                continue
            pos = port.get("position", {})
            nrm = port.get("normal", {})
            lx = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
            ly = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
            ndx = float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0
            ndy = float(nrm.get("dy", -1.0)) if isinstance(nrm, dict) else -1.0
            open_ports.append(
                OpenPortInfo(
                    instance_id=instance_id,
                    port_id=port_id,
                    world_pos=piece.world_point(lx, ly),
                    world_normal=piece.world_normal(ndx, ndy),
                )
            )
        return open_ports

    def get_all_open_ports(self, part_lookup: PartLookupFn) -> list[OpenPortInfo]:
        """Return every unconnected port across all pieces in the circuit graph."""
        results: list[OpenPortInfo] = []
        for instance_id, piece in self._pieces.items():
            part_def = part_lookup(piece.part_number)
            results.extend(self.get_open_ports(instance_id, part_def))
        return results

    def traverse_island(self, start_instance_id: str) -> list[str]:
        """Return all ``instance_id``s reachable from ``start_instance_id`` via BFS."""
        if start_instance_id not in self._pieces:
            return []
        visited: set[str] = {start_instance_id}
        order: list[str] = []
        queue: deque[str] = deque([start_instance_id])
        while queue:
            current_id = queue.popleft()
            order.append(current_id)
            piece = self._pieces[current_id]
            for other_id, _other_port in piece.connected_ports.values():
                if other_id in self._pieces and other_id not in visited:
                    visited.add(other_id)
                    queue.append(other_id)
        return order

    def get_islands(self) -> list[list[str]]:
        """Partition the circuit graph into connected component islands."""
        seen: set[str] = set()
        islands: list[list[str]] = []
        for instance_id in self._pieces:
            if instance_id in seen:
                continue
            island = self.traverse_island(instance_id)
            seen.update(island)
            islands.append(island)
        return islands

    def to_dict(self) -> dict[str, Any]:
        """Serialize the circuit graph into a JSON-compatible document dictionary."""
        return {
            "schema_version": "1.0",
            "pieces": [piece.to_dict() for piece in self._pieces.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrackCircuitGraph:
        """Deserialize a ``TrackCircuitGraph`` from a document dictionary."""
        graph = cls()
        raw_pieces = data.get("pieces", [])
        if isinstance(raw_pieces, list):
            for entry in raw_pieces:
                if isinstance(entry, dict):
                    piece = PlacedPiece.from_dict(copy.deepcopy(entry))
                    graph.add_piece(piece)
        graph._seq = len(graph._pieces)
        return graph
