"""Unit and integration tests for RaceManagerEngine."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from modules.race_manager.engine import RACE_LAP_BADGE_ID, RaceManagerEngine
from modules.race_manager.migrations import get_migrations
from modules.race_manager.models import Driver, HeatConfig, HeatState
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttMessage, MqttService


class _FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_mqtt_msg(topic: str, payload: str = "") -> MqttMessage:
    return MqttMessage(
        timestamp=datetime.now(UTC),
        direction="incoming",
        topic=topic,
        payload=payload,
    )


def test_engine_debounce_lap_timing_db_persistence_and_heat_completion(
    isolated_runtime_root: Path,
) -> None:
    del isolated_runtime_root
    clock = _FakeClock(100.0)
    wall = _FakeClock(1700000000.0)
    event_bus = EventBus()
    mqtt_service = MqttService(event_bus=event_bus)
    db_manager = DatabaseManager()

    recorded_laps: list[dict] = []
    states: list[str] = []
    badges: list[tuple[str, str]] = []
    toasts: list[tuple[str, str, str]] = []
    telemetry_events: list[dict] = []

    try:
        db_manager.run_migrations("race_manager", get_migrations())
        conn = db_manager.get_connection("race_manager")

        engine = RaceManagerEngine(mqtt_service=mqtt_service, clock=clock, wall_clock=wall)
        engine.initialize(db_conn=conn, event_bus=event_bus)
        engine.lap_recorded.connect(recorded_laps.append)
        engine.heat_state_changed.connect(states.append)
        engine.sensor_telemetry_updated.connect(telemetry_events.append)
        event_bus.status_badge_updated.connect(lambda bid, txt: badges.append((bid, txt)))
        event_bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

        # Starting before configuring emits error_occurred
        errors: list[str] = []
        engine.error_occurred.connect(errors.append)
        engine.start_heat()
        assert len(errors) == 1

        engine.start()
        config = HeatConfig(
            heat_id="heat_test_1",
            name="Qualifier 1",
            lane_count=2,
            target_laps=2,
            debounce_ms=500,
        )
        drivers = {
            1: Driver(driver_id="drv_1", name="Alice", color="#38BDF8", car_model="GT3"),
            2: Driver(driver_id="drv_2", name="Bob", color="#F59E0B", car_model="LMP"),
        }
        engine.configure_heat(config, drivers)
        assert engine.heat_state == HeatState.PENDING
        assert engine.heat_config == config

        # Trigger while PENDING is ignored for laps, but updates sensor telemetry
        mqtt_service.message_received.emit(
            _make_mqtt_msg("slotforge/hardware/lane/1/trigger", json.dumps({"signal_strength": 91}))
        )
        assert len(recorded_laps) == 0
        assert len(telemetry_events) == 1
        assert telemetry_events[0]["signal_strength"] == 91

        # Start heat at t=100.0
        engine.start_heat()
        assert engine.heat_state == HeatState.RUNNING

        # Lane 1 completes Lap 1 at t=108.421 -> 8421 ms
        clock.advance(8.421)
        wall.advance(8.421)
        mqtt_service.message_received.emit(
            _make_mqtt_msg("slotforge/hardware/lane/1/trigger", json.dumps({"rssi": -40}))
        )
        assert len(recorded_laps) == 1
        assert recorded_laps[0]["lap_number"] == 1
        assert recorded_laps[0]["lap_time_ms"] == 8421
        assert recorded_laps[0]["is_best"] is True
        assert engine.overall_best_ms == 8421

        # Optical bounce 200ms later (< 500ms debounce) must be silently discarded
        clock.advance(0.200)
        wall.advance(0.200)
        mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/hardware/lane/1/trigger", ""))
        assert len(recorded_laps) == 1

        # Lane 2 completes Lap 1 at t=109.100 -> 9100 ms (manual trigger)
        clock.advance(0.479)
        wall.advance(0.479)
        assert engine.manual_trigger_lap(2) is True
        assert len(recorded_laps) == 2
        assert recorded_laps[1]["lane_id"] == 2
        assert recorded_laps[1]["lap_time_ms"] == 9100
        assert recorded_laps[1]["is_overall_best"] is False

        # Pause for 5.0 seconds, then resume -> paused time excluded from lap clock
        engine.pause_heat()
        assert engine.heat_state == HeatState.PAUSED
        assert engine.manual_trigger_lap(1) is False
        clock.advance(5.0)
        wall.advance(5.0)
        engine.resume_heat()
        assert engine.heat_state == HeatState.RUNNING

        # Lane 1 completes Lap 2 in 7.900s -> 7900 ms (new fastest lap + finishes heat)
        # Note: Lane 1 last_lap_ref was 108.421 + 5.0 pause = 113.421. Current clock is 114.100.
        # Advance 7.221s -> clock = 121.321 -> 121.321 - 113.421 = 7.900s = 7900 ms
        clock.advance(7.221)
        wall.advance(7.221)
        mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/hardware/lane/1/trigger", "1"))
        assert len(recorded_laps) == 3
        assert recorded_laps[2]["lap_number"] == 2
        assert recorded_laps[2]["lap_time_ms"] == 7900
        assert recorded_laps[2]["is_best"] is True
        assert engine.overall_best_ms == 7900
        assert engine.heat_state == HeatState.FINISHED

        # Verify SQLite persistence
        persisted_laps = engine.get_heat_laps()
        assert len(persisted_laps) == 3
        assert [lap.lap_time_ms for lap in persisted_laps] == [8421, 9100, 7900]

        heat_row = conn.execute(
            "SELECT status, start_time, end_time FROM race_manager_heats WHERE heat_id = ?;",
            ("heat_test_1",),
        ).fetchone()
        assert heat_row is not None
        assert heat_row["status"] == "finished"
        assert heat_row["start_time"] is not None
        assert heat_row["end_time"] is not None

        # Verify EventBus status badges & toasts
        assert any(bid == RACE_LAP_BADGE_ID and "Lap 2/2" in txt for bid, txt in badges)
        assert any(title == "New Fastest Lap" for title, _, _ in toasts)
        assert any(title == "Heat Finished" and "Alice" in body for title, body, _ in toasts)

        # Verify standings order
        standings = engine.get_standings()
        assert standings[0]["lane_id"] == 1
        assert standings[0]["position"] == 1
        assert standings[1]["lane_id"] == 2
        assert standings[1]["lap_gap"] == 1

        engine.stop()
        engine.teardown()
    finally:
        db_manager.close_all()


def test_engine_mqtt_edge_cases_reset_and_stop() -> None:
    clock = _FakeClock(50.0)
    mqtt_service = MqttService(event_bus=EventBus())
    engine = RaceManagerEngine(mqtt_service=mqtt_service, clock=clock)
    engine.start()

    # Unrelated or invalid topics are safely ignored
    mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/other/topic", "{}"))
    mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/hardware/lane/abc/trigger", "{}"))
    mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/hardware/lane/0/trigger", "{}"))
    mqtt_service.message_received.emit(_make_mqtt_msg("slotforge/hardware/lane/1/ping", "not-json"))
    assert engine.get_heat_laps() == []

    # Configure with default fallback drivers (passing empty dict)
    engine.configure_heat(HeatConfig(heat_id="h_mem", name="InMem", lane_count=2), {})
    assert len(engine.lane_statuses) == 2

    # Ping telemetry on valid lane
    pings: list[dict] = []
    engine.sensor_telemetry_updated.connect(pings.append)
    mqtt_service.message_received.emit(
        _make_mqtt_msg("slotforge/hardware/lane/1/ping", json.dumps({"signal_strength": 85}))
    )
    assert len(pings) == 1
    assert pings[0]["lane_id"] == 1
    assert pings[0]["signal_strength"] == 85

    # Start, record in-memory lap (no DB), stop, and reset
    engine.start_heat()
    clock.advance(4.0)
    assert engine.manual_trigger_lap(1) is True
    assert engine.manual_trigger_lap(99) is False
    assert len(engine.get_heat_laps()) == 1

    engine.stop_heat()
    assert engine.heat_state == HeatState.FINISHED
    # Calling stop_heat again is a no-op
    engine.stop_heat()

    old_heat_id = engine.heat_config.heat_id if engine.heat_config else ""
    engine.reset_heat()
    assert engine.heat_state == HeatState.PENDING
    assert engine.heat_config is not None
    assert engine.heat_config.heat_id != old_heat_id
    assert engine.get_heat_laps() == []

    engine.stop()
