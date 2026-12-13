"""Unit and UI tests for the esp32_relay module (SQLite CRUD, MQTT bridge, prefs, status bar)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from modules.esp32_relay.module import Esp32RelayModule
from modules.esp32_relay.preferences_widget import Esp32RelayPreferencesWidget
from modules.esp32_relay.service import ESP32_COMMAND_WILDCARD, Esp32RelayEngine
from modules.esp32_relay.status_bar_widget import Esp32RelayStatusBarWidget
from modules.esp32_relay.storage import MODULE_ID, Esp32DeviceRepository
from moduslot.core import paths
from moduslot.core.io_discovery import command_topic, discovery_topic
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqttService(QObject):
    message_received = Signal(object)

    def __init__(self, *, connected: bool = False) -> None:
        super().__init__()
        self.is_connected = connected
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

    def emit_command(self, device_id: str, endpoint_id: str, payload: dict[str, Any]) -> None:
        self.message_received.emit(
            MqttMessage(
                timestamp=0.0,
                direction="rx",
                topic=command_topic(MODULE_ID, device_id, endpoint_id),
                payload=json.dumps(payload),
            )
        )


def test_esp32_repository_sqlite_crud_and_virtual_devices(tmp_path: Path) -> None:
    """Esp32DeviceRepository persists real & virtual devices, enable flags, renames, and deletes."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_mgr = DatabaseManager()
    repo = Esp32DeviceRepository(db_manager=db_mgr)

    real = repo.add_device("Track Controller 1", "esp32/track_01", device_id="esp32_01")
    virt = repo.add_virtual_device()

    assert real.device_id == "esp32_01"
    assert real.is_virtual is False
    assert real.enabled is True
    assert virt.is_virtual is True
    assert virt.name == "Virtual ESP32 1"
    assert len(repo.get_all_devices()) == 2
    assert len(repo.get_enabled_devices()) == 2

    assert repo.update_device_name(real.device_id, "Main Straight ESP32") is True
    renamed = repo.get_device(real.device_id)
    assert renamed is not None
    assert renamed.name == "Main Straight ESP32"

    assert repo.set_device_enabled(virt.device_id, False) is True
    assert len(repo.get_enabled_devices()) == 1

    assert repo.remove_device(real.device_id) is True
    assert len(repo.get_all_devices()) == 1
    db_mgr.close_all()


