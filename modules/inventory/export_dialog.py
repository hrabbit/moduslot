"""Interactive export configuration dialog for the Physical Inventory module."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from modules.inventory.engine import STANDARD_SCALES, InventoryEngine
from modules.inventory.exporter import InventoryExporter
from moduslot.core.i18n import get_i18n

SCOPE_ALL = "all"
SCOPE_BRAND = "brand"
SCOPE_BRAND_SCALE = "brand_scale"


class InventoryExportDialog(QDialog):
    """Modal dialog configuring filtered CSV/JSON inventory exports."""

    def __init__(
        self,
        engine: InventoryEngine,
        *,
        initial_brand_id: str | None = None,
        initial_scale: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._custom_path_chosen = False
        self._exported_path: Path | None = None
        self._exported_count = 0

        i18n = get_i18n()
        self.setWindowTitle(i18n.t("inventory.export_inventory", "Export Inventory"))
        self.setMinimumWidth(480)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        # --- Export Scope ---
        scope_group = QGroupBox(i18n.t("inventory.export_scope", "Export Scope"), self)
        scope_layout = QVBoxLayout(scope_group)

        self.scope_button_group = QButtonGroup(self)
        self.radio_scope_all = QRadioButton("All Inventory", scope_group)
        self.radio_scope_brand = QRadioButton("Selected Brand", scope_group)
        self.radio_scope_brand_scale = QRadioButton("Selected Brand + Scale", scope_group)

        self.scope_button_group.addButton(self.radio_scope_all, 0)
        self.scope_button_group.addButton(self.radio_scope_brand, 1)
        self.scope_button_group.addButton(self.radio_scope_brand_scale, 2)
        self.radio_scope_all.setChecked(True)

        scope_layout.addWidget(self.radio_scope_all)
        scope_layout.addWidget(self.radio_scope_brand)
        scope_layout.addWidget(self.radio_scope_brand_scale)

        filter_form = QFormLayout()
        self.brand_combo = QComboBox(scope_group)
        self.brand_combo.addItem(i18n.t("inventory.all_brands", "All Brands"), "")
        for brand in self._engine.get_brands():
            bid = str(brand.get("brand_id") or "")
            bname = str(brand.get("name") or bid)
            if bid:
                self.brand_combo.addItem(bname, bid)

        self.scale_combo = QComboBox(scope_group)
        self.scale_combo.addItem(i18n.t("inventory.all_scales", "All Scales"), "")
        for scale in STANDARD_SCALES:
            self.scale_combo.addItem(scale, scale)

        self.chk_in_stock = QCheckBox("In-Stock Only (Quantity > 0)", scope_group)
        self.chk_in_stock.setChecked(True)

        filter_form.addRow("Brand:", self.brand_combo)
        filter_form.addRow("Scale:", self.scale_combo)
        filter_form.addRow("", self.chk_in_stock)
        scope_layout.addLayout(filter_form)
        root.addWidget(scope_group)

        # --- Format Selection ---
        fmt_group = QGroupBox("Format", self)
        fmt_layout = QHBoxLayout(fmt_group)
        self.format_button_group = QButtonGroup(self)
        self.radio_csv = QRadioButton("CSV (.csv)", fmt_group)
        self.radio_json = QRadioButton("JSON (.json)", fmt_group)
        self.format_button_group.addButton(self.radio_csv, 0)
        self.format_button_group.addButton(self.radio_json, 1)
        self.radio_csv.setChecked(True)
        fmt_layout.addWidget(self.radio_csv)
        fmt_layout.addWidget(self.radio_json)
        fmt_layout.addStretch(1)
        root.addWidget(fmt_group)

        # --- Destination Picker ---
        dest_group = QGroupBox("Destination File", self)
        dest_layout = QHBoxLayout(dest_group)
        self.path_edit = QLineEdit(dest_group)
        self.browse_button = QPushButton("Browse...", dest_group)
        dest_layout.addWidget(self.path_edit, 1)
        dest_layout.addWidget(self.browse_button)
        root.addWidget(dest_group)

        # --- Live Match Preview ---
        self.preview_label = QLabel("", self)
        self.preview_label.setProperty("role", "muted")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        root.addWidget(self.preview_label)

        # --- Dialog Buttons ---
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save,
            self,
        )
        save_btn = self.button_box.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setText("Export")
        root.addWidget(self.button_box)

        # Apply initial pre-selections if provided
        self._apply_initial_filters(initial_brand_id, initial_scale)

        # Wire signals
        self.scope_button_group.idToggled.connect(self._on_criteria_changed)
        self.brand_combo.currentIndexChanged.connect(self._on_criteria_changed)
        self.scale_combo.currentIndexChanged.connect(self._on_criteria_changed)
        self.chk_in_stock.toggled.connect(self._on_criteria_changed)
        self.format_button_group.idToggled.connect(self._on_format_changed)
        self.browse_button.clicked.connect(self._on_browse_clicked)
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)

        self._sync_control_states()
        self._refresh_default_path()
        self._refresh_preview()

    @property
    def exported_path(self) -> Path | None:
        """Return the destination path written by the last successful export."""
        return self._exported_path

    @property
    def exported_count(self) -> int:
        """Return the number of inventory records written by the last export."""
        return self._exported_count

    def _apply_initial_filters(
        self,
        initial_brand_id: str | None,
        initial_scale: str | None,
    ) -> None:
        has_brand = False
        if initial_brand_id:
            idx = self.brand_combo.findData(initial_brand_id)
            if idx >= 0:
                self.brand_combo.setCurrentIndex(idx)
                has_brand = True

        has_scale = False
        if initial_scale:
            idx = self.scale_combo.findData(initial_scale)
            if idx >= 0:
                self.scale_combo.setCurrentIndex(idx)
                has_scale = True

        if has_brand and has_scale:
            self.radio_scope_brand_scale.setChecked(True)
        elif has_brand:
            self.radio_scope_brand.setChecked(True)

    def selected_scope(self) -> str:
        """Return active export scope: ``'all'``, ``'brand'``, or ``'brand_scale'``."""
        if self.radio_scope_brand_scale.isChecked():
            return SCOPE_BRAND_SCALE
        if self.radio_scope_brand.isChecked():
            return SCOPE_BRAND
        return SCOPE_ALL

    def selected_format(self) -> str:
        """Return selected export format: ``'csv'`` or ``'json'``."""
        return "json" if self.radio_json.isChecked() else "csv"

    def selected_filter_criteria(self) -> dict[str, Any]:
        """Return the active filter dictionary derived from dialog controls."""
        scope = self.selected_scope()
        brand_id = str(self.brand_combo.currentData() or "") if scope != SCOPE_ALL else ""
        scale = str(self.scale_combo.currentData() or "") if scope == SCOPE_BRAND_SCALE else ""
        return {
            "scope": scope,
            "brand_id": brand_id or None,
            "scale": scale or None,
            "in_stock_only": self.chk_in_stock.isChecked(),
        }

    def _sync_control_states(self) -> None:
        scope = self.selected_scope()
        self.brand_combo.setEnabled(scope in {SCOPE_BRAND, SCOPE_BRAND_SCALE})
        self.scale_combo.setEnabled(scope == SCOPE_BRAND_SCALE)

    def _refresh_default_path(self) -> None:
        if self._custom_path_chosen:
            current = Path(self.path_edit.text().strip()) if self.path_edit.text().strip() else None
            if current is not None:
                ext = ".json" if self.selected_format() == "json" else ".csv"
                self.path_edit.setText(str(current.with_suffix(ext)))
            return
        criteria = self.selected_filter_criteria()
        default_path = InventoryExporter.default_export_path(
            brand_id=criteria["brand_id"],
            fmt=self.selected_format(),
        )
        self.path_edit.setText(str(default_path))

    def _collect_filtered_items(self) -> list[dict[str, Any]]:
        criteria = self.selected_filter_criteria()
        all_items = self._engine.get_merged_items(in_stock_only=False)
        return InventoryExporter.filter_items(
            all_items,
            brand_id=criteria["brand_id"],
            scale=criteria["scale"],
            in_stock_only=criteria["in_stock_only"],
        )

    def _refresh_preview(self) -> None:
        items = self._collect_filtered_items()
        total_pieces = sum(int(i.get("quantity_owned", 0)) for i in items)
        self.preview_label.setText(
            f"Ready to export {len(items)} part(s) ({total_pieces} total pieces)."
        )

    def _on_criteria_changed(self, *_args: object) -> None:
        self._sync_control_states()
        self._refresh_default_path()
        self._refresh_preview()

    def _on_format_changed(self, *_args: object) -> None:
        self._refresh_default_path()

    def _on_browse_clicked(self) -> None:
        fmt = self.selected_format()
        file_filter = (
            "JSON Files (*.json);;All Files (*)"
            if fmt == "json"
            else "CSV Files (*.csv);;All Files (*)"
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Select Export Destination",
            self.path_edit.text().strip(),
            file_filter,
        )
        if chosen:
            self._custom_path_chosen = True
            self.path_edit.setText(chosen)

    def perform_export(self) -> Path:
        """Execute the configured export immediately and return the written path."""
        criteria = self.selected_filter_criteria()
        items = self._collect_filtered_items()
        target = Path(self.path_edit.text().strip())

        if self.selected_format() == "json":
            written = InventoryExporter.export_json(target, items, filter_criteria=criteria)
        else:
            written = InventoryExporter.export_csv(target, items)

        self._exported_path = written
        self._exported_count = len(items)
        return written

    def _on_accept(self) -> None:
        if not self.path_edit.text().strip():
            self._refresh_default_path()
        self.perform_export()
        self.accept()
