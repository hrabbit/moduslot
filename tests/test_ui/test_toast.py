"""Unit and UI tests for slotforge.ui.widgets.toast."""

from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMainWindow, QToolBar, QWidget
from pytestqt.qtbot import QtBot

from slotforge.core.theme import ThemeManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.widgets.toast import (
    OVERLAY_MARGIN_X_PX,
    OVERLAY_MARGIN_Y_PX,
    TOAST_STACK_GAP_PX,
    TOAST_WIDTH_PX,
    ToastManager,
)


def test_toast_manager_event_bus_queueing_styling_and_auto_dismiss(qtbot: QtBot) -> None:
    """ToastManager displays EventBus toasts, stacks downward in top-right, and auto-dismisses."""
    host = QWidget()
    host.resize(800, 600)
    qtbot.addWidget(host)
    host.show()

    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern", "Dark")

    bus = EventBus()
    manager = ToastManager(
        parent=host,
        event_bus=bus,
        theme_manager=theme_mgr,
        default_duration_ms=600,
    )

    assert manager.active_count == 0
    assert not manager.isVisible()

    # Trigger via EventBus
    bus.toast_requested.emit("Lap Recorded", "Lane 2: 4.102s", "success")
    assert manager.active_count == 1
    assert manager.isVisible()
    first_toast = manager.active_toasts[0]
    assert first_toast.level == "success"
    assert "#10B981" in first_toast.styleSheet()

    # Verify top-right quadrant anchoring relative to parent geometry
    expected_x = host.width() - TOAST_WIDTH_PX - OVERLAY_MARGIN_X_PX
    assert manager.x() == expected_x
    assert manager.y() == OVERLAY_MARGIN_Y_PX
    assert manager.x() > host.width() // 2
    assert manager.y() < host.height() // 2

    # Stack a second toast with unknown level (falls back to info/#38BDF8)
    second_toast = manager.show_toast("Alert", "Check sensor", level="unknown", duration_ms=600)
    assert manager.active_count == 2
    assert second_toast.level == "info"
    assert "#38BDF8" in second_toast.styleSheet()

    # Stack a third toast with danger severity
    danger_toast = manager.show_toast("Fault", "Overcurrent", level="danger", duration_ms=600)
    assert danger_toast.level == "danger"
    assert "#EF4444" in danger_toast.styleSheet()

    # Wait for slide-in animations to settle and verify downward vertical stacking
    expected_second_y = first_toast.height() + TOAST_STACK_GAP_PX
    qtbot.waitUntil(
        lambda: second_toast.pos() == QPoint(0, expected_second_y),
        timeout=1000,
    )
    assert second_toast.y() > first_toast.y()
    assert danger_toast.y() > second_toast.y()

    # Theme switching updates active toast QSS dynamically
    theme_mgr.apply_theme("Modern", "Light")
    light_tokens = theme_mgr.get_tokens()
    assert light_tokens["bg_card"] in second_toast.styleSheet()
    assert light_tokens["border_subtle"] in second_toast.styleSheet()

    # Dismissing first toast smoothly restacks remaining toast to y=0
    manager.dismiss_toast(first_toast)
    assert manager.active_count == 2
    qtbot.waitUntil(lambda: second_toast.pos() == QPoint(0, 0), timeout=1000)

    # Dismissing an already-removed toast is a safe no-op
    manager.dismiss_toast(first_toast)
    assert manager.active_count == 2

    # Remaining toasts auto-dismiss and hide overlay
    qtbot.waitUntil(lambda: manager.active_count == 0, timeout=2000)
    assert not manager.isVisible()


def test_toast_manager_clears_main_window_menu_and_toolbar(qtbot: QtBot) -> None:
    """When parented to a QMainWindow, ToastManager positions below menuBar and button_bar."""

    class _MainWindowWithBar(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.button_bar = QToolBar("Actions", self)
            self.button_bar.setFixedHeight(38)
            self.addToolBar(self.button_bar)

    win = _MainWindowWithBar()
    win.resize(1000, 700)
    win.menuBar().addMenu("File")
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    bus = EventBus()
    manager = ToastManager(parent=win, event_bus=bus, default_duration_ms=500)
    manager.show_toast("MQTT Service", "MQTT broker online (127.0.0.1:1883)", level="success")

    min_expected_y = win.button_bar.height() + 12
    assert manager.y() >= min_expected_y
    assert manager.x() == win.width() - TOAST_WIDTH_PX - OVERLAY_MARGIN_X_PX
    assert manager.y() + manager.height() < win.height() // 2
