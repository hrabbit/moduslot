"""Unit and UI tests for slotforge.ui.widgets.status_bar."""

from __future__ import annotations

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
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
    assert "#F59E0B" in status_bar._mqtt_dot.styleSheet()

    bus.mqtt_status_changed.emit("connecting")
    assert status_bar.mqtt_state == "connecting"
    assert "#F59E0B" in status_bar._mqtt_dot.styleSheet()

    bus.mqtt_status_changed.emit("connected")
    assert status_bar.mqtt_state == "connected"
    assert "#10B981" in status_bar._mqtt_dot.styleSheet()

    # Activity flicker temporarily flashes electric blue then restores green
    mqtt_svc.activity_tick.emit()
    assert status_bar.flicker_active is True
    assert FLICKER_COLOR in status_bar._mqtt_dot.styleSheet()
    # Status change during flicker preserves flicker until timer expires
    bus.mqtt_status_changed.emit("error")
    assert FLICKER_COLOR in status_bar._mqtt_dot.styleSheet()

    qtbot.waitUntil(lambda: not status_bar.flicker_active, timeout=1000)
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
