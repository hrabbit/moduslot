"""Unit and UI tests for Sketcher Profiles tab named configuration profiles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox
from pytestqt.qtbot import QtBot

from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.profiles import DEFAULT_PROFILE_NAME, SketcherProfileManager
from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus


def test_profile_manager_crud_and_persistence(tmp_path: Path) -> None:
    """SketcherProfileManager supports atomic save, list, get, update, delete, and validation."""
    store = tmp_path / "sketcher_profiles.json"
    mgr = SketcherProfileManager(storage_path=store, auto_seed=False)
    assert mgr.storage_path == store
    assert mgr.list_profiles() == [DEFAULT_PROFILE_NAME]
    assert mgr.get_profile("missing") is None
    assert mgr.get_updated_at("missing") is None
    assert mgr.delete_profile("missing") is False

    # Empty name rejected
    with pytest.raises(ValueError, match="empty"):
        mgr.save_profile("   ", {"preprocess_rdp_scale_factor": 0.25})

    # Save valid profile and verify disk JSON
    mgr.save_profile("AFX Tight Hairpins", {"preprocess_rdp_scale_factor": 0.20})
    assert mgr.list_profiles() == [DEFAULT_PROFILE_NAME, "AFX Tight Hairpins"]
    assert mgr.get_profile("AFX Tight Hairpins") == {"preprocess_rdp_scale_factor": 0.20}
    assert mgr.get_updated_at("AFX Tight Hairpins") is not None
    raw = json.loads(store.read_text(encoding="utf-8"))
    assert raw["format_version"] == "1.0"
    assert "AFX Tight Hairpins" in raw["profiles"]

    # Duplicate without overwrite raises FileExistsError
    with pytest.raises(FileExistsError):
        mgr.save_profile("AFX Tight Hairpins", {"preprocess_rdp_scale_factor": 0.30})

    # Overwrite=True succeeds
    mgr.save_profile("AFX Tight Hairpins", {"preprocess_rdp_scale_factor": 0.22}, overwrite=True)
    assert mgr.get_profile("AFX Tight Hairpins") == {"preprocess_rdp_scale_factor": 0.22}

    # Update existing & missing KeyError
    with pytest.raises(KeyError):
        mgr.update_profile("No Such Profile", {"preprocess_rdp_scale_factor": 0.15})
    mgr.update_profile("AFX Tight Hairpins", {"preprocess_rdp_scale_factor": 0.28})
    assert mgr.get_profile("AFX Tight Hairpins") == {"preprocess_rdp_scale_factor": 0.28}

    # Re-instantiate from disk and verify persistence + delete
    reloaded = SketcherProfileManager(storage_path=store, auto_seed=False)
    assert reloaded.list_profiles() == [DEFAULT_PROFILE_NAME, "AFX Tight Hairpins"]
    assert reloaded.get_profile("AFX Tight Hairpins") == {"preprocess_rdp_scale_factor": 0.28}
    assert reloaded.delete_profile("AFX Tight Hairpins") is True
    assert reloaded.list_profiles() == [DEFAULT_PROFILE_NAME]

    reloaded_after_del = SketcherProfileManager(storage_path=store, auto_seed=False)
    assert reloaded_after_del.list_profiles() == [DEFAULT_PROFILE_NAME]

    # Corrupt JSON file degrades gracefully
    store.write_text("{corrupt json", encoding="utf-8")
    corrupt_mgr = SketcherProfileManager(storage_path=store, auto_seed=False)
    assert corrupt_mgr.list_profiles() == [DEFAULT_PROFILE_NAME]


def test_profiles_tab_save_as_and_load_profile_flow(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Save As adds and selects profile; activating saved profile restores controls & Config."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    pm = SketcherProfileManager(storage_path=tmp_path / "profiles.json")

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)

    assert dock.profile_combo.itemText(0) == DEFAULT_PROFILE_NAME
    assert dock.update_profile_btn.isEnabled() is False
    assert dock.delete_profile_btn.isEnabled() is False

    # Tune values and click Save As...
    dock.settings_form.rdp_scale_spin.setValue(0.15)
    dock.settings_form.max_gap_spin.setValue(18.0)

    monkeypatch.setattr(
        QInputDialog,
        "getText",
        lambda *_a, **_kw: ("Scalextric Ovals", True),
    )
    dock.save_profile_btn.click()

    assert dock.profile_combo.currentText() == "Scalextric Ovals"
    assert dock.update_profile_btn.isEnabled() is True
    assert dock.delete_profile_btn.isEnabled() is True
    assert dock.is_profile_modified is False
    assert cfg.get("sketcher", "active_profile") == "Scalextric Ovals"

    # Manually alter values, then reload saved profile via profile_combo.activated
    dock.settings_form.rdp_scale_spin.setValue(0.45)
    dock.settings_form.max_gap_spin.setValue(35.0)
    assert dock.is_profile_modified is True

    emitted: list[dict] = []
    dock.settings_form.settings_changed.connect(emitted.append)
    idx = dock.profile_combo.findData("Scalextric Ovals")
    assert idx > 0
    dock.profile_combo.setCurrentIndex(idx)
    dock.profile_combo.activated.emit(idx)

    assert dock.settings_form.rdp_scale_spin.value() == pytest.approx(0.15)
    assert dock.settings_form.max_gap_spin.value() == pytest.approx(18.0)
    assert cfg.get("sketcher", "preprocess_rdp_scale_factor") == pytest.approx(0.15)
    assert cfg.get("sketcher", "solver_max_gap_mm") == pytest.approx(18.0)
    assert dock.is_profile_modified is False
    assert len(emitted) == 1


def test_profiles_tab_update_and_delete_profile_flows(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Update persists modified parameters; Delete removes profile and reverts to Default."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    store = tmp_path / "profiles.json"
    pm = SketcherProfileManager(storage_path=store, auto_seed=False)
    pm.save_profile("AFX Technical", {"preprocess_rdp_scale_factor": 0.20})
    cfg.set("sketcher", "active_profile", "AFX Technical")
    cfg.save_config(cfg.get_all())

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)
    dock.tab_widget.setCurrentIndex(1)
    dock.show()

    # Restores active profile from ConfigManager
    assert dock.profile_combo.currentText() == "AFX Technical"
    assert dock.update_profile_btn.isEnabled() is True
    assert dock.delete_profile_btn.isEnabled() is True

    # Tweak parameter -> marks profile modified
    dock.settings_form.rdp_scale_spin.setValue(0.30)
    assert dock.is_profile_modified is True
    assert dock.profile_modified_label.isVisible() is True

    # Click Update -> persists 0.30 on disk and clears modified badge
    dock.update_profile_btn.click()
    assert dock.is_profile_modified is False
    assert dock.profile_modified_label.isVisible() is False
    reloaded_pm = SketcherProfileManager(storage_path=store)
    saved_settings = reloaded_pm.get_profile("AFX Technical")
    assert saved_settings is not None
    assert saved_settings["preprocess_rdp_scale_factor"] == pytest.approx(0.30)

    # Delete flow: Yes removes profile, reverts to Default, and disables Update/Delete
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_kw: QMessageBox.StandardButton.Yes,
    )
    dock.delete_profile_btn.click()

    assert dock.profile_combo.currentText() == DEFAULT_PROFILE_NAME
    assert dock.profile_combo.count() == 1
    assert dock.update_profile_btn.isEnabled() is False
    assert dock.delete_profile_btn.isEnabled() is False
    assert cfg.get("sketcher", "active_profile") == DEFAULT_PROFILE_NAME
    assert SketcherProfileManager(storage_path=store, auto_seed=False).list_profiles() == [
        DEFAULT_PROFILE_NAME
    ]
