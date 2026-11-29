"""Tests for TrackDesignerSummaryCard saved track count synchronization."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.track_designer.module import TrackDesignerModule, TrackDesignerSummaryCard
from slotforge.core import paths
from slotforge.modules.base import ModuleMetadata
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def test_dashboard_summary_card_counts_saved_tracks_and_reacts_to_events(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """TrackDesignerSummaryCard reflects persisted JSON track files and updates reactively."""
    del isolated_runtime_root
    event_bus = EventBus()
    tracks_dir = paths.get_tracks_dir()

    # 0 saved tracks initially (non-json files must be ignored)
    (tracks_dir / "notes.txt").write_text("ignore me", encoding="utf-8")
    card = TrackDesignerSummaryCard(event_bus=event_bus)
    qtbot.addWidget(card)
    assert card.count_label.text() == "0 saved tracks"
    assert card.subtitle_label.text() == "2D CAD slot car circuit layout planner"

    # 1 saved track -> singular label on track_saved signal
    track_1 = tracks_dir / "monza.json"
    track_1.write_text('{"pieces": []}\n', encoding="utf-8")
    event_bus.track_saved.emit(str(track_1))
    assert card.count_label.text() == "1 saved track"

    # 3 saved tracks -> plural label on document_state_changed signal
    (tracks_dir / "silverstone.json").write_text('{"pieces": []}\n', encoding="utf-8")
    (tracks_dir / "spa.json").write_text('{"pieces": []}\n', encoding="utf-8")
    event_bus.document_state_changed.emit()
    assert card.count_label.text() == "3 saved tracks"

    # Deleting tracks and refreshing drops the count accurately
    track_1.unlink()
    assert card.refresh_count() == 2
    assert card.count_label.text() == "2 saved tracks"


def test_module_get_dashboard_widget_reports_persisted_track_count(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """TrackDesignerModule.get_dashboard_widget() scans paths.get_tracks_dir()."""
    del isolated_runtime_root
    tracks_dir = paths.get_tracks_dir()
    (tracks_dir / "oval.json").write_text('{"pieces": []}\n', encoding="utf-8")

    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    module = TrackDesignerModule(meta)
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module.initialize(event_bus, db_manager)
    assert module.view is not None
    qtbot.addWidget(module.view)

    try:
        card = module.get_dashboard_widget()
        assert isinstance(card, TrackDesignerSummaryCard)
        qtbot.addWidget(card)
        assert card.count_label.text() == "1 saved track"
    finally:
        module.teardown()
        db_manager.close_all()
