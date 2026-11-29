"""Tests for ScalextricArcProModule manifest loading, headless lifecycle, and shell integration."""

from __future__ import annotations

import json
from pathlib import Path

import shiboken6
from PySide6.QtWidgets import QWidget

from modules.scalextric_arc_pro.module import ScalextricArcProModule
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.scalextric_arc_pro.status_bar_widget import ArcProStatusBarWidget
from slotforge.core import paths
from slotforge.core.config import ConfigManager
from slotforge.modules.base import ModuleMetadata, ModuleState
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.main_window import MainWindow
from slotforge.ui.preferences.dialog import PreferencesDialog

_MODULE_DIR = Path(__file__).resolve().parents[1]


def test_manifest_fields_and_headless_flag() -> None:
    manifest_path = _MODULE_DIR / "module.json"
    assert manifest_path.is_file()
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert raw["id"] == "scalextric_arc_pro"
    assert raw["name"] == "Scalextric ARC PRO"
    assert raw["has_view"] is False
    assert raw["entry_point"] == "modules.scalextric_arc_pro.module:ScalextricArcProModule"


def test_module_headless_lifecycle_and_widgets(qtbot, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    metadata = ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        entry_point="modules.scalextric_arc_pro.module:ScalextricArcProModule",
        has_view=False,
    )
    module = ScalextricArcProModule(metadata)
    module.init(event_bus=event_bus, db_manager=db_manager)

    assert module.state == ModuleState.LOADED
    assert module.get_view() is None
    assert module.view is None
    assert module.get_default_config() == {"autostart": False}

    pref_widget = module.get_preferences_widget()
    assert isinstance(pref_widget, ArcProPreferencesWidget)
    assert shiboken6.isValid(pref_widget) is True
    shiboken6.delete(pref_widget)
    assert shiboken6.isValid(pref_widget) is False

    # Calling get_preferences_widget() / get_preference_widget() again creates fresh valid instances
    second_pref = module.get_preference_widget()
    qtbot.addWidget(second_pref)
    assert isinstance(second_pref, ArcProPreferencesWidget)
    assert shiboken6.isValid(second_pref) is True
    assert second_pref is not pref_widget

    status_widgets = module.get_status_bar_widgets()
    assert len(status_widgets) == 1
    assert isinstance(status_widgets[0], ArcProStatusBarWidget)
    qtbot.addWidget(status_widgets[0])

    module.teardown()
    assert module.state == ModuleState.UNLOADED
    db_manager.close_all()


def test_loader_and_mainwindow_mount_headless_without_sidebar_entry(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    modules_root = _MODULE_DIR.parent

    manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[modules_root],
    )
    discovered = manager.discover_modules()
    arc_meta = next(m for m in discovered if m.id == "scalextric_arc_pro")
    assert arc_meta.has_view is False

    assert manager.load_module("scalextric_arc_pro") is True
    assert manager.get_view("scalextric_arc_pro") is None
    loaded_mod = manager.get_module("scalextric_arc_pro")
    assert isinstance(loaded_mod, ScalextricArcProModule)

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        module_manager=manager,
        config_manager=config_manager,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()

    assert "scalextric_arc_pro" not in window.nav_sidebar.module_ids
    global_widgets = window.app_status_bar.global_module_widgets
    assert any(isinstance(w, ArcProStatusBarWidget) for w in global_widgets)

    # Preferences dialog mounts the headless module page and can select it directly
    dialog = PreferencesDialog(
        config_manager=config_manager,
        event_bus=event_bus,
        module_manager=manager,
        nav_sidebar=window.nav_sidebar,
    )
    qtbot.addWidget(dialog)
    assert "scalextric_arc_pro" in dialog.active_module_ids
    assert dialog.select_module_page("scalextric_arc_pro") is True
    assert isinstance(dialog.stacked_widget.currentWidget(), QWidget)

    manager.teardown_all()
    db_manager.close_all()
