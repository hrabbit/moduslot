"""Decoupled background engine and MQTT I/O discovery bridge for ESP32 Relay."""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any

from PySide6.QtCore import Signal

from modules.esp32_relay.storage import MODULE_ID, Esp32DeviceRecord, Esp32DeviceRepository
from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
)
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

_logger = get_logger("modules.esp32_relay.service")

ESP32_COMMAND_WILDCARD = f"{IO_COMMAND_PREFIX}/{MODULE_ID}/#"


def build_esp32_endpoints() -> list[IoEndpoint]:
    """Return the standard ESP32 Relay input sensors and output actuators."""
    return [
        IoEndpoint("sf_lane_1", "Start/Finish Sensor 1", "input", kind="trigger"),
        IoEndpoint("sf_lane_2", "Start/Finish Sensor 2", "input", kind="trigger"),
        IoEndpoint("sector_1", "Sector 1 Sensor", "input", kind="trigger"),
        IoEndpoint("sector_2", "Sector 2 Sensor", "input", kind="trigger"),
        IoEndpoint("pit_entry", "Pit Entry Sensor", "input", kind="trigger"),
        IoEndpoint("pit_exit", "Pit Exit Sensor", "input", kind="trigger"),
        IoEndpoint("marshal_pause", "Marshal Pause / Resume", "input", kind="trigger"),
        IoEndpoint(
            "start_gantry",
            "Start Gantry Lights",
            "output",
            kind="lights",
            commands=["off", "red_1", "red_2", "red_3", "red_4", "red_5", "green", "yellow"],
        ),
        IoEndpoint(
            "sector_flag",
            "Sector Flag LED",
            "output",
            kind="lights",
            commands=["off", "green", "yellow", "red", "blue"],
        ),
        IoEndpoint(
            "track_power",
            "Track Power Relay",
            "output",
            kind="relay",
            commands=["on", "off"],
        ),
    ]


def build_esp32_manifest(device: Esp32DeviceRecord, *, online: bool = True) -> IoDeviceManifest:
    """Build an ``IoDeviceManifest`` for a configured ESP32 Relay device."""
    return IoDeviceManifest(
        module_id=MODULE_ID,
        device_id=device.device_id,
        device_name=device.name,
        hardware_type=MODULE_ID,
        online=online,
        endpoints=build_esp32_endpoints(),
    )


