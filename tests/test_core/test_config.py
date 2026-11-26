"""Unit tests for slotforge.core.config (ConfigManager persistence)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from slotforge.core.config import (
    DEFAULT_CONFIG,
    ConfigManager,
    get_config_manager,
    reset_config_manager,
)


def test_config_manager_creates_default_file_in_isolated_root(
    isolated_runtime_root: Path,
) -> None:
    """Loading when config.json is absent creates the file with default schema."""
    mgr = ConfigManager()
    expected_path = isolated_runtime_root / "config.json"
    assert mgr.config_path == expected_path
    assert not expected_path.exists()

    loaded = mgr.load_config()
    assert expected_path.is_file()
    assert loaded == DEFAULT_CONFIG
    assert json.loads(expected_path.read_text(encoding="utf-8")) == DEFAULT_CONFIG


def test_config_manager_atomic_save_and_partial_merge(tmp_path: Path) -> None:
    """Saving persists atomically and loading merges missing keys from defaults."""
    cfg_path = tmp_path / "nested" / "config.json"
    mgr = ConfigManager(config_path=cfg_path)

    partial = {
        "general": {"units": "imperial", "theme": "Modern Light"},
        "mqtt": {"port": 2883},
        "custom_flag": True,
    }
    assert mgr.save_config(partial) is True
    assert cfg_path.is_file()

    # No leftover temp files in directory
    leftovers = list(cfg_path.parent.glob(".config_*.tmp"))
    assert leftovers == []

    reloaded = ConfigManager(config_path=cfg_path).load_config()
    assert reloaded["general"]["units"] == "imperial"
    assert reloaded["general"]["theme"] == "Modern Light"
    assert reloaded["general"]["language"] == "en"
    assert reloaded["mqtt"]["port"] == 2883
    assert reloaded["mqtt"]["host"] == "127.0.0.1"
    assert reloaded["mqtt"]["enabled"] is True
    assert reloaded["mqtt"]["auto_start"] is True
    assert reloaded["mqtt"]["bind_interface"] == "Localhost (127.0.0.1)"
    assert reloaded["mqtt"]["custom_ip"] == ""
    assert reloaded["modules"]["enabled_order"] == ["dashboard"]
    assert reloaded["custom_flag"] is True


def test_config_manager_get_set_and_get_all(isolated_runtime_root: Path) -> None:
    """get(), set(), and get_all() manage section keys safely without leaking mutable state."""
    del isolated_runtime_root
    mgr = ConfigManager()

    assert mgr.get("general", "units") == "metric"
    assert mgr.get("general", "missing_key", "fallback") == "fallback"
    assert mgr.get("missing_section", "key", 42) == 42

    mgr.set("general", "units", "imperial")
    assert mgr.get("general", "units") == "imperial"

    mgr.set("new_section", "alpha", [1, 2, 3])
    fetched = mgr.get("new_section", "alpha")
    assert fetched == [1, 2, 3]
    fetched.append(99)
    assert mgr.get("new_section", "alpha") == [1, 2, 3]

    # Overwriting a non-dict section with a key replaces it cleanly
    mgr.save_config({"scalar_section": "hello"})
    mgr.set("scalar_section", "nested", "world")
    assert mgr.get("scalar_section", "nested") == "world"

    snapshot = mgr.get_all()
    snapshot["general"]["units"] = "corrupted"
    assert mgr.get("general", "units") == "metric"


def test_config_manager_recovers_from_invalid_json_and_non_dict(tmp_path: Path) -> None:
    """Corrupt JSON or non-object root falls back safely to DEFAULT_CONFIG."""
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{not valid json", encoding="utf-8")

    mgr = ConfigManager(config_path=cfg_path)
    assert mgr.load_config() == DEFAULT_CONFIG

    cfg_path.write_text(json.dumps(["a", "list", "not", "dict"]), encoding="utf-8")
    assert mgr.load_config() == DEFAULT_CONFIG


def test_config_manager_save_handles_os_error_and_cleans_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """save_config returns False and removes any stray temp file when os.replace fails."""
    cfg_path = tmp_path / "config.json"
    mgr = ConfigManager(config_path=cfg_path)

    def _boom(_src: Path, _dst: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("slotforge.core.config.os.replace", _boom)
    assert mgr.save_config(DEFAULT_CONFIG) is False
    assert list(tmp_path.glob(".config_*.tmp")) == []

    # Also cover temp unlink error path gracefully
    with (
        patch("slotforge.core.config.os.replace", side_effect=OSError("fail")),
        patch.object(Path, "unlink", side_effect=OSError("unlink fail")),
    ):
        assert mgr.save_config(DEFAULT_CONFIG) is False


def test_config_manager_get_and_set_section(isolated_runtime_root: Path) -> None:
    """get_section() and set_section() namespace module settings cleanly with default merging."""
    del isolated_runtime_root
    mgr = ConfigManager()

    # Unknown module section falls back to provided defaults
    defaults = {"grid_size": 25, "snap": True}
    assert mgr.get_section("custom_mod", defaults=defaults) == {"grid_size": 25, "snap": True}
    assert mgr.get_section("custom_mod") == {}

    # Storing a module section namespaces it under module_settings
    mgr.set_section("custom_mod", {"grid_size": 50})
    merged = mgr.get_section("custom_mod", defaults=defaults)
    assert merged == {"grid_size": 50, "snap": True}
    assert mgr.get("module_settings", "custom_mod") == {"grid_size": 50}

    # Core top-level sections remain accessible via get_section / set_section
    general = mgr.get_section("general")
    assert general["units"] == "metric"
    mgr.set_section("general", {"units": "imperial", "language": "de"})
    assert mgr.get("general", "units") == "imperial"


def test_config_manager_singleton_lifecycle(isolated_runtime_root: Path) -> None:
    """get_config_manager returns a process-wide singleton resettable via reset_config_manager."""
    del isolated_runtime_root
    first = get_config_manager()
    second = get_config_manager()
    assert first is second

    reset_config_manager()
    third = get_config_manager()
    assert third is not first
