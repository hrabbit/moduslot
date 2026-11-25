"""Unit tests for Race Manager domain models and state transitions."""

from __future__ import annotations

import pytest

from modules.race_manager.models import (
    Driver,
    HeatConfig,
    HeatState,
    LaneStatus,
    LapRecord,
)


def test_heat_state_transitions() -> None:
    assert HeatState.PENDING.can_transition_to(HeatState.STAGING) is True
    assert HeatState.PENDING.can_transition_to(HeatState.RUNNING) is True
    assert HeatState.PENDING.can_transition_to(HeatState.PAUSED) is False

    assert HeatState.STAGING.can_transition_to(HeatState.RUNNING) is True
    assert HeatState.RUNNING.can_transition_to(HeatState.PAUSED) is True
    assert HeatState.RUNNING.can_transition_to(HeatState.FINISHED) is True
    assert HeatState.RUNNING.can_transition_to(HeatState.PENDING) is False

    assert HeatState.PAUSED.can_transition_to(HeatState.RUNNING) is True
    assert HeatState.PAUSED.can_transition_to(HeatState.FINISHED) is True
    assert HeatState.FINISHED.can_transition_to(HeatState.PENDING) is True
    assert HeatState.FINISHED.can_transition_to(HeatState.RUNNING) is False


def test_driver_serialization_and_validation() -> None:
    driver = Driver(driver_id="drv_1", name="Alex", color="#38BDF8", car_model="Porsche 911 GT3")
    raw = driver.to_dict()
    restored = Driver.from_dict(raw)
    assert restored == driver

    with pytest.raises(ValueError, match="driver_id"):
        Driver(driver_id="   ", name="Alex")
    with pytest.raises(ValueError, match="name"):
        Driver(driver_id="drv_1", name="")


def test_heat_config_defaults_serialization_and_validation() -> None:
    default_cfg = HeatConfig(heat_id="h1", name="Practice")
    assert default_cfg.lane_count == 2
    assert default_cfg.target_laps is None
    assert default_cfg.time_limit_seconds is None
    assert default_cfg.debounce_ms == 500

    custom = HeatConfig(
        heat_id="h2",
        name="Finals",
        lane_count=4,
        target_laps=25,
        time_limit_seconds=300.0,
        debounce_ms=350,
    )
    assert HeatConfig.from_dict(custom.to_dict()) == custom

    with pytest.raises(ValueError, match="heat_id"):
        HeatConfig(heat_id="", name="Bad")
    with pytest.raises(ValueError, match="name"):
        HeatConfig(heat_id="h1", name="   ")
    with pytest.raises(ValueError, match="lane_count"):
        HeatConfig(heat_id="h1", name="Bad", lane_count=0)
    with pytest.raises(ValueError, match="target_laps"):
        HeatConfig(heat_id="h1", name="Bad", target_laps=0)
    with pytest.raises(ValueError, match="time_limit_seconds"):
        HeatConfig(heat_id="h1", name="Bad", time_limit_seconds=0.0)
    with pytest.raises(ValueError, match="debounce_ms"):
        HeatConfig(heat_id="h1", name="Bad", debounce_ms=-1)


def test_lap_record_and_lane_status_serialization() -> None:
    lap = LapRecord(
        lap_id="lap_01",
        heat_id="h1",
        lane_id=1,
        driver_id="drv_1",
        lap_number=3,
        lap_time_ms=8421,
        timestamp=1700000000.5,
        is_personal_best=True,
    )
    assert LapRecord.from_dict(lap.to_dict()) == lap

    driver = Driver(driver_id="drv_1", name="Alex", color="#38BDF8", car_model="GT")
    status = LaneStatus(
        lane_id=1,
        driver=driver,
        current_lap=3,
        last_lap_time_ms=8421,
        best_lap_time_ms=8100,
        total_elapsed_ms=25100,
        last_sensor_ping=1700000000.5,
        signal_strength=-45,
    )
    serialized = status.to_dict()
    assert serialized["lane_id"] == 1
    assert serialized["driver"]["name"] == "Alex"
    assert serialized["best_lap_time_ms"] == 8100
    assert serialized["signal_strength"] == -45
