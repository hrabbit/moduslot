"""Data models and circuit topology graph for the Track Designer module."""

from __future__ import annotations

import copy
import math
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from PySide6.QtCore import QPointF

PartLookupFn = Callable[[str], dict[str, Any] | None]

IO_INPUT_ROLES: tuple[str, ...] = (
    "lap_gate",
    "sector_gate",
    "pit_entry",
    "pit_exit",
    "speed_trap",
    "marshal_pause",
)
IO_OUTPUT_ROLES: tuple[str, ...] = (
    "start_lights",
    "flag_indicator",
    "power_relay",
    "race_control",
    "car_control",
    "position_tower",
)
ALL_IO_ROLES: tuple[str, ...] = (*IO_INPUT_ROLES, *IO_OUTPUT_ROLES)
GLOBAL_IO_ROLES: tuple[str, ...] = (
    "start_lights",
    "flag_indicator",
    "power_relay",
    "race_control",
    "car_control",
    "position_tower",
    "marshal_pause",
)


def io_direction_for_role(role: str) -> str:
    """Return ``'output'`` for actuator roles and ``'input'`` for sensor roles."""
    return "output" if role in IO_OUTPUT_ROLES else "input"


def normalize_flow_direction(value: object) -> str:
    """Normalize a track flow direction value to ``'forward'`` or ``'reverse'``."""
    return "reverse" if str(value or "").strip().lower() == "reverse" else "forward"


def normalize_track_mode(value: object) -> Literal["analog", "digital"]:
    """Normalize a track electrical mode value to ``'analog'`` or ``'digital'``."""
    return "digital" if str(value or "").strip().lower() == "digital" else "analog"


