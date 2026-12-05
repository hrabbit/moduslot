"""Tests for Sketcher non-destructive de-jitter pre-processor and tunable solver preferences."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG, SketcherSolverConfig
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.preferences_widget import SketcherPreferencesWidget
from modules.sketcher.solver.preprocessor import (
    SketcherPreprocessor,
    SystemMetrics,
    extract_system_metrics,
)
from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus


def _oval_points(
    straight_len: float = 1000.0,
    radius: float = 300.0,
    wobble_amp: float = 0.0,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    half = straight_len * 0.5
    # Bottom straight left->right with optional sinusoidal tremor
    for i in range(40):
        t = i / 40.0
        x = -half + t * straight_len
        y = -radius + wobble_amp * math.sin(t * 6.0 * math.pi)
        pts.append((x, y))
    # Right semicircle
    for i in range(24):
        ang = -math.pi * 0.5 + math.pi * i / 24.0
        pts.append((half + radius * math.cos(ang), radius * math.sin(ang)))
    # Top straight right->left with optional sinusoidal tremor
    for i in range(40):
        t = i / 40.0
        x = half - t * straight_len
        y = radius + wobble_amp * math.sin(t * 6.0 * math.pi)
        pts.append((x, y))
    # Left semicircle
    for i in range(24):
        ang = math.pi * 0.5 + math.pi * i / 24.0
        pts.append((-half + radius * math.cos(ang), radius * math.sin(ang)))
    return pts


def test_preprocessor_is_non_destructive() -> None:
    """Running SketcherPreprocessor.process never mutates the input stroke list."""
    raw = _oval_points(wobble_amp=6.0)
    snapshot = list(raw)
    metrics = SystemMetrics(
        roadbed_width_mm=156.0,
        min_curve_radius_mm=136.0,
        min_curve_sweep_deg=45.0,
    )
    cleaned = SketcherPreprocessor.process(raw, system_metrics=metrics)

    assert raw == snapshot
    assert cleaned is not raw
    assert len(cleaned) >= 4
    assert len(cleaned) < len(raw)


def test_straight_corridor_dejitter_flattens_hand_tremor() -> None:
    """A hand-wobbled straightaway (±8 mm sinusoidal tremor) collapses into a clean straight."""
    wobbled: list[tuple[float, float]] = []
    for i in range(121):
        x = i * 10.0  # 0..1200 mm
        y = 8.0 * math.sin((i / 120.0) * 16.0 * math.pi)
        wobbled.append((x, y))

    metrics = SystemMetrics(
        roadbed_width_mm=156.0,
        min_curve_radius_mm=292.0,
        min_curve_sweep_deg=45.0,
    )
    cfg = SketcherSolverConfig(
        preprocess_resample_factor=0.25,
        preprocess_rdp_scale_factor=0.20,
        preprocess_sagitta_clamp_factor=0.50,
        preprocess_collinear_merge_deg=12.0,
    )
    cleaned = SketcherPreprocessor.process(
        wobbled, system_metrics=metrics, config=cfg, closed=False
    )

    # Collapses 121 wobbled points into a clean straight segment (2-3 vertices)
    assert len(cleaned) <= 3
    assert cleaned[0][0] == pytest.approx(0.0, abs=1.0)
    assert cleaned[-1][0] == pytest.approx(1200.0, abs=1.0)


def test_hairpin_apex_is_preserved_not_collapsed_to_triangle() -> None:
    """A 180 deg hairpin (R=76.2 mm) retains rounded apex points under tight-feature protection."""
    pts: list[tuple[float, float]] = []
    # Lead-in straight (0..228.6 mm)
    for i in range(15):
        pts.append((76.2, i * 15.0))
    # 180 deg hairpin turnaround centered at (0, 228.6), R = 76.2 mm
    for i in range(25):
        theta = math.pi * i / 24.0
        pts.append((76.2 * math.cos(theta), 228.6 + 76.2 * math.sin(theta)))
    # Return straight (228.6..0 mm)
    for i in range(1, 16):
        pts.append((-76.2, 228.6 - i * 15.0))

    metrics = SystemMetrics(
        roadbed_width_mm=76.2,
        min_curve_radius_mm=133.35,
        min_curve_sweep_deg=45.0,
    )
    cleaned = SketcherPreprocessor.process(pts, system_metrics=metrics, closed=False)

    # Count vertices along the semicircular hairpin cap (y >= 228.0)
    apex_pts = [p for p in cleaned if p[1] >= 228.0]
    assert len(apex_pts) >= 5
    assert max(p[1] for p in apex_pts) >= 295.0


def test_chicane_inflection_midpoint_is_pinned_and_not_flattened() -> None:
    """A small-offset chicane (>= 12 deg opposing turns) pins its inflection and survives RDP."""
    pts: list[tuple[float, float]] = []
    # Entry straight
    for i in range(10):
        pts.append((0.0, i * 15.0))
    # Cubic Bezier S-bend diverting +76.2 mm over y in [150, 350]
    p0, p1, p2, p3 = (0.0, 150.0), (0.0, 250.0), (76.2, 250.0), (76.2, 350.0)
    for i in range(1, 21):
        t = i / 20.0
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    # Exit straight
    for i in range(1, 11):
        pts.append((76.2, 350.0 + i * 15.0))

    metrics = SystemMetrics(
        roadbed_width_mm=76.2,
        min_curve_radius_mm=133.35,
        min_curve_sweep_deg=45.0,
    )
    cleaned = SketcherPreprocessor.process(pts, system_metrics=metrics, closed=False)

    # Must preserve intermediate S-bend vertices (not collapse to 2 endpoints)
    interior = [p for p in cleaned if 140.0 <= p[1] <= 360.0]
    assert len(interior) >= 3
    xs = [p[0] for p in cleaned]
    assert min(xs) == pytest.approx(0.0, abs=2.0)
    assert max(xs) == pytest.approx(76.2, abs=2.0)


def test_preferences_widget_round_trip_reset_and_live_solver_pickup(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """SketcherPreferencesWidget loads, persists, resets all 12 thresholds, and updates solvers."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()

    widget = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(widget)

    # Modify all 12 new threshold controls
    widget.resample_factor_spin.setValue(0.40)
    widget.rdp_scale_spin.setValue(0.30)
    widget.sagitta_clamp_spin.setValue(0.50)
    widget.collinear_merge_spin.setValue(18.0)
    widget.corner_low_spin.setValue(15.0)
    widget.corner_high_spin.setValue(28.0)
    widget.corner_tol_mult_spin.setValue(0.45)
    widget.chicane_inflection_spin.setValue(16.0)
    widget.max_length_dev_spin.setValue(60)
    widget.enforce_space_boundary_checkbox.setChecked(False)
    widget.max_gap_spin.setValue(22.0)
    widget.max_angle_gap_spin.setValue(8.5)

    saved = widget.save_settings()
    assert saved["preprocess_resample_factor"] == pytest.approx(0.40)
    assert saved["preprocess_rdp_scale_factor"] == pytest.approx(0.30)
    assert saved["preprocess_sagitta_clamp_factor"] == pytest.approx(0.50)
    assert saved["preprocess_collinear_merge_deg"] == pytest.approx(18.0)
    assert saved["preprocess_corner_low_deg"] == pytest.approx(15.0)
    assert saved["preprocess_corner_high_deg"] == pytest.approx(28.0)
    assert saved["preprocess_corner_tol_mult"] == pytest.approx(0.45)
    assert saved["preprocess_chicane_inflection_deg"] == pytest.approx(16.0)
    assert saved["solver_max_length_deviation_pct"] == 60
    assert saved["solver_enforce_space_boundary"] is False
    assert saved["solver_max_gap_mm"] == pytest.approx(22.0)
    assert saved["solver_max_angle_gap_deg"] == pytest.approx(8.5)

    # Fresh widget reads persisted values from ConfigManager
    reloaded = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(reloaded)
    assert reloaded.resample_factor_spin.value() == pytest.approx(0.40)
    assert reloaded.max_length_dev_spin.value() == 60
    assert reloaded.enforce_space_boundary_checkbox.isChecked() is False
    assert reloaded.max_gap_spin.value() == pytest.approx(22.0)
    assert reloaded.max_angle_gap_spin.value() == pytest.approx(8.5)

    # SketcherEngine.build_solver() picks up updated thresholds live
    pm = PartsManagerEngine(user_parts_dir=tmp_path / "user_parts")
    pm.reload_catalog()
    engine = SketcherEngine(parts_engine=pm, config_manager=cfg)
    solver = engine.build_solver("sectional")
    assert solver.max_gap_mm == pytest.approx(22.0)
    assert solver.max_angle_deg == pytest.approx(8.5)
    assert solver.solver_config.solver_max_length_deviation_pct == 60
    assert solver.solver_config.solver_enforce_space_boundary is False
    assert solver.solver_config.preprocess_resample_factor == pytest.approx(0.40)

    # Clicking Reset to Defaults restores all defaults immediately
    reloaded.reset_defaults_btn.click()
    assert reloaded.resample_factor_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["preprocess_resample_factor"]
    )
    assert reloaded.rdp_scale_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["preprocess_rdp_scale_factor"]
    )
    assert (
        reloaded.max_length_dev_spin.value()
        == (DEFAULT_SKETCHER_CONFIG["solver_max_length_deviation_pct"])
    )
    assert reloaded.enforce_space_boundary_checkbox.isChecked() is True
    assert reloaded.max_gap_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["solver_max_gap_mm"]
    )
    assert reloaded.max_angle_gap_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["solver_max_angle_gap_deg"]
    )

    # Config helpers edge cases (extract_system_metrics fallback + clamping)
    default_metrics = extract_system_metrics([])
    assert default_metrics.roadbed_width_mm == pytest.approx(156.0)
    assert SketcherPreprocessor.compute_base_tolerance(default_metrics) > 0.0
    clamped = SketcherSolverConfig.from_mapping(
        {
            "preprocess_corner_low_deg": 24.0,
            "preprocess_corner_high_deg": 12.0,
            "preprocess_resample_factor": "invalid",
            "solver_max_length_deviation_pct": "bad",
        }
    )
    assert clamped.preprocess_corner_high_deg >= clamped.preprocess_corner_low_deg
    assert clamped.preprocess_resample_factor == pytest.approx(0.25)
    assert clamped.solver_max_length_deviation_pct == 35
