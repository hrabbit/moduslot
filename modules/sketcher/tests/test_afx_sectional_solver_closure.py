"""Regression tests reproducing bug044_A/B/C with SectionalSolver."""

from __future__ import annotations

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import SectionalSolver
from modules.sketcher.tests.test_afx_continuous_solver_closure import _bug044_stroke


def test_afx_sectional_solver_closes_bug044_c_with_zero_angle_error() -> None:
    """SectionalSolver closes bug044_C under Tomy AFX with Δθ == 0.0° and Δd <= 12 mm."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    solver = SectionalSolver()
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
def test_sectional_solver_non_regression_scalextric_and_carrera(system_id: str) -> None:
    """Scalextric Sport (bug044_A) and Carrera Digital 124/132 (bug044_B) remain closed."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    solver = SectionalSolver()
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
