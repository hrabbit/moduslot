"""Primary PySide6 view for the Physical Inventory Management module."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.inventory.engine import STANDARD_SCALES, InventoryEngine
from modules.inventory.export_dialog import InventoryExportDialog
from modules.inventory.table import InventoryTableView
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus

STANDARD_CATEGORIES: tuple[str, ...] = (
    "Straights",
    "Curves",
    "Chicanes",
    "Crossovers",
    "Lane Changers",
    "Accessories",
)


def _create_metric_card(
    title: str, value_object_name: str, parent: QWidget
) -> tuple[QFrame, QLabel]:
    """Create a dark-themed top summary metric card returning ``(frame, value_label)``."""
    card = QFrame(parent)
    card.setObjectName(f"card_{value_object_name}")
    card.setFrameShape(QFrame.Shape.StyledPanel)
    card.setStyleSheet(
        "QFrame { background-color: #1F2937; border: 1px solid #374151; border-radius: 6px; }"
    )
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 8, 12, 8)
    layout.setSpacing(2)

    title_lbl = QLabel(title, card)
    title_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px; border: none;")
    layout.addWidget(title_lbl)

    value_lbl = QLabel("0", card)
    value_lbl.setObjectName(value_object_name)
    value_lbl.setStyleSheet("color: #38BDF8; font-size: 20px; font-weight: 700; border: none;")
    layout.addWidget(value_lbl)

    return card, value_lbl


class InventoryView(BaseView):
    """Main workspace view for managing physical track and accessory inventory."""

    def __init__(
        self,
        engine: InventoryEngine,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("InventoryView")
        self._inv_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._in_stock_only = True
        self._visible_items_by_id: dict[str, dict[str, Any]] = {}

        i18n = get_i18n()
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # --- Top Summary Banner ---
        banner_layout = QHBoxLayout()
        banner_layout.setSpacing(10)

        card_total, self.lbl_total_pieces = _create_metric_card(
            i18n.t("inventory.total_pieces_owned", "Total Pieces Owned"),
            "lbl_total_pieces",
            self,
        )
        card_skus, self.lbl_unique_skus = _create_metric_card(
            i18n.t("inventory.unique_track_skus", "Unique Track SKUs"),
            "lbl_unique_skus",
            self,
        )
        card_brand, self.lbl_top_brand = _create_metric_card(
            i18n.t("inventory.top_brand", "Top Brand"),
            "lbl_top_brand",
            self,
        )
        self.lbl_top_brand.setText("—")

        banner_layout.addWidget(card_total, 1)
        banner_layout.addWidget(card_skus, 1)
        banner_layout.addWidget(card_brand, 1)
        root.addLayout(banner_layout)

        # --- Filter Toolbar ---
        toolbar_row_1 = QHBoxLayout()
        toolbar_row_1.setSpacing(8)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("input_inventory_search")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setPlaceholderText(
            i18n.t(
                "inventory.search_placeholder",
                "Search by part number, name, location, or notes... (Ctrl+F)",
            )
        )
        toolbar_row_1.addWidget(self.search_input, 2)

        self.brand_combo = QComboBox(self)
        self.brand_combo.setObjectName("combo_inventory_brand")
        toolbar_row_1.addWidget(self.brand_combo, 1)

        self.system_combo = QComboBox(self)
        self.system_combo.setObjectName("combo_inventory_system")
        toolbar_row_1.addWidget(self.system_combo, 1)

        self.scale_combo = QComboBox(self)
        self.scale_combo.setObjectName("combo_inventory_scale")
        self.scale_combo.addItem(i18n.t("inventory.all_scales", "All Scales"), "")
        for scale in STANDARD_SCALES:
            self.scale_combo.addItem(scale, scale)
        toolbar_row_1.addWidget(self.scale_combo)

        self.category_combo = QComboBox(self)
        self.category_combo.setObjectName("combo_inventory_category")
        self.category_combo.addItem(i18n.t("inventory.all_categories", "All Categories"), "")
        for cat in STANDARD_CATEGORIES:
            self.category_combo.addItem(cat, cat)
        toolbar_row_1.addWidget(self.category_combo)

        root.addLayout(toolbar_row_1)

        # --- Stock Mode Toggle & Export Row ---
        toolbar_row_2 = QHBoxLayout()
        toolbar_row_2.setSpacing(8)

        self.stock_mode_group = QButtonGroup(self)
        self.stock_mode_group.setExclusive(True)

        self.btn_in_stock = QPushButton("In My Inventory (0)", self)
        self.btn_in_stock.setObjectName("btn_mode_in_stock")
        self.btn_in_stock.setCheckable(True)
        self.btn_in_stock.setChecked(True)
        self.btn_in_stock.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_full_catalog = QPushButton(
            i18n.t("inventory.all_catalog_parts", "All Catalog Parts"), self
        )
        self.btn_full_catalog.setObjectName("btn_mode_full_catalog")
        self.btn_full_catalog.setCheckable(True)
        self.btn_full_catalog.setCursor(Qt.CursorShape.PointingHandCursor)

        self.stock_mode_group.addButton(self.btn_in_stock, 0)
        self.stock_mode_group.addButton(self.btn_full_catalog, 1)

        toolbar_row_2.addWidget(self.btn_in_stock)
        toolbar_row_2.addWidget(self.btn_full_catalog)
        toolbar_row_2.addStretch(1)

        self.btn_export = QPushButton("Export...", self)
        self.btn_export.setObjectName("btn_export_inventory")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        toolbar_row_2.addWidget(self.btn_export)

        root.addLayout(toolbar_row_2)

        # --- Inventory Table & Empty State ---
        self.table = InventoryTableView(self)
        root.addWidget(self.table, 1)

        self.empty_label = QLabel("", self)
        self.empty_label.setObjectName("lbl_inventory_empty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setStyleSheet("color: #9CA3AF; padding: 24px;")
        self.empty_label.setVisible(False)
        root.addWidget(self.empty_label)

        # Ctrl+F shortcut to focus search
        self._search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self._search_shortcut.activated.connect(self._focus_search)

        # Wire UI signals
        self.search_input.textChanged.connect(self.refresh_table)
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self.refresh_table)
        self.scale_combo.currentIndexChanged.connect(self.refresh_table)
        self.category_combo.currentIndexChanged.connect(self.refresh_table)
        self.btn_in_stock.clicked.connect(lambda: self.set_stock_mode(True))
        self.btn_full_catalog.clicked.connect(lambda: self.set_stock_mode(False))
        self.btn_export.clicked.connect(self.open_export_dialog)

        # Wire table mutations
        self.table.quantity_set.connect(self._on_quantity_set)
        self.table.quantity_adjusted.connect(self._on_quantity_adjusted)
        self.table.metadata_changed.connect(self._on_metadata_changed)
        self.table.inspect_part_requested.connect(self._on_inspect_part_requested)

        # Wire engine updates
        self._inv_engine.catalog_refreshed.connect(self._on_catalog_refreshed)
        self._inv_engine.summary_updated.connect(self._update_summary_banner)

        self._populate_brand_combo()
        self._populate_system_combo()
        self.refresh_all()

    @property
    def in_stock_only(self) -> bool:
        """Return True when displaying only owned inventory pieces."""
        return self._in_stock_only

    def _focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _populate_brand_combo(self) -> None:
        i18n = get_i18n()
        prev_data = self.brand_combo.currentData()
        self.brand_combo.blockSignals(True)
        try:
            self.brand_combo.clear()
            self.brand_combo.addItem(i18n.t("inventory.all_brands", "All Brands"), "")
            for brand in self._inv_engine.get_brands():
                bid = str(brand.get("brand_id") or "")
                bname = str(brand.get("name") or bid)
                if bid:
                    self.brand_combo.addItem(bname, bid)
            if prev_data:
                idx = self.brand_combo.findData(prev_data)
                if idx >= 0:
                    self.brand_combo.setCurrentIndex(idx)
        finally:
            self.brand_combo.blockSignals(False)

    def _populate_system_combo(self) -> None:
        i18n = get_i18n()
        selected_brand = str(self.brand_combo.currentData() or "") or None
        prev_data = self.system_combo.currentData()
        self.system_combo.blockSignals(True)
        try:
            self.system_combo.clear()
            self.system_combo.addItem(i18n.t("inventory.all_systems", "All Systems"), "")
            for system in self._inv_engine.get_systems(brand_id=selected_brand):
                sid = str(system.get("system_id") or "")
                sname = str(system.get("name") or sid)
                if sid:
                    self.system_combo.addItem(sname, sid)
            if prev_data:
                idx = self.system_combo.findData(prev_data)
                if idx >= 0:
                    self.system_combo.setCurrentIndex(idx)
        finally:
            self.system_combo.blockSignals(False)

    def _on_brand_changed(self) -> None:
        self._populate_system_combo()
        self.refresh_table()

    def _on_catalog_refreshed(self, _count: int) -> None:
        self._populate_brand_combo()
        self._populate_system_combo()
        self.refresh_all()

    def set_stock_mode(self, in_stock_only: bool) -> None:
        """Toggle between ``In My Inventory`` and ``All Catalog Parts`` views."""
        self._in_stock_only = bool(in_stock_only)
        self.btn_in_stock.setChecked(self._in_stock_only)
        self.btn_full_catalog.setChecked(not self._in_stock_only)
        self.refresh_table()

    def reset_filters(self) -> None:
        """Reset all search and facet dropdowns to their unfiltered defaults."""
        self.search_input.blockSignals(True)
        self.brand_combo.blockSignals(True)
        self.system_combo.blockSignals(True)
        self.scale_combo.blockSignals(True)
        self.category_combo.blockSignals(True)
        try:
            self.search_input.clear()
            self.brand_combo.setCurrentIndex(0)
            self._populate_system_combo()
            self.system_combo.setCurrentIndex(0)
            self.scale_combo.setCurrentIndex(0)
            self.category_combo.setCurrentIndex(0)
        finally:
            self.search_input.blockSignals(False)
            self.brand_combo.blockSignals(False)
            self.system_combo.blockSignals(False)
            self.scale_combo.blockSignals(False)
            self.category_combo.blockSignals(False)
        self.refresh_table()

    def refresh_all(self) -> None:
        """Refresh both the summary metrics banner and the inventory table."""
        self._update_summary_banner(self._inv_engine.get_summary_stats())
        self.refresh_table()

    def refresh_table(self) -> None:
        """Query merged & filtered items from the engine and repopulate the table."""
        items = self._inv_engine.get_merged_items(
            in_stock_only=self._in_stock_only,
            brand_id=str(self.brand_combo.currentData() or "") or None,
            system_id=str(self.system_combo.currentData() or "") or None,
            scale=str(self.scale_combo.currentData() or "") or None,
            category=str(self.category_combo.currentData() or "") or None,
            search_query=self.search_input.text().strip() or None,
        )
        self._visible_items_by_id = {str(item["part_id"]): item for item in items}
        self.table.populate(items)

        i18n = get_i18n()
        has_rows = bool(items)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)
        if not has_rows:
            if self._in_stock_only:
                self.empty_label.setText(
                    i18n.t(
                        "inventory.empty_in_stock",
                        "No pieces in your inventory match the current filters. "
                        "Switch to All Catalog Parts to add pieces.",
                    )
                )
            else:
                self.empty_label.setText(
                    i18n.t(
                        "inventory.empty_catalog",
                        "No catalog parts match the current filters.",
                    )
                )

    def _update_summary_banner(self, stats: dict[str, Any]) -> None:
        total = int(stats.get("total_pieces", 0))
        unique = int(stats.get("unique_skus", 0))
        top_brand = str(stats.get("top_brand") or "—")

        self.lbl_total_pieces.setText(str(total))
        self.lbl_unique_skus.setText(str(unique))
        self.lbl_top_brand.setText(top_brand)

        i18n = get_i18n()
        base_label = i18n.t("inventory.in_my_inventory", "In My Inventory")
        self.btn_in_stock.setText(f"{base_label} ({unique})")

    def _on_quantity_set(self, part_id: str, new_qty: int) -> None:
        item = self._visible_items_by_id.get(part_id)
        if item is None:
            return
        self._inv_engine.set_quantity(part_id, item, new_qty)
        if self._in_stock_only and new_qty == 0:
            self.refresh_table()

    def _on_quantity_adjusted(self, part_id: str, delta: int) -> None:
        item = self._visible_items_by_id.get(part_id)
        if item is None:
            return
        new_qty = self._inv_engine.adjust_quantity(part_id, item, delta)
        if self._in_stock_only and new_qty == 0:
            self.refresh_table()
        else:
            self.table.update_row_quantity(part_id, new_qty)

    def _on_metadata_changed(self, part_id: str, location: str, notes: str) -> None:
        item = self._visible_items_by_id.get(part_id)
        if item is None:
            return
        self._inv_engine.update_metadata(part_id, item, location=location, notes=notes)

    def _on_inspect_part_requested(self, part_number: str, system_id: str) -> None:
        self._event_bus.inspect_part_requested.emit(part_number, system_id)

    def open_export_dialog(self) -> InventoryExportDialog:
        """Open the modal ``InventoryExportDialog`` pre-filled with active brand/scale filters."""
        dialog = InventoryExportDialog(
            self._inv_engine,
            initial_brand_id=str(self.brand_combo.currentData() or "") or None,
            initial_scale=str(self.scale_combo.currentData() or "") or None,
            parent=self,
        )
        if dialog.exec() == InventoryExportDialog.DialogCode.Accepted and dialog.exported_path:
            self._event_bus.toast_requested.emit(
                "success",
                "Inventory Exported",
                f"Exported {dialog.exported_count} item(s) to {dialog.exported_path.name}.",
            )
        return dialog

    def refresh_catalog(self) -> int:
        """Trigger a catalog refresh from ``parts_manager`` and update the view."""
        return self._inv_engine.refresh_catalog()

    def on_activated(self) -> None:
        """Refresh merged inventory state non-destructively when navigating to this tab."""
        super().on_activated()
        self.refresh_all()
