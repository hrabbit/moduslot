"""Decoupled background MQTT engine simulating an ESP32 track controller."""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any

from PySide6.QtCore import QObject, Signal

from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
)
from moduslot.modules.base import BaseEngine
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

SIMULATOR_MODULE_ID = "iosimulator"
SIMULATOR_DEVICE_ID = "esp32_sim_01"
SIMULATOR_DEVICE_NAME = "ESP32 Track Controller (Sim)"
SIMULATOR_HARDWARE_TYPE = "esp32_sim"
SIMULATOR_COMMAND_WILDCARD = f"{IO_COMMAND_PREFIX}/{SIMULATOR_MODULE_ID}/{SIMULATOR_DEVICE_ID}/#"

VALID_GANTRY_STATES: tuple[str, ...] = (
    "off",
    "red_1",
    "red_2",
    "red_3",
    "red_4",
    "red_5",
    "green",
    "yellow",
)
VALID_FLAG_STATES: tuple[str, ...] = ("off", "green", "yellow", "red", "blue")


def build_simulator_manifest(*, online: bool = True) -> IoDeviceManifest:
    """Construct the canonical ``IoDeviceManifest`` for ``esp32_sim_01``."""
    return IoDeviceManifest(
        module_id=SIMULATOR_MODULE_ID,
        device_id=SIMULATOR_DEVICE_ID,
        device_name=SIMULATOR_DEVICE_NAME,
        hardware_type=SIMULATOR_HARDWARE_TYPE,
        online=online,
        endpoints=[
            IoEndpoint("sf_lane_1", "Start/Finish Lane 1", "input", "trigger"),
            IoEndpoint("sf_lane_2", "Start/Finish Lane 2", "input", "trigger"),
            IoEndpoint("sector_1_all", "Sector 1 Gate", "input", "trigger"),
            IoEndpoint("sector_2_all", "Sector 2 Gate", "input", "trigger"),
            IoEndpoint("pit_entry", "Pit Entry", "input", "trigger"),
            IoEndpoint("pit_exit", "Pit Exit", "input", "trigger"),
            IoEndpoint(
                "start_gantry",
                "Start Gantry Lights",
                "output",
                "lights",
                list(VALID_GANTRY_STATES),
            ),
            IoEndpoint(
                "sector_flag",
                "Sector Flag LED",
                "output",
                "lights",
                list(VALID_FLAG_STATES),
            ),
            IoEndpoint(
                "track_power",
                "Track Power Relay",
                "output",
                "relay",
                ["on", "off"],
            ),
        ],
    )


