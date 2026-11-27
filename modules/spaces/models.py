"""Domain data models, topology enforcement, loop validation, and serialization for Spaces."""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from modules.spaces.geometry import (
    EPSILON,
    Point2D,
    chord_unit_normal,
    compute_arc_geometry,
    compute_bounding_box,
    discretize_segment,
    point_in_polygon,
    polygon_area,
    polylines_intersect,
)

MM2_PER_M2 = 1_000_000.0
SQFT_PER_M2 = 10.763910416709722
MAX_HANDLE_DEGREE = 2


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


@dataclass
class Handle:
    """Vertex node connecting at most 2 boundary segments."""

    id: str
    position: Point2D
    connected_segment_ids: list[str] = field(default_factory=list)

    @property
    def degree(self) -> int:
        """Return number of segments currently attached to this handle."""
        return len(self.connected_segment_ids)

    def can_connect(self) -> bool:
        """Return True if this handle can accept another segment (degree < 2)."""
        return self.degree < MAX_HANDLE_DEGREE

    def to_dict(self) -> dict[str, Any]:
        """Serialize handle to a JSON-compatible dict."""
        return {
            "id": self.id,
            "position": self.position.to_dict(),
            "connected_segment_ids": list(self.connected_segment_ids),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Handle:
        """Deserialize handle from dictionary."""
        raw_pos = data.get("position", {"x": 0.0, "y": 0.0})
        pos = Point2D(float(raw_pos["x"]), float(raw_pos["y"]))
        seg_ids = [str(s) for s in data.get("connected_segment_ids", [])]
        return cls(id=str(data["id"]), position=pos, connected_segment_ids=seg_ids)


@dataclass
class Segment:
    """Straight or symmetrical circular-arc boundary segment connecting two handles."""

    id: str
    handle_a_id: str
    handle_b_id: str
    is_curve: bool = False
    bow_offset: float = 0.0
    _p_a: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0), repr=False, compare=False)
    _p_b: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0), repr=False, compare=False)

    def bind_endpoints(self, p_a: Point2D, p_b: Point2D) -> None:
        """Synchronize cached endpoint coordinates from the owning document."""
        self._p_a = p_a
        self._p_b = p_b

    @property
    def point_a(self) -> Point2D:
        """Return start endpoint coordinates."""
        return self._p_a

    @property
    def point_b(self) -> Point2D:
        """Return end endpoint coordinates."""
        return self._p_b

    @property
    def chord_length(self) -> float:
        """Return straight-line distance between endpoint handles."""
        return self._p_a.distance(self._p_b)

    @property
    def sagitta(self) -> float:
        """Return absolute perpendicular arc height (0.0 for straight segments)."""
        return abs(self.bow_offset) if self.is_curve else 0.0

    @property
    def radius(self) -> float | None:
        """Return circular arc radius ``R = h/2 + L^2/(8h)``, or ``None`` if straight."""
        if not self.is_curve:
            return None
        arc = compute_arc_geometry(self._p_a, self._p_b, self.bow_offset)
        return arc.radius if arc is not None else None

    @property
    def center_point(self) -> Point2D | None:
        """Return circle center point for curved segments, or ``None`` if straight."""
        if not self.is_curve:
            return None
        arc = compute_arc_geometry(self._p_a, self._p_b, self.bow_offset)
        return arc.center if arc is not None else None

    @property
    def length(self) -> float:
        """Return true segment length (arc length if curved, chord length if straight)."""
        if self.is_curve:
            arc = compute_arc_geometry(self._p_a, self._p_b, self.bow_offset)
            if arc is not None:
                return arc.arc_length
        return self.chord_length

    @property
    def angle_degrees(self) -> float:
        """Return chord bearing in degrees ``[0, 360)`` from handle A to handle B."""
        return self._p_a.angle_to(self._p_b)

    @property
    def midpoint_bow_position(self) -> Point2D:
        """Return the interactive midpoint handle location (offset perpendicularly by bow)."""
        chord_mid = self._p_a.midpoint(self._p_b)
        if not self.is_curve or abs(self.bow_offset) <= EPSILON:
            return chord_mid
        normal = chord_unit_normal(self._p_a, self._p_b)
        return chord_mid + normal * self.bow_offset

    def to_polyline(
        self,
        steps: int = 32,
        p_a: Point2D | None = None,
        p_b: Point2D | None = None,
    ) -> list[Point2D]:
        """Discretize this segment into a polyline for intersection, clipping, and rendering."""
        start = p_a if p_a is not None else self._p_a
        end = p_b if p_b is not None else self._p_b
        offset = self.bow_offset if self.is_curve else 0.0
        return discretize_segment(start, end, bow_offset=offset, steps=steps)

    def other_handle_id(self, handle_id: str) -> str:
        """Return the opposite endpoint handle ID."""
        if handle_id == self.handle_a_id:
            return self.handle_b_id
        if handle_id == self.handle_b_id:
            return self.handle_a_id
        msg = f"Handle {handle_id!r} is not attached to segment {self.id!r}."
        raise ValueError(msg)

    def to_dict(self) -> dict[str, Any]:
        """Serialize segment to a JSON-compatible dict."""
        return {
            "id": self.id,
            "handle_a_id": self.handle_a_id,
            "handle_b_id": self.handle_b_id,
            "is_curve": bool(self.is_curve),
            "bow_offset": float(self.bow_offset),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Segment:
        """Deserialize segment from dictionary."""
        bow = float(data.get("bow_offset", 0.0))
        is_curve = bool(data.get("is_curve", abs(bow) > EPSILON))
        return cls(
            id=str(data["id"]),
            handle_a_id=str(data["handle_a_id"]),
            handle_b_id=str(data["handle_b_id"]),
            is_curve=is_curve,
            bow_offset=bow if is_curve else 0.0,
        )


@dataclass
class PolygonLoop:
    """Ordered chain or closed circuit of handles and segments."""

    id: str
    handle_ids: list[str]
    segment_ids: list[str]
    is_closed: bool = False
    is_self_intersecting: bool = False
    is_valid: bool = False
    is_hole: bool = False
    parent_loop_id: str | None = None
    _polyline: list[Point2D] = field(default_factory=list, repr=False, compare=False)

    def to_polyline(self) -> list[Point2D]:
        """Return cached ordered polyline points along this loop."""
        return list(self._polyline)

    def calculate_area(self) -> float:
        """Return enclosed area in mm² (0.0 for open or degenerate loops)."""
        if not self.is_closed or len(self._polyline) < 3:
            return 0.0
        return polygon_area(self._polyline)

    def bounding_box(self) -> tuple[Point2D, Point2D]:
        """Return ``(min_pt, max_pt)`` bounding box of this loop."""
        return compute_bounding_box(self._polyline)


class SpaceDocument:
    """Complete space boundary document with topology rules, validation, and normalization."""

    def __init__(
        self,
        name: str = "Untitled Space",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.name: str = name
        self.handles: dict[str, Handle] = {}
        self.segments: dict[str, Segment] = {}
        self.loops: list[PolygonLoop] = []
        now_iso = datetime.now(UTC).isoformat()
        self.metadata: dict[str, Any] = {
            "created_at": now_iso,
            "modified_at": now_iso,
            "notes": "",
            "units": "mm",
        }
        if metadata:
            self.metadata.update(metadata)

    # ------------------------------------------------------------------
    # Topology operations (strict max degree <= 2)
    # ------------------------------------------------------------------
    def _sync_segment_endpoints(self) -> None:
        for seg in self.segments.values():
            ha = self.handles.get(seg.handle_a_id)
            hb = self.handles.get(seg.handle_b_id)
            if ha is not None and hb is not None:
                seg.bind_endpoints(ha.position, hb.position)

    def add_handle(self, position: Point2D, handle_id: str | None = None) -> Handle:
        """Create and register a new handle at ``position``."""
        hid = handle_id or _new_id("h")
        if hid in self.handles:
            msg = f"Handle {hid!r} already exists."
            raise ValueError(msg)
        handle = Handle(id=hid, position=position)
        self.handles[hid] = handle
        self.rebuild_loops()
        return handle

    def move_handle(self, handle_id: str, new_position: Point2D) -> None:
        """Move ``handle_id`` to ``new_position`` and revalidate loops."""
        handle = self.handles.get(handle_id)
        if handle is None:
            msg = f"Unknown handle: {handle_id!r}"
            raise KeyError(msg)
        handle.position = new_position
        self.rebuild_loops()

    def add_segment(
        self,
        handle_a_id: str,
        handle_b_id: str,
        *,
        is_curve: bool = False,
        bow_offset: float = 0.0,
        segment_id: str | None = None,
    ) -> Segment:
        """Connect ``handle_a_id`` and ``handle_b_id`` enforcing max degree <= 2."""
        if handle_a_id == handle_b_id:
            msg = "Cannot connect a handle to itself."
            raise ValueError(msg)
        ha = self.handles.get(handle_a_id)
        hb = self.handles.get(handle_b_id)
        if ha is None or hb is None:
            msg = f"Both handles must exist: {handle_a_id!r}, {handle_b_id!r}"
            raise KeyError(msg)
        if not ha.can_connect():
            msg = f"Handle {handle_a_id!r} already has {ha.degree} segments (max 2)."
            raise ValueError(msg)
        if not hb.can_connect():
            msg = f"Handle {handle_b_id!r} already has {hb.degree} segments (max 2)."
            raise ValueError(msg)

        # Prevent duplicate straight segment between same pair unless one is a curve
        # (2 curved segments can form a valid closed lens/circle, 2 straight cannot)
        for existing_id in ha.connected_segment_ids:
            existing = self.segments.get(existing_id)
            if (
                existing is not None
                and {existing.handle_a_id, existing.handle_b_id} == {handle_a_id, handle_b_id}
                and not is_curve
                and not existing.is_curve
            ):
                msg = (
                    f"Straight segment already exists between {handle_a_id!r} and {handle_b_id!r}."
                )
                raise ValueError(msg)

        sid = segment_id or _new_id("s")
        if sid in self.segments:
            msg = f"Segment {sid!r} already exists."
            raise ValueError(msg)

        effective_curve = bool(is_curve or abs(bow_offset) > EPSILON)
        seg = Segment(
            id=sid,
            handle_a_id=handle_a_id,
            handle_b_id=handle_b_id,
            is_curve=effective_curve,
            bow_offset=float(bow_offset) if effective_curve else 0.0,
        )
        seg.bind_endpoints(ha.position, hb.position)
        self.segments[sid] = seg
        ha.connected_segment_ids.append(sid)
        hb.connected_segment_ids.append(sid)
        self.rebuild_loops()
        return seg

    def can_weld(self, source_id: str, target_id: str) -> bool:
        """Return True if ``source_id`` can weld into ``target_id`` with degree <= 2."""
        if source_id == target_id:
            return False
        src = self.handles.get(source_id)
        dst = self.handles.get(target_id)
        if src is None or dst is None:
            return False

        # Segments directly between src and dst will collapse upon welding
        shared = set(src.connected_segment_ids) & set(dst.connected_segment_ids)
        remaining_src = [s for s in src.connected_segment_ids if s not in shared]
        remaining_dst = [s for s in dst.connected_segment_ids if s not in shared]
        return len(remaining_src) + len(remaining_dst) <= MAX_HANDLE_DEGREE

    def weld_handles(self, source_id: str, target_id: str) -> Handle:
        """Merge ``source_id`` into ``target_id``, transferring incident segments."""
        if not self.can_weld(source_id, target_id):
            msg = (
                f"Cannot weld handle {source_id!r} into {target_id!r}: "
                "resulting degree would exceed 2."
            )
            raise ValueError(msg)

        src = self.handles[source_id]
        dst = self.handles[target_id]
        shared = set(src.connected_segment_ids) & set(dst.connected_segment_ids)

        # Remove collapsed segments between src and dst
        for sid in shared:
            self.segments.pop(sid, None)
            if sid in dst.connected_segment_ids:
                dst.connected_segment_ids.remove(sid)

        # Redirect remaining segments from src -> dst
        for sid in list(src.connected_segment_ids):
            if sid in shared:
                continue
            seg = self.segments.get(sid)
            if seg is None:
                continue
            if seg.handle_a_id == source_id:
                seg.handle_a_id = target_id
            if seg.handle_b_id == source_id:
                seg.handle_b_id = target_id
            if sid not in dst.connected_segment_ids:
                dst.connected_segment_ids.append(sid)

        del self.handles[source_id]
        self.rebuild_loops()
        return dst

    def split_segment(
        self,
        segment_id: str,
        split_position: Point2D,
        *,
        new_handle_id: str | None = None,
    ) -> tuple[Handle, Segment, Segment]:
        """Subdivide ``segment_id`` by inserting a new handle at ``split_position``."""
        seg = self.segments.get(segment_id)
        if seg is None:
            msg = f"Unknown segment: {segment_id!r}"
            raise KeyError(msg)

        ha = self.handles[seg.handle_a_id]
        hb = self.handles[seg.handle_b_id]

        # Remove old segment cleanly
        del self.segments[segment_id]
        if segment_id in ha.connected_segment_ids:
            ha.connected_segment_ids.remove(segment_id)
        if segment_id in hb.connected_segment_ids:
            hb.connected_segment_ids.remove(segment_id)

        hid = new_handle_id or _new_id("h")
        new_handle = Handle(id=hid, position=split_position)
        self.handles[hid] = new_handle

        # Preserve proportional bow if splitting a curved segment (half bow per sub-chord)
        sub_bow = seg.bow_offset * 0.25 if seg.is_curve else 0.0
        seg1 = self.add_segment(
            ha.id,
            new_handle.id,
            is_curve=seg.is_curve,
            bow_offset=sub_bow,
        )
        seg2 = self.add_segment(
            new_handle.id,
            hb.id,
            is_curve=seg.is_curve,
            bow_offset=sub_bow,
        )
        return new_handle, seg1, seg2

    def dissolve_handle(self, handle_id: str) -> Segment | None:
        """Dissolve a handle: if 2-connected, bridge its two neighbors with a single segment."""
        handle = self.handles.get(handle_id)
        if handle is None:
            msg = f"Unknown handle: {handle_id!r}"
            raise KeyError(msg)

        incident_ids = list(handle.connected_segment_ids)
        neighbors: list[str] = []
        for sid in incident_ids:
            seg = self.segments.pop(sid, None)
            if seg is None:
                continue
            other_id = seg.other_handle_id(handle_id)
            other = self.handles.get(other_id)
            if other is not None and sid in other.connected_segment_ids:
                other.connected_segment_ids.remove(sid)
            neighbors.append(other_id)

        del self.handles[handle_id]

        bridged: Segment | None = None
        if len(neighbors) == 2 and neighbors[0] != neighbors[1]:
            n0, n1 = neighbors[0], neighbors[1]
            # Avoid creating duplicate straight segment if n0 and n1 are already directly linked
            already_linked = any(
                {self.segments[sid].handle_a_id, self.segments[sid].handle_b_id} == {n0, n1}
                for sid in self.handles[n0].connected_segment_ids
                if sid in self.segments
            )
            if not already_linked:
                bridged = self.add_segment(n0, n1)
                return bridged

        self.rebuild_loops()
        return bridged

    def hard_delete_handle(self, handle_id: str) -> list[str]:
        """Remove ``handle_id`` and all connected segments without bridging (opens boundary)."""
        handle = self.handles.get(handle_id)
        if handle is None:
            msg = f"Unknown handle: {handle_id!r}"
            raise KeyError(msg)

        removed_segments: list[str] = []
        for sid in list(handle.connected_segment_ids):
            seg = self.segments.pop(sid, None)
            if seg is None:
                continue
            removed_segments.append(sid)
            other_id = seg.other_handle_id(handle_id)
            other = self.handles.get(other_id)
            if other is not None and sid in other.connected_segment_ids:
                other.connected_segment_ids.remove(sid)

        del self.handles[handle_id]
        self.rebuild_loops()
        return removed_segments

    def delete_segment(self, segment_id: str) -> bool:
        """Remove ``segment_id`` while preserving its endpoint handles."""
        seg = self.segments.pop(segment_id, None)
        if seg is None:
            return False
        ha = self.handles.get(seg.handle_a_id)
        if ha is not None and segment_id in ha.connected_segment_ids:
            ha.connected_segment_ids.remove(segment_id)
        hb = self.handles.get(seg.handle_b_id)
        if hb is not None and segment_id in hb.connected_segment_ids:
            hb.connected_segment_ids.remove(segment_id)
        self.rebuild_loops()
        return True

    def set_segment_bow(self, segment_id: str, bow_offset: float) -> None:
        """Update a segment's circular arc bow offset (0.0 converts back to straight)."""
        seg = self.segments.get(segment_id)
        if seg is None:
            msg = f"Unknown segment: {segment_id!r}"
            raise KeyError(msg)
        if abs(bow_offset) <= EPSILON:
            seg.is_curve = False
            seg.bow_offset = 0.0
        else:
            seg.is_curve = True
            seg.bow_offset = float(bow_offset)
        self.rebuild_loops()

    def transform_segment(
        self,
        segment_id: str,
        anchor_handle_id: str,
        *,
        length: float | None = None,
        angle_degrees: float | None = None,
        bow_offset: float | None = None,
    ) -> None:
        """Pivot/scale the free handle around ``anchor_handle_id`` and optionally update bow."""
        seg = self.segments.get(segment_id)
        if seg is None:
            msg = f"Unknown segment: {segment_id!r}"
            raise KeyError(msg)

        free_id = seg.other_handle_id(anchor_handle_id)
        anchor = self.handles[anchor_handle_id]
        free = self.handles[free_id]

        current_chord = anchor.position.distance(free.position)
        current_angle = anchor.position.angle_to(free.position)

        target_len = max(1.0, float(length)) if length is not None else max(1.0, current_chord)
        target_angle = float(angle_degrees) % 360.0 if angle_degrees is not None else current_angle

        rad = math.radians(target_angle)
        free.position = Point2D(
            anchor.position.x + target_len * math.cos(rad),
            anchor.position.y + target_len * math.sin(rad),
        )

        if bow_offset is not None:
            if abs(bow_offset) <= EPSILON:
                seg.is_curve = False
                seg.bow_offset = 0.0
            else:
                seg.is_curve = True
                seg.bow_offset = float(bow_offset)

        self.rebuild_loops()

    # ------------------------------------------------------------------
    # Loop detection, validation, and Boolean hole classification
    # ------------------------------------------------------------------
    def _segment_oriented_polyline(
        self, seg: Segment, start_hid: str, steps: int = 32
    ) -> list[Point2D]:
        pts = seg.to_polyline(steps=steps)
        if seg.handle_a_id == start_hid:
            return pts
        return list(reversed(pts))

    def _trace_component(
        self,
        start_hid: str,
        visited_handles: set[str],
        visited_segments: set[str],
    ) -> PolygonLoop:
        handle_ids: list[str] = [start_hid]
        segment_ids: list[str] = []
        visited_handles.add(start_hid)

        current = start_hid
        is_closed = False

        while True:
            h = self.handles[current]
            next_seg_id: str | None = None
            for sid in h.connected_segment_ids:
                if sid not in visited_segments and sid in self.segments:
                    next_seg_id = sid
                    break
            if next_seg_id is None:
                break

            visited_segments.add(next_seg_id)
            segment_ids.append(next_seg_id)
            seg = self.segments[next_seg_id]
            nxt = seg.other_handle_id(current)

            if nxt == start_hid:
                is_closed = True
                break
            if nxt in visited_handles:
                break

            visited_handles.add(nxt)
            handle_ids.append(nxt)
            current = nxt

        # Build discretized polyline for validation & area calculation
        polyline: list[Point2D] = []
        seg_polylines: list[list[Point2D]] = []
        for idx, sid in enumerate(segment_ids):
            seg = self.segments[sid]
            seg_start_hid = handle_ids[idx]
            pts = self._segment_oriented_polyline(seg, seg_start_hid, steps=32)
            seg_polylines.append(pts)
            if not polyline:
                polyline.extend(pts)
            else:
                polyline.extend(pts[1:])

        if not polyline and handle_ids:
            polyline = [self.handles[handle_ids[0]].position]
        elif is_closed and len(polyline) > 1 and polyline[0].is_close(polyline[-1]):
            polyline.pop()

        # Check intra-loop self-intersection
        self_intersecting = False
        seg_count = len(seg_polylines)
        for i in range(seg_count):
            for j in range(i + 1, seg_count):
                if polylines_intersect(
                    seg_polylines[i],
                    seg_polylines[j],
                    ignore_shared_endpoints=True,
                ):
                    self_intersecting = True
                    break
            if self_intersecting:
                break

        has_curves = any(self.segments[sid].is_curve for sid in segment_ids)
        min_segments = 2 if has_curves else 3
        area = polygon_area(polyline) if is_closed and len(polyline) >= 3 else 0.0
        is_valid = (
            is_closed and not self_intersecting and len(segment_ids) >= min_segments and area > 1e-2
        )

        return PolygonLoop(
            id=_new_id("loop"),
            handle_ids=handle_ids,
            segment_ids=segment_ids,
            is_closed=is_closed,
            is_self_intersecting=self_intersecting,
            is_valid=is_valid,
            _polyline=polyline,
        )

    def rebuild_loops(self) -> list[PolygonLoop]:
        """Recompute all chains/loops, validate self-intersections, and classify holes."""
        self._sync_segment_endpoints()
        visited_handles: set[str] = set()
        visited_segments: set[str] = set()
        loops: list[PolygonLoop] = []

        # Start open chains from degree-1 endpoints first so traces stay ordered
        ordered_starts = sorted(
            self.handles.keys(),
            key=lambda hid: (self.handles[hid].degree != 1, hid),
        )
        for hid in ordered_starts:
            if hid in visited_handles:
                continue
            if self.handles[hid].degree == 0:
                visited_handles.add(hid)
                continue
            loop = self._trace_component(hid, visited_handles, visited_segments)
            if loop.segment_ids:
                loops.append(loop)

        # Inter-loop boundary intersection check (crossing loops are invalid)
        loop_seg_polys: list[list[list[Point2D]]] = []
        for loop in loops:
            polys = [
                self._segment_oriented_polyline(self.segments[sid], loop.handle_ids[idx], steps=24)
                for idx, sid in enumerate(loop.segment_ids)
            ]
            loop_seg_polys.append(polys)

        for i in range(len(loops)):
            for j in range(i + 1, len(loops)):
                crosses = False
                for pa in loop_seg_polys[i]:
                    for pb in loop_seg_polys[j]:
                        if polylines_intersect(pa, pb, ignore_shared_endpoints=False):
                            crosses = True
                            break
                    if crosses:
                        break
                if crosses:
                    loops[i].is_self_intersecting = True
                    loops[i].is_valid = False
                    loops[j].is_self_intersecting = True
                    loops[j].is_valid = False

        # Classify nested holes via point-in-polygon containment
        valid_loops = [lp for lp in loops if lp.is_valid]
        for child in valid_loops:
            sample = child.to_polyline()[0]
            child_area = child.calculate_area()
            containers: list[tuple[float, PolygonLoop]] = []
            for candidate in valid_loops:
                if candidate.id == child.id:
                    continue
                cand_area = candidate.calculate_area()
                if cand_area > child_area and point_in_polygon(sample, candidate.to_polyline()):
                    containers.append((cand_area, candidate))
            if containers:
                containers.sort(key=lambda item: item[0])
                child.is_hole = (len(containers) % 2) == 1
                child.parent_loop_id = containers[0][1].id
            else:
                child.is_hole = False
                child.parent_loop_id = None

        self.loops = loops
        return loops

    # ------------------------------------------------------------------
    # Area & Bounding Box Normalization
    # ------------------------------------------------------------------
    def bounding_box(self) -> tuple[Point2D, Point2D]:
        """Compute global bounding box across all loops and handles."""
        pts: list[Point2D] = [h.position for h in self.handles.values()]
        for loop in self.loops:
            pts.extend(loop.to_polyline())
        return compute_bounding_box(pts)

    def normalize_to_bbox_center(self) -> Point2D:
        """Translate all coordinates so the global bounding box center aligns to ``(0, 0)``.

        Returns the offset ``(center_x, center_y)`` that was subtracted.
        """
        if not self.handles:
            return Point2D(0.0, 0.0)
        min_pt, max_pt = self.bounding_box()
        center = Point2D((min_pt.x + max_pt.x) * 0.5, (min_pt.y + max_pt.y) * 0.5)
        if abs(center.x) <= EPSILON and abs(center.y) <= EPSILON:
            return Point2D(0.0, 0.0)

        for handle in self.handles.values():
            handle.position = Point2D(
                handle.position.x - center.x,
                handle.position.y - center.y,
            )
        self.rebuild_loops()
        return center

    def calculate_gross_area(self) -> float:
        """Return sum of valid outer loop areas in mm²."""
        return sum(lp.calculate_area() for lp in self.loops if lp.is_valid and not lp.is_hole)

    def calculate_hole_area(self) -> float:
        """Return sum of valid cutout/hole areas in mm²."""
        return sum(lp.calculate_area() for lp in self.loops if lp.is_valid and lp.is_hole)

    def calculate_net_area(self) -> float:
        """Return net usable area in mm² (outer areas minus enclosed holes)."""
        return max(0.0, self.calculate_gross_area() - self.calculate_hole_area())

    def calculate_net_area_m2(self) -> float:
        """Return net usable area in square meters (m²)."""
        return self.calculate_net_area() / MM2_PER_M2

    def calculate_net_area_sqft(self) -> float:
        """Return net usable area in square feet (sq ft)."""
        return self.calculate_net_area_m2() * SQFT_PER_M2

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """Serialize document to a JSON-compatible dictionary."""
        return {
            "schema_version": 1,
            "name": self.name,
            "metadata": dict(self.metadata),
            "handles": [h.to_dict() for h in self.handles.values()],
            "segments": [s.to_dict() for s in self.segments.values()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SpaceDocument:
        """Reconstruct a ``SpaceDocument`` from a serialized dictionary."""
        doc = cls(
            name=str(data.get("name", "Untitled Space")),
            metadata=dict(data.get("metadata", {})),
        )
        for raw_h in data.get("handles", []):
            h = Handle.from_dict(raw_h)
            h.connected_segment_ids.clear()
            doc.handles[h.id] = h

        for raw_s in data.get("segments", []):
            s = Segment.from_dict(raw_s)
            if s.handle_a_id in doc.handles and s.handle_b_id in doc.handles:
                doc.segments[s.id] = s
                doc.handles[s.handle_a_id].connected_segment_ids.append(s.id)
                doc.handles[s.handle_b_id].connected_segment_ids.append(s.id)

        doc.rebuild_loops()
        return doc

    def restore_from_dict(self, data: dict[str, Any]) -> None:
        """Replace in-memory document contents in-place from a snapshot dictionary."""
        rebuilt = SpaceDocument.from_dict(data)
        self.name = rebuilt.name
        self.metadata = rebuilt.metadata
        self.handles = rebuilt.handles
        self.segments = rebuilt.segments
        self.loops = rebuilt.loops

    def save_to_file(self, path: Path, *, normalize: bool = True) -> None:
        """Normalize to bounding-box center and persist as formatted JSON."""
        if normalize:
            self.normalize_to_bbox_center()
        self.metadata["modified_at"] = datetime.now(UTC).isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load_from_file(cls, path: Path) -> SpaceDocument:
        """Load a ``SpaceDocument`` from a JSON file on disk."""
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            msg = f"Space file must contain a JSON object: {path}"
            raise ValueError(msg)
        return cls.from_dict(raw)
