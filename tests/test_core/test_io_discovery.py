"""Unit tests for the generic MQTT I/O Discovery contract and registry."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QObject, Signal

from moduslot.core.io_discovery import (
    IO_DISCOVERY_WILDCARD,
    IO_EVENT_WILDCARD,
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    command_topic,
    discovery_topic,
    endpoint_key,
    event_topic,
    get_io_registry,
    reset_io_registry,
)
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqttService(QObject):
    """In-memory MQTT service double supporting retain flags and signal delivery."""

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

    def emit_incoming(self, topic: str, payload: str, retain: bool = False) -> None:
        self.message_received.emit(
            MqttMessage(
                timestamp="2026-12-06T00:00:00Z",
                direction="rx",
                topic=topic,
                payload=payload,
                retain=retain,
            )
        )


def test_manifest_and_endpoint_serialization_roundtrip() -> None:
    """IoDeviceManifest and IoEndpoint serialize and deserialize cleanly."""
    manifest = IoDeviceManifest(
        module_id="iosimulator",
        device_id="esp32_sim_01",
        device_name="ESP32 Sim",
        hardware_type="esp32",
        online=True,
        endpoints=[
            IoEndpoint("sector_1", "Sector 1", "input", "trigger"),
            IoEndpoint("gantry", "Start Gantry", "output", "lights", ["off", "green"]),
        ],
    )
    raw = manifest.to_dict()
    restored = IoDeviceManifest.from_dict(raw)
    assert restored is not None
    assert restored.module_id == "iosimulator"
    assert restored.device_id == "esp32_sim_01"
    assert len(restored.endpoints) == 2
    assert restored.endpoints[1].commands == ["off", "green"]

    assert IoEndpoint.from_dict({"endpoint_id": "x", "direction": "invalid"}) is None
    assert IoDeviceManifest.from_dict({}) is None
    assert endpoint_key("mod", "dev", "ep") == "mod/dev/ep"
    assert discovery_topic("mod", "dev") == "moduslot/io/discovery/mod/dev"
    assert event_topic("mod", "dev", "ep") == "moduslot/io/event/mod/dev/ep"
    assert command_topic("mod", "dev", "ep") == "moduslot/io/command/mod/dev/ep"


def test_registry_discovery_events_and_disconnect_clearing() -> None:
    """IoDiscoveryRegistry tracks devices, relays sensor events, and clears on disconnect."""
    event_bus = EventBus()
    mqtt = _FakeMqttService(connected=False)
    registry = IoDiscoveryRegistry(event_bus=event_bus, mqtt_service=mqtt)

    devices_changed_count = 0
    received_events: list[tuple[str, dict[str, Any]]] = []
    registry.devices_changed.connect(lambda: nonlocal_inc())
    registry.io_event_received.connect(lambda k, p: received_events.append((k, p)))

    def nonlocal_inc() -> None:
        nonlocal devices_changed_count
        devices_changed_count += 1

    # Connecting subscribes to discovery & event wildcards
    mqtt.set_connected(True)
    event_bus.mqtt_status_changed.emit("connected")
    assert IO_DISCOVERY_WILDCARD in mqtt.subscribed
    assert IO_EVENT_WILDCARD in mqtt.subscribed

    # Incoming retained discovery message registers device & endpoints
    manifest = IoDeviceManifest(
        module_id="iosimulator",
        device_id="esp32_sim_01",
        device_name="ESP32 Track Controller",
        hardware_type="esp32_sim",
        endpoints=[
            IoEndpoint("sector_1_all", "Sector 1", "input", "trigger"),
            IoEndpoint("start_gantry", "Start Gantry", "output", "lights", ["off", "green"]),
        ],
    )
    mqtt.emit_incoming(
        discovery_topic("iosimulator", "esp32_sim_01"),
        json.dumps(manifest.to_dict()),
        retain=True,
    )
    assert devices_changed_count == 1
    assert len(registry.list_devices()) == 1
    assert len(registry.list_endpoints(direction="input")) == 1
    assert len(registry.list_endpoints(direction="output")) == 1
    assert registry.get_endpoint("iosimulator/esp32_sim_01/start_gantry") is not None
    assert registry.get_endpoint("bad_key") is None

    # Incoming input event emits io_event_received
    mqtt.emit_incoming(
        event_topic("iosimulator", "esp32_sim_01", "sector_1_all"),
        json.dumps({"lane": 1, "timestamp_ms": 123456}),
    )
    assert received_events == [
        ("iosimulator/esp32_sim_01/sector_1_all", {"lane": 1, "timestamp_ms": 123456})
    ]

    # Empty retained discovery payload clears device
    mqtt.emit_incoming(discovery_topic("iosimulator", "esp32_sim_01"), "", retain=True)
    assert registry.list_devices() == []

    # Re-add and verify MQTT disconnect clears transient state
    mqtt.emit_incoming(
        discovery_topic("iosimulator", "esp32_sim_01"),
        json.dumps(manifest.to_dict()),
        retain=True,
    )
    assert len(registry.list_devices()) == 1
    mqtt.set_connected(False)
    event_bus.mqtt_status_changed.emit("disconnected")
    assert registry.list_devices() == []


def test_registry_publish_helpers_and_offline_guards() -> None:
    """Static publish/clear/command helpers enforce retain flags and offline guards."""
    mqtt = _FakeMqttService(connected=False)
    manifest = IoDeviceManifest(
        module_id="iosimulator",
        device_id="esp32_sim_01",
        device_name="ESP32",
        hardware_type="esp32",
    )

    # All publish helpers return False safely when MQTT is offline
    assert IoDiscoveryRegistry.publish_device_manifest(mqtt, manifest) is False
    assert IoDiscoveryRegistry.clear_device_manifest(mqtt, "iosimulator", "esp32_sim_01") is False
    assert (
        IoDiscoveryRegistry.publish_input_event(mqtt, "iosimulator", "esp32_sim_01", "s1", {})
        is False
    )
    assert (
        IoDiscoveryRegistry.send_output_command(
            mqtt, "iosimulator/esp32_sim_01/gantry", {"state": "green"}
        )
        is False
    )
    assert mqtt.published == []

    # Connected MQTT publishes with exact retain semantics
    mqtt.set_connected(True)
    assert IoDiscoveryRegistry.publish_device_manifest(mqtt, manifest) is True
    assert mqtt.published[-1][0] == "moduslot/io/discovery/iosimulator/esp32_sim_01"
    assert mqtt.published[-1][3] is True

    assert (
        IoDiscoveryRegistry.publish_input_event(
            mqtt, "iosimulator", "esp32_sim_01", "s1", {"lane": 1}
        )
        is True
    )
    assert mqtt.published[-1][0] == "moduslot/io/event/iosimulator/esp32_sim_01/s1"
    assert mqtt.published[-1][3] is False

    assert (
        IoDiscoveryRegistry.send_output_command(
            mqtt, "iosimulator/esp32_sim_01/gantry", {"state": "red_3"}
        )
        is True
    )
    assert mqtt.published[-1][0] == "moduslot/io/command/iosimulator/esp32_sim_01/gantry"
    assert mqtt.published[-1][3] is False
    assert IoDiscoveryRegistry.send_output_command(mqtt, "invalid_key", {"state": "off"}) is False

    assert IoDiscoveryRegistry.clear_device_manifest(mqtt, "iosimulator", "esp32_sim_01") is True
    assert mqtt.published[-1] == ("moduslot/io/discovery/iosimulator/esp32_sim_01", "", 0, True)

    reset_io_registry()
    reg_a = get_io_registry()
    reg_b = get_io_registry()
    assert reg_a is reg_b
    reset_io_registry()


def test_registry_active_track_bindings_update_query_and_clear() -> None:
    """IoDiscoveryRegistry tracks active-track bindings, emits signals, and clears idempotently."""
    from moduslot.core.io_discovery import TrackIoBinding

    bus = EventBus()
    mqtt = _FakeMqttService(connected=True)
    registry = IoDiscoveryRegistry(event_bus=bus, mqtt_service=mqtt)

    changes = 0

    def _on_changed() -> None:
        nonlocal changes
        changes += 1

    registry.track_bindings_changed.connect(_on_changed)

    # Clear on empty is a no-op
    registry.clear_active_track_bindings()
    assert changes == 0
    assert registry.get_bindings_for_endpoint("") == []

    binding = TrackIoBinding(
        bound_endpoint="esp32_relay/esp32_01/sector_1",
        marker_label="Sector 1 Gate",
        role="sector_gate",
        part_number="C8205",
        part_name="Standard Straight",
        instance_id="STR_1",
        slot_label="Slot 1",
        offset_mm=175.0,
    )
    registry.update_active_track_bindings("Monza GP", [binding])
    assert changes == 1
    track_name, all_bindings = registry.get_active_track_bindings()
    assert track_name == "Monza GP"
    assert all_bindings == [binding]
    assert registry.get_bindings_for_endpoint("esp32_relay/esp32_01/sector_1") == [binding]
    assert registry.get_bindings_for_endpoint("esp32_relay/esp32_01/sector_2") == []

    # Identical update is a no-op
    registry.update_active_track_bindings("Monza GP", [binding])
    assert changes == 1

    # Clearing emits signal and resets state
    registry.clear_active_track_bindings()
    assert changes == 2
    assert registry.get_active_track_bindings() == ("", [])
