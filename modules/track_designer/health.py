"""Circuit health evaluation, directed reachability solver, and slop-tolerance closure."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from modules.track_designer.models import (
    OpenPortInfo,
    OpenTerminalInfo,
    PartLookupFn,
    PlacedPiece,
    TrackCircuitGraph,
    normalize_flow_direction,
    normalize_track_mode,
)
from moduslot.core.config import ConfigManager, get_config_manager

SystemLookupFn = Callable[[str], dict[str, Any] | None]

DEFAULT_TOLERANCE_MODE = "dynamic"
DEFAULT_SLOP_PER_PIECE_MM = 2.0
DEFAULT_MIN_GAP_FLOOR_MM = 4.0
DEFAULT_MAX_GAP_CEILING_MM = 25.0
DEFAULT_SLOP_GAP_TOLERANCE_MM = 15.0
DEFAULT_SLOP_ANGLE_TOLERANCE_DEG = 5.0

DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG: dict[str, Any] = {
    "tolerance_mode": DEFAULT_TOLERANCE_MODE,
    "slop_per_piece_mm": DEFAULT_SLOP_PER_PIECE_MM,
    "min_gap_floor_mm": DEFAULT_MIN_GAP_FLOOR_MM,
    "max_gap_ceiling_mm": DEFAULT_MAX_GAP_CEILING_MM,
    "angular_deflection_deg": DEFAULT_SLOP_ANGLE_TOLERANCE_DEG,
}

_NodeState = tuple[str, str, str]  # (instance_id, terminal_id, "in" | "out")


def calculate_allowed_gap_mm(
    piece_count: int,
    *,
    tolerance_mode: str = DEFAULT_TOLERANCE_MODE,
    slop_per_piece_mm: float = DEFAULT_SLOP_PER_PIECE_MM,
    min_gap_floor_mm: float = DEFAULT_MIN_GAP_FLOOR_MM,
    max_gap_ceiling_mm: float = DEFAULT_MAX_GAP_CEILING_MM,
) -> float:
    """Compute the maximum allowable closure gap (mm) for a circuit of ``piece_count`` pieces."""
    mode = str(tolerance_mode).strip().lower()
    ceiling = float(max_gap_ceiling_mm)
    if mode == "fixed":
        return ceiling
    floor = float(min_gap_floor_mm)
    per_piece = float(slop_per_piece_mm)
    return min(ceiling, max(floor, max(0, int(piece_count)) * per_piece))


class CircuitHealthState(StrEnum):
    """Canonical health states for a Track Designer circuit layout."""

    EMPTY = "EMPTY"
    CLOSED_CIRCUIT = "CLOSED_CIRCUIT"
    CLOSED_CIRCUIT_WITH_SLOP = "CLOSED_CIRCUIT_WITH_SLOP"
    OPEN_CIRCUIT = "OPEN_CIRCUIT"


@dataclass(frozen=True)
class MatchedTerminalGap:
    """One matched pair of opposing open Layer 3 slot terminals and their seam metrics."""

    terminal_a: OpenTerminalInfo
    terminal_b: OpenTerminalInfo
    gap_mm: float
    angle_deflection_deg: float


@dataclass(frozen=True)
class FlowDirectionState:
    """Resolved track flow direction, lock state, and directional conflict diagnostics."""

    direction: str = "forward"
    is_locked: bool = False
    has_conflict: bool = False
    conflicting_instance_ids: frozenset[str] = frozenset()
    source: str = "start_grid"
    primary_anchor_id: str | None = None
    anchor_instance_ids: tuple[str, ...] = ()
    anchor_directions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TrackModeState:
    """Resolved track electrical mode (``'analog'`` | ``'digital'``), lock, and conflict state."""

    mode: str = "analog"
    is_locked: bool = False
    lock_reason: str = "none"
    has_conflict: bool = False
    conflicting_instance_ids: frozenset[str] = frozenset()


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
    reachable_open_ports: tuple[OpenPortInfo, ...] = ()
    inert_open_ports: tuple[OpenPortInfo, ...] = ()
    gap_pair: tuple[OpenPortInfo, OpenPortInfo] | None = None
    gap_midpoint: tuple[float, float] | None = None
    reachable_piece_ids: frozenset[str] = frozenset()
    max_allowed_gap_mm: float = 0.0
    max_allowed_deflection_deg: float = DEFAULT_SLOP_ANGLE_TOLERANCE_DEG
    matched_terminal_gaps: tuple[MatchedTerminalGap, ...] = ()
    flow_state: FlowDirectionState = field(default_factory=FlowDirectionState)
    mode_state: TrackModeState = field(default_factory=TrackModeState)


@dataclass(frozen=True)
class _ReachabilityResult:
    """Internal result of one directed multigraph reachability evaluation."""

    is_closed: bool
    reachable_states: frozenset[_NodeState]
    returning_states: frozenset[_NodeState]
    reachable_open_terminals: frozenset[tuple[str, str]]
    return_open_terminals: frozenset[tuple[str, str]]
    reachable_piece_ids: frozenset[str]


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


def is_powerbase_part(part_def: dict[str, Any] | None) -> bool:
    """Return True when ``part_def`` represents a powerbase or power-feed track piece."""
    if not isinstance(part_def, dict):
        return False
    if bool(part_def.get("is_powerbase")):
        return True
    category = str(part_def.get("category") or "").strip().lower()
    if category in {"powerbase", "terminal track"}:
        return True
    electrical = part_def.get("electrical")
    return isinstance(electrical, dict) and bool(electrical.get("is_power_feed"))


def is_start_grid_part(part_def: dict[str, Any] | None) -> bool:
    """Return True when ``part_def`` represents a start-grid track piece."""
    if not isinstance(part_def, dict):
        return False
    if bool(part_def.get("is_start_grid")):
        return True
    category = str(part_def.get("category") or "").strip().lower()
    return category in {"start grid", "start_grid"}


def is_flow_anchor_part(part_def: dict[str, Any] | None) -> bool:
    """Return True when ``part_def`` is a start-grid or powerbase flow anchor."""
    return is_start_grid_part(part_def) or is_powerbase_part(part_def)


def get_directional_part_constraint(part_def: dict[str, Any] | None) -> str | None:
    """Return ``'forward'`` or ``'reverse'`` if ``part_def`` restricts travel direction."""
    if not isinstance(part_def, dict):
        return None
    raw_allowed = part_def.get("allowed_direction")
    if isinstance(raw_allowed, str):
        cleaned = raw_allowed.strip().lower()
        if cleaned in {"forward", "reverse"}:
            return cleaned
    if bool(part_def.get("is_directional")):
        return "forward"
    slots = part_def.get("slots", [])
    if isinstance(slots, list):
        for slot in slots:
            if isinstance(slot, dict) and not bool(slot.get("bidirectional", True)):
                return "forward"
    return None


def _piece_terminal_sides(
    piece: PlacedPiece,
    part_def: dict[str, Any] | None,
) -> tuple[set[str], set[str], set[str], set[str]]:
    """Return ``(entry_terms, exit_terms, entry_ports, exit_ports)`` in canonical forward order."""
    entry_terms: set[str] = set()
    exit_terms: set[str] = set()
    entry_ports: set[str] = set()
    exit_ports: set[str] = set()
    if not isinstance(part_def, dict):
        return entry_terms, exit_terms, entry_ports, exit_ports

    pterms = _extract_piece_port_terminals(piece, part_def)
    term_to_port: dict[str, str] = {}
    for port_id, tlist in pterms.items():
        for tid, _ in tlist:
            term_to_port[tid] = port_id

    slots = part_def.get("slots", [])
    if isinstance(slots, list):
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            s_tid = str(slot.get("start_terminal_id") or "").strip()
            e_tid = str(slot.get("end_terminal_id") or "").strip()
            if s_tid:
                entry_terms.add(s_tid)
                if s_tid in term_to_port:
                    entry_ports.add(term_to_port[s_tid])
            if e_tid:
                exit_terms.add(e_tid)
                if e_tid in term_to_port:
                    exit_ports.add(term_to_port[e_tid])

    if not entry_ports and not exit_ports:
        port_ids = list(pterms.keys())
        if len(port_ids) >= 2:
            entry_ports.add(port_ids[0])
            exit_ports.add(port_ids[1])
            entry_terms.update(tid for tid, _ in pterms[port_ids[0]])
            exit_terms.update(tid for tid, _ in pterms[port_ids[1]])

    return entry_terms, exit_terms, entry_ports, exit_ports


def compute_piece_forward_vector(
    piece: PlacedPiece,
    part_def: dict[str, Any] | None,
) -> tuple[tuple[float, float], tuple[float, float], float]:
    """Return ``(center_world, unit_forward_dir, piece_length_mm)`` for ``piece``."""
    center_x, center_y = float(piece.position[0]), float(piece.position[1])
    length_mm = 175.0
    if not isinstance(part_def, dict):
        return ((center_x, center_y), piece.world_normal(0.0, 1.0), length_mm)

    surface = part_def.get("surface", {})
    if isinstance(surface, dict):
        raw_len = surface.get("length_mm")
        if isinstance(raw_len, (int, float)) and float(raw_len) > 0.0:
            length_mm = float(raw_len)
        poly = surface.get("boundary_polygon", [])
        if isinstance(poly, list) and poly:
            world_pts = [
                piece.world_point(float(pt["x"]), float(pt["y"]))
                for pt in poly
                if isinstance(pt, dict) and "x" in pt and "y" in pt
            ]
            if world_pts:
                center_x = sum(p[0] for p in world_pts) / len(world_pts)
                center_y = sum(p[1] for p in world_pts) / len(world_pts)

    pterms = _extract_piece_port_terminals(piece, part_def)
    term_pos: dict[str, tuple[float, float]] = {}
    for tlist in pterms.values():
        for tid, wpos in tlist:
            term_pos[tid] = wpos

    dx_sum = 0.0
    dy_sum = 0.0
    slots = part_def.get("slots", [])
    if isinstance(slots, list):
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            s_tid = str(slot.get("start_terminal_id") or "").strip()
            e_tid = str(slot.get("end_terminal_id") or "").strip()
            if s_tid in term_pos and e_tid in term_pos:
                sx, sy = term_pos[s_tid]
                ex, ey = term_pos[e_tid]
                dx_sum += ex - sx
                dy_sum += ey - sy

    if math.hypot(dx_sum, dy_sum) <= 1e-6:
        raw_ports = part_def.get("ports", [])
        if isinstance(raw_ports, list) and len(raw_ports) >= 2:
            p0 = raw_ports[0].get("position", {}) if isinstance(raw_ports[0], dict) else {}
            p1 = raw_ports[1].get("position", {}) if isinstance(raw_ports[1], dict) else {}
            w0 = piece.world_point(float(p0.get("x", 0.0)), float(p0.get("y", 0.0)))
            w1 = piece.world_point(float(p1.get("x", 0.0)), float(p1.get("y", 0.0)))
            dx_sum = w1[0] - w0[0]
            dy_sum = w1[1] - w0[1]

    vec_len = math.hypot(dx_sum, dy_sum)
    if vec_len > 1e-6:
        fwd_vec = (dx_sum / vec_len, dy_sum / vec_len)
        length_mm = max(length_mm, vec_len)
    else:
        fwd_vec = piece.world_normal(0.0, 1.0)

    return ((center_x, center_y), fwd_vec, length_mm)


def _compute_component_parities(
    graph: TrackCircuitGraph,
    lookup: PartLookupFn | None,
) -> tuple[dict[str, int], dict[str, int]]:
    """Assign each piece ``(component_id, parity in {+1, -1})`` via topological BFS."""
    sides_map: dict[str, tuple[set[str], set[str], set[str], set[str]]] = {}
    for iid, piece in graph.pieces.items():
        part_def = lookup(piece.part_number) if lookup is not None else None
        sides_map[iid] = _piece_terminal_sides(piece, part_def)

    adj: dict[str, list[tuple[str, int]]] = {iid: [] for iid in graph.pieces}
    for iid, piece in graph.pieces.items():
        e_in, e_out, p_in, p_out = sides_map[iid]
        for local_tid, (other_id, _other_port, other_tid) in piece.connected_terminals.items():
            if other_id not in graph.pieces:
                continue
            o_in, o_out, _, _ = sides_map[other_id]
            if (local_tid in e_out and other_tid in o_in) or (
                local_tid in e_in and other_tid in o_out
            ):
                rel = 1
            elif (local_tid in e_out and other_tid in o_out) or (
                local_tid in e_in and other_tid in o_in
            ):
                rel = -1
            else:
                rel = 1
            adj[iid].append((other_id, rel))

        for port_id, (other_id, other_port) in piece.connected_ports.items():
            if other_id not in graph.pieces:
                continue
            _, _, op_in, op_out = sides_map[other_id]
            if (port_id in p_out and other_port in op_in) or (
                port_id in p_in and other_port in op_out
            ):
                rel = 1
            elif (port_id in p_out and other_port in op_out) or (
                port_id in p_in and other_port in op_in
            ):
                rel = -1
            else:
                rel = 1
            adj[iid].append((other_id, rel))

    comp_id: dict[str, int] = {}
    parity: dict[str, int] = {}
    next_comp = 0
    for start_id in graph.pieces:
        if start_id in comp_id:
            continue
        comp_id[start_id] = next_comp
        parity[start_id] = 1
        queue: deque[str] = deque([start_id])
        while queue:
            cur = queue.popleft()
            cur_p = parity[cur]
            for nxt, rel in adj.get(cur, ()):
                if nxt not in comp_id:
                    comp_id[nxt] = next_comp
                    parity[nxt] = cur_p * rel
                    queue.append(nxt)
        next_comp += 1
    return comp_id, parity


def evaluate_flow_direction(
    graph: TrackCircuitGraph,
    lookup: PartLookupFn | None,
) -> FlowDirectionState:
    """Resolve circuit flow direction, lock state, and directional part conflicts."""
    stored_dir = normalize_flow_direction(getattr(graph, "flow_direction", "forward"))
    pieces = list(graph.pieces.values())
    if not pieces:
        return FlowDirectionState(direction=stored_dir)

    anchor_ids: list[str] = []
    directional_parts: list[tuple[str, str]] = []  # (instance_id, local_allowed_dir)
    part_defs: dict[str, dict[str, Any] | None] = {}
    for piece in pieces:
        pdef = lookup(piece.part_number) if lookup is not None else None
        part_defs[piece.instance_id] = pdef
        if is_flow_anchor_part(pdef):
            anchor_ids.append(piece.instance_id)
        constraint = get_directional_part_constraint(pdef)
        if constraint is not None:
            directional_parts.append((piece.instance_id, constraint))

    primary_anchor_id: str | None = anchor_ids[0] if anchor_ids else pieces[0].instance_id
    comp_id, parity = _compute_component_parities(graph, lookup)

    fwd_vecs: dict[str, tuple[float, float]] = {}
    for piece in pieces:
        _, vec, _ = compute_piece_forward_vector(piece, part_defs[piece.instance_id])
        fwd_vecs[piece.instance_id] = vec

    def _relative_sign(ref_id: str, target_id: str) -> int:
        if comp_id.get(ref_id) == comp_id.get(target_id):
            return parity.get(ref_id, 1) * parity.get(target_id, 1)
        rv = fwd_vecs[ref_id]
        tv = fwd_vecs[target_id]
        dot = rv[0] * tv[0] + rv[1] * tv[1]
        return 1 if dot >= 0.0 else -1

    # Compute implied flow direction (relative to primary_anchor_id) for each directional part
    implied_by_piece: dict[str, str] = {}
    if primary_anchor_id is not None:
        for iid, local_dir in directional_parts:
            rel = _relative_sign(primary_anchor_id, iid)
            local_sign = 1 if local_dir == "forward" else -1
            implied_by_piece[iid] = "forward" if (rel * local_sign) > 0 else "reverse"

    distinct_implied = set(implied_by_piece.values())
    if not directional_parts:
        resolved_dir = stored_dir
        is_locked = False
        has_conflict = False
        conflicting_ids: frozenset[str] = frozenset()
        source = "start_grid"
    elif len(distinct_implied) == 1:
        resolved_dir = next(iter(distinct_implied))
        is_locked = True
        has_conflict = False
        conflicting_ids = frozenset()
        source = "directional_parts"
    else:
        resolved_dir = stored_dir
        is_locked = True
        has_conflict = True
        conflicting_ids = frozenset(implied_by_piece.keys())
        source = "conflict"

    anchor_directions: dict[str, str] = {}
    if primary_anchor_id is not None:
        resolved_sign = 1 if resolved_dir == "forward" else -1
        for aid in anchor_ids:
            rel = _relative_sign(primary_anchor_id, aid)
            anchor_directions[aid] = "forward" if (rel * resolved_sign) > 0 else "reverse"

    return FlowDirectionState(
        direction=resolved_dir,
        is_locked=is_locked,
        has_conflict=has_conflict,
        conflicting_instance_ids=conflicting_ids,
        source=source,
        primary_anchor_id=primary_anchor_id if anchor_ids else None,
        anchor_instance_ids=tuple(anchor_ids),
        anchor_directions=anchor_directions,
    )


def classify_part_system_mode(
    part_def: dict[str, Any] | None,
    system_def: dict[str, Any] | None = None,
) -> str:
    """Classify a part's electrical mode as ``'digital_only'``, ``'analog_only'``, or ``'dual'``."""
    raw_types: Any = None
    if isinstance(part_def, dict):
        raw_types = part_def.get("system_types")
    if (not isinstance(raw_types, list) or not raw_types) and isinstance(system_def, dict):
        raw_types = system_def.get("system_types")
    if not isinstance(raw_types, list) or not raw_types:
        return "dual"

    normalized = {str(item).strip().lower() for item in raw_types if str(item).strip()}
    has_digital = "digital" in normalized
    has_analog = "analog" in normalized or "analogue" in normalized
    if has_digital and not has_analog:
        return "digital_only"
    if has_analog and not has_digital:
        return "analog_only"
    return "dual"


