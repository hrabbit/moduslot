"""Unit and UI tests for slotforge.ui.widgets.status_bar."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from slotforge.core.config import ConfigManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttConfig, MqttService
from slotforge.ui.widgets.status_bar import (
    FLICKER_COLOR,
    STATUS_BAR_HEIGHT_PX,
    AppStatusBar,
)


def test_status_bar_badges_mqtt_states_flicker_and_inspector_toggle(qtbot: QtBot) -> None:
    """AppStatusBar reflects EventBus badges, MQTT states, activity flicker, and toggle signal."""
    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    status_bar = AppStatusBar(event_bus=bus, mqtt_service=mqtt_svc)
    qtbot.addWidget(status_bar)

    assert status_bar.height() == STATUS_BAR_HEIGHT_PX
    assert status_bar.status_text == "Ready"
    assert status_bar.mqtt_state == "disconnected"
    assert status_bar.mqtt_label_text == "MQTT: Offline"
    assert "MEM:" in status_bar._memory_label.text()

    # Status badge updates
    bus.status_badge_updated.emit("race_engine", "Running")
    assert status_bar.status_text == "race_engine: Running"
    bus.status_badge_updated.emit("", "Idle")
    assert status_bar.status_text == "Idle"

    # MQTT state transitions
    assert "#374151" in status_bar._mqtt_dot.styleSheet()

    bus.mqtt_status_changed.emit("offline")
    assert status_bar.mqtt_state == "offline"
    assert status_bar.mqtt_label_text == "MQTT: Offline"
    assert "#F59E0B" in status_bar._mqtt_dot.styleSheet()

    bus.mqtt_status_changed.emit("connecting")
    assert status_bar.mqtt_state == "connecting"
    assert status_bar.mqtt_label_text == "MQTT: Connecting"
    assert "#F59E0B" in status_bar._mqtt_dot.styleSheet()

    bus.mqtt_status_changed.emit("connected")
    assert status_bar.mqtt_state == "connected"
    assert status_bar.mqtt_label_text == "MQTT: Port 1883"
    assert "#10B981" in status_bar._mqtt_dot.styleSheet()

    # Activity flicker temporarily flashes electric blue then restores green
    mqtt_svc.activity_tick.emit()
    assert status_bar.flicker_active is True
    assert FLICKER_COLOR in status_bar._mqtt_dot.styleSheet()
    # Status change during flicker preserves flicker until timer expires
    bus.mqtt_status_changed.emit("error")
    assert FLICKER_COLOR in status_bar._mqtt_dot.styleSheet()

    qtbot.waitUntil(lambda: not status_bar.flicker_active, timeout=1000)
    assert status_bar.mqtt_label_text == "MQTT: Error"
    assert "#EF4444" in status_bar._mqtt_dot.styleSheet()

    # Inspector toggle emits EventBus.message_inspector_toggled
    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as open_blocker:
        qtbot.mouseClick(status_bar._inspector_btn, Qt.MouseButton.LeftButton)
    assert open_blocker.args == [True]

    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as close_blocker:
        qtbot.mouseClick(status_bar._inspector_btn, Qt.MouseButton.LeftButton)
    assert close_blocker.args == [False]

    # Procedural SVG icons are applied to MQTT indicator and Inspector toggle
    assert not status_bar._inspector_btn.icon().isNull()
    assert not status_bar._mqtt_icon_label.pixmap().isNull()


def test_status_bar_mqtt_pill_click_toggles_service_and_handles_errors(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Clicking the MQTT status pill starts/stops MqttService and handles socket failures."""
    cfg_mgr = ConfigManager(config_path=isolated_runtime_root / "config.json")
    cfg_mgr.set("mqtt", "host", "127.0.0.1")
    cfg_mgr.set("mqtt", "port", 1884)
    cfg_mgr.save_config(cfg_mgr.get_all())

    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    status_bar = AppStatusBar(event_bus=bus, mqtt_service=mqtt_svc, config_manager=cfg_mgr)
    qtbot.addWidget(status_bar)
    status_bar.show()

    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda title, body, level: toasts.append((title, body, level)))

    def _fake_start(config: MqttConfig | None = None) -> bool:
        if config is not None:
            mqtt_svc._config = config
        mqtt_svc._set_status("connected")
        return True

    def _fake_stop() -> None:
        mqtt_svc._set_status("disconnected")

    # Click while disconnected -> starts service and updates LED & port label
    with (
        patch.object(mqtt_svc, "start", side_effect=_fake_start) as mock_start,
        patch.object(mqtt_svc, "stop", side_effect=_fake_stop) as mock_stop,
    ):
        qtbot.mouseClick(status_bar.mqtt_status, Qt.MouseButton.LeftButton)
        mock_start.assert_called_once()
        assert status_bar.mqtt_state == "connected"
        assert status_bar.mqtt_label_text == "MQTT: Port 1884"
        assert "#10B981" in status_bar._mqtt_dot.styleSheet()
        assert ("MQTT Service", "MQTT broker online (127.0.0.1:1884)", "success") in toasts

        # Click while connected -> stops service and transitions to slate Offline LED
        qtbot.mouseClick(status_bar.mqtt_status, Qt.MouseButton.LeftButton)
        mock_stop.assert_called_once()
        assert status_bar.mqtt_state == "disconnected"
        assert status_bar.mqtt_label_text == "MQTT: Offline"
        assert "#374151" in status_bar._mqtt_dot.styleSheet()
        assert ("MQTT Service", "MQTT broker stopped", "info") in toasts

    # Click when start() fails (returns False) -> emits non-blocking warning toast
    with patch.object(mqtt_svc, "start", return_value=False):
        qtbot.mouseClick(status_bar.mqtt_status, Qt.MouseButton.LeftButton)
        assert toasts[-1][0] == "MQTT Service"
        assert toasts[-1][2] == "warning"

    # Click when start() raises OSError -> caught gracefully with warning toast
    with patch.object(mqtt_svc, "start", side_effect=OSError("port in use")):
        qtbot.mouseClick(status_bar.mqtt_status, Qt.MouseButton.LeftButton)
        assert "port in use" in toasts[-1][1]
        assert toasts[-1][2] == "warning"
