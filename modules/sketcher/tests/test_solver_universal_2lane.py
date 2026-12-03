"""Tests enforcing the Universal 2-Lane Invariant across all brands, systems, and scales."""

from __future__ import annotations

import math

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import (
    DiscreteTrackSolver,
    _infer_lane_count,
    _make_default_curve_def,
    _make_default_straight_def,
)


def _make_oval(straight_mm: float = 700.0, radius_mm: float = 292.0) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(20):
        pts.append((straight_mm * (i / 20.0), 0.0))
    for i in range(28):
        ang = -math.pi / 2.0 + math.pi * (i / 28.0)
        pts.append((straight_mm + radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang)))
    for i in range(20):
        pts.append((straight_mm * (1.0 - i / 20.0), 2.0 * radius_mm))
    for i in range(28):
        ang = math.pi / 2.0 + math.pi * (i / 28.0)
        pts.append((radius_mm * math.cos(ang), radius_mm + radius_mm * math.sin(ang)))
    return pts


def test_scalextric_real_catalog_excludes_single_lane_c7016_and_c7017() -> None:
    """Real PartsManager catalog must exclude single-lane C7016 (CC) and C7017 from candidates."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()

    specs = DiscreteTrackSolver.extract_catalog_parts(
        parts_engine=parts_engine,
        system_id="scalextric_sport_132",
    )
    assert len(specs) >= 4
    part_numbers = {s.part_number for s in specs}
    assert "C7016 (CC)" not in part_numbers
    assert "C7017" not in part_numbers
    assert all(s.lane_count == 2 for s in specs)

    solver = DiscreteTrackSolver()
    result = solver.snap(
        _make_oval(700.0, 292.0),
        system_id="scalextric_sport_132",
        closed=True,
        parts_engine=parts_engine,
    )
    assert len(result.pieces) >= 6
    assert all(p.lane_count == 2 for p in result.pieces)
    assert all(p.part_number not in {"C7016 (CC)", "C7017"} for p in result.pieces)


@pytest.mark.parametrize(
    "system_id",
    [
        "scalextric_sport_132",
        "carrera_standard_124_132",
        "carrera_go",
        "afx_ho_164",
    ],
)
def test_universal_2lane_invariant_across_brands_and_scales(system_id: str) -> None:
    """100% of placed pieces across Scalextric, Carrera, Carrera GO, and AFX HO are 2-lane."""
    solver = DiscreteTrackSolver()
    result = solver.snap(_make_oval(700.0, 292.0), system_id=system_id, closed=True)
    assert len(result.pieces) >= 4
    assert all(piece.lane_count == 2 for piece in result.pieces)


def test_single_lane_and_multilane_parts_strictly_filtered_from_pool() -> None:
    """Single-lane (1) and multi-lane (3, 4) parts are rejected even if injected into raw_parts."""
    single_straight = _make_default_straight_def("S1", "Single-Lane Pit Straight", 175.0, 78.0)
    single_straight["lane_count"] = 1

    four_lane_straight = _make_default_straight_def("S4", "4-Lane Grand Straight", 350.0, 312.0)
    four_lane_straight["lane_count"] = 4

    three_lane_curve = _make_default_curve_def("C3", "3-Lane Wide Curve 45°", 292.0, 45.0, 234.0)
    three_lane_curve["lane_count"] = 3

    valid_straight = _make_default_straight_def("C8205", "Standard Straight 350mm", 350.0)
    valid_curve = _make_default_curve_def("C8206 (C)", "R2 Curve 45°", 292.0, 45.0)

    assert _infer_lane_count(single_straight) == 1
    assert _infer_lane_count(four_lane_straight) == 4
    assert _infer_lane_count(three_lane_curve) == 3
    assert _infer_lane_count(valid_straight) == 2

    specs = DiscreteTrackSolver.extract_catalog_parts(
        raw_parts=[
            single_straight,
            four_lane_straight,
            three_lane_curve,
            valid_straight,
            valid_curve,
        ]
    )
    assert [s.part_number for s in specs] == ["C8205", "C8206 (C)"]
    assert all(s.lane_count == 2 for s in specs)
