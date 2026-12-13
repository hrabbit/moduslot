"""Decoupled Track Head, magnetic placement, and circuit management engine."""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthReport,
    FlowDirectionState,
    TrackModeState,
    evaluate_flow_direction,
    evaluate_track_mode,
)
from modules.track_designer.models import (
    IoNode,
    OpenPortInfo,
    OpenTerminalInfo,
    PlacedPiece,
    TrackCircuitGraph,
    TrackHead,
    compute_mated_transform,
    io_direction_for_role,
    normalize_flow_direction,
    normalize_track_mode,
)
from modules.track_designer.placement import (
    compute_strict_port_mating,
    extract_port_specs,
    get_port_spec,
)
from modules.track_designer.power import (
    PowerSimulationResult,
    simulate_power_distribution,
)
from modules.track_designer.snapping import (
    DEFAULT_SNAP_THRESHOLD_MM,
    DEFAULT_TERMINAL_TOLERANCE_MM,
    TerminalSnapCandidate,
    _find_secondary_mates_for_part,
    _group_open_terminals_by_port,
    solve_terminal_snap_for_group,
    solve_terminal_snap_for_part,
)
from modules.track_designer.topology import (
    DEFAULT_RECONCILE_ANGLE_TOLERANCE_DEG,
    DEFAULT_RECONCILE_TOLERANCE_MM,
    reconcile_topology,
)
from moduslot.core import paths
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine

_logger = get_logger("modules.track_designer.engine")

DEFAULT_GRID_SPACING_MM = 50.0


@dataclass(frozen=True)
class GhostPreview:
    """Transient placement preview rendered on the canvas during hover or drag."""

    part_number: str
    part_def: dict[str, Any]
    position: tuple[float, float]
    rotation_deg: float
    is_flipped: bool
    snapped_port: OpenPortInfo | None = None
    snap_candidate: TerminalSnapCandidate | None = None
    snap_points: tuple[tuple[float, float], ...] = ()


def _extract_port_local_pose(
    part_def: dict[str, Any],
    port_id: str | None = None,
) -> tuple[str, tuple[float, float], tuple[float, float]] | None:
    """Return ``(port_id, (lx, ly), (ndx, ndy))`` for ``port_id`` or the first port."""
    raw_ports = part_def.get("ports", [])
    if not isinstance(raw_ports, list) or not raw_ports:
        return None

    chosen: dict[str, Any] | None = None
    if port_id is not None:
        for port in raw_ports:
            if isinstance(port, dict) and str(port.get("port_id", "")) == port_id:
                chosen = port
                break
    if chosen is None:
        for port in raw_ports:
            if isinstance(port, dict) and str(port.get("port_id", "")).strip():
                chosen = port
                break
    if chosen is None:
        return None

    pid = str(chosen.get("port_id", "")).strip()
    pos = chosen.get("position", {})
    nrm = chosen.get("normal", {})
    lx = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
    ly = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
    ndx = float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0
    ndy = float(nrm.get("dy", -1.0)) if isinstance(nrm, dict) else -1.0
    return (pid, (lx, ly), (ndx, ndy))


def _choose_primary_exit_port(
    piece: PlacedPiece,
    part_def: dict[str, Any],
    graph: TrackCircuitGraph,
    exclude_port_id: str | None = None,
) -> OpenPortInfo | None:
    """Choose the preferred open exit port on ``piece`` (prefers ports after entry)."""
    open_ports = graph.get_open_ports(piece.instance_id, part_def)
    if not open_ports:
        return None
    if exclude_port_id is not None:
        for port in open_ports:
            if port.port_id != exclude_port_id:
                return port
    # Prefer the second port (exit) over the first (entry) when both are open
    if len(open_ports) >= 2:
        return open_ports[1]
    return open_ports[0]


