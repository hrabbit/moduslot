"""Tests for Sectional & ContinuousChain solvers, 2-lane rule, closure gate, and QThread."""

from __future__ import annotations

import math

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.solver import (
    STRATEGY_CONTINUOUS,
    STRATEGY_SECTIONAL,
    ContinuousChainSolver,
    SectionalSolver,
    SolverWorker,
    create_solver,
    extract_2lane_catalog_parts,
)
from modules.sketcher.solver.base import _make_curve_def, _make_straight_def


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


def test_universal_2lane_rule_excludes_single_and_multi_lane_parts() -> None:
    """Single-lane parts (C7016, C7017) and 3+/4-lane parts are strictly banned."""
    pm = PartsManagerEngine()
    pm.reload_catalog()
    specs = extract_2lane_catalog_parts("scalextric_sport_132", parts_engine=pm)
    skus = {s.part_number for s in specs}
    assert "C7016 (CC)" not in skus
    assert "C7017" not in skus
    assert all(s.lane_count == 2 for s in specs)


@pytest.mark.parametrize("strategy", [STRATEGY_SECTIONAL, STRATEGY_CONTINUOUS])
def test_dual_solvers_generate_closed_2lane_circuits_and_report_progress(strategy: str) -> None:
    """Both Sectional and ContinuousChain solvers produce closed 2-lane loops with progress."""
    pm = PartsManagerEngine()
    pm.reload_catalog()
    solver = create_solver(strategy=strategy)
    progress_events: list[tuple[int, str]] = []

    oval = _make_oval(straight_mm=700.0, radius_mm=292.0)
    result = solver.solve(
        oval,
        system_id="scalextric_sport_132",
        parts_engine=pm,
        progress_callback=lambda pct, msg: progress_events.append((pct, msg)),
    )

    assert result.success is True
    assert result.is_closed is True
    assert result.gap_mm <= 15.0
    assert result.angle_deflection_deg <= 5.0
    assert len(result.pieces) >= 6
    assert all(p.lane_count == 2 for p in result.pieces)
    assert len(result.bom) >= 2
    assert len(progress_events) >= 2
    assert progress_events[-1][0] == 100


def test_strict_closed_circuit_invariant_rejects_uncloseable_loop() -> None:
    """Uncloseable coarse-catalog sketch returns success=False, 0 pieces, and gap metrics."""
    coarse = [
        _make_straight_def("S350", "Straight 350", 350.0, 156.0, "Scalextric", "coarse"),
        _make_curve_def("C90", "Curve 90", 292.0, 90.0, 156.0, "Scalextric", "coarse"),
    ]
    skewed = [
        (0.0, 0.0),
        (520.0, 0.0),
        (980.0, 140.0),
        (1140.0, 510.0),
        (820.0, 790.0),
        (430.0, 620.0),
        (210.0, 810.0),
        (-160.0, 420.0),
    ]
    solver = SectionalSolver()
    result = solver.solve(skewed, system_id="coarse", raw_parts=coarse)
    assert result.success is False
    assert result.is_closed is False
    assert result.pieces == []
    assert result.bom == []
    assert result.failure_reason is not None


def test_solver_worker_runs_asynchronously_on_qthread(qtbot: QtBot) -> None:
    """SolverWorker executes off the main GUI thread and emits progress and solution_ready."""
    pm = PartsManagerEngine()
    pm.reload_catalog()
    worker = SolverWorker(
        solver=SectionalSolver(),
        stroke_points=_make_oval(straight_mm=762.0, radius_mm=209.55),
        system_id="afx_ho_164",
        parts_engine=pm,
    )
    progress: list[int] = []
    results: list[object] = []
    worker.progress_changed.connect(lambda pct, _msg: progress.append(pct))
    worker.solution_ready.connect(results.append)

    worker.start()
    qtbot.waitUntil(lambda: len(results) == 1, timeout=5000)
    worker.wait(2000)

    assert len(progress) >= 1
    res = results[0]
    assert getattr(res, "success", False) is True
    assert getattr(res, "is_closed", False) is True
    assert isinstance(ContinuousChainSolver(), ContinuousChainSolver)

    # Exercise fallback catalog extraction for all 4 brands without parts_engine
    for sys_id in ("afx_ho_164", "carrera_go", "carrera_standard_124_132", "scalextric_sport_132"):
        fb = extract_2lane_catalog_parts(sys_id, parts_engine=None)
        assert len(fb) >= 6
        assert all(s.lane_count == 2 for s in fb)

    # Exercise dock failure display & clear_track_metrics
    from modules.sketcher.dock import SketcherPropertiesDock

    dock = SketcherPropertiesDock()
    qtbot.addWidget(dock)
    failed = SectionalSolver().solve([(0.0, 0.0), (10.0, 0.0)], system_id="scalextric_sport_132")
    assert failed.success is False
    dock.update_from_result(failed)
    assert dock.alert_banner.isVisibleTo(dock) is True
    assert dock.btn_export_designer.isEnabled() is False
    dock.update_from_result(None)
    assert dock.alert_banner.isVisibleTo(dock) is False
