"""Tests verifying multi-brand geometry calibration, dynamic notices, and topology classifier."""

from __future__ import annotations

import math

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.geometry import (
    build_conformance_notice,
    resolve_system_geometry,
    stroke_exceeds_space_bounds,
)
from modules.sketcher.solver import DiscreteTrackSolver
from modules.sketcher.topology import (
    TOPOLOGY_DOGBONE,
    TOPOLOGY_FIGURE_8,
    TOPOLOGY_OVAL,
    classify_topology,
    solve_straight_knapsack,
)


def test_multi_brand_geometry_isolation_no_cross_contamination() -> None:
    """AFX, Carrera GO, Scalextric Sport, and Carrera 124/132 resolve distinct radii and widths."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()

    profiles = {}
    for sys_id in (
        "afx_ho_164",
        "carrera_go",
        "scalextric_sport_132",
        "carrera_standard_124_132",
    ):
        specs = DiscreteTrackSolver.extract_catalog_parts(
            parts_engine=parts_engine,
            system_id=sys_id,
        )
        profiles[sys_id] = resolve_system_geometry(sys_id, specs, parts_engine=parts_engine)

    # Distinct roadbed widths per scale
    assert profiles["afx_ho_164"].roadbed_width_mm == pytest.approx(76.2, abs=0.5)
    assert profiles["carrera_go"].roadbed_width_mm == pytest.approx(114.0, abs=0.5)
    assert profiles["scalextric_sport_132"].roadbed_width_mm == pytest.approx(156.0, abs=0.5)
    assert profiles["carrera_standard_124_132"].roadbed_width_mm == pytest.approx(198.0, abs=0.5)

    # Distinct minimum curve radii per system
    assert profiles["afx_ho_164"].min_curve_radius_mm == pytest.approx(133.35, abs=1.0)
    assert profiles["scalextric_sport_132"].min_curve_radius_mm == pytest.approx(136.0, abs=1.0)
    assert profiles["carrera_go"].min_curve_radius_mm == pytest.approx(171.0, abs=1.0)
    assert profiles["carrera_standard_124_132"].min_curve_radius_mm == pytest.approx(299.5, abs=1.0)

    # Distinct straight length sets without cross-contamination
    assert 381.0 in profiles["afx_ho_164"].straight_lengths_mm
    assert 350.0 not in profiles["afx_ho_164"].straight_lengths_mm
    assert 342.0 in profiles["carrera_go"].straight_lengths_mm
    assert 350.0 in profiles["scalextric_sport_132"].straight_lengths_mm
    assert 345.0 in profiles["carrera_standard_124_132"].straight_lengths_mm

    # Direct PartsManagerEngine query APIs match resolved profile
    assert parts_engine.get_system_min_curve_radius("afx_ho_164") == pytest.approx(133.35, abs=1.0)
    assert parts_engine.get_system_roadbed_width("afx_ho_164") == pytest.approx(76.2, abs=0.5)


def test_dynamic_conformance_notice_never_leaks_scalextric_r1_for_afx() -> None:
    """Tight-turn notice for Tomy AFX references AFX 6\" radius and never mentions R1."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    specs = DiscreteTrackSolver.extract_catalog_parts(
        parts_engine=parts_engine,
        system_id="afx_ho_164",
    )
    profile = resolve_system_geometry("afx_ho_164", specs, parts_engine=parts_engine)

    tight_only = build_conformance_notice(exceeds_space=False, too_tight=True, profile=profile)
    assert tight_only is not None
    assert "R1" not in tight_only
    assert '6"' in tight_only
    assert "Tomy AFX" in tight_only

    both = build_conformance_notice(exceeds_space=True, too_tight=True, profile=profile)
    assert both is not None
    assert "R1" not in both
    assert "exceeds table boundaries" in both

    assert build_conformance_notice(exceeds_space=False, too_tight=False, profile=profile) is None

    # Space bounds check never flags an interior 800x400 stroke on a 2400x1200 table
    interior = [(800.0, 400.0), (1600.0, 400.0), (1600.0, 800.0), (800.0, 800.0)]
    assert stroke_exceeds_space_bounds(interior, (0.0, 0.0, 2400.0, 1200.0)) is False
    protruding = [(-20.0, 400.0), (1600.0, 400.0), (1600.0, 800.0), (-20.0, 800.0)]
    assert stroke_exceeds_space_bounds(protruding, (0.0, 0.0, 2400.0, 1200.0)) is True


