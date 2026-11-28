"""Strict Layer 2 ConnectionPort mating, terminal verification, and snap math."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from modules.track_designer.models import (
    OpenPortInfo,
    PlacedPiece,
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)

DEFAULT_TERMINAL_TOLERANCE_MM = 1.0
_PRIMARY_ENTRY_NAMES = ("PORT_A", "PORT_ENTRY", "PORT_MAIN_ENTRY")


@dataclass(frozen=True)
class PortSpec:
    """Parsed Layer 2 ConnectionPort metadata in piece-local coordinates."""

    port_id: str
    position: tuple[float, float]
    normal: tuple[float, float]
    width_mm: float
    terminals: tuple[tuple[str, int, tuple[float, float]], ...]


@dataclass(frozen=True)
class MatingResult:
    """Result of strict Layer 2 port-to-port alignment computation."""

    position: tuple[float, float]
    rotation_deg: float
    candidate_port_id: str
    aligned_terminals: bool
    normal_dot: float


def extract_port_specs(part_def: dict[str, Any]) -> list[PortSpec]:
    """Parse all Layer 2 ``ports`` from a Tier 3 part definition dictionary."""
    raw_ports = part_def.get("ports", [])
    if not isinstance(raw_ports, list):
        return []
    specs: list[PortSpec] = []
    for port in raw_ports:
        if not isinstance(port, dict):
            continue
        pid = str(port.get("port_id", "")).strip()
        if not pid:
            continue
        pos = port.get("position", {})
        nrm = port.get("normal", {})
        lx = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
        ly = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
        ndx = float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0
        ndy = float(nrm.get("dy", -1.0)) if isinstance(nrm, dict) else -1.0
        nlen = math.hypot(ndx, ndy)
        if nlen > 1e-9:
            ndx /= nlen
            ndy /= nlen
        width_mm = float(port.get("width_mm", 0.0) or 0.0)

        raw_terms = port.get("terminals", [])
        terms: list[tuple[str, int, tuple[float, float]]] = []
        if isinstance(raw_terms, list):
            for idx, term in enumerate(raw_terms):
                if not isinstance(term, dict):
                    continue
                tid = str(term.get("terminal_id", f"{pid}_L{idx}"))
                lane_idx = int(term.get("lane_index", idx))
                tpos = term.get("position", {})
                tx = float(tpos.get("x", lx)) if isinstance(tpos, dict) else lx
                ty = float(tpos.get("y", ly)) if isinstance(tpos, dict) else ly
                terms.append((tid, lane_idx, (tx, ty)))
        specs.append(
            PortSpec(
                port_id=pid,
                position=(lx, ly),
                normal=(ndx, ndy),
                width_mm=width_mm,
                terminals=tuple(terms),
            )
        )
    return specs


def get_port_spec(part_def: dict[str, Any], port_id: str | None = None) -> PortSpec | None:
    """Return the ``PortSpec`` matching ``port_id``, or the primary entry port if omitted."""
    specs = extract_port_specs(part_def)
    if not specs:
        return None
    if port_id is not None:
        for spec in specs:
            if spec.port_id == port_id:
                return spec
    return specs[0]


def select_default_mating_port(
    part_def: dict[str, Any],
    anchor_port_spec: PortSpec | None = None,
) -> PortSpec | None:
    """Select the primary straight-through entrance port for mating ``part_def``.

    When ``anchor_port_spec`` is provided, prefers an entrance port whose lane/terminal
    count matches the anchor port. For asymmetric pieces (such as ``C7014`` 1:2 pit
    diverters), selects the primary entrance port (``PORT_ENTRY`` / ``PORT_MAIN_ENTRY`` /
    ``PORT_A``) so the straight-through roadbed aligns seamlessly.
    """
    specs = extract_port_specs(part_def)
    if not specs:
        return None

    def _entry_priority(spec: PortSpec) -> tuple[int, int, int]:
        # 0 = matches anchor terminal count, 1 = different terminal count
        term_mismatch = 0
        if anchor_port_spec is not None and anchor_port_spec.terminals and spec.terminals:
            term_mismatch = 0 if len(spec.terminals) == len(anchor_port_spec.terminals) else 1
        # Prefer explicit primary entry port IDs
        name_rank = (
            _PRIMARY_ENTRY_NAMES.index(spec.port_id)
            if spec.port_id in _PRIMARY_ENTRY_NAMES
            else len(_PRIMARY_ENTRY_NAMES)
        )
        # Prefer ports facing -Y (standard local entry direction)
        normal_rank = 0 if spec.normal[1] < -0.5 else 1
        return (term_mismatch, name_rank, normal_rank)

    return min(specs, key=_entry_priority)


def _world_terminals_for_port(
    port_spec: PortSpec,
    tx: float,
    ty: float,
    rotation_deg: float,
    is_flipped: bool,
) -> list[tuple[str, int, tuple[float, float]]]:
    """Transform all local terminals of ``port_spec`` into world coordinates."""
    return [
        (
            tid,
            lane_idx,
            transform_local_point(lx, ly, tx, ty, rotation_deg, is_flipped),
        )
        for tid, lane_idx, (lx, ly) in port_spec.terminals
    ]


def _extract_boundary_centroid_local(part_def: dict[str, Any]) -> tuple[float, float]:
    """Return the mean local coordinate of the Layer 1 boundary polygon."""
    surface = part_def.get("surface", {})
    if not isinstance(surface, dict):
        return (0.0, 0.0)
    poly = surface.get("boundary_polygon", [])
    if not isinstance(poly, list) or not poly:
        return (0.0, 0.0)
    xs: list[float] = []
    ys: list[float] = []
    for pt in poly:
        if isinstance(pt, dict) and "x" in pt and "y" in pt:
            xs.append(float(pt["x"]))
            ys.append(float(pt["y"]))
    if not xs:
        return (0.0, 0.0)
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def _terminals_coincide(
    world_terms_a: list[tuple[str, int, tuple[float, float]]],
    world_terms_b: list[tuple[str, int, tuple[float, float]]],
    tolerance_mm: float = DEFAULT_TERMINAL_TOLERANCE_MM,
) -> bool:
    """Return True when every terminal on the narrower port coincides with one on the wider."""
    if not world_terms_a or not world_terms_b:
        return True
    smaller, larger = (
        (world_terms_b, world_terms_a)
        if len(world_terms_b) <= len(world_terms_a)
        else (world_terms_a, world_terms_b)
    )
    for _tid_s, _lane_s, (sx, sy) in smaller:
        min_dist = min(math.hypot(sx - lx, sy - ly) for _tid_l, _lane_l, (lx, ly) in larger)
        if min_dist > tolerance_mm:
            return False
    return True


def compute_strict_port_mating(
    candidate_part_def: dict[str, Any],
    anchor_world_pos: tuple[float, float],
    anchor_world_normal: tuple[float, float],
    *,
    is_flipped: bool = False,
    candidate_port_id: str | None = None,
    anchor_piece: PlacedPiece | None = None,
    anchor_part_def: dict[str, Any] | None = None,
    anchor_port_id: str | None = None,
) -> MatingResult | None:
    """Compute strict Layer 2 port-to-port transform aligning normals and slot terminals.

    Protocol:
    1. Opposing normal rotation:
       ``theta_rot = atan2(-n_A.y, -n_A.x) - atan2(n_B.y, n_B.x)`` (accounting for flip).
    2. Origin translation:
       Rotate port ``P_B`` local origin ``(x_B, y_B)`` by ``theta_rot`` to ``(x'_B, y'_B)``
       and set ``world_pos = (x_A - x'_B, y_A - y'_B)``.
    3. Slot terminal pin alignment:
       When mating ports with different lane counts (e.g., 1-lane ``C7014 (CA)`` pit
       diverger onto a 2-lane ``C8201 (J)`` curve), align the candidate's terminal onto
       the best-clearance mating terminal on the anchor port so guide slots coincide
       exact-to-coordinate and roadbed edges remain flush with zero overlap.
    """
    anchor_spec: PortSpec | None = None
    anchor_world_terms: list[tuple[str, int, tuple[float, float]]] = []
    if anchor_piece is not None and anchor_part_def is not None and anchor_port_id is not None:
        anchor_spec = get_port_spec(anchor_part_def, anchor_port_id)
        if anchor_spec is not None:
            anchor_world_terms = _world_terminals_for_port(
                anchor_spec,
                anchor_piece.position[0],
                anchor_piece.position[1],
                anchor_piece.rotation_deg,
                anchor_piece.is_flipped,
            )

    cand_spec = (
        get_port_spec(candidate_part_def, candidate_port_id)
        if candidate_port_id is not None
        else select_default_mating_port(candidate_part_def, anchor_spec)
    )
    if cand_spec is None:
        return None

    # Step 1 & 2: Compute opposing normal rotation & direct port-origin translation
    pos, rot_deg = compute_mated_transform(
        local_port_pos=cand_spec.position,
        local_port_normal=cand_spec.normal,
        target_world_pos=anchor_world_pos,
        target_world_normal=anchor_world_normal,
        is_flipped=is_flipped,
    )

    cand_world_normal = transform_local_normal(
        cand_spec.normal[0],
        cand_spec.normal[1],
        rot_deg,
        is_flipped,
    )
    normal_dot = (
        anchor_world_normal[0] * cand_world_normal[0]
        + anchor_world_normal[1] * cand_world_normal[1]
    )

    cand_world_terms = _world_terminals_for_port(
        cand_spec,
        pos[0],
        pos[1],
        rot_deg,
        is_flipped,
    )

    # Step 3: Verify terminal pin alignment; adjust lateral offset if lane counts differ
    aligned = _terminals_coincide(anchor_world_terms, cand_world_terms)
    if not aligned and anchor_world_terms and cand_spec.terminals:
        # Align candidate's primary terminal to the best anchor terminal so slots coincide
        # and asymmetric geometry (like pit diverger flares) projects away from sibling lanes.
        cand_local_t0 = cand_spec.terminals[0][2]
        local_centroid = _extract_boundary_centroid_local(candidate_part_def)
        best_pos = pos
        best_score = -1.0

        for idx, (_tid_a, _lane_a, target_term_world) in enumerate(anchor_world_terms):
            trial_pos, _trial_rot = compute_mated_transform(
                local_port_pos=cand_local_t0,
                local_port_normal=cand_spec.normal,
                target_world_pos=target_term_world,
                target_world_normal=anchor_world_normal,
                is_flipped=is_flipped,
            )
            trial_terms = _world_terminals_for_port(
                cand_spec,
                trial_pos[0],
                trial_pos[1],
                rot_deg,
                is_flipped,
            )
            if not _terminals_coincide(anchor_world_terms, trial_terms):
                continue

            # Score by distance from candidate body centroid to other (unmated) anchor terminals
            # so asymmetric pit lanes flare outward instead of overlapping the adjacent lane.
            wx_c, wy_c = transform_local_point(
                local_centroid[0],
                local_centroid[1],
                trial_pos[0],
                trial_pos[1],
                rot_deg,
                is_flipped,
            )
            other_terms = [
                tpos for j, (_tid, _ln, tpos) in enumerate(anchor_world_terms) if j != idx
            ]
            if other_terms:
                clearance = min(math.hypot(wx_c - ox, wy_c - oy) for ox, oy in other_terms)
            else:
                clearance = 0.0
            # Tie-break slightly in favor of earlier lane index (L0)
            score = clearance - idx * 1e-4
            if score > best_score:
                best_score = score
                best_pos = trial_pos
                aligned = True

        pos = best_pos

    return MatingResult(
        position=pos,
        rotation_deg=rot_deg,
        candidate_port_id=cand_spec.port_id,
        aligned_terminals=aligned,
        normal_dot=normal_dot,
    )


def verify_terminal_alignment(
    piece_a: PlacedPiece,
    part_a: dict[str, Any],
    port_a_id: str,
    piece_b: PlacedPiece,
    part_b: dict[str, Any],
    port_b_id: str,
    *,
    tolerance_mm: float = DEFAULT_TERMINAL_TOLERANCE_MM,
) -> bool:
    """Verify opposing normal vectors and coinciding slot terminals between two mated ports."""
    spec_a = get_port_spec(part_a, port_a_id)
    spec_b = get_port_spec(part_b, port_b_id)
    if spec_a is None or spec_b is None:
        return False

    na = piece_a.world_normal(spec_a.normal[0], spec_a.normal[1])
    nb = piece_b.world_normal(spec_b.normal[0], spec_b.normal[1])
    dot = na[0] * nb[0] + na[1] * nb[1]
    if dot > -0.999:
        return False

    terms_a = _world_terminals_for_port(
        spec_a, piece_a.position[0], piece_a.position[1], piece_a.rotation_deg, piece_a.is_flipped
    )
    terms_b = _world_terminals_for_port(
        spec_b, piece_b.position[0], piece_b.position[1], piece_b.rotation_deg, piece_b.is_flipped
    )
    return _terminals_coincide(terms_a, terms_b, tolerance_mm=tolerance_mm)


@dataclass(frozen=True)
class GroupPortSnap:
    """Magnetic Layer 2 port snap candidate between a dragged group and a stationary piece."""

    moving_instance_id: str
    moving_port_id: str
    target_port: OpenPortInfo
    delta: tuple[float, float]
    distance_mm: float


def find_group_port_snap(
    moving_open_ports: list[OpenPortInfo],
    stationary_open_ports: list[OpenPortInfo],
    *,
    max_distance_mm: float = 25.0,
) -> GroupPortSnap | None:
    """Find the closest Layer 2 port-to-port snap between a dragged group and stationary pieces.

    Enforces strict Layer 2 port alignment: never snaps to bounding boxes, edges, or corners.
    Requires opposing normals (or compatible translation) within ``max_distance_mm``.
    """
    best: GroupPortSnap | None = None
    best_dist = float(max_distance_mm)

    for m_port in moving_open_ports:
        mx, my = m_port.world_pos
        mnx, mny = m_port.world_normal
        for t_port in stationary_open_ports:
            tx, ty = t_port.world_pos
            dist = math.hypot(tx - mx, ty - my)
            if dist > best_dist:
                continue
            tnx, tny = t_port.world_normal
            # Require opposing port normals (within ~30 deg tolerance for dragged groups)
            dot = mnx * tnx + mny * tny
            if dot > -0.866:
                continue
            best_dist = dist
            best = GroupPortSnap(
                moving_instance_id=m_port.instance_id,
                moving_port_id=m_port.port_id,
                target_port=t_port,
                delta=(tx - mx, ty - my),
                distance_mm=dist,
            )
    return best
