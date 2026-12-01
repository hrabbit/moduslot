"""Integration tests for SpacesModule, SpacesView, SpacesPreferencesWidget, and shell wiring."""

from __future__ import annotations

import json
from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.spaces.canvas import TOOL_DRAW, TOOL_SELECT
from modules.spaces.engine import SpacesEngine
from modules.spaces.geometry import Point2D
from modules.spaces.module import SpacesModule, SpacesSummaryCard
from modules.spaces.preferences_widget import SpacesPreferencesWidget
from modules.spaces.view import SpacesView
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.ui.button_bar import SFSegmentedButtonGroup


def test_spaces_module_lifecycle_toolbar_menus_and_preferences(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    del isolated_runtime_root
    meta = ModuleMetadata(
        id="spaces",
        name="Spaces & Boundaries",
        version="1.0.0",
        icon="vector-polygon",
    )
    bus = EventBus()
    db_mgr = DatabaseManager()
    mod = SpacesModule(meta)
    mod.initialize(event_bus=bus, db_manager=db_mgr)

    try:
        assert isinstance(mod.engine, SpacesEngine)
        assert isinstance(mod.view, SpacesView)
        qtbot.addWidget(mod.view)

        # Dock widget contract
        dock_spec = mod.get_dock_widget()
        assert dock_spec is not None
        title, dock_widget, _area = dock_spec
        assert title == "Segment Properties"
        assert dock_widget is mod.dock

        # Toolbar actions include segmented Select/Draw group, Grid, Snap, Zoom, Center
        toolbar_items = mod.get_toolbar_actions()
        assert isinstance(toolbar_items[0], SFSegmentedButtonGroup)
        mode_group = toolbar_items[0]
        assert mode_group.current_key() == TOOL_SELECT

        mode_group.set_current_key(TOOL_DRAW)
        mod.view.canvas.set_tool_mode(TOOL_DRAW)
        assert mod.view.canvas.tool_mode == TOOL_DRAW
        mod.view.canvas.set_tool_mode(TOOL_SELECT)
        assert mode_group.current_key() == TOOL_SELECT

        # Menus include File and Edit with expected actions
        menus = mod.get_menu_actions()
        file_labels = [a.text() for a in menus["File"]]
        edit_labels = [a.text() for a in menus["Edit"]]
        assert "New Space" in file_labels
        assert "Open Space..." in file_labels
        assert "Open Recent" in file_labels
        assert "Save Space" in file_labels
        assert "Save Space As..." in file_labels
        assert "Export as PDF..." in file_labels
        assert any("Undo" in lbl for lbl in edit_labels)
        assert any("Redo" in lbl for lbl in edit_labels)
        assert "Delete" in edit_labels

        # Preferences widget persists grid spacing & colors and updates live canvas
        prefs = mod.get_preferences_widget()
        assert isinstance(prefs, SpacesPreferencesWidget)
        qtbot.addWidget(prefs)
        prefs.grid_spacing_spin.setValue(50.0)
        prefs.set_fill_color("#10B981")
        prefs.set_stroke_color("#34D399")
        saved = prefs.save_settings()
        assert saved["grid_spacing_mm"] == 50.0
        assert saved["fill_color"] == "#10B981"
        assert mod.view.canvas.grid_spacing_mm == 50.0
        assert mod.view.canvas.fill_color.name().upper() == "#10B981"

        # Save, recent files tracking, load, and PDF export
        h1 = mod.view.document.add_handle(Point2D(100.0, 100.0))
        h2 = mod.view.document.add_handle(Point2D(1100.0, 100.0))
        h3 = mod.view.document.add_handle(Point2D(1100.0, 900.0))
        h4 = mod.view.document.add_handle(Point2D(100.0, 900.0))
        mod.view.document.add_segment(h1.id, h2.id)
        mod.view.document.add_segment(h2.id, h3.id)
        mod.view.document.add_segment(h3.id, h4.id)
        mod.view.document.add_segment(h4.id, h1.id)

        save_path = mod.engine.get_spaces_dir() / "club_room.json"
        assert mod.view.save_document(save_path) is True
        assert save_path.is_file()
        assert mod.view.is_dirty() is False
        assert str(save_path.resolve()) in mod.engine.get_recent_files()

        # Verify saved JSON was normalized to bbox center (0, 0)
        raw = json.loads(save_path.read_text(encoding="utf-8"))
        xs = [h["position"]["x"] for h in raw["handles"]]
        ys = [h["position"]["y"] for h in raw["handles"]]
        assert (min(xs) + max(xs)) * 0.5 == 0.0
        assert (min(ys) + max(ys)) * 0.5 == 0.0

        # Dashboard summary card reflects saved space count
        card = mod.get_dashboard_widget()
        assert isinstance(card, SpacesSummaryCard)
        qtbot.addWidget(card)
        assert "1 saved space" in card.count_label.text()

        # Export PDF via view
        pdf_path = mod.engine.get_spaces_dir() / "club_room.pdf"
        assert mod.view.export_pdf(pdf_path) is True
        assert pdf_path.is_file()

        # Load document roundtrip & new_space reset
        mod.view.new_space()
        assert len(mod.view.document.handles) == 0
        assert mod.view.load_document(save_path) is True
        assert len(mod.view.document.handles) == 4
        assert mod.get_default_config()["grid_spacing_mm"] == 100.0
    finally:
        mod.teardown()
        db_mgr.close_all()


def test_engine_recent_files_capped_at_five(isolated_runtime_root: Path) -> None:
    cfg = ConfigManager(config_path=isolated_runtime_root / "config.json")
    engine = SpacesEngine(config_manager=cfg)
    for i in range(7):
        engine.record_recent_file(isolated_runtime_root / f"space_{i}.json")
    recent = engine.get_recent_files()
    assert len(recent) == 5
    assert recent[0].endswith("space_6.json")


def test_spaces_view_dock_apply_grid_snap_and_file_dialogs(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch,
) -> None:
    from PySide6.QtWidgets import QFileDialog

    meta = ModuleMetadata(id="spaces", name="Spaces & Boundaries", version="1.0.0")
    bus = EventBus()
    db_mgr = DatabaseManager()
    mod = SpacesModule(meta)
    mod.initialize(event_bus=bus, db_manager=db_mgr)

    try:
        assert isinstance(mod.view, SpacesView)
        assert mod.dock is not None
        qtbot.addWidget(mod.view)

        # Toggle Grid and Snap toolbar actions
        mod.view.action_grid.setChecked(False)
        assert mod.view.canvas.show_grid is False
        mod.view.action_snap.setChecked(False)
        assert mod.view.canvas.snap_to_grid is False

        # Select segment -> dock populates -> apply via dock updates document & marks dirty
        h1 = mod.view.document.add_handle(Point2D(0.0, 0.0))
        h2 = mod.view.document.add_handle(Point2D(500.0, 0.0))
        seg = mod.view.document.add_segment(h1.id, h2.id)

        mod.view.canvas.select_segment(seg.id, h1.id)
        assert mod.dock.active_segment_id == seg.id

        mod.dock.spin_length.setValue(800.0)
        mod.dock.spin_angle.setValue(45.0)
        mod.dock.spin_bow.setValue(50.0)
        mod.dock.mini_preview.repaint()
        mod.dock.apply_changes()
        assert mod.view.is_dirty() is True
        assert mod.view.document.segments[seg.id].is_curve is True

        # File dialog save/open/export via monkeypatched QFileDialog
        target_space = isolated_runtime_root / "documents" / "spaces" / "dialog_test"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *_a, **_kw: (str(target_space), "ModuSlot Spaces (*.msspace *.json)"),
        )
        mod.view._on_save_space()
        expected_space = target_space.with_suffix(".msspace")
        assert expected_space.is_file()
        assert mod.view.current_file_path == expected_space
        # Second save writes directly without dialog
        mod.view._on_save_space()

        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *_a, **_kw: (
                str(expected_space),
                "ModuSlot Spaces (*.msspace *.json *.sfspace)",
            ),
        )
        mod.view._on_open_space_dialog()
        assert len(mod.view.document.handles) == 2

        target_pdf = isolated_runtime_root / "documents" / "spaces" / "dialog_export"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *_a, **_kw: (str(target_pdf), "PDF Blueprint (*.pdf)"),
        )
        mod.view._on_export_pdf_dialog()
        assert target_pdf.with_suffix(".pdf").is_file()

        # Corrupt JSON fails gracefully
        bad_file = isolated_runtime_root / "bad.json"
        bad_file.write_text("{invalid json", encoding="utf-8")
        assert mod.view.load_document(bad_file) is False
    finally:
        mod.teardown()
        db_mgr.close_all()