def test_topology_classification_and_straight_knapsack() -> None:
    """Classifier separates Oval, Dogbone/Kidney, and Figure-8; knapsack optimizes AFX straights."""
    # 1. Oval
    oval = [
        (400.0 * math.cos(2.0 * math.pi * i / 32.0), 200.0 * math.sin(2.0 * math.pi * i / 32.0))
        for i in range(32)
    ]
    assert classify_topology(oval, closed=True).topology_type == TOPOLOGY_OVAL

    # 2. Kidney / Dogbone (1 concave indentation)
    kidney = [
        (0.0, 0.0),
        (500.0, 0.0),
        (900.0, 150.0),
        (950.0, 450.0),
        (750.0, 650.0),
        (450.0, 430.0),
        (150.0, 650.0),
        (-100.0, 450.0),
        (-50.0, 150.0),
    ]
    assert classify_topology(kidney, closed=True).topology_type == TOPOLOGY_DOGBONE

    # 3. Figure-8 (1 self-intersection, ~0 deg net turning)
    fig8 = [
        (400.0 * math.sin(2.0 * math.pi * i / 40.0), 200.0 * math.sin(4.0 * math.pi * i / 40.0))
        for i in range(40)
    ]
    assert classify_topology(fig8, closed=True).topology_type == TOPOLOGY_FIGURE_8

    # 4. 1D Straight knapsack on AFX catalog
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    specs = DiscreteTrackSolver.extract_catalog_parts(
        parts_engine=parts_engine,
        system_id="afx_ho_164",
    )
    straights = [s for s in specs if s.is_straight]
    packed = solve_straight_knapsack(610.0, straights)
    assert sum(s.length_mm for s in packed) == pytest.approx(609.6, abs=1.0)
    assert len(packed) == 2

    # Edge cases for knapsack, topology, and geometry helpers
    assert solve_straight_knapsack(0.0, straights) == []
    assert solve_straight_knapsack(10.0, straights) == []
    assert solve_straight_knapsack(200.0, []) == []

    # Open path and short polylines classify as freeform
    from modules.sketcher.geometry import (
        _format_min_radius_label,
        bbox_center,
        bbox_extents,
    )
    from modules.sketcher.topology import (
        TOPOLOGY_FREEFORM,
        _convex_hull,
        _pack_exact_sweep,
        _polygon_area,
        _resample_closed_ring,
        _smooth_closed_ring,
        format_piece_summary,
        synthesize_symmetric_oval,
    )

    assert classify_topology([(0.0, 0.0), (100.0, 0.0)], closed=True).topology_type == (
        TOPOLOGY_FREEFORM
    )
    assert classify_topology(oval, closed=False).topology_type == TOPOLOGY_FREEFORM
    assert bbox_extents([]) == (0.0, 0.0, 0.0, 0.0)
    assert bbox_center([]) == (0.0, 0.0)
    assert _format_min_radius_label(200.0, "Custom Curve", "afx_ho_164").startswith('8"')
    assert _format_min_radius_label(180.0, "Custom Curve", "custom_sys") == "180 mm"

    # Fallback geometry resolution with empty specs / no parts_engine
    empty_profile = resolve_system_geometry("unknown_sys", [], parts_engine=None)
    assert empty_profile.min_curve_radius_mm == 100.0
    assert empty_profile.roadbed_width_mm == 100.0
    assert parts_engine.get_system_min_curve_radius("nonexistent_sys") is None
    assert parts_engine.get_system_roadbed_width("nonexistent_sys") is None

    # Vertical oval (snapped to 90 deg) and rotated oval
    v_oval = [
        (200.0 * math.cos(2.0 * math.pi * i / 32.0), 450.0 * math.sin(2.0 * math.pi * i / 32.0))
        for i in range(32)
    ]
    v_topo = classify_topology(v_oval, closed=True)
    assert v_topo.topology_type == TOPOLOGY_OVAL
    assert v_topo.major_extent_mm > v_topo.minor_extent_mm

    # Degenerate geometry helpers
    assert _polygon_area([(0.0, 0.0), (1.0, 1.0)]) == 0.0
    assert _convex_hull([(0.0, 0.0), (1.0, 1.0)]) == [(0.0, 0.0), (1.0, 1.0)]
    assert _resample_closed_ring([(0.0, 0.0), (0.0, 0.0), (0.0, 0.0)]) == [(0.0, 0.0)]
    assert _resample_closed_ring([(0.0, 0.0)]) == [(0.0, 0.0)]
    assert _smooth_closed_ring([(0.0, 0.0), (1.0, 0.0)]) == [(0.0, 0.0), (1.0, 0.0)]
    assert _pack_exact_sweep(90.0, []) is None
    assert format_piece_summary([]) == ""
    assert synthesize_symmetric_oval(v_topo, v_oval, straights, [], []) is None

    # Check space conformance with default profile fallback
    notice = DiscreteTrackSolver.check_space_conformance(
        [(-50.0, 0.0), (100.0, 0.0), (100.0, 100.0)],
        space_bounds=(0.0, 0.0, 500.0, 500.0),
        profile=None,
    )
    assert notice is not None
    assert "exceeds table boundaries" in notice
    assert DiscreteTrackSolver.check_space_conformance([], space_bounds=None) is None

    # Resolve geometry when specs have blank brand so it falls back to parts_engine.get_brand()
    from modules.sketcher.topology import _abbreviate_part_name, _mean_contour_distance

    blank_brand_spec = type(
        "_Spec",
        (),
        {
            "system_id": "afx_ho_164",
            "brand": "",
            "is_straight": False,
            "radius_mm": 209.55,
            "width_mm": 76.2,
            "name": '9" Radius Turn 45°',
        },
    )()
    resolved_from_engine = resolve_system_geometry(
        "afx_ho_164",
        [blank_brand_spec],
        parts_engine=parts_engine,
    )
    assert resolved_from_engine.brand_name == "Tomy AFX"
    assert _abbreviate_part_name("", "AFX-70600") == "AFX-70600"
    assert _mean_contour_distance([], oval) == 0.0
    assert (
        synthesize_symmetric_oval(
            v_topo,
            v_oval,
            straights,
            [s for s in specs if not s.is_straight],
            [209.55],
            max_width_mm=50.0,
            max_height_mm=50.0,
        )
        is None
    )
