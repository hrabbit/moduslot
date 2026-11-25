"""Domain data models for the Race Manager & Telemetry module."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class HeatState(Enum):
    """Lifecycle states of a timed slot car race heat."""

    PENDING = "pending"
    STAGING = "staging"
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"

    def can_transition_to(self, target: HeatState) -> bool:
        """Return True if transitioning from this state to ``target`` is valid."""
        return target in _VALID_STATE_TRANSITIONS[self]


_VALID_STATE_TRANSITIONS: dict[HeatState, frozenset[HeatState]] = {
    HeatState.PENDING: frozenset({HeatState.STAGING, HeatState.RUNNING, HeatState.FINISHED}),
    HeatState.STAGING: frozenset({HeatState.RUNNING, HeatState.PENDING, HeatState.FINISHED}),
    HeatState.RUNNING: frozenset({HeatState.PAUSED, HeatState.FINISHED}),
    HeatState.PAUSED: frozenset({HeatState.RUNNING, HeatState.FINISHED}),
    HeatState.FINISHED: frozenset({HeatState.PENDING, HeatState.STAGING}),
}


@dataclass(slots=True)
class Driver:
    """Participant assigned to a slot car lane."""

    driver_id: str
    name: str
    color: str = "#38BDF8"
    car_model: str = ""

    def __post_init__(self) -> None:
        if not self.driver_id.strip():
            msg = "Driver.driver_id must be a non-empty string."
            raise ValueError(msg)
        if not self.name.strip():
            msg = "Driver.name must be a non-empty string."
            raise ValueError(msg)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this driver to a JSON-compatible dictionary."""
        return {
            "driver_id": self.driver_id,
            "name": self.name,
            "color": self.color,
            "car_model": self.car_model,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Driver:
        """Deserialize a ``Driver`` from a dictionary."""
        return cls(
            driver_id=str(data["driver_id"]),
            name=str(data["name"]),
            color=str(data.get("color", "#38BDF8")),
            car_model=str(data.get("car_model", "")),
        )


@dataclass(slots=True)
class HeatConfig:
    """Configuration parameters for a race heat."""

    heat_id: str
    name: str
    lane_count: int = 2
    target_laps: int | None = None
    time_limit_seconds: float | None = None
    debounce_ms: int = 500

    def __post_init__(self) -> None:
        if not self.heat_id.strip():
            msg = "HeatConfig.heat_id must be a non-empty string."
            raise ValueError(msg)
        if not self.name.strip():
            msg = "HeatConfig.name must be a non-empty string."
            raise ValueError(msg)
        if self.lane_count < 1:
            msg = "HeatConfig.lane_count must be at least 1."
            raise ValueError(msg)
        if self.target_laps is not None and self.target_laps < 1:
            msg = "HeatConfig.target_laps must be at least 1 when set."
            raise ValueError(msg)
        if self.time_limit_seconds is not None and self.time_limit_seconds <= 0.0:
            msg = "HeatConfig.time_limit_seconds must be positive when set."
            raise ValueError(msg)
        if self.debounce_ms < 0:
            msg = "HeatConfig.debounce_ms must be non-negative."
            raise ValueError(msg)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this heat configuration to a JSON-compatible dictionary."""
        return {
            "heat_id": self.heat_id,
            "name": self.name,
            "lane_count": self.lane_count,
            "target_laps": self.target_laps,
            "time_limit_seconds": self.time_limit_seconds,
            "debounce_ms": self.debounce_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HeatConfig:
        """Deserialize a ``HeatConfig`` from a dictionary."""
        raw_target = data.get("target_laps")
        raw_limit = data.get("time_limit_seconds")
        return cls(
            heat_id=str(data["heat_id"]),
            name=str(data["name"]),
            lane_count=int(data.get("lane_count", 2)),
            target_laps=int(raw_target) if raw_target is not None else None,
            time_limit_seconds=float(raw_limit) if raw_limit is not None else None,
            debounce_ms=int(data.get("debounce_ms", 500)),
        )


@dataclass(slots=True)
class LapRecord:
    """Single completed lap timing record persisted to SQLite."""

    lap_id: str
    heat_id: str
    lane_id: int
    driver_id: str
    lap_number: int
    lap_time_ms: int
    timestamp: float
    is_personal_best: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize this lap record to a JSON-compatible dictionary."""
        return {
            "lap_id": self.lap_id,
            "heat_id": self.heat_id,
            "lane_id": self.lane_id,
            "driver_id": self.driver_id,
            "lap_number": self.lap_number,
            "lap_time_ms": self.lap_time_ms,
            "timestamp": self.timestamp,
            "is_personal_best": self.is_personal_best,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LapRecord:
        """Deserialize a ``LapRecord`` from a dictionary."""
        return cls(
            lap_id=str(data["lap_id"]),
            heat_id=str(data["heat_id"]),
            lane_id=int(data["lane_id"]),
            driver_id=str(data["driver_id"]),
            lap_number=int(data["lap_number"]),
            lap_time_ms=int(data["lap_time_ms"]),
            timestamp=float(data["timestamp"]),
            is_personal_best=bool(data.get("is_personal_best", False)),
        )


@dataclass(slots=True)
class LaneStatus:
    """Live timing and sensor telemetry status for an individual lane."""

    lane_id: int
    driver: Driver
    current_lap: int = 0
    last_lap_time_ms: int | None = None
    best_lap_time_ms: int | None = None
    total_elapsed_ms: int = 0
    last_sensor_ping: float | None = None
    signal_strength: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this lane status to a JSON-compatible dictionary."""
        return {
            "lane_id": self.lane_id,
            "driver": self.driver.to_dict(),
            "current_lap": self.current_lap,
            "last_lap_time_ms": self.last_lap_time_ms,
            "best_lap_time_ms": self.best_lap_time_ms,
            "total_elapsed_ms": self.total_elapsed_ms,
            "last_sensor_ping": self.last_sensor_ping,
            "signal_strength": self.signal_strength,
        }
