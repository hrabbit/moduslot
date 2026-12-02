"""Regression and verification tests for the Sketcher Inverse Discretizer refactor (Task 89)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import TOOL_ERASER, TOOL_PEN
from modules.sketcher.dock import IDLE_PROMPT_TEXT
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver import DiscreteTrackSolver, OverpassInfo, _bbox_center
from modules.sketcher.view import SketcherView
from modules.track_designer.models import TrackCircuitGraph
from moduslot.core import paths


def _make_offset_oval(
    center_x: float = 1800.0,
    center_y: float = 950.0,
    straight_len: float = 700.0,
    radius: float = 292.0,
) -> list[tuple[float, float]]:
    """Generate a closed stadium oval centered at ``(center_x, center_y)``."""
    pts: list[tuple[float, float]] = []
    x0 = center_x - straight_len * 0.5
    y0 = center_y - radius
    for i in range(24):
        pts.append((x0 + straight_len * (i / 24.0), y0))
    for i in range(32):
        ang = -math.pi / 2.0 + math.pi * (i / 32.0)
        pts.append((x0 + straight_len + radius * math.cos(ang), center_y + radius * math.sin(ang)))
    for i in range(24):
        pts.append((x0 + straight_len * (1.0 - i / 24.0), center_y + radius))
    for i in range(32):
        ang = math.pi / 2.0 + math.pi * (i / 32.0)
        pts.append((x0 + radius * math.cos(ang), center_y + radius * math.sin(ang)))
    return pts


def _make_figure_eight(
    cx: float = 1500.0,
    cy: float = 800.0,
    rx: float = 700.0,
    ry: float = 400.0,
    count: int = 96,
) -> list[tuple[float, float]]:
    """Generate a smooth closed Lissajous figure-8 curve crossing at ``(cx, cy)``."""
    pts: list[tuple[float, float]] = []
    for i in range(count):
        t = 2.0 * math.pi * (i / count)
        x = cx + rx * math.sin(t)
        y = cy + ry * math.sin(t) * math.cos(t) * 2.0
        pts.append((x, y))
    return pts


def test_no_auto_calculate(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Adding points or dragging nodes must NOT trigger solver.snap() and keeps progress at 0%."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    assert not hasattr(view, "auto_regenerate_checkbox")

    snap_spy = MagicMock(wraps=engine.solver.snap)
    monkeypatch.setattr(engine.solver, "snap", snap_spy)

    # Progress starts at 0% with idle prompt and disabled Snap button
    assert view.properties_dock.progress_bar.value() == 0
    assert view.properties_dock.progress_label.text() == IDLE_PROMPT_TEXT
    assert view.properties_dock.btn_snap.isEnabled() is False

    # Add open points -> still no solve, Snap stays disabled
    view.canvas.sketch_layer.set_nodes([(100.0, 100.0), (500.0, 100.0)], closed=False)
    assert snap_spy.call_count == 0
    assert view.properties_dock.progress_bar.value() == 0
    assert view.properties_dock.btn_snap.isEnabled() is False

    # Close loop -> still NO auto-solve, but Snap button becomes enabled
    nodes = [
        (400.0, 300.0),
        (1100.0, 300.0),
        (1392.0, 592.0),
        (1100.0, 884.0),
        (400.0, 884.0),
        (108.0, 592.0),
    ]
    view.canvas.sketch_layer.set_nodes(nodes, closed=True, smooth=True)
    assert snap_spy.call_count == 0
    assert view.properties_dock.progress_bar.value() == 0
    assert view.properties_dock.btn_snap.isEnabled() is True

    # Dragging a handle also does NOT trigger a solve
    view.canvas.sketch_layer.handles[1].move_programmatically(1200.0, 300.0)
    assert snap_spy.call_count == 0
    assert view.properties_dock.progress_bar.value() == 0
    assert view.canvas.track_layer.pieces == []

    # Clicking the explicit Snap button triggers solver.snap() once and reaches 100%
    view.properties_dock.btn_snap.click()
    assert snap_spy.call_count == 1
    assert view.properties_dock.progress_bar.value() == 100
    assert len(view.canvas.track_layer.pieces) >= 4


def test_tolerance_slider(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """Moving the Tracing Tolerance slider from 0.00 to 1.00 updates solver.tolerance passively."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    dock = view.properties_dock
    assert dock.header_label.text() == "INVERSE DISCRETIZER"
    assert dock.strict_label.text() == "Strict Tracing"
    assert dock.loose_label.text() == "Loose Creative Flow"
    assert abs(dock.tolerance - 0.40) < 1e-6
    assert dock.tolerance_label.text() == "Tracing Tolerance: 0.40"

    snap_spy = MagicMock(wraps=engine.solver.snap)
    monkeypatch.setattr(engine.solver, "snap", snap_spy)

    dock.tolerance_slider.setValue(0)
    assert abs(engine.solver.tolerance - 0.00) < 1e-6
    assert dock.tolerance_label.text() == "Tracing Tolerance: 0.00"
    assert snap_spy.call_count == 0

    dock.tolerance_slider.setValue(100)
    assert abs(engine.solver.tolerance - 1.00) < 1e-6
    assert dock.tolerance_label.text() == "Tracing Tolerance: 1.00"
    assert snap_spy.call_count == 0

    dock.set_tolerance(0.65)
    assert abs(engine.solver.tolerance - 0.65) < 1e-6
    assert dock.tolerance_label.text() == "Tracing Tolerance: 0.65"
    assert snap_spy.call_count == 0


