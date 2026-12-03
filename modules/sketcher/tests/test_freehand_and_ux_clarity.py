"""Tests for Task 92: fluid freehand drawing, Tomy AFX catalog, New Sketch, and UI clarity."""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QLabel, QMessageBox, QSizePolicy
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.canvas import (
    COLOR_SKETCH_STROKE,
    COLOR_SPACE_STROKE,
    TOOL_PEN,
    _deduplicate_points,
    _rdp_simplify,
)
from modules.sketcher.dock import GENERATE_BUTTON_TEXT
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.module import SketcherModule
from modules.sketcher.view import SketcherView
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.ui.button_bar import (
    BUTTON_BAR_HEIGHT_PX,
    BUTTON_BAR_TEXT_UNDER_HEIGHT_PX,
    SFButtonBar,
)


def test_freehand_drag_smoothing_and_25mm_auto_loop_close(qtbot: QtBot) -> None:
    """Dragging with Pen draws smoothed freehand strokes and auto-closes within 25mm of start."""
    # Pure deduplication & RDP sanity
    noisy = [(0.0, 0.0), (1.0, 0.5), (2.0, 0.2), (100.0, 0.0), (200.0, 1.0), (200.0, 200.0)]
    deduped = _deduplicate_points(noisy, min_dist_mm=8.0)
    assert len(deduped) < len(noisy)
    simplified = _rdp_simplify(deduped, epsilon_mm=10.0)
    assert simplified[0] == (0.0, 0.0)
    assert simplified[-1] == (200.0, 200.0)
    assert len(simplified) <= len(deduped)

    engine = SketcherEngine()
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()
    view.canvas.resetTransform()

    assert view.canvas.active_tool == TOOL_PEN
    vp = view.canvas.viewport()

    # Drag a closed loop ending within 10mm (< 25mm) of start
    start_pt = QPoint(150, 150)
    drag_pts = [
        QPoint(250, 150),
        QPoint(350, 200),
        QPoint(350, 320),
        QPoint(220, 350),
        QPoint(140, 260),
        QPoint(155, 155),
    ]
    qtbot.mousePress(vp, Qt.MouseButton.LeftButton, pos=start_pt)
    for pt in drag_pts:
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(pt),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        view.canvas.mouseMoveEvent(ev)
    qtbot.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=drag_pts[-1])

    assert len(view.canvas.sketch_layer.nodes) >= 3
    assert view.canvas.sketch_layer.is_closed is True


