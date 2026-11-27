"""Unit tests for Spaces topology rules, welding, subdivision, dissolve, and hard delete."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument


def _build_rectangle(doc: SpaceDocument) -> tuple[list[str], list[str]]:
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(1000.0, 0.0))
    h3 = doc.add_handle(Point2D(1000.0, 600.0))
    h4 = doc.add_handle(Point2D(0.0, 600.0))
    s1 = doc.add_segment(h1.id, h2.id)
    s2 = doc.add_segment(h2.id, h3.id)
    s3 = doc.add_segment(h3.id, h4.id)
    s4 = doc.add_segment(h4.id, h1.id)
    return [h1.id, h2.id, h3.id, h4.id], [s1.id, s2.id, s3.id, s4.id]


def test_max_degree_two_topology_rule() -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(100.0, 0.0))
    h3 = doc.add_handle(Point2D(0.0, 100.0))
    h4 = doc.add_handle(Point2D(-100.0, 0.0))

    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h1.id, h3.id)
    assert h1.degree == 2
    assert not h1.can_connect()

    # T-junction / 3rd connection must be rejected
    with pytest.raises(ValueError, match="max 2"):
        doc.add_segment(h1.id, h4.id)

    # Self-loop must be rejected
    with pytest.raises(ValueError, match="itself"):
        doc.add_segment(h4.id, h4.id)

    # Duplicate straight segment between two degree-1 handles must be rejected
    h5 = doc.add_handle(Point2D(200.0, 200.0))
    h6 = doc.add_handle(Point2D(300.0, 200.0))
    doc.add_segment(h5.id, h6.id)
    with pytest.raises(ValueError, match="already exists"):
        doc.add_segment(h6.id, h5.id)


def test_handle_welding_valid_and_rejected() -> None:
    doc = SpaceDocument()
    # Open 3-segment chain: h1-h2-h3-h4; weld h4 into h1 to close loop
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(500.0, 0.0))
    h3 = doc.add_handle(Point2D(500.0, 500.0))
    h4 = doc.add_handle(Point2D(10.0, 10.0))
    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)

    assert len(doc.loops) == 1
    assert not doc.loops[0].is_closed
    assert doc.can_weld(h4.id, h1.id)

    welded = doc.weld_handles(h4.id, h1.id)
    assert welded.id == h1.id
    assert h4.id not in doc.handles
    assert h1.degree == 2
    assert len(doc.loops) == 1
    assert doc.loops[0].is_closed
    assert doc.loops[0].is_valid

    # Welding a degree-2 handle onto another degree-2 handle that doesn't share an edge fails
    h5 = doc.add_handle(Point2D(1000.0, 0.0))
    h6 = doc.add_handle(Point2D(1200.0, 0.0))
    h7 = doc.add_handle(Point2D(1100.0, 200.0))
    doc.add_segment(h5.id, h6.id)
    doc.add_segment(h6.id, h7.id)
    assert not doc.can_weld(h6.id, h1.id)
    with pytest.raises(ValueError, match="exceed 2"):
        doc.weld_handles(h6.id, h1.id)


def test_segment_subdivision_split() -> None:
    doc = SpaceDocument()
    _handles, segments = _build_rectangle(doc)
    assert len(doc.handles) == 4
    assert len(doc.segments) == 4

    new_h, seg_a, seg_b = doc.split_segment(segments[0], Point2D(500.0, 0.0))
    assert new_h.id in doc.handles
    assert new_h.degree == 2
    assert segments[0] not in doc.segments
    assert seg_a.id in doc.segments
    assert seg_b.id in doc.segments
    assert len(doc.handles) == 5
    assert len(doc.segments) == 5
    assert doc.loops[0].is_closed
    assert doc.loops[0].is_valid


def test_dissolve_vs_hard_delete_vs_delete_segment() -> None:
    doc = SpaceDocument()
    handles, segments = _build_rectangle(doc)

    # Dissolve one corner of rectangle -> becomes closed valid triangle
    bridged = doc.dissolve_handle(handles[1])
    assert bridged is not None
    assert handles[1] not in doc.handles
    assert len(doc.handles) == 3
    assert len(doc.segments) == 3
    assert doc.loops[0].is_closed
    assert doc.loops[0].is_valid

    # Hard-delete a handle -> removes handle & connected segments, opening boundary
    removed = doc.hard_delete_handle(handles[0])
    assert len(removed) == 2
    assert handles[0] not in doc.handles
    assert len(doc.segments) == 1
    assert not doc.loops[0].is_closed
    assert not doc.loops[0].is_valid

    # Delete remaining segment -> preserves endpoint handles
    rem_seg_id = next(iter(doc.segments.keys()))
    assert doc.delete_segment(rem_seg_id) is True
    assert len(doc.segments) == 0
    assert len(doc.handles) == 2
    assert doc.delete_segment("nonexistent") is False


def test_self_intersecting_bowtie_marked_invalid() -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(500.0, 500.0))
    h3 = doc.add_handle(Point2D(500.0, 0.0))
    h4 = doc.add_handle(Point2D(0.0, 500.0))
    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)
    doc.add_segment(h4.id, h1.id)

    assert len(doc.loops) == 1
    assert doc.loops[0].is_closed is True
    assert doc.loops[0].is_self_intersecting is True
    assert doc.loops[0].is_valid is False


def test_save_and_load_roundtrip_with_normalization(tmp_path: Path) -> None:
    doc = SpaceDocument(name="Workshop Table")
    h1 = doc.add_handle(Point2D(200.0, 200.0))
    h2 = doc.add_handle(Point2D(1200.0, 200.0))
    h3 = doc.add_handle(Point2D(1200.0, 800.0))
    h4 = doc.add_handle(Point2D(200.0, 800.0))
    s1 = doc.add_segment(h1.id, h2.id, is_curve=True, bow_offset=80.0)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)
    doc.add_segment(h4.id, h1.id)

    file_path = tmp_path / "workshop.json"
    doc.save_to_file(file_path, normalize=True)
    assert file_path.is_file()

    loaded = SpaceDocument.load_from_file(file_path)
    assert loaded.name == "Workshop Table"
    assert len(loaded.handles) == 4
    assert len(loaded.segments) == 4
    assert loaded.segments[s1.id].is_curve is True
    assert loaded.segments[s1.id].bow_offset == pytest.approx(80.0)
    min_pt, max_pt = loaded.bounding_box()
    assert (min_pt.x + max_pt.x) * 0.5 == pytest.approx(0.0, abs=1e-5)
    assert (min_pt.y + max_pt.y) * 0.5 == pytest.approx(0.0, abs=1e-5)
