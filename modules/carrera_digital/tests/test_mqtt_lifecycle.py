"""Tests for reactive MQTT lifecycle, manifest publishing/clearing, and virtual CU commands."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.carrera_digital.module import CarreraDigitalModule
from modules.carrera_digital.service import CarreraDigitalEngine
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.core.io_discovery import command_topic, discovery_topic
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqtt(QObject):
    message_received = Signal(object)

    def __init__(self, *, connected: bool = False) -> None:
        super().__init__()
        self.is_connected = connected
        self.published: list[tuple[str, str, int, bool]] = []
        self.subscribed: list[str] = []
        self.unsubscribed: list[str] = []

    def subscribe(self, topic: str, _callback: Any = None) -> bool:
        self.subscribed.append(topic)
        return True

    def unsubscribe(self, topic: str, _callback: Any = None) -> bool:
        self.unsubscribed.append(topic)
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        if not self.is_connected:
            return False
        self.published.append((topic, payload, qos, retain))
        return True

    def inject(self, topic: str, payload: str) -> None:
        self.message_received.emit(
            MqttMessage(
                topic=topic,
                payload=payload,
                timestamp=datetime.now(),
                direction="incoming",
                qos=0,
                retain=False,
            )
        )


def test_reactive_mqtt_lifecycle_manifests_and_virtual_cu_commands(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """CarreraDigitalModule publishes/clears manifests reactively and handles virtual commands."""
    del qtbot
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()
    mqtt: Any = _FakeMqtt(connected=False)

    meta = ModuleMetadata(
        id="carrera_digital",
        name="Carrera Digital",
        version="1.0.0",
        description="Carrera Digital",
        author="ModuSlot Team",
        icon="cpu",
        entry_point="modules.carrera_digital.module:CarreraDigitalModule",
        has_view=False,
    )
    mod = CarreraDigitalModule(meta, mqtt_service=mqtt, config_manager=cfg)
    try:
        mod.initialize(event_bus=bus, db_manager=db_mgr)
        assert mod.get_view() is None
        assert len(mod.get_status_bar_widgets()) == 1
        engine = mod.get_engine()
        assert isinstance(engine, CarreraDigitalEngine)

        # Offline: nothing published; toggle emits warning toast
        toasts: list[tuple[str, str, str]] = []
        bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
        assert mod.toggle_service() is False
        assert len(toasts) == 1
        assert mqtt.published == []

        # Add Virtual CU while offline -> still no publish
        vcu = engine.add_virtual_device("Desk Virtual CU")
        assert mqtt.published == []

        # MQTT connects -> publishes retained IoDeviceManifest and auto-starts CU service
        mqtt.is_connected = True
        bus.mqtt_status_changed.emit("connected")
        assert mod.is_service_running() is True
        disc_topic = discovery_topic("carrera_digital", vcu.id)
        assert any(t == disc_topic and retain and p for t, p, _q, retain in mqtt.published)

        # Send commands to Virtual CU via MQTT -> updates virtual_state in memory
        mqtt.inject(
            command_topic("carrera_digital", vcu.id, "car_control"),
            json.dumps({"command": "set_speed", "address": 2, "value": 11}),
        )
        mqtt.inject(
            command_topic("carrera_digital", vcu.id, "position_tower"),
            json.dumps({"command": "set_lap", "value": 7}),
        )
        assert engine.service.virtual_state[vcu.id]["speeds"][2] == 11
        assert engine.service.virtual_state[vcu.id]["lap"] == 7

        # Disabling device clears retained manifest
        engine.set_device_enabled(vcu.id, False)
        assert mqtt.published[-1] == (disc_topic, "", 0, True)

        # Re-enabling republishes manifest
        engine.set_device_enabled(vcu.id, True)
        assert mqtt.published[-1][0] == disc_topic and mqtt.published[-1][1] != ""

        # Rename, add physical, remove, and malformed MQTT payload handling
        assert engine.rename_device(vcu.id, "Renamed Virtual CU") is True
        usb = engine.add_device(name="USB CU", device_path="/dev/ttyUSB0")
        assert engine.remove_device(usb.id) is True
        mqtt.inject(command_topic("carrera_digital", vcu.id, "start_lights"), "not-json")
        mqtt.inject(command_topic("carrera_digital", vcu.id, "start_lights"), '"scalar"')

        # Disconnect stops service; start/stop/preferences hooks work cleanly
        bus.mqtt_status_changed.emit("disconnected")
        assert mod.is_service_running() is False
        mqtt.is_connected = True
        assert mod.start_service() is True
        mod.stop_service()
        assert mod.is_service_running() is False
        prefs = mod.get_preferences_widget()
        assert prefs is not None
        prefs.deleteLater()

        # Deactivate clears manifests, unsubscribes, and stops service
        mod.deactivate()
        assert mod.is_service_running() is False
        assert any(t == disc_topic and p == "" and retain for t, p, _q, retain in mqtt.published)
        assert mqtt.unsubscribed
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