def evaluate_track_mode(
    graph: TrackCircuitGraph,
    lookup: PartLookupFn | None,
    system_lookup: SystemLookupFn | None = None,
) -> TrackModeState:
    """Resolve track electrical mode (analog/digital), auto-locking, and conflicts."""
    stored_mode = normalize_track_mode(getattr(graph, "track_mode", "analog"))
    pieces = list(graph.pieces.values())
    if not pieces:
        return TrackModeState(mode=stored_mode)

    digital_only_ids: set[str] = set()
    analog_only_ids: set[str] = set()
    for piece in pieces:
        part_def = lookup(piece.part_number) if lookup is not None else None
        sys_id = ""
        if isinstance(part_def, dict):
            sys_id = str(part_def.get("system_id") or piece.system_id or "").strip()
        elif piece.system_id:
            sys_id = piece.system_id.strip()
        system_def = system_lookup(sys_id) if (system_lookup is not None and sys_id) else None
        classification = classify_part_system_mode(part_def, system_def)
        if classification == "digital_only":
            digital_only_ids.add(piece.instance_id)
        elif classification == "analog_only":
            analog_only_ids.add(piece.instance_id)

    if digital_only_ids and analog_only_ids:
        return TrackModeState(
            mode=stored_mode,
            is_locked=True,
            lock_reason="conflict",
            has_conflict=True,
            conflicting_instance_ids=frozenset(digital_only_ids | analog_only_ids),
        )
    if digital_only_ids:
        return TrackModeState(
            mode="digital",
            is_locked=True,
            lock_reason="digital_parts",
            has_conflict=False,
        )
    if analog_only_ids:
        return TrackModeState(
            mode="analog",
            is_locked=True,
            lock_reason="analog_parts",
            has_conflict=False,
        )
    return TrackModeState(
        mode=stored_mode,
        is_locked=False,
        lock_reason="none",
        has_conflict=False,
    )


