"""Electrical power distribution and voltage drop simulation for Track Designer."""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from modules.track_designer.health import (
    _extract_piece_port_terminals,
    _pair_terminals_by_proximity,
    is_powerbase_part,
)
from modules.track_designer.models import PartLookupFn, PlacedPiece, TrackCircuitGraph

SystemLookupFn = Callable[[str], dict[str, Any] | None]

DEFAULT_SUPPLY_VOLTAGE_V = 14.8
DEFAULT_RAIL_RESISTANCE_OHM_PER_M = 0.15
DEFAULT_JOINT_RESISTANCE_OHM = 0.02
DEFAULT_NOMINAL_CURRENT_A = 1.5
DEFAULT_MAX_VOLTAGE_DROP_V = 2.0

EMERALD_VOLTAGE_HEX = "#10B981"
AMBER_VOLTAGE_HEX = "#F59E0B"
CORAL_VOLTAGE_HEX = "#EF4444"

VOLTAGE_GREEN_THRESHOLD_V = 13.5
VOLTAGE_AMBER_THRESHOLD_V = 12.8

POWER_OVERLAY_UNAVAILABLE_TOOLTIP = (
    "Power overlay unavailable: Track system or placed parts do not define electrical baseline."
)
POWER_OVERLAY_AVAILABLE_TOOLTIP = "Toggle Electrical Power Overlay & Voltage Drop Heatmap"

_TermKey = tuple[str, str]  # (instance_id, terminal_id)


def voltage_to_hex(voltage_v: float) -> str:
    """Map simulated rail voltage (V) to its heatmap color token."""
    if voltage_v >= VOLTAGE_GREEN_THRESHOLD_V:
        return EMERALD_VOLTAGE_HEX
    if voltage_v >= VOLTAGE_AMBER_THRESHOLD_V:
        return AMBER_VOLTAGE_HEX
    return CORAL_VOLTAGE_HEX


def compute_voltage_drop(
    distance_m: float,
    joint_count: int,
    *,
    supply_voltage_v: float = DEFAULT_SUPPLY_VOLTAGE_V,
    rail_resistance_ohm_per_m: float = DEFAULT_RAIL_RESISTANCE_OHM_PER_M,
    joint_resistance_ohm: float = DEFAULT_JOINT_RESISTANCE_OHM,
    nominal_current_a: float = DEFAULT_NOMINAL_CURRENT_A,
) -> tuple[float, float, float]:
    """Return ``(total_resistance_ohm, voltage_v, voltage_drop_v)`` for ``(d, N_joints)``."""
    total_r = max(0.0, float(distance_m)) * float(rail_resistance_ohm_per_m) + max(
        0, int(joint_count)
    ) * float(joint_resistance_ohm)
    drop_v = float(nominal_current_a) * total_r
    voltage_v = float(supply_voltage_v) - drop_v
    return (total_r, voltage_v, drop_v)


@dataclass(frozen=True)
class ElectricalBaseline:
    """Resolved electrical baseline parameters for the active track system & powerbase."""

    supply_voltage_v: float = DEFAULT_SUPPLY_VOLTAGE_V
    rail_resistance_ohm_per_m: float = DEFAULT_RAIL_RESISTANCE_OHM_PER_M
    joint_resistance_ohm: float = DEFAULT_JOINT_RESISTANCE_OHM
    nominal_current_a: float = DEFAULT_NOMINAL_CURRENT_A
    max_voltage_drop_v: float = DEFAULT_MAX_VOLTAGE_DROP_V
    source_label: str = ""


@dataclass(frozen=True)
class SlotVoltageSegment:
    """Simulated electrical voltage telemetry for a single Layer 3 slot on a placed piece."""

    instance_id: str
    slot_id: str
    lane_index: int
    distance_start_m: float
    distance_end_m: float
    joint_count_start: int
    joint_count_end: int
    voltage_start_v: float
    voltage_end_v: float
    voltage_drop_v: float
    color_hex: str


@dataclass(frozen=True)
class BoosterTapRecommendation:
    """Joint location where simulated voltage drop meets or exceeds the permissible limit."""

    joint_id: str
    instance_id: str
    port_id: str
    world_pos: tuple[float, float]
    distance_m: float
    voltage_v: float
    voltage_drop_v: float


