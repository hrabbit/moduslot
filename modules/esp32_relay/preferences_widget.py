"""Preferences configuration panel for ESP32 Relay controllers."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.esp32_relay.service import Esp32RelayEngine
from modules.esp32_relay.storage import Esp32DeviceRecord
from moduslot.core.i18n import get_i18n
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

_ROLE_DEVICE_ID = Qt.ItemDataRole.UserRole


def _make_status_dot_icon(hex_color: str) -> QIcon:
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor(hex_color))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(1, 1, 10, 10)
    painter.end()
    return QIcon(pixmap)


class _AddEsp32DeviceDialog(QDialog):
    """Modal dialog for adding a real MQTT-bridged ESP32 controller."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add ESP32 Device")
        self.setModal(True)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("e.g. Track Controller 1")
        self.prefix_edit = QLineEdit(self)
        self.prefix_edit.setPlaceholderText("e.g. esp32/track_01")
        self.prefix_edit.setText("esp32/track_01")
        form.addRow("Device Name:", self.name_edit)
        form.addRow("Message service (MQTT) Topic Prefix:", self.prefix_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class Esp32RelayPreferencesWidget(QWidget):
    """Preferences page mounted under ``Preferences -> ESP32 Relay``."""

    def __init__(
        self,
        *,
        engine: Esp32RelayEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Esp32RelayPreferencesWidget")
        self._engine = engine
        self._devices_by_id: dict[str, Esp32DeviceRecord] = {}
        self._pending_select_id: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 1. Top Service Status Section
        self.service_group = QGroupBox("ESP32 Relay Service", self)
        service_layout = QVBoxLayout(self.service_group)
        service_layout.setSpacing(6)
        self.service_status_label = QLabel("Service Status: Offline", self.service_group)
        self.service_status_label.setObjectName("lbl_esp32_service_status")
        service_layout.addWidget(self.service_status_label)
        desc = QLabel(
            "Configure real and virtual ESP32 controllers bridged over Message service (MQTT).",
            self.service_group,
        )
        desc.setWordWrap(True)
        service_layout.addWidget(desc)
        root.addWidget(self.service_group)

        # 2. Configured ESP32s Section (Add buttons ABOVE list + Device Details BELOW)
        self.devices_group = QGroupBox("Configured ESP32s", self)
        devices_layout = QVBoxLayout(self.devices_group)
        devices_layout.setSpacing(10)

        i18n = get_i18n()
        toolbar_row = QHBoxLayout()
        self.btn_add_device = QPushButton("+ Add ESP32 Device...", self.devices_group)
        self.btn_add_device.setObjectName("btn_esp32_add_device")
        attach_help_tooltip_key(
            self.btn_add_device,
            "esp32_relay.help.add_device",
            "Register a physical ESP32 track controller over the Message service (MQTT).",
            i18n=i18n,
        )
        self.btn_add_device.clicked.connect(self._on_add_device_clicked)

        self.btn_add_virtual = QPushButton("+ Add Virtual Device", self.devices_group)
        self.btn_add_virtual.setObjectName("btn_esp32_add_virtual")
        attach_help_tooltip_key(
            self.btn_add_virtual,
            "esp32_relay.help.add_virtual",
            "Create an offline virtual ESP32 controller for testing without hardware.",
            i18n=i18n,
        )
        self.btn_add_virtual.clicked.connect(self._on_add_virtual_clicked)

        self.help_button = HelpLinkButton(
            "esp32_relay.overview",
            i18n.t(
                "esp32_relay.help.overview_topic",
                default=(
                    "Open ESP32 Relay help for MQTT bridge setup, virtual devices, and endpoints."
                ),
            ),
            i18n=i18n,
            parent=self.devices_group,
        )

        toolbar_row.addWidget(self.btn_add_device)
        toolbar_row.addWidget(self.btn_add_virtual)
        toolbar_row.addStretch(1)
        toolbar_row.addWidget(self.help_button)
        devices_layout.addLayout(toolbar_row)

        self.device_list = QListWidget(self.devices_group)
        self.device_list.setObjectName("esp32_relay_device_list")
        self.device_list.setMinimumHeight(120)
        self.device_list.currentItemChanged.connect(self._on_selected_device_changed)
        devices_layout.addWidget(self.device_list)

        # 3. Bottom Device Details Inspector
        self.detail_group = QGroupBox("Device Details", self.devices_group)
        detail_form = QFormLayout(self.detail_group)
        detail_form.setSpacing(8)

        name_row = QHBoxLayout()
        self.name_edit = QLineEdit(self.detail_group)
        self.name_edit.setObjectName("edit_esp32_device_name")
        attach_help_tooltip_key(
            self.name_edit,
            "esp32_relay.help.device_name",
            "Display name used in Track Designer sensor bindings and the IO Simulator tab bar.",
            i18n=i18n,
        )
        self.btn_rename = QPushButton("Rename", self.detail_group)
        self.btn_rename.setObjectName("btn_esp32_rename_device")
        self.btn_rename.clicked.connect(self._on_rename_clicked)
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.btn_rename)
        detail_form.addRow("Custom Name:", name_row)

        self.device_id_label = QLabel("—", self.detail_group)
        self.device_id_label.setObjectName("lbl_esp32_device_id")
        detail_form.addRow("Device ID:", self.device_id_label)

        self.topic_prefix_label = QLabel("—", self.detail_group)
        self.topic_prefix_label.setObjectName("lbl_esp32_topic_prefix")
        detail_form.addRow("Topic Prefix:", self.topic_prefix_label)

        self.type_label = QLabel("—", self.detail_group)
        self.type_label.setObjectName("lbl_esp32_device_type")
        detail_form.addRow("Type:", self.type_label)

        self.enabled_checkbox = QCheckBox("Enabled", self.detail_group)
        self.enabled_checkbox.setObjectName("chk_esp32_device_enabled")
        attach_help_tooltip_key(
            self.enabled_checkbox,
            "esp32_relay.help.enabled",
            "Publish or retract this controller's retained IoDeviceManifest over MQTT.",
            i18n=i18n,
        )
        self.enabled_checkbox.toggled.connect(self._on_device_enabled_toggled)
        detail_form.addRow("Status:", self.enabled_checkbox)

        remove_row = QHBoxLayout()
        remove_row.addStretch(1)
        self.btn_remove = QPushButton("Remove Device", self.detail_group)
        self.btn_remove.setObjectName("btn_esp32_remove_device")
        attach_help_tooltip_key(
            self.btn_remove,
            "esp32_relay.help.remove",
            "Permanently delete this controller from the ESP32 Relay database.",
            i18n=i18n,
        )
        self.btn_remove.clicked.connect(self._on_remove_clicked)
        remove_row.addWidget(self.btn_remove)
        detail_form.addRow("", remove_row)

        devices_layout.addWidget(self.detail_group)
        root.addWidget(self.devices_group, 1)

        if self._engine is not None:
            self._engine.devices_changed.connect(self.refresh_devices)
            self._engine.status_changed.connect(self._update_service_status_badge)
            self._update_service_status_badge(self._engine.get_status_summary())
        self.refresh_devices()

    def _update_service_status_badge(self, summary: dict[str, Any]) -> None:
        if not shiboken6.isValid(self):
            return
        running = bool(summary.get("service_running", False))
        enabled = int(summary.get("enabled_devices", 0))
        total = int(summary.get("total_devices", 0))
        if running:
            self.service_status_label.setText(f"Service Status: Online ({enabled}/{total} enabled)")
        else:
            self.service_status_label.setText("Service Status: Offline")

    def _selected_device_id(self) -> str | None:
        item = self.device_list.currentItem()
        if item is None:
            return None
        dev_id = item.data(_ROLE_DEVICE_ID)
        return str(dev_id) if dev_id else None

    def _update_detail_controls_enabled(self) -> None:
        has_sel = self._selected_device_id() is not None and self._engine is not None
        self.name_edit.setEnabled(has_sel)
        self.btn_rename.setEnabled(has_sel)
        self.enabled_checkbox.setEnabled(has_sel)
        self.btn_remove.setEnabled(has_sel)
        self.btn_add_device.setEnabled(self._engine is not None)
        self.btn_add_virtual.setEnabled(self._engine is not None)

    def _clear_detail_panel(self) -> None:
        self.name_edit.clear()
        self.device_id_label.setText("—")
        self.topic_prefix_label.setText("—")
        self.type_label.setText("—")
        self.enabled_checkbox.blockSignals(True)
        self.enabled_checkbox.setChecked(False)
        self.enabled_checkbox.blockSignals(False)

    def refresh_devices(self) -> None:
        """Reload all configured ESP32 controllers into ``self.device_list``."""
        if not shiboken6.isValid(self):
            return
        target_id = self._pending_select_id or self._selected_device_id()
        self._pending_select_id = None

        self.device_list.clear()
        self._devices_by_id.clear()
        devices: list[Esp32DeviceRecord] = (
            self._engine.repository.get_all_devices() if self._engine is not None else []
        )
        service_running = bool(self._engine is not None and self._engine.is_service_running)
        restored_row = -1

        for idx, dev in enumerate(devices):
            self._devices_by_id[dev.device_id] = dev
            if not dev.enabled:
                dot_color = "#6B7280"
                tags = "[Virtual] [Disabled]" if dev.is_virtual else "[Disabled]"
            elif dev.is_virtual:
                dot_color = "#22C55E"
                tags = "[Virtual]"
            else:
                dot_color = "#10B981" if service_running else "#6B7280"
                tags = "[Online]" if service_running else "[Offline]"
            label = f"{dev.name} ({dev.topic_prefix}) {tags}"
            item = QListWidgetItem(_make_status_dot_icon(dot_color), label)
            item.setData(_ROLE_DEVICE_ID, dev.device_id)
            self.device_list.addItem(item)
            if dev.device_id == target_id:
                restored_row = idx

        if restored_row >= 0:
            self.device_list.setCurrentRow(restored_row)
        elif self.device_list.count() > 0:
            self.device_list.setCurrentRow(0)
        else:
            self._clear_detail_panel()
        self._update_detail_controls_enabled()

    def _on_selected_device_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._clear_detail_panel()
            self._update_detail_controls_enabled()
            return
        dev_id = str(current.data(_ROLE_DEVICE_ID) or "")
        dev = self._devices_by_id.get(dev_id)
        if dev is None:
            self._clear_detail_panel()
            self._update_detail_controls_enabled()
            return

        self.name_edit.setText(dev.name)
        self.device_id_label.setText(dev.device_id)
        self.topic_prefix_label.setText(dev.topic_prefix)
        self.type_label.setText("Virtual ESP32" if dev.is_virtual else "MQTT Bridge")
        self.enabled_checkbox.blockSignals(True)
        self.enabled_checkbox.setChecked(dev.enabled)
        self.enabled_checkbox.blockSignals(False)
        self._update_detail_controls_enabled()

    def _on_device_enabled_toggled(self, checked: bool) -> None:
        dev_id = self._selected_device_id()
        if dev_id is None or self._engine is None:
            return
        self._engine.set_device_enabled(dev_id, bool(checked))

    def _on_add_device_clicked(self) -> None:
        if self._engine is None:
            return
        dlg = _AddEsp32DeviceDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name = dlg.name_edit.text().strip()
            prefix = dlg.prefix_edit.text().strip()
            if name:
                rec = self._engine.add_device(name, prefix)
                self._pending_select_id = rec.device_id
                self.refresh_devices()

    def _on_add_virtual_clicked(self) -> None:
        if self._engine is None:
            return
        rec = self._engine.add_virtual_device()
        self._pending_select_id = rec.device_id
        self.refresh_devices()

    def _on_rename_clicked(self) -> None:
        if self._engine is None:
            return
        dev_id = self._selected_device_id()
        if not dev_id:
            return
        new_name = self.name_edit.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Rename Device", "Device name cannot be empty.")
            return
        self._pending_select_id = dev_id
        self._engine.rename_device(dev_id, new_name)

    def _on_remove_clicked(self) -> None:
        if self._engine is None:
            return
        dev_id = self._selected_device_id()
        if not dev_id:
            return
        dev = self._devices_by_id.get(dev_id)
        display_name = dev.name if dev is not None else dev_id
        reply = QMessageBox.question(
            self,
            "Remove ESP32 Device",
            f"Are you sure you want to remove '{display_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._engine.remove_device(dev_id)

    def save_settings(self) -> None:
        """No-op persistence hook (all CRUD operations commit immediately to SQLite)."""
        return
