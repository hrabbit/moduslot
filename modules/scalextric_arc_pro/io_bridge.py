"""MQTT I/O Discovery manifest builder and event/command bridge for Scalextric ARC PRO."""

from __future__ import annotations

import json
from typing import Any

from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
)
from moduslot.services.mqtt_service import MqttService

ARC_PRO_MODULE_ID = "scalextric_arc_pro"
ARC_PRO_COMMAND_PREFIX = f"{IO_COMMAND_PREFIX}/{ARC_PRO_MODULE_ID}/"
ARC_PRO_COMMAND_WILDCARD = f"{IO_COMMAND_PREFIX}/{ARC_PRO_MODULE_ID}/#"


def build_arc_pro_manifest(device: dict[str, Any], *, online: bool = True) -> IoDeviceManifest:
    """Build an ``IoDeviceManifest`` for a configured Scalextric ARC PRO powerbase."""
    device_id = str(device["id"]).strip()
    device_name = str(device.get("name", "")).strip() or device_id
    is_virtual = bool(device.get("is_virtual", False))
    return IoDeviceManifest(
        module_id=ARC_PRO_MODULE_ID,
        device_id=device_id,
        device_name=device_name,
        hardware_type=f"{ARC_PRO_MODULE_ID}_virtual" if is_virtual else ARC_PRO_MODULE_ID,
        online=online,
        endpoints=[
            IoEndpoint(
                endpoint_id="optical_lane_1",
                label="Optical Lap Sensor — Lane 1",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="optical_lane_2",
                label="Optical Lap Sensor — Lane 2",
                direction="input",
                kind="trigger",
            ),
            IoEndpoint(
                endpoint_id="track_power",
                label="Track Power Relay",
                direction="output",
                kind="relay",
                commands=["on", "off"],
            ),
        ],
    )


def publish_arc_pro_lap_event(
    mqtt_service: MqttService | None,
    *,
    device_id: str,
    lane_id: int,
    lap_time_ms: int,
    timestamp_s: float,
) -> bool:
    """Publish a normalized MQTT I/O input event for an ARC PRO optical lap trigger."""
    if mqtt_service is None or not getattr(mqtt_service, "is_connected", False):
        return False
    return IoDiscoveryRegistry.publish_input_event(
        mqtt_service,
        ARC_PRO_MODULE_ID,
        device_id,
        f"optical_lane_{int(lane_id)}",
        {
            "lane": int(lane_id),
            "lap_time_ms": int(lap_time_ms),
            "timestamp_ms": int(timestamp_s * 1000),
        },
    )


def parse_track_power_command(payload_str: str) -> bool | None:
    """Parse ``{"state": "on"|"off"}`` or ``{"power": true|false}`` into a boolean."""
    cleaned = payload_str.strip()
    if not cleaned:
        return None
    try:
        raw = json.loads(cleaned)
    except json.JSONDecodeError:
        lowered = cleaned.lower()
        if lowered in {"on", "true", "1"}:
            return True
        if lowered in {"off", "false", "0"}:
            return False
        return None

    if not isinstance(raw, dict):
        return None
    if "power" in raw:
        return bool(raw["power"])
    if "state" in raw:
        state = str(raw["state"]).strip().lower()
        if state in {"on", "true", "1"}:
            return True
        if state in {"off", "false", "0"}:
            return False
    return None
