"""Tests for Track Designer recent tracks history and File -> Open Recent submenu."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QFileDialog, QMessageBox
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.recent_tracks import (
    DEFAULT_MAX_RECENT_TRACKS,
    RecentTracksManager,
    add_recent_track,
    clear_recent_tracks,
    get_recent_tracks,
    remove_recent_track,
)
from slotforge.core.config import ConfigManager, get_config_manager
from slotforge.modules.base import ModuleMetadata
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _make_module(
    qtbot: QtBot,
    event_bus: EventBus,
    db_manager: DatabaseManager,
    tmp_path: Path,
) -> TrackDesignerModule:
    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()

    module = TrackDesignerModule(meta)
    module.initialize(event_bus, db_manager)
    assert isinstance(module.engine, TrackDesignerEngine)
    module.engine.set_parts_engine(parts_engine)
    assert module.view is not None
    qtbot.addWidget(module.view)
    return module


def test_recent_tracks_storage(isolated_runtime_root: Path) -> None:
    """Verify MRU ordering, deduplication, capacity cap, missing-file pruning, and clear."""
    tracks_dir = isolated_runtime_root / "documents" / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)

    # Create 10 track files on disk
    files: list[Path] = []
    for idx in range(10):
        f = tracks_dir / f"track_{idx}.json"
        f.write_text("{}", encoding="utf-8")
        files.append(f)

    # Initially empty
    assert get_recent_tracks() == []

    # Add all 10 tracks; capacity should cap at 8 in MRU order (track_9 .. track_2)
    for f in files:
        add_recent_track(f)

    recent = get_recent_tracks()
    assert len(recent) == DEFAULT_MAX_RECENT_TRACKS
    assert recent == [f.resolve() for f in reversed(files[2:])]

    # Re-adding an existing track moves it to position 0 without duplicating
    add_recent_track(files[5])
    recent_after_dedup = get_recent_tracks()
    assert len(recent_after_dedup) == DEFAULT_MAX_RECENT_TRACKS
    assert recent_after_dedup[0] == files[5].resolve()
    assert recent_after_dedup.count(files[5].resolve()) == 1

    # Deleting a file from disk auto-prunes it on next get_recent_tracks()
    deleted_file = files[7]
    deleted_file.unlink()
    recent_pruned = get_recent_tracks()
    assert deleted_file.resolve() not in recent_pruned
    assert len(recent_pruned) == DEFAULT_MAX_RECENT_TRACKS - 1

    # Explicit removal works
    remove_recent_track(files[6])
    assert files[6].resolve() not in get_recent_tracks()

    # Persisted across a fresh ConfigManager pointing to the same config.json
    fresh_cfg = ConfigManager(config_path=get_config_manager().config_path)
    fresh_mgr = RecentTracksManager(config_manager=fresh_cfg)
    assert fresh_mgr.max_entries == DEFAULT_MAX_RECENT_TRACKS
    assert fresh_mgr.get_recent_tracks() == get_recent_tracks()

    # Clear resets config to []
    clear_recent_tracks()
    assert get_recent_tracks() == []
    section = get_config_manager().get_section("track_designer", defaults={})
    assert section.get("recent_tracks") == []


def test_open_recent_menu_ui(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Verify File menu CAD ordering, empty state, populated items, trigger, and clear."""
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module = _make_module(qtbot, event_bus, db_manager, tmp_path)

    try:
        file_actions = module.get_menu_actions()["File"]
        # Verify exact standard CAD File menu order (8 entries)
        assert len(file_actions) == 8
        assert file_actions[0].text() == "New Track"
        assert file_actions[1].text() == "Open Track..."
        assert file_actions[2].text() == "Open Recent"
        assert file_actions[2].menu() is not None
        assert file_actions[3].isSeparator()
        assert file_actions[4].text() == "Save Track"
        assert file_actions[5].text() == "Save Track As..."
        assert file_actions[6].isSeparator()
        assert file_actions[7].text() == "Open Tracks Folder"

        recent_menu = file_actions[2].menu()
        assert recent_menu is not None

        # Empty state shows disabled "No Recent Tracks"
        recent_menu.aboutToShow.emit()
        empty_actions = recent_menu.actions()
        assert len(empty_actions) == 1
        assert empty_actions[0].text() == "No Recent Tracks"
        assert empty_actions[0].isEnabled() is False

        # Save two real tracks so they appear in recent history
        tracks_dir = isolated_runtime_root / "documents" / "tracks"
        tracks_dir.mkdir(parents=True, exist_ok=True)
        track_a = tracks_dir / "AlphaCircuit.json"
        track_b = tracks_dir / "BetaCircuit.json"

        assert isinstance(module.engine, TrackDesignerEngine)
        assert module.view is not None
        module.engine.place_at_track_head("20509")
        assert module.view.save_document(track_a) is True

        module.engine.place_at_track_head("20509")
        assert module.view.save_document(track_b) is True

        # Rebuild via aboutToShow -> MRU order: BetaCircuit then AlphaCircuit
        recent_menu.aboutToShow.emit()
        populated_actions = recent_menu.actions()
        # 2 recent tracks + 1 separator + 1 Clear Recent Tracks = 4
        assert len(populated_actions) == 4
        assert populated_actions[0].text() == "&1. BetaCircuit.json"
        assert populated_actions[0].toolTip() == str(track_b.resolve())
        assert populated_actions[0].statusTip() == str(track_b.resolve())
        assert populated_actions[1].text() == "&2. AlphaCircuit.json"
        assert populated_actions[1].toolTip() == str(track_a.resolve())
        assert populated_actions[2].isSeparator()
        assert populated_actions[3].text() == "Clear Recent Tracks"

        # Triggering item #2 opens AlphaCircuit.json cleanly and promotes it to index 0
        populated_actions[1].trigger()
        assert module.get_document_name() == "AlphaCircuit.json"
        assert len(module.engine.graph) == 1
        assert get_recent_tracks()[0] == track_a.resolve()

        # Triggering "Clear Recent Tracks" empties both config and menu
        recent_menu.aboutToShow.emit()
        clear_action = recent_menu.actions()[-1]
        assert clear_action.text() == "Clear Recent Tracks"
        clear_action.trigger()

        assert get_recent_tracks() == []
        cleared_actions = recent_menu.actions()
        assert len(cleared_actions) == 1
        assert cleared_actions[0].text() == "No Recent Tracks"
        assert cleared_actions[0].isEnabled() is False
    finally:
        module.teardown()
        db_manager.close_all()


