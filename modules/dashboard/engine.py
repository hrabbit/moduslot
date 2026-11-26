"""Decoupled background summary and telemetry engine for the Dashboard module."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from datetime import UTC, datetime
from typing import Any

from PySide6.QtCore import QObject, Signal

from slotforge.modules.base import BaseEngine
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService, get_mqtt_service


class DashboardEngine(BaseEngine):
    """Background engine aggregating system telemetry and hardware status.

    Executes in an isolated worker ``QThread`` and never touches PySide6 GUI widgets.
    """

    summary_updated = Signal(dict)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service: MqttService | None = mqtt_service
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
        """Aggregate system and hardware status, then emit ``summary_updated``."""
        hardware_status = self._collect_hardware_status()

        summary: dict[str, Any] = {
            "hardware_status": hardware_status,
            "refreshed_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        }
        self._last_summary = summary
        self.summary_updated.emit(summary)
        self.status_updated.emit(
            {
                "mqtt_status": hardware_status["mqtt_status"],
            }
        )
        return summary