@dataclass
class IoNode:
    """Logical I/O sensor or actuator marker (piece-anchored or track-wide global)."""

    node_id: str
    label: str
    direction: str
    role: str
    instance_id: str | None = None
    lane: str | None = "all"
    offset_mm: float | None = 0.0
    bound_endpoint: str = ""

    @property
    def is_global(self) -> bool:
        """Return True when this node is track-wide (not anchored to a placed piece)."""
        return not (self.instance_id and self.instance_id.strip())

    @property
    def scope(self) -> str:
        """Return ``'global'`` for track-wide nodes and ``'piece'`` for piece-anchored nodes."""
        return "global" if self.is_global else "piece"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this I/O node to a JSON-compatible dictionary."""
        if self.is_global:
            return {
                "node_id": self.node_id,
                "label": self.label,
                "direction": self.direction,
                "role": self.role,
                "scope": "global",
                "instance_id": None,
                "lane": None,
                "offset_mm": None,
                "bound_endpoint": self.bound_endpoint,
            }
        return {
            "node_id": self.node_id,
            "label": self.label,
            "direction": self.direction,
            "role": self.role,
            "instance_id": self.instance_id,
            "lane": self.lane or "all",
            "offset_mm": float(self.offset_mm if self.offset_mm is not None else 0.0),
            "bound_endpoint": self.bound_endpoint,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IoNode:
        """Deserialize an ``IoNode`` from a saved track dictionary entry."""
        role = str(data.get("role", "sector_gate")).strip() or "sector_gate"
        raw_dir = str(data.get("direction", "")).strip().lower()
        direction = raw_dir if raw_dir in {"input", "output"} else io_direction_for_role(role)
        raw_instance = data.get("instance_id")
        raw_scope = str(data.get("scope", "")).strip().lower()
        cleaned_instance = str(raw_instance).strip() if raw_instance is not None else ""
        is_global = raw_scope == "global" or not cleaned_instance
        if is_global:
            return cls(
                node_id=str(data.get("node_id") or f"io_{uuid.uuid4().hex[:8]}"),
                label=str(data.get("label", "Global I/O")).strip() or "Global I/O",
                direction=direction,
                role=role,
                instance_id=None,
                lane=None,
                offset_mm=None,
                bound_endpoint=str(data.get("bound_endpoint", "")).strip(),
            )
        raw_lane = data.get("lane")
        lane = str(raw_lane).strip() if raw_lane is not None else "all"
        raw_offset = data.get("offset_mm")
        return cls(
            node_id=str(data.get("node_id") or f"io_{uuid.uuid4().hex[:8]}"),
            label=str(data.get("label", "I/O Marker")).strip() or "I/O Marker",
            direction=direction,
            role=role,
            instance_id=cleaned_instance,
            lane=lane or "all",
            offset_mm=float(raw_offset if raw_offset is not None else 0.0),
            bound_endpoint=str(data.get("bound_endpoint", "")).strip(),
        )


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


@dataclass(frozen=True)
class OpenTerminalInfo:
    """World-space descriptor for an unconnected Layer 2 ``SlotTerminal`` on a placed piece."""

    instance_id: str
    port_id: str
    terminal_id: str
    lane_index: int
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
    connected_terminals: dict[str, tuple[str, str, str]] = field(default_factory=dict)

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
            "connected_terminals": {
                term_id: [other_id, other_port, other_term]
                for term_id, (other_id, other_port, other_term) in self.connected_terminals.items()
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

        raw_term_conns = data.get("connected_terminals", {})
        connected_terminals: dict[str, tuple[str, str, str]] = {}
        if isinstance(raw_term_conns, dict):
            for local_term, target in raw_term_conns.items():
                if isinstance(target, (list, tuple)) and len(target) == 3:
                    connected_terminals[str(local_term)] = (
                        str(target[0]),
                        str(target[1]),
                        str(target[2]),
                    )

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
            connected_terminals=connected_terminals,
        )


class TrackCircuitGraph:
    """Graph of ``PlacedPiece`` entities forming one or more track islands."""

    def __init__(self) -> None:
        self._pieces: dict[str, PlacedPiece] = {}
        self._seq: int = 0
        self._io_nodes: dict[str, IoNode] = {}
        self._io_seq: int = 0
        self.space_underlay_path: str | None = None
        self.part_lookup: PartLookupFn | None = None
        self.flow_direction: str = "forward"
        self.track_mode: Literal["analog", "digital"] = "analog"

    def next_io_node_id(self) -> str:
        """Generate a unique sequential I/O node identifier (``io_1``, ``io_2``, ...)."""
        self._io_seq += 1
        candidate = f"io_{self._io_seq}"
        while candidate in self._io_nodes:
            self._io_seq += 1
            candidate = f"io_{self._io_seq}"
        return candidate

    @property
    def io_nodes(self) -> dict[str, IoNode]:
        """Return the internal mapping of ``node_id -> IoNode``."""
        return self._io_nodes

    def add_io_node(self, node: IoNode) -> IoNode:
        """Insert or replace an ``IoNode`` in the circuit graph."""
        self._io_nodes[node.node_id] = node
        return node

    def get_io_node(self, node_id: str) -> IoNode | None:
        """Return the ``IoNode`` for ``node_id``, or ``None``."""
        return self._io_nodes.get(node_id)

    def remove_io_node(self, node_id: str) -> IoNode | None:
        """Remove and return the ``IoNode`` for ``node_id``, or ``None``."""
        return self._io_nodes.pop(node_id, None)

    def get_io_nodes_for_piece(self, instance_id: str) -> list[IoNode]:
        """Return all ``IoNode`` markers attached to ``instance_id``."""
        return [node for node in self._io_nodes.values() if node.instance_id == instance_id]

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
        """Remove ``instance_id`` and cleanly unlink any connected neighbor ports & terminals."""
        piece = self._pieces.pop(instance_id, None)
        if piece is None:
            return None
        for local_port, (other_id, other_port) in list(piece.connected_ports.items()):
            other = self._pieces.get(other_id)
            if other is not None and other.connected_ports.get(other_port) == (
                instance_id,
                local_port,
            ):
                del other.connected_ports[other_port]
        for local_term, (other_id, _other_port, other_term) in list(
            piece.connected_terminals.items()
        ):
            other = self._pieces.get(other_id)
            if other is not None:
                recip = other.connected_terminals.get(other_term)
                if recip is not None and recip[0] == instance_id and recip[2] == local_term:
                    del other.connected_terminals[other_term]
        # Clean up any remaining dangling references on neighbors
        for other in self._pieces.values():
            for p_id, target in list(other.connected_ports.items()):
                if target[0] == instance_id:
                    del other.connected_ports[p_id]
            for t_id, t_target in list(other.connected_terminals.items()):
                if t_target[0] == instance_id:
                    del other.connected_terminals[t_id]
        piece.connected_ports.clear()
        piece.connected_terminals.clear()
        for node_id in [
            nid for nid, node in self._io_nodes.items() if node.instance_id == instance_id
        ]:
            del self._io_nodes[node_id]
        return piece

    def clear(self) -> None:
        """Remove all pieces and I/O nodes from the circuit graph."""
        self._pieces.clear()
        self._seq = 0
        self._io_nodes.clear()
        self._io_seq = 0
        self.space_underlay_path = None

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

    def connect_terminals(
        self,
        instance_a: str,
        port_a: str,
        terminal_a: str,
        instance_b: str,
        port_b: str,
        terminal_b: str,
    ) -> bool:
        """Bidirectionally mate two discrete Layer 2 ``SlotTerminal`` pins."""
        piece_a = self._pieces.get(instance_a)
        piece_b = self._pieces.get(instance_b)
        if piece_a is None or piece_b is None or instance_a == instance_b:
            return False
        piece_a.connected_terminals[terminal_a] = (instance_b, port_b, terminal_b)
        piece_b.connected_terminals[terminal_b] = (instance_a, port_a, terminal_a)
        piece_a.connected_ports[port_a] = (instance_b, port_b)
        piece_b.connected_ports[port_b] = (instance_a, port_a)
        return True

    def disconnect_terminal(self, instance_id: str, terminal_id: str) -> bool:
        """Disconnect a single discrete ``SlotTerminal`` and its reciprocal mate."""
        piece = self._pieces.get(instance_id)
        if piece is None or terminal_id not in piece.connected_terminals:
            return False
        other_id, other_port, other_term = piece.connected_terminals.pop(terminal_id)
        other = self._pieces.get(other_id)
        if other is not None:
            recip = other.connected_terminals.get(other_term)
            if recip is not None and recip[0] == instance_id and recip[2] == terminal_id:
                local_port = recip[1]
                del other.connected_terminals[other_term]
                # Remove port-level entry if no remaining terminals on that port link to other
                still_linked = any(
                    t_other == other_id and t_oport == other_port
                    for t_other, t_oport, _t_oterm in piece.connected_terminals.values()
                )
                if not still_linked and piece.connected_ports.get(local_port) == (
                    other_id,
                    other_port,
                ):
                    del piece.connected_ports[local_port]
                other_still_linked = any(
                    t_other == instance_id and t_oport == local_port
                    for t_other, t_oport, _t_oterm in other.connected_terminals.values()
                )
                if not other_still_linked and other.connected_ports.get(other_port) == (
                    instance_id,
                    local_port,
                ):
                    del other.connected_ports[other_port]
        return True

    def disconnect_port(self, instance_id: str, port_id: str) -> bool:
        """Disconnect ``(instance_id, port_id)`` and any reciprocal port/terminal mates."""
        piece = self._pieces.get(instance_id)
        if piece is None:
            return False
        removed = False
        if port_id in piece.connected_ports:
            other_id, other_port = piece.connected_ports.pop(port_id)
            other = self._pieces.get(other_id)
            if other is not None and other.connected_ports.get(other_port) == (
                instance_id,
                port_id,
            ):
                del other.connected_ports[other_port]
            removed = True
        for local_term, (other_id, _other_port, other_term) in list(
            piece.connected_terminals.items()
        ):
            other = self._pieces.get(other_id)
            if other is not None:
                recip = other.connected_terminals.get(other_term)
                if recip is not None and recip[0] == instance_id and recip[1] == port_id:
                    del piece.connected_terminals[local_term]
                    del other.connected_terminals[other_term]
                    removed = True
        return removed

    def get_open_terminals(
        self,
        instance_id: str,
        part_def: dict[str, Any] | None,
    ) -> list[OpenTerminalInfo]:
        """Return all unconnected Layer 2 ``SlotTerminal``s on ``instance_id`` in world space."""
        piece = self._pieces.get(instance_id)
        if piece is None or not isinstance(part_def, dict):
            return []
        raw_ports = part_def.get("ports", [])
        if not isinstance(raw_ports, list):
            return []

        open_terms: list[OpenTerminalInfo] = []
        for port in raw_ports:
            if not isinstance(port, dict):
                continue
            port_id = str(port.get("port_id", "")).strip()
            if not port_id:
                continue
            pos = port.get("position", {})
            nrm = port.get("normal", {})
            lx = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
            ly = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
            ndx = float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0
            ndy = float(nrm.get("dy", -1.0)) if isinstance(nrm, dict) else -1.0
            world_normal = piece.world_normal(ndx, ndy)

            raw_terms = port.get("terminals", [])
            if not isinstance(raw_terms, list) or not raw_terms:
                continue

            port_term_ids = [
                str(t.get("terminal_id", f"{port_id}_L{idx}"))
                for idx, t in enumerate(raw_terms)
                if isinstance(t, dict)
            ]
            # Legacy compatibility: if connected_ports marks this port connected but
            # zero terminal-level records exist for this port, treat all its terminals as mated.
            has_term_records = any(tid in piece.connected_terminals for tid in port_term_ids)
            if port_id in piece.connected_ports and not has_term_records:
                continue

            for idx, term in enumerate(raw_terms):
                if not isinstance(term, dict):
                    continue
                tid = str(term.get("terminal_id", f"{port_id}_L{idx}"))
                if tid in piece.connected_terminals:
                    continue
                lane_idx = int(term.get("lane_index", idx))
                tpos = term.get("position", {})
                tx = float(tpos.get("x", lx)) if isinstance(tpos, dict) else lx
                ty = float(tpos.get("y", ly)) if isinstance(tpos, dict) else ly
                open_terms.append(
                    OpenTerminalInfo(
                        instance_id=instance_id,
                        port_id=port_id,
                        terminal_id=tid,
                        lane_index=lane_idx,
                        world_pos=piece.world_point(tx, ty),
                        world_normal=world_normal,
                    )
                )
        return open_terms

    def get_all_open_terminals(self, part_lookup: PartLookupFn) -> list[OpenTerminalInfo]:
        """Return every unconnected Layer 2 ``SlotTerminal`` across the circuit graph."""
        results: list[OpenTerminalInfo] = []
        for instance_id, piece in self._pieces.items():
            part_def = part_lookup(piece.part_number)
            results.extend(self.get_open_terminals(instance_id, part_def))
        return results

    def get_open_ports(
        self,
        instance_id: str,
        part_def: dict[str, Any] | None,
    ) -> list[OpenPortInfo]:
        """Return all ports on ``instance_id`` that still have unconnected terminals."""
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
            if not port_id:
                continue
            raw_terms = port.get("terminals", [])
            if isinstance(raw_terms, list) and raw_terms:
                port_term_ids = [
                    str(t.get("terminal_id", f"{port_id}_L{idx}"))
                    for idx, t in enumerate(raw_terms)
                    if isinstance(t, dict)
                ]
                has_term_records = any(tid in piece.connected_terminals for tid in port_term_ids)
                if has_term_records:
                    if all(tid in piece.connected_terminals for tid in port_term_ids):
                        continue
                elif port_id in piece.connected_ports:
                    continue
            elif port_id in piece.connected_ports:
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
            neighbors = [other_id for other_id, _other_port in piece.connected_ports.values()]
            neighbors.extend(
                other_id
                for other_id, _other_port, _other_term in piece.connected_terminals.values()
            )
            for other_id in neighbors:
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
            "metadata": {
                "flow_direction": normalize_flow_direction(self.flow_direction),
                "track_mode": normalize_track_mode(self.track_mode),
            },
            "space_underlay_path": self.space_underlay_path,
            "pieces": [piece.to_dict() for piece in self._pieces.values()],
            "io_nodes": [node.to_dict() for node in self._io_nodes.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrackCircuitGraph:
        """Deserialize a ``TrackCircuitGraph`` from a document dictionary."""
        graph = cls()
        raw_metadata = data.get("metadata")
        if isinstance(raw_metadata, dict) and "flow_direction" in raw_metadata:
            graph.flow_direction = normalize_flow_direction(raw_metadata.get("flow_direction"))
        else:
            graph.flow_direction = normalize_flow_direction(data.get("flow_direction", "forward"))
        if isinstance(raw_metadata, dict) and "track_mode" in raw_metadata:
            graph.track_mode = normalize_track_mode(raw_metadata.get("track_mode"))
        else:
            graph.track_mode = normalize_track_mode(data.get("track_mode", "analog"))
        raw_underlay = data.get("space_underlay_path")
        if isinstance(raw_underlay, str) and raw_underlay.strip():
            graph.space_underlay_path = raw_underlay.strip()
        raw_pieces = data.get("pieces", [])
        if isinstance(raw_pieces, list):
            for entry in raw_pieces:
                if isinstance(entry, dict):
                    piece = PlacedPiece.from_dict(copy.deepcopy(entry))
                    graph.add_piece(piece)
        raw_io_nodes = data.get("io_nodes", [])
        if isinstance(raw_io_nodes, list):
            for entry in raw_io_nodes:
                if isinstance(entry, dict):
                    node = IoNode.from_dict(copy.deepcopy(entry))
                    graph.add_io_node(node)
        graph._seq = len(graph._pieces)
        graph._io_seq = len(graph._io_nodes)
        return graph
