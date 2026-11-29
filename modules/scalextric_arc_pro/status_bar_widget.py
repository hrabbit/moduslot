"""Global status bar telemetry indicator widget for Scalextric ARC PRO."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from modules.scalextric_arc_pro.storage import MODULE_ID
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.icons import IconManager, get_icon_manager

STATUS_ICON_SIZE = QSize(14, 14)

LED_COLOR_GREEN = "#10B981"
LED_COLOR_GRAY = "#6B7280"
LED_COLOR_ORANGE = "#F59E0B"

_STATE_COLORS: dict[str, str] = {
    "connected": LED_COLOR_GREEN,
    "inactive": LED_COLOR_GRAY,
    "warning": LED_COLOR_ORANGE,
}


class ArcProStatusBarWidget(QFrame):
    """Clickable global status bar pill displaying ARC PRO BLE connection health."""

    clicked = Signal()

    def __init__(
        self,
        *,
        event_bus: EventBus | None = None,
        icon_manager: IconManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("arcpro_status_pill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(20)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._led_state = "inactive"
        self._led_color = LED_COLOR_GRAY

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(6)

        self._icon_label = QLabel(self)
        self._icon_label.setObjectName("arcpro_status_icon")
        self._icon_label.setFixedSize(STATUS_ICON_SIZE)

        self._led_dot = QLabel(self)
        self._led_dot.setObjectName("arcpro_led_dot")
        self._led_dot.setFixedSize(10, 10)

        self._text_label = QLabel("ARC PRO", self)
        self._text_label.setObjectName("arcpro_status_label")

        layout.addWidget(self._icon_label)
        layout.addWidget(self._led_dot)
        layout.addWidget(self._text_label)

        self._icon_manager.icons_updated.connect(self._refresh_icon)
        self._refresh_icon()
        self.update_status(
            {
                "adapter_available": True,
                "adapter_error": "",
                "autostart": False,
                "total_devices": 0,
                "connected_devices": 0,
                "failed_devices": 0,
                "service_running": False,
            }
        )

    @property
    def led_state(self) -> str:
        """Return the current semantic LED state (``connected``, ``inactive``, ``warning``)."""
        return self._led_state

    @property
    def led_color(self) -> str:
        """Return the active hex color rendered on the status LED globe."""
        return self._led_color

    def update_status(self, summary: dict[str, Any]) -> None:
        """Update LED color, icon tint, and dynamic tooltip from an engine status summary."""
        adapter_ok = bool(summary.get("adapter_available", False))
        autostart = bool(summary.get("autostart", False))
        total = int(summary.get("total_devices", 0))
        connected = int(summary.get("connected_devices", 0))
        failed = int(summary.get("failed_devices", 0))

        if not adapter_ok:
            state = "warning"
            tooltip = "ARC PRO: Bluetooth Adapter Unavailable"
        elif total > 0 and connected == total and failed == 0:
            state = "connected"
            tooltip = f"ARC PRO: {connected}/{total} Connected | Bluetooth OK"
        elif failed > 0 or (total > 0 and (connected > 0 or autostart)):
            state = "warning"
            tooltip = f"ARC PRO: {connected}/{total} Connected | Bluetooth OK"
        else:
            state = "inactive"
            tooltip = f"ARC PRO: {connected}/{total} Connected | Bluetooth OK"

        self._led_state = state
        self._led_color = _STATE_COLORS[state]
        self._led_dot.setStyleSheet(
            f"background-color: {self._led_color}; border: none; border-radius: 5px; padding: 0px;"
        )
        self.setToolTip(tooltip)
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        token = (
            "accent-success"
            if self._led_state == "connected"
            else ("accent-warning" if self._led_state == "warning" else "text-secondary")
        )
        icon_name = "mqtt_online" if self._led_state == "connected" else "mqtt_offline"
        pixmap = self._icon_manager.get_pixmap(icon_name, color_token=token, size=STATUS_ICON_SIZE)
        if not pixmap.isNull():
            self._icon_label.setPixmap(pixmap)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Emit ``clicked`` and request opening Preferences to Scalextric ARC PRO."""
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()
            self._event_bus.preferences_requested.emit(MODULE_ID)
        super().mouseReleaseEvent(event)
