"""Tests for automated startup module dependency bootstrapping."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from slotforge.core.venv_manager import VenvManager
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _write_module_manifest(
    base_dir: Path,
    module_id: str,
    *,
    python_dependencies: list[str] | None = None,
) -> Path:
    mod_dir = base_dir / module_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    (mod_dir / "module.py").write_text(
        "from slotforge.modules.base import BaseEngine, BaseModule, BaseView\n"
        "class DummyModule(BaseModule):\n"
        "    def create_engine(self) -> BaseEngine:\n"
        "        return BaseEngine()\n"
        "    def create_view(self, engine: BaseEngine) -> BaseView:\n"
        "        return BaseView(engine=engine)\n",
        encoding="utf-8",
    )
    manifest = {
        "id": module_id,
        "name": module_id.title(),
        "version": "1.0.0",
        "entry_point": "module.py:DummyModule",
        "dependencies": [],
        "python_dependencies": python_dependencies or [],
    }
    (mod_dir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    return mod_dir


def test_venv_manager_parse_and_is_package_installed(tmp_path: Path) -> None:
    """VenvManager parses PEP 508 specifiers and detects installed vs missing packages."""
    venv_mgr = VenvManager(venv_dir=tmp_path / "venv")

    assert venv_mgr.parse_package_name("bleak>=0.21.0") == "bleak"
    assert venv_mgr.parse_package_name("paho-mqtt[extra]==2.1.0") == "paho-mqtt"
    assert venv_mgr.parse_package_name("   ") == ""

    # Standard library and installed packages are detected
    assert venv_mgr.is_package_installed("json>=1.0") is True
    assert venv_mgr.is_package_installed("importlib") is True

    # Non-existent and invalid packages return False
    assert venv_mgr.is_package_installed("definitely_not_installed_pkg_xyz>=9.9") is False
    assert venv_mgr.is_package_installed("not-installed-hyphen-pkg>=1.0") is False
    assert venv_mgr.is_package_installed("") is False


def test_bootstrap_module_dependencies_provisions_missing_and_remounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ModuleManager.bootstrap_module_dependencies() installs missing deps and refreshes caches."""
    modules_dir = tmp_path / "modules"
    _write_module_manifest(
        modules_dir,
        "mod_a",
        python_dependencies=["json>=1.0", "fake_ble_pkg>=0.21.0"],
    )
    _write_module_manifest(
        modules_dir,
        "mod_b",
        python_dependencies=["fake_ble_pkg>=0.21.0", "fake_other_pkg==2.0"],
    )

    events: list[tuple[str, object]] = []
    venv_mgr = VenvManager(venv_dir=tmp_path / "venv")

    monkeypatch.setattr(
        venv_mgr,
        "mount_site_packages",
        lambda: events.append(("mount", None)) or True,
    )
    monkeypatch.setattr(
        venv_mgr,
        "ensure_venv",
        lambda: events.append(("ensure_venv", None)) or (tmp_path / "venv"),
    )
    monkeypatch.setattr(
        venv_mgr,
        "is_package_installed",
        lambda req: req.startswith("json"),
    )
    monkeypatch.setattr(
        venv_mgr,
        "install_requirements",
        lambda reqs: events.append(("install", list(reqs))) or True,
    )

    cache_invalidated = {"count": 0}
    real_invalidate = importlib.invalidate_caches

    def _tracked_invalidate() -> None:
        cache_invalidated["count"] += 1
        real_invalidate()

    monkeypatch.setattr(importlib, "invalidate_caches", _tracked_invalidate)

    manager = ModuleManager(
        event_bus=EventBus(),
        db_manager=DatabaseManager(),
        search_dirs=[modules_dir],
        venv_manager=venv_mgr,
    )
    manager.discover_modules()
    events.clear()

    manager.bootstrap_module_dependencies()

    assert events == [
        ("mount", None),
        ("ensure_venv", None),
        ("install", ["fake_ble_pkg>=0.21.0", "fake_other_pkg==2.0"]),
        ("mount", None),
    ]
    assert cache_invalidated["count"] == 1


def test_bootstrap_module_dependencies_noop_when_all_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When all declared python_dependencies are installed, pip is never invoked."""
    modules_dir = tmp_path / "modules"
    _write_module_manifest(modules_dir, "mod_ok", python_dependencies=["json>=1.0"])

    venv_mgr = VenvManager(venv_dir=tmp_path / "venv")
    install_called = False

    def _unexpected_install(_reqs: list[str]) -> bool:
        nonlocal install_called
        install_called = True
        return True

    monkeypatch.setattr(venv_mgr, "install_requirements", _unexpected_install)

    manager = ModuleManager(
        event_bus=EventBus(),
        db_manager=DatabaseManager(),
        search_dirs=[modules_dir],
        venv_manager=venv_mgr,
    )
    manager.discover_modules()
    manager.bootstrap_module_dependencies()

    assert install_called is False


def test_bootstrap_module_dependencies_handles_install_failure_gracefully(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed auto-provisioning logs an error without crashing startup."""
    modules_dir = tmp_path / "modules"
    _write_module_manifest(modules_dir, "mod_fail", python_dependencies=["missing_pkg_abc>=1.0"])
    _write_module_manifest(
        modules_dir, "mod_disabled", python_dependencies=["skipped_disabled_pkg>=1.0"]
    )

    venv_mgr = VenvManager(venv_dir=tmp_path / "venv")
    attempted: list[list[str]] = []

    monkeypatch.setattr(venv_mgr, "mount_site_packages", lambda: True)
    monkeypatch.setattr(venv_mgr, "ensure_venv", lambda: tmp_path / "venv")
    monkeypatch.setattr(venv_mgr, "is_package_installed", lambda _req: False)
    monkeypatch.setattr(
        venv_mgr,
        "install_requirements",
        lambda reqs: attempted.append(list(reqs)) or False,
    )

    manager = ModuleManager(
        event_bus=EventBus(),
        db_manager=DatabaseManager(),
        search_dirs=[modules_dir],
        venv_manager=venv_mgr,
    )
    manager.discover_modules()
    manager._disabled["mod_disabled"] = "manually disabled"

    manager.bootstrap_module_dependencies()

    assert attempted == [["missing_pkg_abc>=1.0"]]
