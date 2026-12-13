"""Generic MQTT I/O Discovery contract and registry for ModuSlot hardware bridges."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from PySide6.QtCore import QObject, Signal

from moduslot.core.logger import get_logger
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

_logger = get_logger("core.io_discovery")

IO_DISCOVERY_PREFIX = "moduslot/io/discovery"
IO_EVENT_PREFIX = "moduslot/io/event"
IO_COMMAND_PREFIX = "moduslot/io/command"

IO_DISCOVERY_WILDCARD = f"{IO_DISCOVERY_PREFIX}/#"
IO_EVENT_WILDCARD = f"{IO_EVENT_PREFIX}/#"

VALID_INPUT_KINDS: tuple[str, ...] = ("trigger",)
VALID_OUTPUT_KINDS: tuple[str, ...] = (
    "lights",
    "relay",
    "race_control",
    "car_control",
    "display",
)
VALID_RACE_CONTROL_COMMANDS: tuple[str, ...] = ("start", "pause", "reset")
VALID_CAR_CONTROL_COMMANDS: tuple[str, ...] = (
    "set_speed",
    "set_brake",
    "set_fuel",
    "set_power_limit",
)
VALID_DISPLAY_COMMANDS: tuple[str, ...] = ("set_pos", "set_lap", "clear")


def build_lane_input_payload(
    lane: int,
    *,
    timestamp_ms: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a standardized lane-based input event payload."""
    payload: dict[str, Any] = {
        "lane": int(lane),
        "timestamp_ms": int(timestamp_ms if timestamp_ms is not None else time.time() * 1000),
    }
    payload.update(extra)
    return payload


