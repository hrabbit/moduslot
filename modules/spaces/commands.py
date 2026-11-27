"""QUndoCommand implementations for reversible Spaces geometry and topology editing."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any, override

from PySide6.QtGui import QUndoCommand

from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument


class _DocumentSnapshotCommand(QUndoCommand):
    """Base undo command that captures exact before/after document snapshots."""

    def __init__(
        self,
        document: SpaceDocument,
        text: str,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(text)
        self._document = document
        self._on_changed = on_changed
        self._before: dict[str, Any] = copy.deepcopy(document.to_dict())
        self._after: dict[str, Any] | None = None

    def _apply_initial(self) -> None:
        """Execute the forward mutation on ``self._document``."""
        raise NotImplementedError

    def _notify(self) -> None:
        if self._on_changed is not None:
            self._on_changed()

    @override
    def redo(self) -> None:
        if self._after is None:
            self._apply_initial()
            self._after = copy.deepcopy(self._document.to_dict())
        else:
            self._document.restore_from_dict(self._after)
        self._notify()

    @override
    def undo(self) -> None:
        self._document.restore_from_dict(self._before)
        self._notify()


class AddHandleCommand(_DocumentSnapshotCommand):
    """Add a handle, optionally connecting it to a preceding handle in a draw chain."""

    def __init__(
        self,
        document: SpaceDocument,
        position: Point2D,
        *,
        connect_from_id: str | None = None,
        handle_id: str | None = None,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Add Handle", on_changed=on_changed)
        self._position = position
        self._connect_from_id = connect_from_id
        self._handle_id = handle_id
        self.created_handle_id: str | None = None
        self.created_segment_id: str | None = None

    @override
    def _apply_initial(self) -> None:
        handle = self._document.add_handle(self._position, handle_id=self._handle_id)
        self.created_handle_id = handle.id
        if self._connect_from_id is not None and self._connect_from_id in self._document.handles:
            seg = self._document.add_segment(self._connect_from_id, handle.id)
            self.created_segment_id = seg.id


class AddSegmentCommand(_DocumentSnapshotCommand):
    """Connect two existing handles with a new boundary segment."""

    def __init__(
        self,
        document: SpaceDocument,
        handle_a_id: str,
        handle_b_id: str,
        *,
        is_curve: bool = False,
        bow_offset: float = 0.0,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Add Segment", on_changed=on_changed)
        self._handle_a_id = handle_a_id
        self._handle_b_id = handle_b_id
        self._is_curve = is_curve
        self._bow_offset = bow_offset
        self.created_segment_id: str | None = None

    @override
    def _apply_initial(self) -> None:
        seg = self._document.add_segment(
            self._handle_a_id,
            self._handle_b_id,
            is_curve=self._is_curve,
            bow_offset=self._bow_offset,
        )
        self.created_segment_id = seg.id


class MoveHandleCommand(_DocumentSnapshotCommand):
    """Move a handle from an old position to a new position."""

    def __init__(
        self,
        document: SpaceDocument,
        handle_id: str,
        old_position: Point2D,
        new_position: Point2D,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        # Ensure before snapshot records old_position even if interactive drag already moved it
        if handle_id in document.handles:
            document.handles[handle_id].position = old_position
            document.rebuild_loops()
        super().__init__(document, "Move Handle", on_changed=on_changed)
        self._handle_id = handle_id
        self._new_position = new_position

    @override
    def _apply_initial(self) -> None:
        self._document.move_handle(self._handle_id, self._new_position)


class WeldHandlesCommand(_DocumentSnapshotCommand):
    """Merge ``source_id`` into ``target_id`` while preserving topology rules."""

    def __init__(
        self,
        document: SpaceDocument,
        source_id: str,
        target_id: str,
        *,
        source_original_position: Point2D | None = None,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        if source_original_position is not None and source_id in document.handles:
            document.handles[source_id].position = source_original_position
            document.rebuild_loops()
        super().__init__(document, "Weld Handles", on_changed=on_changed)
        self._source_id = source_id
        self._target_id = target_id

    @override
    def _apply_initial(self) -> None:
        self._document.weld_handles(self._source_id, self._target_id)


class SplitSegmentCommand(_DocumentSnapshotCommand):
    """Subdivide a segment by inserting a new handle at ``split_position``."""

    def __init__(
        self,
        document: SpaceDocument,
        segment_id: str,
        split_position: Point2D,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Split Segment", on_changed=on_changed)
        self._segment_id = segment_id
        self._split_position = split_position
        self.created_handle_id: str | None = None

    @override
    def _apply_initial(self) -> None:
        new_handle, _seg1, _seg2 = self._document.split_segment(
            self._segment_id,
            self._split_position,
        )
        self.created_handle_id = new_handle.id


class DissolveHandleCommand(_DocumentSnapshotCommand):
    """Dissolve a handle and bridge its two neighbors if 2-connected."""

    def __init__(
        self,
        document: SpaceDocument,
        handle_id: str,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Dissolve Handle", on_changed=on_changed)
        self._handle_id = handle_id

    @override
    def _apply_initial(self) -> None:
        self._document.dissolve_handle(self._handle_id)


class HardDeleteHandleCommand(_DocumentSnapshotCommand):
    """Hard-delete a handle and all connected segments, opening the boundary."""

    def __init__(
        self,
        document: SpaceDocument,
        handle_id: str,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Delete Handle & Segments", on_changed=on_changed)
        self._handle_id = handle_id

    @override
    def _apply_initial(self) -> None:
        self._document.hard_delete_handle(self._handle_id)


class DeleteSegmentCommand(_DocumentSnapshotCommand):
    """Remove a segment while keeping its endpoint handles intact."""

    def __init__(
        self,
        document: SpaceDocument,
        segment_id: str,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(document, "Delete Segment", on_changed=on_changed)
        self._segment_id = segment_id

    @override
    def _apply_initial(self) -> None:
        self._document.delete_segment(self._segment_id)


class AdjustSegmentPropertiesCommand(_DocumentSnapshotCommand):
    """Adjust segment length, angle (around anchor), and/or circular arc bow offset."""

    def __init__(
        self,
        document: SpaceDocument,
        segment_id: str,
        anchor_handle_id: str,
        *,
        length: float | None = None,
        angle_degrees: float | None = None,
        bow_offset: float | None = None,
        previous_bow_offset: float | None = None,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        if previous_bow_offset is not None and segment_id in document.segments:
            document.set_segment_bow(segment_id, previous_bow_offset)
        super().__init__(document, "Adjust Segment Properties", on_changed=on_changed)
        self._segment_id = segment_id
        self._anchor_handle_id = anchor_handle_id
        self._length = length
        self._angle_degrees = angle_degrees
        self._bow_offset = bow_offset

    @override
    def _apply_initial(self) -> None:
        self._document.transform_segment(
            self._segment_id,
            self._anchor_handle_id,
            length=self._length,
            angle_degrees=self._angle_degrees,
            bow_offset=self._bow_offset,
        )
