"""Layer 2 discrete SlotTerminal snapping solver and multi-lane lateral offset engine."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from modules.track_designer.models import (
    OpenPortInfo,
    OpenTerminalInfo,
    PlacedPiece,
    transform_local_normal,
    transform_local_point,
)
from modules.track_designer.placement import PortSpec, extract_port_specs

DEFAULT_SNAP_THRESHOLD_MM = 30.0
DEFAULT_TERMINAL_TOLERANCE_MM = 1.0


@dataclass(frozen=True)
class TerminalMate:
    """A single discrete Layer 2 ``SlotTerminal`` mating pair."""

    candidate_instance_id: str
    candidate_port_id: str
    candidate_terminal_id: str
    candidate_lane_index: int
    target_instance_id: str
    target_port_id: str
    target_terminal_id: str
    target_lane_index: int
    world_pos: tuple[float, float]


@dataclass(frozen=True)
class TerminalSnapCandidate:
    """Solved Layer 2 terminal-level snap pose and mated connector pin list."""

    position: tuple[float, float]
    rotation_deg: float
    is_flipped: bool
    candidate_port_id: str
    target_instance_id: str
    target_port_id: str
    mated_terminals: tuple[TerminalMate, ...]
    snap_points: tuple[tuple[float, float], ...]
    distance_mm: float
    delta: tuple[float, float] = (0.0, 0.0)
    moving_instance_id: str = ""
    target_port: OpenPortInfo | None = None

    @property
    def moving_port_id(self) -> str:
        """Backward-compatible alias for ``candidate_port_id``."""
        return self.candidate_port_id


def compute_opposing_rotation_deg(
    local_normal: tuple[float, float],
    target_world_normal: tuple[float, float],
    *,
    is_flipped: bool = False,
) -> float:
    """Compute ``theta_align`` so ``local_normal`` opposes ``target_world_normal`` (180 deg)."""
    mnx = -local_normal[0] if is_flipped else local_normal[0]
    mny = local_normal[1]
    local_angle = math.atan2(mny, mnx)
    target_angle = math.atan2(-target_world_normal[1], -target_world_normal[0])
    return math.degrees(target_angle - local_angle) % 360.0


def compute_terminal_translation(
    local_terminal_pos: tuple[float, float],
    target_terminal_world_pos: tuple[float, float],
    rotation_deg: float,
    *,
    is_flipped: bool = False,
) -> tuple[float, float]:
    """Compute piece translation ``T_A,world - R(theta) * T_B,local`` mating two terminals."""
    rx, ry = transform_local_point(
        local_terminal_pos[0],
        local_terminal_pos[1],
        0.0,
        0.0,
        rotation_deg,
        is_flipped,
    )
    return (target_terminal_world_pos[0] - rx, target_terminal_world_pos[1] - ry)


def _group_open_terminals_by_port(
    open_terminals: list[OpenTerminalInfo],
) -> dict[tuple[str, str], list[OpenTerminalInfo]]:
    grouped: dict[tuple[str, str], list[OpenTerminalInfo]] = {}
    for term in open_terminals:
        grouped.setdefault((term.instance_id, term.port_id), []).append(term)
    return grouped


def _find_simultaneous_mates(
    cand_spec: PortSpec,
    cand_instance_id: str,
    candidate_pos: tuple[float, float],
    rotation_deg: float,
    is_flipped: bool,
    target_port_terminals: list[OpenTerminalInfo],
    *,
    tolerance_mm: float = DEFAULT_TERMINAL_TOLERANCE_MM,
) -> tuple[TerminalMate, ...]:
    """Return all discrete terminal pairs coinciding within ``tolerance_mm``."""
    mates: list[TerminalMate] = []
    used_target_ids: set[str] = set()

    for tid_b, lane_b, (lx, ly) in cand_spec.terminals:
        wx, wy = transform_local_point(
            lx,
            ly,
            candidate_pos[0],
            candidate_pos[1],
            rotation_deg,
            is_flipped,
        )
        best_target: OpenTerminalInfo | None = None
        best_dist = tolerance_mm
        for term_a in target_port_terminals:
            if term_a.terminal_id in used_target_ids:
                continue
            dist = math.hypot(wx - term_a.world_pos[0], wy - term_a.world_pos[1])
            if dist <= best_dist:
                best_dist = dist
                best_target = term_a
        if best_target is not None:
            used_target_ids.add(best_target.terminal_id)
            mates.append(
                TerminalMate(
                    candidate_instance_id=cand_instance_id,
                    candidate_port_id=cand_spec.port_id,
                    candidate_terminal_id=tid_b,
                    candidate_lane_index=lane_b,
                    target_instance_id=best_target.instance_id,
                    target_port_id=best_target.port_id,
                    target_terminal_id=best_target.terminal_id,
                    target_lane_index=best_target.lane_index,
                    world_pos=best_target.world_pos,
                )
            )
    return tuple(mates)


def _mean_point(points: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    n = len(points)
    if n == 0:
        return (0.0, 0.0)
    return (
        sum(pt[0] for pt in points) / n,
        sum(pt[1] for pt in points) / n,
    )


def _candidate_sort_key(cand: TerminalSnapCandidate) -> tuple[float, int]:
    """Sort by minimum Euclidean distance, breaking near-ties by more mated terminals."""
    return (round(cand.distance_mm, 6), -len(cand.mated_terminals))


def solve_terminal_snap_for_part(
    candidate_part_def: dict[str, Any],
    cursor_pos: tuple[float, float],
    stationary_open_terminals: list[OpenTerminalInfo],
    *,
    is_flipped: bool = False,
    snap_threshold_mm: float = DEFAULT_SNAP_THRESHOLD_MM,
    terminal_tolerance_mm: float = DEFAULT_TERMINAL_TOLERANCE_MM,
    candidate_port_ids: set[str] | None = None,
    use_piece_position_distance: bool = False,
) -> TerminalSnapCandidate | None:
    """Solve Layer 2 discrete terminal snapping for a dragged catalog part.

    Evaluates all ``(T_{B,j}, T_{A,i})`` terminal pairing permutations across candidate
    ports and stationary open ports. Never uses Layer 1 roadbed centers or port origins.

    Args:
        candidate_part_def: Tier 3 part definition dictionary for the candidate piece.
        cursor_pos: World ``(x, y)`` cursor or candidate piece position in mm.
        stationary_open_terminals: Open ``SlotTerminal``s on stationary placed pieces.
        is_flipped: Whether the candidate piece is laterally mirrored.
        snap_threshold_mm: Maximum capture radius in mm (default 30.0 mm).
        terminal_tolerance_mm: Coincidence tolerance for simultaneous multi-lane mates.
        candidate_port_ids: Optional whitelist of candidate port IDs to consider.
        use_piece_position_distance: When True, measure Euclidean distance from
            ``cursor_pos`` to ``candidate_pos``; when False (palette cursor drag),
            measure distance from ``cursor_pos`` to the mated terminal pin(s) centroid
            so single-lane parts snap cleanly to L0 or L1 without snapping to roadbed center.
    """
    if not stationary_open_terminals:
        return None
    cand_specs = extract_port_specs(candidate_part_def)
    if not cand_specs:
        return None

    cx, cy = float(cursor_pos[0]), float(cursor_pos[1])
    grouped_targets = _group_open_terminals_by_port(stationary_open_terminals)

    best: TerminalSnapCandidate | None = None
    seen_solutions: set[tuple[str, str, str, int, int]] = set()

    for cand_spec in cand_specs:
        if not cand_spec.terminals:
            continue
        if candidate_port_ids is not None and cand_spec.port_id not in candidate_port_ids:
            continue

        for (target_iid, target_pid), target_terms in grouped_targets.items():
            if not target_terms:
                continue
            target_normal = target_terms[0].world_normal
            theta_align = compute_opposing_rotation_deg(
                cand_spec.normal,
                target_normal,
                is_flipped=is_flipped,
            )

            for _tid_b, _lane_b, local_t_pos in cand_spec.terminals:
                for term_a in target_terms:
                    cand_pos = compute_terminal_translation(
                        local_t_pos,
                        term_a.world_pos,
                        theta_align,
                        is_flipped=is_flipped,
                    )
                    # Deduplicate identical poses produced by dual-lane simultaneous mates
                    dedup_key = (
                        cand_spec.port_id,
                        target_iid,
                        target_pid,
                        round(cand_pos[0] * 10.0),
                        round(cand_pos[1] * 10.0),
                    )
                    if dedup_key in seen_solutions:
                        continue
                    seen_solutions.add(dedup_key)

                    mates = _find_simultaneous_mates(
                        cand_spec,
                        "",
                        cand_pos,
                        theta_align,
                        is_flipped,
                        target_terms,
                        tolerance_mm=terminal_tolerance_mm,
                    )
                    if not mates:
                        continue

                    snap_points = tuple(m.world_pos for m in mates)
                    if use_piece_position_distance:
                        ref_x, ref_y = cand_pos
                    else:
                        ref_x, ref_y = _mean_point(snap_points)

                    dist = math.hypot(cx - ref_x, cy - ref_y)
                    if dist > snap_threshold_mm:
                        continue

                    target_port_info = OpenPortInfo(
                        instance_id=target_iid,
                        port_id=target_pid,
                        world_pos=_mean_point(snap_points),
                        world_normal=target_normal,
                    )
                    candidate = TerminalSnapCandidate(
                        position=cand_pos,
                        rotation_deg=theta_align,
                        is_flipped=is_flipped,
                        candidate_port_id=cand_spec.port_id,
                        target_instance_id=target_iid,
                        target_port_id=target_pid,
                        mated_terminals=mates,
                        snap_points=snap_points,
                        distance_mm=dist,
                        delta=(0.0, 0.0),
                        moving_instance_id="",
                        target_port=target_port_info,
                    )
                    if best is None or _candidate_sort_key(candidate) < _candidate_sort_key(best):
                        best = candidate

    return best


def solve_terminal_snap_for_group(
    moving_pieces: list[tuple[PlacedPiece, dict[str, Any]]],
    moving_open_terminals: list[OpenTerminalInfo],
    stationary_open_terminals: list[OpenTerminalInfo],
    *,
    dx: float = 0.0,
    dy: float = 0.0,
    snap_threshold_mm: float = DEFAULT_SNAP_THRESHOLD_MM,
    terminal_tolerance_mm: float = DEFAULT_TERMINAL_TOLERANCE_MM,
    allow_rotation_align: bool | None = None,
) -> TerminalSnapCandidate | None:
    """Solve Layer 2 discrete terminal snapping for one or more dragged placed pieces.

    For a single dragged piece (when ``allow_rotation_align`` is True or omitted),
    computes exact opposing-normal rotation ``theta_align`` and terminal-to-terminal
    translation ``candidate_pos = T_A,world - R(theta_align) * T_B,local``.
    For multi-piece groups, preserves group orientation and requires opposing normals
    (within ~30 deg) with exact terminal-to-terminal translation delta.
    """
    if not moving_open_terminals or not stationary_open_terminals:
        return None

    single_piece = len(moving_pieces) == 1
    can_rotate = single_piece if allow_rotation_align is None else bool(allow_rotation_align)

    pieces_by_id = {piece.instance_id: (piece, part_def) for piece, part_def in moving_pieces}
    grouped_moving = _group_open_terminals_by_port(moving_open_terminals)
    grouped_stationary = _group_open_terminals_by_port(stationary_open_terminals)

    best: TerminalSnapCandidate | None = None
    seen_solutions: set[tuple[str, str, str, str, int, int]] = set()

    for (mov_iid, mov_pid), mov_terms in grouped_moving.items():
        pair = pieces_by_id.get(mov_iid)
        if pair is None:
            continue
        piece, part_def = pair
        specs = {s.port_id: s for s in extract_port_specs(part_def)}
        cand_spec = specs.get(mov_pid)
        if cand_spec is None or not cand_spec.terminals:
            continue

        open_mov_term_ids = {t.terminal_id for t in mov_terms}
        open_cand_spec = PortSpec(
            port_id=cand_spec.port_id,
            position=cand_spec.position,
            normal=cand_spec.normal,
            width_mm=cand_spec.width_mm,
            terminals=tuple(t for t in cand_spec.terminals if t[0] in open_mov_term_ids),
        )
        if not open_cand_spec.terminals:
            continue

        dragged_pos = (piece.position[0] + dx, piece.position[1] + dy)
        cur_world_normal = transform_local_normal(
            cand_spec.normal[0],
            cand_spec.normal[1],
            piece.rotation_deg,
            piece.is_flipped,
        )

        for (target_iid, target_pid), target_terms in grouped_stationary.items():
            if not target_terms:
                continue
            target_normal = target_terms[0].world_normal

            if can_rotate:
                theta_align = compute_opposing_rotation_deg(
                    cand_spec.normal,
                    target_normal,
                    is_flipped=piece.is_flipped,
                )
            else:
                dot = (
                    cur_world_normal[0] * target_normal[0] + cur_world_normal[1] * target_normal[1]
                )
                if dot > -0.866:
                    continue
                theta_align = piece.rotation_deg

            for _tid_b, _lane_b, local_t_pos in open_cand_spec.terminals:
                for term_a in target_terms:
                    cand_pos = compute_terminal_translation(
                        local_t_pos,
                        term_a.world_pos,
                        theta_align,
                        is_flipped=piece.is_flipped,
                    )
                    dedup_key = (
                        mov_iid,
                        mov_pid,
                        target_iid,
                        target_pid,
                        round(cand_pos[0] * 10.0),
                        round(cand_pos[1] * 10.0),
                    )
                    if dedup_key in seen_solutions:
                        continue
                    seen_solutions.add(dedup_key)

                    delta = (cand_pos[0] - dragged_pos[0], cand_pos[1] - dragged_pos[1])
                    dist = math.hypot(delta[0], delta[1])
                    if dist > snap_threshold_mm:
                        continue

                    mates = _find_simultaneous_mates(
                        open_cand_spec,
                        mov_iid,
                        cand_pos,
                        theta_align,
                        piece.is_flipped,
                        target_terms,
                        tolerance_mm=terminal_tolerance_mm,
                    )
                    if not mates:
                        continue

                    snap_points = tuple(m.world_pos for m in mates)
                    target_port_info = OpenPortInfo(
                        instance_id=target_iid,
                        port_id=target_pid,
                        world_pos=_mean_point(snap_points),
                        world_normal=target_normal,
                    )
                    candidate = TerminalSnapCandidate(
                        position=cand_pos,
                        rotation_deg=theta_align,
                        is_flipped=piece.is_flipped,
                        candidate_port_id=mov_pid,
                        target_instance_id=target_iid,
                        target_port_id=target_pid,
                        mated_terminals=mates,
                        snap_points=snap_points,
                        distance_mm=dist,
                        delta=delta,
                        moving_instance_id=mov_iid,
                        target_port=target_port_info,
                    )
                    if best is None or _candidate_sort_key(candidate) < _candidate_sort_key(best):
                        best = candidate

    return best
