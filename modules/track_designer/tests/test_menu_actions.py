"""Tests for Track Designer File menu actions including Open Tracks Folder."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from pytestqt.qtbot import QtBot

from modules.track_designer.module import TrackDesignerModule
from slotforge.core import paths
from slotforge.modules.base import ModuleMetadata
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _make_module(
    qtbot: QtBot,
    event_bus: EventBus,
    db_manager: DatabaseManager,
) -> TrackDesignerModule:
    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    module = TrackDesignerModule(meta)
    module.initialize(event_bus, db_manager)
    assert module.view is not None
    qtbot.addWidget(module.view)
    return module


def test_open_tracks_folder_action_success_and_failure_paths(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Open Tracks Folder is exposed in File menu and opens paths.get_tracks_dir()."""
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module = _make_module(qtbot, event_bus, db_manager)

    try:
        menu_actions = module.get_menu_actions()
        file_actions = menu_actions["File"]
        open_folder_action = next(
            (a for a in file_actions if not a.isSeparator() and a.text() == "Open Tracks Folder"),
            None,
        )
        assert open_folder_action is not None
        assert "tracks document directory" in open_folder_action.toolTip()

        # Calling get_menu_actions() again reuses the existing valid QAction
        menu_actions_again = module.get_menu_actions()
        assert menu_actions_again["File"][-1] is open_folder_action

        toasts: list[tuple[str, str, str]] = []
        event_bus.toast_requested.connect(
            lambda title, message, level: toasts.append((title, message, level))
        )

        expected_dir = isolated_runtime_root / "documents" / "tracks"
        expected_url = QUrl.fromLocalFile(str(expected_dir.resolve()))

        # Success path
        with patch.object(QDesktopServices, "openUrl", return_value=True) as mock_open_url:
            open_folder_action.trigger()
            mock_open_url.assert_called_once_with(expected_url)

        assert paths.get_tracks_dir() == expected_dir
        assert expected_dir.is_dir()
        assert len(toasts) == 1
        assert toasts[0][0] == "Track Designer"
        assert str(expected_dir) in toasts[0][1]
        assert toasts[0][2] == "info"

        # Failure path
        toasts.clear()
        with patch.object(QDesktopServices, "openUrl", return_value=False) as mock_open_url:
            open_folder_action.trigger()
            mock_open_url.assert_called_once_with(expected_url)

        assert len(toasts) == 1
        assert toasts[0] == (
            "File System Error",
            f"Failed to open folder: {expected_dir}",
            "error",
        )
    finally:
        module.teardown()
        db_manager.close_all()
