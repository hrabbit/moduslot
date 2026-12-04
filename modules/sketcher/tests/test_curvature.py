"""Tests for on-demand advisory turn-radius curvature validation."""

from __future__ import annotations

import math

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.curvature import check_turn_radii, get_system_min_radius_mm
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.view import SketcherView


def _make_hairpin_loop() -> list[tuple[float, float]]:
    """Closed loop with a very sharp 35 mm hairpin turn that violates all system minimums."""
    return [
        (-400.0, -200.0),
        (400.0, -200.0),
        (420.0, -180.0),
        (400.0, -160.0),
        (100.0, 0.0),
        (400.0, 200.0),
        (-400.0, 200.0),
        (-450.0, 0.0),
    ]


def _make_gentle_oval(rx: float = 500.0, ry: float = 350.0) -> list[tuple[float, float]]:
    return [
        (rx * math.cos(2.0 * math.pi * i / 48.0), ry * math.sin(2.0 * math.pi * i / 48.0))
        for i in range(48)
    ]


def test_catalog_derived_minimum_radii_per_system() -> None:
    """Minimum curve radius is derived dynamically from parts_manager per Brand/System."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    r_afx, _ = get_system_min_radius_mm("afx_ho_164", parts_engine=pm)
    r_scx, _ = get_system_min_radius_mm("scalextric_sport_132", parts_engine=pm)
    r_go, _ = get_system_min_radius_mm("carrera_go", parts_engine=pm)
    r_c124, _ = get_system_min_radius_mm("carrera_standard_124_132", parts_engine=pm)

    assert r_afx == pytest.approx(76.2, abs=1.0)
    assert r_scx == pytest.approx(97.0, abs=1.0)
    assert r_go >= 140.0
    assert r_c124 >= 198.0

    # Fallback resolution without parts_engine and unknown system
    r_fb, _ = get_system_min_radius_mm("afx_ho_164", parts_engine=None)
    assert r_fb == pytest.approx(76.2, abs=0.5)
    r_unk, _ = get_system_min_radius_mm("custom_unknown", parts_engine=None)
    assert r_unk == 100.0
    # Open-path curvature validation
    open_curve = [(0.0, 0.0), (100.0, 0.0), (110.0, 10.0), (100.0, 20.0), (0.0, 20.0)]
    assert len(check_turn_radii(open_curve, False, "scalextric_sport_132", parts_engine=pm)) >= 1
    assert check_turn_radii([(0.0, 0.0)], True, "scalextric_sport_132") == []


def test_advisory_curvature_tags_sharp_corners_without_blocking_generation(qtbot: QtBot) -> None:
    """Sharp corners highlight in red with tooltip, while ⚡ Generate Track remains enabled."""
    pm = PartsManagerEngine()
    pm.reload_catalog()

    # Gentle wide oval has zero violations under AFX HO
    assert check_turn_radii(_make_gentle_oval(), True, "afx_ho_164", parts_engine=pm) == []

    # Sharp hairpin loop triggers advisory violations with formatted tooltip
    violations = check_turn_radii(
        _make_hairpin_loop(), True, "scalextric_sport_132", parts_engine=pm
    )
    assert len(violations) >= 1
    assert "Turn radius (" in violations[0].tooltip
    assert "is tighter than" in violations[0].tooltip

    # Verify UI advisory behavior: red alerts shown, Generate Track stays ENABLED
    engine = SketcherEngine(parts_engine=pm)
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.canvas.set_space_polygons(
        [[(-1200.0, -600.0), (1200.0, -600.0), (1200.0, 600.0), (-1200.0, 600.0)]]
    )
    view.canvas.set_stroke(_make_hairpin_loop(), closed=True)
    assert view.properties_dock.btn_generate.isEnabled() is True

    found = view.check_turn_radii()
    assert len(found) >= 1
    assert view.canvas.curvature_item.alert_count >= 1
    # Advisory only: Generate Track button is NOT disabled
    assert view.properties_dock.btn_generate.isEnabled() is True
