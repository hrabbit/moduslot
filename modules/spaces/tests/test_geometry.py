"""Unit tests for Spaces 2D geometry, circular arcs, area, containment, and normalization."""

from __future__ import annotations

import math

import pytest

from modules.spaces.geometry import (
    Point2D,
    chord_unit_normal,
    compute_arc_geometry,
    compute_bounding_box,
    discretize_segment,
    distance_point_to_polyline,
    perpendicular_bow_offset,
    point_in_polygon,
    polygon_area,
    polygon_signed_area,
    polylines_intersect,
    project_point_to_segment,
    segments_intersect,
)
from modules.spaces.models import SpaceDocument


def test_point2d_vector_operations_and_serialization() -> None:
    p1 = Point2D(3.0, 4.0)
    p2 = Point2D(6.0, 8.0)

    assert p1.add(p2) == Point2D(9.0, 12.0)
    assert (p1 + p2) == Point2D(9.0, 12.0)
    assert p2.subtract(p1) == Point2D(3.0, 4.0)
    assert (p2 - p1) == Point2D(3.0, 4.0)
    assert (p1 * 2.0) == Point2D(6.0, 8.0)
    assert math.isclose(p1.length(), 5.0)
    assert math.isclose(p1.distance(p2), 5.0)
    assert math.isclose(p1.distance_to(p2), 5.0)
    assert math.isclose(Point2D(0.0, 0.0).angle_to(Point2D(0.0, 10.0)), 90.0)
    assert math.isclose(Point2D(0.0, 0.0).angle_to(Point2D(-10.0, 0.0)), 180.0)
    assert math.isclose(Point2D(0.0, 0.0).angle_to(Point2D(0.0, -10.0)), 270.0)

    rotated = Point2D(10.0, 0.0).rotate(90.0)
    assert math.isclose(rotated.x, 0.0, abs_tol=1e-6)
    assert math.isclose(rotated.y, 10.0, abs_tol=1e-6)

    rotated_origin = Point2D(11.0, 1.0).rotate(90.0, origin=Point2D(1.0, 1.0))
    assert math.isclose(rotated_origin.x, 1.0, abs_tol=1e-6)
    assert math.isclose(rotated_origin.y, 11.0, abs_tol=1e-6)

    assert math.isclose(Point2D(1.0, 0.0).dot(Point2D(0.0, 1.0)), 0.0)
    assert math.isclose(Point2D(1.0, 0.0).cross(Point2D(0.0, 1.0)), 1.0)
    assert p1.midpoint(p2) == Point2D(4.5, 6.0)
    assert Point2D(0.0, 0.0).normalized() == Point2D(0.0, 0.0)
    assert math.isclose(p1.normalized().length(), 1.0)

    raw = p1.to_dict()
    assert Point2D.from_dict(raw) == p1


def test_circular_arc_sagitta_radius_and_discretization() -> None:
    p_a = Point2D(0.0, 0.0)
    p_b = Point2D(200.0, 0.0)
    # Semicircle: chord=200, bow_offset=100 -> R = 100/2 + 40000/800 = 50 + 50 = 100
    arc = compute_arc_geometry(p_a, p_b, 100.0)
    assert arc is not None
    assert math.isclose(arc.radius, 100.0, rel_tol=1e-6)
    assert math.isclose(arc.center.x, 100.0, abs_tol=1e-6)
    assert math.isclose(arc.center.y, 0.0, abs_tol=1e-6)
    assert math.isclose(arc.arc_length, math.pi * 100.0, rel_tol=1e-5)
    assert math.isclose(arc.midpoint.x, 100.0, abs_tol=1e-6)
    assert math.isclose(arc.midpoint.y, 100.0, abs_tol=1e-6)

    # Negative bow flips to opposite side of chord
    neg_arc = compute_arc_geometry(p_a, p_b, -50.0)
    assert neg_arc is not None
    expected_r = 50.0 / 2.0 + (200.0 * 200.0) / (8.0 * 50.0)
    assert math.isclose(neg_arc.radius, expected_r, rel_tol=1e-6)
    assert neg_arc.midpoint.y < 0.0

    # Zero bow -> straight
    assert compute_arc_geometry(p_a, p_b, 0.0) is None
    assert discretize_segment(p_a, p_b, 0.0) == [p_a, p_b]

    poly = discretize_segment(p_a, p_b, 100.0, steps=16)
    assert len(poly) == 17
    assert poly[0] == p_a
    assert poly[-1] == p_b
    for pt in poly:
        assert math.isclose(pt.distance(arc.center), arc.radius, rel_tol=1e-5)

    # Perpendicular projection onto chord midpoint normal
    assert chord_unit_normal(p_a, p_a) == Point2D(0.0, 0.0)
    assert math.isclose(perpendicular_bow_offset(Point2D(100.0, 75.0), p_a, p_b), 75.0)
    assert math.isclose(perpendicular_bow_offset(Point2D(150.0, -40.0), p_a, p_b), -40.0)
    assert perpendicular_bow_offset(Point2D(10.0, 10.0), p_a, p_a) == 0.0


