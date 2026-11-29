"""Tests for ArcProStatusBarWidget LED color transitions, tooltips, and click navigation."""

from __future__ import annotations

from PySide6.QtCore import Qt

from modules.scalextric_arc_pro.status_bar_widget import (
    LED_COLOR_GRAY,
    LED_COLOR_GREEN,
    LED_COLOR_ORANGE,
    ArcProStatusBarWidget,
)
from slotforge.services.event_bus import EventBus


def test_status_bar_led_transitions_and_tooltips(qtbot) -> None:
    event_bus = EventBus()
    widget = ArcProStatusBarWidget(event_bus=event_bus)
    qtbot.addWidget(widget)

    # Gray: no devices connected, Bluetooth OK, autostart disabled
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": False,
            "total_devices": 0,
            "connected_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "inactive"
    assert widget.led_color == LED_COLOR_GRAY
    assert "0/0 Connected" in widget.toolTip()
    assert "Bluetooth OK" in widget.toolTip()

    # Green: all configured devices connected
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "total_devices": 2,
            "connected_devices": 2,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "connected"
    assert widget.led_color == LED_COLOR_GREEN
    assert widget.toolTip() == "ARC PRO: 2/2 Connected | Bluetooth OK"

    # Orange: partial connection (1/2)
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "total_devices": 2,
            "connected_devices": 1,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "warning"
    assert widget.led_color == LED_COLOR_ORANGE
    assert widget.toolTip() == "ARC PRO: 1/2 Connected | Bluetooth OK"

    # Orange: autostart enabled with 0/1 connected
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "total_devices": 1,
            "connected_devices": 0,
            "failed_devices": 1,
        }
    )
    assert widget.led_state == "warning"
    assert widget.led_color == LED_COLOR_ORANGE

    # Orange: Bluetooth adapter unavailable
    widget.update_status(
        {
            "adapter_available": False,
            "autostart": False,
            "total_devices": 1,
            "connected_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "warning"
    assert widget.led_color == LED_COLOR_ORANGE
    assert "Bluetooth Adapter Unavailable" in widget.toolTip()


def test_status_bar_click_requests_arc_pro_preferences(qtbot) -> None:
    event_bus = EventBus()
    requested: list[str] = []
    event_bus.preferences_requested.connect(requested.append)

    widget = ArcProStatusBarWidget(event_bus=event_bus)
    qtbot.addWidget(widget)
    widget.show()

    clicked_count = 0

    def _on_click() -> None:
        nonlocal clicked_count
        clicked_count += 1

    widget.clicked.connect(_on_click)
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)

    assert clicked_count == 1
    assert requested == ["scalextric_arc_pro"]
