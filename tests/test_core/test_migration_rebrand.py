"""Tests for ModuSlot rebrand, legacy ~/.slotforge migration, env vars, MIME & file shims."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QByteArray, QMimeData, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.spaces.engine import SpacesEngine
from modules.spaces.models import SpaceDocument
from modules.track_designer.canvas import (
    LEGACY_MIME_TYPE_PART,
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


def _make_td_engine(tmp_path: Path) -> TrackDesignerEngine:
    """Create a TrackDesignerEngine backed by the real bundled PartsManagerEngine catalog."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_legacy_slotforge_directory_auto_migrates_to_moduslot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mocked legacy ~/.slotforge/config.json and documents auto-migrate to ~/.moduslot/."""
    fake_home = tmp_path / "home"
    legacy_dir = fake_home / ".slotforge"
    (legacy_dir / "documents" / "tracks").mkdir(parents=True)
    (legacy_dir / "documents" / "spaces").mkdir(parents=True)
    (legacy_dir / "tracks").mkdir(parents=True)
    (legacy_dir / "spaces").mkdir(parents=True)

    legacy_cfg = {"general": {"units": "imperial", "language": "en"}}
    (legacy_dir / "config.json").write_text(json.dumps(legacy_cfg), encoding="utf-8")
    (legacy_dir / "documents" / "tracks" / "oval.slotforge").write_text(
        '{"pieces": []}', encoding="utf-8"
    )
    (legacy_dir / "documents" / "spaces" / "garage.sfspace").write_text(
        '{"name": "Garage"}', encoding="utf-8"
    )
    (legacy_dir / "tracks" / "top_level.sftrack").write_text('{"pieces": []}', encoding="utf-8")
    (legacy_dir / "spaces" / "top_space.json").write_text('{"name": "Top"}', encoding="utf-8")

    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: fake_home))
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    monkeypatch.delenv(paths.LEGACY_ENV_HOME, raising=False)
    paths.set_runtime_root(None)

    with caplog.at_level(logging.INFO, logger="moduslot.core.paths"):
        paths.ensure_runtime_directories()

    new_dir = fake_home / ".moduslot"
    assert new_dir.is_dir()
    assert json.loads((new_dir / "config.json").read_text(encoding="utf-8")) == legacy_cfg
    assert (new_dir / "documents" / "tracks" / "oval.slotforge").is_file()
    assert (new_dir / "documents" / "tracks" / "top_level.sftrack").is_file()
    assert (new_dir / "documents" / "spaces" / "garage.sfspace").is_file()
    assert (new_dir / "documents" / "spaces" / "top_space.json").is_file()
    assert (new_dir / "exports").is_dir()
    # Zero-loss: legacy directory remains untouched
    assert (legacy_dir / "config.json").is_file()
    assert any(
        "[Core] Migrated legacy SlotForge configuration from ~/.slotforge to ~/.moduslot"
        in rec.message
        for rec in caplog.records
    )

    # Subsequent calls are idempotent and do not re-migrate
    assert paths.migrate_legacy_runtime_dir() is False