def _opposing_deflection_deg(
    normal_a: tuple[float, float],
    normal_b: tuple[float, float],
) -> float:
    """Return angular misalignment in degrees between two opposing outward normals."""
    dot = -(normal_a[0] * normal_b[0] + normal_a[1] * normal_b[1])
    dot = max(-1.0, min(1.0, dot))
    return math.degrees(math.acos(dot))


def _terminal_to_port_anchor(term: OpenTerminalInfo) -> OpenPortInfo:
    """Build an ``OpenPortInfo`` anchored strictly at ``term``'s Layer 3 world coordinate."""
    return OpenPortInfo(
        instance_id=term.instance_id,
        port_id=term.port_id,
        world_pos=term.world_pos,
        world_normal=term.world_normal,
    )


def pair_open_terminals(
    open_terminals: Sequence[OpenTerminalInfo],
) -> list[MatchedTerminalGap]:
    """Pair open Layer 3 slot terminals via minimum-distance opposing nearest-neighbor matching.

    Candidate pairs must belong to distinct ports (preferring distinct placed pieces)
    with opposing outward headings (``n_a · n_b < 0``). All valid candidates are sorted
    by Euclidean distance ascending and greedily matched without reusing any terminal,
    preventing diagonal cross-lane pairing across adjacent lanes.
    """
    count = len(open_terminals)
    if count < 2:
        return []

    opposing_cross_piece: list[tuple[float, float, int, int]] = []
    fallback_cross_piece: list[tuple[float, float, int, int]] = []
    opposing_same_piece: list[tuple[float, float, int, int]] = []

    for idx_a in range(count):
        ta = open_terminals[idx_a]
        for idx_b in range(idx_a + 1, count):
            tb = open_terminals[idx_b]
            if ta.instance_id == tb.instance_id and ta.port_id == tb.port_id:
                continue
            dist = math.hypot(
                ta.world_pos[0] - tb.world_pos[0],
                ta.world_pos[1] - tb.world_pos[1],
            )
            raw_dot = (
                ta.world_normal[0] * tb.world_normal[0] + ta.world_normal[1] * tb.world_normal[1]
            )
            angle_deg = _opposing_deflection_deg(ta.world_normal, tb.world_normal)
            entry = (dist, angle_deg, idx_a, idx_b)
            if ta.instance_id != tb.instance_id:
                if raw_dot < 0.0:
                    opposing_cross_piece.append(entry)
                else:
                    fallback_cross_piece.append(entry)
            elif raw_dot < 0.0:
                opposing_same_piece.append(entry)

    candidates = opposing_cross_piece or fallback_cross_piece or opposing_same_piece
    candidates.sort(key=lambda item: (item[0], item[1]))

    matched: list[MatchedTerminalGap] = []
    used: set[int] = set()
    for dist, angle_deg, idx_a, idx_b in candidates:
        if idx_a in used or idx_b in used:
            continue
        used.add(idx_a)
        used.add(idx_b)
        matched.append(
            MatchedTerminalGap(
                terminal_a=open_terminals[idx_a],
                terminal_b=open_terminals[idx_b],
                gap_mm=dist,
                angle_deflection_deg=angle_deg,
            )
        )
    return matched


