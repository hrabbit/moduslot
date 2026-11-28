"""Tests for real-time Space underlay synchronization via EventBus and QFileSystemWatcher."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.spaces.engine import SpacesEngine
from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument
from modules.spaces.view import SpacesView
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.core.config import ConfigManager
from slotforge.services.event_bus import EventBus


def _write_rect_space(
    path: Path,
    name: str,
    half_w: float,
    half_h: float,
) -> None:
    """Write a closed rectangular Space JSON file centered at ``(0, 0)``."""
    payload = {
        "schema_version": 1,
        "name": name,
        "metadata": {"units": "mm"},
        "handles": [
            {
                "id": "h1",
                "position": {"x": -half_w, "y": -half_h},
                "connected_segment_ids": ["s1", "s4"],
            },
            {
                "id": "h2",
                "position": {"x": half_w, "y": -half_h},
                "connected_segment_ids": ["s1", "s2"],
            },
            {
                "id": "h3",
                "position": {"x": half_w, "y": half_h},
                "connected_segment_ids": ["s2", "s3"],
            },
            {
                "id": "h4",
                "position": {"x": -half_w, "y": half_h},
                "connected_segment_ids": ["s3", "s4"],
            },
        ],
        "segments": [
            {
                "id": "s1",
                "handle_a_id": "h1",
                "handle_b_id": "h2",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s2",
                "handle_a_id": "h2",
                "handle_b_id": "h3",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s3",
                "handle_a_id": "h3",
                "handle_b_id": "h4",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s4",
                "handle_a_id": "h4",
                "handle_b_id": "h1",
                "is_curve": False,
                "bow_offset": 0.0,
            },
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _make_track_view(tmp_path: Path, event_bus: EventBus) -> TrackDesignerView:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    return TrackDesignerView(engine=td_engine, event_bus=event_bus)


def test_space_saved_event_reloads_matching_underlay_and_updates_collisions(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Emitting EventBus.space_saved for the active underlay reloads geometry & collisions."""
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    space_path = tmp_path / "spaces" / "arena.json"
    _write_rect_space(space_path, "Large Arena", half_w=600.0, half_h=600.0)

    view = _make_track_view(tmp_path, bus)
    qtbot.addWidget(view)

    # Place a 345mm straight at origin -> fits inside 600x600 without collision
    piece = view._td_engine.place_at_track_head("20509")
    assert piece is not None
    assert view.space_selector.select_space_path(space_path, emit=True) is True
    assert view.active_underlay_path == space_path.resolve()
    assert piece.instance_id not in view.canvas.overhanging_piece_ids

    # Shrink the space on disk so the 345mm piece overhangs, then emit space_saved
    _write_rect_space(space_path, "Compact Arena", half_w=200.0, half_h=200.0)
    bus.space_saved.emit(os.path.abspath(str(space_path)))

    assert view.canvas.space_underlay is not None
    assert view.canvas.space_underlay.name == "Compact Arena"
    assert piece.instance_id in view.canvas.overhanging_piece_ids
    assert toasts[-1] == ("Space Updated", "Space underlay 'Compact Arena' reloaded.", "info")


