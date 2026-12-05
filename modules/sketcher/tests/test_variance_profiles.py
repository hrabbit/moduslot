"""Tests for Task 111: Sketcher seeded variance preset profiles and Restore Presets action."""

from __future__ import annotations

import json
from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.profiles import (
    DEFAULT_PROFILE_NAME,
    PRESET_VARIANCE_PROFILES,
    SketcherProfileManager,
)
from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus

_EXPECTED_DIFF_KEYS: dict[str, set[str]] = {
    "1. Strategy — Continuous Chain": {"solver_strategy", "default_strategy"},
    "2. De-Jitter — Aggressive (Wobbly Hand)": {
        "preprocess_resample_factor",
        "preprocess_rdp_scale_factor",
        "preprocess_sagitta_clamp_factor",
        "preprocess_collinear_merge_deg",
    },
    "3. De-Jitter — Minimal (Raw Stroke)": {
        "preprocess_resample_factor",
        "preprocess_rdp_scale_factor",
        "preprocess_sagitta_clamp_factor",
        "preprocess_collinear_merge_deg",
    },
    "4. Features — Tight Hairpins & Chicanes": {
        "preprocess_corner_low_deg",
        "preprocess_corner_high_deg",
        "preprocess_corner_tol_mult",
        "preprocess_chicane_inflection_deg",
    },
    "5. Guardrails — Strict Table Fit": {
        "solver_max_length_deviation_pct",
        "solver_max_gap_mm",
        "solver_max_angle_gap_deg",
    },
    "6. Guardrails — Loose / Experimental": {
        "solver_max_length_deviation_pct",
        "solver_enforce_space_boundary",
        "solver_max_gap_mm",
        "solver_max_angle_gap_deg",
    },
}


def test_first_run_seeds_all_six_variance_profiles_and_flag(tmp_path: Path) -> None:
    """Fresh SketcherProfileManager seeds all 6 variance profiles + Default and presets_seeded."""
    store = tmp_path / "sketcher_profiles.json"
    mgr = SketcherProfileManager(storage_path=store)

    assert mgr.presets_seeded is True
    profiles = mgr.list_profiles()
    assert profiles[0] == DEFAULT_PROFILE_NAME
    for preset_name in PRESET_VARIANCE_PROFILES:
        assert preset_name in profiles
    assert len(profiles) == 1 + len(PRESET_VARIANCE_PROFILES)

    raw = json.loads(store.read_text(encoding="utf-8"))
    assert raw["presets_seeded"] is True


def test_deleted_seeded_profile_does_not_resurrect_on_restart(tmp_path: Path) -> None:
    """Deleting a seeded variance profile persists across re-instantiation."""
    store = tmp_path / "sketcher_profiles.json"
    mgr = SketcherProfileManager(storage_path=store)

    target = "3. De-Jitter — Minimal (Raw Stroke)"
    assert mgr.delete_profile(target) is True
    assert target not in mgr.list_profiles()

    # Re-instantiate -> must NOT re-add the intentionally deleted preset
    reloaded = SketcherProfileManager(storage_path=store)
    assert reloaded.presets_seeded is True
    assert target not in reloaded.list_profiles()
    assert reloaded.seed_variance_profiles(force=False) == []


def test_seeded_profiles_are_editable_and_restore_presets_preserves_custom(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Selecting any seeded preset enables Update & Delete; Restore Presets keeps custom ones."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    store = tmp_path / "profiles.json"
    pm = SketcherProfileManager(storage_path=store)

    dock = SketcherPropertiesDock(config_manager=cfg, event_bus=bus, profile_manager=pm)
    qtbot.addWidget(dock)

    # Every seeded variance profile enables Update & Delete (unlike Default)
    for preset_name in PRESET_VARIANCE_PROFILES:
        idx = dock.profile_combo.findData(preset_name)
        assert idx > 0
        dock.profile_combo.setCurrentIndex(idx)
        dock.profile_combo.activated.emit(idx)
        assert dock.update_profile_btn.isEnabled() is True
        assert dock.delete_profile_btn.isEnabled() is True

    # Add a custom user profile, delete one seeded profile, then click Restore Presets
    pm.save_profile("My Custom Track", {"preprocess_rdp_scale_factor": 0.33})
    deleted_name = "2. De-Jitter — Aggressive (Wobbly Hand)"
    pm.delete_profile(deleted_name)
    dock.refresh_profiles_combo(selected_name="My Custom Track")
    assert dock.profile_combo.findData(deleted_name) == -1

    dock.restore_presets_btn.click()

    assert dock.profile_combo.findData(deleted_name) > 0
    assert dock.profile_combo.findData("My Custom Track") > 0
    assert pm.get_profile("My Custom Track") == {"preprocess_rdp_scale_factor": 0.33}


def test_variance_profiles_isolate_targeted_subsystem_keys() -> None:
    """Each seeded variance profile differs from Default strictly in its targeted subsystem."""
    baseline = {k: v for k, v in DEFAULT_SKETCHER_CONFIG.items() if k != "active_profile"}
    baseline["solver_strategy"] = baseline["default_strategy"]

    assert set(PRESET_VARIANCE_PROFILES.keys()) == set(_EXPECTED_DIFF_KEYS.keys())
    for name, expected_keys in _EXPECTED_DIFF_KEYS.items():
        preset = PRESET_VARIANCE_PROFILES[name]
        changed = {k for k, v in preset.items() if baseline.get(k) != v}
        assert changed == expected_keys, f"{name} changed {changed}, expected {expected_keys}"
