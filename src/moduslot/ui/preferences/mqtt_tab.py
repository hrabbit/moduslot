"""MQTT service preferences tab (startup auto-start, port, and bind interface)."""

from __future__ import annotations

import ipaddress
from typing import Any

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

MQTT_MIN_PORT = 1024
MQTT_MAX_PORT = 65535
MQTT_DEFAULT_PORT = 1883

HOST_PRESETS: tuple[tuple[str, str], ...] = (
    ("Localhost (127.0.0.1)", "127.0.0.1"),
    ("All (0.0.0.0)", "0.0.0.0"),
    ("Custom", "custom"),
)

_IPV4_PARTIAL_REGEX = QRegularExpression(r"^[0-9.]{0,15}$")


class MqttTab(QWidget):
    """Preferences tab for configuring the MQTT service startup and network binding."""

    def __init__(
        self,
        i18n: I18nManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("MqttPreferencesTab")
        self._i18n = i18n if i18n is not None else get_i18n()
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.addWidget(QLabel("Message Service (MQTT) Broker", self))
        header_row.addStretch(1)
        self.help_button = HelpLinkButton(
            "preferences_reference",
            self._i18n.t(
                "help.preferences.mqtt.topic",
                default=(
                    "Open Preferences help for Message service (MQTT) broker and network binding."
                ),
            ),
            event_bus=self._event_bus,
            i18n=self._i18n,
            parent=self,
        )
        header_row.addWidget(self.help_button)
        root_layout.addLayout(header_row)

        self.broker_group = QGroupBox("Message service (MQTT)", self)
        self.broker_group.setObjectName("mqtt_broker_group")
        self.broker_group.setCheckable(False)

        form = QFormLayout(self.broker_group)
        form.setContentsMargins(16, 24, 16, 16)
        form.setSpacing(12)

        auto_start_label = self._i18n.t(
            "preferences.mqtt.auto_start",
            default="Start Message service automatically on application startup",
        )

        self.auto_start_cb = QCheckBox(auto_start_label, self.broker_group)
        self.auto_start_cb.setObjectName("auto_start_checkbox")
        attach_help_tooltip_key(
            self.auto_start_cb,
            "help.preferences.mqtt.auto_start",
            "Automatically start the embedded Message service (MQTT) broker during application "
            "boot so hardware bridges can connect immediately.",
            i18n=self._i18n,
        )
        self.auto_start_cb.setChecked(True)
        self.auto_start_cb.setEnabled(True)
        self.auto_start_checkbox = self.auto_start_cb
        form.addRow(self.auto_start_cb)

        self.port_spinbox = QSpinBox(self.broker_group)
        self.port_spinbox.setObjectName("mqtt_port_spinbox")
        self.port_spinbox.setRange(MQTT_MIN_PORT, MQTT_MAX_PORT)
        self.port_spinbox.setValue(MQTT_DEFAULT_PORT)
        attach_help_tooltip_key(
            self.port_spinbox,
            "help.preferences.mqtt.port",
            "TCP port used by the embedded Message service (MQTT) broker (default 1883).",
            i18n=self._i18n,
        )
        form.addRow("Broker Port:", self.port_spinbox)

        self.host_combo = QComboBox(self.broker_group)
        self.host_combo.setObjectName("mqtt_host_combo")
        for label, value in HOST_PRESETS:
            self.host_combo.addItem(label, userData=value)
        attach_help_tooltip_key(
            self.host_combo,
            "help.preferences.mqtt.host",
            "Choose Localhost for local-only use, All (0.0.0.0) to accept LAN controllers like "
            "ESP32s, or Custom for a specific network interface.",
            i18n=self._i18n,
        )
        form.addRow("Bind Interface:", self.host_combo)

        self.custom_ip_edit = QLineEdit(self.broker_group)
        self.custom_ip_edit.setObjectName("mqtt_custom_ip_edit")
        self.custom_ip_edit.setPlaceholderText("e.g. 192.168.1.50")
        self.custom_ip_edit.setValidator(
            QRegularExpressionValidator(_IPV4_PARTIAL_REGEX, self.custom_ip_edit)
        )
        self.custom_ip_edit.setEnabled(False)
        attach_help_tooltip_key(
            self.custom_ip_edit,
            "help.preferences.mqtt.custom_ip",
            "Specific local IPv4 address the embedded Message service (MQTT) broker binds to when "
            "Custom interface is selected.",
            i18n=self._i18n,
        )
        form.addRow("Custom IP Address:", self.custom_ip_edit)

        self.validation_label = QLabel("", self.broker_group)
        self.validation_label.setObjectName("mqtt_validation_label")
        self.validation_label.setProperty("status", "danger")
        self.validation_label.hide()
        form.addRow("", self.validation_label)

        root_layout.addWidget(self.broker_group)
        root_layout.addStretch(1)

        self.host_combo.currentTextChanged.connect(self._on_host_preset_changed)
        self.custom_ip_edit.textChanged.connect(self._update_validation_feedback)

    def _on_host_preset_changed(self, _text: str) -> None:
        self._sync_custom_ip_state(clear_on_disable=True)

    def _sync_custom_ip_state(self, *, clear_on_disable: bool) -> None:
        is_custom = self.host_combo.currentData() == "custom" or (
            self.host_combo.currentText() == "Custom"
        )
        self.custom_ip_edit.setEnabled(is_custom)
        if not is_custom and clear_on_disable:
            self.custom_ip_edit.clear()
        self._update_validation_feedback()

    def _update_validation_feedback(self) -> None:
        if self.is_valid():
            self.validation_label.clear()
            self.validation_label.hide()
        else:
            self.validation_label.setText("Enter a valid IPv4 address (e.g. 192.168.1.50).")
            self.validation_label.show()

    def is_valid(self) -> bool:
        """Return ``True`` when the selected host binding is valid."""
        if self.host_combo.currentData() != "custom":
            return True
        candidate = self.custom_ip_edit.text().strip()
        try:
            ipaddress.IPv4Address(candidate)
        except ValueError:
            return False
        return True

    def load_from_config(self, mqtt_cfg: dict[str, Any]) -> None:
        """Populate controls from the ``mqtt`` configuration section."""
        auto_start = bool(mqtt_cfg.get("auto_start", True))
        self.auto_start_cb.setChecked(auto_start)
        self.auto_start_cb.setEnabled(True)

        raw_port = int(mqtt_cfg.get("port", MQTT_DEFAULT_PORT))
        clamped_port = max(MQTT_MIN_PORT, min(MQTT_MAX_PORT, raw_port))
        self.port_spinbox.setValue(clamped_port)

        bind_interface = str(mqtt_cfg.get("bind_interface", "")).strip()
        custom_ip = str(mqtt_cfg.get("custom_ip", "")).strip()
        host = str(mqtt_cfg.get("host", "127.0.0.1")).strip() or "127.0.0.1"

        if bind_interface == "Custom" and custom_ip:
            custom_idx = self.host_combo.findData("custom")
            self.host_combo.setCurrentIndex(custom_idx)
            self.custom_ip_edit.setText(custom_ip)
        else:
            preset_idx = self.host_combo.findData(host)
            if preset_idx >= 0:
                self.host_combo.setCurrentIndex(preset_idx)
                self.custom_ip_edit.clear()
            else:
                custom_idx = self.host_combo.findData("custom")
                self.host_combo.setCurrentIndex(custom_idx)
                self.custom_ip_edit.setText(host)
        self._sync_custom_ip_state(clear_on_disable=False)

    def export_config(self) -> dict[str, Any]:
        """Export current tab values as an ``mqtt`` configuration dictionary."""
        preset = str(self.host_combo.currentData() or "127.0.0.1")
        custom_ip = self.custom_ip_edit.text().strip() if preset == "custom" else ""
        host = custom_ip if preset == "custom" else preset
        return {
            "auto_start": self.auto_start_cb.isChecked(),
            "host": host,
            "port": self.port_spinbox.value(),
            "bind_interface": self.host_combo.currentText(),
            "custom_ip": custom_ip,
        }
