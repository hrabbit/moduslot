"""Unit tests for slotforge.core.paths and CLI runtime root overrides."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest

from slotforge import __version__
from slotforge.__main__ import main
from slotforge.core.paths import (
    ensure_runtime_directories,
    get_config_path,
    get_data_dir,
    get_documents_dir,
    get_languages_dir,
    get_logs_dir,
    get_module_db_path,
    get_modules_dir,
    get_runtime_root,
    get_spaces_dir,
    get_themes_dir,
    get_tracks_dir,
    set_runtime_root,
)


def test_default_runtime_root_uses_home_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Default runtime root resolves to ~/.slotforge when no override is set."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert get_runtime_root() == tmp_path / ".slotforge"


def test_set_and_reset_runtime_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """set_runtime_root overrides the active root and resets cleanly on None."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    custom_root = tmp_path / "custom_slotforge"

    returned = set_runtime_root(custom_root)
    assert returned == custom_root.resolve()
    assert get_runtime_root() == custom_root.resolve()

    reset_root = set_runtime_root(None)
    assert reset_root == tmp_path / "home" / ".slotforge"
    assert get_runtime_root() == tmp_path / "home" / ".slotforge"


def test_helper_path_accessors(isolated_runtime_root: Path) -> None:
    """All helper accessors resolve relative to the active runtime root."""
    assert get_config_path() == isolated_runtime_root / "config.json"
    assert get_data_dir() == isolated_runtime_root / "data"
    assert get_documents_dir() == isolated_runtime_root / "documents"
    assert get_modules_dir() == isolated_runtime_root / "modules"
    assert get_languages_dir() == isolated_runtime_root / "languages"
    assert get_themes_dir() == isolated_runtime_root / "themes"
    assert get_logs_dir() == isolated_runtime_root / "logs"
    assert get_module_db_path("dashboard") == isolated_runtime_root / "data" / "dashboard.db"


def test_get_spaces_dir_resolves_and_creates_directory(isolated_runtime_root: Path) -> None:
    """get_spaces_dir resolves ~/.slotforge/documents/spaces/ and creates it if missing."""
    expected = isolated_runtime_root / "documents" / "spaces"
    assert not expected.exists()

    resolved = get_spaces_dir()
    assert resolved == expected
    assert resolved.is_dir()


def test_get_tracks_dir_resolves_and_creates_directory(isolated_runtime_root: Path) -> None:
    """get_tracks_dir resolves ~/.slotforge/documents/tracks/ and creates it if missing."""
    expected = isolated_runtime_root / "documents" / "tracks"
    assert not expected.exists()

    resolved = get_tracks_dir()
    assert resolved == expected
    assert resolved.parts[-2:] == ("documents", "tracks")
    assert resolved.is_dir()


@pytest.mark.parametrize("bad_id", ["", "   ", ".", "..", "../escape", "a/b", "a\\b"])
def test_get_module_db_path_rejects_invalid_module_ids(
    isolated_runtime_root: Path,
    bad_id: str,
) -> None:
    """Invalid or path-traversal module IDs raise ValueError."""
    assert isolated_runtime_root.name == ".slotforge"
    with pytest.raises(ValueError, match="Invalid module_id"):
        get_module_db_path(bad_id)


def test_ensure_runtime_directories_creates_expected_tree(isolated_runtime_root: Path) -> None:
    """ensure_runtime_directories creates all standard directories and is idempotent."""
    expected_dirs = [
        isolated_runtime_root,
        get_data_dir(),
        get_documents_dir(),
        isolated_runtime_root / "documents" / "tracks",
        get_modules_dir(),
        get_languages_dir(),
        get_themes_dir(),
        get_logs_dir(),
    ]
    for directory in expected_dirs:
        assert not directory.exists()

    ensure_runtime_directories()
    for directory in expected_dirs:
        assert directory.is_dir()

    # Calling a second time succeeds without error.
    ensure_runtime_directories()
    for directory in expected_dirs:
        assert directory.is_dir()


@pytest.mark.parametrize("flag", ["--config-dir", "-c"])
def test_cli_config_dir_override_creates_directories(tmp_path: Path, flag: str) -> None:
    """CLI --config-dir / -c sets the runtime root and bootstraps subdirectories."""
    override_dir = tmp_path / "cli_runtime"
    exit_code = main([flag, str(override_dir), "--no-gui"])

    assert exit_code == 0
    assert get_runtime_root() == override_dir.resolve()
    assert (override_dir / "data").is_dir()
    assert (override_dir / "documents").is_dir()
    assert (override_dir / "modules").is_dir()
    assert (override_dir / "languages").is_dir()
    assert (override_dir / "themes").is_dir()
    assert (override_dir / "logs").is_dir()


def test_cli_without_config_dir_uses_default_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """CLI with no config-dir bootstraps the default ~/.slotforge directory."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    exit_code = main(["--no-gui"])

    assert exit_code == 0
    assert get_runtime_root() == tmp_path / ".slotforge"
    assert (tmp_path / ".slotforge" / "data").is_dir()
    assert (tmp_path / ".slotforge" / "logs").is_dir()


@pytest.mark.parametrize("flag", ["--version", "-v"])
def test_cli_version_flag(capsys: pytest.CaptureFixture[str], flag: str) -> None:
    """CLI --version / -v prints the package version and exits cleanly."""
    with pytest.raises(SystemExit) as exc_info:
        main([flag])

    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out


def test_module_entrypoint_executes_main(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Running slotforge.__main__ as __main__ invokes main() and exits with 0."""
    override_dir = tmp_path / "runpy_runtime"
    monkeypatch.setattr(
        sys,
        "argv",
        ["slotforge", "--config-dir", str(override_dir), "--no-gui"],
    )

    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("slotforge.__main__", run_name="__main__")

    assert exc_info.value.code == 0
    assert (override_dir / "data").is_dir()
