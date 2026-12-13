"""Standardized IoDiscoveryRegistry manifest builder and command dispatcher for Carrera Digital."""

from __future__ import annotations

from typing import Any

from modules.carrera_digital.storage import MODULE_ID, CarreraDeviceRecord
from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
)
from moduslot.services.mqtt_service import MqttService

CARRERA_COMMAND_WILDCARD = f"{IO_COMMAND_PREFIX}/{MODULE_ID}/#"

SECTOR_TO_ENDPOINT: dict[int, str] = {
    1: "sf_gate",
    2: "check_lane_1",
    3: "check_lane_2",
}


def build_carrera_device_manifest(device: CarreraDeviceRecord) -> IoDeviceManifest:
    """Build the canonical ``IoDeviceManifest`` for a configured Carrera Control Unit."""
    return IoDeviceManifest(
        module_id=MODULE_ID,
        device_id=device.id,
        device_name=device.name,
        hardware_type=MODULE_ID,
        online=bool(device.enabled),
        endpoints=[
            IoEndpoint(
                endpoint_id="sf_gate",
                label="Start / Finish Gate (Sector 1)",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="check_lane_1",
                label="Check Lane 1 (Sector 2)",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="check_lane_2",
                label="Check Lane 2 (Sector 3)",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="pit_entry",
                label="Pit Lane Entry",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="pit_exit",
                label="Pit Lane Exit",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="start_lights",
                label="Start Lights",
                direction="output",
                kind="lights",
                commands=["start", "reset"],
            ),
            IoEndpoint(
                endpoint_id="race_control",
                label="Race Control",
                direction="output",
                kind="race_control",
                commands=["start", "pause", "reset"],
            ),
            IoEndpoint(
                endpoint_id="car_control",
                label="Car Control",
                direction="output",
                kind="car_control",
                commands=["set_speed", "set_brake", "set_fuel"],
            ),
            IoEndpoint(
                endpoint_id="position_tower",
                label="Position Tower",
                direction="output",
                kind="display",
                commands=["set_pos", "set_lap", "clear"],
            ),
        ],
    )


def publish_carrera_manifest(
    mqtt_service: MqttService,
    device: CarreraDeviceRecord,
) -> bool:
    """Publish a retained discovery manifest for ``device`` when MQTT is connected."""
    manifest = build_carrera_device_manifest(device)
    return IoDiscoveryRegistry.publish_device_manifest(mqtt_service, manifest)


def clear_carrera_manifest(mqtt_service: MqttService, device_id: str) -> bool:
    """Clear the retained discovery manifest for ``device_id``."""
    return IoDiscoveryRegistry.clear_device_manifest(mqtt_service, MODULE_ID, device_id)


def dispatch_carrera_output_command(
    service: Any,
    device_id: str,
    endpoint_id: str,
    payload: dict[str, Any],
) -> bool:
    """Route a standardized ``moduslot/io/command/carrera_digital/...`` payload to ``service``."""
    ep = endpoint_id.strip().lower()
    cmd = str(payload.get("command", payload.get("state", ""))).strip().lower()

    if ep == "start_lights":
        if cmd == "start":
            return bool(service.start_sequence(device_id))
        if cmd == "reset":
            return bool(service.reset_timer(device_id))
        return False

    if ep == "race_control":
        if cmd == "start":
            return bool(service.start_sequence(device_id))
        if cmd == "pause":
            return bool(service.press_button(device_id, service.PACE_CAR_ESC_BUTTON_ID))
        if cmd == "reset":
            return bool(service.reset_timer(device_id))
        return False

    if ep == "car_control":
        if "address" not in payload or "value" not in payload:
            return False
        address = int(payload["address"])
        value = int(payload["value"])
        if cmd == "set_speed":
            return bool(service.set_speed(device_id, address, value))
        if cmd == "set_brake":
            return bool(service.set_brake(device_id, address, value))
        if cmd == "set_fuel":
            return bool(service.set_fuel(device_id, address, value))
        return False

    if ep == "position_tower":
        if cmd == "set_pos":
            if "address" not in payload or "position" not in payload:
                return False
            return bool(
                service.set_position(device_id, int(payload["address"]), int(payload["position"]))
            )
        if cmd == "set_lap":
            if "value" not in payload:
                return False
            return bool(service.set_lap(device_id, int(payload["value"])))
        if cmd == "clear":
            return bool(service.clear_position(device_id))
        return False

    return False
