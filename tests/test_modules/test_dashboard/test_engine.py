"""Unit tests for modules.dashboard.engine.DashboardEngine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.dashboard.engine import DashboardEngine
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService


def test_dashboard_engine_collects_hardware_status_and_emits_summary(
    isolated_runtime_root: Path,
) -> None:
    """Engine collects MQTT and thread telemetry without touching removed module stores."""
    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    engine = DashboardEngine(mqtt_service=mqtt_svc)
    engine.initialize(db_conn=None, event_bus=bus)

    emitted: list[dict[str, Any]] = []
    engine.summary_updated.connect(emitted.append)

    engine.start()

    assert len(emitted) == 1
    summary = emitted[0]
    assert "tracks_count" not in summary
    assert "race_stats" not in summary
    assert summary["hardware_status"]["mqtt_status"] == "disconnected"
    assert summary["hardware_status"]["broker_endpoint"] == "127.0.0.1:1883"
    assert summary["hardware_status"]["connected"] is False
    assert summary["hardware_status"]["active_threads"] >= 1
    assert summary["refreshed_at"].endswith("UTC")
    assert engine.last_summary == summary
    assert not (isolated_runtime_root / "data" / "race_manager.db").exists()

    engine.teardown()


def test_dashboard_engine_reacts_to_mqtt_and_status_badges(
    isolated_runtime_root: Path,
) -> None:
    """Engine refreshes summary on MQTT status changes and EventBus badge updates."""
    del isolated_runtime_root
    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    engine = DashboardEngine(mqtt_service=mqtt_svc)
    engine.initialize(db_conn=None, event_bus=bus)

    updates: list[dict[str, Any]] = []
    engine.summary_updated.connect(updates.append)

    mqtt_svc._set_status("connected")
    assert updates[-1]["hardware_status"]["connected"] is True
    assert updates[-1]["hardware_status"]["mqtt_status"] == "connected"

    bus.status_badge_updated.emit("catalog", "42 parts")
    assert engine.status_badges == {"catalog": "42 parts"}
    assert updates[-1]["hardware_status"]["status_badges"]["catalog"] == "42 parts"

    count_before = len(updates)
    engine.teardown()
    mqtt_svc._set_status("disconnected")
    bus.status_badge_updated.emit("catalog", "0 parts")
    assert len(updates) == count_before
