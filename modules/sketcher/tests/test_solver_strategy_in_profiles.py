"""Tests for Task 110: Solver Strategy moved from Properties tab to top of Profiles tab."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QLabel
from pytestqt.qtbot import QtBot

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.profiles import DEFAULT_PROFILE_NAME, SketcherProfileManager
from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus


def test_solver_strategy_removed_from_properties_and_placed_at_top_of_profiles(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Properties tab has no Solver Strategy control; Profiles tab pins it above scroll area."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)
    dock.resize(300, 700)
    dock.tab_widget.setCurrentIndex(1)
    dock.show()

    # 1. No Solver Strategy combo or label inside Tab 0 (Properties)
    assert dock.properties_tab.findChildren(QComboBox) == []
    prop_labels = [lbl.text() for lbl in dock.properties_tab.findChildren(QLabel)]
    assert not any("solver strategy" in text.lower() for text in prop_labels)

    # 2. strategy_combo lives in Tab 1 (Profiles) above profiles_scroll with no duplicate
    assert dock.profiles_tab.isAncestorOf(dock.strategy_combo)
    assert not dock.profiles_scroll.isAncestorOf(dock.strategy_combo)
    assert dock.settings_form.strategy_combo is dock.strategy_combo
    assert dock.strategy_combo.geometry().bottom() <= dock.profiles_scroll.geometry().top() + 12
    assert dock.profiles_scroll.findChildren(QComboBox) == []


def test_solver_strategy_profile_sync_deferred_commit_and_generate_signal(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Profile switching updates strategy_combo; editing marks modified; Generate uses it."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")
    pm.save_profile(
        "Continuous Preset",
        {
            **DEFAULT_SKETCHER_CONFIG,
            "solver_strategy": "continuous",
            "default_strategy": "continuous",
        },
    )

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)

    assert dock.selected_strategy == "sectional"

    # Switch to saved Continuous Preset -> strategy_combo updates to 'continuous'
    idx = dock.profile_combo.findData("Continuous Preset")
    assert idx > 0
    dock.profile_combo.setCurrentIndex(idx)
    dock.profile_combo.activated.emit(idx)
    assert dock.selected_strategy == "continuous"
    assert dock.settings_form.get_settings()["solver_strategy"] == "continuous"
    assert dock.is_profile_modified is False
    assert cfg.get("sketcher", "default_strategy") == "continuous"

    # Changing strategy_combo in Profiles tab marks modified WITHOUT mutating ConfigManager yet
    sec_idx = dock.strategy_combo.findData("sectional")
    dock.strategy_combo.setCurrentIndex(sec_idx)
    assert dock.selected_strategy == "sectional"
    assert dock.is_profile_modified is True
    assert cfg.get("sketcher", "default_strategy") == "continuous"

    # Clicking Update commits 'sectional' to profile & ConfigManager
    dock.update_profile_btn.click()
    assert dock.is_profile_modified is False
    assert cfg.get("sketcher", "default_strategy") == "sectional"
    saved = pm.get_profile("Continuous Preset")
    assert saved is not None
    assert saved["solver_strategy"] == "sectional"

    # Generate button emits generate_requested while dock.selected_strategy matches strategy_combo
    cont_idx = dock.strategy_combo.findData("continuous")
    dock.strategy_combo.setCurrentIndex(cont_idx)
    dock.set_loop_closed(True)
    emitted_strategies: list[str] = []
    dock.generate_requested.connect(lambda: emitted_strategies.append(dock.selected_strategy))
    dock.generate_btn.click()
    assert emitted_strategies == ["continuous"]

    # Switch back to Default -> restores 'sectional'
    def_idx = dock.profile_combo.findData(DEFAULT_PROFILE_NAME)
    dock.profile_combo.setCurrentIndex(def_idx)
    dock.profile_combo.activated.emit(def_idx)
    assert dock.selected_strategy == "sectional"
