"""Tests for dynamic IO Simulator digital address inputs and race/car/display outputs."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.iosimulator.service import IoSimulatorEngine
from modules.iosimulator.simulator_window import IoSimulatorWindow
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    command_topic,
    discovery_topic,
    endpoint_key,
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
        self.subscribed: list[str] = []

    def subscribe(self, topic: str, _callback: Any = None) -> bool:
        self.subscribed.append(topic)
        return True

    def unsubscribe(self, _topic: str, _callback: Any = None) -> bool:
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True

    def inject(self, topic: str, payload: str) -> None:
        msg = MqttMessage(
            topic=topic,
            payload=payload,
            timestamp=datetime.now(),
            direction="incoming",
            qos=0,
            retain=False,
        )
        self.message_received.emit(msg)


def test_digital_address_input_simulation_and_live_output_indicators(qtbot: QtBot) -> None:
    """IO Simulator renders car-address selector (0..7) and live race/car/display indicators."""
    bus = EventBus()
    mqtt: Any = _FakeMqttService()
    registry = IoDiscoveryRegistry(event_bus=bus, mqtt_service=mqtt)
    sim_engine = IoSimulatorEngine(mqtt_service=mqtt)
    sim_engine.bind_mqtt_lifecycle(bus)

    manifest = IoDeviceManifest(
        module_id="carrera_digital",
        device_id="cu_virtual",
        device_name="Carrera CU Virtual",
        hardware_type="carrera_digital",
        online=True,
        endpoints=[
            IoEndpoint(endpoint_id="sf_gate", label="S/F Gate", direction="input"),
            IoEndpoint(endpoint_id="check_lane_1", label="Check Lane 1", direction="input"),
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
    mqtt.inject(discovery_topic("carrera_digital", "cu_virtual"), json.dumps(manifest.to_dict()))

    win = IoSimulatorWindow(engine=sim_engine, io_registry=registry)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    # Address combo (0..7) is present on the digital device tab
    combo = win.device_address_combos[("carrera_digital", "cu_virtual")]
    assert combo.count() == 8
    combo.setCurrentIndex(3)  # Address 3

    sf_key = endpoint_key("carrera_digital", "cu_virtual", "sf_gate")
    win.external_sensor_buttons[sf_key].click()
    topic, raw_json, _qos, _retain = mqtt.published[-1]
    assert topic == event_topic("carrera_digital", "cu_virtual", "sf_gate")
    payload = json.loads(raw_json)
    assert payload["address"] == 3
    assert payload["sector"] == 1
    assert payload["simulated"] is True
    assert payload["source"] == "iosimulator"
    assert "lane" not in payload

    # Check Lane 1 publishes sector=2 with selected address
    combo.setCurrentIndex(7)  # Pace Car (Addr 7)
    chk_key = endpoint_key("carrera_digital", "cu_virtual", "check_lane_1")
    win.external_sensor_buttons[chk_key].click()
    payload2 = json.loads(mqtt.published[-1][1])
    assert payload2["address"] == 7
    assert payload2["sector"] == 2
    assert "lane" not in payload2

    # Live output monitoring for race_control, car_control, and display
    mqtt.inject(
        command_topic("carrera_digital", "cu_virtual", "race_control"),
        json.dumps({"command": "start"}),
    )
    rc_key = endpoint_key("carrera_digital", "cu_virtual", "race_control")
    assert win._output_widgets[rc_key][1].text() == "START_SEQ"

    mqtt.inject(
        command_topic("carrera_digital", "cu_virtual", "car_control"),
        json.dumps({"command": "set_speed", "address": 3, "value": 12}),
    )
    cc_key = endpoint_key("carrera_digital", "cu_virtual", "car_control")
    assert "set_speed" in win._output_widgets[cc_key][1].text()
    assert "addr=3" in win._output_widgets[cc_key][1].text()

    mqtt.inject(
        command_topic("carrera_digital", "cu_virtual", "position_tower"),
        json.dumps({"command": "set_pos", "address": 3, "position": 1}),
    )
    pt_key = endpoint_key("carrera_digital", "cu_virtual", "position_tower")
    assert "P1" in win._output_widgets[pt_key][1].text()

    win.close()
    sim_engine.teardown()


def test_iosimulator_renders_and_triggers_esp32_marshal_pause(qtbot: QtBot) -> None:
    """Online esp32_relay device renders Marshal Pause / Resume button with non-lane payload."""
    from modules.esp32_relay.service import build_esp32_endpoints

    bus = EventBus()
    mqtt = _FakeMqttService()
    mqtt.is_connected = True
    registry = IoDiscoveryRegistry(event_bus=bus, mqtt_service=mqtt)
    sim_engine = IoSimulatorEngine(mqtt_service=mqtt)
    sim_engine.bind_mqtt_lifecycle(bus)

    manifest = IoDeviceManifest(
        module_id="esp32_relay",
        device_id="esp32_marshal_1",
        device_name="Track ESP32",
        hardware_type="esp32_relay",
        endpoints=build_esp32_endpoints(),
    )
    mqtt.inject(
        discovery_topic("esp32_relay", "esp32_marshal_1"),
        json.dumps(manifest.to_dict()),
    )

    win = IoSimulatorWindow(engine=sim_engine, io_registry=registry)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    mp_key = endpoint_key("esp32_relay", "esp32_marshal_1", "marshal_pause")
    assert mp_key in win.external_sensor_buttons
    btn = win.external_sensor_buttons[mp_key]
    assert "Marshal Pause / Resume" in btn.text()

    btn.click()
    topic, raw_json, _qos, _retain = mqtt.published[-1]
    assert topic == event_topic("esp32_relay", "esp32_marshal_1", "marshal_pause")
    payload = json.loads(raw_json)
    assert payload["action"] == "toggle"
    assert payload["simulated"] is True
    assert payload["source"] == "iosimulator"
    assert isinstance(payload["timestamp_ms"], int)
    assert "lane" not in payload
    assert "marshal_pause" in win.traffic_log.toPlainText()

    win.close()
    sim_engine.teardown()