@dataclass(frozen=True)
class PowerSimulationResult:
    """Aggregate output of ``simulate_power_distribution``."""

    available: bool
    unavailable_reason: str = ""
    baseline: ElectricalBaseline | None = None
    supply_voltage_v: float = 0.0
    supply_label: str = "—"
    max_drop_v: float = 0.0
    max_drop_distance_m: float = 0.0
    max_drop_lane: str = "—"
    segments: tuple[SlotVoltageSegment, ...] = ()
    segment_map: dict[tuple[str, str], SlotVoltageSegment] = field(default_factory=dict)
    booster_taps: tuple[BoosterTapRecommendation, ...] = ()


def _estimate_slot_length_mm(slot: dict[str, Any], part_def: dict[str, Any]) -> float:
    """Return Layer 3 slot arc length in millimeters, falling back to geometry/surface."""
    arc_len = float(slot.get("arc_length_mm") or 0.0)
    if arc_len > 0.0:
        return arc_len

    geom = slot.get("geometry")
    if isinstance(geom, dict):
        gtype = str(geom.get("type") or "").strip().lower()
        if gtype == "line":
            p0 = geom.get("p0", {})
            p1 = geom.get("p1", {})
            if isinstance(p0, dict) and isinstance(p1, dict):
                dist = math.hypot(
                    float(p1.get("x", 0.0)) - float(p0.get("x", 0.0)),
                    float(p1.get("y", 0.0)) - float(p0.get("y", 0.0)),
                )
                if dist > 0.0:
                    return dist
        elif gtype == "arc":
            radius = float(geom.get("radius", 0.0))
            sweep = abs(float(geom.get("sweep_angle_deg", 0.0)))
            if radius > 0.0 and sweep > 0.0:
                return radius * math.radians(sweep)

    surface = part_def.get("surface", {})
    if isinstance(surface, dict):
        surf_len = float(surface.get("length_mm") or 0.0)
        if surf_len > 0.0:
            return surf_len
    return 0.0


def _resolve_powerbase_label(pb_def: dict[str, Any], system_def: dict[str, Any]) -> str:
    pb_name = str(pb_def.get("name") or "")
    if "ARC PRO" in pb_name.upper():
        return "ARC PRO"
    if "ARC AIR" in pb_name.upper():
        return "ARC AIR"
    if "ARC ONE" in pb_name.upper():
        return "ARC ONE"
    part_num = str(pb_def.get("part_number") or "").strip()
    if part_num:
        return part_num
    return str(system_def.get("name") or system_def.get("system_id") or "")


def _extract_baseline(
    pb_pieces: list[tuple[PlacedPiece, dict[str, Any]]],
    all_pieces: list[PlacedPiece],
    part_lookup: PartLookupFn,
    system_lookup: SystemLookupFn | None,
) -> ElectricalBaseline | None:
    """Resolve ``ElectricalBaseline`` from the active Tier 2 ``TrackSystem`` and powerbase."""
    if not pb_pieces or system_lookup is None:
        return None

    candidate_system_ids: list[str] = []
    for piece, part_def in pb_pieces:
        sid = str(piece.system_id or part_def.get("system_id") or "").strip()
        if sid and sid not in candidate_system_ids:
            candidate_system_ids.append(sid)
    for piece in all_pieces:
        sid = str(piece.system_id or "").strip()
        if not sid:
            pdef = part_lookup(piece.part_number)
            sid = str(pdef.get("system_id") or "").strip() if isinstance(pdef, dict) else ""
        if sid and sid not in candidate_system_ids:
            candidate_system_ids.append(sid)

    system_def: dict[str, Any] | None = None
    baseline_raw: dict[str, Any] | None = None
    for sid in candidate_system_ids:
        sdef = system_lookup(sid)
        if isinstance(sdef, dict):
            eb = sdef.get("electrical_baseline")
            if isinstance(eb, dict) and eb:
                system_def = sdef
                baseline_raw = eb
                break

    if system_def is None or baseline_raw is None:
        return None

    rail_r = float(
        baseline_raw.get("linear_rail_resistance_ohms_per_m", DEFAULT_RAIL_RESISTANCE_OHM_PER_M)
    )
    joint_r = float(baseline_raw.get("joint_contact_resistance_ohms", DEFAULT_JOINT_RESISTANCE_OHM))
    v_supply = float(baseline_raw.get("nominal_supply_voltage_v", DEFAULT_SUPPLY_VOLTAGE_V))
    max_drop = float(baseline_raw.get("max_permissible_voltage_drop_v", DEFAULT_MAX_VOLTAGE_DROP_V))
    i_nom = float(baseline_raw.get("nominal_current_a", DEFAULT_NOMINAL_CURRENT_A))

    primary_pb_def = pb_pieces[0][1]
    pb_elec = primary_pb_def.get("electrical")
    if isinstance(pb_elec, dict) and pb_elec.get("supply_voltage_v") is not None:
        v_supply = float(pb_elec["supply_voltage_v"])

    return ElectricalBaseline(
        supply_voltage_v=v_supply,
        rail_resistance_ohm_per_m=rail_r,
        joint_resistance_ohm=joint_r,
        nominal_current_a=i_nom,
        max_voltage_drop_v=max_drop,
        source_label=_resolve_powerbase_label(primary_pb_def, system_def),
    )


