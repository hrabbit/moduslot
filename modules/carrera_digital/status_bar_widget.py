"""Unified single-button global status bar widget for Carrera Digital."""

from __future__ import annotations

from typing import Any, override

import shiboken6
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from modules.carrera_digital.storage import MODULE_ID
from moduslot.core.i18n import get_i18n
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


class CarreraStatusBarWidget(QPushButton):
    """Unified single-button global status bar pill for Carrera Digital."""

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
        self.setObjectName("carrera_digital_status_pill")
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
        self._icon_label.setObjectName("carrera_digital_status_icon")
        self._icon_label.setFixedSize(STATUS_ICON_SIZE)
        self._icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._led_dot = QLabel(self)
        self._led_dot.setObjectName("carrera_digital_led_dot")
        self._led_dot.setFixedSize(10, 10)
        self._led_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._text_label = QLabel(
            get_i18n().t("carrera_digital.status_bar.label", default="Carrera Digital"),
            self,
        )
        self._text_label.setObjectName("carrera_digital_status_label")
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
            return QSize(max(hint.width() + 4, 104), 20)
        return super().sizeHint()

    @override
    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    @property
    def led_state(self) -> str:
        """Return the current LED state (``connected``, ``warning``, or ``offline``)."""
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

        if running and enabled > 0:
            self._led_state = "connected"
        elif running:
            self._led_state = "warning"
        else:
            self._led_state = "offline"

        self._led_color = _STATE_COLORS[self._led_state]
        self._led_dot.setStyleSheet(
            f"background-color: {self._led_color}; border: none; border-radius: 5px; padding: 0px;"
        )
        state_word = "Running" if running else "Offline"
        self.setToolTip(
            f"Carrera Digital: {state_word} ({enabled}/{total} Control Units enabled). "
            "Left-click to toggle service; right-click for menu."
        )
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        if not shiboken6.isValid(self):
            return
        color_token = _STATE_ICON_TOKENS.get(self._led_state, "text-secondary")
        pixmap = self._icon_manager.get_pixmap(
            "cpu", color_token=color_token, size=STATUS_ICON_SIZE
        )
        if not pixmap.isNull():
            self._icon_label.setPixmap(pixmap)

    def _on_left_clicked(self) -> None:
        if self._module is not None and hasattr(self._module, "toggle_service"):
            new_state = bool(self._module.toggle_service())
            self.service_toggled.emit(new_state)

    def build_context_menu(self) -> QMenu:
        """Build the right-click context menu for toggling service or opening Preferences."""
        i18n = get_i18n()
        menu = QMenu(self)
        toggle_label = (
            i18n.t("carrera_digital.status_bar.stop", default="Stop Service")
            if self._service_running
            else i18n.t("carrera_digital.status_bar.start", default="Start Service")
        )
        toggle_act = menu.addAction(toggle_label)
        toggle_act.triggered.connect(self._on_left_clicked)
        menu.addSeparator()
        config_act = menu.addAction(
            i18n.t("carrera_digital.status_bar.configure", default="Configure Carrera Digital...")
        )
        config_act.triggered.connect(lambda: self._event_bus.preferences_requested.emit(MODULE_ID))
        return menu

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            menu = self.build_context_menu()
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else QPoint()
            menu.exec(pos)
            event.accept()
            return
        super().mousePressEvent(event)
