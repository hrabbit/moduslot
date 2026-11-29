"""Automated unit and UI tests for the Track Designer CAD Ruler / Measurement Tool."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QKeySequence, QPainter
from PySide6.QtWidgets import QStyleOptionGraphicsItem
from pytestqt.qtbot import QtBot

from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.ruler_overlay import (
    RulerOverlayItem,
    compute_ruler_metrics,
    format_badge_lines,
    format_distance,
    format_signed_distance,
    format_status_telemetry,
)
from modules.track_designer.ruler_tool import (
    RulerState,
    ToolMode,
    constrain_angle_45,
    project_point_to_segment,
)
from modules.track_designer.space_selector import SpaceUnderlayData
from modules.track_designer.view import TrackDesignerView
from slotforge.core.config import get_config_manager
from slotforge.services.event_bus import EventBus


class _MockPartsEngine:
    """Minimal PartsManagerEngine stub providing a deterministic straight track part."""

    def __init__(self, part_def: dict[str, Any]) -> None:
        self._parts = {part_def["part_number"]: part_def}

    def get_part(self, part_number: str) -> dict[str, Any] | None:
        return self._parts.get(part_number)

    def get_part_by_number(self, part_number: str) -> dict[str, Any] | None:
        return self._parts.get(part_number)

    def get_catalog(self, _criteria: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return list(self._parts.values())

    def get_brands(self) -> list[dict[str, Any]]:
        return [{"brand_id": "scalextric", "name": "Scalextric"}]

    def get_track_systems(self, _brand: str | None = None) -> list[dict[str, Any]]:
        return [{"system_id": "sport", "name": "Sport"}]

    def get_categories(self, _brand: str | None = None, _system: str | None = None) -> list[str]:
        return ["Straight"]


def _make_straight_part_def() -> dict[str, Any]:
    """Return a canonical 350mm x 156mm straight piece with ports, terminals, and slots."""
    return {
        "part_number": "C8205",
        "name": "Standard Straight 350mm",
        "brand_id": "scalextric",
        "system_id": "sport",
        "category": "Straight",
        "surface": {
            "boundary_polygon": [
                {"x": 0.0, "y": -78.0},
                {"x": 350.0, "y": -78.0},
                {"x": 350.0, "y": 78.0},
                {"x": 0.0, "y": 78.0},
            ]
        },
        "ports": [
            {
                "port_id": "PORT_ENTRY",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": -1.0, "dy": 0.0},
                "width_mm": 156.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_ENTRY_L0",
                        "lane_index": 0,
                        "position": {"x": 0.0, "y": -39.0},
                    },
                    {
                        "terminal_id": "PORT_ENTRY_L1",
                        "lane_index": 1,
                        "position": {"x": 0.0, "y": 39.0},
                    },
                ],
            },
            {
                "port_id": "PORT_EXIT",
                "position": {"x": 350.0, "y": 0.0},
                "normal": {"dx": 1.0, "dy": 0.0},
                "width_mm": 156.0,
                "terminals": [
                    {
                        "terminal_id": "PORT_EXIT_L0",
                        "lane_index": 0,
                        "position": {"x": 350.0, "y": -39.0},
                    },
                    {
                        "terminal_id": "PORT_EXIT_L1",
                        "lane_index": 1,
                        "position": {"x": 350.0, "y": 39.0},
                    },
                ],
            },
        ],
        "slots": [
            {
                "slot_id": "SLOT_L0",
                "geometry": {
                    "type": "line",
                    "start": {"x": 0.0, "y": -39.0},
                    "end": {"x": 350.0, "y": -39.0},
                },
            },
            {
                "slot_id": "SLOT_L1",
                "geometry": {
                    "type": "line",
                    "start": {"x": 0.0, "y": 39.0},
                    "end": {"x": 350.0, "y": 39.0},
                },
            },
        ],
    }


def _make_view(qtbot: QtBot) -> tuple[TrackDesignerView, TrackDesignerEngine, EventBus]:
    engine = TrackDesignerEngine()
    engine.set_parts_engine(_MockPartsEngine(_make_straight_part_def()))
    bus = EventBus()
    view = TrackDesignerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.resize(900, 650)
    view.show()
    qtbot.waitExposed(view)
    return view, engine, bus


def test_ruler_tool_toggle(qtbot: QtBot, isolated_runtime_root: Path) -> None:
    """Verify pressing M or triggering action activates MEASURE mode and sets CrossCursor."""
    del isolated_runtime_root
    view, _engine, _bus = _make_view(qtbot)
    canvas = view.canvas

    assert view.action_measure_tool.objectName() == "action_measure_tool"
    assert view.action_measure_tool.isCheckable() is True
    assert view.action_measure_tool.shortcut() == QKeySequence(Qt.Key.Key_M)
    assert view.tool_action_group.isExclusive() is True
    assert view.action_select_tool.isChecked() is True
    assert canvas.tool_mode == ToolMode.SELECT

    # Trigger via toolbar action
    view.action_measure_tool.setChecked(True)
    assert canvas.tool_mode == ToolMode.MEASURE
    assert canvas.viewport().cursor().shape() == Qt.CursorShape.CrossCursor
    assert view.action_measure_tool.isChecked() is True
    assert view.action_select_tool.isChecked() is False

    # Switch back via Select action
    view.action_select_tool.trigger()
    assert canvas.tool_mode == ToolMode.SELECT
    assert canvas.viewport().cursor().shape() == Qt.CursorShape.ArrowCursor
    assert view.action_select_tool.isChecked() is True

    # Activate via keyboard shortcut M on canvas
    canvas.setFocus()
    qtbot.keyClick(canvas, Qt.Key.Key_M)
    assert canvas.tool_mode == ToolMode.MEASURE
    assert canvas.viewport().cursor().shape() == Qt.CursorShape.CrossCursor
    assert view.action_measure_tool.isChecked() is True


def test_ruler_distance_calculation(isolated_runtime_root: Path) -> None:
    """Verify mathematical distance, ΔX, ΔY, and angle θ for known coordinate pairs."""
    del isolated_runtime_root
    p1 = QPointF(0.0, 0.0)
    p2 = QPointF(300.0, 400.0)
    metrics = compute_ruler_metrics(p1, p2)

    assert metrics.distance_mm == pytest.approx(500.0, abs=1e-6)
    assert metrics.dx_mm == pytest.approx(300.0, abs=1e-6)
    assert metrics.dy_mm == pytest.approx(400.0, abs=1e-6)
    assert metrics.angle_deg == pytest.approx(math.degrees(math.atan2(400.0, 300.0)), abs=1e-6)

    # Metric formatting
    primary_m, secondary_m = format_badge_lines(p1, p2, unit_system="metric")
    assert primary_m == "500.0 mm"
    assert "ΔX: +300.0 mm" in secondary_m
    assert "ΔY: +400.0 mm" in secondary_m
    assert "θ: 53.1°" in secondary_m

    # Imperial formatting
    primary_i, secondary_i = format_badge_lines(
        QPointF(0.0, 0.0),
        QPointF(350.0, 0.0),
        unit_system="imperial",
    )
    assert primary_i == "13.78 in"
    assert "ΔX: +13.78 in" in secondary_i
    assert "ΔY: +0.00 in" in secondary_i
    assert "θ: 0.0°" in secondary_i

    # Zero-length edge case
    zero_metrics = compute_ruler_metrics(QPointF(10.0, 20.0), QPointF(10.0, 20.0))
    assert zero_metrics.distance_mm == 0.0
    assert zero_metrics.angle_deg == 0.0
    assert format_distance(25.4, "imperial") == "1.00 in"
    assert format_signed_distance(-0.0, "metric") == "+0.0 mm"
    status = format_status_telemetry(p1, p2, unit_system="metric")
    assert "📏 Length: 500.0 mm" in status


def test_ruler_shift_angle_constraint(qtbot: QtBot, isolated_runtime_root: Path) -> None:
    """Verify holding Shift snaps diagonal inputs to exactly 0°, 45°, or 90°."""
    del isolated_runtime_root
    origin = QPointF(0.0, 0.0)

    # Near 0° (e.g. 10°) -> snaps to 0°
    p_near_0 = constrain_angle_45(origin, QPointF(100.0, 15.0))
    m_0 = compute_ruler_metrics(origin, p_near_0)
    assert m_0.angle_deg == pytest.approx(0.0, abs=1e-6)
    assert p_near_0.y() == pytest.approx(0.0, abs=1e-6)

    # Near 45° (e.g. 40°) -> snaps to 45°
    p_near_45 = constrain_angle_45(origin, QPointF(100.0, 84.0))
    m_45 = compute_ruler_metrics(origin, p_near_45)
    assert m_45.angle_deg == pytest.approx(45.0, abs=1e-6)
    assert p_near_45.x() == pytest.approx(p_near_45.y(), abs=1e-6)

    # Near 90° (e.g. 82°) -> snaps to 90°
    p_near_90 = constrain_angle_45(origin, QPointF(12.0, 100.0))
    m_90 = compute_ruler_metrics(origin, p_near_90)
    assert m_90.angle_deg == pytest.approx(90.0, abs=1e-6)
    assert p_near_90.x() == pytest.approx(0.0, abs=1e-6)

    # Interactive test via RulerTool with ShiftModifier
    view, engine, _bus = _make_view(qtbot)
    engine.set_snap_enabled(False)
    canvas = view.canvas
    canvas.set_tool_mode(ToolMode.MEASURE)
    canvas.ruler_tool.handle_mouse_press(QPointF(0.0, 0.0), Qt.KeyboardModifier.NoModifier, canvas)
    canvas.ruler_tool.handle_mouse_move(
        QPointF(100.0, 80.0),
        Qt.KeyboardModifier.ShiftModifier,
        canvas,
    )
    metrics = canvas.ruler_tool.metrics()
    assert metrics is not None
    assert metrics.angle_deg == pytest.approx(45.0, abs=1e-6)


def test_ruler_snapping_to_port(qtbot: QtBot, isolated_runtime_root: Path) -> None:
    """Mock a placed track piece with ports; verify cursor near a port/terminal snaps directly."""
    del isolated_runtime_root
    view, engine, _bus = _make_view(qtbot)
    canvas = view.canvas
    engine.set_snap_enabled(True)

    piece = engine.place_at_position("C8205", 100.0, 200.0)
    assert piece is not None

    # PORT_EXIT center is at (100 + 350, 200) = (450, 200)
    snap_port = canvas.ruler_tool.snap_point(QPointF(454.0, 203.0), canvas)
    assert snap_port.snapped is True
    assert snap_port.source == "port"
    assert snap_port.point.x() == pytest.approx(450.0, abs=1e-6)
    assert snap_port.point.y() == pytest.approx(200.0, abs=1e-6)

    # PORT_EXIT_L1 terminal is at (450, 239)
    snap_term = canvas.ruler_tool.snap_point(QPointF(452.0, 241.0), canvas)
    assert snap_term.snapped is True
    assert snap_term.source == "terminal"
    assert snap_term.point.x() == pytest.approx(450.0, abs=1e-6)
    assert snap_term.point.y() == pytest.approx(239.0, abs=1e-6)

    # Bounding box corner at (450, 278)
    snap_corner = canvas.ruler_tool.snap_point(QPointF(453.0, 280.0), canvas)
    assert snap_corner.snapped is True
    assert snap_corner.source == "piece_corner"
    assert snap_corner.point.x() == pytest.approx(450.0, abs=1e-6)
    assert snap_corner.point.y() == pytest.approx(278.0, abs=1e-6)

    # Disabling snap returns raw coordinates
    engine.set_snap_enabled(False)
    unsnapped = canvas.ruler_tool.snap_point(QPointF(454.0, 203.0), canvas)
    assert unsnapped.snapped is False
    assert unsnapped.point == QPointF(454.0, 203.0)


def test_ruler_snapping_to_space_vertex(qtbot: QtBot, isolated_runtime_root: Path) -> None:
    """Load a mock space polygon; verify cursor near a wall vertex or edge snaps directly."""
    del isolated_runtime_root
    view, engine, _bus = _make_view(qtbot)
    canvas = view.canvas
    engine.set_snap_enabled(True)

    underlay = SpaceUnderlayData(
        name="Garage Table",
        path=Path("garage.space.json"),
        outer_polygons=(((0.0, 0.0), (2400.0, 0.0), (2400.0, 1200.0), (0.0, 1200.0)),),
        hole_polygons=(),
    )
    assert canvas.set_space_underlay_data(underlay) is True

    # Near vertex (2400, 1200)
    snap_v = canvas.ruler_tool.snap_point(QPointF(2406.0, 1195.0), canvas)
    assert snap_v.snapped is True
    assert snap_v.source == "space_vertex"
    assert snap_v.point.x() == pytest.approx(2400.0, abs=1e-6)
    assert snap_v.point.y() == pytest.approx(1200.0, abs=1e-6)

    # Near top wall edge at x=1200, y=5 -> projects onto (1200, 0)
    snap_e = canvas.ruler_tool.snap_point(QPointF(1200.0, 5.0), canvas)
    assert snap_e.snapped is True
    assert snap_e.source == "space_edge"
    assert snap_e.point.x() == pytest.approx(1200.0, abs=1e-6)
    assert snap_e.point.y() == pytest.approx(0.0, abs=1e-6)

    # Grid intersection snap away from walls/pieces (grid spacing 50mm)
    canvas.set_grid_spacing_mm(50.0)
    canvas.set_show_grid(True)
    snap_g = canvas.ruler_tool.snap_point(QPointF(504.0, 503.0), canvas)
    assert snap_g.snapped is True
    assert snap_g.source == "grid"
    assert snap_g.point.x() == pytest.approx(500.0, abs=1e-6)
    assert snap_g.point.y() == pytest.approx(500.0, abs=1e-6)

    # Degenerate zero-length segment projection helper check
    px, py, dist = project_point_to_segment(3.0, 4.0, 0.0, 0.0, 0.0, 0.0)
    assert (px, py, dist) == pytest.approx((0.0, 0.0, 5.0))


def test_ruler_escape_cancellation(qtbot: QtBot, isolated_runtime_root: Path) -> None:
    """Verify pressing Esc removes the overlay item and returns tool mode to SELECT."""
    del isolated_runtime_root
    view, engine, bus = _make_view(qtbot)
    canvas = view.canvas
    engine.set_snap_enabled(False)

    status_updates: list[tuple[str, str]] = []
    bus.status_badge_updated.connect(lambda badge, msg: status_updates.append((badge, msg)))

    canvas.set_tool_mode(ToolMode.MEASURE)
    assert canvas.ruler_overlay is not None
    assert canvas.ruler_overlay.scene() is canvas.scene()

    # Two-click measurement -> PINNED
    no_mod = Qt.KeyboardModifier.NoModifier
    canvas.ruler_tool.handle_mouse_press(QPointF(0.0, 0.0), no_mod, canvas)
    canvas.ruler_tool.handle_mouse_release(QPointF(0.0, 0.0), no_mod, canvas)
    assert canvas.ruler_tool.state == RulerState.MEASURING

    canvas.ruler_tool.handle_mouse_move(QPointF(300.0, 400.0), no_mod, canvas)
    canvas._sync_ruler_overlay()
    assert any("500.0 mm" in msg for _badge, msg in status_updates)

    canvas.ruler_tool.handle_mouse_press(QPointF(300.0, 400.0), no_mod, canvas)
    canvas._sync_ruler_overlay()
    assert canvas.ruler_tool.state == RulerState.PINNED
    assert canvas.ruler_overlay is not None
    assert canvas.ruler_overlay.has_measurement is True

    # Press Esc -> clears overlay and returns to SELECT
    canvas.setFocus()
    qtbot.keyClick(canvas, Qt.Key.Key_Escape)

    assert canvas.tool_mode == ToolMode.SELECT
    assert canvas.ruler_overlay is None
    assert canvas.ruler_tool.state == RulerState.IDLE
    assert canvas.viewport().cursor().shape() == Qt.CursorShape.ArrowCursor
    assert view.action_select_tool.isChecked() is True
    assert view.action_measure_tool.isChecked() is False
    assert status_updates[-1] == ("", "Ready")


def test_ruler_click_and_drag_and_overlay_painting(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Verify click-and-drag locking, units reactivity, and QPainter rendering of overlay."""
    del isolated_runtime_root
    view, engine, bus = _make_view(qtbot)
    canvas: TrackCanvas = view.canvas
    engine.set_snap_enabled(False)

    no_mod = Qt.KeyboardModifier.NoModifier
    canvas.set_tool_mode(ToolMode.MEASURE)
    canvas.ruler_tool.handle_mouse_press(QPointF(10.0, 20.0), no_mod, canvas)
    canvas.ruler_tool.handle_mouse_move(QPointF(110.0, 20.0), no_mod, canvas)
    canvas.ruler_tool.handle_mouse_release(QPointF(110.0, 20.0), no_mod, canvas)
    canvas._sync_ruler_overlay()

    assert canvas.ruler_tool.state == RulerState.PINNED
    overlay = canvas.ruler_overlay
    assert isinstance(overlay, RulerOverlayItem)
    assert overlay.boundingRect().width() > 100.0

    # Render overlay onto an offscreen QImage to verify paint() executes cleanly with snap halo
    overlay.set_snap_indicator(QPointF(110.0, 20.0), "port")
    image = QImage(400, 300, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        overlay.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()

    # Switch unit preference to imperial and verify units_changed slot updates status bar
    status_updates: list[tuple[str, str]] = []
    bus.status_badge_updated.connect(lambda badge, msg: status_updates.append((badge, msg)))
    get_config_manager().set("general", "units", "imperial")
    bus.units_changed.emit("imperial")
    assert any("in" in msg for _badge, msg in status_updates)
    get_config_manager().set("general", "units", "metric")


def test_ruler_overlay_properties_and_edge_cases(isolated_runtime_root: Path) -> None:
    """Exercise RulerOverlayItem accessors, zero-length painting, and clear()."""
    del isolated_runtime_root
    overlay = RulerOverlayItem()
    assert overlay.p1 is None
    assert overlay.p2 is None
    assert overlay.snap_point is None
    assert overlay.snap_source == ""
    assert overlay.metrics() is None
    assert overlay.boundingRect().isEmpty()

    overlay.set_accent_color("#38BDF8")
    overlay.set_unit_system("imperial")
    overlay.set_points(QPointF(50.0, 50.0), QPointF(50.0, 50.0))
    overlay.set_snap_indicator(QPointF(50.0, 50.0), "grid")

    assert overlay.p1 == QPointF(50.0, 50.0)
    assert overlay.p2 == QPointF(50.0, 50.0)
    assert overlay.snap_point == QPointF(50.0, 50.0)
    assert overlay.snap_source == "grid"
    zero_m = overlay.metrics()
    assert zero_m is not None
    assert zero_m.distance_mm == 0.0

    # Paint zero-length measurement (exercises default perpendicular witness tick branch)
    image = QImage(200, 200, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        overlay.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()

    overlay.clear()
    assert overlay.p1 is None
    assert overlay.snap_point is None
    assert overlay.has_measurement is False


def test_ruler_canvas_mouse_events_and_theme_sync(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Verify live viewport mouse events, hover telemetry, theme sync, and right-click cancel."""
    del isolated_runtime_root
    view, engine, _bus = _make_view(qtbot)
    canvas = view.canvas
    engine.set_snap_enabled(True)
    canvas.set_show_grid(True)

    # Edge cases on RulerTool helpers
    assert constrain_angle_45(QPointF(5.0, 5.0), QPointF(5.0, 5.0)) == QPointF(5.0, 5.0)
    assert canvas.ruler_tool.snap_threshold_scene == 15.0
    assert canvas.ruler_tool.metrics() is None
    assert canvas.ruler_tool.status_text() == ""

    # Activate Measure mode via string/enum and verify idempotency
    canvas.set_tool_mode(ToolMode.MEASURE)
    canvas.set_tool_mode(ToolMode.MEASURE)
    assert canvas.tool_mode == ToolMode.MEASURE

    # Hover move while IDLE updates snap halo and cursor coordinate status
    vp_origin = canvas.mapFromScene(QPointF(0.0, 0.0))
    vp_target = canvas.mapFromScene(QPointF(200.0, 0.0))
    qtbot.mouseMove(canvas.viewport(), vp_origin)
    qtbot.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=vp_origin)
    qtbot.mouseMove(canvas.viewport(), vp_target)
    qtbot.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=vp_target)

    assert canvas.ruler_tool.state == RulerState.PINNED
    assert canvas.ruler_overlay is not None

    # Theme change updates active ruler overlay accent color cleanly
    canvas._on_theme_changed()

    # Right-click cancels ruler mode and restores SELECT
    qtbot.mousePress(canvas.viewport(), Qt.MouseButton.RightButton, pos=vp_target)
    assert canvas.tool_mode == ToolMode.SELECT
    assert canvas.ruler_overlay is None

    # Clear underlay data helper returns True for None and False for invalid underlay
    assert canvas.set_space_underlay_data(None) is True
    empty_underlay = SpaceUnderlayData(
        name="Empty",
        path=Path("empty.space.json"),
        outer_polygons=(),
        hole_polygons=(),
    )
    assert canvas.set_space_underlay_data(empty_underlay) is False
