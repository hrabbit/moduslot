"""Global status bar telemetry indicator widget for Scalextric ARC PRO."""

from __future__ import annotations

from typing import Any, override

import shiboken6
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from modules.scalextric_arc_pro.storage import MODULE_ID
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager, get_icon_manager

STATUS_ICON_SIZE = QSize(14, 14)

LED_COLOR_GREEN = "#10B981"
LED_COLOR_GRAY = "#6B7280"
LED_COLOR_ORANGE = "#F59E0B"
LED_COLOR_RED = "#EF4444"

_STATE_COLORS: dict[str, str] = {
    "connected": LED_COLOR_GREEN,
    "connecting": LED_COLOR_ORANGE,
    "warning": LED_COLOR_ORANGE,
    "offline": LED_COLOR_GRAY,
    "inactive": LED_COLOR_GRAY,
    "error": LED_COLOR_RED,
}

_STATE_ICON_TOKENS: dict[str, str] = {
    "connected": "accent-success",
    "connecting": "accent-warning",
    "warning": "accent-warning",
    "offline": "text-secondary",
    "inactive": "text-secondary",
    "error": "accent-danger",
}

TOAST_TITLE = "Scalextric ARC PRO"
TOAST_STARTED_MESSAGE = "BLE service started. Connecting to configured powerbases..."
TOAST_STOPPED_MESSAGE = "BLE service stopped (Offline)."


class ArcProStatusBarWidget(QPushButton):
    """Unified single-button global status bar control for Scalextric ARC PRO BLE service."""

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
        self.setObjectName("arcpro_status_pill")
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
        self._adapter_available = True
        self._service_running = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(6)

        self._icon_label = QLabel(self)
        self._icon_label.setObjectName("arcpro_status_icon")
        self._icon_label.setFixedSize(STATUS_ICON_SIZE)
        self._icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._led_dot = QLabel(self)
        self._led_dot.setObjectName("arcpro_led_dot")
        self._led_dot.setFixedSize(10, 10)
        self._led_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._text_label = QLabel("ARC PRO", self)
        self._text_label.setObjectName("arcpro_status_label")
        self._text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout.addWidget(self._icon_label)
        layout.addWidget(self._led_dot)
        layout.addWidget(self._text_label)

        self.clicked.connect(self._on_left_clicked)
        self._icon_manager.icons_updated.connect(self._refresh_icon)
        self._refresh_icon()
        self.update_status(
            {
                "adapter_available": True,
                "adapter_error": "",
                "autostart": False,
                "total_devices": 0,
                "connected_devices": 0,
                "connecting_devices": 0,
                "failed_devices": 0,
                "service_running": False,
            }
        )

    @override
    def sizeHint(self) -> QSize:
        layout = self.layout()
        if layout is not None:
            hint = layout.sizeHint()
            return QSize(max(hint.width() + 4, 80), 20)
        return super().sizeHint()

    @override
    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    @property
    def led_state(self) -> str:
        """Return the active semantic LED state (connected, connecting, offline, or error)."""
        return self._led_state

    @property
    def led_color(self) -> str:
        """Return the active hex color rendered on the status LED globe."""
        return self._led_color

    def _is_service_running(self) -> bool:
        if self._module is not None and hasattr(self._module, "is_service_running"):
            return bool(self._module.is_service_running())
        return self._service_running

    def set_offline(self) -> None:
        """Force the status bar indicator pill into the Offline (gray LED) state."""
        self.update_status(
            {
                "adapter_available": self._adapter_available,
                "adapter_error": "",
                "autostart": False,
                "total_devices": 0,
                "connected_devices": 0,
                "connecting_devices": 0,
                "failed_devices": 0,
                "service_running": False,
            }
        )

    def update_status(self, summary: dict[str, Any]) -> None:
        """Update LED color, icon tint, and dynamic tooltip from an engine status summary."""
        if not shiboken6.isValid(self):
            return

        adapter_ok = bool(summary.get("adapter_available", False))
        autostart = bool(summary.get("autostart", False))
        total = int(summary.get("total_devices", 0))
        connected = int(summary.get("connected_devices", 0))
        connecting = int(summary.get("connecting_devices", 0))
        failed = int(summary.get("failed_devices", 0))
        if "service_running" in summary:
            service_running = bool(summary["service_running"])
        else:
            service_running = (
                connected > 0 or connecting > 0 or failed > 0 or (total > 0 and autostart)
            )

        self._adapter_available = adapter_ok
        self._service_running = service_running

        if not adapter_ok:
            state = "error"
            tooltip = "ARC PRO: Bluetooth Adapter Missing • Click to inspect"
        elif not service_running:
            state = "offline"
            tooltip = "ARC PRO: Offline • Click to connect"
        elif (total > 0 and connected == total and failed == 0 and connecting == 0) or (
            total == 0 and failed == 0 and connecting == 0
        ):
            state = "connected"
            tooltip = f"ARC PRO: Online (Connected: {connected}/{total}) • Click to disconnect"
        else:
            state = "connecting"
            tooltip = "ARC PRO: Connecting... • Click to cancel"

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
        icon_name = "mqtt_online" if self._led_state == "connected" else "mqtt_offline"
        pixmap = self._icon_manager.get_pixmap(icon_name, color_token=token, size=STATUS_ICON_SIZE)
        if not pixmap.isNull():
            self._icon_label.setPixmap(pixmap)

    def _toggle_service(self) -> bool | None:
        """Toggle the ARC PRO BLE service via the bound module and dispatch a toast."""
        if self._module is None or not hasattr(self._module, "toggle_service"):
            self._open_preferences()
            return None

        running = bool(self._module.toggle_service())
        self._service_running = running
        self.service_toggled.emit(running)
        if running:
            self._event_bus.toast_requested.emit(TOAST_TITLE, TOAST_STARTED_MESSAGE, "info")
        else:
            self._event_bus.toast_requested.emit(TOAST_TITLE, TOAST_STOPPED_MESSAGE, "info")
        return running

    def _open_preferences(self) -> None:
        """Request opening Preferences directly to the Scalextric ARC PRO settings tab."""
        self._event_bus.preferences_requested.emit(MODULE_ID)

    def build_context_menu(self) -> QMenu:
        """Construct the right-click context menu for service control and configuration."""
        menu = QMenu(self)
        menu.setObjectName("arcpro_status_context_menu")

        toggle_label = "Stop Service" if self._is_service_running() else "Start Service"
        toggle_action = menu.addAction(toggle_label)
        toggle_action.setEnabled(self._module is not None)
        toggle_action.triggered.connect(self._toggle_service)

        menu.addSeparator()

        configure_action = menu.addAction("Configure ARC PRO...")
        configure_action.triggered.connect(self._open_preferences)
        return menu

    def _exec_context_menu(self, menu: QMenu, global_pos: QPoint) -> None:
        menu.exec(global_pos)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = self.build_context_menu()
        self._exec_context_menu(menu, global_pos)

    def _on_left_clicked(self) -> None:
        """Handle unified button left-click by toggling the BLE service or opening preferences."""
        if not self._adapter_available:
            self._open_preferences()
        else:
            self._toggle_service()

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Left-click delegates to QPushButton; right-click opens the context menu."""
        if event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)
