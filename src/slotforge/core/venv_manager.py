"""Runtime virtual environment manager for third-party SlotForge module dependencies."""

from __future__ import annotations

import importlib.util
import os
import re
import site
import subprocess
import sys
import threading
import venv
from pathlib import Path

from slotforge.core import paths
from slotforge.core.logger import get_logger

_logger = get_logger("core.venv_manager")

DEFAULT_PIP_TIMEOUT_SECONDS = 300
_PKG_NAME_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)")


class VenvManager:
    """Manages an isolated runtime virtual environment under ``~/.slotforge/venv/``."""

    def __init__(
        self,
        venv_dir: Path | None = None,
        timeout_seconds: int = DEFAULT_PIP_TIMEOUT_SECONDS,
    ) -> None:
        self._custom_venv_dir = venv_dir
        self._timeout_seconds = timeout_seconds

    @property
    def venv_dir(self) -> Path:
        """Return the root directory of the managed virtual environment."""
        if self._custom_venv_dir is not None:
            return self._custom_venv_dir
        return paths.get_user_dir() / "venv"

    def get_python_executable(self) -> Path:
        """Return the Python executable path inside the managed virtual environment."""
        if os.name == "nt" or sys.platform == "win32":
            return self.venv_dir / "Scripts" / "python.exe"
        return self.venv_dir / "bin" / "python"

    def get_site_packages_dir(self) -> Path:
        """Return the ``site-packages`` directory inside the managed virtual environment."""
        if os.name == "nt" or sys.platform == "win32":
            return self.venv_dir / "Lib" / "site-packages"

        py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
        preferred = self.venv_dir / "lib" / py_ver / "site-packages"
        if preferred.is_dir():
            return preferred

        for lib_name in ("lib", "lib64"):
            lib_dir = self.venv_dir / lib_name
            if lib_dir.is_dir():
                for candidate in sorted(lib_dir.glob("python*/site-packages")):
                    if candidate.is_dir():
                        return candidate

        return preferred

    def ensure_venv(self) -> Path:
        """Create the managed virtual environment if it does not already exist."""
        root = self.venv_dir
        python_exe = self.get_python_executable()
        if python_exe.is_file():
            return root

        root.parent.mkdir(parents=True, exist_ok=True)
        _logger.info("Creating runtime virtual environment at %s", root)
        builder = venv.EnvBuilder(with_pip=True)
        builder.create(str(root))
        return root

    def mount_site_packages(self) -> bool:
        """Mount the managed venv's ``site-packages`` into ``sys.path`` via ``site.addsitedir``."""
        site_packages = self.get_site_packages_dir()
        if not site_packages.is_dir():
            return False

        resolved = str(site_packages.resolve())
        existing = {str(Path(entry).resolve()) for entry in sys.path if entry}
        if resolved not in existing:
            site.addsitedir(resolved)
            _logger.debug("Mounted venv site-packages into sys.path: %s", resolved)
        return True

    @staticmethod
    def parse_package_name(requirement: str) -> str:
        """Extract the distribution/package name from a PEP 508 requirement specifier."""
        match = _PKG_NAME_RE.match(requirement)
        return match.group(1) if match is not None else ""

    def is_package_installed(self, requirement: str) -> bool:
        """Return True if the package named in ``requirement`` is importable."""
        pkg_name = self.parse_package_name(requirement)
        if not pkg_name:
            return False

        self.mount_site_packages()
        candidates = [pkg_name]
        normalized = pkg_name.replace("-", "_")
        if normalized != pkg_name:
            candidates.append(normalized)

        for candidate in candidates:
            try:
                if importlib.util.find_spec(candidate) is not None:
                    return True
            except (ImportError, ModuleNotFoundError, ValueError):
                continue
        return False

    def _run_pip(self, pip_args: list[str]) -> bool:
        """Execute pip inside the managed venv with full failure containment."""
        try:
            self.ensure_venv()
            python_exe = self.get_python_executable()
            cmd = [str(python_exe), "-m", "pip", *pip_args]
            _logger.info("Running pip command: %s", " ".join(cmd))
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=self._timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            _logger.error(
                "pip command timed out after %ss: %s",
                self._timeout_seconds,
                exc,
            )
            return False
        except Exception as exc:
            _logger.error("Failed to execute pip in runtime venv: %s", exc)
            return False

        if result.returncode != 0:
            _logger.error(
                "pip install failed (exit=%s): stdout=%s stderr=%s",
                result.returncode,
                result.stdout.strip(),
                result.stderr.strip(),
            )
            return False

        self.mount_site_packages()
        return True

    def install_requirements(self, requirements: list[str]) -> bool:
        """Provision ``requirements`` via pip inside the managed virtual environment."""
        cleaned = [req.strip() for req in requirements if isinstance(req, str) and req.strip()]
        if not cleaned:
            return True
        return self._run_pip(["install", *cleaned])

    def install_requirements_file(self, req_file: Path) -> bool:
        """Provision dependencies from a ``requirements.txt`` file inside the managed venv."""
        if not req_file.is_file():
            _logger.error("Requirements file not found: %s", req_file)
            return False
        return self._run_pip(["install", "-r", str(req_file)])


_venv_lock = threading.Lock()
_venv_manager_instance: VenvManager | None = None


def get_venv_manager() -> VenvManager:
    """Return the process-wide ``VenvManager`` singleton."""
    global _venv_manager_instance
    with _venv_lock:
        if _venv_manager_instance is None:
            _venv_manager_instance = VenvManager()
        return _venv_manager_instance


def reset_venv_manager() -> None:
    """Reset the global ``VenvManager`` singleton (for test isolation)."""
    global _venv_manager_instance
    with _venv_lock:
        _venv_manager_instance = None