def test_brand_dropdown_includes_tomy_afx_and_ho_system(qtbot: QtBot) -> None:
    """Brand dropdown dynamically lists Tomy AFX and AFX HO (1:64) from parts_manager."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()

    engine = SketcherEngine(parts_engine=parts_engine)
    view = SketcherView(engine=engine)
    qtbot.addWidget(view)

    brand_ids = [view.brand_combo.itemData(i) for i in range(view.brand_combo.count())]
    brand_names = [view.brand_combo.itemText(i) for i in range(view.brand_combo.count())]
    assert "afx" in brand_ids
    assert any("afx" in name.lower() for name in brand_names)

    afx_idx = view.brand_combo.findData("afx")
    view.brand_combo.setCurrentIndex(afx_idx)
    sys_ids = [view.system_combo.itemData(i) for i in range(view.system_combo.count())]
    sys_names = [view.system_combo.itemText(i) for i in range(view.system_combo.count())]
    assert "afx_ho_164" in sys_ids
    assert any("1:64" in name for name in sys_names)


def test_new_sketch_confirmation_and_distinct_clear_lines_vs_clear_track(
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """File -> New Sketch (Ctrl+N) prompts confirmation; Clear Lines & Clear Track are distinct."""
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

    # File menu exposes New Sketch
    menus = mod.get_menu_items()
    assert "File" in menus
    assert view.action_new_sketch in menus["File"]

    # Set a space boundary, draw a closed oval, and generate track
    view.canvas.set_rectangular_boundary(2400.0, 1200.0)
    pts = [
        (
            1200.0 + 500.0 * math.cos(2.0 * math.pi * i / 16.0),
            600.0 + 300.0 * math.sin(2.0 * math.pi * i / 16.0),
        )
        for i in range(16)
    ]
    view.canvas.sketch_layer.set_nodes(pts, closed=True, smooth=True)
    res = view.snap_to_modular_track()
    assert res is not None
    assert len(view.canvas.track_layer.pieces) >= 4

    # Clear Lines removes ONLY Layer 2 drawn strokes; keeps Layer 3 track and Layer 0 space!
    view.action_clear_lines.trigger()
    assert view.canvas.sketch_layer.nodes == []
    assert len(view.canvas.track_layer.pieces) >= 4
    assert view.canvas.space_layer.underlay_data is not None

    # Restore lines, then Clear Track removes ONLY Layer 3 track & BOM; keeps lines & space!
    view.canvas.sketch_layer.set_nodes(pts, closed=True, smooth=True)
    assert "keeps your sketch lines" in view.action_clear_track.toolTip().lower()
    view.action_clear_track.trigger()
    assert view.canvas.track_layer.pieces == []
    assert view.properties_dock.bom_table.rowCount() == 0
    assert len(view.canvas.sketch_layer.nodes) == 16
    assert view.canvas.space_layer.underlay_data is not None

    # Re-generate, then test File -> New Sketch confirmation (No cancels, Yes clears both)
    view.snap_to_modular_track()
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.No)
    assert view.new_sketch(confirm=True) is False
    assert len(view.canvas.sketch_layer.nodes) == 16

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)
    assert view.new_sketch(confirm=True) is True
    assert view.canvas.sketch_layer.nodes == []
    assert view.canvas.track_layer.pieces == []
    assert view.canvas.space_layer.underlay_data is not None  # Space preserved!

    mod.teardown()
    db_mgr.close_all()


def test_toolbar_text_under_icons_expands_height_and_restores_compact(qtbot: QtBot) -> None:
    """Switching toolbar to ToolButtonTextUnderIcon expands height so labels are never clipped."""
    bar = SFButtonBar()
    qtbot.addWidget(bar)

    bar.set_button_style("icon_only")
    assert bar.height() == BUTTON_BAR_HEIGHT_PX

    bar.set_button_style("text_under")
    assert bar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
    assert bar.minimumHeight() >= BUTTON_BAR_TEXT_UNDER_HEIGHT_PX
    assert bar.sizeHint().height() >= BUTTON_BAR_TEXT_UNDER_HEIGHT_PX
    for btn in bar.findChildren(type(bar)):  # pragma: no cover
        assert btn.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding

    bar.set_button_style("icon_only")
    assert bar.minimumHeight() == BUTTON_BAR_HEIGHT_PX
    assert bar.sizeHint().height() == BUTTON_BAR_HEIGHT_PX


def test_high_contrast_colors_and_track_generator_terminology(qtbot: QtBot) -> None:
    """Verify neon coral sketch vs slate space colors and zero 'Inverse Discretizer' UI text."""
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

    # Distinct colors: slate space vs neon coral sketch
    assert COLOR_SPACE_STROKE != COLOR_SKETCH_STROKE
    assert view.canvas.sketch_layer.pen().color().name().upper() == COLOR_SKETCH_STROKE
    assert COLOR_SKETCH_STROKE == "#FF5722"
    assert COLOR_SPACE_STROKE == "#64748B"

    # Human-friendly "Track Generator" naming everywhere in UI
    dock_title, dock_widget = mod.get_dock_panel()
    assert dock_title == "Track Generator"
    assert dock_widget is view.properties_dock
    assert view.properties_dock.header_label.text() == "TRACK GENERATOR"
    assert view.properties_dock.btn_generate.text() == GENERATE_BUTTON_TEXT

    for lbl in view.properties_dock.findChildren(QLabel):
        assert "inverse discretizer" not in lbl.text().lower()

    mod.teardown()
    db_mgr.close_all()
