"""Tests for single-source SemVer version helper, CLI --version, and CHANGELOG sync script."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from moduslot import __version__
from moduslot.core.version import (
    DEFAULT_FALLBACK_VERSION,
    get_app_version,
    is_valid_semver,
    parse_semver,
)


def _load_check_version_sync() -> Any:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "check_version_sync.py"
    spec = importlib.util.spec_from_file_location("moduslot_check_version_sync", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_get_app_version_reads_pyproject_and_validates_semver(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_app_version reads pyproject.toml first, falls back to metadata, and validates SemVer."""
    repo_root = Path(__file__).resolve().parents[2]
    expected = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    assert get_app_version() == expected
    assert __version__ == expected
    assert is_valid_semver(expected) is True
    assert parse_semver("1.2.3") == (1, 2, 3)

    with pytest.raises(ValueError, match="Invalid SemVer"):
        parse_semver("1.2")

    # Editable checkout override
    custom_root = tmp_path / "custom_repo"
    custom_root.mkdir()
    (custom_root / "pyproject.toml").write_text(
        '[project]\nname = "moduslot"\nversion = "2.4.1"\n',
        encoding="utf-8",
    )
    assert get_app_version(repo_root=custom_root) == "2.4.1"

    # Invalid SemVer in pyproject.toml raises ValueError
    (custom_root / "pyproject.toml").write_text(
        '[project]\nname = "moduslot"\nversion = "v2.4"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="strict MAJOR.MINOR.PATCH"):
        get_app_version(repo_root=custom_root)

    # Missing pyproject.toml falls back to importlib.metadata, then DEFAULT_FALLBACK_VERSION
    empty_root = tmp_path / "wheel_only"
    empty_root.mkdir()
    monkeypatch.setattr(importlib.metadata, "version", lambda _name: "3.1.4")
    assert get_app_version(repo_root=empty_root) == "3.1.4"

    monkeypatch.setattr(
        importlib.metadata,
        "version",
        lambda _name: (_ for _ in ()).throw(importlib.metadata.PackageNotFoundError("moduslot")),
    )
    assert get_app_version(repo_root=empty_root) == DEFAULT_FALLBACK_VERSION


def test_cli_version_subprocess_outputs_moduslot_semver() -> None:
    """python -m moduslot --version prints 'ModuSlot <version>' and exits 0."""
    expected = get_app_version()
    for flag in ("--version", "-V"):
        proc = subprocess.run(
            [sys.executable, "-m", "moduslot", flag],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0
        assert proc.stdout.strip() == f"ModuSlot {expected}"


def test_check_version_sync_passes_on_repo_and_detects_mismatches(tmp_path: Path) -> None:
    """check_version_sync passes on the real repo and catches mismatch/empty/unbumped errors."""
    checker = _load_check_version_sync()
    real_repo = Path(__file__).resolve().parents[2]
    assert checker.main(["--repo-root", str(real_repo)]) == 0

    # Mismatched version fails cleanly
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    (fake_repo / "pyproject.toml").write_text(
        '[project]\nname = "moduslot"\nversion = "1.3.0"\n',
        encoding="utf-8",
    )
    (fake_repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.2.0] - 2026-12-13\n\n- Initial release.\n",
        encoding="utf-8",
    )
    ok, msg = checker.check_version_and_changelog(fake_repo)
    assert ok is False
    assert "Version mismatch" in msg

    # Matching version with empty section fails cleanly
    (fake_repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.3.0] - 2026-12-14\n\n### Added\n\n## [1.2.0] - 2026-12-13\n- Old\n",
        encoding="utf-8",
    )
    ok_empty, msg_empty = checker.check_version_and_changelog(fake_repo)
    assert ok_empty is False
    assert "no bullet entries" in msg_empty

    # --check-bump against a real local git ref catches unbumped version and passes when bumped
    subprocess.run(["git", "init", "-b", "develop"], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Test"], cwd=fake_repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "t@e.com"], cwd=fake_repo, check=True, capture_output=True
    )
    (fake_repo / "pyproject.toml").write_text(
        '[project]\nname = "moduslot"\nversion = "1.2.0"\n',
        encoding="utf-8",
    )
    (fake_repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.2.0] - 2026-12-13\n\n- Initial.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "update-ref", "refs/remotes/origin/develop", "HEAD"],
        cwd=fake_repo,
        check=True,
        capture_output=True,
    )

    # Add a code change without bumping version -> --check-bump fails
    (fake_repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "feat"], cwd=fake_repo, check=True, capture_output=True)
    assert checker.main(["--repo-root", str(fake_repo), "--check-bump"]) == 1

    # Bump version + update CHANGELOG.md -> --check-bump passes
    (fake_repo / "pyproject.toml").write_text(
        '[project]\nname = "moduslot"\nversion = "1.3.0"\n',
        encoding="utf-8",
    )
    (fake_repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [1.3.0] - 2026-12-14\n\n- Added app.\n\n"
        "## [1.2.0] - 2026-12-13\n\n- Initial.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=fake_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "bump"], cwd=fake_repo, check=True, capture_output=True)
    assert checker.main(["--repo-root", str(fake_repo), "--check-bump"]) == 0