class TrackDesignerEngine(BaseEngine):
    """Background computational engine for Track Designer placement and topology.

    Executes cleanly without referencing any PySide6 GUI widgets.
    """

    circuit_changed = Signal()
    track_head_changed = Signal(object)
    selection_changed = Signal(object)
    ghost_preview_changed = Signal(object)
    dirty_changed = Signal(bool)
    io_nodes_changed = Signal()
    io_node_selected = Signal(object)

    def __init__(
        self,
        parts_engine: Any = None,
        snap_threshold_mm: float = DEFAULT_SNAP_THRESHOLD_MM,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._parts_engine: Any = parts_engine
        self._graph = TrackCircuitGraph()
        self._graph.part_lookup = self.get_part_definition
        self._health_analyzer = CircuitHealthAnalyzer(part_lookup=self.get_part_definition)
        self._track_head: TrackHead | None = None
        self._selected_piece_id: str | None = None
        self._selected_piece_ids: set[str] = set()
        self._selected_io_node_id: str | None = None
        self._candidate_part_number: str | None = None
        self._candidate_flipped: bool = False
        self._ghost_preview: GhostPreview | None = None
        self._snap_enabled: bool = True
        self._snap_threshold_mm: float = float(snap_threshold_mm)
        self._dirty: bool = False
        self._current_file_path: Path | None = None

    # ------------------------------------------------------------------
    # Parts Catalog Integration
    # ------------------------------------------------------------------
    def set_parts_engine(self, parts_engine: Any) -> None:
        """Bind the runtime ``PartsManagerEngine`` instance."""
        self._parts_engine = parts_engine

    @property
    def parts_engine(self) -> Any:
        """Return the bound ``PartsManagerEngine`` instance, if available."""
        return self._parts_engine

    def get_brands(self) -> list[dict[str, Any]]:
        """Query Tier 1 Brands from ``parts_manager``."""
        if self._parts_engine is None or not hasattr(self._parts_engine, "get_brands"):
            return []
        return list(self._parts_engine.get_brands())

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Query Tier 2 TrackSystems from ``parts_manager``, optionally filtered by Brand."""
        if self._parts_engine is None or not hasattr(self._parts_engine, "get_systems"):
            return []
        return list(self._parts_engine.get_systems(brand_id=brand_id))

    def get_parts(
        self,
        brand_id: str | None = None,
        system_id: str | None = None,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query Tier 3 TrackParts from ``parts_manager`` matching filter criteria."""
        if self._parts_engine is None or not hasattr(self._parts_engine, "get_catalog"):
            return []
        criteria: dict[str, Any] = {}
        if brand_id:
            criteria["brand_id"] = brand_id
        if system_id:
            criteria["system_id"] = system_id
        if category:
            criteria["category"] = category
        return list(self._parts_engine.get_catalog(criteria or None))

    def get_part_definition(self, part_number: str) -> dict[str, Any] | None:
        """Look up a full Tier 3 part definition dictionary by part number or ID."""
        if self._parts_engine is None or not hasattr(self._parts_engine, "get_part"):
            return None
        result = self._parts_engine.get_part(part_number)
        return result if isinstance(result, dict) else None

    def get_system_definition(self, system_id: str) -> dict[str, Any] | None:
        """Look up a Tier 2 ``TrackSystem`` dictionary by ``system_id``."""
        if not system_id:
            return None
        for sys_def in self.get_systems():
            if isinstance(sys_def, dict) and str(sys_def.get("system_id") or "") == system_id:
                return sys_def
        return None

    # ------------------------------------------------------------------
    # State Properties
    # ------------------------------------------------------------------
    @property
    def graph(self) -> TrackCircuitGraph:
        """Return the active ``TrackCircuitGraph``."""
        return self._graph

    @property
    def track_head(self) -> TrackHead | None:
        """Return the active ``TrackHead``, or ``None`` if no open head is active."""
        return self._track_head

    @property
    def selected_piece_id(self) -> str | None:
        """Return the ``instance_id`` of the primary selected piece, or ``None``."""
        return self._selected_piece_id

    @property
    def selected_piece_ids(self) -> frozenset[str]:
        """Return the immutable set of all currently selected ``instance_id``s."""
        return frozenset(self._selected_piece_ids)

    @property
    def ghost_preview(self) -> GhostPreview | None:
        """Return the current ``GhostPreview``, or ``None``."""
        return self._ghost_preview

    @property
    def candidate_flipped(self) -> bool:
        """Return True when the hovered/next candidate piece is laterally flipped."""
        return self._candidate_flipped

    @property
    def snap_enabled(self) -> bool:
        """Return True when magnetic port snapping is enabled."""
        return self._snap_enabled

    def set_snap_enabled(self, enabled: bool) -> None:
        """Enable or disable magnetic port snapping."""
        self._snap_enabled = bool(enabled)

    @property
    def snap_threshold_mm(self) -> float:
        """Return the magnetic snap capture radius in millimeters."""
        return self._snap_threshold_mm

    @property
    def is_dirty(self) -> bool:
        """Return True when the active circuit has unsaved modifications."""
        return self._dirty

    @property
    def current_file_path(self) -> Path | None:
        """Return the file path of the currently open/saved track document."""
        return self._current_file_path

    def _set_dirty(self, dirty: bool) -> None:
        flag = bool(dirty)
        if flag != self._dirty:
            self._dirty = flag
            self.dirty_changed.emit(self._dirty)

    def _set_track_head(self, head: TrackHead | None) -> None:
        self._track_head = head
        self.track_head_changed.emit(head)

    # ------------------------------------------------------------------
    # Track Head Management
    # ------------------------------------------------------------------
    def set_track_head(self, instance_id: str, port_id: str) -> TrackHead | None:
        """Explicitly set the active Track Head to an open port on ``instance_id``."""
        piece = self._graph.get_piece(instance_id)
        if piece is None:
            return None
        part_def = self.get_part_definition(piece.part_number)
        if part_def is None:
            return None
        for open_port in self._graph.get_open_ports(instance_id, part_def):
            if open_port.port_id == port_id:
                head = TrackHead(
                    instance_id=open_port.instance_id,
                    port_id=open_port.port_id,
                    world_pos=open_port.world_pos,
                    world_normal=open_port.world_normal,
                )
                self._set_track_head(head)
                self._refresh_ghost_preview()
                return head
        return None

    def _advance_track_head_to_piece(
        self,
        piece: PlacedPiece,
        part_def: dict[str, Any],
        exclude_port_id: str | None = None,
    ) -> TrackHead | None:
        exit_port = _choose_primary_exit_port(
            piece,
            part_def,
            self._graph,
            exclude_port_id=exclude_port_id,
        )
        if exit_port is None:
            # Fall back to any remaining open port in the circuit
            remaining = self._graph.get_all_open_ports(self.get_part_definition)
            if remaining:
                first = remaining[0]
                head = TrackHead(
                    instance_id=first.instance_id,
                    port_id=first.port_id,
                    world_pos=first.world_pos,
                    world_normal=first.world_normal,
                )
                self._set_track_head(head)
                return head
            self._set_track_head(None)
            return None

        head = TrackHead(
            instance_id=exit_port.instance_id,
            port_id=exit_port.port_id,
            world_pos=exit_port.world_pos,
            world_normal=exit_port.world_normal,
        )
        self._set_track_head(head)
        return head

    def toggle_track_head(self) -> TrackHead | None:
        """Transfer the active Track Head to the opposite open port (``H`` key).

        Prefers another open port on the same piece; if the current piece has only one
        open port, cycles to the next open port in the same island or overall circuit.
        """
        all_open = self._graph.get_all_open_ports(self.get_part_definition)
        if not all_open:
            self._set_track_head(None)
            self._refresh_ghost_preview()
            return None

        if self._track_head is None:
            target = all_open[0]
        else:
            current_id = self._track_head.instance_id
            current_port = self._track_head.port_id
            same_piece_others = [
                p for p in all_open if p.instance_id == current_id and p.port_id != current_port
            ]
            if same_piece_others:
                target = same_piece_others[0]
            else:
                # Cycle across island open ports first, then all open ports
                island_ids = set(self._graph.traverse_island(current_id))
                island_open = [p for p in all_open if p.instance_id in island_ids]
                pool = island_open if len(island_open) > 1 else all_open
                current_idx = next(
                    (
                        idx
                        for idx, p in enumerate(pool)
                        if p.instance_id == current_id and p.port_id == current_port
                    ),
                    -1,
                )
                target = pool[(current_idx + 1) % len(pool)]

        head = TrackHead(
            instance_id=target.instance_id,
            port_id=target.port_id,
            world_pos=target.world_pos,
            world_normal=target.world_normal,
        )
        self._set_track_head(head)
        self._refresh_ghost_preview()
        return head

    def select_piece(
        self,
        instance_id: str | None,
        click_pos: tuple[float, float] | None = None,
    ) -> None:
        """Select a single ``instance_id`` (or clear selection) and update Track Head if open."""
        if instance_id is not None and self._graph.get_piece(instance_id) is None:
            instance_id = None

        self._selected_piece_id = instance_id
        self._selected_piece_ids = {instance_id} if instance_id is not None else set()
        self.selection_changed.emit(instance_id)

        if instance_id is not None:
            piece = self._graph.get_piece(instance_id)
            assert piece is not None
            part_def = self.get_part_definition(piece.part_number)
            open_ports = self._graph.get_open_ports(instance_id, part_def)
            if open_ports:
                if click_pos is not None:
                    cx, cy = click_pos
                    closest = min(
                        open_ports,
                        key=lambda p: math.hypot(p.world_pos[0] - cx, p.world_pos[1] - cy),
                    )
                else:
                    closest = open_ports[-1]
                self._set_track_head(
                    TrackHead(
                        instance_id=closest.instance_id,
                        port_id=closest.port_id,
                        world_pos=closest.world_pos,
                        world_normal=closest.world_normal,
                    )
                )
                self._refresh_ghost_preview()

    def select_pieces(
        self,
        instance_ids: Iterable[str],
        *,
        primary_id: str | None = None,
    ) -> list[str]:
        """Select an arbitrary set of existing track pieces."""
        valid = [iid for iid in instance_ids if self._graph.get_piece(iid) is not None]
        self._selected_piece_ids = set(valid)
        if primary_id is not None and primary_id in self._selected_piece_ids:
            self._selected_piece_id = primary_id
        elif valid:
            self._selected_piece_id = valid[0]
        else:
            self._selected_piece_id = None
        self.selection_changed.emit(self._selected_piece_id)
        return valid

    def toggle_piece_selection(self, instance_id: str) -> None:
        """Toggle membership of ``instance_id`` in the current selection set."""
        if self._graph.get_piece(instance_id) is None:
            return
        if instance_id in self._selected_piece_ids:
            self._selected_piece_ids.remove(instance_id)
            if self._selected_piece_id == instance_id:
                self._selected_piece_id = next(iter(self._selected_piece_ids), None)
        else:
            self._selected_piece_ids.add(instance_id)
            self._selected_piece_id = instance_id
        self.selection_changed.emit(self._selected_piece_id)

    def select_connected_island(self, instance_id: str) -> list[str]:
        """Traverse connected Layer 2 ports via BFS and select the entire track island."""
        island = self._graph.traverse_island(instance_id)
        return self.select_pieces(island, primary_id=instance_id)

    # ------------------------------------------------------------------
    # Placement & Snapping
    # ------------------------------------------------------------------
    def find_nearest_open_port(
        self,
        x: float,
        y: float,
        max_distance_mm: float | None = None,
    ) -> OpenPortInfo | None:
        """Return the closest open port within ``max_distance_mm`` of ``(x, y)``, or ``None``."""
        threshold = self._snap_threshold_mm if max_distance_mm is None else float(max_distance_mm)
        best: OpenPortInfo | None = None
        best_dist = threshold
        for open_port in self._graph.get_all_open_ports(self.get_part_definition):
            dist = math.hypot(open_port.world_pos[0] - x, open_port.world_pos[1] - y)
            if dist <= best_dist:
                best_dist = dist
                best = open_port
        return best

    def find_terminal_snap_for_part(
        self,
        part_number: str,
        x: float,
        y: float,
        *,
        is_flipped: bool | None = None,
        max_distance_mm: float | None = None,
        use_piece_position_distance: bool = False,
    ) -> TerminalSnapCandidate | None:
        """Solve Layer 2 discrete terminal snapping for ``part_number`` at ``(x, y)``."""
        part_def = self.get_part_definition(part_number)
        if part_def is None:
            return None
        flipped = self._candidate_flipped if is_flipped is None else bool(is_flipped)
        threshold = self._snap_threshold_mm if max_distance_mm is None else float(max_distance_mm)
        open_terminals = self._graph.get_all_open_terminals(self.get_part_definition)
        return solve_terminal_snap_for_part(
            part_def,
            (float(x), float(y)),
            open_terminals,
            is_flipped=flipped,
            snap_threshold_mm=threshold,
            use_piece_position_distance=use_piece_position_distance,
        )

    def _connect_coinciding_terminals(
        self,
        piece_a: PlacedPiece,
        part_a: dict[str, Any],
        port_a_id: str,
        piece_b: PlacedPiece,
        part_b: dict[str, Any],
        port_b_id: str,
    ) -> list[tuple[float, float]]:
        """Register all coinciding Layer 2 terminal pairs between two mated ports."""
        spec_a = get_port_spec(part_a, port_a_id)
        spec_b = get_port_spec(part_b, port_b_id)
        if spec_a is None or spec_b is None:
            self._graph.connect_ports(
                piece_a.instance_id, port_a_id, piece_b.instance_id, port_b_id
            )
            return []

        mated_points: list[tuple[float, float]] = []
        used_b: set[str] = set()
        for tid_a, _lane_a, (ax, ay) in spec_a.terminals:
            if tid_a in piece_a.connected_terminals:
                continue
            wax, way = piece_a.world_point(ax, ay)
            for tid_b, _lane_b, (bx, by) in spec_b.terminals:
                if tid_b in used_b or tid_b in piece_b.connected_terminals:
                    continue
                wbx, wby = piece_b.world_point(bx, by)
                if math.hypot(wax - wbx, way - wby) <= DEFAULT_TERMINAL_TOLERANCE_MM:
                    used_b.add(tid_b)
                    self._graph.connect_terminals(
                        piece_a.instance_id,
                        port_a_id,
                        tid_a,
                        piece_b.instance_id,
                        port_b_id,
                        tid_b,
                    )
                    mated_points.append((wax, way))
                    break

        if not mated_points:
            self._graph.connect_ports(
                piece_a.instance_id, port_a_id, piece_b.instance_id, port_b_id
            )
        return mated_points

    def _build_piece_for_head(
        self,
        part_def: dict[str, Any],
        target_pos: tuple[float, float],
        target_normal: tuple[float, float],
        is_flipped: bool,
        *,
        anchor_instance_id: str | None = None,
        anchor_port_id: str | None = None,
    ) -> tuple[tuple[float, float], float, str | None]:
        """Compute ``(position, rotation_deg, entry_port_id)`` via strict Layer 2 port mating."""
        anchor_piece = (
            self._graph.get_piece(anchor_instance_id) if anchor_instance_id is not None else None
        )
        anchor_part_def = (
            self.get_part_definition(anchor_piece.part_number) if anchor_piece is not None else None
        )
        mating = compute_strict_port_mating(
            candidate_part_def=part_def,
            anchor_world_pos=target_pos,
            anchor_world_normal=target_normal,
            is_flipped=is_flipped,
            anchor_piece=anchor_piece,
            anchor_part_def=anchor_part_def,
            anchor_port_id=anchor_port_id,
        )
        if mating is None:
            return (target_pos, 0.0, None)
        return (mating.position, mating.rotation_deg, mating.candidate_port_id)

    def place_at_track_head(
        self,
        part_number: str,
        *,
        is_flipped: bool | None = None,
    ) -> PlacedPiece | None:
        """Append ``part_number`` at the active Track Head, or at ``(0, 0)`` fallback."""
        part_def = self.get_part_definition(part_number)
        if part_def is None:
            _logger.warning("Cannot place unknown part %r.", part_number)
            return None

        flipped = self._candidate_flipped if is_flipped is None else bool(is_flipped)
        canonical_part_num = str(part_def.get("part_number") or part_number)
        system_id = str(part_def.get("system_id") or "")
        brand_id = str(part_def.get("brand_id") or "")

        active_head = self._track_head
        if active_head is not None and self._graph.get_piece(active_head.instance_id) is not None:
            pos, rot_deg, entry_port_id = self._build_piece_for_head(
                part_def,
                active_head.world_pos,
                active_head.world_normal,
                flipped,
                anchor_instance_id=active_head.instance_id,
                anchor_port_id=active_head.port_id,
            )
            piece = PlacedPiece(
                instance_id=self._graph.next_instance_id(),
                part_number=canonical_part_num,
                system_id=system_id,
                brand_id=brand_id,
                position=pos,
                rotation_deg=rot_deg,
                is_flipped=flipped,
            )
            self._graph.add_piece(piece)
            if entry_port_id is not None:
                anchor_piece = self._graph.get_piece(active_head.instance_id)
                anchor_def = (
                    self.get_part_definition(anchor_piece.part_number)
                    if anchor_piece is not None
                    else None
                )
                if anchor_piece is not None and anchor_def is not None:
                    self._connect_coinciding_terminals(
                        anchor_piece,
                        anchor_def,
                        active_head.port_id,
                        piece,
                        part_def,
                        entry_port_id,
                    )
                else:
                    self._graph.connect_ports(
                        active_head.instance_id,
                        active_head.port_id,
                        piece.instance_id,
                        entry_port_id,
                    )
            self.reconcile_topology()
            self._advance_track_head_to_piece(piece, part_def, exclude_port_id=entry_port_id)
        else:
            # Canvas center fallback (0, 0) as root of a new track island
            piece = PlacedPiece(
                instance_id=self._graph.next_instance_id(),
                part_number=canonical_part_num,
                system_id=system_id,
                brand_id=brand_id,
                position=(0.0, 0.0),
                rotation_deg=0.0,
                is_flipped=flipped,
            )
            self._graph.add_piece(piece)
            self.reconcile_topology()
            self._advance_track_head_to_piece(piece, part_def)

        self._selected_piece_id = piece.instance_id
        self._selected_piece_ids = {piece.instance_id}
        self._set_dirty(True)
        self.selection_changed.emit(piece.instance_id)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return piece

    def place_at_position(
        self,
        part_number: str,
        x: float,
        y: float,
        *,
        is_flipped: bool | None = None,
        snap: bool | None = None,
    ) -> PlacedPiece | None:
        """Instantiate ``part_number`` at ``(x, y)`` with optional magnetic port snapping."""
        part_def = self.get_part_definition(part_number)
        if part_def is None:
            _logger.warning("Cannot drop unknown part %r.", part_number)
            return None

        flipped = self._candidate_flipped if is_flipped is None else bool(is_flipped)
        use_snap = self._snap_enabled if snap is None else bool(snap)
        canonical_part_num = str(part_def.get("part_number") or part_number)
        system_id = str(part_def.get("system_id") or "")
        brand_id = str(part_def.get("brand_id") or "")

        snap_cand = (
            self.find_terminal_snap_for_part(part_number, x, y, is_flipped=flipped)
            if use_snap
            else None
        )
        if snap_cand is not None:
            piece = PlacedPiece(
                instance_id=self._graph.next_instance_id(),
                part_number=canonical_part_num,
                system_id=system_id,
                brand_id=brand_id,
                position=snap_cand.position,
                rotation_deg=snap_cand.rotation_deg,
                is_flipped=flipped,
            )
            self._graph.add_piece(piece)
            for mate in snap_cand.all_mated_terminals:
                self._graph.connect_terminals(
                    piece.instance_id,
                    mate.candidate_port_id,
                    mate.candidate_terminal_id,
                    mate.target_instance_id,
                    mate.target_port_id,
                    mate.target_terminal_id,
                )
            self.reconcile_topology()
            self._advance_track_head_to_piece(
                piece,
                part_def,
                exclude_port_id=snap_cand.candidate_port_id,
            )
        else:
            piece = PlacedPiece(
                instance_id=self._graph.next_instance_id(),
                part_number=canonical_part_num,
                system_id=system_id,
                brand_id=brand_id,
                position=(float(x), float(y)),
                rotation_deg=0.0,
                is_flipped=flipped,
            )
            self._graph.add_piece(piece)
            self.reconcile_topology()
            self._advance_track_head_to_piece(piece, part_def)

        self._selected_piece_id = piece.instance_id
        self._selected_piece_ids = {piece.instance_id}
        self._set_dirty(True)
        self.selection_changed.emit(piece.instance_id)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return piece

    # ------------------------------------------------------------------
    # Group Translation, Snapping & Rotation
    # ------------------------------------------------------------------
    def _refresh_track_head_pose(self) -> None:
        """Recompute world pose of the active Track Head after moving or rotating its piece."""
        if self._track_head is None:
            return
        piece = self._graph.get_piece(self._track_head.instance_id)
        if piece is None:
            self._set_track_head(None)
            return
        part_def = self.get_part_definition(piece.part_number)
        open_ports = self._graph.get_open_ports(piece.instance_id, part_def)
        for port in open_ports:
            if port.port_id == self._track_head.port_id:
                self._set_track_head(
                    TrackHead(
                        instance_id=port.instance_id,
                        port_id=port.port_id,
                        world_pos=port.world_pos,
                        world_normal=port.world_normal,
                    )
                )
                return
        remaining = self._graph.get_all_open_ports(self.get_part_definition)
        if remaining:
            last = remaining[-1]
            self._set_track_head(
                TrackHead(
                    instance_id=last.instance_id,
                    port_id=last.port_id,
                    world_pos=last.world_pos,
                    world_normal=last.world_normal,
                )
            )
        else:
            self._set_track_head(None)

    def _detach_external_connections(self, group_ids: set[str]) -> None:
        """Unlink any port or terminal connections crossing between ``group_ids`` and outside."""
        for iid in list(group_ids):
            piece = self._graph.get_piece(iid)
            if piece is None:
                continue
            for term_id, (other_id, _other_port, _other_term) in list(
                piece.connected_terminals.items()
            ):
                if other_id not in group_ids:
                    self._graph.disconnect_terminal(iid, term_id)
            for port_id, (other_id, _other_port) in list(piece.connected_ports.items()):
                if other_id not in group_ids:
                    self._graph.disconnect_port(iid, port_id)

    def find_snap_for_group(
        self,
        instance_ids: Iterable[str],
        dx: float = 0.0,
        dy: float = 0.0,
        max_distance_mm: float | None = None,
    ) -> TerminalSnapCandidate | None:
        """Find a Layer 2 discrete terminal snap for ``instance_ids`` offset by ``(dx, dy)``."""
        if not self._snap_enabled:
            return None
        group = {iid for iid in instance_ids if self._graph.get_piece(iid) is not None}
        if not group:
            return None

        threshold = self._snap_threshold_mm if max_distance_mm is None else float(max_distance_mm)
        moving_pieces: list[tuple[PlacedPiece, dict[str, Any]]] = []
        moving_terminals: list[OpenTerminalInfo] = []
        stationary_terminals: list[OpenTerminalInfo] = []

        for iid, piece in self._graph.pieces.items():
            part_def = self.get_part_definition(piece.part_number)
            if part_def is None:
                continue
            if iid in group:
                moving_pieces.append((piece, part_def))

            raw_ports = part_def.get("ports", [])
            if not isinstance(raw_ports, list):
                continue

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
                wnx, wny = piece.world_normal(ndx, ndy)

                raw_terms = port.get("terminals", [])
                if not isinstance(raw_terms, list) or not raw_terms:
                    continue

                port_term_ids = [
                    str(t.get("terminal_id", f"{port_id}_L{idx}"))
                    for idx, t in enumerate(raw_terms)
                    if isinstance(t, dict)
                ]
                has_term_records = any(tid in piece.connected_terminals for tid in port_term_ids)
                port_conn = piece.connected_ports.get(port_id)

                for idx, term in enumerate(raw_terms):
                    if not isinstance(term, dict):
                        continue
                    tid = str(term.get("terminal_id", f"{port_id}_L{idx}"))
                    lane_idx = int(term.get("lane_index", idx))
                    term_conn = piece.connected_terminals.get(tid)

                    if iid in group:
                        # Connected internally to another piece in the same dragged group
                        if term_conn is not None and term_conn[0] in group:
                            continue
                        if not has_term_records and port_conn is not None and port_conn[0] in group:
                            continue
                    else:
                        # Stationary terminal connected to another stationary piece is unavailable
                        if term_conn is not None and term_conn[0] not in group:
                            continue
                        if (
                            not has_term_records
                            and port_conn is not None
                            and port_conn[0] not in group
                        ):
                            continue

                    tpos = term.get("position", {})
                    tx = float(tpos.get("x", lx)) if isinstance(tpos, dict) else lx
                    ty = float(tpos.get("y", ly)) if isinstance(tpos, dict) else ly
                    wx, wy = piece.world_point(tx, ty)

                    if iid in group:
                        moving_terminals.append(
                            OpenTerminalInfo(
                                instance_id=iid,
                                port_id=port_id,
                                terminal_id=tid,
                                lane_index=lane_idx,
                                world_pos=(wx + dx, wy + dy),
                                world_normal=(wnx, wny),
                            )
                        )
                    else:
                        stationary_terminals.append(
                            OpenTerminalInfo(
                                instance_id=iid,
                                port_id=port_id,
                                terminal_id=tid,
                                lane_index=lane_idx,
                                world_pos=(wx, wy),
                                world_normal=(wnx, wny),
                            )
                        )

        return solve_terminal_snap_for_group(
            moving_pieces,
            moving_terminals,
            stationary_terminals,
            dx=dx,
            dy=dy,
            snap_threshold_mm=threshold,
        )

    def move_pieces(
        self,
        instance_ids: Iterable[str],
        dx: float,
        dy: float,
        *,
        snap_match: TerminalSnapCandidate | None = None,
    ) -> bool:
        """Translate ``instance_ids`` by ``(dx, dy)`` and apply optional Layer 2 terminal snap."""
        group = {iid for iid in instance_ids if self._graph.get_piece(iid) is not None}
        if not group:
            return False

        total_dx = float(dx)
        total_dy = float(dy)
        if snap_match is not None:
            total_dx += snap_match.delta[0]
            total_dy += snap_match.delta[1]

        if abs(total_dx) < 1e-9 and abs(total_dy) < 1e-9 and snap_match is None:
            return False

        self._detach_external_connections(group)
        if snap_match is not None and len(group) == 1:
            sole_id = next(iter(group))
            piece = self._graph.get_piece(sole_id)
            if piece is not None:
                piece.position = snap_match.position
                piece.rotation_deg = snap_match.rotation_deg
        else:
            for iid in group:
                piece = self._graph.get_piece(iid)
                if piece is not None:
                    piece.position = (piece.position[0] + total_dx, piece.position[1] + total_dy)

        if snap_match is not None:
            if snap_match.all_mated_terminals:
                for mate in snap_match.all_mated_terminals:
                    cand_iid = mate.candidate_instance_id or snap_match.moving_instance_id
                    if cand_iid:
                        self._graph.connect_terminals(
                            cand_iid,
                            mate.candidate_port_id,
                            mate.candidate_terminal_id,
                            mate.target_instance_id,
                            mate.target_port_id,
                            mate.target_terminal_id,
                        )
            elif snap_match.moving_instance_id and snap_match.target_port is not None:
                self._graph.connect_ports(
                    snap_match.moving_instance_id,
                    snap_match.candidate_port_id,
                    snap_match.target_port.instance_id,
                    snap_match.target_port.port_id,
                )

        self.reconcile_topology()
        self._refresh_track_head_pose()
        self._set_dirty(True)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return True

    def compute_group_center(self, instance_ids: Iterable[str]) -> tuple[float, float] | None:
        """Compute the geometric bounding-box center of ``instance_ids`` in world mm."""
        xs: list[float] = []
        ys: list[float] = []
        for iid in instance_ids:
            piece = self._graph.get_piece(iid)
            if piece is None:
                continue
            part_def = self.get_part_definition(piece.part_number)
            surface = part_def.get("surface", {}) if isinstance(part_def, dict) else {}
            poly = surface.get("boundary_polygon", []) if isinstance(surface, dict) else []
            if isinstance(poly, list) and poly:
                for pt in poly:
                    if isinstance(pt, dict) and "x" in pt and "y" in pt:
                        wx, wy = piece.world_point(float(pt["x"]), float(pt["y"]))
                        xs.append(wx)
                        ys.append(wy)
            else:
                xs.append(piece.position[0])
                ys.append(piece.position[1])
        if not xs:
            return None
        return ((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5)

    def rotate_pieces(
        self,
        instance_ids: Iterable[str],
        delta_deg: float,
        center: tuple[float, float] | None = None,
    ) -> bool:
        """Rotate all pieces in ``instance_ids`` by ``delta_deg`` around ``center``."""
        group = {iid for iid in instance_ids if self._graph.get_piece(iid) is not None}
        if not group:
            return False
        angle = float(delta_deg)
        if abs(angle) < 1e-9:
            return False

        pivot = center if center is not None else self.compute_group_center(group)
        if pivot is None:
            return False
        cx, cy = pivot
        rad = math.radians(angle)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)

        self._detach_external_connections(group)
        for iid in group:
            piece = self._graph.get_piece(iid)
            if piece is None:
                continue
            ox = piece.position[0] - cx
            oy = piece.position[1] - cy
            nx = cx + ox * cos_a - oy * sin_a
            ny = cy + ox * sin_a + oy * cos_a
            piece.position = (nx, ny)
            piece.rotation_deg = (piece.rotation_deg + angle) % 360.0

        self.reconcile_topology()
        self._refresh_track_head_pose()
        self._set_dirty(True)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return True

    def change_pieces_layer(
        self,
        instance_ids: Iterable[str],
        action: str,
    ) -> bool:
        """Adjust ``z_index`` elevation of ``instance_ids`` (top, up, down, or bottom)."""
        group = {iid for iid in instance_ids if self._graph.get_piece(iid) is not None}
        if not group:
            return False

        normalized = action.strip().lower()
        if normalized not in {"top", "up", "down", "bottom"}:
            return False

        others = [p.z_index for iid, p in self._graph.pieces.items() if iid not in group]
        selected_pieces = [self._graph.pieces[iid] for iid in group]

        if normalized == "top":
            target_z = (
                (max(others) + 1) if others else (max(p.z_index for p in selected_pieces) + 1)
            )
            for piece in selected_pieces:
                piece.z_index = target_z
        elif normalized == "bottom":
            target_z = (
                (min(others) - 1) if others else (min(p.z_index for p in selected_pieces) - 1)
            )
            for piece in selected_pieces:
                piece.z_index = target_z
        elif normalized == "up":
            for piece in selected_pieces:
                piece.z_index += 1
        else:
            for piece in selected_pieces:
                piece.z_index -= 1

        self._set_dirty(True)
        self.circuit_changed.emit()
        return True

    def reconcile_topology(
        self,
        tolerance_mm: float = DEFAULT_RECONCILE_TOLERANCE_MM,
        angle_tolerance_deg: float = DEFAULT_RECONCILE_ANGLE_TOLERANCE_DEG,
    ) -> int:
        """Run a global topological reconciliation pass over all open ports."""
        self._graph.part_lookup = self.get_part_definition
        return reconcile_topology(
            self._graph,
            tolerance_mm=tolerance_mm,
            angle_tolerance_deg=angle_tolerance_deg,
            part_lookup=self.get_part_definition,
        )

    @property
    def health_analyzer(self) -> CircuitHealthAnalyzer:
        """Return the ``CircuitHealthAnalyzer`` used for loop closure evaluation."""
        return self._health_analyzer

    def reload_tolerance_settings(self) -> dict[str, Any]:
        """Reload circuit closure tolerances from ``ConfigManager`` and notify listeners."""
        settings = self._health_analyzer.reload_tolerances()
        self.circuit_changed.emit()
        return settings

    def evaluate_flow_direction(self) -> FlowDirectionState:
        """Compute flow direction state and auto-sync graph direction when locked cleanly."""
        self._graph.part_lookup = self.get_part_definition
        state = evaluate_flow_direction(self._graph, self.get_part_definition)
        if (
            state.is_locked
            and not state.has_conflict
            and self._graph.flow_direction != state.direction
        ):
            self._graph.flow_direction = state.direction
        return state

    @property
    def flow_direction(self) -> str:
        """Return the active resolved track flow direction (``'forward'`` or ``'reverse'``)."""
        return self.evaluate_flow_direction().direction

    def set_flow_direction(self, direction: str) -> bool:
        """Set the layout flow direction when not locked by directional parts."""
        state = self.evaluate_flow_direction()
        if state.is_locked:
            return False
        normalized = normalize_flow_direction(direction)
        if self._graph.flow_direction == normalized:
            return True
        self._graph.flow_direction = normalized
        self.circuit_changed.emit()
        return True

    def swap_flow_direction(self) -> bool:
        """Toggle between ``'forward'`` and ``'reverse'`` when not locked by directional parts."""
        state = self.evaluate_flow_direction()
        if state.is_locked:
            return False
        next_dir = "reverse" if state.direction == "forward" else "forward"
        self._graph.flow_direction = next_dir
        self.circuit_changed.emit()
        return True

    def evaluate_track_mode(self) -> TrackModeState:
        """Compute track electrical mode state and auto-sync when locked cleanly."""
        self._graph.part_lookup = self.get_part_definition
        state = evaluate_track_mode(
            self._graph,
            self.get_part_definition,
            self.get_system_definition,
        )
        if state.is_locked and not state.has_conflict and self._graph.track_mode != state.mode:
            self._graph.track_mode = normalize_track_mode(state.mode)
        return state

    @property
    def track_mode(self) -> str:
        """Return the active resolved track mode (``'analog'`` or ``'digital'``)."""
        return self.evaluate_track_mode().mode

    def set_track_mode(self, mode: str) -> bool:
        """Set the layout track mode when not locked by mode-restricted parts."""
        state = self.evaluate_track_mode()
        if state.is_locked:
            return False
        normalized = normalize_track_mode(mode)
        if self._graph.track_mode == normalized:
            return True
        self._graph.track_mode = normalized
        self.circuit_changed.emit()
        return True

    def evaluate_circuit_health(self) -> CircuitHealthReport:
        """Evaluate circuit closure, slop-tolerance bridging, and lane continuity."""
        self._graph.part_lookup = self.get_part_definition
        self.evaluate_flow_direction()
        self.evaluate_track_mode()
        return self._health_analyzer.evaluate(
            self._graph,
            part_lookup=self.get_part_definition,
            system_lookup=self.get_system_definition,
        )

    def evaluate_power_distribution(self) -> PowerSimulationResult:
        """Simulate cumulative rail and joint voltage drop across placed track pieces."""
        self._graph.part_lookup = self.get_part_definition
        return simulate_power_distribution(
            self._graph,
            part_lookup=self.get_part_definition,
            system_lookup=self.get_system_definition,
        )

    def compute_circuit_metrics(self) -> dict[str, Any]:
        """Compute circuit health, lane lengths, footprint, and live BOM for the current graph."""
        report = self.evaluate_circuit_health()
        pieces = self._graph.all_pieces()
        piece_count = report.piece_count

        xs: list[float] = []
        ys: list[float] = []
        bom_counts: dict[str, int] = {}
        bom_names: dict[str, str] = {}

        for piece in pieces:
            sku = piece.part_number
            bom_counts[sku] = bom_counts.get(sku, 0) + 1
            part_def = self.get_part_definition(sku)
            if part_def is not None:
                bom_names[sku] = str(part_def.get("name") or sku)
                surface = part_def.get("surface", {})
                poly = surface.get("boundary_polygon", []) if isinstance(surface, dict) else []
                if isinstance(poly, list) and poly:
                    for pt in poly:
                        if isinstance(pt, dict) and "x" in pt and "y" in pt:
                            wx, wy = piece.world_point(float(pt["x"]), float(pt["y"]))
                            xs.append(wx)
                            ys.append(wy)
                else:
                    xs.append(piece.position[0])
                    ys.append(piece.position[1])
            else:
                bom_names.setdefault(sku, sku)
                xs.append(piece.position[0])
                ys.append(piece.position[1])

        if xs and ys:
            width_m = (max(xs) - min(xs)) / 1000.0
            height_m = (max(ys) - min(ys)) / 1000.0
            area_m2 = width_m * height_m
        else:
            width_m = 0.0
            height_m = 0.0
            area_m2 = 0.0

        bom = [
            {"sku": sku, "name": bom_names.get(sku, sku), "qty": bom_counts[sku]}
            for sku in sorted(bom_counts)
        ]

        return {
            "piece_count": piece_count,
            "open_port_count": report.open_port_count,
            "is_closed": report.is_closed,
            "is_slop_closed": report.is_slop_closed,
            "has_powerbase": report.has_powerbase,
            "electrically_continuous": report.electrically_continuous,
            "health_state": report.state.value,
            "health_status": report.status,
            "health_status_chip": report.status_chip,
            "health_subtitle": report.subtitle,
            "gap_mm": report.gap_mm,
            "max_allowed_gap_mm": report.max_allowed_gap_mm,
            "angle_deflection_deg": report.angle_deflection_deg,
            "max_allowed_deflection_deg": report.max_allowed_deflection_deg,
            "gap_midpoint": report.gap_midpoint,
            "has_open_gap": bool(not report.is_closed and report.gap_midpoint is not None),
            "lane_lengths_m": report.lane_lengths_m,
            "footprint_width_m": width_m,
            "footprint_height_m": height_m,
            "footprint_area_m2": area_m2,
            "bom": bom,
            "flow_direction": report.flow_state.direction,
            "flow_locked": report.flow_state.is_locked,
            "flow_has_conflict": report.flow_state.has_conflict,
            "flow_source": report.flow_state.source,
            "flow_conflicting_ids": sorted(report.flow_state.conflicting_instance_ids),
            "track_mode": report.mode_state.mode,
            "track_mode_locked": report.mode_state.is_locked,
            "track_mode_lock_reason": report.mode_state.lock_reason,
            "track_mode_has_conflict": report.mode_state.has_conflict,
            "track_mode_conflicting_ids": sorted(report.mode_state.conflicting_instance_ids),
        }

    def capture_snapshot(self) -> dict[str, Any]:
        """Capture a deep snapshot of circuit graph, selection, and Track Head for undo/redo."""
        head_data: dict[str, Any] | None = None
        if self._track_head is not None:
            head_data = {
                "instance_id": self._track_head.instance_id,
                "port_id": self._track_head.port_id,
                "world_pos": list(self._track_head.world_pos),
                "world_normal": list(self._track_head.world_normal),
            }
        return {
            "graph": copy.deepcopy(self._graph.to_dict()),
            "selected_piece_id": self._selected_piece_id,
            "selected_piece_ids": sorted(self._selected_piece_ids),
            "track_head": head_data,
        }

    def restore_snapshot(self, snapshot: dict[str, Any]) -> None:
        """Restore circuit graph, selection, and Track Head from an undo/redo snapshot."""
        self._graph = TrackCircuitGraph.from_dict(copy.deepcopy(snapshot["graph"]))
        self._graph.part_lookup = self.get_part_definition
        self.reconcile_topology()
        raw_sel = snapshot.get("selected_piece_ids", [])
        self._selected_piece_ids = {
            str(iid) for iid in raw_sel if self._graph.get_piece(str(iid)) is not None
        }
        primary = snapshot.get("selected_piece_id")
        if primary is not None and self._graph.get_piece(str(primary)) is not None:
            self._selected_piece_id = str(primary)
            self._selected_piece_ids.add(self._selected_piece_id)
        else:
            self._selected_piece_id = next(iter(self._selected_piece_ids), None)

        raw_head = snapshot.get("track_head")
        if isinstance(raw_head, dict) and self._graph.get_piece(str(raw_head["instance_id"])):
            self._set_track_head(
                TrackHead(
                    instance_id=str(raw_head["instance_id"]),
                    port_id=str(raw_head["port_id"]),
                    world_pos=(float(raw_head["world_pos"][0]), float(raw_head["world_pos"][1])),
                    world_normal=(
                        float(raw_head["world_normal"][0]),
                        float(raw_head["world_normal"][1]),
                    ),
                )
            )
        else:
            self._set_track_head(None)

        self._set_dirty(True)
        self.selection_changed.emit(self._selected_piece_id)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()

    # ------------------------------------------------------------------
    # Ghost Preview & Flipping (F)
    # ------------------------------------------------------------------
    def _refresh_ghost_preview(self) -> None:
        if self._candidate_part_number is None:
            if self._ghost_preview is not None:
                self._ghost_preview = None
                self.ghost_preview_changed.emit(None)
            return

        part_def = self.get_part_definition(self._candidate_part_number)
        if part_def is None:
            self._ghost_preview = None
            self.ghost_preview_changed.emit(None)
            return

        active_head = self._track_head
        snap_points: tuple[tuple[float, float], ...] = ()
        if active_head is not None and self._graph.get_piece(active_head.instance_id) is not None:
            pos, rot_deg, entry_port_id = self._build_piece_for_head(
                part_def,
                active_head.world_pos,
                active_head.world_normal,
                self._candidate_flipped,
                anchor_instance_id=active_head.instance_id,
                anchor_port_id=active_head.port_id,
            )
            snapped = OpenPortInfo(
                instance_id=active_head.instance_id,
                port_id=active_head.port_id,
                world_pos=active_head.world_pos,
                world_normal=active_head.world_normal,
            )
            if entry_port_id is not None:
                anchor_piece = self._graph.get_piece(active_head.instance_id)
                anchor_def = (
                    self.get_part_definition(anchor_piece.part_number)
                    if anchor_piece is not None
                    else None
                )
                if anchor_piece is not None and anchor_def is not None:
                    spec_a = get_port_spec(anchor_def, active_head.port_id)
                    spec_b = get_port_spec(part_def, entry_port_id)
                    if spec_a is not None and spec_b is not None:
                        temp_b = PlacedPiece(
                            part_number=str(part_def.get("part_number") or ""),
                            position=pos,
                            rotation_deg=rot_deg,
                            is_flipped=self._candidate_flipped,
                        )
                        pts: list[tuple[float, float]] = []
                        for _tid_a, _la, (ax, ay) in spec_a.terminals:
                            wax, way = anchor_piece.world_point(ax, ay)
                            for _tid_b, _lb, (bx, by) in spec_b.terminals:
                                wbx, wby = temp_b.world_point(bx, by)
                                if (
                                    math.hypot(wax - wbx, way - wby)
                                    <= DEFAULT_TERMINAL_TOLERANCE_MM
                                ):
                                    pts.append((wax, way))
                                    break
                        # Also detect secondary port mates across opposite end(s)
                        all_open_terms = self._graph.get_all_open_terminals(
                            self.get_part_definition
                        )
                        grouped_targets = _group_open_terminals_by_port(all_open_terms)
                        sec_mates = _find_secondary_mates_for_part(
                            extract_port_specs(part_def),
                            entry_port_id,
                            "",
                            pos,
                            rot_deg,
                            self._candidate_flipped,
                            grouped_targets,
                            (active_head.instance_id, active_head.port_id),
                            tolerance_mm=DEFAULT_TERMINAL_TOLERANCE_MM,
                        )
                        pts.extend(m.world_pos for m in sec_mates)
                        snap_points = tuple(pts)
        else:
            pos = (0.0, 0.0)
            rot_deg = 0.0
            snapped = None

        self._ghost_preview = GhostPreview(
            part_number=str(part_def.get("part_number") or self._candidate_part_number),
            part_def=part_def,
            position=pos,
            rotation_deg=rot_deg,
            is_flipped=self._candidate_flipped,
            snapped_port=snapped,
            snap_candidate=None,
            snap_points=snap_points,
        )
        self.ghost_preview_changed.emit(self._ghost_preview)

    def set_ghost_candidate(self, part_number: str | None) -> GhostPreview | None:
        """Activate or clear the hover ghost preview for ``part_number``."""
        self._candidate_part_number = part_number
        self._refresh_ghost_preview()
        return self._ghost_preview

    def clear_ghost_candidate(self) -> None:
        """Dismiss any active ghost preview."""
        self.set_ghost_candidate(None)

    def set_drag_ghost(self, part_number: str, x: float, y: float) -> GhostPreview | None:
        """Compute a live drag-and-drop ghost preview at cursor ``(x, y)``."""
        part_def = self.get_part_definition(part_number)
        if part_def is None:
            return None
        snap_cand = (
            self.find_terminal_snap_for_part(
                part_number,
                x,
                y,
                is_flipped=self._candidate_flipped,
            )
            if self._snap_enabled
            else None
        )
        if snap_cand is not None:
            pos = snap_cand.position
            rot_deg = snap_cand.rotation_deg
            snap_port = snap_cand.target_port
            snap_points = snap_cand.snap_points
        else:
            pos = (float(x), float(y))
            rot_deg = 0.0
            snap_port = None
            snap_points = ()

        self._ghost_preview = GhostPreview(
            part_number=str(part_def.get("part_number") or part_number),
            part_def=part_def,
            position=pos,
            rotation_deg=rot_deg,
            is_flipped=self._candidate_flipped,
            snapped_port=snap_port,
            snap_candidate=snap_cand,
            snap_points=snap_points,
        )
        self.ghost_preview_changed.emit(self._ghost_preview)
        return self._ghost_preview

    def flip_active(self) -> bool:
        """Flip the hovered candidate piece or currently selected placed piece (``F`` key).

        - If a palette ghost candidate is active, toggles ``candidate_flipped`` in real time.
        - Otherwise, if a placed piece is selected, laterally inverts it around its connected
          entry anchor (preserving the mated joint) or its entry port if standalone.
        """
        if self._candidate_part_number is not None:
            self._candidate_flipped = not self._candidate_flipped
            self._refresh_ghost_preview()
            return True

        if self._selected_piece_id is None:
            self._candidate_flipped = not self._candidate_flipped
            return False

        return self.flip_placed_piece(self._selected_piece_id)

    def flip_placed_piece(self, instance_id: str) -> bool:
        """Invert ``instance_id`` laterally around its connected anchor (or entry port)."""
        piece = self._graph.get_piece(instance_id)
        if piece is None:
            return False
        part_def = self.get_part_definition(piece.part_number)
        if part_def is None:
            return False

        # Determine anchor port: prefer a connected port, otherwise entry port
        anchor_port_id: str | None = None
        if piece.connected_ports:
            anchor_port_id = next(iter(piece.connected_ports.keys()))
        else:
            entry = _extract_port_local_pose(part_def)
            if entry is not None:
                anchor_port_id = entry[0]

        if anchor_port_id is not None:
            pose = _extract_port_local_pose(part_def, anchor_port_id)
            if pose is not None:
                _pid, local_pos, local_normal = pose
                world_pos = piece.world_point(local_pos[0], local_pos[1])
                world_normal = piece.world_normal(local_normal[0], local_normal[1])
                # We want the flipped piece's anchor port to keep the EXACT same
                # world_pos and world_normal, which is equivalent to mating against
                # -world_normal!
                new_flipped = not piece.is_flipped
                new_pos, new_rot = compute_mated_transform(
                    local_port_pos=local_pos,
                    local_port_normal=local_normal,
                    target_world_pos=world_pos,
                    target_world_normal=(-world_normal[0], -world_normal[1]),
                    is_flipped=new_flipped,
                )
                piece.is_flipped = new_flipped
                piece.position = new_pos
                piece.rotation_deg = new_rot
            else:
                piece.is_flipped = not piece.is_flipped
        else:
            piece.is_flipped = not piece.is_flipped

        # Reconcile topology and refresh track head if it was on this piece
        self.reconcile_topology()
        if self._track_head is not None and self._track_head.instance_id == instance_id:
            self.set_track_head(instance_id, self._track_head.port_id)

        self._set_dirty(True)
        self.circuit_changed.emit()
        return True

    # ------------------------------------------------------------------
    # Deletion & Document Persistence
    # ------------------------------------------------------------------
    def remove_piece(self, instance_id: str) -> bool:
        """Delete ``instance_id`` from the circuit and update selection & Track Head."""
        removed = self._graph.remove_piece(instance_id)
        if removed is None:
            return False

        self._selected_piece_ids.discard(instance_id)
        if self._selected_piece_id == instance_id:
            self._selected_piece_id = next(iter(self._selected_piece_ids), None)
            self.selection_changed.emit(self._selected_piece_id)

        if self._track_head is not None and self._track_head.instance_id == instance_id:
            remaining_open = self._graph.get_all_open_ports(self.get_part_definition)
            if remaining_open:
                last = remaining_open[-1]
                self._set_track_head(
                    TrackHead(
                        instance_id=last.instance_id,
                        port_id=last.port_id,
                        world_pos=last.world_pos,
                        world_normal=last.world_normal,
                    )
                )
            else:
                self._set_track_head(None)

        self._set_dirty(True)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return True

    def delete_selected(self) -> bool:
        """Delete all currently selected pieces, if any."""
        targets = list(self._selected_piece_ids)
        if not targets and self._selected_piece_id is not None:
            targets = [self._selected_piece_id]
        if not targets:
            return False
        removed_any = False
        for iid in targets:
            if self._graph.remove_piece(iid) is not None:
                removed_any = True
        if not removed_any:
            return False
        self._selected_piece_ids.clear()
        self._selected_piece_id = None
        if (
            self._track_head is not None
            and self._graph.get_piece(self._track_head.instance_id) is None
        ):
            remaining_open = self._graph.get_all_open_ports(self.get_part_definition)
            if remaining_open:
                last = remaining_open[-1]
                self._set_track_head(
                    TrackHead(
                        instance_id=last.instance_id,
                        port_id=last.port_id,
                        world_pos=last.world_pos,
                        world_normal=last.world_normal,
                    )
                )
            else:
                self._set_track_head(None)
        self._set_dirty(True)
        self.selection_changed.emit(None)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return True

    # ------------------------------------------------------------------
    # Clipboard Serialization & Paste with Magnetic Snapping
    # ------------------------------------------------------------------
    def serialize_pieces_for_clipboard(
        self,
        instance_ids: Iterable[str] | None = None,
    ) -> dict[str, Any] | None:
        """Serialize selected (or specified) pieces and internal connections for clipboard copy."""
        target_ids = (
            list(instance_ids) if instance_ids is not None else sorted(self._selected_piece_ids)
        )
        pieces: list[PlacedPiece] = []
        seen: set[str] = set()
        for iid in target_ids:
            if iid in seen:
                continue
            piece = self._graph.get_piece(iid)
            if piece is not None:
                seen.add(iid)
                pieces.append(piece)

        if not pieces:
            return None

        cx = sum(p.position[0] for p in pieces) / len(pieces)
        cy = sum(p.position[1] for p in pieces) / len(pieces)

        serialized_pieces = [
            {
                "source_id": p.instance_id,
                "part_number": p.part_number,
                "system_id": p.system_id,
                "brand_id": p.brand_id,
                "offset": [p.position[0] - cx, p.position[1] - cy],
                "rotation_deg": p.rotation_deg,
                "is_flipped": p.is_flipped,
                "z_index": p.z_index,
            }
            for p in pieces
        ]

        port_conns: list[list[str]] = []
        seen_port_pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()
        term_conns: list[list[str]] = []
        seen_term_pairs: set[tuple[tuple[str, str, str], tuple[str, str, str]]] = set()

        for piece in pieces:
            for port_a, (other_id, port_b) in piece.connected_ports.items():
                if other_id not in seen:
                    continue
                a_key = (piece.instance_id, port_a)
                b_key = (other_id, port_b)
                pair_key = (a_key, b_key) if a_key <= b_key else (b_key, a_key)
                if pair_key not in seen_port_pairs:
                    seen_port_pairs.add(pair_key)
                    port_conns.append([piece.instance_id, port_a, other_id, port_b])

            for term_a, (other_id, port_b, term_b) in piece.connected_terminals.items():
                if other_id not in seen:
                    continue
                other = self._graph.get_piece(other_id)
                if other is None:
                    continue
                recip = other.connected_terminals.get(term_b)
                port_a = recip[1] if recip is not None else ""
                a_tkey = (piece.instance_id, port_a, term_a)
                b_tkey = (other_id, port_b, term_b)
                tpair_key = (a_tkey, b_tkey) if a_tkey <= b_tkey else (b_tkey, a_tkey)
                if tpair_key not in seen_term_pairs:
                    seen_term_pairs.add(tpair_key)
                    term_conns.append([piece.instance_id, port_a, term_a, other_id, port_b, term_b])

        return {
            "version": 1,
            "centroid": [cx, cy],
            "pieces": serialized_pieces,
            "port_connections": port_conns,
            "terminal_connections": term_conns,
        }

    def paste_pieces(
        self,
        payload: dict[str, Any],
        anchor_pos: tuple[float, float],
        *,
        snap: bool | None = None,
    ) -> list[PlacedPiece]:
        """Instantiate clipboard ``payload`` at ``anchor_pos``, snapping to open ports if near."""
        raw_pieces = payload.get("pieces", [])
        if not isinstance(raw_pieces, list) or not raw_pieces:
            return []

        ax, ay = float(anchor_pos[0]), float(anchor_pos[1])
        use_snap = self._snap_enabled if snap is None else bool(snap)

        # Gather existing stationary open terminals BEFORE inserting new pieces
        stationary_open_terms = (
            self._graph.get_all_open_terminals(self.get_part_definition) if use_snap else []
        )

        new_pieces: list[PlacedPiece] = []
        id_map: dict[str, str] = {}
        for entry in raw_pieces:
            if not isinstance(entry, dict):
                continue
            part_number = str(entry.get("part_number", "")).strip()
            if not part_number or self.get_part_definition(part_number) is None:
                continue
            offset = entry.get("offset", [0.0, 0.0])
            ox = float(offset[0]) if isinstance(offset, list) and len(offset) >= 2 else 0.0
            oy = float(offset[1]) if isinstance(offset, list) and len(offset) >= 2 else 0.0
            new_id = self._graph.next_instance_id()
            source_id = str(entry.get("source_id", ""))
            if source_id:
                id_map[source_id] = new_id
            new_pieces.append(
                PlacedPiece(
                    instance_id=new_id,
                    part_number=part_number,
                    system_id=str(entry.get("system_id", "")),
                    brand_id=str(entry.get("brand_id", "")),
                    position=(ax + ox, ay + oy),
                    rotation_deg=float(entry.get("rotation_deg", 0.0)) % 360.0,
                    is_flipped=bool(entry.get("is_flipped", False)),
                    z_index=int(entry.get("z_index", 0)),
                )
            )

        if not new_pieces:
            return []

        # Attempt magnetic port snapping of the pasted root piece against existing open ports
        snap_cand: TerminalSnapCandidate | None = None
        if use_snap and stationary_open_terms:
            root = new_pieces[0]
            root_def = self.get_part_definition(root.part_number)
            if root_def is not None:
                snap_cand = solve_terminal_snap_for_part(
                    root_def,
                    (ax, ay),
                    stationary_open_terms,
                    is_flipped=root.is_flipped,
                    snap_threshold_mm=self._snap_threshold_mm,
                )
                if snap_cand is not None:
                    old_rx, old_ry = root.position
                    dtheta = (snap_cand.rotation_deg - root.rotation_deg) % 360.0
                    rad = math.radians(dtheta)
                    cos_a = math.cos(rad)
                    sin_a = math.sin(rad)
                    new_rx, new_ry = snap_cand.position
                    for piece in new_pieces:
                        rel_x = piece.position[0] - old_rx
                        rel_y = piece.position[1] - old_ry
                        rot_x = rel_x * cos_a - rel_y * sin_a
                        rot_y = rel_x * sin_a + rel_y * cos_a
                        piece.position = (new_rx + rot_x, new_ry + rot_y)
                        piece.rotation_deg = (piece.rotation_deg + dtheta) % 360.0

        for piece in new_pieces:
            self._graph.add_piece(piece)

        # Restore internal connections between pasted pieces
        raw_tconns = payload.get("terminal_connections", [])
        if isinstance(raw_tconns, list):
            for conn in raw_tconns:
                if isinstance(conn, list) and len(conn) == 6:
                    src_a, port_a, term_a, src_b, port_b, term_b = (str(v) for v in conn)
                    new_a = id_map.get(src_a)
                    new_b = id_map.get(src_b)
                    if new_a and new_b:
                        self._graph.connect_terminals(new_a, port_a, term_a, new_b, port_b, term_b)

        raw_pconns = payload.get("port_connections", [])
        if isinstance(raw_pconns, list):
            for conn in raw_pconns:
                if isinstance(conn, list) and len(conn) == 4:
                    src_a, port_a, src_b, port_b = (str(v) for v in conn)
                    new_a = id_map.get(src_a)
                    new_b = id_map.get(src_b)
                    if new_a and new_b:
                        self._graph.connect_ports(new_a, port_a, new_b, port_b)

        # Wire external snapped terminals on the root piece
        if snap_cand is not None:
            root_id = new_pieces[0].instance_id
            for mate in snap_cand.all_mated_terminals:
                self._graph.connect_terminals(
                    root_id,
                    mate.candidate_port_id,
                    mate.candidate_terminal_id,
                    mate.target_instance_id,
                    mate.target_port_id,
                    mate.target_terminal_id,
                )

        self.reconcile_topology()

        # Advance Track Head to the last pasted piece's primary open exit port
        last_piece = new_pieces[-1]
        last_def = self.get_part_definition(last_piece.part_number)
        if last_def is not None:
            exclude = (
                snap_cand.candidate_port_id
                if (snap_cand is not None and len(new_pieces) == 1)
                else None
            )
            self._advance_track_head_to_piece(last_piece, last_def, exclude_port_id=exclude)

        new_ids = [p.instance_id for p in new_pieces]
        self._selected_piece_ids = set(new_ids)
        self._selected_piece_id = new_ids[0]
        self._set_dirty(True)
        self.selection_changed.emit(self._selected_piece_id)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()
        return new_pieces

    @property
    def space_underlay_path(self) -> str | None:
        """Return the persisted Space underlay JSON path for the active layout, if any."""
        return self._graph.space_underlay_path

    def set_space_underlay_path(self, space_path: Path | str | None) -> None:
        """Store or clear the active Space underlay JSON path on the circuit graph."""
        normalized = str(space_path).strip() if space_path is not None else None
        if not normalized:
            normalized = None
        if self._graph.space_underlay_path != normalized:
            self._graph.space_underlay_path = normalized
            self._set_dirty(True)

    def new_track(self) -> None:
        """Reset the circuit graph, selection, Track Head, and document path."""
        self._graph.clear()
        self._selected_piece_id = None
        self._selected_piece_ids.clear()
        self._candidate_flipped = False
        self._current_file_path = None
        self._set_track_head(None)
        self._set_dirty(False)
        self.selection_changed.emit(None)
        self.circuit_changed.emit()
        self._refresh_ghost_preview()

    def get_tracks_dir(self) -> Path:
        """Return ``~/.moduslot/documents/tracks/``, creating it if missing."""
        return paths.get_tracks_dir()

    def list_saved_tracks(self) -> list[Path]:
        """Return sorted saved track files (``.moduslot``, ``.mslot``, ``.json``)."""
        tracks_dir = self.get_tracks_dir()
        supported_suffixes = {".moduslot", ".mslot", ".json"}
        return sorted(
            p
            for p in tracks_dir.iterdir()
            if p.is_file() and p.suffix.lower() in supported_suffixes
        )

    def save_track(self, path: Path) -> bool:
        """Serialize the active circuit graph to ``path`` as JSON."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = self._graph.to_dict()
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            self._current_file_path = path
            self._set_dirty(False)
            return True
        except OSError as exc:
            _logger.error("Failed to save track layout to %s: %s", path, exc)
            return False

    def load_track(self, path: Path) -> bool:
        """Load a circuit graph from a JSON layout file at ``path``."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return False
            self._graph = TrackCircuitGraph.from_dict(copy.deepcopy(raw))
            self._graph.part_lookup = self.get_part_definition
            self.reconcile_topology()
            self._current_file_path = path
            self._selected_piece_id = None
            self._selected_piece_ids.clear()
            open_ports = self._graph.get_all_open_ports(self.get_part_definition)
            if open_ports:
                last = open_ports[-1]
                self._set_track_head(
                    TrackHead(
                        instance_id=last.instance_id,
                        port_id=last.port_id,
                        world_pos=last.world_pos,
                        world_normal=last.world_normal,
                    )
                )
            else:
                self._set_track_head(None)
            self._set_dirty(False)
            self._selected_io_node_id = None
            self.selection_changed.emit(None)
            self.io_node_selected.emit(None)
            self.io_nodes_changed.emit()
            self.circuit_changed.emit()
            self._refresh_ghost_preview()
            return True
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            _logger.error("Failed to load track layout from %s: %s", path, exc)
            return False

    # ------------------------------------------------------------------
    # Logical I/O Markers (MQTT I/O Discovery Binding)
    # ------------------------------------------------------------------
    @property
    def selected_io_node_id(self) -> str | None:
        """Return the currently selected ``IoNode`` ID, or ``None``."""
        return self._selected_io_node_id

    def list_io_nodes(self) -> list[IoNode]:
        """Return all logical I/O markers currently attached to the circuit."""
        return list(self._graph.io_nodes.values())

    def get_io_node(self, node_id: str) -> IoNode | None:
        """Return the ``IoNode`` for ``node_id``, or ``None``."""
        return self._graph.get_io_node(node_id)

    def select_io_node(self, node_id: str | None) -> None:
        """Select an I/O marker by ID (or clear I/O selection when ``None``)."""
        resolved = node_id if (node_id and self._graph.get_io_node(node_id) is not None) else None
        if resolved == self._selected_io_node_id:
            return
        self._selected_io_node_id = resolved
        if resolved is not None:
            self._selected_piece_id = None
            self._selected_piece_ids.clear()
        self.io_node_selected.emit(resolved)

    def add_io_node(
        self,
        instance_id: str | None = None,
        *,
        label: str | None = None,
        role: str = "sector_gate",
        lane: str | None = "all",
        offset_mm: float | None = 0.0,
        bound_endpoint: str = "",
    ) -> IoNode | None:
        """Attach a new logical I/O marker to ``instance_id`` or globally when ``None``."""
        cleaned_instance = instance_id.strip() if isinstance(instance_id, str) else ""
        is_global = not cleaned_instance
        if not is_global and self._graph.get_piece(cleaned_instance) is None:
            return None
        node_id = self._graph.next_io_node_id()
        direction = io_direction_for_role(role)
        resolved_label = (label or "").strip() or f"{role.replace('_', ' ').title()} ({node_id})"
        node = IoNode(
            node_id=node_id,
            label=resolved_label,
            direction=direction,
            role=role,
            instance_id=None if is_global else cleaned_instance,
            lane=None if is_global else (lane or "all"),
            offset_mm=None if is_global else float(offset_mm if offset_mm is not None else 0.0),
            bound_endpoint=bound_endpoint.strip(),
        )
        self._graph.add_io_node(node)
        self._set_dirty(True)
        self.io_nodes_changed.emit()
        self.circuit_changed.emit()
        self.select_io_node(node.node_id)
        return node

    def update_io_node(self, node_id: str, updates: dict[str, Any]) -> IoNode | None:
        """Update editable properties on ``node_id`` and emit change signals."""
        node = self._graph.get_io_node(node_id)
        if node is None:
            return None
        if "label" in updates:
            node.label = str(updates["label"]).strip() or node.label
        if "role" in updates:
            new_role = str(updates["role"]).strip() or node.role
            new_dir = io_direction_for_role(new_role)
            if new_dir != node.direction:
                node.bound_endpoint = ""
            node.role = new_role
            node.direction = new_dir
        if "lane" in updates and not node.is_global:
            node.lane = str(updates["lane"]).strip() or "all"
        if "offset_mm" in updates and not node.is_global and updates["offset_mm"] is not None:
            node.offset_mm = float(updates["offset_mm"])
        if "bound_endpoint" in updates:
            node.bound_endpoint = str(updates["bound_endpoint"]).strip()
        self._set_dirty(True)
        self.io_nodes_changed.emit()
        self.circuit_changed.emit()
        return node

    def remove_io_node(self, node_id: str) -> bool:
        """Delete an I/O marker by ID."""
        removed = self._graph.remove_io_node(node_id)
        if removed is None:
            return False
        if self._selected_io_node_id == node_id:
            self._selected_io_node_id = None
            self.io_node_selected.emit(None)
        self._set_dirty(True)
        self.io_nodes_changed.emit()
        self.circuit_changed.emit()
        return True
