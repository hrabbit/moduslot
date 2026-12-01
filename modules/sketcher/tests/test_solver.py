"""Tests for curvature profiling, catalog radius binning, and discrete loop closure solving."""

from __future__ import annotations

import math

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import (
    CLOSURE_ANGLE_TOLERANCE_DEG,
    CLOSURE_GAP_TOLERANCE_MM,
    DiscreteTrackSolver,
    _make_default_curve_def,
    _make_default_straight_def,
)


def _generate_synthetic_oval_spline(
    straight_len_mm: float = 700.0,
    radius_mm: float = 292.0,
    samples_per_straight: int = 36,
    samples_per_arc: int = 48,
) -> list[tuple[float, float]]:
    """Generate a smooth closed CCW stadium oval spline in millimeters."""
    pts: list[tuple[float, float]] = []
    # Bottom straight: (0, 0) -> (straight_len, 0)
    for i in range(samples_per_straight):
        t = i / samples_per_straight
        pts.append((straight_len_mm * t, 0.0))
    # Right semicircle: center=(straight_len, radius), angle -pi/2 -> +pi/2
    for i in range(samples_per_arc):
        ang = -math.pi / 2.0 + math.pi * (i / samples_per_arc)
        pts.append(
            (straight_len_mm + radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang))
        )
    # Top straight: (straight_len, 2*radius) -> (0, 2*radius)
    for i in range(samples_per_straight):
        t = i / samples_per_straight
        pts.append((straight_len_mm * (1.0 - t), 2.0 * radius_mm))
    # Left semicircle: center=(0, radius), angle +pi/2 -> 3*pi/2
    for i in range(samples_per_arc):
        ang = math.pi / 2.0 + math.pi * (i / samples_per_arc)
        pts.append((radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang)))
    return pts


def test_curvature_profiling_distinguishes_straights_and_curves() -> None:
    solver = DiscreteTrackSolver()
    oval = _generate_synthetic_oval_spline(straight_len_mm=700.0, radius_mm=292.0)
    resampled = solver.resample_spline(oval, closed=True)
    samples = solver.compute_curvature_profile(resampled, closed=True)
    segments = solver.classify_segments(samples, closed=True)

    straights = [s for s in segments if s.kind == "straight"]
    curves = [s for s in segments if s.kind == "curve"]

    assert len(straights) == 2
    assert len(curves) == 2
    for seg in curves:
        assert seg.mean_radius_mm is not None
        assert abs(seg.mean_radius_mm - 292.0) < 40.0
        assert abs(seg.sweep_deg - 180.0) < 25.0


def test_radius_binning_maps_continuous_radius_to_nearest_catalog_radius() -> None:
    radii = [136.0, 292.0, 448.0, 604.0]
    assert DiscreteTrackSolver.bin_curve_radius(312.0, radii) == 292.0
    assert DiscreteTrackSolver.bin_curve_radius(150.0, radii) == 136.0
    assert DiscreteTrackSolver.bin_curve_radius(465.0, radii) == 448.0
    assert DiscreteTrackSolver.bin_curve_radius(590.0, radii) == 604.0


def test_synthetic_oval_resolves_to_two_straightaways_and_four_r2_90_curves() -> None:
    """Synthetic R2 oval resolves to 2 straightaways and four R2 90° curves with closed loop."""
    catalog_with_r2_90 = [
        _make_default_straight_def("C8205", "Standard Straight 350mm", 350.0),
        _make_default_straight_def("C8207", "Half Straight 175mm", 175.0),
        _make_default_straight_def("C8200", "Quarter Straight 87.5mm", 87.5),
        _make_default_curve_def("R1_90", "Radius 1 Curve 90°", 136.0, 90.0),
        _make_default_curve_def("R2_90", "Radius 2 Curve 90°", 292.0, 90.0),
        _make_default_curve_def("R3_45", "Radius 3 Curve 45°", 448.0, 45.0),
    ]
    solver = DiscreteTrackSolver()
    oval = _generate_synthetic_oval_spline(straight_len_mm=700.0, radius_mm=292.0)
    result = solver.solve_layout(oval, closed=True, raw_parts=catalog_with_r2_90)

    assert result.is_closed is True
    assert result.gap_mm <= CLOSURE_GAP_TOLERANCE_MM
    assert result.angle_deflection_deg <= CLOSURE_ANGLE_TOLERANCE_DEG

    r2_curves = [p for p in result.pieces if p.part_number == "R2_90"]
    straights = [p for p in result.pieces if p.part_number == "C8205"]
    assert len(r2_curves) == 4
    assert len(straights) == 4  # Two 700mm straightaways = 2 x 2 Standard 350mm straights
    assert len(result.bom) == 2


def test_solver_with_real_parts_manager_catalog_closes_oval() -> None:
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()

    solver = DiscreteTrackSolver()
    oval = _generate_synthetic_oval_spline(straight_len_mm=700.0, radius_mm=292.0)
    result = solver.solve_layout(
        oval,
        system_id="scalextric_sport_132",
        closed=True,
        parts_engine=parts_engine,
    )

    assert result.is_closed is True
    assert result.gap_mm <= CLOSURE_GAP_TOLERANCE_MM
    assert result.angle_deflection_deg <= CLOSURE_ANGLE_TOLERANCE_DEG
    assert result.fitted_length_mm > 2500.0
    r2_curve_sweep_deg = sum(
        item.quantity * (90.0 if item.part_number == "C8529 (CF)" else 45.0)
        for item in result.bom
        if item.part_number in {"C8206 (C)", "C8529 (CF)"}
    )
    assert abs(r2_curve_sweep_deg - 360.0) < 1e-6

    payload = result.to_track_set_dict(name="Test Oval")
    assert payload["entity_type"] == "track_set"
    assert len(payload["pieces"]) == len(result.pieces)
    assert payload["metrics"]["is_closed"] is True


def test_open_path_reports_non_closed_result_and_empty_input_is_safe() -> None:
    solver = DiscreteTrackSolver()
    line = [(0.0, 0.0), (175.0, 0.0), (350.0, 0.0), (525.0, 0.0), (700.0, 0.0)]
    res = solver.solve_layout(line, closed=False)
    assert res.is_closed is False
    assert len(res.pieces) >= 1

    empty_res = solver.solve_layout([], closed=True)
    assert empty_res.pieces == []
    assert empty_res.is_closed is False


def test_clockwise_oval_and_asymmetric_loop_closure_optimization() -> None:
    """Clockwise oval flips curves and beam search closes asymmetric straightaway drafts."""
    solver = DiscreteTrackSolver()
    cw_oval = list(
        reversed(_generate_synthetic_oval_spline(straight_len_mm=700.0, radius_mm=292.0))
    )
    cw_res = solver.solve_layout(cw_oval, closed=True)
    assert cw_res.is_closed is True
    assert any(p.is_flipped for p in cw_res.pieces)

    # Asymmetric stadium (slightly stretched top straight) triggers beam search sync
    asym = [
        (0.0, 0.0),
        (350.0, 0.0),
        (700.0, 0.0),
        (992.0, 292.0),
        (750.0, 584.0),
        (350.0, 584.0),
        (0.0, 584.0),
        (-292.0, 292.0),
    ]
    asym_res = solver.solve_layout(asym, closed=True)
    assert len(asym_res.pieces) >= 6
    assert asym_res.gap_mm <= CLOSURE_GAP_TOLERANCE_MM
