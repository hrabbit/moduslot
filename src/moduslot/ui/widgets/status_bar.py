"""Fixed 28px persistent application status bar with interactive MQTT telemetry pill."""

from __future__ import annotations

import resource

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QStatusBar, QWidget

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.logger import get_logger
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttConfig, MqttService, get_mqtt_service
from moduslot.ui.icons import IconManager, get_icon_manager

_logger = get_logger("ui.status_bar")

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


class _MqttStatusPill(QFrame):
    """Clickable status bar pill wrapping the MQTT icon, LED dot, and label."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mqtt_status_pill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(20)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Emit ``clicked`` when the user releases the left mouse button inside the pill."""
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class AppStatusBar(QStatusBar):
    """28px persistent status bar displaying status badges, MQTT LED toggle, and telemetry."""

    mqtt_toggle_requested = Signal()

    def __init__(
        self,
        event_bus: EventBus | None = None,
        mqtt_service: MqttService | None = None,
        icon_manager: IconManager | None = None,
        config_manager: ConfigManager | None = None,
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
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._mqtt_state = "disconnected"
        self._flicker_active = False

        # Left status message label
        self._status_label = QLabel("Ready", self)
        self._status_label.setObjectName("status_message_label")
        self.addWidget(self._status_label, 1)

        # Dynamic active-module status bar widget container
        self._module_widgets: list[QWidget] = []
        self._module_widgets_container = QWidget(self)
        self._module_widgets_container.setObjectName("module_status_widgets_container")
        self._module_widgets_layout = QHBoxLayout(self._module_widgets_container)
        self._module_widgets_layout.setContentsMargins(0, 0, 0, 0)
        self._module_widgets_layout.setSpacing(6)
        self._module_widgets_container.hide()
        self.addPermanentWidget(self._module_widgets_container)

        # Persistent global/headless-module status bar widget container
        self._global_module_widgets: list[QWidget] = []
        self._global_widgets_container = QWidget(self)
        self._global_widgets_container.setObjectName("global_module_status_widgets_container")
        self._global_widgets_layout = QHBoxLayout(self._global_widgets_container)
        self._global_widgets_layout.setContentsMargins(0, 0, 0, 0)
        self._global_widgets_layout.setSpacing(6)
        self._global_widgets_container.hide()
        self.addPermanentWidget(self._global_widgets_container)

        # Right grouped Message service + Inspector control
        self.message_service_group = QFrame(self)
        self.message_service_group.setObjectName("message_service_group")
        self.message_service_group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.message_service_group.setFixedHeight(20)
        group_layout = QHBoxLayout(self.message_service_group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(0)

        self.mqtt_status = _MqttStatusPill(self.message_service_group)
        mqtt_layout = QHBoxLayout(self.mqtt_status)
        mqtt_layout.setContentsMargins(6, 0, 6, 0)
        mqtt_layout.setSpacing(6)

        self._mqtt_icon_label = QLabel(self.mqtt_status)
        self._mqtt_icon_label.setObjectName("mqtt_status_icon")
        self._mqtt_icon_label.setFixedSize(STATUS_ICON_SIZE)

        self._mqtt_dot = QLabel(self.mqtt_status)
        self._mqtt_dot.setObjectName("mqtt_led_dot")
        self._mqtt_dot.setFixedSize(10, 10)

        self._mqtt_label = QLabel("Message service: Offline", self.mqtt_status)
        self._mqtt_label.setObjectName("mqtt_status_label")

        mqtt_layout.addWidget(self._mqtt_icon_label)
        mqtt_layout.addWidget(self._mqtt_dot)
        mqtt_layout.addWidget(self._mqtt_label)
        self.mqtt_status.clicked.connect(
            self._on_mqtt_status_clicked,
            Qt.ConnectionType.UniqueConnection,
        )
        group_layout.addWidget(self.mqtt_status)

        # Message Inspector drawer toggle button (grouped with Message service)
        self._inspector_btn = QPushButton("Inspector", self.message_service_group)
        self._inspector_btn.setObjectName("inspector_toggle_btn")
        self._inspector_btn.setCheckable(True)
        self._inspector_btn.setFixedHeight(20)
        self._inspector_btn.setIconSize(STATUS_ICON_SIZE)
        self._inspector_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._inspector_btn.toggled.connect(
            self._on_inspector_toggled,
            Qt.ConnectionType.UniqueConnection,
        )
        group_layout.addWidget(self._inspector_btn)
        self.addPermanentWidget(self.message_service_group)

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
        self._event_bus.message_inspector_toggled.connect(self._sync_inspector_button_checked)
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
    def mqtt_label_text(self) -> str:
        """Return the current MQTT pill text."""
        return self._mqtt_label.text()

    @property
    def flicker_active(self) -> bool:
        """Return True while the MQTT activity flicker highlight is active."""
        return self._flicker_active

    @property
    def module_widgets(self) -> list[QWidget]:
        """Return the currently mounted active-module status bar widgets."""
        return [w for w in self._module_widgets if shiboken6.isValid(w)]

    @property
    def global_module_widgets(self) -> list[QWidget]:
        """Return the currently mounted persistent global/headless module status widgets."""
        return [w for w in self._global_module_widgets if shiboken6.isValid(w)]

    def set_global_module_widgets(self, widgets: list[QWidget]) -> None:
        """Mount persistent status bar widgets contributed by headless background modules."""
        for previous in self._global_module_widgets:
            if shiboken6.isValid(previous):
                self._global_widgets_layout.removeWidget(previous)
                previous.hide()
        self._global_module_widgets.clear()

        valid_widgets = [w for w in widgets if shiboken6.isValid(w)]
        for widget in valid_widgets:
            widget.setParent(self._global_widgets_container)
            self._global_widgets_layout.addWidget(widget)
            widget.show()
            self._global_module_widgets.append(widget)

        self._global_widgets_container.setVisible(bool(self._global_module_widgets))

    def add_global_module_widget(self, widget: QWidget) -> None:
        """Ensure a persistent global module status widget is mounted in the status bar."""
        if not shiboken6.isValid(widget):
            return
        if widget not in self._global_module_widgets:
            widget.setParent(self._global_widgets_container)
            self._global_widgets_layout.addWidget(widget)
            self._global_module_widgets.append(widget)

    def sync_global_widgets_visibility(self) -> None:
        """Show the global module container only when at least one child widget is not hidden."""
        valid_widgets = [w for w in self._global_module_widgets if shiboken6.isValid(w)]
        has_visible = any(not w.isHidden() for w in valid_widgets)
        self._global_widgets_container.setVisible(has_visible)

    def set_module_widgets(self, widgets: list[QWidget]) -> None:
        """Mount ``widgets`` contributed by the active module, hiding any previous ones."""
        for previous in self._module_widgets:
            if shiboken6.isValid(previous):
                self._module_widgets_layout.removeWidget(previous)
                previous.hide()
        self._module_widgets.clear()

        valid_widgets = [w for w in widgets if shiboken6.isValid(w)]
        for widget in valid_widgets:
            widget.setParent(self._module_widgets_container)
            self._module_widgets_layout.addWidget(widget)
            widget.show()
            self._module_widgets.append(widget)

        self._module_widgets_container.setVisible(bool(self._module_widgets))

    def update_status_badge(self, badge_id: str, text: str) -> None:
        """Update the left status message from ``EventBus.status_badge_updated``."""
        cleaned_id = badge_id.strip()
        display = f"{cleaned_id}: {text}" if cleaned_id else text
        self._status_label.setText(display)

    def _format_mqtt_label(self, normalized_state: str) -> str:
        if normalized_state == "connected":
            return "Message service: Online"
        if normalized_state in {"disconnected", "offline"}:
            return "Message service: Offline"
        if normalized_state == "connecting":
            return "Message service: Connecting..."
        return f"Message service: {normalized_state.capitalize()}"

    def set_mqtt_status(self, state: str) -> None:
        """Update the Message service LED dot, icon, tooltip, label, and Inspector state."""
        normalized = state.strip().lower()
        self._mqtt_state = normalized
        self._mqtt_label.setText(self._format_mqtt_label(normalized))
        if normalized in {"connected", "connecting"}:
            self.mqtt_status.setToolTip("Click to stop the Message service")
        else:
            self.mqtt_status.setToolTip("Click to start the Message service")

        is_connected = normalized == "connected"
        self._inspector_btn.setEnabled(is_connected)
        if is_connected:
            self._inspector_btn.setToolTip("Open Message service Inspector")
        else:
            self._inspector_btn.setToolTip("Inspector unavailable: Message service is offline")

        self._update_mqtt_icon()
        if not self._flicker_active:
            self._apply_dot_color(_MQTT_STATE_COLORS.get(normalized, "#EF4444"))

    def _on_mqtt_status_clicked(self) -> None:
        """Toggle the runtime state of ``MqttService`` when the status pill is clicked."""
        self.mqtt_toggle_requested.emit()
        if self._mqtt_state in {"connected", "connecting"}:
            try:
                self._mqtt_service.stop()
            except Exception as exc:
                _logger.warning("Failed to stop Message service: %s", exc)
                self._event_bus.toast_requested.emit(
                    "Message service",
                    f"Failed to stop Message service: {exc}",
                    "warning",
                )
                return
            self._event_bus.toast_requested.emit(
                "Message service",
                "Message service stopped",
                "info",
            )
            return

        host = str(self._config_manager.get("mqtt", "host", self._mqtt_service.config.host))
        port = int(self._config_manager.get("mqtt", "port", self._mqtt_service.config.port))
        try:
            started = self._mqtt_service.start(MqttConfig(enabled=True, host=host, port=port))
        except Exception as exc:
            _logger.warning("Failed to start Message service on %s:%s: %s", host, port, exc)
            self._event_bus.toast_requested.emit(
                "Message service",
                f"Unable to connect to Message service at {host}:{port}: {exc}",
                "warning",
            )
            return

        if started:
            self._event_bus.toast_requested.emit(
                "Message service",
                "Message service online",
                "success",
            )
        else:
            detail = self._mqtt_service.last_error
            message = (
                f"Unable to start Message service at {host}:{port}: {detail}"
                if detail
                else f"Unable to connect to Message service at {host}:{port}."
            )
            self._event_bus.toast_requested.emit(
                "Message service",
                message,
                "warning",
            )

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

    def _sync_inspector_button_checked(self, is_open: bool) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._inspector_btn):
            return
        if self._inspector_btn.isChecked() != bool(is_open):
            self._inspector_btn.blockSignals(True)
            self._inspector_btn.setChecked(bool(is_open))
            self._inspector_btn.blockSignals(False)

    def update_memory_badge(self) -> None:
        """Refresh the process RSS memory telemetry badge."""
        rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_mb = rss_kb / 1024.0
        self._memory_label.setText(f"MEM: {rss_mb:.1f} MB")