def test_environment_variables_primary_and_legacy_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MODUSLOT_* env vars take precedence, with fallback to legacy SLOTFORGE_*."""
    paths.set_runtime_root(None)
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    monkeypatch.delenv(paths.LEGACY_ENV_HOME, raising=False)
    monkeypatch.delenv(paths.ENV_CONFIG, raising=False)
    monkeypatch.delenv(paths.LEGACY_ENV_CONFIG, raising=False)
    monkeypatch.delenv(paths.ENV_DEBUG, raising=False)
    monkeypatch.delenv(paths.LEGACY_ENV_DEBUG, raising=False)
    monkeypatch.delenv(paths.ENV_HEADLESS, raising=False)
    monkeypatch.delenv(paths.LEGACY_ENV_HEADLESS, raising=False)

    legacy_home = tmp_path / "legacy_env_home"
    primary_home = tmp_path / "primary_env_home"
    monkeypatch.setenv(paths.LEGACY_ENV_HOME, str(legacy_home))
    assert paths.get_runtime_root() == legacy_home.resolve()

    monkeypatch.setenv(paths.ENV_HOME, str(primary_home))
    assert paths.get_runtime_root() == primary_home.resolve()

    legacy_cfg = tmp_path / "legacy_cfg.json"
    primary_cfg = tmp_path / "primary_cfg.json"
    monkeypatch.setenv(paths.LEGACY_ENV_CONFIG, str(legacy_cfg))
    assert paths.get_config_path() == legacy_cfg.resolve()

    monkeypatch.setenv(paths.ENV_CONFIG, str(primary_cfg))
    assert paths.get_config_path() == primary_cfg.resolve()

    monkeypatch.setenv(paths.LEGACY_ENV_DEBUG, "true")
    assert paths.is_env_truthy(paths.ENV_DEBUG, paths.LEGACY_ENV_DEBUG) is True

    monkeypatch.setenv(paths.LEGACY_ENV_HEADLESS, "1")
    assert paths.is_env_truthy(paths.ENV_HEADLESS, paths.LEGACY_ENV_HEADLESS) is True

    # Headless env var lets CLI exit cleanly without GUI
    assert cli_main([]) == 0


def test_track_canvas_accepts_moduslot_and_legacy_slotforge_mime_data(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """TrackCanvas accepts both application/x-moduslot-part and legacy x-slotforge-part."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = _make_td_engine(tmp_path)
    canvas = TrackCanvas(engine)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()

    # Palette produces primary application/x-moduslot-part
    primary_mime = build_part_mime_data("C8205", "scalextric_sport_132")
    assert primary_mime.hasFormat(MIME_TYPE_MODUSLOT_PART)

    # Legacy drag-and-drop payload using application/x-slotforge-part
    legacy_mime = QMimeData()
    legacy_mime.setData(
        LEGACY_MIME_TYPE_PART,
        QByteArray(
            json.dumps({"part_number": "C8205", "system_id": "scalextric_sport_132"}).encode(
                "utf-8"
            )
        ),
    )

    drop_pos = QPointF(400.0, 300.0)
    enter_ev = QDragEnterEvent(
        drop_pos.toPoint(),
        Qt.DropAction.CopyAction,
        legacy_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()

    move_ev = QDragMoveEvent(
        drop_pos.toPoint(),
        Qt.DropAction.CopyAction,
        legacy_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dragMoveEvent(move_ev)
    assert move_ev.isAccepted()

    drop_ev = QDropEvent(
        drop_pos,
        Qt.DropAction.CopyAction,
        legacy_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.dropEvent(drop_ev)
    assert drop_ev.isAccepted()
    assert len(engine.graph.pieces) == 1

    # Copy produces primary application/x-moduslot-track
    first_id = next(iter(engine.graph.pieces))
    engine.select_piece(first_id)
    assert canvas.copy_selected_parts() is True
    clipboard = QApplication.clipboard()
    assert clipboard is not None
    assert clipboard.mimeData().hasFormat(MIME_TYPE_MODUSLOT_TRACK)

    # Paste also accepts legacy application/x-slotforge-track clipboard payloads
    payload = engine.serialize_pieces_for_clipboard()
    assert payload is not None
    canvas._clipboard = None
    legacy_clip = QMimeData()
    legacy_clip.setData(
        "application/x-slotforge-track",
        QByteArray(json.dumps(payload).encode("utf-8")),
    )
    clipboard.setMimeData(legacy_clip)
    pasted = canvas.paste_parts(QPointF(500.0, 500.0))
    assert len(pasted) == 1
    assert len(engine.graph.pieces) == 2


def test_legacy_track_and_space_files_load_cleanly(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Opening legacy .slotforge/.sftrack track files and .sfspace files works seamlessly."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = _make_td_engine(tmp_path)
    engine.place_at_track_head("C8205")
    tracks_dir = engine.get_tracks_dir()

    legacy_slotforge = tracks_dir / "classic_oval.slotforge"
    legacy_sftrack = tracks_dir / "monaco.sftrack"
    native_moduslot = tracks_dir / "suzuka.moduslot"

    assert engine.save_track(legacy_slotforge) is True
    assert engine.save_track(legacy_sftrack) is True
    assert engine.save_track(native_moduslot) is True

    listed = engine.list_saved_tracks()
    assert {p.name for p in listed} == {
        "classic_oval.slotforge",
        "monaco.sftrack",
        "suzuka.moduslot",
    }

    fresh_engine = _make_td_engine(tmp_path)
    assert fresh_engine.load_track(legacy_slotforge) is True
    assert len(fresh_engine.graph.pieces) == 1
    assert fresh_engine.load_track(legacy_sftrack) is True
    assert len(fresh_engine.graph.pieces) == 1

    # Spaces: .msspace and legacy .sfspace
    spaces_engine = SpacesEngine()
    spaces_dir = spaces_engine.get_spaces_dir()
    doc = SpaceDocument(name="Basement")
    doc_payload = json.dumps(doc.to_dict(), indent=2)
    (spaces_dir / "basement.msspace").write_text(doc_payload, encoding="utf-8")
    (spaces_dir / "legacy_room.sfspace").write_text(doc_payload, encoding="utf-8")

    saved_spaces = spaces_engine.list_saved_spaces()
    assert {p.name for p in saved_spaces} == {"basement.msspace", "legacy_room.sfspace"}
    discovered = discover_space_files(spaces_dir)
    assert len(discovered) == 2


def test_mqtt_toast_topic_accepts_moduslot_and_legacy_slotforge() -> None:
    """MQTT toast topic matcher accepts moduslot/* and legacy slotforge/* prefixes."""
    assert _is_toast_topic("moduslot/toast") is True
    assert _is_toast_topic("moduslot/race/toast") is True
    assert _is_toast_topic("slotforge/toast") is True
    assert _is_toast_topic("slotforge/race/toast") is True
    assert _is_toast_topic("other/toast") is False


def test_main_window_moduslot_branding_and_about_dialog(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow displays ModuSlot title, menu items, and About ModuSlot dialog."""
    assert isolated_runtime_root.name == ".moduslot"
    assert __version__ == MODUSLOT_VERSION
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == APP_WINDOW_BASE_TITLE
    assert "ModuSlot" in window.windowTitle()
    assert window.preferences_action.text() == "ModuSlot Preferences"
    assert window.help_action.text() == "ModuSlot Help"
    assert window.about_action.text() == "About ModuSlot"

    with patch.object(QMessageBox, "about") as mock_about:
        window.about_action.trigger()
        mock_about.assert_called_once()
        _parent, title, body = mock_about.call_args.args
        assert title == "About ModuSlot"
        assert f"ModuSlot v{__version__}" in body
        assert "Modular Desktop Slot Car Suite" in body
        assert "License" in body
    window.close()
