"""Fixed 28px persistent application status bar with MQTT telemetry indicator."""

from __future__ import annotations

import resource

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStatusBar, QWidget

from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.services.mqtt_service import MqttService, get_mqtt_service
from slotforge.ui.icons import IconManager, get_icon_manager

STATUS_BAR_HEIGHT_PX = 28
STATUS_ICON_SIZE = QSize(14, 14)
FLICKER_DURATION_MS = 120
FLICKER_COLOR = "#38BDF8"

_MQTT_STATE_COLORS: dict[str, str] = {
    "connected": "#10B981",
    "connecting": "#F59E0B",
    "offline": "#F59E0B",
    "error": "#EF4444",
    "disconnected": "#374151",
}

_MQTT_STATE_TOKENS: dict[str, str] = {
    "connected": "accent-success",
    "connecting": "accent-warning",
    "offline": "accent-warning",
    "error": "accent-danger",
    "disconnected": "text-secondary",
}


class AppStatusBar(QStatusBar):
    """28px persistent status bar displaying status badges, MQTT LED, and telemetry."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        mqtt_service: MqttService | None = None,
        icon_manager: IconManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AppStatusBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(STATUS_BAR_HEIGHT_PX)
        self.setSizeGripEnabled(False)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._mqtt_state = "disconnected"
        self._flicker_active = False

        # Left status message label
        self._status_label = QLabel("Ready", self)
        self._status_label.setObjectName("status_message_label")
        self.addWidget(self._status_label, 1)

        # Right MQTT indicator widget
        mqtt_container = QWidget(self)
        mqtt_layout = QHBoxLayout(mqtt_container)
        mqtt_layout.setContentsMargins(6, 0, 6, 0)
        mqtt_layout.setSpacing(6)

        self._mqtt_icon_label = QLabel(mqtt_container)
        self._mqtt_icon_label.setObjectName("mqtt_status_icon")
        self._mqtt_icon_label.setFixedSize(STATUS_ICON_SIZE)

        self._mqtt_dot = QLabel(mqtt_container)
        self._mqtt_dot.setObjectName("mqtt_led_dot")
        self._mqtt_dot.setFixedSize(10, 10)

        self._mqtt_label = QLabel("MQTT: Disconnected", mqtt_container)
        self._mqtt_label.setObjectName("mqtt_status_label")

        mqtt_layout.addWidget(self._mqtt_icon_label)
        mqtt_layout.addWidget(self._mqtt_dot)
        mqtt_layout.addWidget(self._mqtt_label)
        self.addPermanentWidget(mqtt_container)

        # Message Inspector drawer toggle button
        self._inspector_btn = QPushButton("Inspector", self)
        self._inspector_btn.setObjectName("inspector_toggle_btn")
        self._inspector_btn.setCheckable(True)
        self._inspector_btn.setFixedHeight(20)
        self._inspector_btn.setIconSize(STATUS_ICON_SIZE)
        self._inspector_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._inspector_btn.toggled.connect(self._on_inspector_toggled)
        self.addPermanentWidget(self._inspector_btn)

        # Memory / system telemetry badge
        self._memory_label = QLabel(self)
        self._memory_label.setObjectName("memory_telemetry_label")
        self.addPermanentWidget(self._memory_label)

        self._flicker_timer = QTimer(self)
        self._flicker_timer.setSingleShot(True)
        self._flicker_timer.setInterval(FLICKER_DURATION_MS)
        self._flicker_timer.timeout.connect(self._end_flicker)

        self._event_bus.status_badge_updated.connect(self.update_status_badge)
        self._event_bus.mqtt_status_changed.connect(self.set_mqtt_status)
        self._mqtt_service.activity_tick.connect(self.trigger_activity_flicker)
        self._icon_manager.icons_updated.connect(self._refresh_icons)

        self._refresh_icons()
        self.set_mqtt_status(self._mqtt_service.status)
        self.update_memory_badge()

    @property
    def status_text(self) -> str:
        """Return the current left-side status message text."""
        return self._status_label.text()

    @property
    def mqtt_state(self) -> str:
        """Return the currently displayed MQTT connection state."""
        return self._mqtt_state

    @property
    def flicker_active(self) -> bool:
        """Return True while the MQTT activity flicker highlight is active."""
        return self._flicker_active

    def update_status_badge(self, badge_id: str, text: str) -> None:
        """Update the left status message from ``EventBus.status_badge_updated``."""
        cleaned_id = badge_id.strip()
        display = f"{cleaned_id}: {text}" if cleaned_id else text
        self._status_label.setText(display)

    def set_mqtt_status(self, state: str) -> None:
        """Update the MQTT LED dot color, icon, and label for ``state``."""
        normalized = state.strip().lower()
        self._mqtt_state = normalized
        self._mqtt_label.setText(f"MQTT: {normalized.capitalize()}")
        self._update_mqtt_icon()
        if not self._flicker_active:
            self._apply_dot_color(_MQTT_STATE_COLORS.get(normalized, "#EF4444"))

    def _update_mqtt_icon(self) -> None:
        icon_name = "mqtt_online" if self._mqtt_state == "connected" else "mqtt_offline"
        color_token = _MQTT_STATE_TOKENS.get(self._mqtt_state, "accent-danger")
        pixmap = self._icon_manager.get_pixmap(
            icon_name,
            color_token=color_token,
            size=STATUS_ICON_SIZE,
        )
        if not pixmap.isNull():
            self._mqtt_icon_label.setPixmap(pixmap)

    def _refresh_icons(self) -> None:
        if not shiboken6.isValid(self):
            return
        self._update_mqtt_icon()
        self._inspector_btn.setIcon(
            self._icon_manager.get_icon(
                "log_drawer",
                color_token="text-secondary",
                size=STATUS_ICON_SIZE,
            )
        )

    def trigger_activity_flicker(self) -> None:
        """Briefly flash the MQTT indicator dot on telemetry traffic."""
        self._flicker_active = True
        self._apply_dot_color(FLICKER_COLOR)
        self._flicker_timer.start()

    def _end_flicker(self) -> None:
        self._flicker_active = False
        self._apply_dot_color(_MQTT_STATE_COLORS.get(self._mqtt_state, "#EF4444"))

    def _apply_dot_color(self, hex_color: str) -> None:
        self._mqtt_dot.setStyleSheet(
            f"background-color: {hex_color}; border: none; border-radius: 5px; padding: 0px;"
        )

    def _on_inspector_toggled(self, checked: bool) -> None:
        self._event_bus.message_inspector_toggled.emit(checked)

    def update_memory_badge(self) -> None:
        """Refresh the process RSS memory telemetry badge."""
        rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_mb = rss_kb / 1024.0
        self._memory_label.setText(f"MEM: {rss_mb:.1f} MB")
