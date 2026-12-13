"""Pure ModuSlot brand hygiene, native path/env/MIME/file-format, and UI tests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QByteArray, QMimeData, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.spaces.engine import SpacesEngine
from modules.spaces.models import SpaceDocument
from modules.track_designer.canvas import (
    MIME_TYPE_MODUSLOT_PART,
    MIME_TYPE_MODUSLOT_TRACK,
    TrackCanvas,
)
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import build_part_mime_data
from modules.track_designer.space_selector import discover_space_files
from moduslot import MODUSLOT_VERSION, __version__
from moduslot.__main__ import main as cli_main
from moduslot.core import paths
from moduslot.services.mqtt_service import _is_toast_topic
from moduslot.ui.main_window import APP_WINDOW_BASE_TITLE, MainWindow

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Dynamically constructed forbidden tokens so this test file itself stays clean.
_FORBIDDEN_BRAND = "slot" + "forge"
_FORBIDDEN_TRACK_EXT = ".sf" + "track"
_FORBIDDEN_SPACE_EXT = ".sf" + "space"

_SCAN_DIRS = ("src", "modules", "tests", "scripts")
_SCAN_ROOT_FILES = ("pyproject.toml", "AGENTS.md", "DEVELOPMENT.md", ".gitignore")
_SKIP_DIR_NAMES = frozenset(
    {
        "__pycache__",
        ".git",
        ".venv",
        ".pytest_cache",
        ".ruff_cache",
        "htmlcov",
        "libs",
    }
)
_TEXT_SUFFIXES = frozenset(
    {
        ".py",
        ".json",
        ".md",
        ".toml",
        ".cfg",
        ".ini",
        ".txt",
        ".qss",
        ".sql",
        ".svg",
        ".sh",
        ".bat",
        ".yml",
        ".yaml",
        ".gitignore",
    }
)


def _iter_project_text_files() -> list[Path]:
    """Return all tracked/source text files across the ModuSlot repository."""
    files: list[Path] = []
    for root_name in _SCAN_ROOT_FILES:
        candidate = _REPO_ROOT / root_name
        if candidate.is_file():
            files.append(candidate)

    for dir_name in _SCAN_DIRS:
        base_dir = _REPO_ROOT / dir_name
        if not base_dir.is_dir():
            continue
        for path in base_dir.rglob("*"):
            if any(part in _SKIP_DIR_NAMES for part in path.parts):
                continue
            if path.is_file() and (
                path.suffix.lower() in _TEXT_SUFFIXES or path.name in _SCAN_ROOT_FILES
            ):
                files.append(path)
    return sorted(files)


def _make_td_engine(tmp_path: Path) -> TrackDesignerEngine:
    """Create a TrackDesignerEngine backed by the real bundled PartsManagerEngine catalog."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_zero_legacy_brand_references_across_repository() -> None:
    """Assert zero occurrences of legacy brand tokens in source, tests, configs, and docs."""
    pattern = re.compile(
        rf"({re.escape(_FORBIDDEN_BRAND)}|{re.escape(_FORBIDDEN_TRACK_EXT)}|{re.escape(_FORBIDDEN_SPACE_EXT)})",
        re.IGNORECASE,
    )
    violations: list[str] = []

    for file_path in _iter_project_text_files():
        rel_path = file_path.relative_to(_REPO_ROOT)
        if pattern.search(str(rel_path)):
            violations.append(f"Filename violation: {rel_path}")
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(content.splitlines(), start=1):
            if pattern.search(line):
                violations.append(f"{rel_path}:{lineno}: {line.strip()}")

    assert violations == [], "Legacy brand references found:\n" + "\n".join(violations)


