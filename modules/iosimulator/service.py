"""Decoupled background Message service (MQTT) engine for the dynamic IO Simulator."""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any

from PySide6.QtCore import QObject, Signal

from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDiscoveryRegistry,
    endpoint_key,
    event_topic,
)
from moduslot.modules.base import BaseEngine
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

SIMULATOR_MODULE_ID = "iosimulator"
IO_COMMAND_WILDCARD = f"{IO_COMMAND_PREFIX}/#"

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


class IoSimulatorEngine(BaseEngine):
    """Reactive Message service (MQTT) engine for simulating inputs and monitoring outputs."""

    mqtt_connection_changed = Signal(bool)
    output_command_received = Signal(str, str)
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
        self._subscribed = False
        self._output_states: dict[str, str] = {}

    @property
    def mqtt_service(self) -> MqttService:
        """Return the active ``MqttService`` used by the simulator."""
        return self._mqtt_service

    @property
    def is_mqtt_connected(self) -> bool:
        """Return True when the bound ``MqttService`` is currently connected."""
        return bool(self._mqtt_service.is_connected)

    def get_output_state(self, key: str) -> str:
        """Return the last recorded output state for canonical endpoint ``key``."""
        return self._output_states.get(key.strip(), "off")

    def bind_mqtt_lifecycle(self, event_bus: EventBus) -> None:
        """Connect reactive Message service status and inbound command listeners."""
        self._event_bus = event_bus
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
            self._subscribed = False
            self.mqtt_connection_changed.emit(False)

    def _on_mqtt_connected(self) -> None:
        if not self._mqtt_service.is_connected:
            return
        if not self._subscribed:
            self._mqtt_service.subscribe(IO_COMMAND_WILDCARD)
            self._subscribed = True
        self.mqtt_connection_changed.emit(True)

    def trigger_endpoint(
        self,
        module_id: str,
        device_id: str,
        endpoint_id: str,
        *,
        extra_payload: dict[str, Any] | None = None,
    ) -> bool:
        """Publish a simulated sensor trigger event for any registered device endpoint."""
        topic = event_topic(module_id, device_id, endpoint_id)
        if not self._mqtt_service.is_connected:
            self.traffic_logged.emit(f"[SIM SKIP] {topic} (Message service offline)")
            return False
        payload: dict[str, Any] = {
            "timestamp_ms": int(time.time() * 1000),
            "simulated": True,
            "source": SIMULATOR_MODULE_ID,
        }
        has_address = isinstance(extra_payload, dict) and "address" in extra_payload
        if not has_address:
            if endpoint_id.endswith("_1"):
                payload["lane"] = 1
            elif endpoint_id.endswith("_2"):
                payload["lane"] = 2
        if extra_payload:
            payload.update(extra_payload)
        ok = IoDiscoveryRegistry.publish_input_event(
            self._mqtt_service,
            module_id,
            device_id,
            endpoint_id,
            payload,
        )
        if ok:
            self.traffic_logged.emit(f"[SIM ->] {topic} {json.dumps(payload)}")
        return ok

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        prefix = f"{IO_COMMAND_PREFIX}/"
        topic = message.topic.strip()
        if not topic.startswith(prefix):
            return
        parts = topic[len(prefix) :].split("/")
        if len(parts) != 3 or not all(parts):
            return
        ep_key = endpoint_key(parts[0], parts[1], parts[2])
        self.traffic_logged.emit(f"[CMD <-] {topic} {message.payload}")
        try:
            payload = json.loads(message.payload) if message.payload.strip() else {}
        except json.JSONDecodeError:
            payload = {"state": message.payload.strip()}
        state = self._normalize_output_state(parts[2], payload)
        self._output_states[ep_key] = state
        self.output_command_received.emit(ep_key, state)

    @staticmethod
    def _normalize_output_state(endpoint_id: str, payload: Any) -> str:
        if isinstance(payload, dict):
            if endpoint_id == "track_power" and "power" in payload:
                return "on" if bool(payload["power"]) else "off"
            if "command" in payload:
                cmd = str(payload.get("command", "")).strip().lower()
                if cmd == "start":
                    return "start_seq"
                if cmd == "pause":
                    return "paused"
                if cmd == "reset":
                    return "reset"
                if cmd in {"set_speed", "set_brake", "set_fuel", "set_power_limit"}:
                    target = (
                        f"addr={payload['address']}"
                        if "address" in payload
                        else f"lane={payload.get('lane', '?')}"
                    )
                    val = payload.get("value", "?")
                    return f"{cmd} ({target}, val={val})"
                if cmd == "set_pos":
                    return (
                        f"pos addr={payload.get('address', '?')} -> P{payload.get('position', '?')}"
                    )
                if cmd == "set_lap":
                    return f"lap {payload.get('value', '?')}"
                if cmd == "clear":
                    return "cleared"
                return cmd or "idle"
            if "state" in payload:
                return str(payload["state"]).strip().lower() or "off"
        return str(payload).strip().lower() or "off"

    def teardown(self) -> None:
        """Cleanly unsubscribe from command topics and disconnect signals."""
        if self._subscribed and self._mqtt_service.is_connected:
            self._mqtt_service.unsubscribe(IO_COMMAND_WILDCARD)
        self._subscribed = False
        if self._signals_bound:
            if self._event_bus is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    self._event_bus.mqtt_status_changed.disconnect(self._on_mqtt_status_changed)
            with contextlib.suppress(RuntimeError, TypeError):
                self._mqtt_service.message_received.disconnect(self._on_mqtt_message)
            self._signals_bound = False
        super().teardown()
