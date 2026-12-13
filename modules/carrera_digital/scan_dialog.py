"""Scan & Add dialog for discovering Carrera DIGITAL USB Serial and AppConnect BLE Control Units."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.carrera_digital.service import scan_carrera_devices
from modules.carrera_digital.storage import infer_transport_type
from moduslot.core.i18n import get_i18n

_logger = logging.getLogger("moduslot.modules.carrera_digital")

APPCONNECT_DEVICE_NAME = "Control_Unit"
APPCONNECT_SERVICE_UUID = "39df7777-b1b4-b90b-57f1-7144ae4e4a6a"


def _extract_service_uuids(device: Any, adv_data: Any = None) -> set[str]:
    """Collect advertised BLE service UUIDs from a bleak device/advertisement pair."""
    uuids: set[str] = set()
    if adv_data is not None:
        raw_adv = getattr(adv_data, "service_uuids", None) or []
        uuids.update(str(u).strip().lower() for u in raw_adv if u)

    metadata = getattr(device, "metadata", None)
    if isinstance(metadata, dict):
        raw_meta = metadata.get("uuids") or []
        uuids.update(str(u).strip().lower() for u in raw_meta if u)

    raw_direct = getattr(device, "service_uuids", None) or []
    uuids.update(str(u).strip().lower() for u in raw_direct if u)
    return uuids


def _is_appconnect_ble_device(device: Any, adv_data: Any = None) -> bool:
    """Return True if a discovered BLE device is a Carrera AppConnect Control Unit."""
    name = getattr(device, "name", None)
    if isinstance(name, str) and name.strip() == APPCONNECT_DEVICE_NAME:
        return True
    return APPCONNECT_SERVICE_UUID in _extract_service_uuids(device, adv_data)


def discover_ble_control_units(
    timeout: float = 5.0,
    cancel_event: threading.Event | None = None,
) -> list[tuple[str, str]]:
    """Discover all nearby Carrera AppConnect BLE Control Units via ``bleak``."""
    if cancel_event is not None and cancel_event.is_set():
        return []
    try:
        from bleak import BleakScanner
    except ImportError:
        return []

    async def _scan_async() -> Any:
        if cancel_event is not None and hasattr(BleakScanner, "__aenter__"):
            collected: dict[str, tuple[Any, Any]] = {}

            def _on_detect(device: Any, adv_data: Any) -> None:
                addr = str(getattr(device, "address", "") or "").strip()
                if addr:
                    collected[addr] = (device, adv_data)

            deadline = time.monotonic() + max(0.1, float(timeout))
            async with BleakScanner(detection_callback=_on_detect):
                while time.monotonic() < deadline:
                    if cancel_event.is_set():
                        break
                    await asyncio.sleep(min(0.1, max(0.01, deadline - time.monotonic())))
            return collected
        return await BleakScanner.discover(timeout=timeout)

    try:
        discovered = asyncio.run(_scan_async())
    except Exception as exc:
        _logger.debug("Carrera BLE discovery unavailable or failed: %s", exc)
        return []

    if cancel_event is not None and cancel_event.is_set():
        return []

    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    items: list[tuple[Any, Any]]
    if isinstance(discovered, dict):
        items = [
            (val[0], val[1]) if isinstance(val, tuple) and len(val) >= 2 else (val, None)
            for val in discovered.values()
        ]
    else:
        items = [(dev, None) for dev in (discovered or [])]

    for device, adv_data in items:
        if not _is_appconnect_ble_device(device, adv_data):
            continue
        address = str(getattr(device, "address", "") or "").strip()
        if not address:
            continue
        key = address.lower()
        if key in seen:
            continue
        seen.add(key)
        results.append((address, "bluetooth"))

    return results


def discover_serial_control_units() -> list[tuple[str, str]]:
    """Discover available USB serial ports via ``carreralib`` or ``pyserial``."""
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    for path, transport in scan_carrera_devices():
        if transport != "serial":
            continue
        cleaned = path.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            results.append((cleaned, "serial"))

    if not results:
        try:
            from serial.tools import list_ports
        except ImportError:
            return results
        try:
            for port in list_ports.comports():
                device = str(getattr(port, "device", "") or "").strip()
                hwid = str(getattr(port, "hwid", "") or "").strip().lower()
                if not device or hwid == "n/a":
                    continue
                key = device.lower()
                if key not in seen:
                    seen.add(key)
                    results.append((device, "serial"))
        except Exception as exc:
            _logger.debug("Serial port enumeration failed: %s", exc)

    return results


def discover_carrera_devices(
    ble_timeout: float = 5.0,
    cancel_event: threading.Event | None = None,
) -> list[tuple[str, str]]:
    """Combine USB serial discovery and multi-device ``bleak`` AppConnect BLE discovery."""
    if cancel_event is not None and cancel_event.is_set():
        return []
    serial_devices = discover_serial_control_units()
    if cancel_event is not None and cancel_event.is_set():
        return []
    ble_devices = discover_ble_control_units(timeout=ble_timeout, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        return []

    combined: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path, transport in [*serial_devices, *ble_devices]:
        cleaned = path.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            combined.append((cleaned, transport))
    return combined


def _invoke_scan_fn(
    scan_fn: Callable[..., list[tuple[str, str]]],
    cancel_event: threading.Event,
) -> list[tuple[str, str]]:
    """Invoke ``scan_fn``, forwarding ``cancel_event`` when accepted by its signature."""
    try:
        sig = inspect.signature(scan_fn)
    except (TypeError, ValueError):
        return list(scan_fn())
    if "cancel_event" in sig.parameters:
        return list(scan_fn(cancel_event=cancel_event))
    return list(scan_fn())


class _CarreraScanWorker(QThread):
    """Background worker executing serial + multi-device BLE discovery off the UI thread."""

    scan_finished = Signal(list)

    def __init__(
        self,
        scan_fn: Callable[..., list[tuple[str, str]]],
    ) -> None:
        super().__init__(None)
        self._scan_fn = scan_fn
        self._cancel_event = threading.Event()

    @property
    def is_cancelled(self) -> bool:
        """Return True if cooperative cancellation has been requested."""
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        """Signal the background scan loop to exit promptly and suppress signal emission."""
        self._cancel_event.set()
        self.requestInterruption()

    @override
    def run(self) -> None:
        if self._cancel_event.is_set():
            return
        try:
            results = _invoke_scan_fn(self._scan_fn, self._cancel_event)
        except Exception:
            results = []
        if not self._cancel_event.is_set():
            self.scan_finished.emit(results)


class CarreraScanDialog(QDialog):
    """Dialog to scan, manually enter, or create a Virtual Carrera Control Unit."""

    def __init__(
        self,
        *,
        existing_paths: set[str] | None = None,
        scan_fn: Callable[..., list[tuple[str, str]]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        i18n = get_i18n()
        self.setObjectName("CarreraScanDialog")
        self.setWindowTitle(
            i18n.t("carrera_digital.scan.title", default="Add Carrera Digital Control Unit")
        )
        self.resize(480, 380)

        self._existing_paths: set[str] = {p.strip().lower() for p in (existing_paths or set())}
        self._scan_fn = scan_fn if scan_fn is not None else discover_carrera_devices
        self._worker: _CarreraScanWorker | None = None

        self.selected_device_path: str | None = None
        self.selected_device_name: str | None = None
        self.selected_transport: str = "serial"
        self.selected_virtual: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.status_label = QLabel(
            i18n.t(
                "carrera_digital.scan.no_devices",
                default=(
                    "No new Control Units found. Enter a serial port or BLE MAC below, "
                    "or add a Virtual CU."
                ),
            ),
            self,
        )
        self.status_label.setWordWrap(True)
        self.btn_scan = QPushButton(
            i18n.t("carrera_digital.scan.scan_btn", default="Scan Devices"),
            self,
        )
        self.btn_scan.setObjectName("btn_carrera_scan_devices")
        self.btn_scan.clicked.connect(self.start_scan)
        top_row.addWidget(self.status_label, 1)
        top_row.addWidget(self.btn_scan)
        layout.addLayout(top_row)

        self.device_list = QListWidget(self)
        self.device_list.setObjectName("list_carrera_scanned_devices")
        self.device_list.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.device_list, 1)

        self.pairing_hint_label = QLabel(
            i18n.t(
                "carrera_digital.ble_pairing_hint",
                default=(
                    "Tip: Carrera AppConnect® uses Bluetooth LE directly — do not manually pair "
                    "it in OS Bluetooth settings before scanning."
                ),
            ),
            self,
        )
        self.pairing_hint_label.setObjectName("label_carrera_ble_pairing_hint")
        self.pairing_hint_label.setWordWrap(True)
        self.pairing_hint_label.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        layout.addWidget(self.pairing_hint_label)

        form = QFormLayout()
        self.manual_path_edit = QLineEdit(self)
        self.manual_path_edit.setObjectName("edit_carrera_manual_path")
        self.manual_path_edit.setPlaceholderText(
            i18n.t(
                "carrera_digital.scan.manual_placeholder",
                default="/dev/ttyUSB0, COM3, or C6:34:FA:1D:1D:5D",
            )
        )
        form.addRow(
            i18n.t("carrera_digital.scan.manual_label", default="Manual Serial Port / BLE MAC:"),
            self.manual_path_edit,
        )

        self.name_edit = QLineEdit(self)
        self.name_edit.setObjectName("edit_carrera_device_name")
        form.addRow(
            i18n.t("carrera_digital.scan.name_label", default="Device Name:"),
            self.name_edit,
        )
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.btn_add_virtual = QPushButton(
            i18n.t("carrera_digital.scan.add_virtual", default="+ Add Virtual CU"),
            self,
        )
        self.btn_add_virtual.setObjectName("btn_carrera_scan_add_virtual")
        self.btn_add_virtual.clicked.connect(self._on_add_virtual)

        self.btn_add_selected = QPushButton(
            i18n.t("carrera_digital.scan.add_selected", default="Add Selected"),
            self,
        )
        self.btn_add_selected.setObjectName("btn_carrera_add_selected")
        self.btn_add_selected.setEnabled(False)
        self.btn_add_selected.clicked.connect(self._on_add_selected)

        self.btn_add_manual = QPushButton(
            i18n.t("carrera_digital.scan.add_manual", default="Add Manual"),
            self,
        )
        self.btn_add_manual.setObjectName("btn_carrera_add_manual")
        self.btn_add_manual.clicked.connect(self._on_add_manual)

        btn_row.addWidget(self.btn_add_virtual)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_add_manual)
        btn_row.addWidget(self.btn_add_selected)
        layout.addLayout(btn_row)

    def _stop_scan_worker(self) -> None:
        """Cancel, disconnect, and join any running background scan ``QThread``."""
        worker = self._worker
        if worker is None:
            return
        self._worker = None
        worker.cancel()
        with contextlib.suppress(RuntimeError, TypeError):
            worker.scan_finished.disconnect(self._on_scan_finished)
        if worker.isRunning():
            worker.quit()
            worker.wait(3000)

    def start_scan(self) -> None:
        """Launch a background scan for available Carrera Control Units."""
        self._stop_scan_worker()
        i18n = get_i18n()
        self.btn_scan.setEnabled(False)
        self.status_label.setText(
            i18n.t(
                "carrera_digital.scan.scanning",
                default="Scanning USB Serial & AppConnect Bluetooth...",
            )
        )
        self._worker = _CarreraScanWorker(self._scan_fn)
        self._worker.scan_finished.connect(self._on_scan_finished)
        self._worker.start()

    def _on_scan_finished(self, results: list[tuple[str, str]]) -> None:
        if not shiboken6.isValid(self):
            return
        self.btn_scan.setEnabled(True)
        self.device_list.clear()
        added = 0
        seen: set[str] = set()
        for path, transport in results:
            cleaned = path.strip()
            key = cleaned.lower()
            if not cleaned or key in seen or key in self._existing_paths:
                continue
            seen.add(key)
            tag = "[BLE]" if transport == "bluetooth" else "[USB]"
            item = QListWidgetItem(f"{tag} {cleaned}")
            item.setData(Qt.ItemDataRole.UserRole, (cleaned, transport))
            self.device_list.addItem(item)
            added += 1

        if added == 0:
            i18n = get_i18n()
            self.status_label.setText(
                i18n.t(
                    "carrera_digital.scan.no_devices",
                    default=(
                        "No new Control Units found. Enter a serial port or BLE MAC below, "
                        "or add a Virtual CU."
                    ),
                )
            )
        else:
            self.status_label.setText(f"Found {added} new Control Unit(s).")

    def _on_selection_changed(self) -> None:
        self.btn_add_selected.setEnabled(self.device_list.currentItem() is not None)

    def _on_add_selected(self) -> None:
        item = self.device_list.currentItem()
        if item is None:
            return
        path, transport = item.data(Qt.ItemDataRole.UserRole)
        self.selected_device_path = str(path)
        self.selected_transport = str(transport)
        self.selected_device_name = self.name_edit.text().strip() or f"Carrera CU ({path})"
        self.selected_virtual = False
        self.accept()

    def _on_add_manual(self) -> None:
        path = self.manual_path_edit.text().strip()
        if not path:
            return
        self.selected_device_path = path
        self.selected_transport = infer_transport_type(path)
        self.selected_device_name = self.name_edit.text().strip() or f"Carrera CU ({path})"
        self.selected_virtual = False
        self.accept()

    def _on_add_virtual(self) -> None:
        self.selected_virtual = True
        self.selected_device_name = self.name_edit.text().strip() or None
        self.selected_transport = "virtual"
        self.accept()

    @override
    def reject(self) -> None:
        self._stop_scan_worker()
        super().reject()

    @override
    def accept(self) -> None:
        self._stop_scan_worker()
        super().accept()

    @override
    def done(self, result: int) -> None:
        self._stop_scan_worker()
        super().done(result)

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_scan_worker()
        super().closeEvent(event)
