"""Regression tests reproducing bug044_A/B/C with ContinuousChainSolver."""

from __future__ import annotations

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import ContinuousChainSolver


def _bug044_stroke() -> list[tuple[float, float]]:
    """Approximate 5.29 m drawn loop from bug044_A/B/C inside a 2400 x 1200 mm space.

    Features a slightly tilted top straightaway, vertical right and left ends, and a
    shallow bottom bump/chicane.
    """
    return [
        (-560.0, -470.0),
        (-280.0, -445.0),
        (50.0, -405.0),
        (380.0, -365.0),
        (680.0, -320.0),
        (860.0, -240.0),
        (930.0, -80.0),
        (940.0, 140.0),
        (900.0, 320.0),
        (800.0, 410.0),
        (540.0, 420.0),
        (220.0, 405.0),
        (-40.0, 355.0),
        (-260.0, 275.0),
        (-480.0, 315.0),
        (-740.0, 320.0),
        (-920.0, 250.0),
        (-1020.0, 90.0),
        (-1030.0, -140.0),
        (-970.0, -340.0),
        (-810.0, -440.0),
    ]


def test_afx_continuous_solver_closes_bug044_c_with_zero_angle_error() -> None:
    """ContinuousChainSolver closes bug044_C under Tomy AFX with Δθ == 0.0° and Δd <= 12 mm."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    solver = ContinuousChainSolver()
    result = solver.solve(
        _bug044_stroke(),
        system_id="afx_ho_164",
        parts_engine=pm,
    )

    assert solver.angular_quantum == pytest.approx(45.0)
    assert result.success is True
    assert result.is_closed is True
    assert result.angle_deflection_deg == pytest.approx(0.0, abs=0.1)
    assert result.gap_mm <= 12.0
    assert len(result.pieces) > 0
    assert all(p.part_number.startswith("AFX-") for p in result.pieces)
    assert all(p.lane_count == 2 for p in result.pieces)


@pytest.mark.parametrize(
    "system_id",
    ["scalextric_sport_132", "carrera_standard_124_132"],
)
def test_continuous_solver_non_regression_scalextric_and_carrera(system_id: str) -> None:
    """Scalextric Sport (bug044_A) and Carrera Digital 124/132 (bug044_B) remain closed."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    solver = ContinuousChainSolver()
    result = solver.solve(
        _bug044_stroke(),
        system_id=system_id,
        parts_engine=pm,
    )

    assert result.success is True
    assert result.is_closed is True
    assert result.angle_deflection_deg <= 5.0
    assert result.gap_mm <= 15.0
    assert len(result.pieces) > 0
    assert all(p.lane_count == 2 for p in result.pieces)


def test_continuous_solver_radius_substitution_and_straight_refinement() -> None:
    """Radius & straight refinement closes a mismatched 0-deg seed plan."""
    from modules.sketcher.solver.base import evaluate_chain_closure, extract_2lane_catalog_parts

    pm = PartsManagerEngine()
    pm.reload_catalog()
    specs = extract_2lane_catalog_parts("afx_ho_164", parts_engine=pm)
    by_sku = {s.part_number: s for s in specs}
    straights = [s for s in specs if s.is_straight]
    curves = [s for s in specs if not s.is_straight and s.radius_mm is not None]

    # Build an AFX oval with 1 mismatched straight (15" top vs 9" bottom) + 1 mismatched 6" curve
    c9 = by_sku["AFX-70603"]
    c6 = by_sku["AFX-70606"]
    s15 = by_sku["AFX-70600"]
    s9 = by_sku["AFX-70601"]
    mismatched_plan = [
        (s15, False),
        (c9, False),
        (c9, False),
        (c9, False),
        (c9, False),
        (s9, False),
        (c9, False),
        (c9, False),
        (c9, False),
        (c6, False),
    ]
    g_before, a_before = evaluate_chain_closure(mismatched_plan, (0.0, 0.0), 0.0)
    assert g_before > 50.0
    assert a_before == pytest.approx(0.0, abs=0.1)

    solver = ContinuousChainSolver()
    refined = solver._refine_with_radius_substitution(
        mismatched_plan, straights, curves, (0.0, 0.0), 0.0
    )
    assert refined is not None
    g_after, a_after = evaluate_chain_closure(refined, (0.0, 0.0), 0.0)
    assert g_after <= solver.max_gap_mm
    assert a_after == pytest.approx(0.0, abs=0.1)