def test_open_recent_dirty_handling(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Verify dirty-state Cancel / Discard / Save prompts and missing-file warning toast."""
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module = _make_module(qtbot, event_bus, db_manager, tmp_path)

    try:
        assert isinstance(module.engine, TrackDesignerEngine)
        assert module.view is not None

        tracks_dir = isolated_runtime_root / "documents" / "tracks"
        tracks_dir.mkdir(parents=True, exist_ok=True)
        track_one = tracks_dir / "TrackOne.json"
        track_two = tracks_dir / "TrackTwo.json"

        # Save TrackOne (1 piece)
        module.engine.place_at_track_head("20509")
        assert module.view.save_document(track_one) is True

        # Save TrackTwo (2 pieces)
        module.engine.place_at_track_head("20509")
        assert module.view.save_document(track_two) is True

        # Make current canvas dirty (3 pieces on TrackTwo)
        module.engine.place_at_track_head("20509")
        assert module.is_dirty() is True
        assert len(module.engine.graph) == 3

        # 1. Cancel: layout must NOT change; TrackTwo stays open with 3 pieces
        with patch.object(
            QMessageBox,
            "question",
            return_value=QMessageBox.StandardButton.Cancel,
        ):
            assert module.open_recent_track(track_one) is False
        assert module.get_document_name() == "TrackTwo.json"
        assert len(module.engine.graph) == 3
        assert module.is_dirty() is True

        # 2. Discard: canvas reloads with TrackOne (1 piece) without overwriting TrackTwo
        with patch.object(
            QMessageBox,
            "question",
            return_value=QMessageBox.StandardButton.Discard,
        ):
            assert module.open_recent_track(track_one) is True
        assert module.get_document_name() == "TrackOne.json"
        assert len(module.engine.graph) == 1
        assert module.is_dirty() is False

        # 3. Save: modify TrackOne to 2 pieces, then open TrackTwo with Save -> saves TrackOne first
        module.engine.place_at_track_head("20509")
        assert module.is_dirty() is True
        assert len(module.engine.graph) == 2

        with patch.object(
            QMessageBox,
            "question",
            return_value=QMessageBox.StandardButton.Save,
        ):
            assert module.open_recent_track(track_two) is True
        assert module.get_document_name() == "TrackTwo.json"
        assert len(module.engine.graph) == 2
        assert module.is_dirty() is False

        # Verify TrackOne actually persisted its 2nd piece before switching
        assert module.open_recent_track(track_one) is True
        assert len(module.engine.graph) == 2

        # 4. Missing file: emits warning toast and prunes dead entry
        toasts: list[tuple[str, str, str]] = []
        event_bus.toast_requested.connect(
            lambda title, msg, level: toasts.append((title, msg, level))
        )
        missing_path = tracks_dir / "GhostCircuit.json"
        add_recent_track(missing_path)

        assert module.open_recent_track(missing_path) is False
        assert len(toasts) == 1
        assert toasts[0] == (
            "File Not Found",
            "Track file no longer exists: GhostCircuit.json",
            "warning",
        )
        assert missing_path.resolve() not in get_recent_tracks()
    finally:
        module.teardown()
        db_manager.close_all()


def test_file_operations_record_recent_tracks(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Save Track, Save Track As..., and Open Track... all synchronize recent tracks."""
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module = _make_module(qtbot, event_bus, db_manager, tmp_path)

    try:
        assert isinstance(module.engine, TrackDesignerEngine)
        assert module.view is not None

        tracks_dir = isolated_runtime_root / "documents" / "tracks"
        tracks_dir.mkdir(parents=True, exist_ok=True)
        saved_first = tracks_dir / "FirstSave.json"
        saved_as = tracks_dir / "SavedAsCopy.json"

        module.engine.place_at_track_head("20509")

        # Save Track (first time prompts dialog)
        with patch.object(
            QFileDialog,
            "getSaveFileName",
            return_value=(str(saved_first), "SlotForge Track (*.json)"),
        ):
            assert module.view.save_track_dialog() is True
        assert get_recent_tracks() == [saved_first.resolve()]

        # Save Track As...
        with patch.object(
            QFileDialog,
            "getSaveFileName",
            return_value=(str(saved_as), "SlotForge Track (*.json)"),
        ):
            assert module.view.save_track_as_dialog() is True
        assert get_recent_tracks() == [saved_as.resolve(), saved_first.resolve()]

        # Open Track... promotes FirstSave.json back to index 0
        with patch.object(
            QFileDialog,
            "getOpenFileName",
            return_value=(str(saved_first), "SlotForge Track (*.json)"),
        ):
            assert module.view.open_track_dialog() is True
        assert get_recent_tracks() == [saved_first.resolve(), saved_as.resolve()]
    finally:
        module.teardown()
        db_manager.close_all()
