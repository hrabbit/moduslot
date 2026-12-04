"""Tests verifying strict separation between Clear Lines and Clear Track actions."""

from __future__ import annotations

import math

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.view import SketcherView


def _make_oval() -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(16):
        pts.append((-350.0 + 700.0 * (i / 16.0), -292.0))
    for i in range(20):
        ang = -math.pi / 2.0 + math.pi * (i / 20.0)
        pts.append((350.0 + 292.0 * math.cos(ang), 292.0 * math.sin(ang)))
    for i in range(16):
        pts.append((350.0 - 700.0 * (i / 16.0), 292.0))
    for i in range(20):
        ang = math.pi / 2.0 + math.pi * (i / 20.0)
        pts.append((-350.0 + 292.0 * math.cos(ang), 292.0 * math.sin(ang)))
    return pts


def test_clear_lines_preserves_track_and_clear_track_preserves_lines(qtbot: QtBot) -> None:
    """Clear Lines purges only strokes; Clear Track purges only pieces/BOM and disables itself."""
    pm = PartsManagerEngine()
    pm.reload_catalog()
    engine = SketcherEngine(parts_engine=pm)
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    assert view.toolbar.action_clear_track.isEnabled() is False

    view.canvas.set_space_polygons(
        [[(-1200.0, -600.0), (1200.0, -600.0), (1200.0, 600.0), (-1200.0, 600.0)]]
    )
    oval = _make_oval()
    view.canvas.set_stroke(oval, closed=True)
    res = view.generate_track_sync()
    assert res is not None and res.success is True
    assert len(view.canvas.track_item.pieces) > 0
    assert view.properties_dock.bom_table.rowCount() > 0
    assert view.toolbar.action_clear_track.isEnabled() is True

    # 1. Clear Lines leaves generated track & BOM completely intact
    view.clear_lines()
    assert view.canvas.stroke_points == []
    assert len(view.canvas.track_item.pieces) > 0
    assert view.properties_dock.bom_table.rowCount() > 0
    assert view.toolbar.action_clear_track.isEnabled() is True

    # 2. Restore stroke, then Clear Track leaves stroke lines intact and disables Clear Track
    view.canvas.set_stroke(oval, closed=True)
    view.clear_track()
    assert len(view.canvas.stroke_points) == len(oval)
    assert view.canvas.track_item.pieces == []
    assert view.properties_dock.bom_table.rowCount() == 0
    assert view.toolbar.action_clear_track.isEnabled() is False
    assert view.properties_dock.btn_export_designer.isEnabled() is False
