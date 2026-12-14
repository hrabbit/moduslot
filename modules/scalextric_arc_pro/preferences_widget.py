"""Preferences management panel for Scalextric ARC PRO BLE configuration."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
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

from modules.scalextric_arc_pro.bluetooth_manager import MISSING_ADAPTER_WARNING
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.scan_dialog import ArcProScanDialog, HandshakeFn, ScannerFn
from moduslot.core.i18n import get_i18n
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

_ROLE_DEVICE_ID = Qt.ItemDataRole.UserRole
_ROLE_DEVICE_STATE = Qt.ItemDataRole.UserRole + 1

_STATUS_DOT_COLORS: dict[str, str] = {
    "connected": "#10B981",
    "disconnected": "#6B7280",
    "connecting": "#F59E0B",
    "error": "#EF4444",
}

_STATUS_BADGE_LABELS: dict[str, str] = {
    "connected": "Online",
    "connecting": "Connecting",
    "disconnected": "Offline",
    "error": "Error",
}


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


class ArcProPreferencesWidget(QWidget):
    """Preferences page for managing Scalextric ARC PRO BLE devices and autostart."""

    settings_saved = Signal(dict)

    def __init__(
        self,
        engine: ArcProEngine,
        *,
        module: Any | None = None,
        event_bus: EventBus | None = None,
        scanner_fn: ScannerFn | None = None,
        handshake_fn: HandshakeFn | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ArcProPreferencesWidget")
        self._engine = engine
        self._module = module
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._scanner_fn = scanner_fn
        self._handshake_fn = handshake_fn
        self._adapter_available = True
        self._devices_by_id: dict[str, dict[str, Any]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 1. Persistent Warning Banner Container
        self.warning_banner = QFrame(self)
        self.warning_banner.setObjectName("arcpro_bt_warning_banner")
        self.warning_banner.setStyleSheet(
            "QFrame#arcpro_bt_warning_banner {"
            " background-color: #78350F; border: 1px solid #F59E0B;"
            " border-radius: 6px; padding: 8px; }"
            "QFrame#arcpro_bt_warning_banner QLabel { color: #FEF3C7; border: none; }"
        )
        banner_layout = QHBoxLayout(self.warning_banner)
        banner_layout.setContentsMargins(10, 8, 10, 8)
        self.warning_label = QLabel(MISSING_ADAPTER_WARNING, self.warning_banner)
        self.warning_label.setObjectName("arcpro_bt_warning_label")
        self.warning_label.setWordWrap(True)
        banner_layout.addWidget(self.warning_label)
        self.warning_banner.hide()
        root.addWidget(self.warning_banner)

        # 2. Live BLE Service Control & Secondary Startup Autostart
        self.service_group = QGroupBox("BLE Service", self)
        service_layout = QVBoxLayout(self.service_group)
        service_layout.setSpacing(8)
        self.service_status_label = QLabel("Status: Stopped (Offline)", self.service_group)
        self.service_status_label.setObjectName("lbl_arcpro_service_status")
        service_layout.addWidget(self.service_status_label)

        i18n = get_i18n()
        self.service_active_checkbox = QCheckBox("BLE Service Active", self.service_group)
        self.service_active_checkbox.setObjectName("chk_arcpro_service_active")
        attach_help_tooltip_key(
            self.service_active_checkbox,
            "scalextric_arc_pro.help.service_active",
            "Start or stop the live Bluetooth LE bridge for configured ARC PRO powerbases.",
            i18n=i18n,
        )
        self.service_active_checkbox.blockSignals(True)
        self.service_active_checkbox.setChecked(self._is_service_running())
        self.service_active_checkbox.blockSignals(False)
        self.service_active_checkbox.toggled.connect(self._on_service_active_toggled)
        service_layout.addWidget(self.service_active_checkbox)

        self.autostart_checkbox = QCheckBox(
            "Auto-start BLE service when ModuSlot launches",
            self.service_group,
        )
        self.autostart_checkbox.setObjectName("chk_arcpro_autostart")
        attach_help_tooltip_key(
            self.autostart_checkbox,
            "scalextric_arc_pro.help.autostart",
            "Automatically start the Scalextric ARC PRO BLE service when ModuSlot launches.",
            i18n=i18n,
        )
        self.autostart_checkbox.setChecked(self._engine.is_autostart_enabled())
        service_layout.addWidget(self.autostart_checkbox)
        root.addWidget(self.service_group)

        # 3. Configured Devices Section
        devices_group = QGroupBox("Configured Powerbases", self)
        devices_layout = QVBoxLayout(devices_group)
        devices_layout.setSpacing(10)

        toolbar_row = QHBoxLayout()
        self.add_powerbase_btn = QPushButton("Add Powerbase...", devices_group)
        self.add_powerbase_btn.setObjectName("btn_arcpro_add_powerbase")
        attach_help_tooltip_key(
            self.add_powerbase_btn,
            "scalextric_arc_pro.help.add_powerbase",
            "Scan for nearby Scalextric ARC PRO Bluetooth LE powerbases.",
            i18n=i18n,
        )
        self.add_powerbase_btn.clicked.connect(self.open_scan_dialog)
        toolbar_row.addWidget(self.add_powerbase_btn)

        self.add_virtual_btn = QPushButton("+ Add Virtual Device", devices_group)
        self.add_virtual_btn.setObjectName("btn_arcpro_add_virtual")
        attach_help_tooltip_key(
            self.add_virtual_btn,
            "scalextric_arc_pro.help.add_virtual",
            "Add a virtual ARC PRO powerbase for desk testing with Track Designer and "
            "IO Simulator.",
            i18n=i18n,
        )
        self.add_virtual_btn.clicked.connect(self._on_add_virtual_clicked)
        toolbar_row.addWidget(self.add_virtual_btn)

        toolbar_row.addStretch(1)
        self.help_button = HelpLinkButton(
            "scalextric_arc_pro.overview",
            i18n.t(
                "scalextric_arc_pro.help.overview_topic",
                default=(
                    "Open Scalextric ARC PRO help for BLE powerbase scanning and virtual devices."
                ),
            ),
            event_bus=self._event_bus,
            i18n=i18n,
            parent=devices_group,
        )
        toolbar_row.addWidget(self.help_button)
        devices_layout.addLayout(toolbar_row)

        self.device_list = QListWidget(devices_group)
        self.device_list.setObjectName("list_arcpro_devices")
        self.device_list.setMinimumHeight(120)
        self.device_list.currentItemChanged.connect(self._on_selected_device_changed)
        devices_layout.addWidget(self.device_list)

        # Detail Panel
        self.detail_group = QGroupBox("Device Details", devices_group)
        detail_form = QFormLayout(self.detail_group)
        detail_form.setSpacing(8)

        name_row = QHBoxLayout()
        self.name_edit = QLineEdit(self.detail_group)
        self.name_edit.setObjectName("edit_arcpro_device_name")
        self.rename_btn = QPushButton("Rename", self.detail_group)
        self.rename_btn.setObjectName("btn_arcpro_rename_device")
        self.rename_btn.clicked.connect(self._on_rename_clicked)
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.rename_btn)
        detail_form.addRow("Custom Name:", name_row)

        self.mac_value_label = QLabel("—", self.detail_group)
        self.mac_value_label.setObjectName("lbl_arcpro_mac")
        detail_form.addRow("MAC Address:", self.mac_value_label)

        self.fw_value_label = QLabel("—", self.detail_group)
        self.fw_value_label.setObjectName("lbl_arcpro_firmware")
        detail_form.addRow("Firmware Version:", self.fw_value_label)

        self.last_seen_label = QLabel("Never", self.detail_group)
        self.last_seen_label.setObjectName("lbl_arcpro_last_seen")
        detail_form.addRow("Last Seen:", self.last_seen_label)

        self.enabled_checkbox = QCheckBox("Enabled", self.detail_group)
        self.enabled_checkbox.setObjectName("chk_arcpro_device_enabled")
        self.enabled_checkbox.toggled.connect(self._on_device_enabled_toggled)
        detail_form.addRow("Status:", self.enabled_checkbox)

        remove_row = QHBoxLayout()
        remove_row.addStretch(1)
        self.remove_btn = QPushButton("Remove Device", self.detail_group)
        self.remove_btn.setObjectName("btn_arcpro_remove_device")
        self.remove_btn.clicked.connect(self._on_remove_clicked)
        remove_row.addWidget(self.remove_btn)
        detail_form.addRow("", remove_row)

        devices_layout.addWidget(self.detail_group)
        root.addWidget(devices_group, 1)

        # Connect live engine updates
        self._engine.adapter_checker.adapter_status_changed.connect(self.apply_adapter_status)
        self._engine.ble_service.connection_state_changed.connect(
            self._on_device_connection_changed
        )
        self._engine.service_state_changed.connect(self._on_service_state_changed)
        self._engine.summary_changed.connect(self._on_summary_changed)
        self._engine.devices_changed.connect(self.refresh_devices)

        self.refresh_devices()
        self.apply_adapter_status(
            self._engine.adapter_checker.is_available,
            self._engine.adapter_checker.error_message,
        )
        self._update_service_status_badge(self._engine.get_status_summary())

    def _is_service_running(self) -> bool:
        if self._module is not None and hasattr(self._module, "is_service_running"):
            return bool(self._module.is_service_running())
        return bool(self._engine.is_ble_service_running())

    def _sync_service_active_checkbox(self) -> None:
        running = self._is_service_running()
        self.service_active_checkbox.blockSignals(True)
        self.service_active_checkbox.setChecked(running)
        self.service_active_checkbox.blockSignals(False)

    def _on_service_active_toggled(self, checked: bool) -> None:
        if checked:
            if self._module is not None and hasattr(self._module, "start_service"):
                self._module.start_service(manual=True)
            else:
                self._engine.start_ble_service(auto_connect=True)
        else:
            if self._module is not None and hasattr(self._module, "stop_service"):
                self._module.stop_service()
            else:
                self._engine.stop_ble_service()
        self._sync_service_active_checkbox()
        self._update_action_states()
        self._update_service_status_badge(self._engine.get_status_summary())

    def _update_action_states(self) -> None:
        """Gate Add Powerbase on adapter + live BLE service; keep Add Virtual always enabled."""
        if not shiboken6.isValid(self):
            return
        running = self._is_service_running()
        ble_ready = self._adapter_available and running
        self.service_active_checkbox.setEnabled(self._adapter_available)
        self.add_powerbase_btn.setEnabled(ble_ready)
        self.add_virtual_btn.setEnabled(True)
        if not self._adapter_available:
            self.add_powerbase_btn.setToolTip(
                "Bluetooth adapter unavailable. You can still add Virtual ARC PRO devices."
            )
        elif not running:
            self.add_powerbase_btn.setToolTip(
                "BLE service is stopped. Enable 'BLE Service Active' above to scan for "
                "physical powerbases."
            )
        else:
            self.add_powerbase_btn.setToolTip(
                "Scan for physical Scalextric ARC PRO powerbases via Bluetooth"
            )

    def apply_adapter_status(self, is_available: bool, _error_message: str = "") -> None:
        """Show/hide Bluetooth warning banner while keeping virtual device management enabled."""
        if not shiboken6.isValid(self):
            return
        self._adapter_available = bool(is_available)
        self.warning_banner.setVisible(not self._adapter_available)
        self.autostart_checkbox.setEnabled(self._adapter_available)
        self.device_list.setEnabled(True)
        self._sync_service_active_checkbox()
        self._update_action_states()
        self._update_detail_controls_enabled()
        self._update_service_status_badge(self._engine.get_status_summary())

    def _update_service_status_badge(self, summary: dict[str, Any]) -> None:
        if not shiboken6.isValid(self):
            return
        adapter_ok = bool(summary.get("adapter_available", False))
        service_running = bool(summary.get("service_running", False))
        total = int(summary.get("total_devices", 0))
        connected = int(summary.get("connected_devices", 0))
        connecting = int(summary.get("connecting_devices", 0))
        failed = int(summary.get("failed_devices", 0))

        if not adapter_ok:
            text = "Status: Bluetooth Adapter Unavailable"
            color = "#F59E0B"
        elif not service_running:
            text = "Status: Stopped (Offline)"
            color = "#9CA3AF"
        elif (total > 0 and connected == total and failed == 0 and connecting == 0) or (
            total == 0 and failed == 0 and connecting == 0
        ):
            text = f"Status: Running ({connected}/{total} connected)"
            color = "#22C55E"
        else:
            text = "Status: Connecting..."
            color = "#F59E0B"
        self.service_status_label.setText(text)
        self.service_status_label.setStyleSheet(f"color: {color}; font-weight: 600;")

    def _update_detail_controls_enabled(self) -> None:
        has_selection = self._selected_device_id() is not None
        self.name_edit.setEnabled(has_selection)
        self.rename_btn.setEnabled(has_selection)
        self.remove_btn.setEnabled(has_selection)
        self.enabled_checkbox.setEnabled(has_selection)

    def _selected_device_id(self) -> str | None:
        item = self.device_list.currentItem()
        if item is None:
            return None
        dev_id = item.data(_ROLE_DEVICE_ID)
        return str(dev_id) if isinstance(dev_id, str) else None

    def refresh_devices(self) -> None:
        """Reload all configured powerbases from ``DeviceRepository`` into the list."""
        if not shiboken6.isValid(self):
            return
        previously_selected = self._selected_device_id()
        self.device_list.clear()
        self._devices_by_id.clear()

        devices = self._engine.repository.get_all_devices()
        states = self._engine.ble_service.device_states
        service_running = self._engine.is_ble_service_running()
        restored_row = -1

        for idx, device in enumerate(devices):
            dev_id = device["id"]
            self._devices_by_id[dev_id] = device
            fw = device.get("firmware_version") or "Unknown"
            is_enabled = bool(device.get("enabled", True))
            is_virtual = bool(device.get("is_virtual", False))
            if not is_enabled:
                state = "disconnected"
                badge = "Disabled"
                dot_color = "#6B7280"
            elif is_virtual:
                state = "connected"
                badge = "Virtual"
                dot_color = "#22C55E"
            else:
                state = states.get(dev_id, "disconnected") if service_running else "disconnected"
                badge = _STATUS_BADGE_LABELS.get(state, "Offline")
                dot_color = _STATUS_DOT_COLORS.get(state, "#6B7280")
            tags = f"[Virtual] [{badge}]" if is_virtual and not is_enabled else f"[{badge}]"
            label = f"{device['name']} ({device['mac_address']}) — FW: {fw} {tags}"

            item = QListWidgetItem(_make_status_dot_icon(dot_color), label)
            item.setData(_ROLE_DEVICE_ID, dev_id)
            item.setData(_ROLE_DEVICE_STATE, state)
            self.device_list.addItem(item)
            if dev_id == previously_selected:
                restored_row = idx

        if restored_row >= 0:
            self.device_list.setCurrentRow(restored_row)
        elif self.device_list.count() > 0:
            self.device_list.setCurrentRow(0)
        else:
            self._clear_detail_panel()

        self._update_detail_controls_enabled()

    def _clear_detail_panel(self) -> None:
        self.name_edit.clear()
        self.mac_value_label.setText("—")
        self.fw_value_label.setText("—")
        self.last_seen_label.setText("Never")

    def _on_selected_device_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._clear_detail_panel()
            self._update_detail_controls_enabled()
            return
        dev_id = current.data(_ROLE_DEVICE_ID)
        device = self._devices_by_id.get(str(dev_id))
        if device is None:
            self._clear_detail_panel()
            self._update_detail_controls_enabled()
            return

        self.name_edit.setText(device["name"])
        self.mac_value_label.setText(device["mac_address"])
        self.fw_value_label.setText(device.get("firmware_version") or "Unknown")
        self.last_seen_label.setText(device.get("last_connected_at") or "Never")
        self.enabled_checkbox.blockSignals(True)
        self.enabled_checkbox.setChecked(bool(device.get("enabled", True)))
        self.enabled_checkbox.blockSignals(False)
        self._update_detail_controls_enabled()

    def _on_device_enabled_toggled(self, checked: bool) -> None:
        dev_id = self._selected_device_id()
        if dev_id is None:
            return
        self._engine.set_device_enabled(dev_id, bool(checked))

    def _on_device_connection_changed(self, _device_id: str, _state: str) -> None:
        if not shiboken6.isValid(self):
            return
        self.refresh_devices()
        self._update_service_status_badge(self._engine.get_status_summary())

    def _on_service_state_changed(self, _running: bool) -> None:
        if not shiboken6.isValid(self):
            return
        self._sync_service_active_checkbox()
        self._update_action_states()
        self.refresh_devices()
        self._update_service_status_badge(self._engine.get_status_summary())

    def _on_summary_changed(self, summary: dict[str, Any]) -> None:
        if not shiboken6.isValid(self):
            return
        self._sync_service_active_checkbox()
        self._update_action_states()
        self._update_service_status_badge(summary)

    def _on_rename_clicked(self) -> None:
        dev_id = self._selected_device_id()
        if dev_id is None:
            return
        new_name = self.name_edit.text().strip()
        try:
            self._engine.repository.update_device_name(dev_id, new_name)
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, "Rename Device", str(exc))
            return
        self._engine.notify_devices_changed()

    def _on_remove_clicked(self) -> None:
        dev_id = self._selected_device_id()
        if dev_id is None:
            return
        device = self._devices_by_id.get(dev_id)
        display_name = device["name"] if device else dev_id
        reply = QMessageBox.question(
            self,
            "Remove Powerbase",
            f"Are you sure you want to remove '{display_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._engine.ble_service.disconnect_device(dev_id)
        self._engine.repository.remove_device(dev_id)
        self._engine.notify_devices_changed()

    def _on_add_virtual_clicked(self) -> dict[str, Any]:
        """Create and select a virtual ARC PRO powerbase directly from the preferences list."""
        device = self._engine.repository.add_virtual_device()
        self._engine.notify_devices_changed()
        for idx in range(self.device_list.count()):
            item = self.device_list.item(idx)
            if item is not None and item.data(_ROLE_DEVICE_ID) == device["id"]:
                self.device_list.setCurrentRow(idx)
                break
        self._event_bus.toast_requested.emit(
            "Scalextric ARC PRO",
            f"Added virtual device '{device['name']}'.",
            "info",
        )
        return device

    def open_scan_dialog(self) -> int:
        """Launch the modal ``ArcProScanDialog`` to discover BLE or add virtual powerbases."""
        dialog = ArcProScanDialog(
            repository=self._engine.repository,
            event_bus=self._event_bus,
            scanner_fn=self._scanner_fn,
            handshake_fn=self._handshake_fn,
            driver_available=False if not self._adapter_available else None,
            auto_scan=self._adapter_available,
            parent=self,
        )
        dialog.device_added.connect(lambda _dev: self._engine.notify_devices_changed())
        return dialog.exec()

    def save_settings(self) -> dict[str, Any]:
        """Persist ``scalextric_arc_pro.autostart`` via ``ArcProEngine``."""
        autostart = self.autostart_checkbox.isChecked()
        self._engine.set_autostart_enabled(autostart)
        saved = {"autostart": autostart}
        self.settings_saved.emit(saved)
        return saved
