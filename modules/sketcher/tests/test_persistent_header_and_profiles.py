"""Tests for Task 109: persistent header, Profiles tab, protected Default & commit-on-Update."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.profiles import DEFAULT_PROFILE_NAME, SketcherProfileManager
from modules.sketcher.view import SketcherView
from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus


def test_persistent_header_geometry_and_profiles_tab_naming(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """generate_btn and profile_combo sit above tab_widget; Tab 1 is explicitly 'Profiles'."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json", auto_seed=False)

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)
    dock.resize(300, 700)
    dock.show()

    assert dock.tab_widget.count() == 2
    assert dock.tab_widget.tabText(0) == "Properties"
    assert dock.tab_widget.tabText(1) == "Profiles"

    # Persistent header widgets are NOT children of either tab page and stay above tab_widget
    assert dock.generate_btn.parent() is dock
    assert dock.profile_combo.parent() is dock
    assert not dock.properties_tab.isAncestorOf(dock.generate_btn)
    assert not dock.profiles_tab.isAncestorOf(dock.generate_btn)
    assert dock.generate_btn.geometry().bottom() <= dock.tab_widget.geometry().top() + 60

    # Visible on both tabs
    for idx in (0, 1):
        dock.tab_widget.setCurrentIndex(idx)
        assert dock.generate_btn.isVisible() is True
        assert dock.profile_combo.isVisible() is True


def test_protected_default_profile_enforced_in_manager_and_ui(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'Default' is always listed, protected from update/delete/overwrite, and disables buttons."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json", auto_seed=False)

    assert pm.list_profiles() == [DEFAULT_PROFILE_NAME]
    assert pm.is_protected("Default") is True
    assert pm.is_protected("default") is True
    assert pm.get_profile("Default") is not None

    with pytest.raises(ValueError, match="Default"):
        pm.save_profile("Default", {})
    with pytest.raises(ValueError, match="Default"):
        pm.save_profile("default", {}, overwrite=True)
    with pytest.raises(ValueError, match="Default"):
        pm.update_profile("Default", {})
    with pytest.raises(ValueError, match="Default"):
        pm.delete_profile("Default")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)
    assert dock.profile_combo.currentText() == DEFAULT_PROFILE_NAME
    assert dock.update_profile_btn.isEnabled() is False
    assert dock.delete_profile_btn.isEnabled() is False
    assert dock.save_profile_btn.isEnabled() is True

    # Attempting to Save As "default" shows warning dialog and does not overwrite
    warned: list[str] = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("default", True))
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda _p, title, msg, *_a, **_kw: warned.append(f"{title}: {msg}"),
    )
    dock.save_profile_btn.click()
    assert len(warned) == 1
    assert pm.list_profiles() == [DEFAULT_PROFILE_NAME]


def test_clone_default_via_save_as_and_deferred_commit(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tweaking while Default is selected stages changes until Save As creates & commits profile."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json", auto_seed=False)

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)

    emitted: list[dict] = []
    dock.settings_form.settings_changed.connect(emitted.append)

    # Tweak while Default is active -> does NOT touch ConfigManager or emit settings_changed
    dock.settings_form.grid_spacing_spin.setValue(150)
    assert dock.is_profile_modified is True
    assert dock.update_profile_btn.isEnabled() is False
    assert emitted == []
    assert cfg.get("sketcher", "grid_spacing_mm") is None

    # Save As clones into new profile, activates it, writes ConfigManager, emits settings_changed
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("AFX Custom", True))
    dock.save_profile_btn.click()

    assert dock.profile_combo.currentText() == "AFX Custom"
    assert dock.update_profile_btn.isEnabled() is True
    assert dock.delete_profile_btn.isEnabled() is True
    assert dock.is_profile_modified is False
    assert cfg.get("sketcher", "grid_spacing_mm") == 150
    assert cfg.get("sketcher", "active_profile") == "AFX Custom"
    assert len(emitted) == 1


def test_commit_on_update_and_profile_switch_updates_sketcher_view(
    qtbot: QtBot,
    tmp_path: Path,
    isolated_runtime_root: Path,
) -> None:
    """Edits in Profiles tab stage locally; Update & profile switch update SketcherView live."""
    assert isolated_runtime_root.name == ".moduslot"
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm_parts = PartsManagerEngine(user_parts_dir=tmp_path / "user_parts")
    pm_parts.reload_catalog()

    engine = SketcherEngine(parts_engine=pm_parts, config_manager=cfg)
    view = SketcherView(engine=engine, event_bus=bus, config_manager=cfg)
    qtbot.addWidget(view)

    dock = view.properties_dock
    prof_mgr = dock.profile_manager
    prof_mgr.save_profile(
        "Wide Grid",
        {**DEFAULT_SKETCHER_CONFIG, "grid_spacing_mm": 200, "loop_snap_distance_mm": 40},
    )
    dock.refresh_profiles_combo(selected_name="Wide Grid")
    idx = dock.profile_combo.findData("Wide Grid")
    dock.profile_combo.activated.emit(idx)

    assert view.canvas.grid_spacing_mm == 200
    assert view.canvas.loop_snap_distance_mm == 40

    # Stage an edit in Profiles tab -> canvas and ConfigManager must NOT change yet
    emitted: list[dict] = []
    dock.settings_form.settings_changed.connect(emitted.append)
    dock.settings_form.grid_spacing_spin.setValue(250)
    assert dock.is_profile_modified is True
    assert "*" in dock.editing_profile_label.text()
    assert emitted == []
    assert cfg.get("sketcher", "grid_spacing_mm") == 200
    assert view.canvas.grid_spacing_mm == 200

    # Click Update -> commits to profile & ConfigManager and updates canvas live
    dock.update_profile_btn.click()
    assert dock.is_profile_modified is False
    assert len(emitted) == 1
    assert cfg.get("sketcher", "grid_spacing_mm") == 250
    assert view.canvas.grid_spacing_mm == 250

    # Switch profile_combo back to Default -> restores default 100 mm grid live on canvas
    def_idx = dock.profile_combo.findData(DEFAULT_PROFILE_NAME)
    dock.profile_combo.setCurrentIndex(def_idx)
    dock.profile_combo.activated.emit(def_idx)
    assert cfg.get("sketcher", "grid_spacing_mm") == 100
    assert view.canvas.grid_spacing_mm == 100
