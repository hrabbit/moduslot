"""Tests for the tabbed, dynamic, track-aware IO Simulator window (Task 127)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from pytestqt.qtbot import QtBot

from modules.iosimulator.service import IoSimulatorEngine
from modules.iosimulator.simulator_window import IoSimulatorWindow
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    TrackIoBinding,
    command_topic,
    discovery_topic,
    endpoint_key,
    event_topic,
)
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqtt(QObject):
    message_received = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.is_connected = True
        self.published: list[tuple[str, str, bool]] = []
        self.subscribed: list[str] = []
        self.unsubscribed: list[str] = []

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        del qos
        if not self.is_connected:
            return False
        self.published.append((topic, payload, retain))
        return True

    def subscribe(self, topic: str, qos: int = 0) -> None:
        del qos
        self.subscribed.append(topic)

    def unsubscribe(self, topic: str) -> None:
        self.unsubscribed.append(topic)

    def emit_discovery(self, manifest: IoDeviceManifest) -> None:
        self.message_received.emit(
            MqttMessage(
                timestamp=0.0,
                direction="rx",
                topic=discovery_topic(manifest.module_id, manifest.device_id),
                payload=json.dumps(manifest.to_dict()),
            )
        )

    def emit_command(
        self,
        module_id: str,
        device_id: str,
        ep_id: str,
        payload: dict[str, Any],
    ) -> None:
        self.message_received.emit(
            MqttMessage(
                timestamp=0.0,
                direction="rx",
                topic=command_topic(module_id, device_id, ep_id),
                payload=json.dumps(payload),
            )
        )


def test_tabbed_simulator_creates_one_tab_per_device_preserves_selection_and_maps_track(
    qtbot: QtBot,
) -> None:
    """One tab per online device with [TYPE] Name, live commands, and active track mappings."""
    bus = EventBus()
    mqtt = _FakeMqtt()
    registry = IoDiscoveryRegistry(event_bus=bus, mqtt_service=mqtt)
    engine = IoSimulatorEngine(mqtt_service=mqtt)
    engine.bind_mqtt_lifecycle(bus)

    window = IoSimulatorWindow(engine=engine, io_registry=registry)
    qtbot.addWidget(window)
    window.show()

    # Empty state when no devices are registered
    assert window.device_tabs.count() == 1
    assert window.device_tabs.tabText(0) == "No Devices"

    esp32_manifest = IoDeviceManifest(
        module_id="esp32_relay",
        device_id="esp32_v1",
        device_name="Virtual ESP32 1",
        hardware_type="esp32_relay",
        online=True,
        endpoints=[
            IoEndpoint("sector_1", "Sector 1 Sensor", "input", kind="trigger"),
            IoEndpoint("generic_btn", "Generic Button", "input", kind="trigger"),
            IoEndpoint("start_gantry", "Start Gantry Lights", "output", kind="lights"),
            IoEndpoint("sector_flag", "Sector Flag LED", "output", kind="lights"),
            IoEndpoint("track_power", "Track Power Relay", "output", kind="relay"),
            IoEndpoint("aux_out", "Aux Output", "output", kind="custom"),
        ],
    )
    arcpro_manifest = IoDeviceManifest(
        module_id="scalextric_arc_pro",
        device_id="arc_v1",
        device_name="Virtual ARC PRO 1",
        hardware_type="scalextric_arc_pro",
        online=True,
        endpoints=[
            IoEndpoint("optical_lane_1", "Lane 1 Optical", "input", kind="trigger"),
            IoEndpoint("track_power", "Track Power", "output", kind="relay"),
        ],
    )
    mqtt.emit_discovery(esp32_manifest)
    mqtt.emit_discovery(arcpro_manifest)

    assert window.device_tabs.count() == 2
    tab_texts = [window.device_tabs.tabText(i) for i in range(window.device_tabs.count())]
    assert "[ESP32] Virtual ESP32 1" in tab_texts
    assert "[ARC PRO] Virtual ARC PRO 1" in tab_texts

    # Select the ESP32 tab and verify it stays selected across track binding updates
    esp_idx = tab_texts.index("[ESP32] Virtual ESP32 1")
    window.device_tabs.setCurrentIndex(esp_idx)

    ep_key = endpoint_key("esp32_relay", "esp32_v1", "sector_1")
    assert "Not mapped on current track" in window.endpoint_mapping_labels[ep_key].text()

    # Update active track bindings -> mapping appears on the endpoint and tab selection preserved
    registry.update_active_track_bindings(
        "Silverstone GP",
        [
            TrackIoBinding(
                bound_endpoint=ep_key,
                marker_label="Sector 1 Gate",
                role="sector_gate",
                part_number="C8205",
                part_name="Standard Straight",
                instance_id="STR_1",
                slot_label="Slot 1",
                offset_mm=175.0,
            )
        ],
    )
    assert window.device_tabs.currentIndex() == esp_idx
    mapping_txt = window.endpoint_mapping_labels[ep_key].text()
    assert "Sector 1 Gate" in mapping_txt
    assert "C8205" in mapping_txt
    assert "STR_1" in mapping_txt
    assert "Slot 1" in mapping_txt
    assert "175 mm" in mapping_txt

    # Clicking input button publishes event on canonical topic
    btn = window.external_sensor_buttons[ep_key]
    assert "Gate Trigger" in btn.text()
    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
    expected_topic = event_topic("esp32_relay", "esp32_v1", "sector_1")
    assert any(t == expected_topic for t, _p, _r in mqtt.published)

    # Optical input button displays Optical badge
    arc_key = endpoint_key("scalextric_arc_pro", "arc_v1", "optical_lane_1")
    assert "Optical" in window.external_sensor_buttons[arc_key].text()

    # Inbound output commands update all live visual indicators (gantry, flag, relay, generic)
    mqtt.emit_command("esp32_relay", "esp32_v1", "start_gantry", {"state": "red_3"})
    mqtt.emit_command("esp32_relay", "esp32_v1", "start_gantry", {"state": "yellow"})
    mqtt.emit_command("esp32_relay", "esp32_v1", "start_gantry", {"state": "green"})
    gantry_key = endpoint_key("esp32_relay", "esp32_v1", "start_gantry")
    assert engine.get_output_state(gantry_key) == "green"

    mqtt.emit_command("esp32_relay", "esp32_v1", "sector_flag", {"state": "yellow"})
    flag_key = endpoint_key("esp32_relay", "esp32_v1", "sector_flag")
    assert engine.get_output_state(flag_key) == "yellow"

    mqtt.emit_command("esp32_relay", "esp32_v1", "track_power", {"power": True})
    mqtt.emit_command("esp32_relay", "esp32_v1", "track_power", {"power": False})
    assert engine.get_output_state(endpoint_key("esp32_relay", "esp32_v1", "track_power")) == "off"

    mqtt.emit_command("esp32_relay", "esp32_v1", "aux_out", {"state": "active"})
    assert engine.get_output_state(endpoint_key("esp32_relay", "esp32_v1", "aux_out")) == "active"

    # Clearing active track bindings reverts endpoint back to unmapped
    registry.clear_active_track_bindings()
    assert "Not mapped on current track" in window.endpoint_mapping_labels[ep_key].text()

    # Message service disconnect/reconnect updates header cleanly
    mqtt.is_connected = False
    bus.mqtt_status_changed.emit("disconnected")
    assert "Offline" in window.connection_status_label.text()
    mqtt.is_connected = True
    bus.mqtt_status_changed.emit("connected")
    assert "Connected" in window.connection_status_label.text()

    engine.teardown()
