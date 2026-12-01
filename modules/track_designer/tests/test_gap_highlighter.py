"""Tests for canvas GapIndicatorItem highlighting and TrackCanvas.locate_gap()."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QStyleOptionGraphicsItem
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import GapIndicatorItem, TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import PlacedPiece
from modules.track_designer.view import TrackDesignerView


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_gap_indicator_item_created_for_open_seam_and_paints_cleanly(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """An open gap <= 200 mm creates GapIndicatorItem with beacons, dashed line, and CAD badge."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)
    canvas.show()

    # Place two straights with a 50 mm open gap between them (350 mm piece, second starts at y=400)
    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("C8205", 0.0, 400.0, snap=False)
    assert p1 is not None and p2 is not None

    # Heavy gap analysis is debounced: nothing is evaluated until the edit burst settles
    assert canvas.circuit_analysis_pending is True
    assert canvas.gap_indicator_item is None
    qtbot.waitUntil(lambda: canvas.gap_indicator_item is not None, timeout=2000)
    assert canvas.circuit_analysis_pending is False

    indicator = canvas.gap_indicator_item
    assert isinstance(indicator, GapIndicatorItem)
    assert indicator.gap_mm == pytest.approx(50.0, abs=0.5)
    assert indicator.angle_deg == pytest.approx(0.0, abs=0.5)
    assert "Gap: 50.0 mm" in indicator.badge_text
    assert "θ: 0.0°" in indicator.badge_text
    assert indicator.midpoint.y() == pytest.approx(375.0, abs=0.5)
    assert indicator.boundingRect().width() > 0.0

    # Exercise pulsation update and paint() onto an offscreen QImage
    indicator.set_pulse_phase(0.25)
    img = QImage(320, 320, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        indicator.paint(painter, QStyleOptionGraphicsItem(), None)
    finally:
        painter.end()

    # Closing the gap removes GapIndicatorItem from the scene
    engine.move_pieces([p2.instance_id], 0.0, -50.0)
    canvas.flush_circuit_analysis()
    # Only outer ends (y=0 and y=700, 700 mm > 200 mm) remain open -> indicator hidden
    assert canvas.gap_indicator_item is None


def test_locate_gap_centers_viewport_and_dock_button_triggers_it(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Clicking '[ 🎯 Locate Gap ]' in TrackPropertiesDock centers the canvas on the gap."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()

    # Empty canvas -> Locate Gap button hidden and locate_gap() returns False
    assert view.properties_widget.btn_locate_gap.isHidden() is True
    assert view.canvas.locate_gap() is False

    # Place two pieces far from the origin at x=2500, y=1800 with a 60 mm gap
    p1 = PlacedPiece(
        instance_id="p1",
        part_number="C8205",
        system_id="scalextric_sport_132",
        position=(2500.0, 1800.0),
    )
    p2 = PlacedPiece(
        instance_id="p2",
        part_number="C8205",
        system_id="scalextric_sport_132",
        position=(2500.0, 2210.0),
    )
    engine.graph.add_piece(p1)
    engine.graph.add_piece(p2)
    engine.select_piece(None)
    engine.circuit_changed.emit()
    view.flush_circuit_analysis()

    # Dock must expose Locate Gap button
    assert view.properties_widget.btn_locate_gap.isHidden() is False
    indicator = view.canvas.gap_indicator_item
    assert indicator is not None
    expected_mid: QPointF = indicator.midpoint

    # Pan far away from the gap first
    view.canvas.centerOn(-4000.0, -4000.0)
    before_center = view.canvas.mapToScene(view.canvas.viewport().rect().center())
    assert abs(before_center.x() - expected_mid.x()) > 500.0

    # Click Locate Gap button in the dock
    view.properties_widget.btn_locate_gap.click()
    after_center = view.canvas.mapToScene(view.canvas.viewport().rect().center())
    assert after_center.x() == pytest.approx(expected_mid.x(), abs=15.0)
    assert after_center.y() == pytest.approx(expected_mid.y(), abs=15.0)
