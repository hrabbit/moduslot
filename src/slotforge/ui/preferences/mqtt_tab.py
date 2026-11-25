"""MQTT broker preferences tab (enabled state, port, and bind interface)."""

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
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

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
    """Preferences tab for configuring the embedded MQTT broker service."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MqttPreferencesTab")

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        self.broker_group = QGroupBox("Enable Embedded MQTT Broker", self)
        self.broker_group.setObjectName("mqtt_broker_group")
        self.broker_group.setCheckable(True)
        self.broker_group.setChecked(True)

        form = QFormLayout(self.broker_group)
        form.setContentsMargins(16, 24, 16, 16)
        form.setSpacing(12)

        self.auto_start_checkbox = QCheckBox(
            "Start MQTT service automatically on application startup",
            self.broker_group,
        )
        self.auto_start_checkbox.setObjectName("auto_start_checkbox")
        self.auto_start_checkbox.setToolTip(
            "When enabled, SlotForge will launch the MQTT service immediately during "
            "application boot."
        )
        self.auto_start_checkbox.setChecked(True)
        form.addRow(self.auto_start_checkbox)

        self.port_spinbox = QSpinBox(self.broker_group)
        self.port_spinbox.setObjectName("mqtt_port_spinbox")
        self.port_spinbox.setRange(MQTT_MIN_PORT, MQTT_MAX_PORT)
        self.port_spinbox.setValue(MQTT_DEFAULT_PORT)
        form.addRow("Broker Port:", self.port_spinbox)

        self.host_combo = QComboBox(self.broker_group)
        self.host_combo.setObjectName("mqtt_host_combo")
        for label, value in HOST_PRESETS:
            self.host_combo.addItem(label, userData=value)
        form.addRow("Bind Interface:", self.host_combo)

        self.custom_ip_edit = QLineEdit(self.broker_group)
        self.custom_ip_edit.setObjectName("mqtt_custom_ip_edit")
        self.custom_ip_edit.setPlaceholderText("e.g. 192.168.1.50")
        self.custom_ip_edit.setValidator(
            QRegularExpressionValidator(_IPV4_PARTIAL_REGEX, self.custom_ip_edit)
        )
        self.custom_ip_edit.setEnabled(False)
        form.addRow("Custom IP Address:", self.custom_ip_edit)

        self.validation_label = QLabel("", self.broker_group)
        self.validation_label.setObjectName("mqtt_validation_label")
        self.validation_label.setProperty("status", "danger")
        self.validation_label.hide()
        form.addRow("", self.validation_label)

        root_layout.addWidget(self.broker_group)
        root_layout.addStretch(1)

        self.broker_group.toggled.connect(self._on_group_toggled)
        self.host_combo.currentTextChanged.connect(self._on_host_preset_changed)
        self.custom_ip_edit.textChanged.connect(self._update_validation_feedback)

    def _on_group_toggled(self, checked: bool) -> None:
        self.auto_start_checkbox.setEnabled(checked)
        if not checked:
            self.auto_start_checkbox.setChecked(False)
        self._sync_custom_ip_state(clear_on_disable=False)

    def _on_host_preset_changed(self, _text: str) -> None:
        self._sync_custom_ip_state(clear_on_disable=True)

    def _sync_custom_ip_state(self, *, clear_on_disable: bool) -> None:
        is_custom = self.host_combo.currentData() == "custom" or (
            self.host_combo.currentText() == "Custom"
        )
        enabled = self.broker_group.isChecked() and is_custom
        self.custom_ip_edit.setEnabled(enabled)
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
        if not self.broker_group.isChecked() or self.host_combo.currentData() != "custom":
            return True
        candidate = self.custom_ip_edit.text().strip()
        try:
            ipaddress.IPv4Address(candidate)
        except ValueError:
            return False
        return True

    def load_from_config(self, mqtt_cfg: dict[str, Any]) -> None:
        """Populate controls from the ``mqtt`` configuration section."""
        enabled = bool(mqtt_cfg.get("enabled", True))
        self.broker_group.setChecked(enabled)
        auto_start = bool(mqtt_cfg.get("auto_start", True))
        self.auto_start_checkbox.setChecked(auto_start if enabled else False)
        self.auto_start_checkbox.setEnabled(enabled)

        raw_port = int(mqtt_cfg.get("port", MQTT_DEFAULT_PORT))
        clamped_port = max(MQTT_MIN_PORT, min(MQTT_MAX_PORT, raw_port))
        self.port_spinbox.setValue(clamped_port)

        host = str(mqtt_cfg.get("host", "127.0.0.1")).strip() or "127.0.0.1"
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
            "enabled": self.broker_group.isChecked(),
            "auto_start": self.auto_start_checkbox.isChecked(),
            "host": host,
            "port": self.port_spinbox.value(),
            "bind_interface": self.host_combo.currentText(),
            "custom_ip": custom_ip,
        }