def test_intersections_containment_projection_and_area() -> None:
    # Crossing X
    assert segments_intersect(
        Point2D(0.0, 0.0),
        Point2D(10.0, 10.0),
        Point2D(0.0, 10.0),
        Point2D(10.0, 0.0),
    )
    # Disjoint parallel
    assert not segments_intersect(
        Point2D(0.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(0.0, 5.0),
        Point2D(10.0, 5.0),
    )
    # Shared endpoint is not an intersection when ignored
    assert not segments_intersect(
        Point2D(0.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(10.0, 10.0),
        ignore_shared_endpoints=True,
    )
    # Collinear fold-back IS an intersection
    assert segments_intersect(
        Point2D(0.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(5.0, 0.0),
        ignore_shared_endpoints=True,
    )
    # T-touching endpoint
    assert segments_intersect(
        Point2D(0.0, 0.0),
        Point2D(10.0, 0.0),
        Point2D(5.0, 0.0),
        Point2D(5.0, 10.0),
    )

    assert polylines_intersect(
        [Point2D(0.0, 0.0), Point2D(10.0, 10.0)],
        [Point2D(0.0, 10.0), Point2D(10.0, 0.0)],
    )
    assert not polylines_intersect([Point2D(0.0, 0.0)], [Point2D(1.0, 1.0)])

    square = [
        Point2D(0.0, 0.0),
        Point2D(1000.0, 0.0),
        Point2D(1000.0, 1000.0),
        Point2D(0.0, 1000.0),
    ]
    assert point_in_polygon(Point2D(500.0, 500.0), square) is True
    assert point_in_polygon(Point2D(1500.0, 500.0), square) is False
    assert point_in_polygon(Point2D(0.0, 0.0), [Point2D(0.0, 0.0)]) is False

    assert math.isclose(polygon_signed_area(square), 1_000_000.0)
    assert math.isclose(polygon_area(square), 1_000_000.0)
    assert polygon_signed_area([Point2D(0.0, 0.0), Point2D(1.0, 1.0)]) == 0.0

    closest, dist, t = project_point_to_segment(
        Point2D(5.0, 3.0), Point2D(0.0, 0.0), Point2D(10.0, 0.0)
    )
    assert closest == Point2D(5.0, 0.0)
    assert math.isclose(dist, 3.0)
    assert math.isclose(t, 0.5)
    assert (
        project_point_to_segment(Point2D(3.0, 4.0), Point2D(0.0, 0.0), Point2D(0.0, 0.0))[1] == 5.0
    )

    pt, d = distance_point_to_polyline(Point2D(500.0, 10.0), square)
    assert math.isclose(d, 10.0)
    assert pt == Point2D(500.0, 0.0)
    assert distance_point_to_polyline(Point2D(0.0, 0.0), [])[1] == math.inf
    assert distance_point_to_polyline(Point2D(3.0, 4.0), [Point2D(0.0, 0.0)])[1] == 5.0

    assert compute_bounding_box([]) == (Point2D(0.0, 0.0), Point2D(0.0, 0.0))
    assert compute_bounding_box(square) == (Point2D(0.0, 0.0), Point2D(1000.0, 1000.0))


def test_document_boolean_hole_area_and_bbox_normalization() -> None:
    doc = SpaceDocument(name="Test Room")
    # Outer 2000 x 1000 rectangle offset to [1000..3000] x [500..1500]
    h1 = doc.add_handle(Point2D(1000.0, 500.0))
    h2 = doc.add_handle(Point2D(3000.0, 500.0))
    h3 = doc.add_handle(Point2D(3000.0, 1500.0))
    h4 = doc.add_handle(Point2D(1000.0, 1500.0))
    doc.add_segment(h1.id, h2.id)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)
    doc.add_segment(h4.id, h1.id)

    # Inner pillar cutout 500 x 400 inside outer
    p1 = doc.add_handle(Point2D(1500.0, 700.0))
    p2 = doc.add_handle(Point2D(2000.0, 700.0))
    p3 = doc.add_handle(Point2D(2000.0, 1100.0))
    p4 = doc.add_handle(Point2D(1500.0, 1100.0))
    doc.add_segment(p1.id, p2.id)
    doc.add_segment(p2.id, p3.id)
    doc.add_segment(p3.id, p4.id)
    doc.add_segment(p4.id, p1.id)

    assert len(doc.loops) == 2
    assert sum(1 for lp in doc.loops if lp.is_valid and not lp.is_hole) == 1
    assert sum(1 for lp in doc.loops if lp.is_valid and lp.is_hole) == 1

    # Gross = 2.0 m², Hole = 0.2 m², Net = 1.8 m²
    assert math.isclose(doc.calculate_gross_area(), 2_000_000.0, rel_tol=1e-5)
    assert math.isclose(doc.calculate_hole_area(), 200_000.0, rel_tol=1e-5)
    assert math.isclose(doc.calculate_net_area(), 1_800_000.0, rel_tol=1e-5)
    assert math.isclose(doc.calculate_net_area_m2(), 1.8, rel_tol=1e-5)
    assert doc.calculate_net_area_sqft() == pytest.approx(1.8 * 10.7639104, rel=1e-4)

    # Bounding box normalization shifts bbox center (2000, 1000) -> (0, 0)
    offset = doc.normalize_to_bbox_center()
    assert math.isclose(offset.x, 2000.0, abs_tol=1e-6)
    assert math.isclose(offset.y, 1000.0, abs_tol=1e-6)
    min_pt, max_pt = doc.bounding_box()
    assert math.isclose((min_pt.x + max_pt.x) * 0.5, 0.0, abs_tol=1e-6)
    assert math.isclose((min_pt.y + max_pt.y) * 0.5, 0.0, abs_tol=1e-6)
    # Second normalization is a no-op
    assert doc.normalize_to_bbox_center() == Point2D(0.0, 0.0)
