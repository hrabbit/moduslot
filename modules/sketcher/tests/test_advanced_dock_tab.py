"""Tests for Sketcher stacked Advanced properties dock tab, live sync, and generate parity."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.module import SketcherModule
from modules.sketcher.preferences_widget import SketcherPreferencesWidget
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
    """Dock has Properties + Advanced tabs and exposes every SketcherPreferencesWidget field."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus)
    prefs = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(dock)
    qtbot.addWidget(prefs)

    assert dock.tab_widget.count() == 2
    assert dock.tab_widget.tabText(0) == "Properties"
    assert dock.tab_widget.tabText(1) == "Advanced"

    for attr in _PREF_CONTROL_ATTRS:
        assert hasattr(prefs, attr), f"SketcherPreferencesWidget missing {attr}"
        assert hasattr(dock.advanced_settings_form, attr), f"Advanced tab missing {attr}"


def test_advanced_generate_button_mirrors_main_button_and_emits_signal(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """advanced_generate_btn mirrors btn_generate state and emits generate_requested."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(dock)

    # Disabled before loop is closed
    assert dock.btn_generate.isEnabled() is False
    assert dock.advanced_generate_btn.isEnabled() is False

    # Enabled once loop is closed
    dock.set_loop_closed(True)
    assert dock.btn_generate.isEnabled() is True
    assert dock.advanced_generate_btn.isEnabled() is True

    triggered: list[str] = []
    dock.generate_requested.connect(lambda: triggered.append(dock.selected_strategy))
    dock.advanced_generate_btn.click()
    assert triggered == ["sectional"]

    # Solving disables both buttons and updates progress on both tabs
    dock.set_solving(True)
    assert dock.btn_generate.isEnabled() is False
    assert dock.advanced_generate_btn.isEnabled() is False
    dock.set_progress(60, "Bridging corridors...")
    assert dock.advanced_progress_bar.value() == 60
    assert "Bridging corridors" in dock.advanced_status_label.text()

    dock.set_solving(False)
    assert dock.btn_generate.isEnabled() is True
    assert dock.advanced_generate_btn.isEnabled() is True


def test_advanced_tab_live_persistence_bidirectional_sync_and_reset(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Advanced tab live-saves to ConfigManager, syncs with Preferences, and resets cleanly."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(dock)

    # Live edit in Advanced tab persists immediately to ConfigManager
    emitted: list[dict] = []
    dock.advanced_settings_form.settings_changed.connect(emitted.append)

    dock.advanced_settings_form.rdp_scale_spin.setValue(0.35)
    dock.advanced_settings_form.max_gap_spin.setValue(24.0)
    assert len(emitted) >= 2
    assert cfg.get("sketcher", "preprocess_rdp_scale_factor") == pytest.approx(0.35)
    assert cfg.get("sketcher", "solver_max_gap_mm") == pytest.approx(24.0)

    # Fresh SketcherPreferencesWidget reflects Advanced tab edits
    prefs = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(prefs)
    assert prefs.rdp_scale_spin.value() == pytest.approx(0.35)
    assert prefs.max_gap_spin.value() == pytest.approx(24.0)

    # Editing Preferences -> Sketcher and syncing refreshes Advanced tab
    prefs.max_angle_gap_spin.setValue(9.5)
    prefs.save_settings()
    dock.sync_advanced_settings()
    assert dock.advanced_settings_form.max_angle_gap_spin.value() == pytest.approx(9.5)

    # Reset to Defaults in Advanced tab restores defaults everywhere
    dock.advanced_settings_form.reset_defaults_btn.click()
    assert dock.advanced_settings_form.rdp_scale_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["preprocess_rdp_scale_factor"]
    )
    assert dock.advanced_settings_form.max_gap_spin.value() == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["solver_max_gap_mm"]
    )
    assert cfg.get("sketcher", "solver_max_angle_gap_deg") == pytest.approx(
        DEFAULT_SKETCHER_CONFIG["solver_max_angle_gap_deg"]
    )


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
        assert widget.tab_widget.tabText(1) == "Advanced"
        qtbot.addWidget(widget)
    finally:
        mod.teardown()
        db.close_all()