def _resolve_primary_gap(
    open_terminals: Sequence[OpenTerminalInfo],
    open_ports: list[OpenPortInfo],
) -> tuple[
    tuple[OpenPortInfo, OpenPortInfo] | None,
    float,
    float,
    tuple[MatchedTerminalGap, ...],
]:
    """Compute primary seam gap from exact Layer 3 open terminals (with legacy port fallback)."""
    matched_gaps = pair_open_terminals(open_terminals)
    if matched_gaps:
        primary = matched_gaps[0]
        seam_ports = frozenset(
            {
                (primary.terminal_a.instance_id, primary.terminal_a.port_id),
                (primary.terminal_b.instance_id, primary.terminal_b.port_id),
            }
        )
        seam_gaps = [
            gap
            for gap in matched_gaps
            if frozenset(
                {
                    (gap.terminal_a.instance_id, gap.terminal_a.port_id),
                    (gap.terminal_b.instance_id, gap.terminal_b.port_id),
                }
            )
            == seam_ports
        ]
        governing = max(seam_gaps, key=lambda g: (g.gap_mm, g.angle_deflection_deg))
        anchor_pair = (
            _terminal_to_port_anchor(governing.terminal_a),
            _terminal_to_port_anchor(governing.terminal_b),
        )
        return (
            anchor_pair,
            governing.gap_mm,
            governing.angle_deflection_deg,
            tuple(matched_gaps),
        )

    best_pair, gap_mm, angle_deg = _closest_open_port_pair(open_ports)
    return (best_pair, gap_mm, angle_deg, ())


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
    angle_deg = _opposing_deflection_deg(pa.world_normal, pb.world_normal)
    return (best_pair, best_dist, angle_deg)


def _extract_piece_port_terminals(
    piece: PlacedPiece,
    part_def: dict[str, Any] | None,
) -> dict[str, list[tuple[str, tuple[float, float]]]]:
    """Return ``port_id -> [(terminal_id, world_pos), ...]`` with legacy port fallback."""
    if not isinstance(part_def, dict):
        return {}
    raw_ports = part_def.get("ports", [])
    if not isinstance(raw_ports, list):
        return {}
    result: dict[str, list[tuple[str, tuple[float, float]]]] = {}
    for port in raw_ports:
        if not isinstance(port, dict):
            continue
        port_id = str(port.get("port_id", "")).strip()
        if not port_id:
            continue
        pos = port.get("position", {})
        px = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
        py = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
        raw_terms = port.get("terminals", [])
        terms: list[tuple[str, tuple[float, float]]] = []
        if isinstance(raw_terms, list) and raw_terms:
            for idx, term in enumerate(raw_terms):
                if not isinstance(term, dict):
                    continue
                tid = str(term.get("terminal_id", f"{port_id}_L{idx}"))
                tpos = term.get("position", {})
                tx = float(tpos.get("x", px)) if isinstance(tpos, dict) else px
                ty = float(tpos.get("y", py)) if isinstance(tpos, dict) else py
                terms.append((tid, piece.world_point(tx, ty)))
        else:
            terms.append((f"{port_id}_L0", piece.world_point(px, py)))
        result[port_id] = terms
    return result


def _pair_terminals_by_proximity(
    terms_a: list[tuple[str, tuple[float, float]]],
    terms_b: list[tuple[str, tuple[float, float]]],
) -> list[tuple[str, str]]:
    """Greedily match terminals on two opposing ports by global shortest Euclidean distance."""
    candidates: list[tuple[float, str, str]] = []
    for tid_a, pos_a in terms_a:
        for tid_b, pos_b in terms_b:
            dist = math.hypot(pos_a[0] - pos_b[0], pos_a[1] - pos_b[1])
            candidates.append((dist, tid_a, tid_b))
    candidates.sort(key=lambda item: item[0])

    pairs: list[tuple[str, str]] = []
    used_a: set[str] = set()
    used_b: set[str] = set()
    for _dist, tid_a, tid_b in candidates:
        if tid_a in used_a or tid_b in used_b:
            continue
        used_a.add(tid_a)
        used_b.add(tid_b)
        pairs.append((tid_a, tid_b))
    return pairs


