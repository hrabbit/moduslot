"""Contract tests for standardized IoDiscoveryRegistry digital & analog I/O payloads."""

from __future__ import annotations

import json
from typing import Any

import pytest

from moduslot.core.io_discovery import (
    VALID_CAR_CONTROL_COMMANDS,
    VALID_DISPLAY_COMMANDS,
    VALID_INPUT_KINDS,
    VALID_OUTPUT_KINDS,
    VALID_RACE_CONTROL_COMMANDS,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    build_address_input_payload,
    build_lane_input_payload,
    command_topic,
    endpoint_key,
    validate_output_command_payload,
)


class _StubMqttService:
    def __init__(self, *, connected: bool = True) -> None:
        self.is_connected = connected
        self.published: list[tuple[str, str, int, bool]] = []

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        if not self.is_connected:
            return False
        self.published.append((topic, payload, qos, retain))
        return True


def test_io_manifest_roundtrip_and_standardized_kinds() -> None:
    """IoDeviceManifest preserves digital/analog endpoints and standardized output kinds."""
    assert "trigger" in VALID_INPUT_KINDS
    assert set(VALID_OUTPUT_KINDS) == {"lights", "relay", "race_control", "car_control", "display"}
    assert set(VALID_RACE_CONTROL_COMMANDS) == {"start", "pause", "reset"}
    assert set(VALID_CAR_CONTROL_COMMANDS) == {
        "set_speed",
        "set_brake",
        "set_fuel",
        "set_power_limit",
    }
    assert set(VALID_DISPLAY_COMMANDS) == {"set_pos", "set_lap", "clear"}

    manifest = IoDeviceManifest(
        module_id="carrera_digital",
        device_id="cu_1",
        device_name="Carrera Control Unit",
        hardware_type="carrera_digital",
        online=True,
        endpoints=[
            IoEndpoint(endpoint_id="sf_gate", label="Start/Finish", direction="input"),
            IoEndpoint(
                endpoint_id="race_control",
                label="Race Control",
                direction="output",
                kind="race_control",
                commands=list(VALID_RACE_CONTROL_COMMANDS),
            ),
            IoEndpoint(
                endpoint_id="car_control",
                label="Car Control",
                direction="output",
                kind="car_control",
                commands=list(VALID_CAR_CONTROL_COMMANDS),
            ),
            IoEndpoint(
                endpoint_id="position_tower",
                label="Position Tower",
                direction="output",
                kind="display",
                commands=list(VALID_DISPLAY_COMMANDS),
            ),
        ],
    )
    reloaded = IoDeviceManifest.from_dict(manifest.to_dict())
    assert reloaded is not None
    assert reloaded.module_id == "carrera_digital"
    assert [ep.kind for ep in reloaded.endpoints] == [
        "trigger",
        "race_control",
        "car_control",
        "display",
    ]


def test_standardized_input_payload_helpers() -> None:
    """Lane-based and address-based input payload builders enforce standardized keys."""
    lane_evt = build_lane_input_payload(1, timestamp_ms=12345, simulated=True)
    assert lane_evt == {"lane": 1, "timestamp_ms": 12345, "simulated": True}

    addr_evt = build_address_input_payload(6, sector=1, timestamp_ms=67890)
    assert addr_evt == {"address": 6, "sector": 1, "timestamp_ms": 67890}

    with pytest.raises(ValueError, match="0..7"):
        build_address_input_payload(8, sector=1)


def test_send_output_command_parameterized_payloads() -> None:
    """send_output_command publishes parameterized race_control, car_control, and display JSON."""
    mqtt: Any = _StubMqttService(connected=True)

    payloads = [
        ("race_control", {"command": "start"}),
        ("car_control", {"command": "set_speed", "address": 0, "value": 12}),
        ("display", {"command": "set_pos", "address": 2, "position": 1}),
    ]
    for ep_id, payload in payloads:
        assert validate_output_command_payload(payload, kind=ep_id) is True
        key = endpoint_key("carrera_digital", "cu_1", ep_id)
        assert IoDiscoveryRegistry.send_output_command(mqtt, key, payload) is True
        topic, raw_json, _qos, retain = mqtt.published[-1]
        assert topic == command_topic("carrera_digital", "cu_1", ep_id)
        assert retain is False
        assert json.loads(raw_json) == payload

    assert validate_output_command_payload({}, kind="car_control") is False
    assert (
        IoDiscoveryRegistry.send_output_command(
            mqtt,
            endpoint_key("carrera_digital", "cu_1", "race_control"),
            {},
        )
        is False
    )
