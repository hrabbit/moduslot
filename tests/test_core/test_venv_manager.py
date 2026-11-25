"""Unit tests for slotforge.core.venv_manager (VenvManager)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from slotforge.core import paths
from slotforge.core.venv_manager import (
    VenvManager,
    get_venv_manager,
    reset_venv_manager,
)


def test_venv_dir_uses_isolated_runtime_root(isolated_runtime_root: Path) -> None:
    """Default VenvManager resolves ~/.slotforge/venv under the active runtime root."""
    mgr = VenvManager()
    assert mgr.venv_dir == isolated_runtime_root / "venv"
    assert paths.get_venv_dir() == isolated_runtime_root / "venv"
    assert paths.get_user_dir() == isolated_runtime_root


def test_ensure_venv_creates_once_and_reuses_existing(tmp_path: Path) -> None:
    """ensure_venv calls EnvBuilder.create when missing and skips if python already exists."""
    venv_root = tmp_path / "venv"
    mgr = VenvManager(venv_dir=venv_root)

    with patch("slotforge.core.venv_manager.venv.EnvBuilder") as mock_builder_cls:
        mock_builder = MagicMock()
        mock_builder_cls.return_value = mock_builder

        def _fake_create(path_str: str) -> None:
            exe = Path(path_str) / "bin" / "python"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("#!/bin/sh\n", encoding="utf-8")

        mock_builder.create.side_effect = _fake_create

        created = mgr.ensure_venv()
        assert created == venv_root
        assert mock_builder.create.call_count == 1

        # Second call sees existing python executable and does not recreate
        reused = mgr.ensure_venv()
        assert reused == venv_root
        assert mock_builder.create.call_count == 1


def test_windows_paths_branch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Windows platform resolves Scripts/python.exe and Lib/site-packages."""
    mgr = VenvManager(venv_dir=tmp_path / "venv")
    monkeypatch.setattr("slotforge.core.venv_manager.sys.platform", "win32")
    assert mgr.get_python_executable() == tmp_path / "venv" / "Scripts" / "python.exe"
    assert mgr.get_site_packages_dir() == tmp_path / "venv" / "Lib" / "site-packages"


def test_get_site_packages_and_mount_into_sys_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """mount_site_packages returns False if missing, and mounts via site.addsitedir when present."""
    venv_root = tmp_path / "venv"
    mgr = VenvManager(venv_dir=venv_root)

    # Not yet created
    assert mgr.mount_site_packages() is False

    # Create a fallback lib64/python3.99/site-packages directory to test glob discovery
    site_pkg = venv_root / "lib64" / "python3.99" / "site-packages"
    site_pkg.mkdir(parents=True)
    assert mgr.get_site_packages_dir() == site_pkg

    # Also test preferred lib/pythonX.Y/site-packages taking precedence
    preferred = (
        venv_root
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    preferred.mkdir(parents=True)
    assert mgr.get_site_packages_dir() == preferred

    # Isolate sys.path so the test never pollutes the process sys.path
    isolated_sys_path = list(sys.path)
    monkeypatch.setattr(sys, "path", isolated_sys_path)

    with patch("slotforge.core.venv_manager.site.addsitedir") as mock_addsitedir:
        mock_addsitedir.side_effect = lambda p: isolated_sys_path.append(p)
        assert mgr.mount_site_packages() is True
        assert str(preferred.resolve()) in isolated_sys_path
        assert mock_addsitedir.call_count == 1

        # Second call is idempotent (already in sys.path)
        assert mgr.mount_site_packages() is True
        assert mock_addsitedir.call_count == 1


def test_install_requirements_and_requirements_file_success(tmp_path: Path) -> None:
    """install_requirements and install_requirements_file invoke pip subprocess and mount."""
    venv_root = tmp_path / "venv"
    python_exe = venv_root / "bin" / "python"
    python_exe.parent.mkdir(parents=True)
    python_exe.write_text("", encoding="utf-8")

    mgr = VenvManager(venv_dir=venv_root, timeout_seconds=45)

    # Empty requirements list short-circuits without running pip
    assert mgr.install_requirements([]) is True
    assert mgr.install_requirements(["   "]) is True

    mock_result = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="Successfully installed foo", stderr=""
    )
    with patch("slotforge.core.venv_manager.subprocess.run", return_value=mock_result) as mock_run:
        assert mgr.install_requirements(["foo>=1.0", " bar "]) is True
        mock_run.assert_called_once_with(
            [str(python_exe), "-m", "pip", "install", "foo>=1.0", "bar"],
            capture_output=True,
            text=True,
            check=False,
            timeout=45,
        )

    req_file = tmp_path / "requirements.txt"
    req_file.write_text("baz==2.0.0\n", encoding="utf-8")
    with patch("slotforge.core.venv_manager.subprocess.run", return_value=mock_result) as mock_run:
        assert mgr.install_requirements_file(req_file) is True
        mock_run.assert_called_once_with(
            [str(python_exe), "-m", "pip", "install", "-r", str(req_file)],
            capture_output=True,
            text=True,
            check=False,
            timeout=45,
        )

    # Missing requirements file returns False cleanly
    assert mgr.install_requirements_file(tmp_path / "does_not_exist.txt") is False


def test_install_requirements_failure_containment(tmp_path: Path) -> None:
    """Non-zero exit, timeout, and unexpected errors return False without raising."""
    venv_root = tmp_path / "venv"
    python_exe = venv_root / "bin" / "python"
    python_exe.parent.mkdir(parents=True)
    python_exe.write_text("", encoding="utf-8")

    mgr = VenvManager(venv_dir=venv_root, timeout_seconds=5)

    # 1. Non-zero pip exit code
    fail_result = subprocess.CompletedProcess(
        args=[], returncode=1, stdout="", stderr="ERROR: No matching distribution found"
    )
    with patch("slotforge.core.venv_manager.subprocess.run", return_value=fail_result):
        assert mgr.install_requirements(["nonexistent-pkg-xyz"]) is False

    # 2. Subprocess timeout
    with patch(
        "slotforge.core.venv_manager.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="pip", timeout=5),
    ):
        assert mgr.install_requirements(["slow-pkg"]) is False

    # 3. Unexpected OSError
    with patch(
        "slotforge.core.venv_manager.subprocess.run",
        side_effect=OSError("permission denied"),
    ):
        assert mgr.install_requirements(["broken-env-pkg"]) is False


def test_venv_manager_singleton_and_reset() -> None:
    """get_venv_manager returns a singleton until reset_venv_manager is called."""
    first = get_venv_manager()
    second = get_venv_manager()
    assert first is second

    reset_venv_manager()
    third = get_venv_manager()
    assert third is not first
