"""Preferences configuration panel for ESP32 Relay controllers."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.esp32_relay.service import Esp32RelayEngine
from modules.esp32_relay.storage import Esp32DeviceRecord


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
        self._populating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        header = QLabel(
            "Configure real and virtual ESP32 controllers bridged over Message service (MQTT).",
            self,
        )
        header.setWordWrap(True)
        root.addWidget(header)

        group = QGroupBox("Configured ESP32 Controllers", self)
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(12, 20, 12, 12)
        group_layout.setSpacing(8)

        self.device_list = QListWidget(group)
        self.device_list.setObjectName("esp32_relay_device_list")
        self.device_list.itemChanged.connect(self._on_item_changed)
        self.device_list.currentItemChanged.connect(self._sync_button_states)
        group_layout.addWidget(self.device_list)

        btn_row = QHBoxLayout()
        self.btn_add_device = QPushButton("+ Add ESP32 Device...", group)
        self.btn_add_device.setObjectName("btn_esp32_add_device")
        self.btn_add_device.clicked.connect(self._on_add_device_clicked)

        self.btn_add_virtual = QPushButton("+ Add Virtual Device", group)
        self.btn_add_virtual.setObjectName("btn_esp32_add_virtual")
        self.btn_add_virtual.clicked.connect(self._on_add_virtual_clicked)

        self.btn_rename = QPushButton("Rename...", group)
        self.btn_rename.setObjectName("btn_esp32_rename_device")
        self.btn_rename.clicked.connect(self._on_rename_clicked)

        self.btn_remove = QPushButton("Remove", group)
        self.btn_remove.setObjectName("btn_esp32_remove_device")
        self.btn_remove.clicked.connect(self._on_remove_clicked)

        btn_row.addWidget(self.btn_add_device)
        btn_row.addWidget(self.btn_add_virtual)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_rename)
        btn_row.addWidget(self.btn_remove)
        group_layout.addLayout(btn_row)

        root.addWidget(group)
        root.addStretch(1)

        if self._engine is not None:
            self._engine.devices_changed.connect(self.refresh_devices)
        self.refresh_devices()

    def refresh_devices(self) -> None:
        """Reload all configured ESP32 controllers into ``self.device_list``."""
        self._populating = True
        try:
            self.device_list.clear()
            devices: list[Esp32DeviceRecord] = (
                self._engine.repository.get_all_devices() if self._engine is not None else []
            )
            for dev in devices:
                tag = "[Virtual]" if dev.is_virtual else f"[{dev.topic_prefix}]"
                status = "Enabled" if dev.enabled else "Disabled"
                item = QListWidgetItem(f"{dev.name} {tag} — {status}")
                item.setData(Qt.ItemDataRole.UserRole, dev.device_id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked if dev.enabled else Qt.CheckState.Unchecked
                )
                self.device_list.addItem(item)
        finally:
            self._populating = False
        self._sync_button_states()

    def _selected_device_id(self) -> str | None:
        item = self.device_list.currentItem()
        if item is None:
            return None
        dev_id = item.data(Qt.ItemDataRole.UserRole)
        return str(dev_id) if dev_id else None

    def _sync_button_states(self, *_args: object) -> None:
        has_sel = self._selected_device_id() is not None
        self.btn_rename.setEnabled(has_sel and self._engine is not None)
        self.btn_remove.setEnabled(has_sel and self._engine is not None)
        self.btn_add_device.setEnabled(self._engine is not None)
        self.btn_add_virtual.setEnabled(self._engine is not None)

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._populating or self._engine is None:
            return
        dev_id = item.data(Qt.ItemDataRole.UserRole)
        if not dev_id:
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        self._engine.set_device_enabled(str(dev_id), enabled)

    def _on_add_device_clicked(self) -> None:
        if self._engine is None:
            return
        dlg = _AddEsp32DeviceDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name = dlg.name_edit.text().strip()
            prefix = dlg.prefix_edit.text().strip()
            if name:
                self._engine.add_device(name, prefix)

    def _on_add_virtual_clicked(self) -> None:
        if self._engine is None:
            return
        self._engine.add_virtual_device()

    def _on_rename_clicked(self) -> None:
        if self._engine is None:
            return
        dev_id = self._selected_device_id()
        if not dev_id:
            return
        existing = self._engine.repository.get_device(dev_id)
        if existing is None:
            return
        new_name, ok = QInputDialog.getText(
            self,
            "Rename ESP32 Device",
            "Device Name:",
            text=existing.name,
        )
        if ok and new_name.strip():
            self._engine.rename_device(dev_id, new_name.strip())

    def _on_remove_clicked(self) -> None:
        if self._engine is None:
            return
        dev_id = self._selected_device_id()
        if dev_id:
            self._engine.remove_device(dev_id)

    def save_settings(self) -> None:
        """No-op persistence hook (all CRUD operations commit immediately to SQLite)."""
        return
