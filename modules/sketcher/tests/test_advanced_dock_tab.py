"""Tests for Sketcher two-tab Properties/Profiles dock, feature parity, and shell contract."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.module import SketcherModule
from modules.sketcher.preferences_widget import SketcherPreferencesWidget
from modules.sketcher.profiles import SketcherProfileManager
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

_PREF_CONTROL_ATTRS: tuple[str, ...] = (
    "grid_visible_checkbox",
    "grid_spacing_spin",
    "loop_snap_spin",
    "smoothing_spin",
    "resample_factor_spin",
    "rdp_scale_spin",
    "sagitta_clamp_spin",
    "collinear_merge_spin",
    "corner_low_spin",
    "corner_high_spin",
    "corner_tol_mult_spin",
    "chicane_inflection_spin",
    "strategy_combo",
    "max_length_dev_spin",
    "enforce_space_boundary_checkbox",
    "max_gap_spin",
    "max_angle_gap_spin",
    "reset_defaults_btn",
)


def test_dock_tab_structure_and_preferences_feature_parity(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dock has Properties + Profiles tabs and exposes every SketcherPreferencesWidget field."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    prefs = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(dock)
    qtbot.addWidget(prefs)

    assert dock.tab_widget.count() == 2
    assert dock.tab_widget.tabText(0) == "Properties"
    assert dock.tab_widget.tabText(1) == "Profiles"

    for attr in _PREF_CONTROL_ATTRS:
        assert hasattr(prefs, attr), f"SketcherPreferencesWidget missing {attr}"
        assert hasattr(dock.settings_form, attr), f"Profiles tab missing {attr}"


def test_persistent_generate_button_state_and_signal(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Persistent generate_btn tracks loop closure, solving state, and emits generate_requested."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)

    assert dock.btn_generate.isEnabled() is False
    dock.set_loop_closed(True)
    assert dock.btn_generate.isEnabled() is True

    triggered: list[str] = []
    dock.generate_requested.connect(lambda: triggered.append(dock.selected_strategy))
    dock.generate_btn.click()
    assert triggered == ["sectional"]

    dock.set_solving(True)
    assert dock.btn_generate.isEnabled() is False
    dock.set_progress(60, "Bridging corridors...")
    assert dock.progress_bar.value() == 60
    assert "Bridging corridors" in dock.stage_label.text()

    dock.set_solving(False)
    assert dock.btn_generate.isEnabled() is True


def test_preferences_sync_and_reset_in_profiles_tab(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Editing Preferences refreshes Profiles tab; Reset to Defaults stages default values."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    prefs = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(dock)
    qtbot.addWidget(prefs)

    # Editing Preferences -> Sketcher and syncing refreshes Profiles tab
    prefs.max_angle_gap_spin.setValue(9.5)
    prefs.save_settings()
    dock.sync_advanced_settings()
    assert dock.settings_form.max_angle_gap_spin.value() == pytest.approx(9.5)

    # Reset to Defaults in Profiles tab resets controls to factory defaults and marks modified
    dock.settings_form.reset_defaults_btn.click()
    assert dock.settings_form.max_angle_gap_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["solver_max_angle_gap_deg"]
    )
    assert dock.is_profile_modified is True


def test_shell_dock_contract_preserved_with_two_tabs(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SketcherModule.get_dock_panel() still returns ('Track Generator', dock_widget)."""
    assert isolated_runtime_root.name == ".moduslot"
    meta = ModuleMetadata(
        id="sketcher",
        name="Sketcher",
        version="1.0.0",
        entry_point="modules.sketcher.module:SketcherModule",
    )
    mod = SketcherModule(meta)
    bus = EventBus()
    db = DatabaseManager()
    mod.initialize(event_bus=bus, db_manager=db)
    try:
        panel = mod.get_dock_panel()
        assert isinstance(panel, tuple)
        assert len(panel) == 2
        title, widget = panel
        assert title == "Track Generator"
        assert isinstance(widget, SketcherPropertiesDock)
        assert widget.tab_widget.count() == 2
        assert widget.tab_widget.tabText(1) == "Profiles"
        qtbot.addWidget(widget)
    finally:
        mod.teardown()
        db.close_all()