def test_space_saved_event_ignores_unrelated_file(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emitting EventBus.space_saved for an unrelated space does not trigger a reload."""
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    active_space = tmp_path / "spaces" / "active.json"
    other_space = tmp_path / "spaces" / "other.json"
    _write_rect_space(active_space, "Active Room", half_w=500.0, half_h=500.0)
    _write_rect_space(other_space, "Other Room", half_w=500.0, half_h=500.0)

    view = _make_track_view(tmp_path, bus)
    qtbot.addWidget(view)
    assert view.space_selector.select_space_path(active_space, emit=True) is True

    reload_calls = 0
    orig_reload = view.reload_active_underlay

    def _spy_reload() -> bool:
        nonlocal reload_calls
        reload_calls += 1
        return orig_reload()

    monkeypatch.setattr(view, "reload_active_underlay", _spy_reload)
    bus.space_saved.emit(os.path.abspath(str(other_space)))

    assert reload_calls == 0
    assert toasts == []


def test_file_system_watcher_reloads_on_external_modification_and_clears_on_none(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Modifying a watched space file on disk triggers QFileSystemWatcher reload & collision."""
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    space_path = tmp_path / "spaces" / "watched.json"
    _write_rect_space(space_path, "Watched Room", half_w=600.0, half_h=600.0)

    view = _make_track_view(tmp_path, bus)
    qtbot.addWidget(view)

    piece = view._td_engine.place_at_track_head("20509")
    assert piece is not None
    assert view.space_selector.select_space_path(space_path, emit=True) is True
    assert str(space_path.resolve()) in view._space_file_watcher.files()
    assert piece.instance_id not in view.canvas.overhanging_piece_ids

    # Modify the watched file directly on disk (external edit)
    with qtbot.waitSignal(view._space_file_watcher.fileChanged, timeout=2000):
        _write_rect_space(space_path, "Shrunk Room", half_w=180.0, half_h=180.0)

    qtbot.waitUntil(
        lambda: (
            view.canvas.space_underlay is not None
            and view.canvas.space_underlay.name == "Shrunk Room"
        ),
        timeout=2000,
    )
    assert piece.instance_id in view.canvas.overhanging_piece_ids
    assert toasts[-1] == ("Space Updated", "Space underlay 'Shrunk Room' reloaded.", "info")

    # Selecting "None (No Underlay)" removes all watched paths
    assert view.space_selector.select_space_path(None, emit=True) is True
    assert view.active_underlay_path is None
    assert view._space_file_watcher.files() == []


def test_module_switch_freshness_check_reloads_stale_underlay(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Switching back to Track Designer reloads an underlay whose mtime advanced while inactive."""
    bus = EventBus()
    space_path = tmp_path / "spaces" / "freshness.json"
    _write_rect_space(space_path, "Before Edit", half_w=600.0, half_h=600.0)

    view = _make_track_view(tmp_path, bus)
    qtbot.addWidget(view)
    assert view.space_selector.select_space_path(space_path, emit=True) is True

    # Simulate an edit whose watcher notification was missed while inactive
    view._space_file_watcher.blockSignals(True)
    _write_rect_space(space_path, "After Edit", half_w=220.0, half_h=220.0)
    future_mtime = (view._underlay_loaded_mtime or 0.0) + 10.0
    os.utime(space_path, (future_mtime, future_mtime))
    view._space_file_watcher.blockSignals(False)

    # Emitting active_module_changed("track_designer") triggers freshness reload
    bus.active_module_changed.emit("track_designer")
    assert view.canvas.space_underlay is not None
    assert view.canvas.space_underlay.name == "After Edit"


def test_spaces_view_save_document_emits_space_saved_and_syncs_track_designer(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Saving a space in SpacesView emits EventBus.space_saved and updates TrackDesignerView."""
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    cfg = ConfigManager(config_path=tmp_path / "config.json")
    spaces_engine = SpacesEngine(config_manager=cfg)
    spaces_view = SpacesView(engine=spaces_engine, event_bus=bus)
    qtbot.addWidget(spaces_view)

    space_path = tmp_path / "spaces" / "live_room.json"
    _write_rect_space(space_path, "Live Room", half_w=600.0, half_h=600.0)
    assert spaces_view.load_document(space_path) is True

    track_view = _make_track_view(tmp_path, bus)
    qtbot.addWidget(track_view)
    piece = track_view._td_engine.place_at_track_head("20509")
    assert piece is not None
    assert track_view.space_selector.select_space_path(space_path, emit=True) is True
    assert piece.instance_id not in track_view.canvas.overhanging_piece_ids

    # Shrink the space in SpacesView and save it
    shrunk_doc = SpaceDocument(name="Live Room Shrunk")
    h1 = shrunk_doc.add_handle(Point2D(-150.0, -150.0))
    h2 = shrunk_doc.add_handle(Point2D(150.0, -150.0))
    h3 = shrunk_doc.add_handle(Point2D(150.0, 150.0))
    h4 = shrunk_doc.add_handle(Point2D(-150.0, 150.0))
    shrunk_doc.add_segment(h1.id, h2.id)
    shrunk_doc.add_segment(h2.id, h3.id)
    shrunk_doc.add_segment(h3.id, h4.id)
    shrunk_doc.add_segment(h4.id, h1.id)
    spaces_view.document = shrunk_doc

    with qtbot.waitSignal(bus.space_saved, timeout=1000) as sig:
        assert spaces_view.save_document(space_path) is True
    assert sig.args == [os.path.abspath(str(space_path))]

    assert track_view.canvas.space_underlay is not None
    assert track_view.canvas.space_underlay.name == "Live Room Shrunk"
    assert piece.instance_id in track_view.canvas.overhanging_piece_ids
    assert ("Space Updated", "Space underlay 'Live Room Shrunk' reloaded.", "info") in toasts