def test_pure_moduslot_paths_and_environment_variables(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ModuSlot exclusively resolves ~/.moduslot and MODUSLOT_* environment variables."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: fake_home))
    paths.set_runtime_root(None)

    for var in (paths.ENV_HOME, paths.ENV_CONFIG, paths.ENV_DEBUG, paths.ENV_HEADLESS):
        monkeypatch.delenv(var, raising=False)

    assert paths.get_runtime_root() == fake_home / ".moduslot"
    assert not hasattr(paths, "migrate_legacy_runtime_dir")

    # Legacy env var is completely ignored
    legacy_home_env = _FORBIDDEN_BRAND.upper() + "_HOME"
    monkeypatch.setenv(legacy_home_env, str(tmp_path / "ignored_home"))
    assert paths.get_runtime_root() == fake_home / ".moduslot"

    # MODUSLOT_* env vars work cleanly
    custom_home = tmp_path / "moduslot_home"
    monkeypatch.setenv(paths.ENV_HOME, str(custom_home))
    assert paths.get_runtime_root() == custom_home.resolve()

    custom_cfg = tmp_path / "custom_config.json"
    monkeypatch.setenv(paths.ENV_CONFIG, str(custom_cfg))
    assert paths.get_config_path() == custom_cfg.resolve()

    monkeypatch.setenv(paths.ENV_DEBUG, "true")
    assert paths.is_env_truthy(paths.ENV_DEBUG) is True

    monkeypatch.setenv(paths.ENV_HEADLESS, "1")
    assert paths.is_env_truthy(paths.ENV_HEADLESS) is True
    assert cli_main([]) == 0


def test_track_canvas_strict_moduslot_mime_data(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """TrackCanvas exclusively accepts application/x-moduslot-part and x-moduslot-track."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = _make_td_engine(tmp_path)
    canvas = TrackCanvas(engine)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()

    # Palette produces application/x-moduslot-part
    part_mime = build_part_mime_data("C8205", "scalextric_sport_132")
    assert part_mime.hasFormat(MIME_TYPE_MODUSLOT_PART)

    # Legacy MIME payload is rejected
    legacy_mime = QMimeData()
    legacy_mime.setData(
        f"application/x-{_FORBIDDEN_BRAND}-part",
        QByteArray(
            json.dumps({"part_number": "C8205", "system_id": "scalextric_sport_132"}).encode(
                "utf-8"
            )
        ),
    )
    drop_pos = QPointF(400.0, 300.0)
    rejected_enter = QDragEnterEvent(
        drop_pos.toPoint(),
        Qt.DropAction.CopyAction,
        legacy_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(rejected_enter)
    assert not rejected_enter.isAccepted()

    # Native ModuSlot drag-and-drop succeeds
    enter_ev = QDragEnterEvent(
        drop_pos.toPoint(),
        Qt.DropAction.CopyAction,
        part_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()

    move_ev = QDragMoveEvent(
        drop_pos.toPoint(),
        Qt.DropAction.CopyAction,
        part_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragMoveEvent(move_ev)
    assert move_ev.isAccepted()

    drop_ev = QDropEvent(
        drop_pos,
        Qt.DropAction.CopyAction,
        part_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dropEvent(drop_ev)
    assert drop_ev.isAccepted()
    assert len(engine.graph.pieces) == 1

    # Copy & Paste use application/x-moduslot-track exclusively
    first_id = next(iter(engine.graph.pieces))
    engine.select_piece(first_id)
    assert canvas.copy_selected_parts() is True
    clipboard = QApplication.clipboard()
    assert clipboard is not None
    assert clipboard.mimeData().hasFormat(MIME_TYPE_MODUSLOT_TRACK)

    pasted = canvas.paste_parts(QPointF(500.0, 500.0))
    assert len(pasted) == 1
    assert len(engine.graph.pieces) == 2

    # Legacy clipboard MIME payload is ignored
    canvas._clipboard = None
    legacy_clip = QMimeData()
    legacy_clip.setData(
        f"application/x-{_FORBIDDEN_BRAND}-track",
        QByteArray(json.dumps(engine.serialize_pieces_for_clipboard()).encode("utf-8")),
    )
    clipboard.setMimeData(legacy_clip)
    assert canvas.paste_parts(QPointF(600.0, 600.0)) == []


def test_native_track_and_space_extensions_only(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Only native .moduslot/.mslot/.json tracks and .msspace/.json spaces are discovered."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = _make_td_engine(tmp_path)
    engine.place_at_track_head("C8205")
    tracks_dir = engine.get_tracks_dir()

    native_moduslot = tracks_dir / "suzuka.moduslot"
    native_mslot = tracks_dir / "monza.mslot"
    ignored_legacy = tracks_dir / f"old{_FORBIDDEN_TRACK_EXT}"
    ignored_brand = tracks_dir / f"old.{_FORBIDDEN_BRAND}"

    assert engine.save_track(native_moduslot) is True
    assert engine.save_track(native_mslot) is True
    ignored_legacy.write_text('{"pieces": []}', encoding="utf-8")
    ignored_brand.write_text('{"pieces": []}', encoding="utf-8")

    listed = engine.list_saved_tracks()
    assert {p.name for p in listed} == {"suzuka.moduslot", "monza.mslot"}

    spaces_engine = SpacesEngine()
    spaces_dir = spaces_engine.get_spaces_dir()
    doc_payload = json.dumps(SpaceDocument(name="Basement").to_dict(), indent=2)
    (spaces_dir / "basement.msspace").write_text(doc_payload, encoding="utf-8")
    (spaces_dir / f"old_room{_FORBIDDEN_SPACE_EXT}").write_text(doc_payload, encoding="utf-8")

    saved_spaces = spaces_engine.list_saved_spaces()
    assert {p.name for p in saved_spaces} == {"basement.msspace"}
    discovered = discover_space_files(spaces_dir)
    assert len(discovered) == 1


def test_mqtt_toast_topic_strictly_moduslot() -> None:
    """MQTT toast topic matcher strictly accepts moduslot/* prefixes."""
    assert _is_toast_topic("moduslot/toast") is True
    assert _is_toast_topic("moduslot/race/toast") is True
    assert _is_toast_topic(f"{_FORBIDDEN_BRAND}/toast") is False
    assert _is_toast_topic(f"{_FORBIDDEN_BRAND}/race/toast") is False
    assert _is_toast_topic("other/toast") is False


def test_main_window_moduslot_branding_and_about_dialog(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow displays pure ModuSlot title, menu items, and About ModuSlot dialog."""
    assert isolated_runtime_root.name == ".moduslot"
    assert __version__ == MODUSLOT_VERSION
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == APP_WINDOW_BASE_TITLE
    assert window.windowTitle() == "ModuSlot — Modular Desktop Slot Car Suite"
    assert window.preferences_action.text() == "ModuSlot Preferences"
    assert window.help_action.text() == "ModuSlot Help"
    assert window.about_action.text() == "About ModuSlot"

    from moduslot.ui.about_dialog import AboutDialog

    captured_dialogs: list[AboutDialog] = []

    def _capture_exec(dlg: AboutDialog) -> int:
        captured_dialogs.append(dlg)
        return int(AboutDialog.DialogCode.Accepted)

    with patch.object(AboutDialog, "exec", new=_capture_exec):
        window.about_action.trigger()
    assert len(captured_dialogs) == 1
    about_dlg = captured_dialogs[0]
    assert about_dlg.windowTitle() == "About ModuSlot"
    assert f"ModuSlot v{__version__}" in about_dlg.legal_notice_text
    assert "Modular Desktop Slot Car Suite" in about_dlg.legal_notice_text
    assert "GNU General Public License" in about_dlg.legal_notice_text
    window.close()
