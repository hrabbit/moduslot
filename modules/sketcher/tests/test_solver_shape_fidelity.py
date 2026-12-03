"""Tests verifying faithful circuit shape and multi-scale closed-loop generation."""

from __future__ import annotations

import math

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import (
    CLOSURE_ANGLE_TOLERANCE_DEG,
    CLOSURE_GAP_TOLERANCE_MM,
    DiscreteTrackSolver,
    _bbox_extents,
)


def _make_stadium_oval(
    straight_mm: float = 700.0,
    radius_mm: float = 292.0,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(24):
        pts.append((straight_mm * (i / 24.0), 0.0))
    for i in range(36):
        ang = -math.pi / 2.0 + math.pi * (i / 36.0)
        pts.append((straight_mm + radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang)))
    for i in range(24):
        pts.append((straight_mm * (1.0 - i / 24.0), 2.0 * radius_mm))
    for i in range(36):
        ang = math.pi / 2.0 + math.pi * (i / 36.0)
        pts.append((radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang)))
    return pts


def _make_rounded_rectangle(
    width_straight: float = 700.0,
    height_straight: float = 350.0,
    corner_radius: float = 292.0,
) -> list[tuple[float, float]]:
    """Generate a smooth closed 4-corner rounded rectangle (squarish loop)."""
    pts: list[tuple[float, float]] = []
    # Bottom straight
    for i in range(16):
        pts.append((width_straight * (i / 16.0), 0.0))
    # Bottom-right 90° corner
    for i in range(18):
        ang = -math.pi / 2.0 + (math.pi / 2.0) * (i / 18.0)
        pts.append(
            (
                width_straight + corner_radius * math.cos(ang),
                corner_radius + corner_radius * math.sin(ang),
            )
        )
    # Right straight
    for i in range(12):
        pts.append((width_straight + corner_radius, corner_radius + height_straight * (i / 12.0)))
    # Top-right 90° corner
    for i in range(18):
        ang = (math.pi / 2.0) * (i / 18.0)
        pts.append(
            (
                width_straight + corner_radius * math.cos(ang),
                corner_radius + height_straight + corner_radius * math.sin(ang),
            )
        )
    # Top straight
    for i in range(16):
        pts.append((width_straight * (1.0 - i / 16.0), 2.0 * corner_radius + height_straight))
    # Top-left 90° corner
    for i in range(18):
        ang = math.pi / 2.0 + (math.pi / 2.0) * (i / 18.0)
        pts.append(
            (
                corner_radius * math.cos(ang),
                corner_radius + height_straight + corner_radius * math.sin(ang),
            )
        )
    # Left straight
    for i in range(12):
        pts.append((-corner_radius, corner_radius + height_straight * (1.0 - i / 12.0)))
    # Bottom-left 90° corner
    for i in range(18):
        ang = math.pi + (math.pi / 2.0) * (i / 18.0)
        pts.append((corner_radius * math.cos(ang), corner_radius + corner_radius * math.sin(ang)))
    return pts


def test_oval_and_squarish_loop_shape_fidelity() -> None:
    """Standard oval & 4-corner loop preserve corner count, aspect ratio, and <= 60mm dev."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    solver = DiscreteTrackSolver()

    for shape_pts, expected_corners in (
        (_make_stadium_oval(700.0, 292.0), 2),
        (_make_rounded_rectangle(700.0, 350.0, 292.0), 4),
    ):
        result = solver.snap(
            shape_pts,
            system_id="scalextric_sport_132",
            closed=True,
            parts_engine=parts_engine,
        )
        assert result.success is True
        assert result.is_closed is True
        assert result.track_set is not None
        assert result.gap_mm <= CLOSURE_GAP_TOLERANCE_MM
        assert result.angle_deflection_deg <= CLOSURE_ANGLE_TOLERANCE_DEG
        assert result.mean_deviation_mm <= 60.0

        curve_sectors = [s for s in result.segments if s.kind == "curve"]
        assert len(curve_sectors) == expected_corners

        s_min_x, s_min_y, s_max_x, s_max_y = _bbox_extents(shape_pts)
        sk_aspect = (s_max_x - s_min_x) / max(1.0, s_max_y - s_min_y)
        track_pts = DiscreteTrackSolver._piece_chain_sample_points(result.pieces)
        t_min_x, t_min_y, t_max_x, t_max_y = _bbox_extents(track_pts)
        tr_aspect = (t_max_x - t_min_x) / max(1.0, t_max_y - t_min_y)
        assert abs(tr_aspect - sk_aspect) / sk_aspect <= 0.25


@pytest.mark.parametrize(
    ("system_id", "straight_mm", "radius_mm"),
    [
        ("scalextric_sport_132", 700.0, 292.0),
        ("carrera_standard_124_132", 690.0, 446.0),
        ("afx_ho_164", 762.0, 304.8),
    ],
)
def test_multi_scale_closed_circuit_generation(
    system_id: str,
    straight_mm: float,
    radius_mm: float,
) -> None:
    """Scalextric 1:32, Carrera Digital 132, and Tomy AFX HO 1:64 all generate closed loops."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    solver = DiscreteTrackSolver()

    oval = _make_stadium_oval(straight_mm=straight_mm, radius_mm=radius_mm)
    result = solver.snap(
        oval,
        system_id=system_id,
        closed=True,
        parts_engine=parts_engine,
    )
    assert result.success is True
    assert result.is_closed is True
    assert result.track_set is not None
    assert result.gap_mm <= CLOSURE_GAP_TOLERANCE_MM
    assert result.angle_deflection_deg <= CLOSURE_ANGLE_TOLERANCE_DEG
    assert len(result.pieces) >= 6
    assert all(p.lane_count == 2 for p in result.pieces)
