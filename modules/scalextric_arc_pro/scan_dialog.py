"""BLE discovery dialog for scanning and pairing Scalextric ARC PRO powerbases."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import inspect
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, override

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.scalextric_arc_pro.service import ARC_PRO_SERVICE_UUID, FIRMWARE_REV_CHAR_UUID
from modules.scalextric_arc_pro.storage import DeviceRepository, normalize_mac_address
from moduslot.core.logger import get_logger
from moduslot.services.event_bus import EventBus, get_event_bus

_logger = get_logger("modules.scalextric_arc_pro.scan_dialog")

BLEAK_REQUIREMENT = "bleak>=0.21.0"
BLUETOOTH_UNAVAILABLE_MESSAGE = "Bluetooth subsystem unavailable"


def check_bleak_available() -> bool:
    """Return True if the ``bleak`` BLE driver package can be imported."""
    try:
        import bleak

        return bleak is not None
    except ImportError:
        return False


HAS_BLEAK: bool = check_bleak_available()


@dataclass(frozen=True, slots=True)
class DiscoveredPeripheral:
    """Normalized BLE advertisement record for a discovered peripheral."""

    name: str
    mac_address: str
    rssi: int | None = None
    service_uuids: tuple[str, ...] = field(default_factory=tuple)


ScannerFn = Callable[[float], list[DiscoveredPeripheral]]
HandshakeFn = Callable[[str], str]


def is_arc_pro_peripheral(peripheral: DiscoveredPeripheral) -> bool:
    """Return True if ``peripheral`` advertises an ARC PRO name or GATT service UUID."""
    lower_uuids = {u.strip().lower() for u in peripheral.service_uuids}
    if ARC_PRO_SERVICE_UUID.lower() in lower_uuids:
        return True
    name_lower = (peripheral.name or "").strip().lower()
    return "arc" in name_lower or "scalextric" in name_lower


def filter_discovered_peripherals(
    peripherals: list[DiscoveredPeripheral],
    configured_macs: set[str],
) -> list[DiscoveredPeripheral]:
    """Filter peripherals to ARC PRO units excluding already-configured MAC addresses."""
    normalized_configured = {mac.strip().upper() for mac in configured_macs}
    seen_macs: set[str] = set()
    results: list[DiscoveredPeripheral] = []
    for item in peripherals:
        if not is_arc_pro_peripheral(item):
            continue
        try:
            norm_mac = normalize_mac_address(item.mac_address)
        except ValueError:
            continue
        if norm_mac in normalized_configured or norm_mac in seen_macs:
            continue
        seen_macs.add(norm_mac)
        results.append(
            DiscoveredPeripheral(
                name=item.name or "Scalextric ARC PRO",
                mac_address=norm_mac,
                rssi=item.rssi,
                service_uuids=item.service_uuids,
            )
        )
    return results


def default_ble_scan(
    timeout_s: float = 4.0,
    cancel_event: threading.Event | None = None,
) -> list[DiscoveredPeripheral]:
    """Scan nearby BLE peripherals using ``bleak.BleakScanner`` with cooperative cancellation."""
    bleak_mod = importlib.import_module("bleak")
    scanner_cls = bleak_mod.BleakScanner

    async def _discover() -> list[DiscoveredPeripheral]:
        if cancel_event is not None and hasattr(scanner_cls, "__aenter__"):
            collected: dict[str, tuple[Any, Any]] = {}

            def _on_detect(device: Any, adv_data: Any) -> None:
                addr = str(getattr(device, "address", ""))
                if addr:
                    collected[addr] = (device, adv_data)

            deadline = time.monotonic() + max(0.1, float(timeout_s))
            async with scanner_cls(detection_callback=_on_detect):
                while time.monotonic() < deadline:
                    if cancel_event.is_set():
                        break
                    await asyncio.sleep(min(0.1, max(0.01, deadline - time.monotonic())))
            found = collected
        else:
            found = await scanner_cls.discover(timeout=timeout_s, return_adv=True)

        items: list[DiscoveredPeripheral] = []
        for _addr, (device, adv_data) in found.items():
            items.append(
                DiscoveredPeripheral(
                    name=str(getattr(device, "name", "") or getattr(adv_data, "local_name", "")),
                    mac_address=str(getattr(device, "address", "")),
                    rssi=getattr(adv_data, "rssi", None),
                    service_uuids=tuple(getattr(adv_data, "service_uuids", []) or ()),
                )
            )
        return items

    return asyncio.run(_discover())


def default_ble_handshake(mac_address: str) -> str:
    """Connect briefly to ``mac_address`` via ``bleak`` and read firmware revision string."""
    bleak_mod = importlib.import_module("bleak")
    client_cls = bleak_mod.BleakClient

    async def _read_fw() -> str:
        async with client_cls(mac_address) as client:
            raw = await client.read_gatt_char(FIRMWARE_REV_CHAR_UUID)
            return bytes(raw).decode("utf-8", errors="replace").strip() or "Unknown"

    try:
        return asyncio.run(_read_fw())
    except Exception as exc:
        _logger.debug("Firmware handshake failed for %s: %s", mac_address, exc)
        return "Unknown"


class _BleScanWorker(QThread):
    """Background worker executing BLE peripheral discovery with cooperative cancellation."""

    scan_finished = Signal(list)
    scan_failed = Signal(str)

    def __init__(
        self,
        scanner_fn: ScannerFn,
        timeout_s: float = 4.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scanner_fn = scanner_fn
        self._timeout_s = timeout_s
        self._cancel_event = threading.Event()

    @property
    def cancel_event(self) -> threading.Event:
        """Return the cooperative cancellation event for this scan worker."""
        return self._cancel_event

    @property
    def is_cancelled(self) -> bool:
        """Return True once ``cancel()`` has been requested."""
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        """Request cooperative cancellation of the in-flight scan."""
        self._cancel_event.set()
        self.requestInterruption()

    def stop(self) -> None:
        """Alias for ``cancel()``."""
        self.cancel()

    def _invoke_scanner(self) -> list[DiscoveredPeripheral]:
        try:
            params = inspect.signature(self._scanner_fn).parameters
            accepts_cancel = "cancel_event" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
        except (TypeError, ValueError):
            accepts_cancel = False
        if accepts_cancel:
            return list(self._scanner_fn(self._timeout_s, cancel_event=self._cancel_event))
        return list(self._scanner_fn(self._timeout_s))

    def run(self) -> None:
        try:
            devices = self._invoke_scanner()
            if not self._cancel_event.is_set():
                self.scan_finished.emit(devices)
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.scan_failed.emit(str(exc))


class _BleHandshakeWorker(QThread):
    """Background worker performing brief BLE firmware handshake on a selected device."""

    handshake_finished = Signal(str)
    handshake_failed = Signal(str)

    def __init__(
        self,
        handshake_fn: HandshakeFn,
        mac_address: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._handshake_fn = handshake_fn
        self._mac_address = mac_address
        self._cancel_event = threading.Event()

    @property
    def is_cancelled(self) -> bool:
        """Return True once ``cancel()`` has been requested."""
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        """Request cooperative cancellation of the handshake worker."""
        self._cancel_event.set()
        self.requestInterruption()

    def stop(self) -> None:
        """Alias for ``cancel()``."""
        self.cancel()

    def run(self) -> None:
        try:
            firmware = self._handshake_fn(self._mac_address)
            if not self._cancel_event.is_set():
                self.handshake_finished.emit(firmware or "Unknown")
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.handshake_failed.emit(str(exc))


class ArcProScanDialog(QDialog):
    """Modal dialog for discovering and adding new Scalextric ARC PRO powerbases."""

    device_added = Signal(dict)

    def __init__(
        self,
        repository: DeviceRepository,
        *,
        event_bus: EventBus | None = None,
        scanner_fn: ScannerFn | None = None,
        handshake_fn: HandshakeFn | None = None,
        driver_available: bool | None = None,
        auto_scan: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ArcProScanDialog")
        self.setWindowTitle("Scan for Scalextric ARC PRO Devices")
        self.setModal(True)
        self.setMinimumSize(580, 380)

        self._repository = repository
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._scanner_fn: ScannerFn = scanner_fn if scanner_fn is not None else default_ble_scan
        self._handshake_fn: HandshakeFn = (
            handshake_fn if handshake_fn is not None else default_ble_handshake
        )
        if driver_available is not None:
            self._driver_available = bool(driver_available)
        elif scanner_fn is not None:
            self._driver_available = True
        else:
            self._driver_available = check_bleak_available()

        self._discovered: list[DiscoveredPeripheral] = []
        self._scan_worker: _BleScanWorker | None = None
        self._handshake_worker: _BleHandshakeWorker | None = None
        self._stopping_workers: bool = False
        self._pending_peripheral: DiscoveredPeripheral | None = None
        self._added_device: dict[str, Any] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Header + scanning progress bar
        header_row = QHBoxLayout()
        self.status_label = QLabel("Scanning for nearby Scalextric ARC PRO devices...", self)
        self.status_label.setObjectName("arcpro_scan_status_label")
        header_row.addWidget(self.status_label, 1)

        self.rescan_btn = QPushButton("Refresh / Rescan", self)
        self.rescan_btn.setObjectName("btn_arcpro_rescan")
        self.rescan_btn.clicked.connect(self.start_scan)
        header_row.addWidget(self.rescan_btn)
        root.addLayout(header_row)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("arcpro_scan_progress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        # Discovered devices table
        self.device_table = QTableWidget(0, 4, self)
        self.device_table.setObjectName("arcpro_scan_table")
        self.device_table.setHorizontalHeaderLabels(
            ["Device Name", "MAC Address / UUID", "RSSI (Signal)", "Status"]
        )
        self.device_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.device_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.device_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.device_table.verticalHeader().setVisible(False)
        header = self.device_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.device_table.itemSelectionChanged.connect(self._update_add_button_state)
        root.addWidget(self.device_table, 1)

        # Virtual ARC PRO device creation (always available even without Bluetooth)
        virtual_row = QHBoxLayout()
        self.virtual_name_edit = QLineEdit(self)
        self.virtual_name_edit.setObjectName("edit_arcpro_virtual_name")
        self.virtual_name_edit.setPlaceholderText(
            "Virtual device name (optional, e.g. Virtual ARC PRO 1)"
        )
        self.add_virtual_btn = QPushButton("+ Add Virtual Device", self)
        self.add_virtual_btn.setObjectName("btn_arcpro_add_virtual")
        self.add_virtual_btn.clicked.connect(self._on_add_virtual_clicked)
        virtual_row.addWidget(self.virtual_name_edit, 1)
        virtual_row.addWidget(self.add_virtual_btn)
        root.addLayout(virtual_row)

        # Footer action buttons
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("btn_arcpro_scan_cancel")
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.add_btn = QPushButton("Add Device", self)
        self.add_btn.setObjectName("btn_arcpro_scan_add")
        self.add_btn.setEnabled(False)
        self.add_btn.clicked.connect(self._on_add_clicked)
        footer.addWidget(self.add_btn)
        root.addLayout(footer)

        if not self._driver_available:
            self._show_subsystem_unavailable("bleak package could not be imported")
        elif auto_scan:
            self.start_scan()

    def _show_subsystem_unavailable(self, diagnostic_reason: str = "") -> None:
        """Display a clean unavailable status in the scanning list and log diagnostics."""
        if diagnostic_reason:
            _logger.error("Bluetooth subsystem unavailable: %s", diagnostic_reason)
        else:
            _logger.error("Bluetooth subsystem unavailable.")
        self._discovered.clear()
        self.device_table.clearSpans()
        self.device_table.setRowCount(1)
        placeholder = QTableWidgetItem(BLUETOOTH_UNAVAILABLE_MESSAGE)
        placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
        self.device_table.setItem(0, 0, placeholder)
        self.device_table.setSpan(0, 0, 1, 4)
        self.rescan_btn.setEnabled(False)
        self.add_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_label.setText(BLUETOOTH_UNAVAILABLE_MESSAGE)

    @property
    def has_bleak_driver(self) -> bool:
        """Return True if the BLE driver is currently available for scanning."""
        return self._driver_available

    @property
    def added_device(self) -> dict[str, Any] | None:
        """Return the newly added device record once saved, or ``None``."""
        return self._added_device

    def _on_add_virtual_clicked(self) -> None:
        """Create a virtual ARC PRO powerbase without requiring BLE hardware."""
        custom_name = self.virtual_name_edit.text().strip() or None
        try:
            record = self._repository.add_virtual_device(name=custom_name)
        except ValueError as exc:
            QMessageBox.warning(self, "Add Virtual Device", str(exc))
            return
        self._added_device = record
        self.device_added.emit(record)
        self._event_bus.toast_requested.emit(
            "Scalextric ARC PRO",
            f"Virtual ARC PRO '{record['name']}' added.",
            "success",
        )
        self.accept()

    def start_scan(self) -> None:
        """Begin an asynchronous BLE scan in a background worker thread."""
        if not self._driver_available:
            self._show_subsystem_unavailable("bleak package is not available")
            return
        if self._stopping_workers or (
            self._scan_worker is not None and self._scan_worker.isRunning()
        ):
            return
        self._discovered.clear()
        self.device_table.clearSpans()
        self.device_table.setRowCount(0)
        self.add_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText("Scanning for nearby Scalextric ARC PRO devices...")

        worker = _BleScanWorker(self._scanner_fn, parent=None)
        worker.scan_finished.connect(self._on_scan_finished)
        worker.scan_failed.connect(self._on_scan_failed)
        self._scan_worker = worker
        worker.start()

    def _on_scan_finished(self, raw_peripherals: list[DiscoveredPeripheral]) -> None:
        configured_macs = self._repository.get_configured_mac_addresses()
        filtered = filter_discovered_peripherals(raw_peripherals, configured_macs)
        self._discovered = filtered
        self._populate_table(filtered)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.rescan_btn.setEnabled(True)
        if filtered:
            self.status_label.setText(f"Found {len(filtered)} available ARC PRO powerbase(s).")
        else:
            self.status_label.setText("No new Scalextric ARC PRO devices found.")

    def _on_scan_failed(self, error_message: str) -> None:
        if "no module named 'bleak'" in error_message.lower():
            self._driver_available = False
            self._show_subsystem_unavailable(error_message)
            return
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.rescan_btn.setEnabled(True)
        self.status_label.setText(f"Scan failed: {error_message}")

    def _populate_table(self, peripherals: list[DiscoveredPeripheral]) -> None:
        self.device_table.clearSpans()
        self.device_table.setRowCount(len(peripherals))
        for row, item in enumerate(peripherals):
            rssi_text = f"{item.rssi} dBm" if item.rssi is not None else "N/A"
            self.device_table.setItem(row, 0, QTableWidgetItem(item.name))
            self.device_table.setItem(row, 1, QTableWidgetItem(item.mac_address))
            self.device_table.setItem(row, 2, QTableWidgetItem(rssi_text))
            self.device_table.setItem(row, 3, QTableWidgetItem("Available"))

    def _selected_peripheral(self) -> DiscoveredPeripheral | None:
        selected_rows = self.device_table.selectionModel().selectedRows()
        if not selected_rows:
            return None
        row = selected_rows[0].row()
        if 0 <= row < len(self._discovered):
            return self._discovered[row]
        return None

    def _update_add_button_state(self) -> None:
        has_selection = self._selected_peripheral() is not None
        busy = self._handshake_worker is not None and self._handshake_worker.isRunning()
        self.add_btn.setEnabled(self._driver_available and has_selection and not busy)

    def _on_add_clicked(self) -> None:
        peripheral = self._selected_peripheral()
        if peripheral is None:
            return
        self._pending_peripheral = peripheral
        self.add_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText(
            f"Connecting to {peripheral.name} ({peripheral.mac_address}) to read firmware..."
        )

        worker = _BleHandshakeWorker(self._handshake_fn, peripheral.mac_address, parent=None)
        worker.handshake_finished.connect(self._on_handshake_finished)
        worker.handshake_failed.connect(self._on_handshake_failed)
        self._handshake_worker = worker
        worker.start()

    def _on_handshake_finished(self, firmware_version: str) -> None:
        peripheral = self._pending_peripheral
        self._pending_peripheral = None
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        if peripheral is None:
            return

        default_name = self._repository.generate_unique_default_name(peripheral.mac_address)
        device_id = f"arcpro_{uuid.uuid4().hex[:8]}"
        try:
            saved = self._repository.add_device(
                device_id=device_id,
                name=default_name,
                mac_address=peripheral.mac_address,
                firmware_version=firmware_version,
            )
        except Exception as exc:
            self.rescan_btn.setEnabled(True)
            self._update_add_button_state()
            QMessageBox.warning(self, "Add Device Failed", str(exc))
            return

        self._added_device = saved
        self.device_added.emit(saved)
        self._event_bus.toast_requested.emit(
            "Scalextric ARC PRO",
            f"Scalextric ARC PRO '{saved['name']}' added successfully",
            "success",
        )
        self.accept()

    def _on_handshake_failed(self, error_message: str) -> None:
        self._pending_peripheral = None
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.rescan_btn.setEnabled(True)
        self._update_add_button_state()
        self.status_label.setText(f"Handshake failed: {error_message}")

    def _stop_workers(self) -> None:
        """Cancel, disconnect, and join all background scan/handshake worker threads."""
        if self._stopping_workers:
            return
        self._stopping_workers = True
        try:
            scan_worker = self._scan_worker
            if scan_worker is not None:
                scan_worker.cancel()
                with contextlib.suppress(RuntimeError, TypeError):
                    scan_worker.scan_finished.disconnect(self._on_scan_finished)
                with contextlib.suppress(RuntimeError, TypeError):
                    scan_worker.scan_failed.disconnect(self._on_scan_failed)
                if scan_worker.isRunning():
                    scan_worker.quit()
                    scan_worker.wait(2000)
                self._scan_worker = None

            handshake_worker = self._handshake_worker
            if handshake_worker is not None:
                handshake_worker.cancel()
                with contextlib.suppress(RuntimeError, TypeError):
                    handshake_worker.handshake_finished.disconnect(self._on_handshake_finished)
                with contextlib.suppress(RuntimeError, TypeError):
                    handshake_worker.handshake_failed.disconnect(self._on_handshake_failed)
                if handshake_worker.isRunning():
                    handshake_worker.quit()
                    handshake_worker.wait(2000)
                self._handshake_worker = None
        finally:
            self._stopping_workers = False

    @override
    def reject(self) -> None:
        """Stop active worker threads before rejecting (Cancel / Esc)."""
        self._stop_workers()
        super().reject()

    @override
    def accept(self) -> None:
        """Stop active worker threads before accepting."""
        self._stop_workers()
        super().accept()

    @override
    def done(self, result: int) -> None:
        """Ensure background workers are joined on any dialog completion path."""
        self._stop_workers()
        super().done(result)

    @override
    def closeEvent(self, event: Any) -> None:
        """Ensure background worker threads finish cleanly before dialog closes."""
        self._stop_workers()
        super().closeEvent(event)
