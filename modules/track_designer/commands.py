"""QUndoCommand stack implementations for reversible Track Designer operations."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, override

from PySide6.QtGui import QUndoCommand

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import IoNode, PlacedPiece
from modules.track_designer.snapping import TerminalSnapCandidate


class _TrackSnapshotCommand(QUndoCommand):
    """Base ``QUndoCommand`` that captures before/after circuit snapshots."""

    def __init__(self, engine: TrackDesignerEngine, text: str) -> None:
        super().__init__(text)
        self._engine = engine
        self._before: dict[str, Any] = engine.capture_snapshot()
        self._after: dict[str, Any] | None = None

    def _apply_initial(self) -> None:
        raise NotImplementedError

    @override
    def redo(self) -> None:
        if self._after is None:
            self._apply_initial()
            self._after = self._engine.capture_snapshot()
        else:
            self._engine.restore_snapshot(self._after)

    @override
    def undo(self) -> None:
        self._engine.restore_snapshot(self._before)


class PlacePartCommand(_TrackSnapshotCommand):
    """Place a catalog track part via click-to-append or drag-and-drop."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        part_number: str,
        *,
        drop_position: tuple[float, float] | None = None,
        is_flipped: bool | None = None,
        snap: bool | None = None,
    ) -> None:
        super().__init__(engine, f"Place {part_number}")
        self._part_number = part_number
        self._drop_position = drop_position
        self._is_flipped = is_flipped
        self._snap = snap
        self.placed_piece: PlacedPiece | None = None

    @override
    def _apply_initial(self) -> None:
        if self._drop_position is not None:
            self.placed_piece = self._engine.place_at_position(
                self._part_number,
                self._drop_position[0],
                self._drop_position[1],
                is_flipped=self._is_flipped,
                snap=self._snap,
            )
        else:
            self.placed_piece = self._engine.place_at_track_head(
                self._part_number,
                is_flipped=self._is_flipped,
            )


class MovePartsCommand(_TrackSnapshotCommand):
    """Translate one or more track pieces with optional Layer 2 port snapping."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        instance_ids: Iterable[str],
        dx: float,
        dy: float,
        *,
        snap_match: TerminalSnapCandidate | None = None,
    ) -> None:
        ids = list(instance_ids)
        label = "Move Piece" if len(ids) == 1 else f"Move {len(ids)} Pieces"
        super().__init__(engine, label)
        self._instance_ids = ids
        self._dx = float(dx)
        self._dy = float(dy)
        self._snap_match = snap_match

    @override
    def _apply_initial(self) -> None:
        self._engine.move_pieces(
            self._instance_ids,
            self._dx,
            self._dy,
            snap_match=self._snap_match,
        )


class RotatePartsCommand(_TrackSnapshotCommand):
    """Rotate one or more track pieces around a pivot center."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        instance_ids: Iterable[str],
        delta_deg: float,
        *,
        center: tuple[float, float] | None = None,
    ) -> None:
        ids = list(instance_ids)
        label = "Rotate Piece" if len(ids) == 1 else f"Rotate {len(ids)} Pieces"
        super().__init__(engine, label)
        self._instance_ids = ids
        self._delta_deg = float(delta_deg)
        self._center = center

    @override
    def _apply_initial(self) -> None:
        self._engine.rotate_pieces(
            self._instance_ids,
            self._delta_deg,
            center=self._center,
        )


class DeletePartsCommand(_TrackSnapshotCommand):
    """Delete one or more selected track pieces from the circuit graph."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        instance_ids: Iterable[str] | None = None,
    ) -> None:
        ids = list(instance_ids) if instance_ids is not None else list(engine.selected_piece_ids)
        label = "Delete Piece" if len(ids) == 1 else f"Delete {len(ids)} Pieces"
        super().__init__(engine, label)
        self._instance_ids = ids

    @override
    def _apply_initial(self) -> None:
        if self._instance_ids:
            self._engine.select_pieces(self._instance_ids)
        self._engine.delete_selected()


class FlipPartCommand(_TrackSnapshotCommand):
    """Laterally invert a placed track piece around its mated anchor port."""

    def __init__(self, engine: TrackDesignerEngine, instance_id: str) -> None:
        super().__init__(engine, "Flip Piece")
        self._instance_id = instance_id

    @override
    def _apply_initial(self) -> None:
        self._engine.flip_placed_piece(self._instance_id)


class ChangeLayerCommand(_TrackSnapshotCommand):
    """Adjust Z-Index elevation of one or more track pieces."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        instance_ids: Iterable[str],
        action: str,
    ) -> None:
        ids = list(instance_ids)
        normalized = action.strip().lower()
        super().__init__(engine, f"Move Layer ({normalized.title()})")
        self._instance_ids = ids
        self._action = normalized

    @override
    def _apply_initial(self) -> None:
        self._engine.change_pieces_layer(self._instance_ids, self._action)


