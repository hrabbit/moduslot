"""Interactive System Status widget built natively into the Dashboard module."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from moduslot.core import paths
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.logger import get_logger
from moduslot.core.theme import ThemeManager
from moduslot.modules.base import ModuleState
from moduslot.modules.loader import ModuleManager, get_module_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttConfig, MqttService, get_mqtt_service

_logger = get_logger("modules.dashboard.system_status")

DASHBOARD_TEST_TOAST_TOPIC = "moduslot/toast"
DASHBOARD_TEST_TOAST_PAYLOAD = json.dumps(
    {
        "title": "Dashboard Test",
        "message": "MQTT broker & EventBus bridge are active!",
        "level": "info",
    }
)


def _build_system_status_stylesheet(tokens: dict[str, str]) -> str:
    """Compile theme-aware QSS for ``SystemStatusWidget`` from ``ThemeManager`` tokens."""
    bg_card = tokens["bg_card"]
    bg_surface = tokens["bg_surface"]
    border_subtle = tokens["border_subtle"]
    border_focused = tokens["border_focused"]
    text_primary = tokens["text_primary"]
    text_secondary = tokens["text_secondary"]
    accent_electric = tokens["accent_electric"]

    return f"""
QFrame#SystemStatusWidget {{
    background-color: {bg_card};
    border: 1px solid {border_subtle};
    border-radius: 8px;
    color: {text_primary};
}}
QFrame#SystemStatusWidget QLabel {{
    background-color: transparent;
    color: {text_primary};
}}
QFrame#SystemStatusWidget QLabel[role="card_title"] {{
    color: {border_focused};
    font-size: 15px;
    font-weight: 700;
}}
QFrame#SystemStatusWidget QLabel[role="muted"] {{
    color: {text_secondary};
    font-size: 12px;
}}
QFrame#SystemStatusWidget QLabel[role="status_badge"] {{
    font-size: 13px;
    font-weight: 600;
}}
QFrame#SystemStatusWidget QPushButton#btn_mqtt_toggle,
QFrame#SystemStatusWidget QPushButton#btn_mqtt_test_toast {{
    background-color: {bg_surface};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QFrame#SystemStatusWidget QPushButton#btn_mqtt_toggle:hover,
