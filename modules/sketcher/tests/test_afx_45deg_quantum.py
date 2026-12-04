"""Tests verifying catalog angular quantum GCD detection and terminal closure gate."""

from __future__ import annotations

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import (
    ContinuousChainSolver,
    SectionalSolver,
    SolverResult,
    SolverWorker,
    compute_angular_quantum,
)


def test_catalog_angular_quantum_detection_across_systems() -> None:
    """AFX HO resolves 45.0 deg, Scalextric Sport 22.5 deg, and Carrera 124/132 15.0 deg."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    solver = SectionalSolver()
    assert solver.detect_angular_quantum("afx_ho_164", parts_engine=pm) == pytest.approx(45.0)
    assert solver.angular_quantum == pytest.approx(45.0)

    assert solver.detect_angular_quantum("scalextric_sport_132", parts_engine=pm) == pytest.approx(
        22.5
    )
    assert solver.detect_angular_quantum(
        "carrera_standard_124_132", parts_engine=pm
    ) == pytest.approx(15.0)
    assert compute_angular_quantum([]) == 45.0


def test_solver_worker_terminal_closure_gate_rejects_45deg_open_result(qtbot: QtBot) -> None:
    """SolverWorker strictly rejects any candidate with Δθ = 45° or Δd > 15 mm."""

    class _LeakySolver(ContinuousChainSolver):
        def solve(self, *_args: object, **_kwargs: object) -> SolverResult:
            return SolverResult(
                success=True,
                is_closed=True,
                pieces=[],
                bom=[],
                gap_mm=10.5,
                angle_deflection_deg=45.0,
                fitted_length_mm=5000.0,
                sketch_length_mm=5290.0,
                mean_deviation_mm=10.0,
                system_id="afx_ho_164",
                brand="Tomy AFX",
                strategy="continuous",
            )

    worker = SolverWorker(
        solver=_LeakySolver(),
        stroke_points=[(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)],
        system_id="afx_ho_164",
    )
    results: list[SolverResult] = []
    worker.solution_ready.connect(results.append)
    worker.start()
    qtbot.waitUntil(lambda: len(results) == 1, timeout=3000)
    worker.wait(2000)

    assert results[0].success is False
    assert results[0].is_closed is False
    assert results[0].pieces == []
    assert results[0].failure_reason is not None
    assert "45.0°" in results[0].failure_reason
