"""Tests for the 4-layer SketcherCanvas Z-ordering, persistence, and live regeneration."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtGui import QColor, QPixmap
from pytestqt.qtbot import QtBot

from modules.sketcher.canvas import (
    Z_LAYER_BACKDROP_BEHIND,
    Z_LAYER_BACKDROP_OVERLAY,
    Z_LAYER_SKETCH,
    Z_LAYER_SPACE,
    Z_LAYER_TRACK,
    SketcherCanvas,
)
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.view import SketcherView


def _write_sample_space_json(path: Path) -> Path:
    payload = {
        "name": "Test Table",
        "handles": [
            {"id": "h1", "position": {"x": -100.0, "y": -100.0}},
            {"id": "h2", "position": {"x": 1500.0, "y": -100.0}},
            {"id": "h3", "position": {"x": 1500.0, "y": 900.0}},
            {"id": "h4", "position": {"x": -100.0, "y": 900.0}},
        ],
        "segments": [
            {"id": "s1", "handle_a_id": "h1", "handle_b_id": "h2", "bow_offset": 0.0},
            {"id": "s2", "handle_a_id": "h2", "handle_b_id": "h3", "bow_offset": 0.0},
            {"id": "s3", "handle_a_id": "h3", "handle_b_id": "h4", "bow_offset": 0.0},
            {"id": "s4", "handle_a_id": "h4", "handle_b_id": "h1", "bow_offset": 0.0},
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_canvas_layer_z_ordering_and_onion_skin_toggle(qtbot: QtBot) -> None:
    canvas = SketcherCanvas()
    qtbot.addWidget(canvas)

    assert canvas.space_layer.zValue() == Z_LAYER_SPACE == 0.0
    assert canvas.backdrop_layer.zValue() == Z_LAYER_BACKDROP_BEHIND == 1.0
    assert canvas.sketch_layer.zValue() == Z_LAYER_SKETCH == 2.0
    assert canvas.track_layer.zValue() == Z_LAYER_TRACK == 3.0

    # Strict default ordering: Space < Image < Sketch < Track
    assert (
        canvas.space_layer.zValue()
        < canvas.backdrop_layer.zValue()
        < canvas.sketch_layer.zValue()
        < canvas.track_layer.zValue()
    )

    # Toggle Onion-Skin Overlay: Image jumps to Z=4 (above Track)
    canvas.set_onion_skin(True)
    assert canvas.backdrop_layer.is_onion_skin is True
    assert canvas.backdrop_layer.zValue() == Z_LAYER_BACKDROP_OVERLAY == 4.0
    assert canvas.backdrop_layer.zValue() > canvas.track_layer.zValue()

    # Toggle back to Behind Track: Image returns to Z=1
    canvas.set_onion_skin(False)
    assert canvas.backdrop_layer.is_onion_skin is False
    assert canvas.backdrop_layer.zValue() == Z_LAYER_BACKDROP_BEHIND == 1.0


def test_backdrop_opacity_calibration_and_persistence_across_regenerations(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    # Load Space underlay (Layer 0)
    space_file = _write_sample_space_json(tmp_path / "room.json")
    assert view.canvas.set_space_underlay(space_file) is True

    # Load Backdrop image (Layer 1)
    pm = QPixmap(200, 120)
    pm.fill(QColor("#ffffff"))
    view.canvas.backdrop_layer.set_pixmap_direct(pm, mm_per_pixel=2.0)
    assert view.canvas.backdrop_layer.opacity_percent == 60

    view.canvas.set_backdrop_opacity(35)
    assert view.canvas.backdrop_layer.opacity_percent == 35

    # Calibrate: 100 scene units => 200 mm real world (doubles mm_per_pixel from 2.0 to 4.0)
    new_scale = view.apply_scale_calibration((0.0, 0.0), (100.0, 0.0), 200.0)
    assert abs(new_scale - 4.0) < 1e-6

    # Draw editable oval nodes on Layer 2
    nodes = [
        (0.0, 0.0),
        (700.0, 0.0),
        (992.0, 292.0),
        (700.0, 584.0),
        (0.0, 584.0),
        (-292.0, 292.0),
    ]
    view.canvas.sketch_layer.set_nodes(nodes, closed=True, smooth=True)
    result1 = view.regenerate_track()
    assert result1 is not None
    assert len(view.canvas.track_layer.pieces) == len(result1.pieces)

    # Verify Layers 0, 1, and 2 persisted intact across regeneration
    assert view.canvas.space_layer.underlay_data is not None
    assert not view.canvas.backdrop_layer.pixmap().isNull()
    assert len(view.canvas.sketch_layer.nodes) == len(nodes)
    assert view.canvas.sketch_layer.has_boundary_violation is True  # (-292, 292) is outside x=-100


def test_moving_sketch_node_is_passive_until_explicit_snap(qtbot: QtBot) -> None:
    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    nodes = [
        (0.0, 0.0),
        (700.0, 0.0),
        (992.0, 292.0),
        (700.0, 584.0),
        (0.0, 584.0),
        (-292.0, 292.0),
    ]
    view.canvas.sketch_layer.set_nodes(nodes, closed=True, smooth=True)
    res_before = view.snap_to_modular_track()
    assert res_before is not None
    len_before = res_before.sketch_length_mm

    # Move node 1 further right by 350mm and release -> passive (no auto-recalculate)
    handle = view.canvas.sketch_layer.handles[1]
    handle.move_programmatically(1050.0, 0.0)
    assert engine.last_result is res_before

    # Explicit Snap recalculates with the updated stroke geometry
    res_after = view.snap_to_modular_track()
    assert res_after is not None
    assert res_after.sketch_length_mm > len_before
    assert len(view.canvas.track_layer.pieces) == len(res_after.pieces)


def test_insert_and_delete_sketch_nodes(qtbot: QtBot) -> None:
    canvas = SketcherCanvas()
    qtbot.addWidget(canvas)

    canvas.sketch_layer.set_nodes([(0.0, 0.0), (400.0, 0.0), (400.0, 400.0)], closed=True)
    assert len(canvas.sketch_layer.nodes) == 3

    inserted_idx = canvas.sketch_layer.insert_node_on_nearest_edge(200.0, 5.0)
    assert inserted_idx == 1
    assert len(canvas.sketch_layer.nodes) == 4

    canvas.sketch_layer.handles[1].setSelected(True)
    removed = canvas.sketch_layer.remove_selected_nodes()
    assert removed == 1
    assert len(canvas.sketch_layer.nodes) == 3


def test_canvas_tools_clear_and_view_controls(qtbot: QtBot, tmp_path: Path) -> None:
    from PySide6.QtCore import QPoint, Qt

    from modules.sketcher.canvas import (
        TOOL_CALIBRATE,
        TOOL_FREEHAND,
        TOOL_POLYLINE,
        TOOL_SELECT,
        TOOL_SPLINE,
    )

    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.resize(600, 400)
    view.show()

    # Tool switches via streamlined actions & canvas setters
    view.action_eraser.trigger()
    assert view.canvas.active_tool == "eraser"
    view.action_pan.trigger()
    assert view.canvas.active_tool == "pan"
    view.action_pen.trigger()
    assert view.canvas.active_tool == "pen"
    view.canvas.set_active_tool(TOOL_FREEHAND)
    assert view.canvas.active_tool == TOOL_FREEHAND
    view.canvas.set_active_tool(TOOL_POLYLINE)
    assert view.canvas.active_tool == TOOL_POLYLINE
    view.canvas.set_active_tool(TOOL_CALIBRATE)
    assert view.canvas.active_tool == TOOL_CALIBRATE
    view.canvas.set_active_tool(TOOL_SPLINE)
    assert view.canvas.active_tool == TOOL_SPLINE

    # Click 3 points with Spline tool to create a loop
    vp = view.canvas.viewport()
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(300, 100))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(200, 260))
    assert len(view.canvas.sketch_layer.nodes) == 3
    assert view.is_dirty() is True

    # Double-click inserts a node; Delete key removes selected node
    qtbot.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(200, 100))
    assert len(view.canvas.sketch_layer.nodes) == 4
    view.canvas.sketch_layer.handles[0].setSelected(True)
    qtbot.keyClick(view.canvas, Qt.Key.Key_Delete)
    assert len(view.canvas.sketch_layer.nodes) == 3

    # Clear sketch clears Layer 2 & Layer 3 but preserves Layer 0/1
    view.clear_sketch()
    assert view.canvas.sketch_layer.nodes == []
    assert view.canvas.track_layer.pieces == []
    assert view.is_dirty() is False

    # Ghost mode toggle & select tool
    view.canvas.track_layer.set_ghost_mode(False)
    assert view.canvas.track_layer.ghost_mode is False
    view.canvas.set_active_tool(TOOL_SELECT)
    assert view.canvas.active_tool == TOOL_SELECT

    # Spaces disabled hides choices safely
    view.set_spaces_enabled(False)
    assert view.space_combo.isEnabled() is False
    view.set_spaces_enabled(True)
    assert view.space_combo.isEnabled() is True

    # Invalid image path returns False cleanly
    assert view.import_image(tmp_path / "does_not_exist.png") is False


def test_canvas_freehand_pan_wheel_calibration_and_space_holes(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent

    from modules.sketcher.canvas import TOOL_CALIBRATE, TOOL_FREEHAND
    from modules.track_designer.space_selector import SpaceUnderlayData

    canvas = SketcherCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(600, 400)
    canvas.show()

    # Space underlay with outer polygon and an inner hole
    space_data = SpaceUnderlayData(
        name="Table With Hole",
        path=tmp_path / "hole.json",
        outer_polygons=(((0.0, 0.0), (1000.0, 0.0), (1000.0, 800.0), (0.0, 800.0)),),
        hole_polygons=(((400.0, 300.0), (600.0, 300.0), (600.0, 500.0), (400.0, 500.0)),),
    )
    canvas.space_layer.set_underlay_data(space_data)
    assert canvas.space_layer.contains_point(100.0, 100.0) is True
    assert canvas.space_layer.contains_point(500.0, 400.0) is False  # Inside hole
    assert canvas.space_layer.contains_point(-50.0, 100.0) is False  # Outside outer

    # Backdrop load error & zero-dist calibration guard
    assert canvas.backdrop_layer.load_image(tmp_path / "missing.png") is False
    assert canvas.backdrop_layer.image_path is None
    assert canvas.backdrop_layer.apply_calibration((0.0, 0.0), (0.0, 0.0), 100.0) == (
        canvas.backdrop_layer.mm_per_pixel
    )

    # Freehand drag gesture creates smoothed nodes
    canvas.set_active_tool(TOOL_FREEHAND)
    vp = canvas.viewport()
    qtbot.mousePress(vp, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    for pt in (QPoint(180, 100), QPoint(260, 140), QPoint(260, 220), QPoint(140, 220)):
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(pt),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        canvas.mouseMoveEvent(ev)
    qtbot.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=QPoint(140, 220))
    assert len(canvas.sketch_layer.nodes) >= 3

    # Calibration two-click emits calibration_points_ready
    cal_hits: list[tuple[tuple[float, float], tuple[float, float]]] = []
    canvas.calibration_points_ready.connect(lambda p1, p2: cal_hits.append((p1, p2)))
    canvas.set_active_tool(TOOL_CALIBRATE)
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(200, 100))
    assert len(cal_hits) == 1

    # Middle-button pan & wheel zoom
    qtbot.mousePress(vp, Qt.MouseButton.MiddleButton, pos=QPoint(150, 150))
    pan_ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(180.0, 170.0),
        Qt.MouseButton.MiddleButton,
        Qt.MouseButton.MiddleButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mouseMoveEvent(pan_ev)
    qtbot.mouseRelease(vp, Qt.MouseButton.MiddleButton, pos=QPoint(180, 170))

    wheel_ev = QWheelEvent(
        QPointF(150.0, 150.0),
        QPointF(150.0, 150.0),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    canvas.wheelEvent(wheel_ev)

    # remove_node & append_node helpers
    idx = canvas.sketch_layer.append_node(50.0, 50.0)
    assert canvas.sketch_layer.remove_node(idx) is True
    assert canvas.sketch_layer.remove_node(999) is False