def build_address_input_payload(
    address: int,
    *,
    sector: int | None = None,
    timestamp_ms: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build a standardized digital address-based input event payload (address ``0..7``)."""
    addr = int(address)
    if not 0 <= addr <= 7:
        msg = f"Digital car address must be in 0..7, got {addr}"
        raise ValueError(msg)
    payload: dict[str, Any] = {
        "address": addr,
        "timestamp_ms": int(timestamp_ms if timestamp_ms is not None else time.time() * 1000),
    }
    if sector is not None:
        payload["sector"] = int(sector)
    payload.update(extra)
    return payload


def validate_output_command_payload(
    payload: dict[str, Any],
    *,
    kind: str | None = None,
) -> bool:
    """Validate simple state/power or parameterized JSON command payloads for outputs."""
    if not isinstance(payload, dict) or not payload:
        return False
    if kind == "car_control":
        cmd = str(payload.get("command", "")).strip().lower()
        return cmd in VALID_CAR_CONTROL_COMMANDS and ("address" in payload or "lane" in payload)
    if kind == "display":
        cmd = str(payload.get("command", "")).strip().lower()
        return cmd in VALID_DISPLAY_COMMANDS
    if kind == "race_control":
        cmd = str(payload.get("command", payload.get("state", ""))).strip().lower()
        return cmd in VALID_RACE_CONTROL_COMMANDS or bool(cmd)
    return any(key in payload for key in ("state", "power", "command")) or bool(payload)


def endpoint_key(module_id: str, device_id: str, endpoint_id: str) -> str:
    """Return the canonical ``'<module_id>/<device_id>/<endpoint_id>'`` endpoint key."""
    return f"{module_id.strip()}/{device_id.strip()}/{endpoint_id.strip()}"


def discovery_topic(module_id: str, device_id: str) -> str:
    """Return the retained MQTT discovery topic for a device."""
    return f"{IO_DISCOVERY_PREFIX}/{module_id.strip()}/{device_id.strip()}"


def event_topic(module_id: str, device_id: str, endpoint_id: str) -> str:
    """Return the non-retained MQTT input event topic for an endpoint."""
    return f"{IO_EVENT_PREFIX}/{module_id.strip()}/{device_id.strip()}/{endpoint_id.strip()}"


def command_topic(module_id: str, device_id: str, endpoint_id: str) -> str:
    """Return the non-retained MQTT output command topic for an endpoint."""
    return f"{IO_COMMAND_PREFIX}/{module_id.strip()}/{device_id.strip()}/{endpoint_id.strip()}"


@dataclass(slots=True)
class IoEndpoint:
    """Descriptor for a single logical input sensor or output actuator on a device.

    Standardized ``kind`` values:
      * Inputs: ``"trigger"`` (lap/sector/pit/speed trap; lane-based events emit
        ``{"lane": int, "timestamp_ms": int}`` and digital address-based events emit
        ``{"address": int, "sector": int, "timestamp_ms": int}`` where ``address`` is
        ``0..7`` with ``6`` = autonomous car and ``7`` = pace car).
      * Outputs: ``"lights"``, ``"relay"``, ``"race_control"``, ``"car_control"``,
        and ``"display"``.
    """

    endpoint_id: str
    label: str
    direction: Literal["input", "output"]
    kind: str = "trigger"
    commands: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize endpoint metadata to a JSON-compatible dictionary."""
        return {
            "endpoint_id": self.endpoint_id,
            "label": self.label,
            "direction": self.direction,
            "kind": self.kind,
            "commands": list(self.commands),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IoEndpoint | None:
        """Deserialize an ``IoEndpoint`` from a manifest entry, or ``None`` if invalid."""
        ep_id = str(data.get("endpoint_id", "")).strip()
        label = str(data.get("label", "")).strip() or ep_id
        direction = str(data.get("direction", "")).strip().lower()
        if not ep_id or direction not in {"input", "output"}:
            return None
        kind = str(data.get("kind", "trigger")).strip() or "trigger"
        raw_cmds = data.get("commands", [])
        commands = (
            [str(c).strip() for c in raw_cmds if str(c).strip()]
            if isinstance(raw_cmds, list)
            else []
        )
        typed_direction: Literal["input", "output"] = "input" if direction == "input" else "output"
        return cls(
            endpoint_id=ep_id,
            label=label,
            direction=typed_direction,
            kind=kind,
            commands=commands,
        )


@dataclass(slots=True)
class IoDeviceManifest:
    """Retained discovery manifest advertised by a hardware bridge or microcontroller."""

    module_id: str
    device_id: str
    device_name: str
    hardware_type: str
    online: bool = True
    endpoints: list[IoEndpoint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this device manifest to a JSON-compatible dictionary."""
        return {
            "module_id": self.module_id,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "hardware_type": self.hardware_type,
            "online": bool(self.online),
            "endpoints": [ep.to_dict() for ep in self.endpoints],
        }

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        fallback_module_id: str = "",
        fallback_device_id: str = "",
    ) -> IoDeviceManifest | None:
        """Deserialize an ``IoDeviceManifest`` from JSON payload data."""
        module_id = str(data.get("module_id", fallback_module_id)).strip()
        device_id = str(data.get("device_id", fallback_device_id)).strip()
        if not module_id or not device_id:
            return None
        device_name = str(data.get("device_name", "")).strip() or device_id
        hardware_type = str(data.get("hardware_type", "generic")).strip() or "generic"
        online = bool(data.get("online", True))
        raw_endpoints = data.get("endpoints", [])
        endpoints: list[IoEndpoint] = []
        if isinstance(raw_endpoints, list):
            for entry in raw_endpoints:
                if isinstance(entry, dict):
                    ep = IoEndpoint.from_dict(entry)
                    if ep is not None:
                        endpoints.append(ep)
        return cls(
            module_id=module_id,
            device_id=device_id,
            device_name=device_name,
            hardware_type=hardware_type,
            online=online,
            endpoints=endpoints,
        )


@dataclass(slots=True)
class TrackIoBinding:
    """Zero-knowledge binding linking a discovered I/O endpoint to a track layout marker."""

    bound_endpoint: str
    marker_label: str
    role: str
    part_number: str
    part_name: str
    instance_id: str
    slot_label: str
    offset_mm: float


class IoDiscoveryRegistry(QObject):
    """Tracks discovered MQTT I/O devices, active track bindings, and incoming sensor events."""

    devices_changed = Signal()
    io_event_received = Signal(str, dict)
    track_bindings_changed = Signal()

    def __init__(
        self,
        event_bus: EventBus | None = None,
        mqtt_service: MqttService | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._devices: dict[tuple[str, str], IoDeviceManifest] = {}
        self._active_track_name: str = ""
        self._active_track_bindings: list[TrackIoBinding] = []

        self._event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
        self._mqtt_service.message_received.connect(self._on_mqtt_message)

        if self._mqtt_service.is_connected:
            self._subscribe_topics()

    def _subscribe_topics(self) -> None:
        if not self._mqtt_service.is_connected:
            return
        self._mqtt_service.subscribe(IO_DISCOVERY_WILDCARD)
        self._mqtt_service.subscribe(IO_EVENT_WILDCARD)

    def _on_mqtt_status_changed(self, status: str) -> None:
        if status == "connected":
            self._subscribe_topics()
        elif status in {"disconnected", "offline", "error"} and self._devices:
            self._devices.clear()
            self.devices_changed.emit()

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        topic = message.topic.strip()
        if topic.startswith(f"{IO_DISCOVERY_PREFIX}/"):
            self._handle_discovery_message(topic, message.payload)
        elif topic.startswith(f"{IO_EVENT_PREFIX}/"):
            self._handle_event_message(topic, message.payload)

    def _handle_discovery_message(self, topic: str, payload: str) -> None:
        parts = topic[len(IO_DISCOVERY_PREFIX) + 1 :].split("/")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return
        module_id, device_id = parts
        device_key = (module_id, device_id)

        cleaned = payload.strip()
        if not cleaned:
            if device_key in self._devices:
                del self._devices[device_key]
                self.devices_changed.emit()
            return

        try:
            raw = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            _logger.warning("Ignoring malformed IO discovery JSON on %s: %s", topic, exc)
            return

        if not isinstance(raw, dict):
            return

        manifest = IoDeviceManifest.from_dict(
            raw,
            fallback_module_id=module_id,
            fallback_device_id=device_id,
        )
        if manifest is None:
            return

        self._devices[device_key] = manifest
        self.devices_changed.emit()

    def _handle_event_message(self, topic: str, payload: str) -> None:
        parts = topic[len(IO_EVENT_PREFIX) + 1 :].split("/")
        if len(parts) != 3 or not all(parts):
            return
        key = endpoint_key(parts[0], parts[1], parts[2])
        cleaned = payload.strip()
        if not cleaned:
            parsed: dict[str, Any] = {}
        else:
            try:
                loaded = json.loads(cleaned)
                parsed = loaded if isinstance(loaded, dict) else {"value": loaded}
            except json.JSONDecodeError:
                parsed = {"raw": cleaned}
        self.io_event_received.emit(key, parsed)

    def list_devices(self, online_only: bool = True) -> list[IoDeviceManifest]:
        """Return discovered device manifests sorted deterministically."""
        devices = [
            manifest for manifest in self._devices.values() if (manifest.online or not online_only)
        ]
        return sorted(devices, key=lambda m: (m.device_name.lower(), m.module_id, m.device_id))

    def list_endpoints(
        self,
        direction: str | None = None,
        *,
        online_only: bool = True,
    ) -> list[tuple[IoDeviceManifest, IoEndpoint, str]]:
        """Return ``(manifest, endpoint, endpoint_key)`` tuples filtered by optional direction."""
        results: list[tuple[IoDeviceManifest, IoEndpoint, str]] = []
        for manifest in self.list_devices(online_only=online_only):
            for ep in manifest.endpoints:
                if direction is not None and ep.direction != direction:
                    continue
                key = endpoint_key(manifest.module_id, manifest.device_id, ep.endpoint_id)
                results.append((manifest, ep, key))
        return results

    def get_endpoint(self, key: str) -> tuple[IoDeviceManifest, IoEndpoint] | None:
        """Look up ``(manifest, endpoint)`` for a canonical ``endpoint_key``."""
        parts = key.strip().split("/")
        if len(parts) != 3:
            return None
        manifest = self._devices.get((parts[0], parts[1]))
        if manifest is None:
            return None
        for ep in manifest.endpoints:
            if ep.endpoint_id == parts[2]:
                return manifest, ep
        return None

    def clear(self) -> None:
        """Clear all cached discovered devices."""
        if self._devices:
            self._devices.clear()
            self.devices_changed.emit()

    def update_active_track_bindings(
        self,
        track_name: str,
        bindings: list[TrackIoBinding],
    ) -> None:
        """Publish active-track I/O bindings for zero-knowledge consumers."""
        cleaned_name = str(track_name).strip()
        cleaned_bindings = [b for b in bindings if b.bound_endpoint.strip()]
        if (
            cleaned_name == self._active_track_name
            and cleaned_bindings == self._active_track_bindings
        ):
            return
        self._active_track_name = cleaned_name
        self._active_track_bindings = cleaned_bindings
        self.track_bindings_changed.emit()

    def clear_active_track_bindings(self) -> None:
        """Clear all active-track I/O bindings when a track closes or deactivates."""
        if not self._active_track_name and not self._active_track_bindings:
            return
        self._active_track_name = ""
        self._active_track_bindings = []
        self.track_bindings_changed.emit()

    def get_active_track_bindings(self) -> tuple[str, list[TrackIoBinding]]:
        """Return ``(track_name, bindings)`` for the currently active track layout."""
        return (self._active_track_name, list(self._active_track_bindings))

    def get_bindings_for_endpoint(self, key: str) -> list[TrackIoBinding]:
        """Return all active-track bindings targeting canonical endpoint ``key``."""
        target = key.strip()
        if not target:
            return []
        return [b for b in self._active_track_bindings if b.bound_endpoint.strip() == target]

    @staticmethod
    def publish_device_manifest(
        mqtt_service: MqttService,
        manifest: IoDeviceManifest,
    ) -> bool:
        """Publish a retained discovery manifest when ``mqtt_service`` is connected."""
        if not mqtt_service.is_connected:
            return False
        topic = discovery_topic(manifest.module_id, manifest.device_id)
        return mqtt_service.publish(topic, json.dumps(manifest.to_dict()), qos=0, retain=True)

    @staticmethod
    def clear_device_manifest(
        mqtt_service: MqttService,
        module_id: str,
        device_id: str,
    ) -> bool:
        """Clear a retained discovery manifest by publishing an empty retained payload."""
        if not mqtt_service.is_connected:
            return False
        topic = discovery_topic(module_id, device_id)
        return mqtt_service.publish(topic, "", qos=0, retain=True)

    @staticmethod
    def publish_input_event(
        mqtt_service: MqttService,
        module_id: str,
        device_id: str,
        endpoint_id: str,
        payload: dict[str, Any],
    ) -> bool:
        """Publish a non-retained sensor input event when ``mqtt_service`` is connected."""
        if not mqtt_service.is_connected:
            return False
        topic = event_topic(module_id, device_id, endpoint_id)
        return mqtt_service.publish(topic, json.dumps(payload), qos=0, retain=False)

    @staticmethod
    def send_output_command(
        mqtt_service: MqttService,
        key: str,
        payload: dict[str, Any],
    ) -> bool:
        """Publish a non-retained actuator command for canonical endpoint ``key``.

        Supports both simple state/power payloads (``{"state": "green"}``,
        ``{"power": true}``) and parameterized JSON commands (``{"command": "set_speed",
        "address": 0, "value": 10}``).
        """
        if not mqtt_service.is_connected:
            return False
        if not isinstance(payload, dict) or not payload:
            _logger.warning("Invalid IO output command payload for %r: %r", key, payload)
            return False
        parts = key.strip().split("/")
        if len(parts) != 3 or not all(parts):
            _logger.warning("Invalid IO endpoint key for output command: %r", key)
            return False
        topic = command_topic(parts[0], parts[1], parts[2])
        return mqtt_service.publish(topic, json.dumps(payload), qos=0, retain=False)


_IO_REGISTRY: IoDiscoveryRegistry | None = None


def get_io_registry() -> IoDiscoveryRegistry:
    """Return the process-wide ``IoDiscoveryRegistry`` singleton."""
    global _IO_REGISTRY
    if _IO_REGISTRY is None:
        _IO_REGISTRY = IoDiscoveryRegistry()
    return _IO_REGISTRY


def reset_io_registry() -> None:
    """Reset the process-wide ``IoDiscoveryRegistry`` singleton (primarily for tests)."""
    global _IO_REGISTRY
    _IO_REGISTRY = None
