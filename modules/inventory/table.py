"""High-performance inventory table, 2D thumbnail preview, and stock control widgets."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from modules.parts_manager.geometry import geometry_from_dict
from moduslot.core.i18n import get_i18n

COL_THUMBNAIL = 0
COL_PART_NUMBER = 1
COL_NAME = 2
COL_META = 3
COL_CATEGORY = 4
COL_QUANTITY = 5
COL_LOCATION = 6
COL_NOTES = 7
COL_ACTION = 8

_HEADERS: tuple[str, ...] = (
    "",
    "Part #",
    "Name",
    "Brand / System / Scale",
    "Category",
    "Stock",
    "Location",
    "Notes",
    "Action",
)


def _extract_part_preview_geometry(
    part_def: dict[str, Any],
) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
    """Extract roadbed boundary polygon and sampled slot polylines from a catalog part."""
    boundary_pts: list[tuple[float, float]] = []
    slot_lines: list[list[tuple[float, float]]] = []

    surface = part_def.get("surface")
    if isinstance(surface, dict):
        raw_poly = surface.get("boundary_polygon") or surface.get("outline")
        if isinstance(raw_poly, list):
            for pt in raw_poly:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    boundary_pts.append((float(pt[0]), float(pt[1])))
                elif isinstance(pt, dict) and "x" in pt and "y" in pt:
                    boundary_pts.append((float(pt["x"]), float(pt["y"])))

    raw_slots = part_def.get("slots")
    if isinstance(raw_slots, list):
        for slot in raw_slots:
            if not isinstance(slot, dict):
                continue
            geom_raw = slot.get("geometry")
            if not isinstance(geom_raw, dict):
                continue
            try:
                evaluator = geometry_from_dict(geom_raw)
                sampled = evaluator.sample(16)
                pts = [(float(p.x), float(p.y)) for p in sampled]
                if len(pts) >= 2:
                    slot_lines.append(pts)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue

    return boundary_pts, slot_lines


class PartThumbnailWidget(QWidget):
    """Compact 2D vector schematic preview rendered from ``parts_manager`` geometry."""

    def __init__(self, part_def: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(56, 36)
        self._boundary, self._slots = _extract_part_preview_geometry(part_def)

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        all_pts: list[tuple[float, float]] = list(self._boundary)
        for line in self._slots:
            all_pts.extend(line)

        if not all_pts:
            painter.setPen(QPen(QColor("#374151"), 1.0))
            painter.setBrush(QBrush(QColor("#1F2937")))
            painter.drawRoundedRect(6, 6, self.width() - 12, self.height() - 12, 4, 4)
            painter.end()
            return

        xs = [p[0] for p in all_pts]
        ys = [p[1] for p in all_pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)

        pad = 4.0
        scale = min((self.width() - 2 * pad) / span_x, (self.height() - 2 * pad) / span_y)
        cx = (min_x + max_x) / 2.0
        cy = (min_y + max_y) / 2.0
        half_w = self.width() / 2.0
        half_h = self.height() / 2.0

        def _to_widget(pt: tuple[float, float]) -> QPointF:
            return QPointF(half_w + (pt[0] - cx) * scale, half_h - (pt[1] - cy) * scale)

        if len(self._boundary) >= 3:
            poly = QPolygonF([_to_widget(pt) for pt in self._boundary])
            painter.setBrush(QBrush(QColor("#1F2937")))
            painter.setPen(QPen(QColor("#4B5563"), 1.0))
            painter.drawPolygon(poly)

        slot_pen = QPen(QColor("#38BDF8"), 1.2)
        painter.setPen(slot_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for line in self._slots:
            path = QPainterPath()
            path.moveTo(_to_widget(line[0]))
            for pt in line[1:]:
                path.lineTo(_to_widget(pt))
            painter.drawPath(path)

        painter.end()


class QuantityControlWidget(QWidget):
    """Inline stock badge and quick adjustment controls (``-``, spinbox, ``+``, ``+2``, ``+4``)."""

    quantity_set = Signal(str, int)
    quantity_adjusted = Signal(str, int)

    def __init__(
        self,
        part_id: str,
        quantity: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._part_id = part_id

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(4)

        self.badge_label = QLabel(self)
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_label.setMinimumWidth(56)
        layout.addWidget(self.badge_label)

        self.btn_dec = QPushButton("-", self)
        self.btn_dec.setFixedSize(24, 24)
        self.btn_dec.setToolTip("Decrement quantity by 1")
        self.btn_dec.clicked.connect(lambda: self.quantity_adjusted.emit(self._part_id, -1))
        layout.addWidget(self.btn_dec)

        self.spinbox = QSpinBox(self)
        self.spinbox.setRange(0, 99999)
        self.spinbox.setFixedWidth(58)
        self.spinbox.setValue(max(0, int(quantity)))
        self.spinbox.valueChanged.connect(self._on_spin_changed)
        layout.addWidget(self.spinbox)

        self.btn_inc = QPushButton("+", self)
        self.btn_inc.setFixedSize(24, 24)
        self.btn_inc.setToolTip("Increment quantity by 1")
        self.btn_inc.clicked.connect(lambda: self.quantity_adjusted.emit(self._part_id, 1))
        layout.addWidget(self.btn_inc)

        self.btn_inc2 = QPushButton("+2", self)
        self.btn_inc2.setFixedSize(30, 24)
        self.btn_inc2.setToolTip("Add pair (+2)")
        self.btn_inc2.clicked.connect(lambda: self.quantity_adjusted.emit(self._part_id, 2))
        layout.addWidget(self.btn_inc2)

        self.btn_inc4 = QPushButton("+4", self)
        self.btn_inc4.setFixedSize(30, 24)
        self.btn_inc4.setToolTip("Add pack (+4)")
        self.btn_inc4.clicked.connect(lambda: self.quantity_adjusted.emit(self._part_id, 4))
        layout.addWidget(self.btn_inc4)

        self._update_badge(max(0, int(quantity)))

    def set_quantity(self, quantity: int) -> None:
        """Update displayed quantity without emitting a recursive change signal."""
        clamped = max(0, int(quantity))
        self.spinbox.blockSignals(True)
        self.spinbox.setValue(clamped)
        self.spinbox.blockSignals(False)
        self._update_badge(clamped)

    def _on_spin_changed(self, value: int) -> None:
        self._update_badge(value)
        self.quantity_set.emit(self._part_id, value)

    def _update_badge(self, quantity: int) -> None:
        self.badge_label.setText(f"Qty: {quantity}")
        if quantity > 0:
            self.badge_label.setStyleSheet(
                "background-color: #0284C7; color: #FFFFFF; "
                "border-radius: 4px; padding: 2px 6px; font-weight: 600;"
            )
        else:
            self.badge_label.setStyleSheet(
                "background-color: #1F2937; color: #9CA3AF; "
                "border: 1px solid #374151; border-radius: 4px; padding: 2px 6px;"
            )


class InventoryTableView(QTableWidget):
    """Inventory catalog table supporting inline quantity, location, notes, and inspection."""

    quantity_set = Signal(str, int)
    quantity_adjusted = Signal(str, int)
    metadata_changed = Signal(str, str, str)
    inspect_part_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(_HEADERS), parent)
        self.setObjectName("InventoryTableView")
        self.setHorizontalHeaderLabels(list(_HEADERS))
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(46)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)

        header = self.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(COL_THUMBNAIL, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_PART_NUMBER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_META, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_CATEGORY, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_QUANTITY, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(COL_LOCATION, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_NOTES, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_ACTION, QHeaderView.ResizeMode.ResizeToContents)

        self.setColumnWidth(COL_THUMBNAIL, 64)
        self.setColumnWidth(COL_QUANTITY, 244)
        self.setColumnWidth(COL_LOCATION, 130)
        self.setColumnWidth(COL_NOTES, 160)

        self._is_populating = False
        self._row_part_ids: list[str] = []
        self._qty_widgets: dict[str, QuantityControlWidget] = {}

        self.itemChanged.connect(self._on_item_changed)

    def populate(self, items: list[dict[str, Any]]) -> None:
        """Replace table rows with ``items`` cleanly while suppressing spurious edit signals."""
        self._is_populating = True
        self.blockSignals(True)
        try:
            self.setRowCount(0)
            self._row_part_ids.clear()
            self._qty_widgets.clear()

            i18n = get_i18n()
            blueprint_label = i18n.t("inventory.view_blueprint", "View Blueprint")
            bold_font = QFont()
            bold_font.setBold(True)

            self.setRowCount(len(items))
            for row_idx, item in enumerate(items):
                part_id = str(item["part_id"])
                part_number = str(item.get("part_number") or part_id)
                system_id = str(item.get("system_id") or "")
                self._row_part_ids.append(part_id)

                # Col 0: 2D Vector Thumbnail
                thumb = PartThumbnailWidget(item.get("part_def") or {}, self)
                self.setCellWidget(row_idx, COL_THUMBNAIL, thumb)

                # Col 1: Part Number
                pn_item = QTableWidgetItem(part_number)
                pn_item.setFont(bold_font)
                pn_item.setFlags(pn_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                pn_item.setData(Qt.ItemDataRole.UserRole, part_id)
                self.setItem(row_idx, COL_PART_NUMBER, pn_item)

                # Col 2: Name
                name_item = QTableWidgetItem(str(item.get("name") or part_number))
                name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.setItem(row_idx, COL_NAME, name_item)

                # Col 3: Brand / System / Scale
                brand_str = str(item.get("brand") or item.get("brand_id") or "")
                system_str = str(item.get("system") or item.get("system_id") or "")
                scale_str = str(item.get("scale") or "")
                meta_parts = [p for p in (brand_str, system_str, scale_str) if p]
                meta_item = QTableWidgetItem(" · ".join(meta_parts))
                meta_item.setFlags(meta_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.setItem(row_idx, COL_META, meta_item)

                # Col 4: Category
                cat_item = QTableWidgetItem(str(item.get("category") or ""))
                cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.setItem(row_idx, COL_CATEGORY, cat_item)

                # Col 5: Quantity Controls
                qty_widget = QuantityControlWidget(
                    part_id=part_id,
                    quantity=int(item.get("quantity_owned", 0)),
                    parent=self,
                )
                qty_widget.quantity_set.connect(self.quantity_set.emit)
                qty_widget.quantity_adjusted.connect(self.quantity_adjusted.emit)
                self._qty_widgets[part_id] = qty_widget
                self.setCellWidget(row_idx, COL_QUANTITY, qty_widget)

                # Col 6: Location (inline editable)
                loc_item = QTableWidgetItem(str(item.get("location") or ""))
                loc_item.setData(Qt.ItemDataRole.UserRole, part_id)
                self.setItem(row_idx, COL_LOCATION, loc_item)

                # Col 7: Notes (inline editable)
                notes_item = QTableWidgetItem(str(item.get("notes") or ""))
                notes_item.setData(Qt.ItemDataRole.UserRole, part_id)
                self.setItem(row_idx, COL_NOTES, notes_item)

                # Col 8: View Blueprint button
                btn_blueprint = QPushButton(blueprint_label, self)
                btn_blueprint.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_blueprint.setToolTip(f"Inspect {part_number} in Parts Manager")
                btn_blueprint.clicked.connect(
                    lambda _checked=False, pn=part_number, sid=system_id: (
                        self.inspect_part_requested.emit(pn, sid)
                    )
                )
                self.setCellWidget(row_idx, COL_ACTION, btn_blueprint)
        finally:
            self.blockSignals(False)
            self._is_populating = False

    def update_row_quantity(self, part_id: str, new_quantity: int) -> None:
        """Update the quantity control widget for ``part_id`` in-place if visible."""
        widget = self._qty_widgets.get(part_id)
        if widget is not None:
            widget.set_quantity(new_quantity)

    def get_quantity_widget(self, part_id: str) -> QuantityControlWidget | None:
        """Return the ``QuantityControlWidget`` for ``part_id`` if currently rendered."""
        return self._qty_widgets.get(part_id)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._is_populating:
            return
        col = item.column()
        if col not in {COL_LOCATION, COL_NOTES}:
            return
        row = item.row()
        if row < 0 or row >= len(self._row_part_ids):
            return
        part_id = self._row_part_ids[row]
        loc_item = self.item(row, COL_LOCATION)
        notes_item = self.item(row, COL_NOTES)
        location = loc_item.text() if loc_item is not None else ""
        notes = notes_item.text() if notes_item is not None else ""
        self.metadata_changed.emit(part_id, location, notes)