def _build_directed_slot_graph(
    graph: TrackCircuitGraph,
    lookup: PartLookupFn | None,
    slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None,
    virtual_terminal_bridges: Sequence[MatchedTerminalGap] = (),
) -> tuple[
    dict[_NodeState, set[_NodeState]],
    dict[_NodeState, set[_NodeState]],
    dict[tuple[str, str], str],
    set[tuple[str, str]],
]:
    """Build directed internal (slot) and external (mating) transition graphs.

    Every terminal ``(iid, tid)`` has two directed flow states:
      * ``(iid, tid, "in")``  -- car entering piece ``iid`` at terminal ``tid``.
      * ``(iid, tid, "out")`` -- car exiting piece ``iid`` at terminal ``tid``.

    Internal edges connect ``"in" -> "out"`` along Layer 3 slots (respecting
    ``bidirectional``). External edges connect ``"out" -> "in"`` across mated
    terminals (and optional ``slop_bridge``).

    Returns:
        ``(fwd_adj, rev_adj, term_to_port, mated_terminals)``.
    """
    fwd: dict[_NodeState, set[_NodeState]] = {}
    rev: dict[_NodeState, set[_NodeState]] = {}
    term_to_port: dict[tuple[str, str], str] = {}
    port_terms_map: dict[tuple[str, str], list[tuple[str, tuple[float, float]]]] = {}
    mated_terminals: set[tuple[str, str]] = set()

    def _add_edge(src: _NodeState, dst: _NodeState) -> None:
        fwd.setdefault(src, set()).add(dst)
        rev.setdefault(dst, set()).add(src)
        fwd.setdefault(dst, set())
        rev.setdefault(src, set())

    # 1. Internal Layer 3 slot edges
    for iid, piece in graph.pieces.items():
        part_def = lookup(piece.part_number) if lookup is not None else None
        pterms = _extract_piece_port_terminals(piece, part_def)
        for port_id, tlist in pterms.items():
            port_terms_map[(iid, port_id)] = tlist
            for tid, _wpos in tlist:
                term_to_port[(iid, tid)] = port_id
                fwd.setdefault((iid, tid, "in"), set())
                fwd.setdefault((iid, tid, "out"), set())
                rev.setdefault((iid, tid, "in"), set())
                rev.setdefault((iid, tid, "out"), set())

        if not isinstance(part_def, dict):
            continue
        slots = part_def.get("slots", [])
        added_slot_edge = False
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                s_tid = str(slot.get("start_terminal_id") or "").strip()
                e_tid = str(slot.get("end_terminal_id") or "").strip()
                if not s_tid or not e_tid:
                    continue
                _add_edge((iid, s_tid, "in"), (iid, e_tid, "out"))
                if bool(slot.get("bidirectional", True)):
                    _add_edge((iid, e_tid, "in"), (iid, s_tid, "out"))
                added_slot_edge = True

        # Legacy port-only fallback when part defines 2 ports without slot terminal IDs
        if not added_slot_edge and len(pterms) == 2:
            port_lists = list(pterms.values())
            for (tid_a, _), (tid_b, _) in zip(port_lists[0], port_lists[1], strict=False):
                _add_edge((iid, tid_a, "in"), (iid, tid_b, "out"))
                _add_edge((iid, tid_b, "in"), (iid, tid_a, "out"))

    # 2. External discrete terminal mating edges
    for iid, piece in graph.pieces.items():
        for local_tid, (other_id, _other_port, other_tid) in piece.connected_terminals.items():
            if other_id not in graph.pieces:
                continue
            _add_edge((iid, local_tid, "out"), (other_id, other_tid, "in"))
            _add_edge((other_id, other_tid, "out"), (iid, local_tid, "in"))
            mated_terminals.add((iid, local_tid))
            mated_terminals.add((other_id, other_tid))

    # 3. External legacy port-level mating edges (when no terminal-level records exist for port)
    visited_port_pairs: set[frozenset[tuple[str, str]]] = set()
    for iid, piece in graph.pieces.items():
        for port_id, (other_id, other_port) in piece.connected_ports.items():
            if other_id not in graph.pieces:
                continue
            pair_key = frozenset({(iid, port_id), (other_id, other_port)})
            if pair_key in visited_port_pairs:
                continue
            visited_port_pairs.add(pair_key)

            terms_a = port_terms_map.get((iid, port_id), [])
            terms_b = port_terms_map.get((other_id, other_port), [])
            if any((iid, tid) in mated_terminals for tid, _ in terms_a):
                continue
            for tid_a, tid_b in _pair_terminals_by_proximity(terms_a, terms_b):
                _add_edge((iid, tid_a, "out"), (other_id, tid_b, "in"))
                _add_edge((other_id, tid_b, "out"), (iid, tid_a, "in"))
                mated_terminals.add((iid, tid_a))
                mated_terminals.add((other_id, tid_b))

    # 4. Optional virtual slop bridges between matched within-tolerance Layer 3 terminals
    for bridge in virtual_terminal_bridges:
        ta = bridge.terminal_a
        tb = bridge.terminal_b
        key_a = (ta.instance_id, ta.terminal_id)
        key_b = (tb.instance_id, tb.terminal_id)
        if key_a in mated_terminals or key_b in mated_terminals:
            continue
        _add_edge((ta.instance_id, ta.terminal_id, "out"), (tb.instance_id, tb.terminal_id, "in"))
        _add_edge((tb.instance_id, tb.terminal_id, "out"), (ta.instance_id, ta.terminal_id, "in"))
        mated_terminals.add(key_a)
        mated_terminals.add(key_b)

    # 5. Optional legacy port-level virtual slop bridge between two opposing open ports
    if slop_bridge is not None and not virtual_terminal_bridges:
        pa, pb = slop_bridge
        terms_a = [
            item
            for item in port_terms_map.get((pa.instance_id, pa.port_id), [])
            if (pa.instance_id, item[0]) not in mated_terminals
        ]
        terms_b = [
            item
            for item in port_terms_map.get((pb.instance_id, pb.port_id), [])
            if (pb.instance_id, item[0]) not in mated_terminals
        ]
        for tid_a, tid_b in _pair_terminals_by_proximity(terms_a, terms_b):
            _add_edge((pa.instance_id, tid_a, "out"), (pb.instance_id, tid_b, "in"))
            _add_edge((pb.instance_id, tid_b, "out"), (pa.instance_id, tid_a, "in"))
            mated_terminals.add((pa.instance_id, tid_a))
            mated_terminals.add((pb.instance_id, tid_b))

    return (fwd, rev, term_to_port, mated_terminals)


def _powerbase_root_sets(
    graph: TrackCircuitGraph,
    powerbase_ids: list[str],
    lookup: PartLookupFn | None,
    *,
    preferred_direction: str | None = None,
) -> list[set[_NodeState]]:
    """Return candidate Powerbase exit root sets ``S`` respecting ``preferred_direction``."""
    forward_roots: set[_NodeState] = set()
    reverse_roots: set[_NodeState] = set()
    all_bidirectional = True

    for pb_id in powerbase_ids:
        piece = graph.get_piece(pb_id)
        if piece is None or lookup is None:
            continue
        part_def = lookup(piece.part_number)
        if not isinstance(part_def, dict):
            continue
        slots = part_def.get("slots", [])
        pb_fwd: set[_NodeState] = set()
        pb_rev: set[_NodeState] = set()
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                s_tid = str(slot.get("start_terminal_id") or "").strip()
                e_tid = str(slot.get("end_terminal_id") or "").strip()
                if e_tid:
                    pb_fwd.add((pb_id, e_tid, "out"))
                if s_tid:
                    pb_rev.add((pb_id, s_tid, "out"))
                if not bool(slot.get("bidirectional", True)):
                    all_bidirectional = False
        if not pb_fwd:
            pterms = _extract_piece_port_terminals(piece, part_def)
            port_lists = list(pterms.values())
            if len(port_lists) >= 2:
                pb_rev.update((pb_id, tid, "out") for tid, _ in port_lists[0])
                pb_fwd.update((pb_id, tid, "out") for tid, _ in port_lists[1])
            elif len(port_lists) == 1:
                pb_fwd.update((pb_id, tid, "out") for tid, _ in port_lists[0])
        forward_roots.update(pb_fwd)
        reverse_roots.update(pb_rev)

    candidates: list[set[_NodeState]] = []
    if preferred_direction == "reverse" and all_bidirectional and reverse_roots:
        candidates.append(reverse_roots)
        if forward_roots and forward_roots != reverse_roots:
            candidates.append(forward_roots)
    else:
        if forward_roots:
            candidates.append(forward_roots)
        if all_bidirectional and reverse_roots and reverse_roots != forward_roots:
            candidates.append(reverse_roots)
    return candidates


