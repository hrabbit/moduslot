"""Tests verifying scale conformance, space boundary clamping, and pre-solve notices."""

from __future__ import annotations

import math

from modules.sketcher.solver import (
    DiscreteTrackSolver,
    _bbox_extents,
)


def _make_oval(
    cx: float = 1200.0,
    cy: float = 600.0,
    straight_mm: float = 700.0,
    radius_mm: float = 292.0,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    x0 = cx - straight_mm * 0.5
    y0 = cy - radius_mm
    for i in range(20):
        pts.append((x0 + straight_mm * (i / 20.0), y0))
    for i in range(28):
        ang = -math.pi / 2.0 + math.pi * (i / 28.0)
        pts.append((x0 + straight_mm + radius_mm * math.cos(ang), cy + radius_mm * math.sin(ang)))
    for i in range(20):
        pts.append((x0 + straight_mm * (1.0 - i / 20.0), cy + radius_mm))
    for i in range(28):
        ang = math.pi / 2.0 + math.pi * (i / 28.0)
        pts.append((x0 + radius_mm * math.cos(ang), cy + radius_mm * math.sin(ang)))
    return pts


def test_solved_track_matches_drawn_bounding_box_within_10_percent() -> None:
    """Solved track bounding box closely matches drawn sketch (<= 10% margin) without ballooning."""
    solver = DiscreteTrackSolver()
    oval = _make_oval(cx=1200.0, cy=600.0, straight_mm=700.0, radius_mm=292.0)
    space_bounds = (0.0, 0.0, 2400.0, 1200.0)

    result = solver.snap(oval, closed=True, space_bounds=space_bounds)
    assert len(result.pieces) >= 6
    assert result.scale_notice is None

    s_min_x, s_min_y, s_max_x, s_max_y = _bbox_extents(oval)
    sketch_w = s_max_x - s_min_x
    sketch_h = s_max_y - s_min_y

    track_pts = DiscreteTrackSolver._piece_chain_sample_points(result.pieces)
    t_min_x, t_min_y, t_max_x, t_max_y = _bbox_extents(track_pts)
    track_w = t_max_x - t_min_x
    track_h = t_max_y - t_min_y

    assert abs(track_w - sketch_w) / sketch_w <= 0.10
    assert abs(track_h - sketch_h) / sketch_h <= 0.10


def test_oversized_sketch_triggers_space_conformance_notice_and_scales_to_fit() -> None:
    """Sketch exceeding table boundaries triggers pre-solve notice and scales to fit space."""
    solver = DiscreteTrackSolver()
    # Oversized oval (2800 x 1400 mm) drawn inside a 2400 x 1200 mm table
    oversized = _make_oval(cx=1200.0, cy=600.0, straight_mm=1400.0, radius_mm=650.0)
    space_bounds = (0.0, 0.0, 2400.0, 1200.0)

    result = solver.snap(oversized, closed=True, space_bounds=space_bounds)
    assert len(result.pieces) >= 6
    assert result.scale_notice is not None
    assert "exceeds table boundaries" in result.scale_notice
    assert "R1 minimum radius" not in result.scale_notice

    # Fitted track centerline stays within the 2400 x 1200 mm table footprint
    track_pts = DiscreteTrackSolver._piece_chain_sample_points(result.pieces)
    t_min_x, t_min_y, t_max_x, t_max_y = _bbox_extents(track_pts)
    assert (t_max_x - t_min_x) <= 2400.0
    assert (t_max_y - t_min_y) <= 1200.0
