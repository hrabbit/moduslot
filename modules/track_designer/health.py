"""Circuit health evaluation, slop-tolerance loop closure, and lane continuity analyzer."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from modules.track_designer.models import (
    OpenPortInfo,
    PartLookupFn,
    TrackCircuitGraph,
)

DEFAULT_SLOP_GAP_TOLERANCE_MM = 15.0
DEFAULT_SLOP_ANGLE_TOLERANCE_DEG = 5.0


class CircuitHealthState(StrEnum):
    """Canonical health states for a Track Designer circuit layout."""

    EMPTY = "EMPTY"
    CLOSED_CIRCUIT = "CLOSED_CIRCUIT"
    CLOSED_CIRCUIT_WITH_SLOP = "CLOSED_CIRCUIT_WITH_SLOP"
    OPEN_CIRCUIT = "OPEN_CIRCUIT"


@dataclass(frozen=True)
class CircuitHealthReport:
    """Structured output of ``CircuitHealthAnalyzer.evaluate``."""

    state: CircuitHealthState
    status: str
    status_chip: str
    subtitle: str
    is_closed: bool
    is_slop_closed: bool
    has_powerbase: bool
    electrically_continuous: bool
    piece_count: int
    open_port_count: int
    gap_mm: float
    angle_deflection_deg: float
    lane_lengths_m: dict[str, float]
    slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None


def _resolve_graph_and_lookup(
    circuit_graph: Any,
    part_lookup: PartLookupFn | None,
) -> tuple[TrackCircuitGraph, PartLookupFn | None]:
    """Accept either a ``TrackCircuitGraph`` or a ``TrackDesignerEngine``."""
    if isinstance(circuit_graph, TrackCircuitGraph):
        lookup = part_lookup if part_lookup is not None else circuit_graph.part_lookup
        return circuit_graph, lookup
    if hasattr(circuit_graph, "graph") and isinstance(circuit_graph.graph, TrackCircuitGraph):
        graph = circuit_graph.graph
        lookup = part_lookup
        if lookup is None and hasattr(circuit_graph, "get_part_definition"):
            lookup = circuit_graph.get_part_definition
        if lookup is None:
            lookup = graph.part_lookup
        return graph, lookup
    raise TypeError(
        "CircuitHealthAnalyzer.evaluate expects a TrackCircuitGraph or TrackDesignerEngine."
    )


def _is_powerbase_part(part_def: dict[str, Any] | None) -> bool:
    if not isinstance(part_def, dict):
        return False
    category = str(part_def.get("category") or "").strip().lower()
    if category in {"powerbase", "terminal track"}:
        return True
    electrical = part_def.get("electrical")
    return isinstance(electrical, dict) and bool(electrical.get("is_power_feed"))


def _closest_open_port_pair(
    open_ports: list[OpenPortInfo],
) -> tuple[tuple[OpenPortInfo, OpenPortInfo] | None, float, float]:
    """Return ``((pa, pb), gap_mm, angle_deflection_deg)`` for the closest open port pair."""
    count = len(open_ports)
    if count < 2:
        return (None, 0.0, 0.0)

    best_pair: tuple[OpenPortInfo, OpenPortInfo] | None = None
    best_dist = float("inf")
    for idx_a in range(count):
        pa = open_ports[idx_a]
        for idx_b in range(idx_a + 1, count):
            pb = open_ports[idx_b]
            dist = math.hypot(
                pa.world_pos[0] - pb.world_pos[0],
                pa.world_pos[1] - pb.world_pos[1],
            )
            if dist < best_dist:
                best_dist = dist
                best_pair = (pa, pb)

    if best_pair is None:
        return (None, 0.0, 0.0)

    pa, pb = best_pair
    dot = -(pa.world_normal[0] * pb.world_normal[0] + pa.world_normal[1] * pb.world_normal[1])
    dot = max(-1.0, min(1.0, dot))
    angle_deg = math.degrees(math.acos(dot))
    return (best_pair, best_dist, angle_deg)


def _build_piece_adjacency(
    graph: TrackCircuitGraph,
    slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None,
) -> dict[str, set[str]]:
    """Build undirected piece adjacency including an optional virtual slop-bridge edge."""
    adj: dict[str, set[str]] = {iid: set() for iid in graph.pieces}
    for iid, piece in graph.pieces.items():
        for other_id, _other_port in piece.connected_ports.values():
            if other_id in adj and other_id != iid:
                adj[iid].add(other_id)
                adj[other_id].add(iid)
        for other_id, _other_port, _other_term in piece.connected_terminals.values():
            if other_id in adj and other_id != iid:
                adj[iid].add(other_id)
                adj[other_id].add(iid)
    if slop_bridge is not None:
        pa, pb = slop_bridge
        if pa.instance_id in adj and pb.instance_id in adj and pa.instance_id != pb.instance_id:
            adj[pa.instance_id].add(pb.instance_id)
            adj[pb.instance_id].add(pa.instance_id)
    return adj


def _traverse_reachable(adj: dict[str, set[str]], start_ids: list[str]) -> set[str]:
    """Return all piece IDs reachable from ``start_ids`` via BFS."""
    visited: set[str] = set()
    queue: deque[str] = deque()
    for sid in start_ids:
        if sid in adj and sid not in visited:
            visited.add(sid)
            queue.append(sid)
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def _compute_lane_lengths_m(
    graph: TrackCircuitGraph,
    piece_ids: set[str],
    lookup: PartLookupFn | None,
) -> dict[str, float]:
    """Sum per-lane slot arc lengths (in meters) across ``piece_ids``."""
    if lookup is None:
        return {}
    lane_mm: dict[int, float] = {}
    for iid in piece_ids:
        piece = graph.get_piece(iid)
        if piece is None:
            continue
        part_def = lookup(piece.part_number)
        if not isinstance(part_def, dict):
            continue
        surface = part_def.get("surface", {})
        fallback_len = float(surface.get("length_mm") or 0.0) if isinstance(surface, dict) else 0.0
        slots = part_def.get("slots", [])
        if isinstance(slots, list):
            for idx, slot in enumerate(slots):
                if not isinstance(slot, dict):
                    continue
                seg_len = float(slot.get("arc_length_mm") or 0.0)
                if seg_len <= 0.0:
                    seg_len = fallback_len
                lane_mm[idx] = lane_mm.get(idx, 0.0) + seg_len
    return {f"Lane {idx + 1}": total_mm / 1000.0 for idx, total_mm in sorted(lane_mm.items())}


class CircuitHealthAnalyzer:
    """Evaluates circuit loop closure, slop tolerance bridging, and lane continuity."""

    def __init__(
        self,
        gap_tolerance_mm: float = DEFAULT_SLOP_GAP_TOLERANCE_MM,
        angle_tolerance_deg: float = DEFAULT_SLOP_ANGLE_TOLERANCE_DEG,
        *,
        part_lookup: PartLookupFn | None = None,
    ) -> None:
        self._gap_tolerance_mm = float(gap_tolerance_mm)
        self._angle_tolerance_deg = float(angle_tolerance_deg)
        self._part_lookup = part_lookup

    @property
    def gap_tolerance_mm(self) -> float:
        """Maximum Euclidean gap (mm) permitted for slop-tolerance loop closure."""
        return self._gap_tolerance_mm

    @property
    def angle_tolerance_deg(self) -> float:
        """Maximum angular deflection (deg) permitted for slop-tolerance loop closure."""
        return self._angle_tolerance_deg

    def evaluate(
        self,
        circuit_graph: TrackCircuitGraph | Any,
        *,
        part_lookup: PartLookupFn | None = None,
    ) -> CircuitHealthReport:
        """Evaluate the topological and electrical health of ``circuit_graph``."""
        graph, lookup = _resolve_graph_and_lookup(
            circuit_graph,
            part_lookup if part_lookup is not None else self._part_lookup,
        )
        pieces = graph.all_pieces()
        piece_count = len(pieces)
        if piece_count == 0:
            return CircuitHealthReport(
                state=CircuitHealthState.EMPTY,
                status="No pieces placed",
                status_chip="No pieces placed",
                subtitle="",
                is_closed=False,
                is_slop_closed=False,
                has_powerbase=False,
                electrically_continuous=False,
                piece_count=0,
                open_port_count=0,
                gap_mm=0.0,
                angle_deflection_deg=0.0,
                lane_lengths_m={},
                slop_bridge=None,
            )

        open_ports = graph.get_all_open_ports(lookup) if lookup is not None else []
        powerbase_ids: list[str] = []
        if lookup is not None:
            for piece in pieces:
                if _is_powerbase_part(lookup(piece.part_number)):
                    powerbase_ids.append(piece.instance_id)
        has_powerbase = bool(powerbase_ids)

        # Restrict closure inspection to the active powerbase island when present
        base_adj = _build_piece_adjacency(graph)
        if has_powerbase:
            active_component = _traverse_reachable(base_adj, powerbase_ids)
            active_open_ports = [p for p in open_ports if p.instance_id in active_component]
        else:
            active_component = set(graph.pieces.keys())
            active_open_ports = list(open_ports)

        active_open_count = len(active_open_ports)
        best_pair, gap_mm, angle_deg = _closest_open_port_pair(active_open_ports)

        slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None
        if active_open_count == 0:
            state = CircuitHealthState.CLOSED_CIRCUIT
            status = "Closed Circuit"
            status_chip = "✓ Closed Circuit"
            subtitle = "0 open port(s) • Gap: 0.0 mm | Deflection: 0.0°"
            is_closed = True
            is_slop_closed = False
            gap_mm = 0.0
            angle_deg = 0.0
        elif (
            active_open_count == 2
            and best_pair is not None
            and gap_mm <= self._gap_tolerance_mm
            and angle_deg <= self._angle_tolerance_deg
        ):
            state = CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
            status = "Closed Circuit (Slop)"
            status_chip = "✓ Closed Circuit (Slop)"
            subtitle = f"Gap: {gap_mm:.1f} mm | Deflection: {angle_deg:.1f}°"
            is_closed = True
            is_slop_closed = True
            slop_bridge = best_pair
        else:
            state = CircuitHealthState.OPEN_CIRCUIT
            status = "Open Circuit"
            status_chip = "⚠️ Open Circuit"
            if len(open_ports) >= 2:
                _all_pair, gap_mm, angle_deg = _closest_open_port_pair(open_ports)
                subtitle = (
                    f"{len(open_ports)} open port(s) • "
                    f"Gap: {gap_mm:.1f} mm | Deflection: {angle_deg:.1f}°"
                )
            else:
                subtitle = f"{len(open_ports)} open port(s)"
            is_closed = False
            is_slop_closed = False

        # Route virtual conductor rail continuity across the slop bridge when present
        bridged_adj = _build_piece_adjacency(graph, slop_bridge=slop_bridge)
        if has_powerbase:
            traversed_ids = _traverse_reachable(bridged_adj, powerbase_ids)
        else:
            traversed_ids = set(graph.pieces.keys())

        electrically_continuous = bool(
            is_closed
            and has_powerbase
            and len(traversed_ids) > 0
            and all(len(bridged_adj.get(iid, ())) >= 2 for iid in traversed_ids)
        )

        # Evaluate lane lengths over the traversed loop (or full layout if open/no powerbase)
        metric_piece_ids = (
            traversed_ids if (is_closed and has_powerbase) else set(graph.pieces.keys())
        )
        lane_lengths_m = _compute_lane_lengths_m(graph, metric_piece_ids, lookup)

        return CircuitHealthReport(
            state=state,
            status=status,
            status_chip=status_chip,
            subtitle=subtitle,
            is_closed=is_closed,
            is_slop_closed=is_slop_closed,
            has_powerbase=has_powerbase,
            electrically_continuous=electrically_continuous,
            piece_count=piece_count,
            open_port_count=0 if state == CircuitHealthState.CLOSED_CIRCUIT else len(open_ports),
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deg,
            lane_lengths_m=lane_lengths_m,
            slop_bridge=slop_bridge,
        )
