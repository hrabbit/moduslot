"""Unit and UI tests for TrackDesignerPreferencesWidget and PreferencesDialog integration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.preferences_widget import TrackDesignerPreferencesWidget
from slotforge.core.config import ConfigManager
from slotforge.modules.base import ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.preferences.dialog import PreferencesDialog


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_preferences_widget_defaults_and_feedback_calculations(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Widget initializes with 2.0 mm/piece, 25.0 mm ceiling, 5.0° angle, and live feedback."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    widget = TrackDesignerPreferencesWidget(config_manager=cfg)
    qtbot.addWidget(widget)

    assert widget.tolerance_mode == "dynamic"
    assert widget.slop_per_piece_spin.value() == pytest.approx(2.0)
    assert widget.slop_per_piece_spin.suffix() == " mm/piece"
    assert widget.max_gap_ceiling_spin.value() == pytest.approx(25.0)
    assert widget.max_gap_ceiling_spin.suffix() == " mm"
    assert widget.angular_deflection_spin.value() == pytest.approx(5.0)
    assert widget.angular_deflection_spin.suffix() == " °"
    assert widget.slop_per_piece_spin.isEnabled() is True

    # Default 14-piece feedback hits the 25.0 mm ceiling (14 * 2.0 = 28.0 -> 25.0)
    assert (
        widget.feedback_label.text()
        == "For a 14-piece circuit, max allowable closure gap is 25.0 mm at 5.0° deflection."
    )

    # Various piece counts
    assert (
        widget.format_feedback_text(piece_count=1)
        == "For a 1-piece circuit, max allowable closure gap is 4.0 mm at 5.0° deflection."
    )
    assert (
        widget.format_feedback_text(piece_count=6)
        == "For a 6-piece circuit, max allowable closure gap is 12.0 mm at 5.0° deflection."
    )
    assert (
        widget.format_feedback_text(piece_count=20)
        == "For a 20-piece circuit, max allowable closure gap is 25.0 mm at 5.0° deflection."
    )

    widget.set_preview_piece_count(6)
    assert "6-piece circuit" in widget.feedback_label.text()
    assert "12.0 mm" in widget.feedback_label.text()

    # Switching to Fixed mode disables per-piece slop spinbox and updates feedback
    fixed_idx = widget.tolerance_mode_combo.findData("fixed")
    assert fixed_idx >= 0
    widget.tolerance_mode_combo.setCurrentIndex(fixed_idx)
    assert widget.tolerance_mode == "fixed"
    assert widget.slop_per_piece_spin.isEnabled() is False
    assert (
        widget.feedback_label.text()
        == "For any circuit, max allowable closure gap is 25.0 mm at 5.0° deflection."
    )


def test_preferences_widget_save_and_reload_persists_to_config_manager(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Modifying controls and calling save_settings() persists config and notifies engine."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    engine = _make_engine(tmp_path)
    engine.place_at_track_head("C8205")

    widget = TrackDesignerPreferencesWidget(engine=engine, config_manager=cfg)
    qtbot.addWidget(widget)

    saved_payloads: list[dict[str, object]] = []
    circuit_notified: list[bool] = []
    widget.settings_saved.connect(saved_payloads.append)
    engine.circuit_changed.connect(lambda: circuit_notified.append(True))

    widget.slop_per_piece_spin.setValue(3.5)
    widget.max_gap_ceiling_spin.setValue(30.0)
    widget.angular_deflection_spin.setValue(7.5)
    fixed_idx = widget.tolerance_mode_combo.findData("fixed")
    widget.tolerance_mode_combo.setCurrentIndex(fixed_idx)
    widget.save_settings()

    assert len(saved_payloads) == 1
    assert len(circuit_notified) == 1

    # Verify persisted on disk
    reloaded_cfg = ConfigManager(config_path=tmp_path / "config.json")
    section = reloaded_cfg.get_section("track_designer")
    assert section["tolerance_mode"] == "fixed"
    assert section["slop_per_piece_mm"] == pytest.approx(3.5)
    assert section["max_gap_ceiling_mm"] == pytest.approx(30.0)
    assert section["angular_deflection_deg"] == pytest.approx(7.5)

    # Fresh widget loads persisted values
    widget2 = TrackDesignerPreferencesWidget(config_manager=reloaded_cfg)
    qtbot.addWidget(widget2)
    assert widget2.tolerance_mode == "fixed"
    assert widget2.slop_per_piece_spin.value() == pytest.approx(3.5)
    assert widget2.max_gap_ceiling_spin.value() == pytest.approx(30.0)
    assert widget2.angular_deflection_spin.value() == pytest.approx(7.5)


def test_track_designer_module_mounts_preferences_in_dialog(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """get_preferences_widget() mounts in PreferencesDialog and persists settings on Apply."""
    assert isolated_runtime_root.name == ".slotforge"
    cfg = ConfigManager(config_path=isolated_runtime_root / "config.json")
    bus = EventBus()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("track_designer") is True

    try:
        dialog = PreferencesDialog(
            config_manager=cfg,
            event_bus=bus,
            module_manager=mod_mgr,
        )
        qtbot.addWidget(dialog)

        assert "track_designer" in dialog.active_module_ids
        assert dialog.select_module_page("track_designer") is True

        pref_widget = dialog.stacked_widget.currentWidget()
        assert isinstance(pref_widget, TrackDesignerPreferencesWidget)

        pref_widget.slop_per_piece_spin.setValue(4.0)
        pref_widget.max_gap_ceiling_spin.setValue(22.0)
        pref_widget.angular_deflection_spin.setValue(6.5)

        assert dialog.apply_changes() is True

        disk_data = json.loads((isolated_runtime_root / "config.json").read_text(encoding="utf-8"))
        td_cfg = disk_data.get("module_settings", {}).get("track_designer", {})
        assert td_cfg["slop_per_piece_mm"] == pytest.approx(4.0)
        assert td_cfg["max_gap_ceiling_mm"] == pytest.approx(22.0)
        assert td_cfg["angular_deflection_deg"] == pytest.approx(6.5)

        # Verify module default config includes tolerance keys
        td_mod = mod_mgr.get_module("track_designer")
        assert isinstance(td_mod, TrackDesignerModule)
        defaults = td_mod.get_default_config()
        assert defaults["slop_per_piece_mm"] == pytest.approx(2.0)
        assert defaults["angular_deflection_deg"] == pytest.approx(5.0)
    finally:
        mod_mgr.teardown_all()
        db_mgr.close_all()


def test_preferences_widget_handles_invalid_mode_in_config(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Unknown tolerance_mode in config falls back cleanly to Dynamic mode."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.set_section("track_designer", {"tolerance_mode": "unknown_mode"})
    cfg.save_config(cfg.get_all())

    widget = TrackDesignerPreferencesWidget(config_manager=cfg)
    qtbot.addWidget(widget)
    assert widget.tolerance_mode == "dynamic"
    assert isinstance(
        TrackDesignerModule(
            ModuleMetadata(
                id="track_designer",
                name="Track Designer",
                version="1.0.0",
                entry_point="module.py",
            )
        ).get_preferences_widget(),
        TrackDesignerPreferencesWidget,
    )
