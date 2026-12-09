"""Unit and UI tests for moduslot.ui.widgets.inspector_drawer."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import paho.mqtt.client as mqtt
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.widgets.inspector_drawer import (
    DEFAULT_WINDOW_HEIGHT_PX,
    DEFAULT_WINDOW_WIDTH_PX,
    MIN_WINDOW_HEIGHT_PX,
    MIN_WINDOW_WIDTH_PX,
    OFFLINE_WARNING_MESSAGE,
    PRESET_LAP1_PAYLOAD,
    PRESET_LAP1_TOPIC,
    PRESET_TOAST_PAYLOAD,
    PRESET_TOAST_TOPIC,
    STANDARD_PUBLISH_TOPICS,
    MessageInspectorDrawer,
    MessageInspectorWindow,
)


def _make_connected_mqtt(bus: EventBus) -> tuple[MqttService, MagicMock]:
    mock_client = MagicMock(spec=mqtt.Client)
    mock_client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_SUCCESS)
    service = MqttService(event_bus=bus)
    with patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client):
        service.start()
        mock_client.on_connect(mock_client, None, None, 0, None)
    return service, mock_client


def test_inspector_drawer_toggle_filtering_selection_and_clear(qtbot: QtBot) -> None:
    """MessageInspectorWindow pops out, filters messages, formats JSON, and clears."""
    bus = EventBus()
    mqtt_svc, mock_client = _make_connected_mqtt(bus)
    drawer = MessageInspectorWindow(event_bus=bus, mqtt_service=mqtt_svc)
    qtbot.addWidget(drawer)

    assert MessageInspectorDrawer is MessageInspectorWindow
    assert drawer.isWindow() is True
    assert drawer.is_open is False
    assert not drawer.isVisible()
    assert drawer.minimumWidth() == MIN_WINDOW_WIDTH_PX
    assert drawer.minimumHeight() == MIN_WINDOW_HEIGHT_PX
    assert drawer.width() >= DEFAULT_WINDOW_WIDTH_PX
    assert drawer.height() >= DEFAULT_WINDOW_HEIGHT_PX

    # Open via EventBus
    bus.message_inspector_toggled.emit(True)
    assert drawer.is_open is True
    assert drawer.isVisible() is True
    assert not drawer.offline_banner.isVisible()

    # Publish outgoing JSON and receive incoming plain text
    mqtt_svc.publish("sensors/lane1", '{"lap": 1, "ms": 4210}', qos=1, retain=True)
    incoming = SimpleNamespace(
        topic="track/status",
        payload=b"GREEN_FLAG",
        qos=0,
        retain=False,
    )
    mock_client.on_message(mock_client, None, incoming)

    assert drawer.table.rowCount() == 2
    assert drawer.table.item(0, 1).text() == "OUT"
    assert drawer.table.item(1, 1).text() == "IN"

    # Selecting JSON row pretty-prints into detail_pane
    drawer.table.selectRow(0)
    assert '"lap": 1' in drawer.detail_pane.toPlainText()
    assert "\n" in drawer.detail_pane.toPlainText()

    # Selecting plain-text row shows raw text
    drawer.table.selectRow(1)
    assert drawer.detail_pane.toPlainText() == "GREEN_FLAG"

    # Topic prefix and search filtering
    drawer.prefix_combo.setCurrentText("sensors/")
    assert drawer.table.rowCount() == 1
    assert drawer.table.item(0, 2).text() == "sensors/lane1"

    drawer.prefix_combo.setCurrentText("")
    drawer.search_input.setText("green")
    assert drawer.table.rowCount() == 1
    assert drawer.table.item(0, 2).text() == "track/status"

    # Clearing selection clears detail pane
    drawer.table.clearSelection()
    drawer.table.setCurrentCell(-1, -1)
    drawer._on_selection_changed()
    assert drawer.detail_pane.toPlainText() == ""

    # Clear button empties history and table
    drawer.search_input.setText("")
    qtbot.mouseClick(drawer.clear_btn, Qt.MouseButton.LeftButton)
    assert drawer.table.rowCount() == 0
    assert mqtt_svc.get_history() == []

    # Close button emits EventBus.message_inspector_toggled(False) and hides window
    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as close_blocker:
        qtbot.mouseClick(drawer.close_btn, Qt.MouseButton.LeftButton)
    assert close_blocker.args == [False]
    assert drawer.is_open is False
    assert not drawer.isVisible()

    # Re-open, then close via OS titlebar closeEvent -> emits message_inspector_toggled(False)
    bus.message_inspector_toggled.emit(True)
    assert drawer.is_open is True
    assert drawer.isVisible() is True
    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as os_close_blocker:
        drawer.close()
    assert os_close_blocker.args == [False]
    assert drawer.is_open is False
    assert not drawer.isVisible()

    # Re-open and disconnect -> window stays open with offline banner visible
    bus.message_inspector_toggled.emit(True)
    assert drawer.isVisible() is True
    bus.mqtt_status_changed.emit("disconnected")
    assert drawer.isVisible() is True
    assert drawer.offline_banner.isVisible() is True

    drawer.close()
    mqtt_svc.stop()


def test_inspector_drawer_publisher_bar_presets_publish_and_offline_warning(
    qtbot: QtBot,
) -> None:
    """Publisher Bar populates topics, applies presets, publishes, and warns when offline."""
    bus = EventBus()
    mqtt_svc, mock_client = _make_connected_mqtt(bus)
    drawer = MessageInspectorDrawer(event_bus=bus, mqtt_service=mqtt_svc)
    qtbot.addWidget(drawer)

    toasts: list[tuple[str, str, str]] = []
    badges: list[tuple[str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    bus.status_badge_updated.connect(lambda k, v: badges.append((k, v)))

    # Standard topics are pre-populated and editable
    assert drawer.publish_topic_combo.isEditable()
    topics = [
        drawer.publish_topic_combo.itemText(i) for i in range(drawer.publish_topic_combo.count())
    ]
    assert tuple(topics) == STANDARD_PUBLISH_TOPICS

    # Preset: Toast populates topic and payload
    qtbot.mouseClick(drawer.preset_toast_btn, Qt.MouseButton.LeftButton)
    assert drawer.publish_topic_combo.currentText() == PRESET_TOAST_TOPIC
    assert drawer.publish_payload_input.text() == PRESET_TOAST_PAYLOAD

    # Publish toast topic invokes MqttService.publish()
    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    mock_client.publish.assert_called_with(
        PRESET_TOAST_TOPIC,
        payload=PRESET_TOAST_PAYLOAD,
        qos=0,
        retain=False,
    )
    assert ("mqtt_publisher", f"Published: {PRESET_TOAST_TOPIC}") in badges

    # Preset: Lap 1 Trigger populates topic and payload, and publishes with info toast
    qtbot.mouseClick(drawer.preset_lap1_btn, Qt.MouseButton.LeftButton)
    assert drawer.publish_topic_combo.currentText() == PRESET_LAP1_TOPIC
    assert drawer.publish_payload_input.text() == PRESET_LAP1_PAYLOAD

    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    mock_client.publish.assert_called_with(
        PRESET_LAP1_TOPIC,
        payload=PRESET_LAP1_PAYLOAD,
        qos=0,
        retain=False,
    )
    assert ("Message service", f"Published message to {PRESET_LAP1_TOPIC}", "info") in toasts

    # Custom topic typing works
    drawer.publish_topic_combo.setCurrentText("moduslot/custom/test")
    drawer.publish_payload_input.setText("hello")
    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    mock_client.publish.assert_called_with(
        "moduslot/custom/test",
        payload="hello",
        qos=0,
        retain=False,
    )

    # Empty topic emits warning toast without publishing
    toasts.clear()
    drawer.publish_topic_combo.setCurrentText("   ")
    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    assert toasts == [("Message service", "Topic cannot be empty.", "warning")]

    # Publish failure from client emits offline warning toast
    toasts.clear()
    drawer.publish_topic_combo.setCurrentText("moduslot/diagnostics/ping")
    mock_client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_NO_CONN)
    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    assert toasts == [("Message service", OFFLINE_WARNING_MESSAGE, "warning")]

    # Toggle publisher bar visibility
    bus.message_inspector_toggled.emit(True)
    assert drawer.publisher_bar.isVisible() is True
    drawer.toggle_publisher_btn.setChecked(False)
    assert drawer.publisher_bar.isVisible() is False
    drawer.toggle_publisher_btn.setChecked(True)
    assert drawer.publisher_bar.isVisible() is True

    # Offline broker emits warning toast
    mqtt_svc.stop()
    toasts.clear()
    drawer.publish_topic_combo.setCurrentText("moduslot/toast")
    qtbot.mouseClick(drawer.publish_btn, Qt.MouseButton.LeftButton)
    assert toasts == [("Message service", OFFLINE_WARNING_MESSAGE, "warning")]