def test_in_place_alignment() -> None:
    """Fitted track bounding-box center must match the sketch bbox center within <= 50 mm."""
    solver = DiscreteTrackSolver()
    # Draw oval far from origin (centered at 1800, 950) to catch any origin-offset bug
    oval = _make_offset_oval(center_x=1800.0, center_y=950.0, straight_len=700.0, radius=292.0)
    result = solver.snap(oval, closed=True)

    assert len(result.pieces) >= 6
    sketch_cx, sketch_cy = _bbox_center(oval)
    track_pts = DiscreteTrackSolver._piece_chain_sample_points(result.pieces)
    track_cx, track_cy = _bbox_center(track_pts)

    center_offset_mm = math.hypot(track_cx - sketch_cx, track_cy - sketch_cy)
    assert center_offset_mm <= 50.0


def test_overpass_detection(qtbot: QtBot) -> None:
    """Verify figure-8 self-intersection detection, angle calculation, and canvas badges."""
    fig8 = _make_figure_eight(cx=1500.0, cy=800.0, rx=700.0, ry=400.0)
    overpasses = DiscreteTrackSolver.detect_polyline_overpasses(fig8, closed=True)

    assert len(overpasses) >= 1
    ov = overpasses[0]
    assert math.hypot(ov.position[0] - 1500.0, ov.position[1] - 800.0) < 40.0
    assert 20.0 <= ov.angle_deg <= 90.0

    # Verify canvas & dock render overpass badges and summary line cleanly
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    oval = _make_offset_oval(center_x=1500.0, center_y=800.0)
    res = engine.solve_spline(oval, closed=True)
    synthetic_ov = [OverpassInfo(position=(1500.0, 800.0), angle_deg=68.0, piece_indices=(0, 3))]
    res.overpasses = synthetic_ov

    view.canvas.set_fitted_pieces(res.pieces, overpasses=res.overpasses)
    assert len(view.canvas.track_layer.overpasses) == 1
    view.properties_dock.update_metrics(res)
    assert "Overpasses: 1 (68°)" in view.properties_dock.progress_label.text()
    assert "Snapped" in view.properties_dock.progress_label.text()
    assert "Slop:" in view.properties_dock.progress_label.text()
    assert "Centerline Err:" in view.properties_dock.progress_label.text()


def test_export_trackset(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Export TrackSet JSON writes a valid Tier 5 schema to documents/tracks/."""
    monkeypatch.setattr(paths, "get_tracks_dir", lambda: tmp_path / "tracks")
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    # Exporting before snapping warns and returns None
    assert view.export_trackset_json() is None

    oval = _make_offset_oval(center_x=1200.0, center_y=700.0)
    view.canvas.sketch_layer.set_nodes(oval[::8], closed=True, smooth=True)
    result = view.snap_to_modular_track()
    assert result is not None
    assert view.properties_dock.btn_export_json.isEnabled() is True

    saved_path = view.export_trackset_json(name="Grand Prix Oval")
    assert saved_path is not None
    assert saved_path.is_file()
    assert saved_path.parent == tmp_path / "tracks"

    payload = json.loads(saved_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.0"
    assert payload["entity_type"] == "track_set"
    assert payload["name"] == "Grand Prix Oval"
    assert len(payload["pieces"]) == len(result.pieces)
    assert "overpasses" in payload["metrics"]

    # Round-trip deserialization through TrackCircuitGraph
    graph = TrackCircuitGraph.from_dict(payload)
    assert len(graph.pieces) == len(result.pieces)


def test_toolbar_tools_eraser_obstacle_undo_redo_and_clear_confirm(
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Pen, Eraser, Eraser Size, + Obstacle, Undo/Redo, and Clear confirmation."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    # Default tool is Pen (P)
    assert view.canvas.active_tool == TOOL_PEN
    assert view.action_pen.isChecked() is True

    # Boundary preset selection applies rectangular table boundary
    assert view.boundary_combo.count() >= 4  # None + 3 presets
    view.boundary_combo.setCurrentIndex(1)  # 3000 x 1500 mm
    assert view.canvas.space_layer.underlay_data is not None
    assert view.canvas.space_layer.contains_point(1500.0, 750.0) is True

    # Add obstacle creates a keep-out hole at the center
    view.add_obstacle()
    assert view.canvas.space_layer.contains_point(1500.0, 750.0) is False

    # Eraser tool & slider remove nodes within radius and support Undo/Redo
    view.action_eraser.trigger()
    assert view.canvas.active_tool == TOOL_ERASER
    view.eraser_size_slider.setValue(120)
    assert abs(view.canvas.eraser_radius_mm - 120.0) < 1e-6

    view.canvas.sketch_layer.set_nodes(
        [(100.0, 100.0), (500.0, 100.0), (500.0, 500.0), (100.0, 500.0)],
        closed=True,
    )
    removed = view.canvas.erase_nodes_near(100.0, 100.0)
    assert removed == 1
    assert len(view.canvas.sketch_layer.nodes) == 3

    # Undo restores erased node; Redo erases it again
    view.action_undo.trigger()
    assert len(view.canvas.sketch_layer.nodes) == 4
    view.action_redo.trigger()
    assert len(view.canvas.sketch_layer.nodes) == 3

    # Clear confirmation: No cancels, Yes clears
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.No)
    assert view.clear_sketch_with_confirmation() is False
    assert len(view.canvas.sketch_layer.nodes) == 3

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)
    assert view.clear_sketch_with_confirmation() is True
    assert view.canvas.sketch_layer.nodes == []
