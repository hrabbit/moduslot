"""Global topological reconciliation pass for Track Designer circuit graphs.

Scans all currently open Layer 2 ports and terminals on the canvas, verifies
spatial coincidence, opposing outward normals, and discrete terminal alignment,
and automatically registers reciprocal mating edges in the ``TrackCircuitGraph``.
"""

from __future__ import annotations

import math
from typing import Any

from modules.track_designer.models import (
    OpenPortInfo,
    OpenTerminalInfo,
    PartLookupFn,
    TrackCircuitGraph,
)
from modules.track_designer.placement import get_port_spec

DEFAULT_RECONCILE_TOLERANCE_MM = 1.0
DEFAULT_RECONCILE_ANGLE_TOLERANCE_DEG = 2.0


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
        "reconcile_topology expects a TrackCircuitGraph or TrackDesignerEngine instance."
    )


def _match_open_terminals(
    terms_a: list[OpenTerminalInfo],
    terms_b: list[OpenTerminalInfo],
    tolerance_mm: float,
) -> list[tuple[OpenTerminalInfo, OpenTerminalInfo]]:
    """Find a 1-to-1 spatial matching between open terminals within ``tolerance_mm``."""
    if not terms_a or not terms_b:
        return []
    pairs: list[tuple[OpenTerminalInfo, OpenTerminalInfo]] = []
    used_b: set[str] = set()
    for term_a in terms_a:
        best_b: OpenTerminalInfo | None = None
        best_dist = tolerance_mm
        for term_b in terms_b:
            if term_b.terminal_id in used_b:
                continue
            dist = math.hypot(
                term_a.world_pos[0] - term_b.world_pos[0],
                term_a.world_pos[1] - term_b.world_pos[1],
            )
            if dist <= best_dist:
                best_dist = dist
                best_b = term_b
        if best_b is not None:
            used_b.add(best_b.terminal_id)
            pairs.append((term_a, best_b))
    return pairs


def _port_terminal_count(
    graph: TrackCircuitGraph,
    lookup: PartLookupFn,
    port: OpenPortInfo,
) -> int:
    piece = graph.get_piece(port.instance_id)
    if piece is None:
        return 0
    part_def = lookup(piece.part_number)
    if part_def is None:
        return 0
    spec = get_port_spec(part_def, port.port_id)
    return len(spec.terminals) if spec is not None else 0


