"""Decoupled background lap timing & telemetry engine for Race Manager."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.race_manager.models import (
    Driver,
    HeatConfig,
    HeatState,
    LaneStatus,
    LapRecord,
)
from slotforge.core.logger import get_logger
from slotforge.modules.base import BaseEngine
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

_logger = get_logger("modules.race_manager.engine")

HARDWARE_LANE_TOPIC_FILTER = "slotforge/hardware/lane/#"
RACE_LAP_BADGE_ID = "race_lap"

DEFAULT_LANE_COLORS: tuple[str, ...] = (
    "#38BDF8",
    "#F59E0B",
    "#10B981",
    "#EF4444",
    "#A855F7",
    "#EC4899",
)


def _parse_lane_topic(topic: str) -> tuple[int, str] | None:
    """Parse ``slotforge/hardware/lane/<lane_id>/<action>`` into ``(lane_id, action)``."""
    parts = topic.strip("/").split("/")
    if len(parts) != 5 or parts[0] != "slotforge" or parts[1] != "hardware" or parts[2] != "lane":
        return None
    try:
        lane_id = int(parts[3])
    except ValueError:
        return None
    if lane_id < 1:
        return None
    return (lane_id, parts[4].lower())


def _parse_sensor_payload(payload: str) -> dict[str, Any]:
    """Decode optional JSON telemetry metadata from an MQTT sensor payload."""
    text = payload.strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


class RaceManagerEngine(BaseEngine):
    """Background computational engine for optical lap timing and telemetry persistence.

    Runs inside an isolated worker ``QThread`` and never touches PySide6 GUI widgets.
    """

    lap_recorded = Signal(dict)
    heat_state_changed = Signal(str)
    standings_updated = Signal(list)
    sensor_telemetry_updated = Signal(dict)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        clock: Callable[[], float] | None = None,
        wall_clock: Callable[[], float] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service: MqttService | None = mqtt_service
        self._mqtt_connected = False
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic
        self._wall_clock: Callable[[], float] = wall_clock if wall_clock is not None else time.time

        self._config: HeatConfig | None = None
        self._heat_state: HeatState = HeatState.PENDING
        self._lane_statuses: dict[int, LaneStatus] = {}
        self._last_trigger_time: dict[int, float] = {}
        self._last_lap_time: dict[int, float] = {}
        self._paused_at: float | None = None
        self._overall_best_ms: int | None = None
        self._laps: list[LapRecord] = []

    @property
    def heat_config(self) -> HeatConfig | None:
        """Return the active ``HeatConfig``, if configured."""
        return self._config

    @property
    def heat_state(self) -> HeatState:
        """Return the current ``HeatState``."""
        return self._heat_state

    @property
    def lane_statuses(self) -> dict[int, LaneStatus]:
        """Return a shallow copy of live per-lane timing statuses."""
        return dict(self._lane_statuses)

    @property
    def overall_best_ms(self) -> int | None:
        """Return the fastest lap time recorded across all lanes in the active heat."""
        return self._overall_best_ms

    def initialize(
        self,
        db_conn: sqlite3.Connection | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        """Store resource handles and enable SQLite foreign keys when available."""
        super().initialize(db_conn=db_conn, event_bus=event_bus)
        if db_conn is not None:
            db_conn.execute("PRAGMA foreign_keys = ON;")

    def start(self) -> None:
        """Start background execution and wire MQTT hardware lane subscriptions."""
        super().start()
        service = self._mqtt_service if self._mqtt_service is not None else get_mqtt_service()
        self._mqtt_service = service
        if not self._mqtt_connected:
            service.message_received.connect(self._on_mqtt_message)
            self._mqtt_connected = True
        service.subscribe(HARDWARE_LANE_TOPIC_FILTER, qos=0)

    def stop(self) -> None:
        """Disconnect MQTT subscriptions and stop background execution."""
        if self._mqtt_connected and self._mqtt_service is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._mqtt_service.message_received.disconnect(self._on_mqtt_message)
            self._mqtt_connected = False
        super().stop()

    def configure_heat(
        self,
        config: HeatConfig,
        lane_drivers: dict[int, Driver],
    ) -> None:
        """Configure a new race heat, assign lane drivers, and persist metadata."""
        self._config = config
        self._heat_state = HeatState.PENDING
        self._lane_statuses.clear()
        self._last_trigger_time.clear()
        self._last_lap_time.clear()
        self._paused_at = None
        self._overall_best_ms = None
        self._laps.clear()

        for lane_id in range(1, config.lane_count + 1):
            driver = lane_drivers.get(lane_id)
            if driver is None:
                color = DEFAULT_LANE_COLORS[(lane_id - 1) % len(DEFAULT_LANE_COLORS)]
                driver = Driver(
                    driver_id=f"driver_lane_{lane_id}",
                    name=f"Lane {lane_id} Driver",
                    color=color,
                    car_model="Standard GT",
                )
            self._lane_statuses[lane_id] = LaneStatus(lane_id=lane_id, driver=driver)

        self._persist_heat_setup(config)
        self.heat_state_changed.emit(self._heat_state.value)
        self.standings_updated.emit(self.get_standings())
        self._emit_status_badge()

    def reset_heat(self) -> None:
        """Reset the active heat with a fresh heat ID while preserving settings and drivers."""
        if self._config is None:
            return
        drivers = {lane_id: status.driver for lane_id, status in self._lane_statuses.items()}
        new_config = HeatConfig(
            heat_id=f"heat_{uuid.uuid4().hex[:8]}",
            name=self._config.name,
            lane_count=self._config.lane_count,
            target_laps=self._config.target_laps,
            time_limit_seconds=self._config.time_limit_seconds,
            debounce_ms=self._config.debounce_ms,
        )
        self.configure_heat(new_config, drivers)

    def start_heat(self) -> None:
        """Start timing the configured heat."""
        if self._config is None:
            self.error_occurred.emit("Cannot start heat: no heat configured.")
            return
        if self._heat_state not in (HeatState.PENDING, HeatState.STAGING):
            return

        now = self._clock()
        wall_now = self._wall_clock()
        self._last_trigger_time.clear()
        self._last_lap_time = dict.fromkeys(self._lane_statuses, now)
        self._paused_at = None
        self._heat_state = HeatState.RUNNING

        self._persist_heat_status(self._config.heat_id, self._heat_state, start_time=wall_now)
        self.heat_state_changed.emit(self._heat_state.value)
        self.status_updated.emit({"heat_id": self._config.heat_id, "state": self._heat_state.value})
        self._emit_status_badge()

    def pause_heat(self) -> None:
        """Pause an actively running heat (yellow flag / caution)."""
        if self._config is None or self._heat_state != HeatState.RUNNING:
            return
        self._paused_at = self._clock()
        self._heat_state = HeatState.PAUSED
        self._persist_heat_status(self._config.heat_id, self._heat_state)
        self.heat_state_changed.emit(self._heat_state.value)

    def resume_heat(self) -> None:
        """Resume a paused heat, excluding the paused interval from active lap clocks."""
        if self._config is None or self._heat_state != HeatState.PAUSED:
            return
        now = self._clock()
        if self._paused_at is not None:
            paused_delta = max(0.0, now - self._paused_at)
            for lane_id in self._last_lap_time:
                self._last_lap_time[lane_id] += paused_delta
        self._paused_at = None
        self._heat_state = HeatState.RUNNING
        self._persist_heat_status(self._config.heat_id, self._heat_state)
        self.heat_state_changed.emit(self._heat_state.value)

    def stop_heat(self) -> None:
        """Stop the active heat and transition to ``FINISHED``."""
        if self._config is None or self._heat_state == HeatState.FINISHED:
            return
        self._finish_heat(emit_toast=False)

    def manual_trigger_lap(self, lane_id: int) -> bool:
        """Manually trigger a lap crossing for ``lane_id`` (testing / manual fallback)."""
        return self._process_lane_trigger(lane_id=lane_id, signal_strength=None)

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        """Handle incoming hardware lane MQTT messages."""
        parsed = _parse_lane_topic(message.topic)
        if parsed is None:
            return
        lane_id, action = parsed
        meta = _parse_sensor_payload(message.payload)
        raw_strength = meta.get("signal_strength", meta.get("rssi"))
        strength = int(raw_strength) if isinstance(raw_strength, (int, float)) else None

        if action == "trigger":
            self._process_lane_trigger(lane_id=lane_id, signal_strength=strength)
        elif action in {"ping", "status", "telemetry"}:
            self._record_sensor_ping(lane_id=lane_id, signal_strength=strength)

    def _record_sensor_ping(self, lane_id: int, signal_strength: int | None) -> None:
        status = self._lane_statuses.get(lane_id)
        if status is None:
            return
        wall_now = self._wall_clock()
        status.last_sensor_ping = wall_now
        if signal_strength is not None:
            status.signal_strength = signal_strength
        self.sensor_telemetry_updated.emit(
            {
                "lane_id": lane_id,
                "last_sensor_ping": wall_now,
                "signal_strength": status.signal_strength,
            }
        )

    def _process_lane_trigger(
        self,
        lane_id: int,
        signal_strength: int | None,
    ) -> bool:
        """Validate, debounce, record, and broadcast a lane optical sensor trigger."""
        if self._config is None or lane_id not in self._lane_statuses:
            return False

        self._record_sensor_ping(lane_id=lane_id, signal_strength=signal_strength)

        if self._heat_state != HeatState.RUNNING:
            return False

        now = self._clock()
        prev_trigger = self._last_trigger_time.get(lane_id)
        if prev_trigger is not None:
            elapsed_since_trigger_ms = (now - prev_trigger) * 1000.0
            if elapsed_since_trigger_ms < self._config.debounce_ms:
                _logger.debug(
                    "Debounced optical bounce on lane %d (%.1f ms < %d ms)",
                    lane_id,
                    elapsed_since_trigger_ms,
                    self._config.debounce_ms,
                )
                return False

        self._last_trigger_time[lane_id] = now
        last_lap_ref = self._last_lap_time.get(lane_id, now)
        lap_time_ms = max(0, int(round((now - last_lap_ref) * 1000.0)))
        self._last_lap_time[lane_id] = now

        status = self._lane_statuses[lane_id]
        status.current_lap += 1
        status.last_lap_time_ms = lap_time_ms
        status.total_elapsed_ms += lap_time_ms

        is_personal_best = status.best_lap_time_ms is None or lap_time_ms < status.best_lap_time_ms
        if is_personal_best:
            status.best_lap_time_ms = lap_time_ms

        is_overall_best = self._overall_best_ms is None or lap_time_ms < self._overall_best_ms
        if is_overall_best:
            self._overall_best_ms = lap_time_ms

        wall_now = self._wall_clock()
        record = LapRecord(
            lap_id=f"lap_{uuid.uuid4().hex[:10]}",
            heat_id=self._config.heat_id,
            lane_id=lane_id,
            driver_id=status.driver.driver_id,
            lap_number=status.current_lap,
            lap_time_ms=lap_time_ms,
            timestamp=wall_now,
            is_personal_best=is_personal_best,
        )
        self._laps.append(record)
        self._persist_lap_record(record)

        lap_payload: dict[str, Any] = {
            "lap_id": record.lap_id,
            "heat_id": record.heat_id,
            "lane_id": lane_id,
            "driver": status.driver.to_dict(),
            "lap_number": record.lap_number,
            "lap_time_ms": record.lap_time_ms,
            "is_best": is_personal_best,
            "is_overall_best": is_overall_best,
            "timestamp": record.timestamp,
        }
        self.lap_recorded.emit(lap_payload)
        standings = self.get_standings()
        self.standings_updated.emit(standings)
        self._emit_status_badge()

        if is_overall_best and self._event_bus is not None:
            self._event_bus.toast_requested.emit(
                "New Fastest Lap",
                f"{status.driver.name} (Lane {lane_id}): {lap_time_ms / 1000.0:.3f}s",
                "success",
            )

        if self._config.target_laps is not None and status.current_lap >= self._config.target_laps:
            self._finish_heat(emit_toast=True)

        return True

    def _finish_heat(self, *, emit_toast: bool) -> None:
        if self._config is None:
            return
        self._paused_at = None
        self._heat_state = HeatState.FINISHED
        self._persist_heat_status(
            self._config.heat_id,
            self._heat_state,
            end_time=self._wall_clock(),
        )
        self.heat_state_changed.emit(self._heat_state.value)
        standings = self.get_standings()
        self.standings_updated.emit(standings)

        if emit_toast and self._event_bus is not None:
            winner = standings[0]["driver"]["name"] if standings else "N/A"
            self._event_bus.toast_requested.emit(
                "Heat Finished",
                f"{self._config.name} complete! Winner: {winner}",
                "info",
            )

    def get_standings(self) -> list[dict[str, Any]]:
        """Return lanes sorted by laps completed (desc) and total elapsed time (asc)."""
        ordered = sorted(
            self._lane_statuses.values(),
            key=lambda st: (-st.current_lap, st.total_elapsed_ms, st.lane_id),
        )
        if not ordered:
            return []

        leader = ordered[0]
        result: list[dict[str, Any]] = []
        for pos, status in enumerate(ordered, start=1):
            lap_gap = leader.current_lap - status.current_lap
            if pos == 1:
                delta_ms: int | None = 0
            elif lap_gap == 0:
                delta_ms = status.total_elapsed_ms - leader.total_elapsed_ms
            else:
                delta_ms = None

            entry = status.to_dict()
            entry["position"] = pos
            entry["lap_gap"] = lap_gap
            entry["delta_ms"] = delta_ms
            result.append(entry)
        return result

    def get_heat_laps(self, heat_id: str | None = None) -> list[LapRecord]:
        """Return recorded laps for ``heat_id`` (defaults to active heat)."""
        if heat_id is not None:
            target_id: str | None = heat_id
        else:
            target_id = self._config.heat_id if self._config is not None else None
        if target_id is None:
            return []

        if self._db_conn is not None:
            rows = self._db_conn.execute(
                """
                SELECT lap_id, heat_id, lane_id, driver_id, lap_number,
                       lap_time_ms, is_best, timestamp
                FROM race_manager_laps
                WHERE heat_id = ?
                ORDER BY timestamp ASC, lap_number ASC;
                """,
                (target_id,),
            ).fetchall()
            return [
                LapRecord(
                    lap_id=str(row["lap_id"]),
                    heat_id=str(row["heat_id"]),
                    lane_id=int(row["lane_id"]),
                    driver_id=str(row["driver_id"]),
                    lap_number=int(row["lap_number"]),
                    lap_time_ms=int(row["lap_time_ms"]),
                    timestamp=float(row["timestamp"]),
                    is_personal_best=bool(row["is_best"]),
                )
                for row in rows
            ]

        return [lap for lap in self._laps if lap.heat_id == target_id]

    def _emit_status_badge(self) -> None:
        if self._event_bus is None or self._config is None:
            return
        standings = self.get_standings()
        leader_lap = standings[0]["current_lap"] if standings else 0
        target_str = str(self._config.target_laps) if self._config.target_laps is not None else "∞"
        best_str = (
            f"{self._overall_best_ms / 1000.0:.3f}"
            if self._overall_best_ms is not None
            else "--.---"
        )
        text = f"⏱️ Lap {leader_lap}/{target_str} | Best: {best_str}s"
        self._event_bus.status_badge_updated.emit(RACE_LAP_BADGE_ID, text)

    def _persist_heat_setup(self, config: HeatConfig) -> None:
        if self._db_conn is None:
            return
        wall_now = self._wall_clock()
        for status in self._lane_statuses.values():
            drv = status.driver
            self._db_conn.execute(
                """
                INSERT INTO race_manager_drivers (driver_id, name, color, car_model, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(driver_id) DO UPDATE SET
                    name = excluded.name,
                    color = excluded.color,
                    car_model = excluded.car_model;
                """,
                (drv.driver_id, drv.name, drv.color, drv.car_model, wall_now),
            )
        self._db_conn.execute(
            """
            INSERT INTO race_manager_heats (
                heat_id, name, status, start_time, end_time, settings_json
            )
            VALUES (?, ?, ?, NULL, NULL, ?)
            ON CONFLICT(heat_id) DO UPDATE SET
                name = excluded.name,
                status = excluded.status,
                settings_json = excluded.settings_json;
            """,
            (config.heat_id, config.name, self._heat_state.value, json.dumps(config.to_dict())),
        )
        self._db_conn.commit()

    def _persist_heat_status(
        self,
        heat_id: str,
        state: HeatState,
        *,
        start_time: float | None = None,
        end_time: float | None = None,
    ) -> None:
        if self._db_conn is None:
            return
        if start_time is not None:
            self._db_conn.execute(
                "UPDATE race_manager_heats SET status = ?, start_time = ? WHERE heat_id = ?;",
                (state.value, start_time, heat_id),
            )
        elif end_time is not None:
            self._db_conn.execute(
                "UPDATE race_manager_heats SET status = ?, end_time = ? WHERE heat_id = ?;",
                (state.value, end_time, heat_id),
            )
        else:
            self._db_conn.execute(
                "UPDATE race_manager_heats SET status = ? WHERE heat_id = ?;",
                (state.value, heat_id),
            )
        self._db_conn.commit()

    def _persist_lap_record(self, record: LapRecord) -> None:
        if self._db_conn is None:
            return
        self._db_conn.execute(
            """
            INSERT INTO race_manager_laps (
                lap_id, heat_id, lane_id, driver_id, lap_number,
                lap_time_ms, is_best, timestamp
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.lap_id,
                record.heat_id,
                record.lane_id,
                record.driver_id,
                record.lap_number,
                record.lap_time_ms,
                1 if record.is_personal_best else 0,
                record.timestamp,
            ),
        )
        self._db_conn.commit()
