"""Tests for Spaces-style click drafting, bow arcs, subdivision, dissolution, and opacity."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import (
    TOOL_PAN,
    TOOL_PEN,
    compute_bow_segment_spec,
)
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.view import SketcherView


def test_click_to_point_drafting_close_loop_and_right_click_exit(qtbot: QtBot) -> None:
    """Clicking places straight segments; right-click or Escape exits Draw mode to Pointer."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()

    assert view.canvas.active_tool == TOOL_PEN
    vp = view.canvas.viewport()

    # Click 3 points in Draw mode -> 3 anchor nodes, 2 straight segments
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(150, 150))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(450, 150))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(450, 350))
    assert len(view.canvas.sketch_layer.nodes) == 3
    assert view.canvas.sketch_layer.is_closed is False
    assert len(view.canvas.sketch_layer.bow_handles) == 2

    # Click back onto P0 (within 15px) -> seals closed loop!
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(152, 151))
    assert view.canvas.sketch_layer.is_closed is True
    assert len(view.canvas.sketch_layer.bow_handles) == 3

    # Right-clicking open canvas immediately exits Draw mode to Pointer / Select mode (V)
    qtbot.mouseClick(vp, Qt.MouseButton.RightButton, pos=QPoint(600, 450))
    assert view.canvas.active_tool == TOOL_PAN
    assert view.action_pan.isChecked() is True

    # Pressing Escape in Draw mode also exits to Pointer / Select mode (V)
    view.action_pen.trigger()
    assert view.canvas.active_tool == TOOL_PEN
    qtbot.keyClick(view.canvas, Qt.Key.Key_Escape)
    assert view.canvas.active_tool == TOOL_PAN


def test_midpoint_bow_curves_and_segment_subdivision(qtbot: QtBot) -> None:
    """Dragging midpoint bow handle curves a straight segment into a symmetrical circular arc."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    view.canvas.sketch_layer.set_nodes(
        [(0.0, 0.0), (600.0, 0.0), (600.0, 400.0), (0.0, 400.0)],
        closed=True,
        smooth=False,
    )
    assert len(view.canvas.sketch_layer.bow_handles) == 4
    specs_straight = view.canvas.sketch_layer.get_analytical_segments()
    assert all(s.kind == "straight" for s in specs_straight)

    # Drag midpoint bow handle of segment 0 outward by 120 mm
    bow_handle = view.canvas.sketch_layer.bow_handles[0]
    bow_handle.set_bow_programmatically(120.0)
    assert abs(view.canvas.sketch_layer.bow_offsets[0] - 120.0) < 1e-6

    specs_curved = view.canvas.sketch_layer.get_analytical_segments()
    assert specs_curved[0].kind == "curve"
    assert specs_curved[0].radius_mm is not None
    expected_r = (600.0 * 600.0) / (8.0 * 120.0) + 60.0
    assert abs(specs_curved[0].radius_mm - expected_r) < 1e-3
    assert specs_curved[0].sweep_deg > 10.0

    # Pure helper verification
    arc_spec = compute_bow_segment_spec((0.0, 0.0), (600.0, 0.0), -120.0)
    assert arc_spec.kind == "curve"
    assert arc_spec.direction == 1

    # Double-clicking / subdividing segment splits it into two segments with independent bow handles
    inserted = view.canvas.sketch_layer.insert_node_on_nearest_edge(300.0, 120.0)
    assert inserted == 1
    assert len(view.canvas.sketch_layer.nodes) == 5
    assert len(view.canvas.sketch_layer.bow_handles) == 5


def test_degree_aware_node_dissolution_hard_delete_and_endpoint_deletion(qtbot: QtBot) -> None:
    """Delete dissolves Degree-2 nodes; Shift+Delete breaks the loop; Delete removes Degree-1."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    # Closed 4-node loop: all nodes have Degree 2
    view.canvas.sketch_layer.set_nodes(
        [(0.0, 0.0), (500.0, 0.0), (500.0, 400.0), (0.0, 400.0)],
        closed=True,
        smooth=False,
    )
    assert view.canvas.sketch_layer.node_degree(1) == 2

    # Delete (dissolve) node 1 -> 3-node closed loop remains intact
    view.canvas.sketch_layer.handles[1].setSelected(True)
    qtbot.keyClick(view.canvas, Qt.Key.Key_Delete)
    assert len(view.canvas.sketch_layer.nodes) == 3
    assert view.canvas.sketch_layer.is_closed is True

    # Shift+Delete (hard-delete) node 0 on closed loop -> breaks loop open!
    view.canvas.sketch_layer.handles[0].setSelected(True)
    qtbot.keyClick(view.canvas, Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier)
    assert len(view.canvas.sketch_layer.nodes) == 2
    assert view.canvas.sketch_layer.is_closed is False

    # Endpoint node (Degree 1): Delete removes endpoint and attached segment
    assert view.canvas.sketch_layer.node_degree(0) == 1
    assert view.canvas.sketch_layer.node_degree(1) == 1
    view.canvas.sketch_layer.handles[1].setSelected(True)
    qtbot.keyClick(view.canvas, Qt.Key.Key_Delete)
    assert len(view.canvas.sketch_layer.nodes) == 1


def test_clear_track_preserves_sketch_and_track_opacity_slider(qtbot: QtBot) -> None:
    """Clear Track purges only Layer 3 pieces; Track Opacity slider fades track layer 0..100%."""
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    # Draw a closed oval and snap synchronously
    pts = [
        (
            600.0 + 500.0 * math.cos(2.0 * math.pi * i / 16.0),
            400.0 + 300.0 * math.sin(2.0 * math.pi * i / 16.0),
        )
        for i in range(16)
    ]
    view.canvas.sketch_layer.set_nodes(pts, closed=True, smooth=True)
    res = view.snap_to_modular_track()
    assert res is not None
    assert len(view.canvas.track_layer.pieces) >= 4
    assert view.properties_dock.btn_clear_track.isEnabled() is True

    # Track Opacity slider updates Layer 3 opacity smoothly
    assert view.properties_dock.track_opacity_slider.value() == 85
    view.properties_dock.track_opacity_slider.setValue(40)
    assert view.properties_dock.track_opacity_label.text() == "Track Opacity: 40%"
    assert abs(view.canvas.track_layer.opacity() - 0.40) < 1e-6

    view.properties_dock.track_opacity_slider.setValue(100)
    assert abs(view.canvas.track_layer.opacity() - 1.0) < 1e-6

    # Clicking Clear Track removes Layer 3 pieces & BOM while preserving Layer 2 sketch
    view.properties_dock.btn_clear_track.click()
    assert view.canvas.track_layer.pieces == []
    assert view.properties_dock.bom_table.rowCount() == 0
    assert len(view.canvas.sketch_layer.nodes) == 16
