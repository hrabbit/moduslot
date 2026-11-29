"""Tests for ArcProStatusBarWidget LED color transitions, tooltips, and fallback clicks."""

from __future__ import annotations

from PySide6.QtCore import Qt

from modules.scalextric_arc_pro.status_bar_widget import (
    LED_COLOR_GRAY,
    LED_COLOR_GREEN,
    LED_COLOR_ORANGE,
    LED_COLOR_RED,
    ArcProStatusBarWidget,
)
from slotforge.services.event_bus import EventBus


def test_status_bar_led_transitions_and_tooltips(qtbot) -> None:
    event_bus = EventBus()
    widget = ArcProStatusBarWidget(event_bus=event_bus)
    qtbot.addWidget(widget)

    # Gray: offline, Bluetooth OK, autostart disabled
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": False,
            "service_running": False,
            "total_devices": 0,
            "connected_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "offline"
    assert widget.led_color == LED_COLOR_GRAY
    assert widget.toolTip() == "ARC PRO: Offline • Click to connect"

    # Green: all configured devices connected
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "service_running": True,
            "total_devices": 2,
            "connected_devices": 2,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "connected"
    assert widget.led_color == LED_COLOR_GREEN
    assert widget.toolTip() == "ARC PRO: Online (Connected: 2/2) • Click to disconnect"

    # Orange: partial connection (1/2)
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "service_running": True,
            "total_devices": 2,
            "connected_devices": 1,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "connecting"
    assert widget.led_color == LED_COLOR_ORANGE
    assert widget.toolTip() == "ARC PRO: Connecting... • Click to cancel"

    # Orange: service running with failed/reconnecting device
    widget.update_status(
        {
            "adapter_available": True,
            "autostart": True,
            "service_running": True,
            "total_devices": 1,
            "connected_devices": 0,
            "failed_devices": 1,
        }
    )
    assert widget.led_state == "connecting"
    assert widget.led_color == LED_COLOR_ORANGE

    # Red: Bluetooth adapter unavailable
    widget.update_status(
        {
            "adapter_available": False,
            "autostart": False,
            "service_running": False,
            "total_devices": 1,
            "connected_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "error"
    assert widget.led_color == LED_COLOR_RED
    assert widget.toolTip() == "ARC PRO: Bluetooth Adapter Missing • Click to inspect"


def test_status_bar_click_requests_arc_pro_preferences_without_module(qtbot) -> None:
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
