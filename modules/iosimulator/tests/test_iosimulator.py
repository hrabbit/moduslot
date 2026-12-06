"""Unit and UI tests for the ESP32 iosimulator module and modeless pop-out window."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.iosimulator.module import IoSimulatorModule
from modules.iosimulator.service import (
    IO_COMMAND_WILDCARD,
    IoSimulatorEngine,
)
from moduslot.core import paths
from moduslot.core.io_discovery import command_topic, endpoint_key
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

    def unsubscribe(self, topic: str) -> None:
        del topic

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True

    def emit_command(
        self,
        module_id: str,
        device_id: str,
        endpoint_id: str,
        payload: dict[str, object],
    ) -> None:
        self.message_received.emit(
            MqttMessage(
                timestamp="2026-12-06T00:00:00Z",
                direction="rx",
                topic=command_topic(module_id, device_id, endpoint_id),
                payload=json.dumps(payload),
            )
        )


def _make_metadata() -> ModuleMetadata:
    return ModuleMetadata(
        id="iosimulator",
        name="IO Simulator",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
        icon="cpu",
        entry_point="modules.iosimulator.module:IoSimulatorModule",
    )


def test_iosimulator_reactive_mqtt_lifecycle_and_window(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """iosimulator waits for MQTT connected, publishes inputs, updates LEDs, and cleans up."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_manager = DatabaseManager()
    event_bus = EventBus()
    mqtt = _FakeMqttService(connected=False)

    mod = IoSimulatorModule(_make_metadata(), mqtt_service=mqtt)
    try:
        mod.initialize(event_bus=event_bus, db_manager=db_manager)
        assert mod.get_view() is None
        assert len(mod.get_status_bar_widgets()) == 1
        assert "Tools" in mod.get_menu_actions()

        # Offline: zero premature MQTT publishes
        assert mqtt.published == []

        # Connect MQTT -> subscribes to command wildcard, does NOT publish hardcoded esp32_sim_01
        mqtt.set_connected(True)
        event_bus.mqtt_status_changed.emit("connected")
        assert IO_COMMAND_WILDCARD in mqtt.subscribed
        assert mqtt.published == []

        # Open modeless pop-out window via status bar pill
        pill = mod.get_status_bar_widgets()[0]
        pill.click()
        win = mod.simulator_window
        assert win is not None
        qtbot.addWidget(win)
        assert win.isVisible()
        assert "Connected" in win.connection_status_label.text()

        # Inbound command updates engine output state cleanly
        mqtt.emit_command("esp32_relay", "esp32_01", "start_gantry", {"state": "red_3"})
        assert isinstance(mod.engine, IoSimulatorEngine)
        assert (
            mod.engine.get_output_state(endpoint_key("esp32_relay", "esp32_01", "start_gantry"))
            == "red_3"
        )
        mqtt.emit_command("esp32_relay", "esp32_01", "track_power", {"power": True})
        assert (
            mod.engine.get_output_state(endpoint_key("esp32_relay", "esp32_01", "track_power"))
            == "on"
        )

        # Teardown closes window and hides pill
        mod.deactivate()
        assert mod.simulator_window is None
        assert not pill.isVisible()
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)


def test_iosimulator_engine_offline_trigger_skips_safely() -> None:
    """Triggering an endpoint while Message service is offline logs a skip and returns False."""
    mqtt = _FakeMqttService(connected=False)
    engine = IoSimulatorEngine(mqtt_service=mqtt)
    logged: list[str] = []
    engine.traffic_logged.connect(logged.append)
    assert engine.trigger_endpoint("esp32_relay", "esp32_01", "sector_1") is False
    assert any("SKIP" in line for line in logged)


def test_io_simulator_status_bar_button_label_and_enabled_visibility(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Status bar pill is named 'IO Simulator' (no ESP32) and follows module enabled state."""
    from moduslot.core.config import ConfigManager
    from moduslot.modules.loader import ModuleManager
    from moduslot.services.mqtt_service import MqttService
    from moduslot.ui.main_window import MainWindow

    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[],
    )

    meta = ModuleMetadata(
        id="iosimulator",
        name="IO Simulator",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
    )
    sim_module = IoSimulatorModule(meta, mqtt_service=mqtt)
    sim_module.initialize(bus, db_mgr)
    monkeypatch.setattr(mod_mgr, "get_all_modules", lambda: {"iosimulator": sim_module})
    monkeypatch.setattr(mod_mgr, "get_enabled_module_ids", lambda: ["iosimulator"])

    window = MainWindow(
        event_bus=bus,
        mqtt_service=mqtt,
        module_manager=mod_mgr,
        config_manager=cfg,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()

    pill = sim_module.status_bar_widget
    assert pill is not None
    assert pill.text() == "IO Simulator"
    assert "ESP32" not in pill.text()
    assert "ESP32" not in pill.toolTip()
    assert pill.isHidden() is False

    # Disabling iosimulator hides the IO Simulator status bar button immediately
    window.refresh_status_bar_modules(enabled_module_ids=set())
    assert pill.isHidden() is True

    # Re-enabling iosimulator restores the IO Simulator status bar button
    window.refresh_status_bar_modules(enabled_module_ids={"iosimulator"})
    assert pill.isHidden() is False

    sim_module.teardown()
    assert pill.isHidden() is True
    db_mgr.close_all()
