"""Tests for best-effort unclosed rendering, warning banner, toolbar cleanup, and async Process."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import (
    COLOR_SKETCH_STROKE,
    SKETCH_STROKE_WIDTH_PX,
    TOOL_ERASER,
    TOOL_PAN,
    TOOL_PEN,
)
from modules.sketcher.dock import PROCESS_BUTTON_TEXT, format_progress_bar_text
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.module import SketcherModule
from modules.sketcher.solver import (
    CLOSURE_GAP_TOLERANCE_MM,
    DiscreteTrackSolver,
    _make_default_curve_def,
    _make_default_straight_def,
)
from modules.sketcher.view import SketcherView
from moduslot.core import paths
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


def _make_unclosable_loop() -> list[tuple[float, float]]:
    """Generate a wildly skewed closed loop that rigid 350mm/90deg parts cannot close <= 15mm."""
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


def test_unclosed_track_still_renders_and_shows_warning_banner(qtbot: QtBot) -> None:
    """Best-effort discretizer renders unclosed track, amber bridge, and dock warning banner."""
    # Rigid coarse catalog (only 350mm straight + R2 90° curve) makes skewed loop unclosable
    coarse_catalog = [
        _make_default_straight_def("C8205", "Standard Straight 350mm", 350.0),
        _make_default_curve_def("C8529 (CF)", "R2 Radius 2 Curve 90°", 292.0, 90.0),
    ]
    solver = DiscreteTrackSolver()
    skewed = _make_unclosable_loop()
    result = solver.snap(skewed, closed=True, raw_parts=coarse_catalog)

    assert result is not None
    assert len(result.pieces) >= 4
    assert result.is_closed is False
    assert result.gap_mm > CLOSURE_GAP_TOLERANCE_MM
    assert result.open_gap_endpoints is not None

    # Render onto canvas and dock
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    view.canvas.set_fitted_pieces(
        result.pieces,
        overpasses=result.overpasses,
        is_closed=result.is_closed,
        open_gap_endpoints=result.open_gap_endpoints,
    )
    view.properties_dock.update_metrics(result)

    assert len(view.canvas.track_layer.pieces) == len(result.pieces)
    assert view.canvas.track_layer.has_gap_bridge is True

    dock = view.properties_dock
    assert dock.warning_banner.isHidden() is False
    assert dock.closure_badge.isHidden() is True
    banner_text = dock.warning_banner.text()
    assert f"Δd = {result.gap_mm:.1f} mm" in banner_text
    assert f"Δθ = {result.angle_deflection_deg:.1f}°" in banner_text
    assert dock.btn_export_json.isEnabled() is True
    assert dock.btn_send_to_designer.isEnabled() is True


def test_async_process_button_and_progress_bar_updates(qtbot: QtBot) -> None:
    """Button is labeled '⚡ Process' and runs asynchronously in QThread with progress updates."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    assert view.properties_dock.btn_process.text() == PROCESS_BUTTON_TEXT
    assert "█" in format_progress_bar_text(80, "Optimizing track closure...")
    assert "80%" in format_progress_bar_text(80, "Optimizing track closure...")

    # Feed a clean closed oval
    pts: list[tuple[float, float]] = []
    for i in range(16):
        ang = 2.0 * math.pi * (i / 16.0)
        pts.append((800.0 + 500.0 * math.cos(ang), 500.0 + 300.0 * math.sin(ang)))
    view.canvas.sketch_layer.set_nodes(pts, closed=True, smooth=True)
    assert view.properties_dock.btn_process.isEnabled() is True

    finished_results: list[object] = []
    view.processing_finished.connect(finished_results.append)

    view.properties_dock.btn_process.click()
    qtbot.waitUntil(lambda: len(finished_results) == 1, timeout=10000)
    assert view.wait_for_worker(5000) is True

    assert finished_results[0] is not None
    assert view.properties_dock.progress_bar.value() == 100
    assert view.properties_dock.btn_process.text() == PROCESS_BUTTON_TEXT
    assert len(view.canvas.track_layer.pieces) >= 4