class PastePartsCommand(_TrackSnapshotCommand):
    """Paste one or more serialized track pieces onto the circuit with optional port snapping."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        payload: dict[str, Any],
        anchor_pos: tuple[float, float],
        *,
        snap: bool | None = None,
    ) -> None:
        count = len(payload.get("pieces", [])) if isinstance(payload, dict) else 0
        label = "Paste Piece" if count == 1 else f"Paste {count} Pieces"
        super().__init__(engine, label)
        self._payload = payload
        self._anchor_pos = (float(anchor_pos[0]), float(anchor_pos[1]))
        self._snap = snap
        self.pasted_pieces: list[PlacedPiece] = []

    @override
    def _apply_initial(self) -> None:
        self.pasted_pieces = self._engine.paste_pieces(
            self._payload,
            self._anchor_pos,
            snap=self._snap,
        )


class AddIoNodeCommand(_TrackSnapshotCommand):
    """Attach a logical I/O marker to a placed track piece."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        instance_id: str | None = None,
        *,
        label: str | None = None,
        role: str = "sector_gate",
        lane: str | None = "all",
        offset_mm: float | None = 0.0,
        bound_endpoint: str = "",
    ) -> None:
        super().__init__(engine, "Add I/O Marker")
        self._instance_id = instance_id
        self._label = label
        self._role = role
        self._lane = lane
        self._offset_mm = float(offset_mm) if offset_mm is not None else None
        self._bound_endpoint = bound_endpoint
        self.created_node: IoNode | None = None

    @override
    def _apply_initial(self) -> None:
        self.created_node = self._engine.add_io_node(
            self._instance_id,
            label=self._label,
            role=self._role,
            lane=self._lane,
            offset_mm=self._offset_mm,
            bound_endpoint=self._bound_endpoint,
        )


class UpdateIoNodeCommand(_TrackSnapshotCommand):
    """Update properties or endpoint binding on an existing I/O marker."""

    def __init__(
        self,
        engine: TrackDesignerEngine,
        node_id: str,
        updates: dict[str, Any],
    ) -> None:
        super().__init__(engine, "Update I/O Marker")
        self._node_id = node_id
        self._updates = dict(updates)

    @override
    def _apply_initial(self) -> None:
        self._engine.update_io_node(self._node_id, self._updates)


class DeleteIoNodeCommand(_TrackSnapshotCommand):
    """Remove an I/O marker from the circuit graph."""

    def __init__(self, engine: TrackDesignerEngine, node_id: str) -> None:
        super().__init__(engine, "Delete I/O Marker")
        self._node_id = node_id

    @override
    def _apply_initial(self) -> None:
        self._engine.remove_io_node(self._node_id)


class SwapFlowDirectionCommand(_TrackSnapshotCommand):
    """Swap the layout's track flow direction between forward and reverse."""

    def __init__(self, engine: TrackDesignerEngine) -> None:
        super().__init__(engine, "Swap Flow Direction")

    @override
    def _apply_initial(self) -> None:
        self._engine.swap_flow_direction()


class SetTrackModeCommand(_TrackSnapshotCommand):
    """Switch the layout's electrical track mode between analog and digital."""

    def __init__(self, engine: TrackDesignerEngine, mode: str) -> None:
        normalized = "digital" if str(mode).strip().lower() == "digital" else "analog"
        super().__init__(engine, f"Set Track Mode ({normalized.title()})")
        self._mode = normalized

    @override
    def _apply_initial(self) -> None:
        self._engine.set_track_mode(self._mode)