QFrame#SystemStatusWidget QPushButton#btn_mqtt_test_toast:hover {{
    border-color: {accent_electric};
    color: {border_focused};
}}
QFrame#SystemStatusWidget QPushButton#btn_mqtt_test_toast:disabled {{
    color: {text_secondary};
    border-color: {border_subtle};
}}
"""


class SystemStatusWidget(QFrame):
    """Built-in Dashboard card showing live MQTT status/toggle, active modules, and storage."""

    mqtt_toggled = Signal(bool)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        module_manager: ModuleManager | None = None,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        theme_manager: ThemeManager | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SystemStatusWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("cardRole", "dashboard_card")
        self.setFrameShape(QFrame.Shape.StyledPanel)

        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._module_manager = (
            module_manager if module_manager is not None else get_module_manager()
        )
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._theme_manager = (
            theme_manager if theme_manager is not None else ThemeManager.get_theme_manager()
        )
        self._i18n = i18n if i18n is not None else get_i18n()
        self._current_tokens: dict[str, str] = {}
        self._mqtt_state: str = self._mqtt_service.status

        self._build_ui()
        self._apply_theme()
        self.refresh()

        self._mqtt_service.status_changed.connect(self._on_mqtt_status_changed)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

    def _t(self, key: str, default: str | None = None, **kwargs: Any) -> str:
        return self._i18n.t(key, default=default, **kwargs)

    @property
    def mqtt_state(self) -> str:
        """Return the last rendered MQTT connection state."""
        return self._mqtt_state

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.title_label = QLabel(
            self._t("dashboard.card.system_status", "System Status"),
            self,
        )
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        # MQTT status row + interactive Start/Stop toggle
        mqtt_row = QHBoxLayout()
        mqtt_row.setSpacing(8)

        self.mqtt_led_label = QLabel("●", self)
        self.mqtt_led_label.setObjectName("lbl_mqtt_led")

        self.mqtt_status_label = QLabel("Stopped (Offline)", self)
        self.mqtt_status_label.setObjectName("lbl_mqtt_status")
        self.mqtt_status_label.setProperty("role", "status_badge")

        self.mqtt_toggle_button = QPushButton("Start Service", self)
        self.mqtt_toggle_button.setObjectName("btn_mqtt_toggle")
        self.mqtt_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mqtt_toggle_button.clicked.connect(
            self._on_mqtt_toggle_clicked,
            Qt.ConnectionType.UniqueConnection,
        )

        self.send_test_toast_button = QPushButton("Send Test Toast", self)
        self.send_test_toast_button.setObjectName("btn_mqtt_test_toast")
        self.send_test_toast_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_test_toast_button.setEnabled(False)
        self.send_test_toast_button.clicked.connect(
            self._on_send_test_toast_clicked,
            Qt.ConnectionType.UniqueConnection,
        )

        mqtt_row.addWidget(self.mqtt_led_label)
        mqtt_row.addWidget(self.mqtt_status_label, 1)
        mqtt_row.addWidget(self.mqtt_toggle_button)
        mqtt_row.addWidget(self.send_test_toast_button)
        layout.addLayout(mqtt_row)

        # Telemetry details form
        form = QFormLayout()
        form.setSpacing(6)

        self.active_modules_label = QLabel("0 / 0 enabled", self)
        self.active_modules_label.setObjectName("lbl_active_modules")

        self.storage_path_label = QLabel("", self)
        self.storage_path_label.setObjectName("lbl_storage_path")
        self.storage_path_label.setProperty("role", "muted")
        self.storage_path_label.setWordWrap(True)

        self.db_status_label = QLabel("Ready (WAL)", self)
        self.db_status_label.setObjectName("lbl_db_status")

        form.addRow(
            self._t("dashboard.metric.active_modules", "Active Modules") + ":",
            self.active_modules_label,
        )
        form.addRow(
            self._t("dashboard.metric.database", "Database") + ":",
            self.db_status_label,
        )
        form.addRow(
            self._t("dashboard.metric.storage_path", "Storage Path") + ":",
            self.storage_path_label,
        )
        layout.addLayout(form)
        layout.addStretch(1)

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        if not shiboken6.isValid(self):
            return
        self._apply_theme()

    def _apply_theme(self) -> None:
        tokens = self._theme_manager.get_tokens()
        self._current_tokens = dict(tokens)
        self.setStyleSheet(_build_system_status_stylesheet(tokens))
        self._apply_led_color(self._mqtt_state)

    def _apply_led_color(self, status: str) -> None:
        tokens = self._current_tokens or self._theme_manager.get_tokens()
        normalized = status.strip().lower()
        if normalized == "connected":
            led_color = tokens["accent_success"]
        elif normalized in {"connecting", "offline"}:
            led_color = tokens["accent_warning"]
        elif normalized == "error":
            led_color = tokens["accent_danger"]
        else:
            led_color = tokens["text_secondary"]
        self.mqtt_led_label.setStyleSheet(
            f"background-color: transparent; color: {led_color}; font-size: 16px;"
        )

    def _on_mqtt_status_changed(self, status: str) -> None:
        if not shiboken6.isValid(self):
            return
        self.update_mqtt_status(status)

    def update_mqtt_status(self, status: str) -> None:
        """Update the MQTT badge, LED indicator, and toggle button for ``status``."""
        normalized = status.strip().lower()
        self._mqtt_state = normalized
        port = int(self._mqtt_service.config.port)

        if normalized == "connected":
            self.mqtt_status_label.setText(f"Running (Port {port})")
            self.mqtt_toggle_button.setText("Stop Service")
            self.send_test_toast_button.setEnabled(True)
        elif normalized == "connecting":
            self.mqtt_status_label.setText(f"Connecting (Port {port})")
            self.mqtt_toggle_button.setText("Stop Service")
            self.send_test_toast_button.setEnabled(False)
        elif normalized == "error":
            self.mqtt_status_label.setText("Error (Offline)")
            self.mqtt_toggle_button.setText("Start Service")
            self.send_test_toast_button.setEnabled(False)
        else:
            self.mqtt_status_label.setText("Stopped (Offline)")
            self.mqtt_toggle_button.setText("Start Service")
            self.send_test_toast_button.setEnabled(False)

        self._apply_led_color(normalized)

    def _on_send_test_toast_clicked(self) -> None:
        """Publish a test toast payload over MQTT to verify broker and EventBus round-trip."""
        published = self._mqtt_service.publish(
            DASHBOARD_TEST_TOAST_TOPIC,
            DASHBOARD_TEST_TOAST_PAYLOAD,
        )
        if not published:
            self._event_bus.toast_requested.emit(
                "Message service",
                "Message service is currently offline. Start the service first.",
                "warning",
            )

    def _on_mqtt_toggle_clicked(self) -> None:
        """Start or stop ``MqttService`` directly from the Dashboard card."""
        if self._mqtt_state in {"connected", "connecting"}:
            try:
                self._mqtt_service.stop()
                self.update_mqtt_status(self._mqtt_service.status)
                self.mqtt_toggled.emit(False)
                self._event_bus.toast_requested.emit(
                    "Message service",
                    "Message service stopped",
                    "info",
                )
            except Exception as exc:
                _logger.warning("Failed to stop Message service: %s", exc)
                self._event_bus.toast_requested.emit(
                    "Message service",
                    f"Failed to stop Message service: {exc}",
                    "warning",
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
            self.update_mqtt_status(self._mqtt_service.status)
            return

        self.update_mqtt_status(self._mqtt_service.status)
        if started:
            self.mqtt_toggled.emit(True)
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

    def _compute_module_counts(self) -> tuple[int, int]:
        """Return ``(enabled_count, installed_count)`` from ``ModuleManager`` and config."""
        loaded = self._module_manager.get_all_modules()
        discovered = self._module_manager.get_discovered_modules()
        installed_ids = set(discovered.keys()) | set(loaded.keys())

        modules_cfg = self._config_manager.load_config().get("modules", {})
        disabled_cfg = {
            str(mod_id)
            for mod_id in modules_cfg.get("disabled", [])
            if isinstance(mod_id, str) and mod_id != "dashboard"
        }

        enabled_count = 0
        for mod_id, module in loaded.items():
            if mod_id in disabled_cfg or self._module_manager.is_disabled(mod_id):
                continue
            if module.state not in {ModuleState.DISABLED, ModuleState.ERROR, ModuleState.UNLOADED}:
                enabled_count += 1
        return enabled_count, len(installed_ids)

    def _inspect_storage(self) -> tuple[Path, int, bool]:
        data_dir = paths.get_data_dir()
        exists = data_dir.is_dir()
        db_files = list(data_dir.glob("*.db")) if exists else []
        return data_dir, len(db_files), exists

    def refresh(self) -> None:
        """Poll and refresh MQTT status, active module counts, and storage indicators."""
        self.update_mqtt_status(self._mqtt_service.status)

        enabled_count, installed_count = self._compute_module_counts()
        self.active_modules_label.setText(f"{enabled_count} / {installed_count} enabled")

        data_dir, db_count, exists = self._inspect_storage()
        self.storage_path_label.setText(str(data_dir))
        if exists:
            suffix = "DB" if db_count == 1 else "DBs"
            self.db_status_label.setText(f"Connected ({db_count} {suffix}, WAL)")
        else:
            self.db_status_label.setText("Initialized on demand (WAL)")

    def cleanup(self) -> None:
        """Disconnect signal subscriptions cleanly."""
        with contextlib.suppress(RuntimeError, TypeError):
            self._mqtt_service.status_changed.disconnect(self._on_mqtt_status_changed)
        with contextlib.suppress(RuntimeError, TypeError):
            self._theme_manager.theme_changed.disconnect(self._on_theme_changed)
