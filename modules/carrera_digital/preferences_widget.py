"""Preferences widget for configuring Carrera DIGITAL Control Units and CU Service."""

from __future__ import annotations

from collections.abc import Callable

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.carrera_digital.scan_dialog import CarreraScanDialog
from modules.carrera_digital.service import CarreraDigitalEngine
from modules.carrera_digital.storage import CarreraDeviceRecord
from moduslot.core.i18n import get_i18n
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key


def _transport_tag(device: CarreraDeviceRecord) -> str:
    if device.is_virtual or device.transport_type == "virtual":
        return "[Virtual]"
    if device.transport_type == "bluetooth":
        return "[BLE]"
    return "[USB]"


class CarreraPreferencesWidget(QWidget):
    """Per-open Preferences tab for Carrera Digital CU Service and Control Units."""

    def __init__(
        self,
        *,
        engine: CarreraDigitalEngine | None = None,
        scan_fn: Callable[[], list[tuple[str, str]]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CarreraPreferencesWidget")
        self._engine = engine
        self._scan_fn = scan_fn
        self._syncing = False

        i18n = get_i18n()
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # 1. CU Service Group
        service_group = QGroupBox(
            i18n.t("carrera_digital.service.group_title", default="CU Service"),
            self,
        )
        svc_layout = QVBoxLayout(service_group)
        svc_layout.setSpacing(6)

        live_row = QHBoxLayout()
        self.service_active_checkbox = QCheckBox(
            i18n.t("carrera_digital.service.active_label", default="CU Service Active"),
            service_group,
        )
        self.service_active_checkbox.setObjectName("chk_carrera_service_active")
        attach_help_tooltip_key(
            self.service_active_checkbox,
            "carrera_digital.help.service_active",
            "Start or stop the Carrera Digital Control Unit hardware bridge service.",
            i18n=i18n,
        )
        self.service_active_checkbox.toggled.connect(self._on_service_toggled)

        self.service_status_label = QLabel(
            i18n.t("carrera_digital.service.status_stopped", default="Stopped (Offline)"),
            service_group,
        )
        self.service_status_label.setObjectName("lbl_carrera_service_status")
        live_row.addWidget(self.service_active_checkbox)
        live_row.addStretch(1)
        live_row.addWidget(self.service_status_label)
        self.help_button = HelpLinkButton(
            "carrera_digital.overview",
            i18n.t(
                "carrera_digital.help.overview_topic",
                default=(
                    "Open Carrera Digital help for USB Serial, AppConnect BLE scanning, and "
                    "Virtual CU testing."
                ),
            ),
            i18n=i18n,
            parent=service_group,
        )
        live_row.addWidget(self.help_button)
        svc_layout.addLayout(live_row)

        self.autostart_checkbox = QCheckBox(
            i18n.t(
                "carrera_digital.service.autostart",
                default="Auto-start CU service when ModuSlot launches",
            ),
            service_group,
        )
        self.autostart_checkbox.setObjectName("chk_carrera_autostart")
        attach_help_tooltip_key(
            self.autostart_checkbox,
            "carrera_digital.help.autostart",
            "Automatically start the Carrera Digital CU service when ModuSlot launches.",
            i18n=i18n,
        )
        svc_layout.addWidget(self.autostart_checkbox)
        root.addWidget(service_group)

        # 2. Configured Control Units Group
        devices_group = QGroupBox(
            i18n.t("carrera_digital.devices.group_title", default="Configured Control Units"),
            self,
        )
        dev_layout = QVBoxLayout(devices_group)
        dev_layout.setSpacing(8)

        add_row = QHBoxLayout()
        self.btn_add_control_unit = QPushButton(
            i18n.t("carrera_digital.devices.add_real", default="+ Add Control Unit..."),
            devices_group,
        )
        self.btn_add_control_unit.setObjectName("btn_carrera_add_real")
        self.btn_add_control_unit.clicked.connect(self._on_add_control_unit_clicked)

        self.btn_add_virtual_cu = QPushButton(
            i18n.t("carrera_digital.devices.add_virtual", default="+ Add Virtual CU"),
            devices_group,
        )
        self.btn_add_virtual_cu.setObjectName("btn_carrera_add_virtual")
        self.btn_add_virtual_cu.setToolTip(
            i18n.t(
                "carrera_digital.devices.add_virtual_tooltip",
                default="Add a virtual Carrera Control Unit for offline/desk testing",
            )
        )
        self.btn_add_virtual_cu.clicked.connect(self._on_add_virtual_clicked)

        add_row.addWidget(self.btn_add_control_unit)
        add_row.addWidget(self.btn_add_virtual_cu)
        add_row.addStretch(1)
        dev_layout.addLayout(add_row)

        self.device_list = QListWidget(devices_group)
        self.device_list.setObjectName("list_carrera_devices")
        attach_help_tooltip_key(
            self.device_list,
            "carrera_digital.help.device_list",
            "Check or uncheck Control Units to enable or disable their hardware bridge connection.",
            i18n=i18n,
        )
        self.device_list.itemChanged.connect(self._on_device_item_changed)
        self.device_list.currentItemChanged.connect(lambda _c, _p: self._update_action_buttons())
        dev_layout.addWidget(self.device_list, 1)

        action_row = QHBoxLayout()
        self.btn_rename = QPushButton(
            i18n.t("carrera_digital.devices.rename", default="Rename"),
            devices_group,
        )
        self.btn_rename.setObjectName("btn_carrera_rename")
        self.btn_rename.clicked.connect(self._on_rename_clicked)

        self.btn_remove = QPushButton(
            i18n.t("carrera_digital.devices.remove", default="Remove"),
            devices_group,
        )
        self.btn_remove.setObjectName("btn_carrera_remove")
        self.btn_remove.clicked.connect(self._on_remove_clicked)

        action_row.addWidget(self.btn_rename)
        action_row.addWidget(self.btn_remove)
        action_row.addStretch(1)
        dev_layout.addLayout(action_row)
        root.addWidget(devices_group, 1)

        if self._engine is not None:
            self._engine.status_changed.connect(lambda _s: self.refresh())
            self._engine.devices_changed.connect(self.refresh)
            self.autostart_checkbox.setChecked(self._engine.get_autostart())
        self.refresh()

    def refresh(self) -> None:
        """Synchronize live service status, button gating, and device list."""
        if not shiboken6.isValid(self):
            return
        i18n = get_i18n()
        self._syncing = True
        try:
            running = bool(self._engine is not None and self._engine.is_service_running)
            self.service_active_checkbox.setChecked(running)
            if running:
                self.service_status_label.setText(
                    i18n.t("carrera_digital.service.status_running", default="Running")
                )
                self.btn_add_control_unit.setEnabled(True)
                self.btn_add_control_unit.setToolTip(
                    i18n.t(
                        "carrera_digital.devices.add_real_tooltip",
                        default="Scan for USB Serial or AppConnect Bluetooth Carrera Control Units",
                    )
                )
            else:
                self.service_status_label.setText(
                    i18n.t("carrera_digital.service.status_stopped", default="Stopped (Offline)")
                )
                self.btn_add_control_unit.setEnabled(False)
                self.btn_add_control_unit.setToolTip(
                    i18n.t(
                        "carrera_digital.devices.add_real_disabled_tooltip",
                        default="Start the CU Service above to scan and add physical Control Units",
                    )
                )

            self.btn_add_virtual_cu.setEnabled(self._engine is not None)

            prev_id = self._selected_device_id()
            self.device_list.clear()
            if self._engine is not None:
                for dev in self._engine.repository.get_all_devices():
                    tag = _transport_tag(dev)
                    fw = f" (FW {dev.firmware_version})" if dev.firmware_version else ""
                    item = QListWidgetItem(f"{tag} {dev.name} — {dev.device_path}{fw}")
                    item.setData(Qt.ItemDataRole.UserRole, dev.id)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(
                        Qt.CheckState.Checked if dev.enabled else Qt.CheckState.Unchecked
                    )
                    self.device_list.addItem(item)
                    if dev.id == prev_id:
                        self.device_list.setCurrentItem(item)
        finally:
            self._syncing = False
        self._update_action_buttons()

    def _selected_device_id(self) -> str | None:
        item = self.device_list.currentItem()
        if item is None:
            return None
        val = item.data(Qt.ItemDataRole.UserRole)
        return str(val) if val else None

    def _update_action_buttons(self) -> None:
        has_sel = self._selected_device_id() is not None
        self.btn_rename.setEnabled(has_sel)
        self.btn_remove.setEnabled(has_sel)

    def _on_service_toggled(self, checked: bool) -> None:
        if self._syncing or self._engine is None:
            return
        if checked:
            self._engine.start_service()
        else:
            self._engine.stop_service()
        self.refresh()

    def _on_add_control_unit_clicked(self) -> None:
        if self._engine is None:
            return
        existing_paths = {d.device_path for d in self._engine.repository.get_all_devices()}
        dlg = CarreraScanDialog(
            existing_paths=existing_paths,
            scan_fn=self._scan_fn,
            parent=self,
        )
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        if dlg.selected_virtual:
            self._engine.add_virtual_device(name=dlg.selected_device_name)
        elif dlg.selected_device_path:
            self._engine.add_device(
                name=dlg.selected_device_name or dlg.selected_device_path,
                device_path=dlg.selected_device_path,
                transport_type=dlg.selected_transport,
                is_virtual=False,
            )

    def _on_add_virtual_clicked(self) -> None:
        if self._engine is not None:
            self._engine.add_virtual_device()

    def _on_device_item_changed(self, item: QListWidgetItem) -> None:
        if self._syncing or self._engine is None:
            return
        dev_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not dev_id:
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        self._engine.set_device_enabled(dev_id, enabled)

    def _on_rename_clicked(self) -> None:
        if self._engine is None:
            return
        dev_id = self._selected_device_id()
        if not dev_id:
            return
        record = self._engine.repository.get_device(dev_id)
        if record is None:
            return
        new_name, ok = QInputDialog.getText(
            self,
            get_i18n().t("carrera_digital.devices.rename", default="Rename"),
            get_i18n().t("carrera_digital.scan.name_label", default="Device Name:"),
            text=record.name,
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
        """Persist Carrera Digital preferences when the user confirms Preferences."""
        if self._engine is not None:
            self._engine.set_autostart(self.autostart_checkbox.isChecked())