def _bfs_directed(
    adj: dict[_NodeState, set[_NodeState]],
    starts: set[_NodeState],
) -> set[_NodeState]:
    """Return all states reachable in >= 0 steps from ``starts``."""
    visited: set[_NodeState] = set(starts)
    queue: deque[_NodeState] = deque(starts)
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def _evaluate_directed_reachability(
    fwd: dict[_NodeState, set[_NodeState]],
    rev: dict[_NodeState, set[_NodeState]],
    mated_terminals: set[tuple[str, str]],
    roots: set[_NodeState],
) -> _ReachabilityResult:
    """Evaluate Specification Section 5.1 directed reachability and loop closure."""
    if not roots:
        return _ReachabilityResult(
            is_closed=False,
            reachable_states=frozenset(),
            returning_states=frozenset(),
            reachable_open_terminals=frozenset(),
            return_open_terminals=frozenset(),
            reachable_piece_ids=frozenset(),
        )

    reachable = _bfs_directed(fwd, roots)
    returning = _bfs_directed(rev, roots)

    # Open terminals reachable forward from S (cars can drive off the track here)
    reachable_open_terms: set[tuple[str, str]] = {
        (iid, tid)
        for (iid, tid, side) in reachable
        if side == "out" and (iid, tid) not in mated_terminals
    }

    # Open terminals that can reach S in reverse (e.g. unconnected PB entry or downstream gap)
    return_open_terms: set[tuple[str, str]] = {
        (iid, tid)
        for (iid, tid, side) in returning
        if side == "in" and (iid, tid) not in mated_terminals
    }

    # Every root exit must leave the Powerbase, and every reachable state must return to S
    all_roots_exit = all(bool(fwd.get(r)) for r in roots)
    all_reachable_return = all(state in returning for state in reachable)
    # Also ensure every state in R has at least one outgoing edge (no one-way dead ends)
    no_dead_ends = all(bool(fwd.get(state)) for state in reachable)
    is_closed = bool(
        all_roots_exit
        and all_reachable_return
        and no_dead_ends
        and not reachable_open_terms
        and not return_open_terms
    )

    reachable_pieces = frozenset(iid for (iid, _tid, _side) in reachable)
    return _ReachabilityResult(
        is_closed=is_closed,
        reachable_states=frozenset(reachable),
        returning_states=frozenset(returning),
        reachable_open_terminals=frozenset(reachable_open_terms),
        return_open_terminals=frozenset(return_open_terms),
        reachable_piece_ids=reachable_pieces,
    )


def _select_best_reachability(
    graph: TrackCircuitGraph,
    powerbase_ids: list[str],
    lookup: PartLookupFn | None,
    slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None,
    virtual_terminal_bridges: Sequence[MatchedTerminalGap] = (),
    *,
    preferred_direction: str | None = None,
) -> tuple[_ReachabilityResult, dict[tuple[str, str], str]]:
    """Run directed reachability for candidate Powerbase polarities and return the best."""
    fwd, rev, term_to_port, mated_terminals = _build_directed_slot_graph(
        graph,
        lookup,
        slop_bridge=slop_bridge,
        virtual_terminal_bridges=virtual_terminal_bridges,
    )
    candidates = _powerbase_root_sets(
        graph,
        powerbase_ids,
        lookup,
        preferred_direction=preferred_direction,
    )
    if not candidates:
        return (
            _ReachabilityResult(
                is_closed=False,
                reachable_states=frozenset(),
                returning_states=frozenset(),
                reachable_open_terminals=frozenset(),
                return_open_terminals=frozenset(),
                reachable_piece_ids=frozenset(),
            ),
            term_to_port,
        )

    results = [
        _evaluate_directed_reachability(fwd, rev, mated_terminals, roots) for roots in candidates
    ]
    for res in results:
        if res.is_closed:
            return (res, term_to_port)

    # Prefer the polarity that traverses the most reachable states (tie-break: forward first)
    best = max(results, key=lambda r: len(r.reachable_states))
    return (best, term_to_port)


