"""Decoupled background summary and telemetry engine for the Dashboard module."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from slotforge.core import paths
from slotforge.core.logger import get_logger
from slotforge.modules.base import BaseEngine
from slotforge.services.db import DatabaseManager, get_db_manager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService, get_mqtt_service

_logger = get_logger("modules.dashboard.engine")

RACE_MANAGER_MODULE_ID = "race_manager"
DEFAULT_RECENT_TRACKS_LIMIT = 10
DEFAULT_LEADERBOARD_LIMIT = 3


def _format_timestamp(ts: float | None) -> str:
    """Format a POSIX timestamp as a readable UTC ``YYYY-MM-DD HH:MM`` string."""
    if ts is None:
        return ""
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


class DashboardEngine(BaseEngine):
    """Background engine aggregating track layouts, race statistics, and hardware status.

    Executes in an isolated worker ``QThread`` and never touches PySide6 GUI widgets.
    """

    summary_updated = Signal(dict)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        db_manager: DatabaseManager | None = None,
        tracks_dir: Path | None = None,
        recent_tracks_limit: int = DEFAULT_RECENT_TRACKS_LIMIT,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service: MqttService | None = mqtt_service
        self._db_manager: DatabaseManager | None = db_manager
        self._tracks_dir: Path | None = tracks_dir
        self._recent_tracks_limit = max(1, recent_tracks_limit)
        self._mqtt_connected = False
        self._event_bus_connected = False
        self._status_badges: dict[str, str] = {}
        self._last_summary: dict[str, Any] = {}

    @property
    def last_summary(self) -> dict[str, Any]:
        """Return the most recently computed dashboard summary dictionary."""
        return dict(self._last_summary)

    @property
    def status_badges(self) -> dict[str, str]:
        """Return a copy of the latest tracked EventBus status badges."""
        return dict(self._status_badges)

    def initialize(
        self,
        db_conn: sqlite3.Connection | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        """Bind EventBus and MqttService subscriptions without touching GUI widgets."""
        super().initialize(db_conn=db_conn, event_bus=event_bus)

        if self._mqtt_service is None:
            self._mqtt_service = get_mqtt_service()
        if not self._mqtt_connected:
            self._mqtt_service.status_changed.connect(self._on_mqtt_status_changed)
            self._mqtt_connected = True

        if self._event_bus is not None and not self._event_bus_connected:
            self._event_bus.status_badge_updated.connect(self._on_status_badge_updated)
            self._event_bus_connected = True

    def start(self) -> None:
        """Start the dashboard engine and compute an initial summary snapshot."""
        super().start()
        self.refresh_summary()

    def teardown(self) -> None:
        """Disconnect signal subscriptions cleanly and release handles."""
        if self._mqtt_service is not None and self._mqtt_connected:
            with contextlib.suppress(RuntimeError, TypeError):
                self._mqtt_service.status_changed.disconnect(self._on_mqtt_status_changed)
            self._mqtt_connected = False

        if self._event_bus is not None and self._event_bus_connected:
            with contextlib.suppress(RuntimeError, TypeError):
                self._event_bus.status_badge_updated.disconnect(self._on_status_badge_updated)
            self._event_bus_connected = False

        super().teardown()

    def _on_mqtt_status_changed(self, _status: str) -> None:
        """Refresh aggregated summary whenever MQTT broker connectivity changes."""
        self.refresh_summary()

    def _on_status_badge_updated(self, badge_id: str, text: str) -> None:
        """Track status badge updates relayed over the EventBus."""
        self._status_badges[badge_id] = text
        self.refresh_summary()

    def _resolve_tracks_dir(self) -> Path:
        if self._tracks_dir is not None:
            return self._tracks_dir
        return paths.get_documents_dir() / "tracks"

    def _scan_recent_tracks(self) -> list[dict[str, Any]]:
        """Scan the tracks documents folder for recently modified ``.json`` layouts."""
        tracks_dir = self._resolve_tracks_dir()
        if not tracks_dir.is_dir():
            return []

        records: list[dict[str, Any]] = []
        for file_path in tracks_dir.glob("*.json"):
            if not file_path.is_file():
                continue
            try:
                raw = json.loads(file_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                pieces = raw.get("pieces", [])
                piece_count = len(pieces) if isinstance(pieces, list) else 0
                mtime = file_path.stat().st_mtime
                records.append(
                    {
                        "filename": file_path.name,
                        "name": file_path.stem,
                        "path": str(file_path),
                        "modified_timestamp": mtime,
                        "modified_date": _format_timestamp(mtime),
                        "piece_count": piece_count,
                    }
                )
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                _logger.warning("Skipping unreadable track file %s: %s", file_path, exc)

        records.sort(key=lambda item: float(item["modified_timestamp"]), reverse=True)
        return records

    def _query_race_stats(self) -> dict[str, Any]:
        """Query fastest lap, heat totals, and leaderboard from ``race_manager.db`` if present."""
        empty_stats: dict[str, Any] = {
            "fastest_lap": None,
            "total_heats": 0,
            "total_laps": 0,
            "leaderboard": [],
        }

        race_db_path = paths.get_data_dir() / f"{RACE_MANAGER_MODULE_ID}.db"
        if not race_db_path.is_file():
            return empty_stats

        db_manager = self._db_manager if self._db_manager is not None else get_db_manager()
        try:
            conn = db_manager.get_connection(RACE_MANAGER_MODULE_ID)

            heats_row = conn.execute(
                "SELECT COUNT(*) FROM race_manager_heats WHERE status = 'finished';"
            ).fetchone()
            total_heats = int(heats_row[0]) if heats_row is not None else 0

            laps_row = conn.execute("SELECT COUNT(*) FROM race_manager_laps;").fetchone()
            total_laps = int(laps_row[0]) if laps_row is not None else 0

            fastest_row = conn.execute(
                """
                SELECT l.lap_time_ms, l.timestamp, COALESCE(d.name, l.driver_id) AS driver_name
                FROM race_manager_laps l
                LEFT JOIN race_manager_drivers d ON d.driver_id = l.driver_id
                ORDER BY l.lap_time_ms ASC
                LIMIT 1;
                """
            ).fetchone()

            fastest_lap: dict[str, Any] | None = None
            if fastest_row is not None:
                fastest_lap = {
                    "driver": str(fastest_row["driver_name"]),
                    "lap_time_ms": int(fastest_row["lap_time_ms"]),
                    "date": _format_timestamp(fastest_row["timestamp"]),
                }

            leader_rows = conn.execute(
                """
                SELECT COALESCE(d.name, l.driver_id) AS driver_name,
                       MIN(l.lap_time_ms) AS best_lap_ms,
                       COUNT(l.lap_id) AS lap_count
                FROM race_manager_laps l
                LEFT JOIN race_manager_drivers d ON d.driver_id = l.driver_id
                GROUP BY l.driver_id
                ORDER BY best_lap_ms ASC
                LIMIT ?;
                """,
                (DEFAULT_LEADERBOARD_LIMIT,),
            ).fetchall()

            leaderboard = [
                {
                    "driver": str(row["driver_name"]),
                    "best_lap_ms": int(row["best_lap_ms"]),
                    "lap_count": int(row["lap_count"]),
                }
                for row in leader_rows
            ]

            return {
                "fastest_lap": fastest_lap,
                "total_heats": total_heats,
                "total_laps": total_laps,
                "leaderboard": leaderboard,
            }
        except sqlite3.Error as exc:
            _logger.warning("Unable to query race_manager statistics: %s", exc)
            return empty_stats

    def _collect_hardware_status(self) -> dict[str, Any]:
        """Collect current MQTT broker status, endpoint, and active worker thread count."""
        mqtt_service = self._mqtt_service if self._mqtt_service is not None else get_mqtt_service()
        mqtt_status = mqtt_service.status
        cfg = mqtt_service.config
        return {
            "mqtt_status": mqtt_status,
            "broker_host": cfg.host,
            "broker_port": cfg.port,
            "broker_endpoint": f"{cfg.host}:{cfg.port}",
            "connected": mqtt_status == "connected",
            "active_threads": threading.active_count(),
            "status_badges": dict(self._status_badges),
        }

    def refresh_summary(self) -> dict[str, Any]:
        """Aggregate tracks, race statistics, and hardware status, then emit ``summary_updated``."""
        all_tracks = self._scan_recent_tracks()
        recent_tracks = all_tracks[: self._recent_tracks_limit]
        race_stats = self._query_race_stats()
        hardware_status = self._collect_hardware_status()

        summary: dict[str, Any] = {
            "tracks_count": len(all_tracks),
            "recent_tracks": recent_tracks,
            "race_stats": race_stats,
            "hardware_status": hardware_status,
            "refreshed_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        }
        self._last_summary = summary
        self.summary_updated.emit(summary)
        self.status_updated.emit(
            {
                "tracks_count": summary["tracks_count"],
                "mqtt_status": hardware_status["mqtt_status"],
            }
        )
        return summary
