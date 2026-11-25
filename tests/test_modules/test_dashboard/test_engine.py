"""Unit tests for modules.dashboard.engine.DashboardEngine."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from modules.dashboard.engine import DashboardEngine, _format_timestamp
from modules.race_manager.migrations import get_migrations
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService


def test_format_timestamp_handles_valid_and_invalid_values() -> None:
    """_format_timestamp returns formatted UTC string or empty string on invalid input."""
    assert _format_timestamp(None) == ""
    assert _format_timestamp(0.0) == "1970-01-01 00:00"
    assert _format_timestamp(float("inf")) == ""


def test_dashboard_engine_scans_recent_tracks_and_fallback_db(
    isolated_runtime_root: Path,
) -> None:
    """Engine scans track JSONs sorted by mtime and falls back cleanly when race DB is absent."""
    tracks_dir = isolated_runtime_root / "documents" / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)

    older = tracks_dir / "oval.json"
    older.write_text(json.dumps({"pieces": [{"id": "p1"}, {"id": "p2"}]}), encoding="utf-8")
    os.utime(older, (1_700_000_000, 1_700_000_000))

    newer = tracks_dir / "grand_prix.json"
    newer.write_text(
        json.dumps({"pieces": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}),
        encoding="utf-8",
    )
    os.utime(newer, (1_700_005_000, 1_700_005_000))

    # Malformed and non-dict JSON files are gracefully skipped
    (tracks_dir / "broken.json").write_text("{not-json", encoding="utf-8")
    (tracks_dir / "list_only.json").write_text("[1, 2, 3]", encoding="utf-8")
    (tracks_dir / "subdir.json").mkdir()

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)

    emitted: list[dict[str, Any]] = []
    engine.summary_updated.connect(emitted.append)

    engine.start()

    assert len(emitted) == 1
    summary = emitted[0]
    assert summary["tracks_count"] == 2
    assert [t["filename"] for t in summary["recent_tracks"]] == ["grand_prix.json", "oval.json"]
    assert summary["recent_tracks"][0]["piece_count"] == 3
    assert summary["recent_tracks"][1]["piece_count"] == 2

    # Race DB does not exist -> safe fallback and DB file was not created
    assert summary["race_stats"] == {
        "fastest_lap": None,
        "total_heats": 0,
        "total_laps": 0,
        "leaderboard": [],
    }
    assert not (isolated_runtime_root / "data" / "race_manager.db").exists()
    assert summary["hardware_status"]["mqtt_status"] == "disconnected"
    assert summary["hardware_status"]["broker_endpoint"] == "127.0.0.1:1883"
    assert summary["hardware_status"]["active_threads"] >= 1
    assert engine.last_summary["tracks_count"] == 2

    engine.teardown()


def test_dashboard_engine_queries_race_manager_db_and_reacts_to_events(
    isolated_runtime_root: Path,
) -> None:
    """Engine queries fastest lap, leaderboard, and heat totals from race_manager.db."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)

    # Seed isolated race_manager.db with schema and sample race data
    db_mgr.run_migrations("race_manager", get_migrations())
    conn = db_mgr.get_connection("race_manager")
    conn.execute(
        "INSERT INTO race_manager_drivers (driver_id, name, color, car_model, created_at) "
        "VALUES ('d1', 'Ayrton', '#38BDF8', 'GT', 1700000000.0),"
        "       ('d2', 'Alain', '#F59E0B', 'GT', 1700000000.0);"
    )
    conn.execute(
        "INSERT INTO race_manager_heats (heat_id, name, status, start_time, end_time) "
        "VALUES ('h1', 'Heat 1', 'finished', 1700000000.0, 1700000300.0),"
        "       ('h2', 'Heat 2', 'running', 1700000400.0, NULL);"
    )
    conn.execute(
        "INSERT INTO race_manager_laps "
        "(lap_id, heat_id, lane_id, driver_id, lap_number, lap_time_ms, is_best, timestamp) "
        "VALUES ('l1', 'h1', 1, 'd1', 1, 4120, 1, 1700000100.0),"
        "       ('l2', 'h1', 1, 'd1', 2, 4350, 0, 1700000105.0),"
        "       ('l3', 'h1', 2, 'd2', 1, 4280, 1, 1700000102.0);"
    )

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)

    updates: list[dict[str, Any]] = []
    engine.summary_updated.connect(updates.append)

    summary = engine.refresh_summary()
    race_stats = summary["race_stats"]
    assert race_stats["total_heats"] == 1
    assert race_stats["total_laps"] == 3
    assert race_stats["fastest_lap"]["driver"] == "Ayrton"
    assert race_stats["fastest_lap"]["lap_time_ms"] == 4120
    assert len(race_stats["leaderboard"]) == 2
    assert race_stats["leaderboard"][0]["driver"] == "Ayrton"
    assert race_stats["leaderboard"][0]["lap_count"] == 2
    assert race_stats["leaderboard"][1]["driver"] == "Alain"

    # Reacts to MQTT status changes and EventBus status badges
    mqtt_svc._set_status("connected")
    assert updates[-1]["hardware_status"]["connected"] is True

    bus.status_badge_updated.emit("race_lap", "Lap 3")
    assert engine.status_badges == {"race_lap": "Lap 3"}
    assert updates[-1]["hardware_status"]["status_badges"]["race_lap"] == "Lap 3"

    engine.teardown()


def test_dashboard_engine_handles_corrupt_race_db_and_missing_tracks_dir(
    isolated_runtime_root: Path,
) -> None:
    """Engine returns safe empty stats if race_manager.db lacks expected tables."""
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)

    # Create an empty race_manager.db without any tables
    db_mgr.get_connection("race_manager")
    custom_missing = isolated_runtime_root / "does_not_exist"

    engine = DashboardEngine(
        mqtt_service=mqtt_svc,
        db_manager=db_mgr,
        tracks_dir=custom_missing,
    )
    engine.initialize(db_conn=None, event_bus=bus)
    summary = engine.refresh_summary()

    assert summary["tracks_count"] == 0
    assert summary["recent_tracks"] == []
    assert summary["race_stats"]["total_laps"] == 0
    assert summary["race_stats"]["fastest_lap"] is None
    engine.teardown()
