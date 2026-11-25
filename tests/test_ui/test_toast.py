"""Unit and UI tests for slotforge.ui.widgets.toast."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from slotforge.services.event_bus import EventBus
from slotforge.ui.widgets.toast import ToastManager


def test_toast_manager_event_bus_queueing_styling_and_auto_dismiss(qtbot: QtBot) -> None:
    """ToastManager displays EventBus toasts, stacks multiple cards, and auto-dismisses."""
    host = QWidget()
    host.resize(800, 600)
    qtbot.addWidget(host)
    host.show()

    bus = EventBus()
    manager = ToastManager(parent=host, event_bus=bus, default_duration_ms=80)

    assert manager.active_count == 0
    assert not manager.isVisible()

    # Trigger via EventBus
    bus.toast_requested.emit("Lap Recorded", "Lane 2: 4.102s", "success")
    assert manager.active_count == 1
    assert manager.isVisible()
    first_toast = manager.active_toasts[0]
    assert first_toast.level == "success"
    assert "#10B981" in first_toast.styleSheet()

    # Stack a second toast with unknown level (falls back to info/#38BDF8)
    second_toast = manager.show_toast("Alert", "Check sensor", level="unknown", duration_ms=150)
    assert manager.active_count == 2
    assert second_toast.level == "info"
    assert "#38BDF8" in second_toast.styleSheet()

    # Dismissing an already-removed toast is a safe no-op
    manager.dismiss_toast(first_toast)
    assert manager.active_count == 1
    manager.dismiss_toast(first_toast)
    assert manager.active_count == 1

    # Remaining toast auto-dismisses and hides overlay
    qtbot.waitUntil(lambda: manager.active_count == 0, timeout=1500)
    assert not manager.isVisible()
