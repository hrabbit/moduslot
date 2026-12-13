"""Scan & Add dialog for discovering Carrera DIGITAL USB Serial and AppConnect BLE Control Units."""

from __future__ import annotations

from collections.abc import Callable
from typing import override

from PySide6.QtCore import Qt, QThread, Signal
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


class _CarreraScanWorker(QThread):
    """Background worker executing ``carreralib.connection.scan()`` off the UI thread."""

    scan_finished = Signal(list)

    def __init__(
        self,
        scan_fn: Callable[[], list[tuple[str, str]]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._scan_fn = scan_fn

    @override
    def run(self) -> None:
        try:
            results = list(self._scan_fn())
        except Exception:
            results = []
        self.scan_finished.emit(results)


class CarreraScanDialog(QDialog):
    """Dialog to scan, manually enter, or create a Virtual Carrera Control Unit."""

    def __init__(
        self,
        *,
        existing_paths: set[str] | None = None,
        scan_fn: Callable[[], list[tuple[str, str]]] | None = None,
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
        self._scan_fn = scan_fn if scan_fn is not None else scan_carrera_devices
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

    def start_scan(self) -> None:
        """Launch a background scan for available Carrera Control Units."""
        if self._worker is not None and self._worker.isRunning():
            return
        i18n = get_i18n()
        self.btn_scan.setEnabled(False)
        self.status_label.setText(
            i18n.t(
                "carrera_digital.scan.scanning",
                default="Scanning USB Serial & AppConnect Bluetooth...",
            )
        )
        self._worker = _CarreraScanWorker(self._scan_fn, parent=self)
        self._worker.scan_finished.connect(self._on_scan_finished)
        self._worker.start()

    def _on_scan_finished(self, results: list[tuple[str, str]]) -> None:
        self.btn_scan.setEnabled(True)
        self.device_list.clear()
        added = 0
        for path, transport in results:
            if path.strip().lower() in self._existing_paths:
                continue
            tag = "[BLE]" if transport == "bluetooth" else "[USB]"
            item = QListWidgetItem(f"{tag} {path}")
            item.setData(Qt.ItemDataRole.UserRole, (path, transport))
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
