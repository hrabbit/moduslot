"""Unified single-button global status bar widget for ESP32 Relay."""

from __future__ import annotations

from typing import Any, override

import shiboken6
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from modules.esp32_relay.storage import MODULE_ID
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager, get_icon_manager

STATUS_ICON_SIZE = QSize(14, 14)

LED_COLOR_GREEN = "#10B981"
LED_COLOR_GRAY = "#6B7280"
LED_COLOR_ORANGE = "#F59E0B"

_STATE_COLORS: dict[str, str] = {
    "connected": LED_COLOR_GREEN,
    "warning": LED_COLOR_ORANGE,
    "offline": LED_COLOR_GRAY,
}

_STATE_ICON_TOKENS: dict[str, str] = {
    "connected": "accent-success",
    "warning": "accent-warning",
    "offline": "text-secondary",
}


class Esp32RelayStatusBarWidget(QPushButton):
    """Unified single-button global status bar control for ESP32 Relay."""

    service_toggled = Signal(bool)

    def __init__(
        self,
        *,
        module: Any | None = None,
        event_bus: EventBus | None = None,
        icon_manager: IconManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("esp32_relay_status_pill")
        self.setProperty("statusPill", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(20)
        self.setFlat(False)

        self._module = module
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._led_state = "offline"
        self._led_color = LED_COLOR_GRAY
        self._service_running = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(6)

        self._icon_label = QLabel(self)
        self._icon_label.setObjectName("esp32_relay_status_icon")
        self._icon_label.setFixedSize(STATUS_ICON_SIZE)
        self._icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._led_dot = QLabel(self)
        self._led_dot.setObjectName("esp32_relay_led_dot")
        self._led_dot.setFixedSize(10, 10)
        self._led_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._text_label = QLabel("ESP32 Relay", self)
        self._text_label.setObjectName("esp32_relay_status_label")
        self._text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout.addWidget(self._icon_label)
        layout.addWidget(self._led_dot)
        layout.addWidget(self._text_label)

        self.clicked.connect(self._on_left_clicked)
        self._icon_manager.icons_updated.connect(self._refresh_icon)
        self._refresh_icon()
        self.update_status({"service_running": False, "enabled_devices": 0, "total_devices": 0})

    @override
    def sizeHint(self) -> QSize:
        layout = self.layout()
        if layout is not None:
            hint = layout.sizeHint()
            return QSize(max(hint.width() + 4, 96), 20)
        return super().sizeHint()

    @override
    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    @property
    def led_state(self) -> str:
        """Return the current LED state (``connected`` or ``offline``)."""
        return self._led_state

    @property
    def led_color(self) -> str:
        """Return the active hex color rendered on the status LED."""
        return self._led_color

    def update_status(self, summary: dict[str, Any]) -> None:
        """Update LED color, icon tint, and tooltip from an engine status summary."""
        if not shiboken6.isValid(self):
            return
        running = bool(summary.get("service_running", False))
        enabled = int(summary.get("enabled_devices", 0))
        total = int(summary.get("total_devices", 0))
        self._service_running = running

        if running:
            state = "connected"
            tooltip = f"ESP32 Relay: Online ({enabled}/{total} enabled) • Click to stop"
        else:
            state = "offline"
            tooltip = "ESP32 Relay: Offline • Click to start"

        self._led_state = state
        self._led_color = _STATE_COLORS[state]
        self._led_dot.setStyleSheet(
            f"background-color: {self._led_color}; border: none; border-radius: 5px; padding: 0px;"
        )
        self.setToolTip(tooltip)
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        if not shiboken6.isValid(self):
            return
        token = _STATE_ICON_TOKENS.get(self._led_state, "text-secondary")
        icon_name = "cpu" if self._icon_manager.has_icon("cpu") else "mqtt_online"
        pixmap = self._icon_manager.get_pixmap(icon_name, color_token=token, size=STATUS_ICON_SIZE)
        if not pixmap.isNull():
            self._icon_label.setPixmap(pixmap)

    def _toggle_service(self) -> bool | None:
        if self._module is None or not hasattr(self._module, "toggle_service"):
            self._open_preferences()
            return None
        running = bool(self._module.toggle_service())
        self._service_running = running
        self.service_toggled.emit(running)
        return running

    def _open_preferences(self) -> None:
        self._event_bus.preferences_requested.emit(MODULE_ID)

    def build_context_menu(self) -> QMenu:
        """Construct the right-click context menu for service control and configuration."""
        menu = QMenu(self)
        menu.setObjectName("esp32_relay_status_context_menu")
        toggle_label = "Stop Service" if self._service_running else "Start Service"
        toggle_action = menu.addAction(toggle_label)
        toggle_action.setEnabled(self._module is not None)
        toggle_action.triggered.connect(self._toggle_service)
        menu.addSeparator()
        configure_action = menu.addAction("Configure ESP32 Relay...")
        configure_action.triggered.connect(self._open_preferences)
        return menu

    def _exec_context_menu(self, menu: QMenu, global_pos: QPoint) -> None:
        menu.exec(global_pos)

    def _on_left_clicked(self) -> None:
        self._toggle_service()

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            menu = self.build_context_menu()
            self._exec_context_menu(menu, event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)