def reconcile_topology(
    circuit_graph: TrackCircuitGraph | Any,
    tolerance_mm: float = DEFAULT_RECONCILE_TOLERANCE_MM,
    angle_tolerance_deg: float = DEFAULT_RECONCILE_ANGLE_TOLERANCE_DEG,
    *,
    part_lookup: PartLookupFn | None = None,
) -> int:
    """Inspect all open ports in ``circuit_graph`` and automatically mate coincident pairs.

    For each candidate pair of open ports ``(P_A, P_B)`` on distinct pieces:
    1. Outward normals must oppose within ``angle_tolerance_deg``
       (``n_A · n_B <= -cos(angle_tolerance_deg)``).
    2. For equal-lane ports, port origins must coincide within ``tolerance_mm`` AND
       every open terminal on ``P_A`` must align with a corresponding open terminal
       on ``P_B`` within ``tolerance_mm``.
    3. For asymmetric lane-count ports (e.g., 1-lane pit diverter mating to one lane
       of a 2-lane straight), every open terminal on the narrower port must align with
       an open terminal on the wider port within ``tolerance_mm``.

    Returns:
        The number of newly reconciled port mating connections.
    """
    graph, lookup = _resolve_graph_and_lookup(circuit_graph, part_lookup)
    if lookup is None:
        return 0

    tol = float(tolerance_mm)
    cos_limit = -math.cos(math.radians(float(angle_tolerance_deg)))

    open_ports = graph.get_all_open_ports(lookup)
    if len(open_ports) < 2:
        return 0

    open_terminals = graph.get_all_open_terminals(lookup)
    terms_by_port: dict[tuple[str, str], list[OpenTerminalInfo]] = {}
    for term in open_terminals:
        terms_by_port.setdefault((term.instance_id, term.port_id), []).append(term)

    reconciled_count = 0
    mated_port_keys: set[tuple[str, str]] = set()
    mated_term_keys: set[tuple[str, str]] = set()

    for idx_a in range(len(open_ports)):
        pa = open_ports[idx_a]
        key_a = (pa.instance_id, pa.port_id)
        if key_a in mated_port_keys:
            continue

        total_a = _port_terminal_count(graph, lookup, pa)
        avail_terms_a = [
            t
            for t in terms_by_port.get(key_a, [])
            if (t.instance_id, t.terminal_id) not in mated_term_keys
        ]

        for idx_b in range(idx_a + 1, len(open_ports)):
            pb = open_ports[idx_b]
            if pa.instance_id == pb.instance_id:
                continue
            key_b = (pb.instance_id, pb.port_id)
            if key_b in mated_port_keys:
                continue

            # 1. Opposing normal vectors check
            dot = pa.world_normal[0] * pb.world_normal[0] + pa.world_normal[1] * pb.world_normal[1]
            if dot > cos_limit:
                continue

            total_b = _port_terminal_count(graph, lookup, pb)
            avail_terms_b = [
                t
                for t in terms_by_port.get(key_b, [])
                if (t.instance_id, t.terminal_id) not in mated_term_keys
            ]

            origin_dist = math.hypot(
                pa.world_pos[0] - pb.world_pos[0],
                pa.world_pos[1] - pb.world_pos[1],
            )

            # Case A: Ports without discrete terminal definitions (legacy port-only fallback)
            if total_a == 0 and total_b == 0:
                if origin_dist <= tol and graph.connect_ports(
                    pa.instance_id, pa.port_id, pb.instance_id, pb.port_id
                ):
                    mated_port_keys.add(key_a)
                    mated_port_keys.add(key_b)
                    reconciled_count += 1
                    break
                continue

            if not avail_terms_a or not avail_terms_b:
                continue

            # Case B: Equal lane counts require port origin coincidence and full terminal alignment
            if total_a == total_b:
                if origin_dist > tol:
                    continue
                matched = _match_open_terminals(avail_terms_a, avail_terms_b, tol)
                expected = min(len(avail_terms_a), len(avail_terms_b))
                if len(matched) != expected or expected == 0:
                    continue
            else:
                # Case C: Asymmetric lane counts (e.g. 1-lane pit onto 2-lane main track)
                matched = _match_open_terminals(avail_terms_a, avail_terms_b, tol)
                expected = min(total_a, total_b)
                if len(matched) < expected or expected == 0:
                    continue

            # Register every aligned terminal mate in the graph
            any_connected = False
            for term_a, term_b in matched:
                if graph.connect_terminals(
                    term_a.instance_id,
                    term_a.port_id,
                    term_a.terminal_id,
                    term_b.instance_id,
                    term_b.port_id,
                    term_b.terminal_id,
                ):
                    mated_term_keys.add((term_a.instance_id, term_a.terminal_id))
                    mated_term_keys.add((term_b.instance_id, term_b.terminal_id))
                    any_connected = True

            if any_connected:
                reconciled_count += 1
                # Refresh remaining open terminals for port A; mark fully closed ports done
                avail_terms_a = [
                    t
                    for t in terms_by_port.get(key_a, [])
                    if (t.instance_id, t.terminal_id) not in mated_term_keys
                ]
                if not avail_terms_a:
                    mated_port_keys.add(key_a)
                rem_b = [
                    t
                    for t in terms_by_port.get(key_b, [])
                    if (t.instance_id, t.terminal_id) not in mated_term_keys
                ]
                if not rem_b:
                    mated_port_keys.add(key_b)
                if key_a in mated_port_keys:
                    break

    return reconciled_count
