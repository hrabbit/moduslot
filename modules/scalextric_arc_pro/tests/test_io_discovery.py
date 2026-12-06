"""Unit tests for Scalextric ARC PRO MQTT I/O discovery, lap bridging, and power commands."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal

from modules.scalextric_arc_pro.io_bridge import (
    ARC_PRO_COMMAND_WILDCARD,
    ARC_PRO_MODULE_ID,
    parse_track_power_command,
)
from modules.scalextric_arc_pro.module import ScalextricArcProModule
from modules.scalextric_arc_pro.service import SLOT_CHAR_UUID, ArcProService
from moduslot.core import paths
from moduslot.core.io_discovery import command_topic, discovery_topic, event_topic
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqttService(QObject):
    message_received = Signal(object)

    def __init__(self, *, connected: bool = False) -> None:
        super().__init__()
        self._connected = connected
        self.subscribed: list[str] = []
        self.published: list[tuple[str, str, int, bool]] = []

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_connected(self, value: bool) -> None:
        self._connected = value

    def subscribe(self, topic: str, qos: int = 0) -> bool:
        del qos
        self.subscribed.append(topic)
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True


def _make_metadata() -> ModuleMetadata:
    return ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
        entry_point="modules.scalextric_arc_pro.module:ScalextricArcProModule",
    )


def test_arc_pro_discovery_lifecycle_crud_and_power_commands(tmp_path: Path) -> None:
    """ARC PRO publishes/clears retained manifests reactively and handles track_power commands."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_manager = DatabaseManager()
    event_bus = EventBus()
    mqtt = _FakeMqttService(connected=False)

    mod = ScalextricArcProModule(_make_metadata())
    mod._mqtt_service_override = mqtt
    try:
        mod.initialize(event_bus=event_bus, db_manager=db_manager)
        assert mod._engine is not None

        # Pre-seed a device while MQTT is offline -> zero premature publishes
        dev_id = "pb_main_01"
        mod._engine.repository.add_device(
            device_id=dev_id,
            mac_address="AA:BB:CC:DD:EE:01",
            name="Main Track Powerbase",
        )
        mod._engine.notify_devices_changed()
        assert mqtt.published == []

        # MQTT connects -> publishes retained manifest with optical lanes & track_power
        mqtt.set_connected(True)
        with patch.object(mod, "_should_autostart", return_value=False):
            event_bus.mqtt_status_changed.emit("connected")

        assert ARC_PRO_COMMAND_WILDCARD in mqtt.subscribed
        disc_topic = discovery_topic(ARC_PRO_MODULE_ID, dev_id)
        disc_msgs = [p for p in mqtt.published if p[0] == disc_topic]
        assert disc_msgs
        payload_data = json.loads(disc_msgs[-1][1])
        assert disc_msgs[-1][3] is True
        ep_ids = [ep["endpoint_id"] for ep in payload_data["endpoints"]]
        assert ep_ids == ["optical_lane_1", "optical_lane_2", "track_power"]

        # Inbound track_power command invokes engine.set_track_power
        with patch.object(mod._engine, "set_track_power") as mock_power:
            mqtt.message_received.emit(
                MqttMessage(
                    timestamp="2026-12-06T00:00:00Z",
                    direction="rx",
                    topic=command_topic(ARC_PRO_MODULE_ID, dev_id, "track_power"),
                    payload=json.dumps({"state": "on"}),
                )
            )
            mock_power.assert_called_once_with(dev_id, True)

        # Adding a second device publishes its manifest; removing clears it
        dev2_id = "pb_pit_02"
        mod._engine.repository.add_device(
            device_id=dev2_id,
            mac_address="AA:BB:CC:DD:EE:02",
            name="Pit Lane Powerbase",
        )
        mod._engine.notify_devices_changed()
        assert any(
            p[0] == discovery_topic(ARC_PRO_MODULE_ID, dev2_id) and p[1] != "" and p[3] is True
            for p in mqtt.published
        )

        mod._engine.repository.remove_device(dev2_id)
        mod._engine.notify_devices_changed()
        assert (discovery_topic(ARC_PRO_MODULE_ID, dev2_id), "", 0, True) in mqtt.published

        # Teardown clears remaining retained manifests
        mod.teardown()
        assert (disc_topic, "", 0, True) in mqtt.published
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)


def test_arc_pro_service_bridges_lap_event_to_io_event() -> None:
    """ArcProService bridges decoded BLE LapEvents to moduslot/io/event/.../optical_lane_<n>."""
    mqtt = _FakeMqttService(connected=True)
    service = ArcProService(mqtt_service=mqtt)

    # 8-byte ARC PRO slot packet: lane 2, lap_time_ms = 4321
    packet = struct.pack("<BBIH", 0, 2, 4321, 0)
    service.handle_notification("pb_01", SLOT_CHAR_UUID, packet)

    expected_topic = event_topic(ARC_PRO_MODULE_ID, "pb_01", "optical_lane_2")
    io_msgs = [p for p in mqtt.published if p[0] == expected_topic]
    assert len(io_msgs) == 1
    body = json.loads(io_msgs[0][1])
    assert body["lane"] == 2
    assert body["lap_time_ms"] == 4321
    assert io_msgs[0][3] is False

    assert parse_track_power_command('{"power": true}') is True
    assert parse_track_power_command('{"state": "off"}') is False
    assert parse_track_power_command("on") is True
    assert parse_track_power_command("invalid") is None