def test_esp32_engine_reactive_mqtt_manifests_and_command_forwarding(tmp_path: Path) -> None:
    """Esp32RelayEngine waits for MQTT connected, publishes/clears manifests, and forwards cmds."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_mgr = DatabaseManager()
    bus = EventBus()
    mqtt = _FakeMqttService(connected=False)

    engine = Esp32RelayEngine(db_manager=db_mgr, mqtt_service=mqtt)
    engine.bind_mqtt_lifecycle(bus)

    real = engine.add_device("Track HW", "esp32/hw_01")
    virt = engine.add_virtual_device("Sim ESP32")
    # Offline -> zero manifests published
    assert mqtt.published == []
    assert engine.is_service_running is False

    # Connect Message service -> subscribes and publishes both enabled devices
    mqtt.is_connected = True
    bus.mqtt_status_changed.emit("connected")
    assert engine.is_service_running is True
    assert ESP32_COMMAND_WILDCARD in mqtt.subscribed
    disc_topics = [t for t, p, r in mqtt.published if r and p]
    assert discovery_topic(MODULE_ID, real.device_id) in disc_topics
    assert discovery_topic(MODULE_ID, virt.device_id) in disc_topics

    # Inbound output command updates state and forwards for real device (not virtual)
    mqtt.published.clear()
    mqtt.emit_command(real.device_id, "start_gantry", {"state": "green"})
    assert engine.get_output_state(real.device_id, "start_gantry") == "green"
    assert any(t == "esp32/hw_01/command/start_gantry" for t, _p, _r in mqtt.published)

    mqtt.published.clear()
    mqtt.emit_command(virt.device_id, "track_power", {"power": True})
    assert engine.get_output_state(virt.device_id, "track_power") == "on"
    assert mqtt.published == []

    # Disabling a device clears its retained discovery manifest immediately
    engine.set_device_enabled(virt.device_id, False)
    assert (discovery_topic(MODULE_ID, virt.device_id), "", True) in mqtt.published

    engine.shutdown()
    db_mgr.close_all()


def test_esp32_preferences_and_unified_status_bar_widget(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Preferences widget matches ARC PRO layout (top add buttons + bottom Device Details)."""
    from PySide6.QtWidgets import QMessageBox

    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_mgr = DatabaseManager()
    bus = EventBus()
    mqtt = _FakeMqttService(connected=True)

    meta = ModuleMetadata(
        id=MODULE_ID,
        name="ESP32 Relay",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
    )
    module = Esp32RelayModule(meta, mqtt_service=mqtt)
    module.initialize(bus, db_mgr)

    pill = module.status_bar_widget
    assert isinstance(pill, Esp32RelayStatusBarWidget)
    assert isinstance(pill, QPushButton)
    assert pill.property("statusPill") is True
    assert pill._text_label.text() == "ESP32 Relay"
    assert pill.led_state == "connected"

    prefs = module.get_preferences_widget()
    assert isinstance(prefs, Esp32RelayPreferencesWidget)
    qtbot.addWidget(prefs)
    qtbot.addWidget(pill)
    prefs.show()
    pill.show()

    # Verify aligned section headers and top Add buttons above the device list
    assert prefs.devices_group.title() == "Configured ESP32s"
    assert prefs.detail_group.title() == "Device Details"
    assert prefs.btn_add_device.y() < prefs.device_list.y()
    assert prefs.btn_add_virtual.y() < prefs.device_list.y()

    # Add virtual device via button -> selects it and populates Device Details
    qtbot.mouseClick(prefs.btn_add_virtual, Qt.MouseButton.LeftButton)
    assert prefs.device_list.count() == 1
    assert "[Virtual]" in prefs.device_list.item(0).text()
    assert prefs.name_edit.text() == "Virtual ESP32 1"
    assert prefs.type_label.text() == "Virtual ESP32"
    assert prefs.enabled_checkbox.isChecked() is True

    # Toggle enabled checkbox in Device Details -> persists enabled=False
    prefs.enabled_checkbox.setChecked(False)
    assert isinstance(module.engine, Esp32RelayEngine)
    assert len(module.engine.repository.get_enabled_devices()) == 0

    # Left-clicking unified status bar pill toggles service off then on
    qtbot.mouseClick(pill, Qt.MouseButton.LeftButton)
    assert pill.led_state == "offline"
    qtbot.mouseClick(pill, Qt.MouseButton.LeftButton)
    assert pill.led_state == "connected"

    # Context menu builds cleanly
    menu = pill.build_context_menu()
    assert len(menu.actions()) >= 2

    # Inline rename in Device Details updates SQLite and list
    prefs.name_edit.setText("Renamed Virtual ESP32")
    qtbot.mouseClick(prefs.btn_rename, Qt.MouseButton.LeftButton)
    assert "Renamed Virtual ESP32" in prefs.device_list.item(0).text()

    # Remove Device button prompts confirmation and deletes from SQLite
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes),
    )
    qtbot.mouseClick(prefs.btn_remove, Qt.MouseButton.LeftButton)
    assert prefs.device_list.count() == 0
    assert prefs.device_id_label.text() == "—"
    prefs.save_settings()

    # Exercise Add ESP32 Device dialog and empty-name guards
    from modules.esp32_relay.preferences_widget import _AddEsp32DeviceDialog

    dlg = _AddEsp32DeviceDialog(prefs)
    qtbot.addWidget(dlg)
    dlg.name_edit.setText("Desk ESP32")
    dlg.prefix_edit.setText("esp32/desk")
    assert dlg.name_edit.text() == "Desk ESP32"

    # Offline toggle emits warning toast and returns False
    mqtt.is_connected = False
    bus.mqtt_status_changed.emit("disconnected")
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    assert module.toggle_service() is False
    assert any("Message service is offline" in msg for _t, msg, _lvl in toasts)

    # Repository edge cases (missing / empty IDs)
    assert module.engine.repository.get_device("") is None
    assert module.engine.repository.get_device("missing") is None
    assert module.engine.repository.update_device_name("", "x") is False
    assert module.engine.repository.set_device_enabled("", True) is False
    assert module.engine.repository.remove_device("") is False

    module.deactivate()
    assert pill.isHidden() is True
    db_mgr.close_all()


def test_esp32_marshal_pause_manifest_and_inbound_mqtt_bridge(tmp_path: Path) -> None:
    """Real & virtual ESP32 devices advertise marshal_pause and bridge inbound hardware triggers."""
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = _FakeMqttService()
    mqtt.is_connected = True

    engine = Esp32RelayEngine(db_manager=db_mgr, mqtt_service=mqtt)
    try:
        engine.bind_mqtt_lifecycle(bus)
        real_dev = engine.add_device("Track Box", "esp32/track_01")
        virt_dev = engine.add_virtual_device("Virt Box")

        # Both real and virtual manifests include marshal_pause (input, trigger)
        for dev in (real_dev, virt_dev):
            matching = [
                json.loads(payload)
                for topic, payload, _retain in mqtt.published
                if topic == f"moduslot/io/discovery/esp32_relay/{dev.device_id}" and payload
            ]
            assert matching
            eps = {ep["endpoint_id"]: ep for ep in matching[-1]["endpoints"]}
            assert "marshal_pause" in eps
            assert eps["marshal_pause"]["label"] == "Marshal Pause / Resume"
            assert eps["marshal_pause"]["direction"] == "input"
            assert eps["marshal_pause"]["kind"] == "trigger"

        # Real device subscribed to <topic_prefix>/event/#
        assert "esp32/track_01/event/#" in mqtt.subscribed

        # Inbound hardware trigger on esp32/track_01/event/marshal_pause republishes to IO event bus
        mqtt.message_received.emit(
            MqttMessage(
                timestamp="2026-12-13T00:00:00Z",
                direction="rx",
                topic="esp32/track_01/event/marshal_pause",
                payload=json.dumps({"pressed": True}),
                retain=False,
            )
        )
        expected_topic = f"moduslot/io/event/esp32_relay/{real_dev.device_id}/marshal_pause"
        event_msgs = [
            json.loads(payload)
            for topic, payload, _retain in mqtt.published
            if topic == expected_topic
        ]
        assert len(event_msgs) == 1
        assert event_msgs[0]["pressed"] is True
        assert event_msgs[0]["action"] == "toggle"
        assert isinstance(event_msgs[0]["timestamp_ms"], int)
    finally:
        engine.shutdown()
        db_mgr.close_all()
        paths.set_runtime_root(None)