def simulate_power_distribution(
    graph: TrackCircuitGraph,
    part_lookup: PartLookupFn | None,
    system_lookup: SystemLookupFn | None,
) -> PowerSimulationResult:
    """Simulate cumulative rail + joint voltage drop from all placed powerbases."""
    if part_lookup is None or len(graph.pieces) == 0:
        return PowerSimulationResult(
            available=False,
            unavailable_reason=POWER_OVERLAY_UNAVAILABLE_TOOLTIP,
        )

    pieces = graph.all_pieces()
    pb_pieces: list[tuple[PlacedPiece, dict[str, Any]]] = []
    part_defs: dict[str, dict[str, Any]] = {}
    for piece in pieces:
        pdef = part_lookup(piece.part_number)
        if isinstance(pdef, dict):
            part_defs[piece.instance_id] = pdef
            if is_powerbase_part(pdef):
                pb_pieces.append((piece, pdef))

    baseline = _extract_baseline(pb_pieces, pieces, part_lookup, system_lookup)
    if baseline is None:
        return PowerSimulationResult(
            available=False,
            unavailable_reason=POWER_OVERLAY_UNAVAILABLE_TOOLTIP,
        )

    pb_id_set = {piece.instance_id for piece, _ in pb_pieces}

    # Build undirected conductor graph over Layer 2 terminals:
    # node -> list of (neighbor, delta_resistance_ohm, delta_distance_m, delta_joints)
    adj: dict[_TermKey, list[tuple[_TermKey, float, float, int]]] = {}
    port_terms_map: dict[tuple[str, str], list[tuple[str, tuple[float, float]]]] = {}
    port_world_pos: dict[tuple[str, str], tuple[float, float]] = {}
    term_lane_index: dict[_TermKey, int] = {}

    def _add_undirected(
        u: _TermKey,
        v: _TermKey,
        delta_r: float,
        delta_d: float,
        delta_j: int,
    ) -> None:
        adj.setdefault(u, []).append((v, delta_r, delta_d, delta_j))
        adj.setdefault(v, []).append((u, delta_r, delta_d, delta_j))

    # 1. Internal slot conductor rails
    for piece in pieces:
        iid = piece.instance_id
        pdef = part_defs.get(iid)
        if pdef is None:
            continue
        pterms = _extract_piece_port_terminals(piece, pdef)
        for port in pdef.get("ports", []):
            if not isinstance(port, dict):
                continue
            pid = str(port.get("port_id", "")).strip()
            if not pid:
                continue
            pos = port.get("position", {})
            px = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
            py = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
            port_world_pos[(iid, pid)] = piece.world_point(px, py)
            raw_terms = port.get("terminals", [])
            if isinstance(raw_terms, list):
                for idx, term in enumerate(raw_terms):
                    if isinstance(term, dict):
                        tid = str(term.get("terminal_id", f"{pid}_L{idx}"))
                        term_lane_index[(iid, tid)] = int(term.get("lane_index", idx))
        for pid, tlist in pterms.items():
            port_terms_map[(iid, pid)] = tlist
            for tid, _ in tlist:
                adj.setdefault((iid, tid), [])

        slots = pdef.get("slots", [])
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                s_tid = str(slot.get("start_terminal_id") or "").strip()
                e_tid = str(slot.get("end_terminal_id") or "").strip()
                if not s_tid or not e_tid:
                    continue
                seg_m = _estimate_slot_length_mm(slot, pdef) / 1000.0
                seg_r = seg_m * baseline.rail_resistance_ohm_per_m
                _add_undirected((iid, s_tid), (iid, e_tid), seg_r, seg_m, 0)

    # 2. External mated joints (terminal-level + legacy port-level fallback)
    mated_terms: set[_TermKey] = set()
    joint_pairs: list[tuple[tuple[str, str], tuple[str, str], list[tuple[_TermKey, _TermKey]]]] = []
    joint_map: dict[frozenset[tuple[str, str]], list[tuple[_TermKey, _TermKey]]] = {}

    for piece in pieces:
        iid = piece.instance_id
        for local_tid, (other_id, other_port, other_tid) in piece.connected_terminals.items():
            if other_id not in part_defs:
                continue
            u = (iid, local_tid)
            v = (other_id, other_tid)
            mated_terms.add(u)
            mated_terms.add(v)
            if u < v:
                _add_undirected(u, v, baseline.joint_resistance_ohm, 0.0, 1)
                local_port = ""
                for (p_iid, p_pid), tlist in port_terms_map.items():
                    if p_iid == iid and any(tid == local_tid for tid, _ in tlist):
                        local_port = p_pid
                        break
                key = frozenset({(iid, local_port), (other_id, other_port)})
                joint_map.setdefault(key, []).append((u, v))

    visited_port_pairs: set[frozenset[tuple[str, str]]] = set()
    for piece in pieces:
        iid = piece.instance_id
        for port_id, (other_id, other_port) in piece.connected_ports.items():
            if other_id not in part_defs:
                continue
            pkey = frozenset({(iid, port_id), (other_id, other_port)})
            if pkey in visited_port_pairs:
                continue
            visited_port_pairs.add(pkey)
            terms_a = port_terms_map.get((iid, port_id), [])
            terms_b = port_terms_map.get((other_id, other_port), [])
            if any((iid, tid) in mated_terms for tid, _ in terms_a):
                continue
            for tid_a, tid_b in _pair_terminals_by_proximity(terms_a, terms_b):
                u = (iid, tid_a)
                v = (other_id, tid_b)
                _add_undirected(u, v, baseline.joint_resistance_ohm, 0.0, 1)
                joint_map.setdefault(pkey, []).append((u, v))

    for pkey, term_links in joint_map.items():
        ordered = sorted(pkey)
        if len(ordered) == 2:
            joint_pairs.append((ordered[0], ordered[1], term_links))

    # 3. Dijkstra from all Powerbase terminals (R = 0.0, d = 0.0, joints = 0)
    dist_state: dict[_TermKey, tuple[float, float, int]] = {}
    heap: list[tuple[float, float, int, _TermKey]] = []
    for pb_id in pb_id_set:
        for (p_iid, _pid), tlist in port_terms_map.items():
            if p_iid == pb_id:
                for tid, _ in tlist:
                    node = (pb_id, tid)
                    dist_state[node] = (0.0, 0.0, 0)
                    heapq.heappush(heap, (0.0, 0.0, 0, node))

    while heap:
        cur_r, cur_d, cur_j, node = heapq.heappop(heap)
        best = dist_state.get(node)
        if best is not None and cur_r > best[0] + 1e-12:
            continue
        for nxt, dr, dd, dj in adj.get(node, ()):
            nr = cur_r + dr
            nd = cur_d + dd
            nj = cur_j + dj
            prev = dist_state.get(nxt)
            if prev is None or nr < prev[0] - 1e-12:
                dist_state[nxt] = (nr, nd, nj)
                heapq.heappush(heap, (nr, nd, nj, nxt))

    # 4. Build per-slot voltage segments and locate worst-case voltage drop
    segments: list[SlotVoltageSegment] = []
    segment_map: dict[tuple[str, str], SlotVoltageSegment] = {}
    max_drop_v = 0.0
    max_drop_distance_m = 0.0
    max_drop_lane = "Lane 1"

    for piece in pieces:
        iid = piece.instance_id
        pdef = part_defs.get(iid)
        if pdef is None:
            continue
        slots = pdef.get("slots", [])
        if not isinstance(slots, list):
            continue
        for idx, slot in enumerate(slots):
            if not isinstance(slot, dict):
                continue
            slot_id = str(slot.get("slot_id") or f"SLOT_{idx}")
            s_tid = str(slot.get("start_terminal_id") or "").strip()
            e_tid = str(slot.get("end_terminal_id") or "").strip()
            s_state = dist_state.get((iid, s_tid))
            e_state = dist_state.get((iid, e_tid))
            if s_state is None and e_state is None:
                continue
            if s_state is None:
                s_state = e_state
            if e_state is None:
                e_state = s_state
            assert s_state is not None and e_state is not None

            v_start = baseline.supply_voltage_v - baseline.nominal_current_a * s_state[0]
            v_end = baseline.supply_voltage_v - baseline.nominal_current_a * e_state[0]
            v_min = min(v_start, v_end)
            drop_v = baseline.supply_voltage_v - v_min
            worst_d = s_state[1] if v_start <= v_end else e_state[1]
            lane_idx = term_lane_index.get((iid, s_tid), idx)

            seg = SlotVoltageSegment(
                instance_id=iid,
                slot_id=slot_id,
                lane_index=lane_idx,
                distance_start_m=s_state[1],
                distance_end_m=e_state[1],
                joint_count_start=s_state[2],
                joint_count_end=e_state[2],
                voltage_start_v=v_start,
                voltage_end_v=v_end,
                voltage_drop_v=drop_v,
                color_hex=voltage_to_hex(v_min),
            )
            segments.append(seg)
            segment_map[(iid, slot_id)] = seg

            if drop_v > max_drop_v + 1e-12:
                max_drop_v = drop_v
                max_drop_distance_m = worst_d
                max_drop_lane = f"Lane {lane_idx + 1}"

    # 5. Identify booster tap recommendations at joints with drop >= max_voltage_drop_v
    booster_taps: list[BoosterTapRecommendation] = []
    for (iid_a, port_a), (_iid_b, _port_b), term_links in joint_pairs:
        worst_r = -1.0
        worst_d = 0.0
        for u, v in term_links:
            for node in (u, v):
                st = dist_state.get(node)
                if st is not None and st[0] > worst_r:
                    worst_r = st[0]
                    worst_d = st[1]
        if worst_r < 0.0:
            continue
        drop_v = baseline.nominal_current_a * worst_r
        if drop_v >= baseline.max_voltage_drop_v - 1e-9:
            wpos = port_world_pos.get((iid_a, port_a), (0.0, 0.0))
            booster_taps.append(
                BoosterTapRecommendation(
                    joint_id=f"{iid_a}:{port_a}",
                    instance_id=iid_a,
                    port_id=port_a,
                    world_pos=wpos,
                    distance_m=worst_d,
                    voltage_v=baseline.supply_voltage_v - drop_v,
                    voltage_drop_v=drop_v,
                )
            )

    supply_label = (
        f"{baseline.supply_voltage_v:.1f} V ({baseline.source_label})"
        if baseline.source_label
        else f"{baseline.supply_voltage_v:.1f} V"
    )

    return PowerSimulationResult(
        available=True,
        unavailable_reason="",
        baseline=baseline,
        supply_voltage_v=baseline.supply_voltage_v,
        supply_label=supply_label,
        max_drop_v=max_drop_v,
        max_drop_distance_m=max_drop_distance_m,
        max_drop_lane=max_drop_lane,
        segments=tuple(segments),
        segment_map=segment_map,
        booster_taps=tuple(booster_taps),
    )