def _compute_lane_lengths_m(
    graph: TrackCircuitGraph,
    piece_ids: set[str] | frozenset[str],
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


def _gap_midpoint_for_ports(
    gap_pair: tuple[OpenPortInfo, OpenPortInfo] | None,
    active_open_ports: list[OpenPortInfo],
) -> tuple[float, float] | None:
    if gap_pair is not None:
        pa, pb = gap_pair
        return (
            0.5 * (pa.world_pos[0] + pb.world_pos[0]),
            0.5 * (pa.world_pos[1] + pb.world_pos[1]),
        )
    if active_open_ports:
        return active_open_ports[0].world_pos
    return None


class CircuitHealthAnalyzer:
    """Evaluates circuit loop closure via directed reachability and slop tolerance."""

    def __init__(
        self,
        gap_tolerance_mm: float | None = None,
        angle_tolerance_deg: float | None = None,
        *,
        part_lookup: PartLookupFn | None = None,
        config_manager: ConfigManager | None = None,
    ) -> None:
        self._gap_tolerance_override_mm: float | None = (
            float(gap_tolerance_mm) if gap_tolerance_mm is not None else None
        )
        self._angle_tolerance_override_deg: float | None = (
            float(angle_tolerance_deg) if angle_tolerance_deg is not None else None
        )
        self._part_lookup = part_lookup
        self._config_manager = config_manager
        self._tolerance_mode: str = DEFAULT_TOLERANCE_MODE
        self._slop_per_piece_mm: float = DEFAULT_SLOP_PER_PIECE_MM
        self._min_gap_floor_mm: float = DEFAULT_MIN_GAP_FLOOR_MM
        self._max_gap_ceiling_mm: float = DEFAULT_MAX_GAP_CEILING_MM
        self._angular_deflection_deg: float = DEFAULT_SLOP_ANGLE_TOLERANCE_DEG
        self.reload_tolerances()

    def _resolve_config_manager(self) -> ConfigManager:
        if self._config_manager is not None:
            return self._config_manager
        return get_config_manager()

    def reload_tolerances(self) -> dict[str, Any]:
        """Refresh tolerance thresholds from ``ConfigManager``."""
        cfg = self._resolve_config_manager()
        section = cfg.get_section(
            "track_designer",
            defaults=DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG,
        )
        mode = str(section.get("tolerance_mode", DEFAULT_TOLERANCE_MODE)).strip().lower()
        self._tolerance_mode = mode if mode in {"dynamic", "fixed"} else DEFAULT_TOLERANCE_MODE
        self._slop_per_piece_mm = float(section.get("slop_per_piece_mm", DEFAULT_SLOP_PER_PIECE_MM))
        self._min_gap_floor_mm = float(section.get("min_gap_floor_mm", DEFAULT_MIN_GAP_FLOOR_MM))
        self._max_gap_ceiling_mm = float(
            section.get("max_gap_ceiling_mm", DEFAULT_MAX_GAP_CEILING_MM)
        )
        self._angular_deflection_deg = float(
            section.get("angular_deflection_deg", DEFAULT_SLOP_ANGLE_TOLERANCE_DEG)
        )
        return {
            "tolerance_mode": self._tolerance_mode,
            "slop_per_piece_mm": self._slop_per_piece_mm,
            "min_gap_floor_mm": self._min_gap_floor_mm,
            "max_gap_ceiling_mm": self._max_gap_ceiling_mm,
            "angular_deflection_deg": self._angular_deflection_deg,
        }

    def compute_allowed_gap_mm(self, piece_count: int) -> float:
        """Return the allowable closure gap (mm) for a layout with ``piece_count`` pieces."""
        if self._gap_tolerance_override_mm is not None:
            return self._gap_tolerance_override_mm
        self.reload_tolerances()
        return calculate_allowed_gap_mm(
            piece_count,
            tolerance_mode=self._tolerance_mode,
            slop_per_piece_mm=self._slop_per_piece_mm,
            min_gap_floor_mm=self._min_gap_floor_mm,
            max_gap_ceiling_mm=self._max_gap_ceiling_mm,
        )

    @property
    def gap_tolerance_mm(self) -> float:
        """Maximum Euclidean gap ceiling (mm) permitted for slop-tolerance loop closure."""
        if self._gap_tolerance_override_mm is not None:
            return self._gap_tolerance_override_mm
        self.reload_tolerances()
        return self._max_gap_ceiling_mm

    @property
    def angle_tolerance_deg(self) -> float:
        """Maximum angular deflection (deg) permitted for slop-tolerance loop closure."""
        if self._angle_tolerance_override_deg is not None:
            return self._angle_tolerance_override_deg
        self.reload_tolerances()
        return self._angular_deflection_deg

    def evaluate(
        self,
        circuit_graph: TrackCircuitGraph | Any,
        *,
        part_lookup: PartLookupFn | None = None,
        system_lookup: SystemLookupFn | None = None,
    ) -> CircuitHealthReport:
        """Evaluate the topological and electrical health of ``circuit_graph``."""
        graph, lookup = _resolve_graph_and_lookup(
            circuit_graph,
            part_lookup if part_lookup is not None else self._part_lookup,
        )
        resolved_sys_lookup = system_lookup
        if resolved_sys_lookup is None and hasattr(circuit_graph, "get_system_definition"):
            resolved_sys_lookup = circuit_graph.get_system_definition
        mode_state = evaluate_track_mode(graph, lookup, resolved_sys_lookup)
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
                mode_state=mode_state,
            )

        flow_state = evaluate_flow_direction(graph, lookup)
        open_ports = graph.get_all_open_ports(lookup) if lookup is not None else []
        powerbase_ids: list[str] = []
        if lookup is not None:
            for piece in pieces:
                if is_powerbase_part(lookup(piece.part_number)):
                    powerbase_ids.append(piece.instance_id)
        has_powerbase = bool(powerbase_ids)

        if has_powerbase:
            return self._evaluate_with_powerbase(
                graph,
                lookup,
                powerbase_ids,
                open_ports,
                flow_state=flow_state,
                mode_state=mode_state,
            )
        return self._evaluate_without_powerbase(
            graph,
            lookup,
            open_ports,
            flow_state=flow_state,
            mode_state=mode_state,
        )

    def _evaluate_with_powerbase(
        self,
        graph: TrackCircuitGraph,
        lookup: PartLookupFn | None,
        powerbase_ids: list[str],
        all_open_ports: list[OpenPortInfo],
        *,
        flow_state: FlowDirectionState | None = None,
        mode_state: TrackModeState | None = None,
    ) -> CircuitHealthReport:
        """Evaluate directed reachability rooted at placed Powerbase exit terminals."""
        resolved_flow = (
            flow_state if flow_state is not None else evaluate_flow_direction(graph, lookup)
        )
        resolved_mode = mode_state if mode_state is not None else evaluate_track_mode(graph, lookup)
        piece_count = len(graph.pieces)
        reach, term_to_port = _select_best_reachability(
            graph,
            powerbase_ids,
            lookup,
            preferred_direction=resolved_flow.direction,
        )

        active_open_term_set = reach.reachable_open_terminals | reach.return_open_terminals
        active_open_port_keys = {
            (iid, term_to_port[(iid, tid)])
            for (iid, tid) in active_open_term_set
            if (iid, tid) in term_to_port
        }

        active_open_ports = [
            p for p in all_open_ports if (p.instance_id, p.port_id) in active_open_port_keys
        ]
        inert_open_ports = [
            p for p in all_open_ports if (p.instance_id, p.port_id) not in active_open_port_keys
        ]

        slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None
        gap_pair: tuple[OpenPortInfo, OpenPortInfo] | None = None
        matched_terminal_gaps: tuple[MatchedTerminalGap, ...] = ()
        gap_mm = 0.0
        angle_deg = 0.0
        allowed_gap_mm = self.compute_allowed_gap_mm(piece_count)
        allowed_angle_deg = self.angle_tolerance_deg

        if reach.is_closed:
            state = CircuitHealthState.CLOSED_CIRCUIT
            status = "Closed Circuit"
            status_chip = "✓ Closed Circuit"
            subtitle = "0 open port(s) • Gap: 0.0 mm | Deflection: 0.0°"
            is_closed = True
            is_slop_closed = False
            open_port_count = 0
            reachable_pieces = reach.reachable_piece_ids
        else:
            all_open_terminals = graph.get_all_open_terminals(lookup) if lookup is not None else []
            active_open_terminals = [
                t
                for t in all_open_terminals
                if (t.instance_id, t.terminal_id) in active_open_term_set
            ]
            best_pair, cand_gap_mm, cand_angle_deg, matched_terminal_gaps = _resolve_primary_gap(
                active_open_terminals,
                active_open_ports,
            )

            # Virtually bridge all opposing Layer 3 terminal pairs that fall within tolerance
            all_terminal_pairs = pair_open_terminals(all_open_terminals)
            within_tol_bridges = [
                gap
                for gap in all_terminal_pairs
                if gap.gap_mm <= allowed_gap_mm and gap.angle_deflection_deg <= allowed_angle_deg
            ]

            bridged_closed = False
            bridged_pieces = reach.reachable_piece_ids
            bridged_gap_mm = cand_gap_mm
            bridged_angle_deg = cand_angle_deg
            bridged_anchor = best_pair

            if within_tol_bridges:
                bridged_reach, _ = _select_best_reachability(
                    graph,
                    powerbase_ids,
                    lookup,
                    virtual_terminal_bridges=within_tol_bridges,
                    preferred_direction=resolved_flow.direction,
                )
                if bridged_reach.is_closed:
                    used_bridges = [
                        g
                        for g in within_tol_bridges
                        if g.terminal_a.instance_id in bridged_reach.reachable_piece_ids
                        and g.terminal_b.instance_id in bridged_reach.reachable_piece_ids
                    ]
                    if used_bridges:
                        governing = max(
                            used_bridges,
                            key=lambda g: (g.gap_mm, g.angle_deflection_deg),
                        )
                        bridged_closed = True
                        bridged_pieces = bridged_reach.reachable_piece_ids
                        bridged_gap_mm = governing.gap_mm
                        bridged_angle_deg = governing.angle_deflection_deg
                        bridged_anchor = (
                            _terminal_to_port_anchor(governing.terminal_a),
                            _terminal_to_port_anchor(governing.terminal_b),
                        )
                        matched_terminal_gaps = tuple(used_bridges)
            elif (
                not active_open_terminals
                and best_pair is not None
                and cand_gap_mm <= allowed_gap_mm
                and cand_angle_deg <= allowed_angle_deg
            ):
                bridged_reach, _ = _select_best_reachability(
                    graph,
                    powerbase_ids,
                    lookup,
                    slop_bridge=best_pair,
                    preferred_direction=resolved_flow.direction,
                )
                if bridged_reach.is_closed:
                    bridged_closed = True
                    bridged_pieces = bridged_reach.reachable_piece_ids

            if bridged_closed and bridged_anchor is not None:
                state = CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
                status = "Closed Circuit (Slop)"
                status_chip = "✓ Closed Circuit (Slop)"
                subtitle = f"Gap: {bridged_gap_mm:.1f} mm | Deflection: {bridged_angle_deg:.1f}°"
                is_closed = True
                is_slop_closed = True
                slop_bridge = bridged_anchor
                gap_mm = bridged_gap_mm
                angle_deg = bridged_angle_deg
                open_port_count = len(active_open_ports)
                reachable_pieces = bridged_pieces
            else:
                state = CircuitHealthState.OPEN_CIRCUIT
                status = "Open Circuit"
                status_chip = "⚠️ Open Circuit"
                gap_pair = best_pair
                gap_mm = cand_gap_mm
                angle_deg = cand_angle_deg
                open_port_count = len(active_open_ports)
                if open_port_count >= 2:
                    subtitle = (
                        f"{open_port_count} open port(s) • "
                        f"Gap: {gap_mm:.1f} mm | Deflection: {angle_deg:.1f}°"
                    )
                else:
                    subtitle = f"{open_port_count} open port(s)"
                is_closed = False
                is_slop_closed = False
                reachable_pieces = reach.reachable_piece_ids

        electrically_continuous = bool(is_closed and len(reachable_pieces) > 0)
        metric_piece_ids = reachable_pieces if is_closed else frozenset(graph.pieces.keys())
        lane_lengths_m = _compute_lane_lengths_m(graph, metric_piece_ids, lookup)
        gap_midpoint = None if is_closed else _gap_midpoint_for_ports(gap_pair, active_open_ports)

        return CircuitHealthReport(
            state=state,
            status=status,
            status_chip=status_chip,
            subtitle=subtitle,
            is_closed=is_closed,
            is_slop_closed=is_slop_closed,
            has_powerbase=True,
            electrically_continuous=electrically_continuous,
            piece_count=piece_count,
            open_port_count=open_port_count,
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deg,
            lane_lengths_m=lane_lengths_m,
            slop_bridge=slop_bridge,
            reachable_open_ports=tuple(active_open_ports),
            inert_open_ports=tuple(inert_open_ports),
            gap_pair=gap_pair,
            gap_midpoint=gap_midpoint,
            reachable_piece_ids=reachable_pieces,
            max_allowed_gap_mm=allowed_gap_mm,
            max_allowed_deflection_deg=allowed_angle_deg,
            matched_terminal_gaps=matched_terminal_gaps,
            flow_state=resolved_flow,
            mode_state=resolved_mode,
        )

    def _evaluate_without_powerbase(
        self,
        graph: TrackCircuitGraph,
        lookup: PartLookupFn | None,
        open_ports: list[OpenPortInfo],
        *,
        flow_state: FlowDirectionState | None = None,
        mode_state: TrackModeState | None = None,
    ) -> CircuitHealthReport:
        """Evaluate layouts without a placed Powerbase (always flags Missing Powerbase)."""
        resolved_flow = (
            flow_state if flow_state is not None else evaluate_flow_direction(graph, lookup)
        )
        resolved_mode = mode_state if mode_state is not None else evaluate_track_mode(graph, lookup)
        piece_count = len(graph.pieces)
        all_open_terminals = graph.get_all_open_terminals(lookup) if lookup is not None else []
        best_pair, gap_mm, angle_deg, matched_terminal_gaps = _resolve_primary_gap(
            all_open_terminals,
            open_ports,
        )
        slop_bridge: tuple[OpenPortInfo, OpenPortInfo] | None = None
        gap_pair: tuple[OpenPortInfo, OpenPortInfo] | None = None

        allowed_gap_mm = self.compute_allowed_gap_mm(piece_count)
        allowed_angle_deg = self.angle_tolerance_deg
        if len(open_ports) == 0:
            state = CircuitHealthState.CLOSED_CIRCUIT
            status = "Closed Circuit"
            status_chip = "⚠️ Missing Powerbase"
            subtitle = "0 open port(s) • Gap: 0.0 mm | Deflection: 0.0°"
            is_closed = True
            is_slop_closed = False
            gap_mm = 0.0
            angle_deg = 0.0
        elif (
            len(open_ports) == 2
            and best_pair is not None
            and gap_mm <= allowed_gap_mm
            and angle_deg <= allowed_angle_deg
        ):
            state = CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
            status = "Closed Circuit (Slop)"
            status_chip = "⚠️ Missing Powerbase"
            subtitle = f"Gap: {gap_mm:.1f} mm | Deflection: {angle_deg:.1f}°"
            is_closed = True
            is_slop_closed = True
            slop_bridge = best_pair
        else:
            state = CircuitHealthState.OPEN_CIRCUIT
            status = "Open Circuit"
            status_chip = "⚠️ Open Circuit"
            gap_pair = best_pair
            if len(open_ports) >= 2:
                subtitle = (
                    f"{len(open_ports)} open port(s) • "
                    f"Gap: {gap_mm:.1f} mm | Deflection: {angle_deg:.1f}°"
                )
            else:
                subtitle = f"{len(open_ports)} open port(s)"
            is_closed = False
            is_slop_closed = False

        lane_lengths_m = _compute_lane_lengths_m(graph, frozenset(graph.pieces.keys()), lookup)
        gap_midpoint = None if is_closed else _gap_midpoint_for_ports(gap_pair, open_ports)

        return CircuitHealthReport(
            state=state,
            status=status,
            status_chip=status_chip,
            subtitle=subtitle,
            is_closed=is_closed,
            is_slop_closed=is_slop_closed,
            has_powerbase=False,
            electrically_continuous=False,
            piece_count=piece_count,
            open_port_count=0 if state == CircuitHealthState.CLOSED_CIRCUIT else len(open_ports),
            gap_mm=gap_mm,
            angle_deflection_deg=angle_deg,
            lane_lengths_m=lane_lengths_m,
            slop_bridge=slop_bridge,
            reachable_open_ports=tuple(open_ports),
            inert_open_ports=(),
            gap_pair=gap_pair,
            gap_midpoint=gap_midpoint,
            reachable_piece_ids=frozenset(),
            max_allowed_gap_mm=allowed_gap_mm,
            max_allowed_deflection_deg=allowed_angle_deg,
            matched_terminal_gaps=()
            if state == CircuitHealthState.CLOSED_CIRCUIT
            else matched_terminal_gaps,
            flow_state=resolved_flow,
            mode_state=resolved_mode,
        )
