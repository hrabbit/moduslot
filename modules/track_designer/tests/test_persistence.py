"""Tests for Track Designer persistence default directory and track save/load dialogs."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QFileDialog
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.core import paths
from slotforge.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_save_and_open_dialogs_default_to_tracks_dir(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Save and Open file dialogs default to paths.get_tracks_dir()."""
    event_bus = EventBus()
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine, event_bus=event_bus)
    qtbot.addWidget(view)

    expected_tracks_dir = isolated_runtime_root / "documents" / "tracks"
    saved_file = expected_tracks_dir / "club_circuit.json"

    saved_events: list[str] = []
    event_bus.track_saved.connect(saved_events.append)

    engine.place_at_track_head("20509")

    with patch.object(
        QFileDialog,
        "getSaveFileName",
        return_value=(str(saved_file), "SlotForge Track (*.json)"),
    ) as mock_save:
        assert view.save_track_dialog() is True
        mock_save.assert_called_once()
        initial_dir_arg = mock_save.call_args.args[2]
        assert Path(initial_dir_arg).parent == expected_tracks_dir

    assert saved_file.is_file()
    assert saved_events == [str(saved_file.resolve())]
    assert engine.get_tracks_dir() == expected_tracks_dir
    assert engine.list_saved_tracks() == [saved_file]

    with patch.object(
        QFileDialog,
        "getOpenFileName",
        return_value=(str(saved_file), "SlotForge Track (*.json)"),
    ) as mock_open:
        assert view.open_track_dialog() is True
        mock_open.assert_called_once()
        open_dir_arg = mock_open.call_args.args[2]
        assert Path(open_dir_arg) == expected_tracks_dir

    assert paths.get_tracks_dir() == expected_tracks_dir
    assert len(engine.graph) == 1
