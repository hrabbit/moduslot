"""Regression tests for 2D and 3D Bézier slot and conductor rail rendering."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import Blueprint2DCanvas, Blueprint3DCanvas, PartsManagerView
from slotforge.core.theme import ThemeManager


def test_bezier_2d_paths_have_full_opacity_and_solid_rail_pen(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """2D Bézier slots compile into continuous paths with full opacity and solid rail pens."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    part_bezier = engine.get_part("30373-A")
    assert part_bezier is not None

    canvas = Blueprint2DCanvas()
    qtbot.addWidget(canvas)
    canvas.set_part(part_bezier)

    rail_pen = canvas.make_rail_pen()
    slot_pen = canvas.make_slot_pen()
    assert rail_pen.color().alpha() == 255
    assert rail_pen.style() == Qt.PenStyle.SolidLine
    assert slot_pen.color().alpha() == 255
    assert slot_pen.style() == Qt.PenStyle.DashLine

    bezier_slots = [
        slot
        for slot in part_bezier.get("slots", [])
        if isinstance(slot, dict)
        and isinstance(slot.get("geometry"), dict)
        and slot["geometry"].get("type") == "cubic_bezier"
    ]
    assert len(bezier_slots) >= 1

    for slot in bezier_slots:
        center_path, left_path, right_path = canvas.build_slot_paths(
            slot,
            lambda x, y: QPointF(x, y),
        )
        assert not center_path.isEmpty()
        assert not left_path.isEmpty()
        assert not right_path.isEmpty()
        assert center_path.elementCount() == 64
        assert left_path.elementCount() == 64
        assert right_path.elementCount() == 64


def test_bezier_3d_extrusion_geometry_and_full_opacity_pens(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """3D extrusion produces valid finite geometry for Bézier slots with full-opacity pens."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    part_bezier = engine.get_part("30373-A")
    assert part_bezier is not None

    canvas_3d = Blueprint3DCanvas()
    qtbot.addWidget(canvas_3d)
    canvas_3d.set_part(part_bezier)

    assert canvas_3d.make_rail_pen().color().alpha() == 255
    assert canvas_3d.make_rail_pen().style() == Qt.PenStyle.SolidLine
    assert canvas_3d.make_groove_pen().color().alpha() == 255
    assert canvas_3d.make_groove_pen().style() == Qt.PenStyle.SolidLine
    assert canvas_3d.make_floor_pen().color().alpha() == 255

    extrusion = canvas_3d.build_extrusion_geometry(part_bezier)
    assert extrusion is not None
    assert len(extrusion["bottom_vertices"]) >= 3
    assert len(extrusion["top_vertices"]) == len(extrusion["bottom_vertices"])
    assert len(extrusion["side_quads"]) == len(extrusion["bottom_vertices"])
    assert len(extrusion["slots"]) == 2

    for slot_geom in extrusion["slots"]:
        for key in ("floor", "groove", "left_rail", "right_rail"):
            pts = slot_geom[key]
            assert len(pts) == 64
            for x, y, z in pts:
                assert math.isfinite(x)
                assert math.isfinite(y)
                assert math.isfinite(z)


def test_bezier_straight_and_arc_parts_render_uniformly_in_2d_and_3d(
    qtbot: QtBot,
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Straight, arc, and Bézier parts render cleanly in both 2D and 3D across themes."""
    assert isolated_runtime_root.name == ".slotforge"
    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern Dark", app=qapp)

    engine = PartsManagerEngine()
    engine.reload_catalog()

    view = PartsManagerView(engine=engine, theme_manager=theme_mgr)
    qtbot.addWidget(view)
    view.resize(1000, 600)
    view.show()

    for part_id in ("20509", "20577", "30373-A", "30362"):
        part = engine.get_part(part_id)
        if part is None:
            continue
        view.display_part(part)
        img_2d = view.canvas_2d.grab().toImage()
        img_3d = view.canvas_3d.grab().toImage()
        assert not img_2d.isNull()
        assert not img_3d.isNull()

    # Verify Bézier part renders rail pixels at full brightness (not chord-filled/washed out)
    part_30373_a = engine.get_part("30373-A")
    assert part_30373_a is not None
    view.display_part(part_30373_a)
    img_2d = view.canvas_2d.grab().toImage()
    rail_rgb = view.canvas_2d.theme_palette.conductor_rail
    bright_rail_pixels = 0
    for y in range(0, img_2d.height(), 2):
        for x in range(0, img_2d.width(), 2):
            c = img_2d.pixelColor(x, y)
            if (
                abs(c.red() - rail_rgb.red()) <= 25
                and abs(c.green() - rail_rgb.green()) <= 25
                and abs(c.blue() - rail_rgb.blue()) <= 25
            ):
                bright_rail_pixels += 1
    assert bright_rail_pixels > 20
