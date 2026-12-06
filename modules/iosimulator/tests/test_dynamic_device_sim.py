"""UI tests for dynamic external device input simulation in Esp32SimulatorWindow."""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.iosimulator.service import IoSimulatorEngine, build_simulator_manifest
from modules.iosimulator.simulator_window import Esp32SimulatorWindow
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    discovery_topic,
    event_topic,
)
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqttService(QObject):
    message_received = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.is_connected = True
        self.published: list[tuple[str, str, int, bool]] = []

    def subscribe(self, topic: str, qos: int = 0) -> bool:
        del topic, qos
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True


def test_dynamic_external_device_buttons_publish_and_cleanup(qtbot: QtBot) -> None:
    """Esp32SimulatorWindow dynamically renders external inputs, publishes events, and cleans up."""
    event_bus = EventBus()
    mqtt = _FakeMqttService()
    registry = IoDiscoveryRegistry(event_bus=event_bus, mqtt_service=mqtt)
    engine = IoSimulatorEngine(mqtt_service=mqtt)

    window = Esp32SimulatorWindow(engine=engine, io_registry=registry)
    qtbot.addWidget(window)
    window.show()

    # Initially empty: no external devices
    assert window.external_sensor_buttons == {}

    # Register both iosimulator's own device (must be excluded) and an ARC PRO device
    own_manifest = build_simulator_manifest(online=True)
    mqtt.message_received.emit(
        MqttMessage(
            timestamp="2026-12-06T00:00:00Z",
            direction="rx",
            topic=discovery_topic("iosimulator", "esp32_sim_01"),
            payload=json.dumps(own_manifest.to_dict()),
            retain=True,
        )
    )
    assert window.external_sensor_buttons == {}

    arc_manifest = IoDeviceManifest(
        module_id="scalextric_arc_pro",
        device_id="pb_01",
        device_name="Garage ARC PRO",
        hardware_type="scalextric_arc_pro",
        online=True,
        endpoints=[
            IoEndpoint("optical_lane_1", "Optical Lap Sensor — Lane 1", "input", "trigger"),
            IoEndpoint("optical_lane_2", "Optical Lap Sensor — Lane 2", "input", "trigger"),
            IoEndpoint("track_power", "Track Power Relay", "output", "relay", ["on", "off"]),
        ],
    )
    mqtt.message_received.emit(
        MqttMessage(
            timestamp="2026-12-06T00:00:00Z",
            direction="rx",
            topic=discovery_topic("scalextric_arc_pro", "pb_01"),
            payload=json.dumps(arc_manifest.to_dict()),
            retain=True,
        )
    )

    assert set(window.external_sensor_buttons.keys()) == {
        "scalextric_arc_pro/pb_01/optical_lane_1",
        "scalextric_arc_pro/pb_01/optical_lane_2",
    }

    # Click dynamically generated Lane 1 button -> publishes simulated event & logs it
    btn_l1 = window.external_sensor_buttons["scalextric_arc_pro/pb_01/optical_lane_1"]
    btn_l1.click()
    expected_topic = event_topic("scalextric_arc_pro", "pb_01", "optical_lane_1")
    pub_topic, pub_payload, _qos, pub_retain = mqtt.published[-1]
    assert pub_topic == expected_topic
    body = json.loads(pub_payload)
    assert body["simulated"] is True
    assert body["source"] == "iosimulator"
    assert body["lane"] == 1
    assert pub_retain is False
    assert f"[SIM ->] {expected_topic}" in window.traffic_log.toPlainText()

    # Removing external device clears buttons and restores empty-state label
    mqtt.message_received.emit(
        MqttMessage(
            timestamp="2026-12-06T00:00:00Z",
            direction="rx",
            topic=discovery_topic("scalextric_arc_pro", "pb_01"),
            payload="",
            retain=True,
        )
    )
    assert window.external_sensor_buttons == {}
    window.close()
