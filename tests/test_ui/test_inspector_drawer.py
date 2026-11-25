"""Unit and UI tests for slotforge.ui.widgets.inspector_drawer."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import paho.mqtt.client as mqtt
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.widgets.inspector_drawer import (
    DRAWER_OPEN_HEIGHT_PX,
    MessageInspectorDrawer,
)


def _make_connected_mqtt(bus: EventBus) -> tuple[MqttService, MagicMock]:
    mock_client = MagicMock(spec=mqtt.Client)
    mock_client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_SUCCESS)
    service = MqttService(event_bus=bus)
    with patch("slotforge.services.mqtt_service.mqtt.Client", return_value=mock_client):
        service.start()
        mock_client.on_connect(mock_client, None, None, 0, None)
    return service, mock_client


def test_inspector_drawer_toggle_filtering_selection_and_clear(qtbot: QtBot) -> None:
    """MessageInspectorDrawer toggles open/closed, filters messages, formats JSON, and clears."""
    bus = EventBus()
    mqtt_svc, mock_client = _make_connected_mqtt(bus)
    drawer = MessageInspectorDrawer(event_bus=bus, mqtt_service=mqtt_svc)
    qtbot.addWidget(drawer)

    assert drawer.is_open is False
    assert drawer.height() == 0

    # Open via EventBus
    bus.message_inspector_toggled.emit(True)
    assert drawer.is_open is True
    assert drawer.height() == DRAWER_OPEN_HEIGHT_PX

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

    # Close button emits EventBus.message_inspector_toggled(False) and collapses drawer
    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as close_blocker:
        qtbot.mouseClick(drawer.close_btn, Qt.MouseButton.LeftButton)
    assert close_blocker.args == [False]
    assert drawer.is_open is False
    assert drawer.maximumHeight() == 0
    assert not drawer.isVisible()

    mqtt_svc.stop()