def test_streamlined_toolbar_viewport_controls_and_space_auto_framing(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify streamlined toolbar, Center/Zoom-to-Fit group, and Space switch auto-framing."""
    spaces_dir = tmp_path / "documents" / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    space_file = spaces_dir / "basement.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Basement Table",
                "handles": [
                    {"id": "h1", "position": {"x": -1200.0, "y": -600.0}},
                    {"id": "h2", "position": {"x": 1200.0, "y": -600.0}},
                    {"id": "h3", "position": {"x": 1200.0, "y": 600.0}},
                    {"id": "h4", "position": {"x": -1200.0, "y": 600.0}},
                ],
                "segments": [
                    {"id": "s1", "handle_a_id": "h1", "handle_b_id": "h2", "bow_offset": 0.0},
                    {"id": "s2", "handle_a_id": "h2", "handle_b_id": "h3", "bow_offset": 0.0},
                    {"id": "s3", "handle_a_id": "h3", "handle_b_id": "h4", "bow_offset": 0.0},
                    {"id": "s4", "handle_a_id": "h4", "handle_b_id": "h1", "bow_offset": 0.0},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "get_documents_dir", lambda: tmp_path / "documents")
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")

    bus = EventBus()
    db_mgr = DatabaseManager()
    mod = SketcherModule(
        ModuleMetadata(
            id="sketcher",
            name="Track Sketcher",
            version="1.0.0",
            description="Test",
            author="ModuSlot Team",
            icon="drafting-compass",
            entry_point="modules.sketcher.module:SketcherModule",
            dependencies=[],
        )
    )
    mod.initialize(bus, db_mgr)
    view = mod.get_view()
    assert isinstance(view, SketcherView)
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()

    # Removed clutter must not exist on view
    for removed_attr in (
        "eraser_size_slider",
        "opacity_slider",
        "auto_regenerate_checkbox",
        "action_add_obstacle",
        "action_undo",
        "action_redo",
        "action_import_image",
        "action_onion_skin",
        "action_calibrate_scale",
    ):
        assert not hasattr(view, removed_attr)

    # Streamlined ribbon (3 groups) & toolbar (brand, system, space, sep, tools, sep, nav)
    assert len(mod.get_ribbon_groups()) == 3
    assert len(mod.get_toolbar_actions()) == 10

    # Space dropdown displays name + dimensions
    view.refresh_spaces_selector()
    assert view.space_combo.itemText(0) == "None / No Space"
    assert view.space_combo.itemText(1) == "Basement Table (2400 x 1200 mm)"

    # Draw a stroke and switch Space -> centers & zooms to fit cleanly
    view.canvas.sketch_layer.set_nodes(
        [(-500.0, -200.0), (500.0, -200.0), (500.0, 200.0), (-500.0, 200.0)],
        closed=True,
    )
    view.space_combo.setCurrentIndex(1)
    assert view.canvas.space_layer.underlay_data is not None

    # Viewport grouped buttons function cleanly
    view.btn_center.click()
    view.btn_zoom_to_fit.click()

    # Tool switches: Pen, Eraser, Pan
    view.action_eraser.trigger()
    assert view.canvas.active_tool == TOOL_ERASER
    view.action_pan.trigger()
    assert view.canvas.active_tool == TOOL_PAN
    view.action_pen.trigger()
    assert view.canvas.active_tool == TOOL_PEN

    mod.teardown()
    db_mgr.close_all()


def test_solid_cyan_stroke_endpoint_snapping_and_segment_eraser(qtbot: QtBot) -> None:
    """Verify 3.5px solid cyan stroke, endpoint snap detection, and segment erasing."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()

    # Crisp solid 3.5px cyan stroke with round caps and joins
    pen = view.canvas.sketch_layer.pen()
    assert abs(pen.widthF() - SKETCH_STROKE_WIDTH_PX) < 1e-6
    assert pen.color().name().upper() == COLOR_SKETCH_STROKE
    assert pen.style() == Qt.PenStyle.SolidLine
    assert pen.capStyle() == Qt.PenCapStyle.RoundCap
    assert pen.joinStyle() == Qt.PenJoinStyle.RoundJoin

    # Open stroke: endpoint snapping finds open start/end handle within 15px
    view.canvas.sketch_layer.set_nodes([(0.0, 0.0), (400.0, 0.0), (400.0, 300.0)], closed=False)
    view.canvas.zoom_to_fit()
    snap_end = view.canvas.find_snap_endpoint((401.0, 301.0), threshold_px=15.0)
    assert snap_end is not None
    assert snap_end[0] == 2

    snap_far = view.canvas.find_snap_endpoint((900.0, 900.0), threshold_px=15.0)
    assert snap_far is None

    # Segment eraser cuts a closed loop edge cleanly
    view.canvas.sketch_layer.set_nodes(
        [(0.0, 0.0), (600.0, 0.0), (600.0, 400.0), (0.0, 400.0)],
        closed=True,
    )
    assert view.canvas.erase_at(300.0, 0.0) is True
    assert view.canvas.sketch_layer.is_closed is False

    # Segment eraser also trims an open segment and deletes vertices
    assert view.canvas.erase_at(0.0, 0.0) is True
    assert len(view.canvas.sketch_layer.nodes) == 3
