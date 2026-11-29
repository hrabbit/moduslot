"""Tests for ArcProService binary packet parsing, signals, MQTT dispatch, and BLE lifecycle."""

from __future__ import annotations

import json
import struct
from typing import Any

import pytest

from modules.scalextric_arc_pro.service import (
    COMMAND_CHAR_UUID,
    HEARTBEAT_CHAR_UUID,
    SLOT_CHAR_UUID,
    THROTTLE_CHAR_UUID,
    ArcProService,
    ControllerEvent,
    HeartbeatEvent,
    LapEvent,
    build_command_packet,
    parse_heartbeat_packet,
    parse_slot_packet,
    parse_throttle_packet,
)


class _DummyMqttService:
    """In-memory stand-in capturing published MQTT topics and payloads."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any]]] = []

    def publish(self, topic: str, payload: str) -> None:
        self.published.append((topic, json.loads(payload)))


class _FakeBleakClient:
    """Async mock BleakClient recording GATT notify subscriptions and writes."""

    def __init__(self, mac_address: str) -> None:
        self.mac_address = mac_address
        self.connected = False
        self.callbacks: dict[str, Any] = {}
        self.writes: list[tuple[str, bytes]] = []

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def start_notify(self, char_uuid: str, callback: Any) -> None:
        self.callbacks[char_uuid] = callback

    async def write_gatt_char(self, char_uuid: str, data: bytes) -> None:
        self.writes.append((char_uuid, bytes(data)))


def test_packet_parsers_and_command_builder() -> None:
    # Throttle: ctrl1=32 (no flags), ctrl2=63+brake(0x40), ctrl3=10+lane_change(0x80)
    throttle_bytes = bytes([32, 63 | 0x40, 10 | 0x80, 0, 0, 0])
    ctrl_events = parse_throttle_packet("pb1", throttle_bytes)
    assert len(ctrl_events) == 6
    assert ctrl_events[0] == ControllerEvent("pb1", 1, 32, False, False)
    assert ctrl_events[1] == ControllerEvent("pb1", 2, 63, True, False)
    assert ctrl_events[2] == ControllerEvent("pb1", 3, 10, False, True)

    # Slot / Lap: opcode=0x01, lane=2, lap_time_ms=4321
    slot_bytes = struct.pack("<BBIH", 0x01, 2, 4321, 0)
    lap = parse_slot_packet("pb1", slot_bytes, timestamp=1000.5)
    assert lap == LapEvent("pb1", 2, 4321, 1000.5)

    # Heartbeat: track_power=True, battery=87%
    hb = parse_heartbeat_packet("pb1", bytes([0x01, 87]), timestamp=2000.0)
    assert hb == HeartbeatEvent("pb1", 87, True, 2000.0)

    # Command packet builder
    cmd_on = build_command_packet(True, {1: 100, 2: 50, 3: 0})
    assert len(cmd_on) == 20
    assert cmd_on[0] == 0x01
    assert cmd_on[1] == 63
    assert cmd_on[2] == 32
    assert cmd_on[3] == 0

    cmd_off = build_command_packet(False, {1: 100})
    assert cmd_off[0] == 0x00
    assert cmd_off[1] == 0

    # Validation errors
    with pytest.raises(ValueError):
        parse_throttle_packet("pb1", b"\x00\x01")
    with pytest.raises(ValueError):
        parse_slot_packet("pb1", b"\x01\x02")
    with pytest.raises(ValueError):
        parse_slot_packet("pb1", struct.pack("<BBIH", 0x01, 9, 1000, 0))
    with pytest.raises(ValueError):
        parse_heartbeat_packet("pb1", b"")


def test_service_notification_emits_signals_and_publishes_mqtt(qapp) -> None:
    assert qapp is not None
    mqtt = _DummyMqttService()
    service = ArcProService(mqtt_service=mqtt)

    laps: list[LapEvent] = []
    ctrls: list[ControllerEvent] = []
    heartbeats: list[HeartbeatEvent] = []
    service.lap_triggered.connect(laps.append)
    service.controller_updated.connect(ctrls.append)
    service.heartbeat_received.connect(heartbeats.append)

    # Feed slot/lap packet
    slot_bytes = struct.pack("<BBIH", 0x01, 3, 5120, 0)
    service.handle_notification("dev-9", SLOT_CHAR_UUID, slot_bytes)
    assert len(laps) == 1
    assert laps[0].lane_id == 3
    assert laps[0].lap_time_ms == 5120

    # Feed throttle packet
    throttle_bytes = bytes([40, 0, 0, 0, 0, 12 | 0xC0])
    service.handle_notification("dev-9", THROTTLE_CHAR_UUID, throttle_bytes)
    assert len(ctrls) == 6
    assert ctrls[0].throttle_raw == 40
    assert ctrls[5].brake_pressed is True
    assert ctrls[5].lane_change_pressed is True

    # Feed heartbeat packet
    service.handle_notification("dev-9", HEARTBEAT_CHAR_UUID, bytes([0x01, 95]))
    assert len(heartbeats) == 1
    assert heartbeats[0].battery_percent == 95
    assert heartbeats[0].track_power is True

    # Malformed packet is safely ignored
    service.handle_notification("dev-9", SLOT_CHAR_UUID, b"\x00")
    assert len(laps) == 1

    # Verify MQTT topics
    topics = [topic for topic, _payload in mqtt.published]
    assert "slotforge/hardware/arcpro/dev-9/lap" in topics
    assert "slotforge/hardware/arcpro/dev-9/controller/1" in topics
    assert "slotforge/hardware/arcpro/dev-9/controller/6" in topics
    assert "slotforge/hardware/arcpro/dev-9/status" in topics

    # Track power & lane limit validation
    service.set_track_power("dev-9", True)
    service.set_lane_power_limit("dev-9", 1, 75)
    last_cmd = service.get_last_command("dev-9")
    assert last_cmd is not None and last_cmd[0] == 0x01
    with pytest.raises(ValueError):
        service.set_lane_power_limit("dev-9", 7, 50)


def test_service_qthread_connect_write_and_disconnect(qtbot) -> None:
    mqtt = _DummyMqttService()
    created_clients: list[_FakeBleakClient] = []

    def _factory(mac: str) -> _FakeBleakClient:
        client = _FakeBleakClient(mac)
        created_clients.append(client)
        return client

    service = ArcProService(mqtt_service=mqtt, client_factory=_factory)
    states: list[tuple[str, str]] = []
    service.connection_state_changed.connect(lambda dev, st: states.append((dev, st)))

    service.start()
    qtbot.waitUntil(lambda: service._loop_ready.is_set(), timeout=2000)

    service.connect_device("pb-1", "AA:BB:CC:DD:EE:01")
    qtbot.waitUntil(lambda: service.get_device_state("pb-1") == "connected", timeout=2000)
    assert len(created_clients) == 1
    assert created_clients[0].connected is True
    assert set(created_clients[0].callbacks.keys()) == {
        THROTTLE_CHAR_UUID,
        SLOT_CHAR_UUID,
        HEARTBEAT_CHAR_UUID,
    }

    service.set_track_power("pb-1", True)
    qtbot.waitUntil(lambda: len(created_clients[0].writes) >= 1, timeout=2000)
    assert created_clients[0].writes[0][0] == COMMAND_CHAR_UUID

    service.disconnect_device("pb-1")
    qtbot.waitUntil(lambda: service.get_device_state("pb-1") == "disconnected", timeout=2000)
    assert created_clients[0].connected is False

    service.stop_service()
    assert service.isRunning() is False


def test_service_error_and_offline_paths(qtbot) -> None:
    class _BrokenMqtt:
        def publish(self, _topic: str, _payload: str) -> None:
            raise RuntimeError("broker down")

    class _FailingClient:
        def __init__(self, _mac: str) -> None:
            pass

        async def connect(self) -> None:
            raise ConnectionError("device unreachable")

    service = ArcProService(mqtt_service=_BrokenMqtt(), client_factory=_FailingClient)
    # Connect/disconnect before thread starts gracefully marks disconnected
    service.connect_device("pb-off", "AA:BB:CC:DD:EE:99")
    assert service.get_device_state("pb-off") == "disconnected"
    service.disconnect_device("pb-off")
    assert service.get_device_state("pb-off") == "disconnected"

    # Connect failure inside running QThread transitions state to "error"
    service.start()
    qtbot.waitUntil(lambda: service._loop_ready.is_set(), timeout=2000)
    service.connect_device("pb-err", "AA:BB:CC:DD:EE:88")
    qtbot.waitUntil(lambda: service.get_device_state("pb-err") == "error", timeout=2000)
    service.stop_service()
    assert service.isRunning() is False
