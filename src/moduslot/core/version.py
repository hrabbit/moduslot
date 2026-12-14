"""Single-source Semantic Versioning helper for ModuSlot."""

from __future__ import annotations

import importlib.metadata
import re
import tomllib
from pathlib import Path

SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
DEFAULT_FALLBACK_VERSION = "0.0.0"


def is_valid_semver(version: str) -> bool:
    """Return True if ``version`` is a strict ``MAJOR.MINOR.PATCH`` string."""
    return bool(SEMVER_RE.match(version.strip()))


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a strict ``MAJOR.MINOR.PATCH`` string into an integer 3-tuple."""
    match = SEMVER_RE.match(version.strip())
    if match is None:
        msg = f"Invalid SemVer version string (expected MAJOR.MINOR.PATCH): {version!r}"
        raise ValueError(msg)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _read_pyproject_version(pyproject_path: Path) -> str | None:
    if not pyproject_path.is_file():
        return None
    try:
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    project = data.get("project")
    if isinstance(project, dict):
        raw_version = project.get("version")
        if isinstance(raw_version, str) and raw_version.strip():
            return raw_version.strip()
    return None


def get_app_version(repo_root: Path | None = None) -> str:
    """Return the validated SemVer string for ModuSlot.

    Reads ``[project].version`` from ``pyproject.toml`` first so editable
    checkouts reflect version bumps immediately without reinstalling, then
    falls back to ``importlib.metadata.version("moduslot")`` for wheel installs.
    """
    root = repo_root if repo_root is not None else Path(__file__).resolve().parents[3]
    version = _read_pyproject_version(root / "pyproject.toml")
    if version is None:
        try:
            version = importlib.metadata.version("moduslot").strip()
        except importlib.metadata.PackageNotFoundError:
            return DEFAULT_FALLBACK_VERSION
    if not is_valid_semver(version):
        msg = f"ModuSlot version must be strict MAJOR.MINOR.PATCH, got {version!r}"
        raise ValueError(msg)
    return version
