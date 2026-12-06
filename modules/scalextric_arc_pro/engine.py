"""Decoupled background engine coordinating ARC PRO storage, BLE health, and telemetry."""

from __future__ import annotations

import sqlite3
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.service import ArcProService
from modules.scalextric_arc_pro.storage import MODULE_ID, DeviceRepository
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.modules.base import BaseEngine
from moduslot.services.db import DatabaseManager, get_db_manager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService, get_mqtt_service

AUTOSTART_CONFIG_KEY = "autostart"
DEFAULT_ARC_PRO_CONFIG: dict[str, Any] = {
    AUTOSTART_CONFIG_KEY: False,
}


class ArcProEngine(BaseEngine):
    """Headless background engine exposing Scalextric ARC PRO hardware APIs."""

    devices_changed = Signal()
    summary_changed = Signal(dict)
    service_state_changed = Signal(bool)

    def __init__(
        self,
        *,
        db_manager: DatabaseManager | None = None,
        config_manager: ConfigManager | None = None,
        mqtt_service: MqttService | None = None,
        adapter_checker: BluetoothAdapterChecker | None = None,
        ble_service: ArcProService | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self.repository = DeviceRepository(db_manager=self._db_manager, module_id=MODULE_ID)
        self.adapter_checker = (
            adapter_checker if adapter_checker is not None else BluetoothAdapterChecker()
        )
        self.ble_service = (
            ble_service
            if ble_service is not None
            else ArcProService(mqtt_service=self._mqtt_service)
        )
        self._virtual_power_states: dict[str, bool] = {}

        self.adapter_checker.adapter_status_changed.connect(self._on_adapter_status_changed)
        self.ble_service.connection_state_changed.connect(self._on_device_connection_changed)
        self.ble_service.service_state_changed.connect(self._on_service_state_changed)

    def initialize(
        self,
        db_conn: sqlite3.Connection | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        """Initialize base handles and ensure storage schema is migrated."""
        super().initialize(db_conn=db_conn, event_bus=event_bus)
        self.repository.initialize_schema()

    def is_autostart_enabled(self) -> bool:
        """Return whether ``scalextric_arc_pro.autostart`` is enabled in ConfigManager."""
        section = self._config_manager.get_section(MODULE_ID, defaults=DEFAULT_ARC_PRO_CONFIG)
        return bool(section.get(AUTOSTART_CONFIG_KEY, False))

    def set_autostart_enabled(self, enabled: bool) -> None:
        """Persist ``scalextric_arc_pro.autostart`` in ConfigManager."""
        section = self._config_manager.get_section(MODULE_ID, defaults=DEFAULT_ARC_PRO_CONFIG)
        section[AUTOSTART_CONFIG_KEY] = bool(enabled)
        self._config_manager.set_section(MODULE_ID, section)
        self._config_manager.save_config(self._config_manager.get_all())
        self._emit_summary()

    def get_status_summary(self) -> dict[str, Any]:
        """Return aggregated Bluetooth adapter and enabled device connection summary."""
        devices = self.repository.get_enabled_devices()
        states = self.ble_service.device_states
        total = len(devices)
        connected = sum(
            1
            for dev in devices
            if dev.get("is_virtual", False) or states.get(dev["id"]) == "connected"
        )
        connecting = sum(
            1
            for dev in devices
            if not dev.get("is_virtual", False) and states.get(dev["id"]) == "connecting"
        )
        failed = sum(
            1
            for dev in devices
            if not dev.get("is_virtual", False) and states.get(dev["id"]) == "error"
        )
        return {
            "adapter_available": self.adapter_checker.is_available,
            "adapter_error": self.adapter_checker.error_message,
            "autostart": self.is_autostart_enabled(),
            "total_devices": total,
            "connected_devices": connected,
            "connecting_devices": connecting,
            "failed_devices": failed,
            "service_running": self.is_ble_service_running(),
        }

    @property
    def mqtt_service(self) -> MqttService:
        """Return the ``MqttService`` bound to this engine."""
        return self._mqtt_service

    def is_mqtt_connected(self) -> bool:
        """Return True when the bound ``MqttService`` is connected."""
        return bool(getattr(self._mqtt_service, "is_connected", False))

    def is_ble_service_running(self) -> bool:
        """Return True while the background BLE worker thread is active."""
        return bool(self.ble_service.isRunning())

    def check_bluetooth_adapter(self) -> tuple[bool, str]:
        """Execute a host Bluetooth adapter health check."""
        result = self.adapter_checker.check_adapter()
        self._emit_summary()
        return result

    def start(self) -> None:
        """Start the engine and auto-connect devices only when autostart and MQTT are ready."""
        super().start()
        available, _err = self.adapter_checker.check_adapter()
        if available and self.is_autostart_enabled() and self.is_mqtt_connected():
            self.start_ble_service(auto_connect=True)
        self._emit_summary()

    def start_ble_service(self, *, auto_connect: bool = False) -> None:
        """Start the background BLE thread and optionally connect configured powerbases."""
        if not self.ble_service.isRunning():
            self.ble_service.start()
            self.ble_service.wait_until_ready(timeout=1.0)
        if auto_connect:
            for device in self.repository.get_enabled_devices():
                if not device.get("is_virtual", False):
                    self.ble_service.connect_device(device["id"], device["mac_address"])
        self._emit_summary()

    def stop_ble_service(self) -> None:
        """Disconnect all active BLE clients and stop the background BLE worker thread."""
        self.ble_service.stop_service()
        self._emit_summary()

    def stop(self) -> None:
        """Stop the background BLE service thread cleanly."""
        self.ble_service.stop_service()
        super().stop()
        self._emit_summary()

    def teardown(self) -> None:
        """Stop background BLE operations and release resources."""
        self.ble_service.stop_service()
        super().teardown()

    # Downstream driver APIs for race_manager
    def get_virtual_track_power(self, device_id: str) -> bool:
        """Return the in-memory track power state for a virtual ARC PRO device."""
        return bool(self._virtual_power_states.get(device_id, False))

    def set_track_power(self, device_id: str, enabled: bool) -> None:
        """Enable or disable track power on ``device_id`` (virtual or real BLE)."""
        device = self.repository.get_device(device_id)
        if device is not None and device.get("is_virtual", False):
            self._virtual_power_states[device_id] = bool(enabled)
            return
        self.ble_service.set_track_power(device_id, enabled)

    def set_device_enabled(self, device_id: str, enabled: bool) -> dict[str, Any]:
        """Toggle ``enabled`` for ``device_id``, sync BLE connections, and emit change signals."""
        updated = self.repository.set_device_enabled(device_id, enabled)
        if not updated.get("is_virtual", False):
            if not enabled:
                self.ble_service.disconnect_device(device_id)
            elif self.is_ble_service_running():
                self.ble_service.connect_device(device_id, updated["mac_address"])
        self.notify_devices_changed()
        return updated

    def set_lane_power_limit(self, device_id: str, lane_id: int, max_power_percent: int) -> None:
        """Configure maximum power percentage (0..100) for ``lane_id`` on ``device_id``."""
        self.ble_service.set_lane_power_limit(device_id, lane_id, max_power_percent)

    def _on_adapter_status_changed(self, _available: bool, _error: str) -> None:
        self._emit_summary()

    def _on_device_connection_changed(self, device_id: str, state: str) -> None:
        if state == "connected" and self.repository.get_device(device_id) is not None:
            self.repository.update_connection_timestamp(device_id)
        self._emit_summary()

    def _on_service_state_changed(self, running: bool) -> None:
        self.service_state_changed.emit(running)
        self._emit_summary()

    def notify_devices_changed(self) -> None:
        """Notify listeners that the configured device inventory changed."""
        self.devices_changed.emit()
        self._emit_summary()

    def _emit_summary(self) -> None:
        summary = self.get_status_summary()
        self.summary_changed.emit(summary)
        self.status_updated.emit(summary)