class Esp32RelayEngine(BaseEngine):
    """Reactive background service bridging real & virtual ESP32 controllers over MQTT."""

    devices_changed = Signal()
    status_changed = Signal(dict)
    output_state_changed = Signal(str, str, str)

    def __init__(
        self,
        *,
        db_manager: DatabaseManager | None = None,
        mqtt_service: MqttService | None = None,
    ) -> None:
        super().__init__()
        self._repository = Esp32DeviceRepository(db_manager=db_manager)
        self._mqtt_service: MqttService = (
            mqtt_service if mqtt_service is not None else get_mqtt_service()
        )
        self._event_bus: EventBus | None = None
        self._service_running = False
        self._subscribed = False
        self._published_device_ids: set[str] = set()
        self._hw_event_subscriptions: set[str] = set()
        self._output_states: dict[tuple[str, str], str] = {}

    @property
    def repository(self) -> Esp32DeviceRepository:
        """Return the underlying SQLite ``Esp32DeviceRepository``."""
        return self._repository

    @property
    def is_service_running(self) -> bool:
        """Return True when the ESP32 Relay service is actively publishing/bridging."""
        return self._service_running

    @property
    def is_mqtt_connected(self) -> bool:
        """Return True when the underlying Message service is connected."""
        return bool(self._mqtt_service.is_connected)

    def get_output_state(self, device_id: str, endpoint_id: str) -> str:
        """Return the last recorded output state for ``(device_id, endpoint_id)``."""
        return self._output_states.get((device_id, endpoint_id), "off")

    def bind_mqtt_lifecycle(self, event_bus: EventBus) -> None:
        """Connect to ``EventBus.mqtt_status_changed`` and inbound MQTT commands."""
        self._event_bus = event_bus
        event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
        self._mqtt_service.message_received.connect(self._on_mqtt_message)
        if self._mqtt_service.is_connected:
            self.start_service()
        else:
            self._emit_status()

    def get_status_summary(self) -> dict[str, Any]:
        """Return status summary for the status bar pill and preferences panel."""
        all_devices = self._repository.get_all_devices()
        enabled_devices = [d for d in all_devices if d.enabled]
        return {
            "service_running": self._service_running,
            "mqtt_connected": self.is_mqtt_connected,
            "total_devices": len(all_devices),
            "enabled_devices": len(enabled_devices),
            "published_devices": len(self._published_device_ids),
        }

    def _emit_status(self) -> None:
        self.status_changed.emit(self.get_status_summary())

    def start_service(self) -> bool:
        """Start the ESP32 Relay bridge when the Message service is connected."""
        if not self._mqtt_service.is_connected:
            self._service_running = False
            self._emit_status()
            return False
        self._service_running = True
        if not self._subscribed:
            self._mqtt_service.subscribe(ESP32_COMMAND_WILDCARD)
            self._subscribed = True
        self.sync_manifests()
        self._emit_status()
        return True

    def stop_service(self) -> None:
        """Stop the ESP32 Relay bridge and clear all retained discovery manifests."""
        self._clear_all_published_manifests()
        if self._mqtt_service.is_connected:
            if self._subscribed:
                self._mqtt_service.unsubscribe(ESP32_COMMAND_WILDCARD)
            for hw_topic in list(self._hw_event_subscriptions):
                self._mqtt_service.unsubscribe(hw_topic)
        self._hw_event_subscriptions.clear()
        self._subscribed = False
        self._service_running = False
        self._emit_status()

    def toggle_service(self) -> bool:
        """Toggle the ESP32 Relay service on or off and return the new running state."""
        if self._service_running:
            self.stop_service()
            return False
        return self.start_service()

    def sync_manifests(self) -> None:
        """Publish manifests for all enabled devices and clear any disabled/removed ones."""
        if not self._service_running or not self._mqtt_service.is_connected:
            return
        enabled_devices = self._repository.get_enabled_devices()
        enabled_ids = {d.device_id for d in enabled_devices}

        for stale_id in list(self._published_device_ids - enabled_ids):
            IoDiscoveryRegistry.clear_device_manifest(self._mqtt_service, MODULE_ID, stale_id)
            self._published_device_ids.discard(stale_id)

        for device in enabled_devices:
            manifest = build_esp32_manifest(device, online=True)
            if IoDiscoveryRegistry.publish_device_manifest(self._mqtt_service, manifest):
                self._published_device_ids.add(device.device_id)

        desired_hw_topics = {
            f"{d.topic_prefix.rstrip('/')}/event/#"
            for d in enabled_devices
            if not d.is_virtual and d.topic_prefix.strip()
        }
        for stale_topic in list(self._hw_event_subscriptions - desired_hw_topics):
            self._mqtt_service.unsubscribe(stale_topic)
            self._hw_event_subscriptions.discard(stale_topic)
        for new_topic in sorted(desired_hw_topics - self._hw_event_subscriptions):
            self._mqtt_service.subscribe(new_topic)
            self._hw_event_subscriptions.add(new_topic)

    def _clear_all_published_manifests(self) -> None:
        if self._mqtt_service.is_connected:
            for dev_id in list(self._published_device_ids):
                IoDiscoveryRegistry.clear_device_manifest(self._mqtt_service, MODULE_ID, dev_id)
        self._published_device_ids.clear()

    def _on_mqtt_status_changed(self, status: str) -> None:
        normalized = status.strip().lower()
        if normalized == "connected":
            self.start_service()
        elif normalized in {"disconnected", "offline", "error"}:
            self._subscribed = False
            self._hw_event_subscriptions.clear()
            self._published_device_ids.clear()
            self._service_running = False
            self._emit_status()

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        if not self._service_running:
            return
        prefix = f"{IO_COMMAND_PREFIX}/{MODULE_ID}/"
        topic = message.topic.strip()
        if topic.startswith(prefix):
            parts = topic[len(prefix) :].split("/")
            if len(parts) != 2 or not parts[0] or not parts[1]:
                return
            device_id, endpoint_id = parts
            device = self._repository.get_device(device_id)
            if device is None or not device.enabled:
                return

            payload_raw = message.payload.strip()
            try:
                parsed = json.loads(payload_raw) if payload_raw else {}
            except json.JSONDecodeError:
                parsed = {"state": payload_raw}

            state_str = self._extract_state(endpoint_id, parsed)
            self._output_states[(device_id, endpoint_id)] = state_str
            self.output_state_changed.emit(device_id, endpoint_id, state_str)

            # Forward to real hardware ESP32 topic prefix when non-virtual
            if not device.is_virtual and device.topic_prefix and self._mqtt_service.is_connected:
                hw_topic = f"{device.topic_prefix.rstrip('/')}/command/{endpoint_id}"
                self._mqtt_service.publish(hw_topic, message.payload, qos=0, retain=False)
            return

        # Bridge inbound hardware ESP32 sensor events (<topic_prefix>/event/<endpoint_id>)
        valid_inputs = {ep.endpoint_id for ep in build_esp32_endpoints() if ep.direction == "input"}
        for device in self._repository.get_enabled_devices():
            if device.is_virtual or not device.topic_prefix.strip():
                continue
            hw_event_prefix = f"{device.topic_prefix.rstrip('/')}/event/"
            if not topic.startswith(hw_event_prefix):
                continue
            endpoint_id = topic[len(hw_event_prefix) :].strip("/")
            if endpoint_id not in valid_inputs:
                continue
            payload_raw = message.payload.strip()
            try:
                parsed_in = json.loads(payload_raw) if payload_raw else {}
            except json.JSONDecodeError:
                parsed_in = {"raw": payload_raw}
            if not isinstance(parsed_in, dict):
                parsed_in = {"value": parsed_in}
            parsed_in.setdefault("timestamp_ms", int(time.time() * 1000))
            if endpoint_id == "marshal_pause":
                parsed_in.setdefault("action", "toggle")
            IoDiscoveryRegistry.publish_input_event(
                self._mqtt_service,
                MODULE_ID,
                device.device_id,
                endpoint_id,
                parsed_in,
            )
            return

    @staticmethod
    def _extract_state(endpoint_id: str, payload: Any) -> str:
        if isinstance(payload, dict):
            if endpoint_id == "track_power" and "power" in payload:
                return "on" if bool(payload["power"]) else "off"
            if "state" in payload:
                return str(payload["state"]).strip().lower()
        return str(payload).strip().lower() or "off"

    # ------------------------------------------------------------------
    # Repository Mutation Wrappers (keep manifests & UI in sync)
    # ------------------------------------------------------------------
    def add_device(self, name: str, topic_prefix: str) -> Esp32DeviceRecord:
        """Add a real MQTT-bridged ESP32 device and publish its manifest if running."""
        record = self._repository.add_device(name, topic_prefix, enabled=True, is_virtual=False)
        self.sync_manifests()
        self.devices_changed.emit()
        self._emit_status()
        return record

    def add_virtual_device(self, name: str | None = None) -> Esp32DeviceRecord:
        """Add a virtual ESP32 device and publish its manifest if running."""
        record = self._repository.add_virtual_device(name=name)
        self.sync_manifests()
        self.devices_changed.emit()
        self._emit_status()
        return record

    def rename_device(self, device_id: str, new_name: str) -> bool:
        """Rename a configured ESP32 device and republish its manifest."""
        updated = self._repository.update_device_name(device_id, new_name)
        if updated:
            self.sync_manifests()
            self.devices_changed.emit()
        return updated

    def set_device_enabled(self, device_id: str, enabled: bool) -> bool:
        """Enable or disable a configured ESP32 device and publish/clear its manifest."""
        updated = self._repository.set_device_enabled(device_id, enabled)
        if updated:
            self.sync_manifests()
            self.devices_changed.emit()
            self._emit_status()
        return updated

    def remove_device(self, device_id: str) -> bool:
        """Remove a configured ESP32 device and clear its retained discovery manifest."""
        removed = self._repository.remove_device(device_id)
        if removed:
            if device_id in self._published_device_ids and self._mqtt_service.is_connected:
                IoDiscoveryRegistry.clear_device_manifest(self._mqtt_service, MODULE_ID, device_id)
                self._published_device_ids.discard(device_id)
            self.devices_changed.emit()
            self._emit_status()
        return removed

    def shutdown(self) -> None:
        """Cleanly unsubscribe, disconnect signals, and clear retained manifests."""
        self.stop_service()
        if self._event_bus is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._event_bus.mqtt_status_changed.disconnect(self._on_mqtt_status_changed)
            self._event_bus = None
        with contextlib.suppress(RuntimeError, TypeError):
            self._mqtt_service.message_received.disconnect(self._on_mqtt_message)
