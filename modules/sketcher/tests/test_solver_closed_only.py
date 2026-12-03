"""Tests enforcing the Strict Closed-Circuit Invariant and minimum-loop scale protection."""

from __future__ import annotations

import math

from pytestqt.qtbot import QtBot

from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver import (
    DiscreteTrackSolver,
    _make_default_curve_def,
    _make_default_straight_def,
)
from modules.sketcher.view import SketcherView


def _make_uncloseable_loop() -> list[tuple[float, float]]:
    """Return a wildly skewed closed loop that rigid 350mm/90deg parts cannot close <= 15mm."""
    return [
        (0.0, 0.0),
        (520.0, 0.0),
        (980.0, 140.0),
        (1140.0, 510.0),
        (820.0, 790.0),
        (430.0, 620.0),
        (210.0, 810.0),
        (-160.0, 420.0),
    ]


def test_uncloseable_stroke_returns_failed_and_renders_zero_pieces(qtbot: QtBot) -> None:
    """Uncloseable stroke fails strict gate: success=False, track_set=None, 0 canvas pieces."""
    coarse_catalog = [
        _make_default_straight_def("C8205", "Standard Straight 350mm", 350.0),
        _make_default_curve_def("C8529 (CF)", "R2 Radius 2 Curve 90°", 292.0, 90.0),
    ]
    solver = DiscreteTrackSolver()
    skewed = _make_uncloseable_loop()
    result = solver.snap(skewed, closed=True, raw_parts=coarse_catalog)

    assert result.success is False
    assert result.is_closed is False
    assert result.track_set is None
    assert result.pieces == []
    assert result.bom == []
    assert result.failure_reason is not None
    assert "Could not find a closed circuit" in result.failure_reason

    # Verify UI keeps Z-Layer 3 completely empty, sketch untouched, BOM empty, and exports disabled
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    view.canvas.sketch_layer.set_nodes(skewed, closed=True, smooth=True)
    view._on_worker_solution_ready(result.track_set, result, result.is_closed)

    assert len(view.canvas.track_layer.pieces) == 0
    assert len(view.canvas.sketch_layer.nodes) == len(skewed)
    assert view.properties_dock.warning_banner.isHidden() is False
    assert "Could not find a closed circuit" in view.properties_dock.warning_banner.text()
    assert view.properties_dock.bom_table.rowCount() == 0
    assert view.properties_dock.btn_send_to_designer.isEnabled() is False
    assert view.properties_dock.btn_export_json.isEnabled() is False


def test_loop_too_small_for_brand_minimum_radius_warns_and_renders_zero_pieces(
    qtbot: QtBot,
) -> None:
    """Loop smaller than brand R1 minimum turning diameter fails cleanly with sizing warning."""
    # Tiny 120 x 120 mm loop drawn for 1:32 Scalextric (min R1 centerline diameter = 272 mm)
    tiny_loop = [
        (
            500.0 + 60.0 * math.cos(2.0 * math.pi * i / 16.0),
            500.0 + 60.0 * math.sin(2.0 * math.pi * i / 16.0),
        )
        for i in range(16)
    ]
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    view.canvas.sketch_layer.set_nodes(tiny_loop, closed=True, smooth=True)
    result = view.snap_to_modular_track()
    assert result is not None
    assert result.success is False
    assert result.track_set is None
    assert result.pieces == []
    assert result.failure_reason is not None
    assert "too small" in result.failure_reason.lower()
    assert len(view.canvas.track_layer.pieces) == 0
    assert view.properties_dock.warning_banner.isHidden() is False
    assert view.properties_dock.btn_send_to_designer.isEnabled() is False