class IoSimulatorEngine(BaseEngine):
    """Reactive MQTT I/O engine simulating an ESP32 track controller without GUI widgets."""

    mqtt_connection_changed = Signal(bool)
    start_gantry_changed = Signal(str)
    sector_flag_changed = Signal(str)
    track_power_changed = Signal(bool)
    traffic_logged = Signal(str)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service: MqttService = (
            mqtt_service if mqtt_service is not None else get_mqtt_service()
        )
        self._signals_bound = False
        self._announced = False
        self.start_gantry_state: str = "off"
        self.sector_flag_state: str = "off"
        self.track_power_on: bool = False

    @property
    def mqtt_service(self) -> MqttService:
        """Return the active ``MqttService`` used by the simulator."""
        return self._mqtt_service

    @property
    def is_mqtt_connected(self) -> bool:
        """Return True when the bound ``MqttService`` is currently connected."""
        return bool(self._mqtt_service.is_connected)

    def bind_mqtt_lifecycle(self, event_bus: EventBus) -> None:
        """Connect reactive MQTT status and command message listeners."""
        if not self._signals_bound:
            event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
            self._mqtt_service.message_received.connect(self._on_mqtt_message)
            self._signals_bound = True
        if self._mqtt_service.is_connected:
            self._on_mqtt_connected()
        else:
            self.mqtt_connection_changed.emit(False)

    def _on_mqtt_status_changed(self, status: str) -> None:
        if status == "connected":
            self._on_mqtt_connected()
        elif status in {"disconnected", "offline", "error"}:
            self._announced = False
            self.mqtt_connection_changed.emit(False)

    def _on_mqtt_connected(self) -> None:
        if not self._mqtt_service.is_connected:
            return
        self._mqtt_service.subscribe(SIMULATOR_COMMAND_WILDCARD)
        self.reannounce_discovery()
        self.mqtt_connection_changed.emit(True)

    def reannounce_discovery(self) -> bool:
        """Publish the retained ESP32 simulator discovery manifest if MQTT is connected."""
        if not self._mqtt_service.is_connected:
            return False
        manifest = build_simulator_manifest(online=True)
        ok = IoDiscoveryRegistry.publish_device_manifest(self._mqtt_service, manifest)
        if ok:
            self._announced = True
            self.traffic_logged.emit(
                f"PUB [retain] moduslot/io/discovery/{SIMULATOR_MODULE_ID}/{SIMULATOR_DEVICE_ID}"
            )
        return ok

    def trigger_sensor(self, endpoint_id: str) -> bool:
        """Publish a simulated sensor trigger event on ``endpoint_id``."""
        if not self._mqtt_service.is_connected:
            self.traffic_logged.emit(f"SKIP {endpoint_id} (MQTT offline)")
            return False
        payload: dict[str, Any] = {"timestamp_ms": int(time.time() * 1000)}
        if endpoint_id == "sf_lane_1":
            payload["lane"] = 1
        elif endpoint_id == "sf_lane_2":
            payload["lane"] = 2
        ok = IoDiscoveryRegistry.publish_input_event(
            self._mqtt_service,
            SIMULATOR_MODULE_ID,
            SIMULATOR_DEVICE_ID,
            endpoint_id,
            payload,
        )
        if ok:
            self.traffic_logged.emit(
                f"PUB moduslot/io/event/{SIMULATOR_MODULE_ID}/{SIMULATOR_DEVICE_ID}/"
                f"{endpoint_id} {json.dumps(payload)}"
            )
        return ok

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        prefix = f"{IO_COMMAND_PREFIX}/{SIMULATOR_MODULE_ID}/{SIMULATOR_DEVICE_ID}/"
        if not message.topic.startswith(prefix):
            return
        ep_id = message.topic[len(prefix) :].strip()
        self.traffic_logged.emit(f"RX {message.topic} {message.payload}")
        try:
            payload = json.loads(message.payload) if message.payload.strip() else {}
        except json.JSONDecodeError:
            payload = {"state": message.payload.strip()}
        if not isinstance(payload, dict):
            payload = {"state": str(payload)}
        self.apply_output_command(ep_id, payload)

    def apply_output_command(self, endpoint_id: str, payload: dict[str, Any]) -> bool:
        """Apply an incoming command payload to virtual output state and emit signals."""
        if endpoint_id == "start_gantry":
            state = str(payload.get("state", "off")).strip().lower()
            if state in VALID_GANTRY_STATES:
                self.start_gantry_state = state
                self.start_gantry_changed.emit(state)
                return True
            return False

        if endpoint_id == "sector_flag":
            state = str(payload.get("state", "off")).strip().lower()
            if state in VALID_FLAG_STATES:
                self.sector_flag_state = state
                self.sector_flag_changed.emit(state)
                return True
            return False

        if endpoint_id == "track_power":
            if "power" in payload:
                power_on = bool(payload["power"])
            else:
                power_on = str(payload.get("state", "off")).strip().lower() in {"on", "true", "1"}
            self.track_power_on = power_on
            self.track_power_changed.emit(power_on)
            return True

        return False

    def clear_discovery(self) -> bool:
        """Clear the retained discovery manifest when MQTT is connected."""
        if not self._mqtt_service.is_connected:
            self._announced = False
            return False
        ok = IoDiscoveryRegistry.clear_device_manifest(
            self._mqtt_service,
            SIMULATOR_MODULE_ID,
            SIMULATOR_DEVICE_ID,
        )
        self._announced = False
        return ok

    def teardown(self) -> None:
        """Clear retained discovery manifest, disconnect listeners, and tear down engine."""
        self.clear_discovery()
        if self._signals_bound:
            if self._event_bus is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    self._event_bus.mqtt_status_changed.disconnect(self._on_mqtt_status_changed)
            with contextlib.suppress(RuntimeError, TypeError):
                self._mqtt_service.message_received.disconnect(self._on_mqtt_message)
            self._signals_bound = False
        super().teardown()
