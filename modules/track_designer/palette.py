"""Floatable / dockable Parts Palette widget for the Track Designer module."""

from __future__ import annotations

import json
from typing import Any, override

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDrag,
    QEnterEvent,
    QFont,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.canvas import MIME_TYPE_SLOTFORGE_PART, _extract_boundary_points
from modules.track_designer.engine import TrackDesignerEngine
from slotforge.core.i18n import get_i18n
from slotforge.ui.icons import get_icon_manager


def build_part_mime_data(part_number: str, system_id: str = "") -> QMimeData:
    """Create a ``QMimeData`` carrying ``application/x-slotforge-part`` JSON payload."""
    mime = QMimeData()
    payload = json.dumps(
        {
            "part_number": str(part_number),
            "system_id": str(system_id),
        }
    ).encode("utf-8")
    mime.setData(MIME_TYPE_SLOTFORGE_PART, QByteArray(payload))
    return mime


def _format_part_dimensions(part_def: dict[str, Any]) -> str:
    """Build a concise dimension badge string from a part's Layer 1 surface metadata."""
    surface = part_def.get("surface", {})
    if not isinstance(surface, dict):
        return ""
    width = surface.get("width_mm", surface.get("track_width_mm"))
    length = surface.get("length_mm")
    sweep = surface.get("sweep_angle_deg")
    parts: list[str] = []
    if sweep is not None:
        parts.append(f"{float(sweep):g}°")
    if length is not None:
        parts.append(f"{float(length):g} mm")
    if width is not None:
        parts.append(f"W {float(width):g} mm")
    return " · ".join(parts)


def _build_search_haystack(part_def: dict[str, Any]) -> str:
    """Build a normalized lowercase searchable string for a catalog part definition."""
    tokens: list[str] = [
        str(part_def.get("part_number") or ""),
        str(part_def.get("id") or ""),
        str(part_def.get("catalog_sku") or ""),
        str(part_def.get("subvariant_code") or ""),
        str(part_def.get("name") or ""),
        str(part_def.get("category") or ""),
        str(part_def.get("description") or ""),
        _format_part_dimensions(part_def),
    ]
    surface = part_def.get("surface", {})
    if isinstance(surface, dict):
        length = surface.get("length_mm")
        width = surface.get("width_mm", surface.get("track_width_mm"))
        sweep = surface.get("sweep_angle_deg")
        if length is not None:
            tokens.append(f"{float(length):g}mm")
        if width is not None:
            tokens.append(f"{float(width):g}mm")
        if sweep is not None:
            tokens.append(f"{float(sweep):g}°")
    return " ".join(tok for tok in tokens if tok).lower()


class _PaletteSearchLineEdit(QLineEdit):
    """Search input that clears and emits ``escape_pressed`` when Escape is pressed."""

    escape_pressed = Signal()

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.text():
                self.clear()
            self.clearFocus()
            self.escape_pressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class PartThumbnailWidget(QWidget):
    """Compact 2D vector thumbnail preview of a track part's boundary polygon."""

    def __init__(self, part_def: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points = _extract_boundary_points(part_def)
        self.setFixedSize(44, 44)

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#111827"))

        if not self._points:
            painter.end()
            return

        xs = [p[0] for p in self._points]
        ys = [p[1] for p in self._points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)
        margin = 5.0
        scale = min((self.width() - 2 * margin) / span_x, (self.height() - 2 * margin) / span_y)
        off_x = (self.width() - span_x * scale) * 0.5 - min_x * scale
        off_y = (self.height() - span_y * scale) * 0.5 - min_y * scale

        poly = QPolygonF([QPointF(x * scale + off_x, y * scale + off_y) for x, y in self._points])
        painter.setBrush(QBrush(QColor("#2B2B2B")))
        painter.setPen(QPen(QColor("#38BDF8"), 1.2))
        painter.drawPolygon(poly)
        painter.end()


class PartCardWidget(QFrame):
    """Interactive draggable catalog part card displayed inside ``PartsPaletteWidget``."""

    clicked = Signal(str)
    hovered = Signal(str)
    unhovered = Signal(str)

    def __init__(self, part_def: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TrackPartCard")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._part_def = part_def
        self._part_number = str(part_def.get("part_number") or part_def.get("id") or "")
        self._system_id = str(part_def.get("system_id") or "")
        self._search_haystack = _build_search_haystack(part_def)
        self._drag_start_pos: QPoint | None = None
        self._did_drag = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        self.thumbnail = PartThumbnailWidget(part_def, self)
        layout.addWidget(self.thumbnail)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        name_text = str(part_def.get("name", self._part_number))
        self.name_label = QLabel(name_text, self)
        name_font = QFont()
        name_font.setPointSize(9)
        name_font.setBold(True)
        self.name_label.setFont(name_font)
        self.name_label.setWordWrap(True)
        text_col.addWidget(self.name_label)

        dims = _format_part_dimensions(part_def)
        meta_text = f"#{self._part_number}" + (f"  ·  {dims}" if dims else "")
        self.meta_label = QLabel(meta_text, self)
        self.meta_label.setProperty("role", "muted")
        text_col.addWidget(self.meta_label)

        layout.addLayout(text_col, 1)

    @property
    def part_number(self) -> str:
        """Return the catalog part number represented by this card."""
        return self._part_number

    @property
    def system_id(self) -> str:
        """Return the Tier 2 TrackSystem ID represented by this card."""
        return self._system_id

    def matches_query(self, query: str) -> bool:
        """Return ``True`` when all whitespace-separated query tokens match this part."""
        stripped = query.strip().lower()
        if not stripped:
            return True
        return all(token in self._search_haystack for token in stripped.split())

    def create_mime_data(self) -> QMimeData:
        """Build the drag-and-drop ``QMimeData`` for this part card."""
        return build_part_mime_data(self._part_number, self._system_id)

    @override
    def enterEvent(self, event: QEnterEvent) -> None:
        self.hovered.emit(self._part_number)
        super().enterEvent(event)

    @override
    def leaveEvent(self, event: QEvent) -> None:
        self.unhovered.emit(self._part_number)
        super().leaveEvent(event)

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self._did_drag = False
        super().mousePressEvent(event)

    @override
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._did_drag = True
            drag = QDrag(self)
            drag.setMimeData(self.create_mime_data())
            drag.setPixmap(self.thumbnail.grab())
            drag.exec(Qt.DropAction.CopyAction)
            self._drag_start_pos = None
            return
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._did_drag:
            self.clicked.emit(self._part_number)
        self._drag_start_pos = None
        self._did_drag = False
        super().mouseReleaseEvent(event)


class PartsPaletteWidget(QWidget):
    """Brand / Track System / Category filterable palette of draggable track parts."""

    part_clicked = Signal(str)
    part_hovered = Signal(str)
    part_unhovered = Signal()
    flip_requested = Signal()
    toggle_head_requested = Signal()
    visibility_changed = Signal(bool)
    search_escape_pressed = Signal()

    def __init__(
        self,
        engine: TrackDesignerEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PartsPaletteWidget")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._engine = engine
        self._cards: list[PartCardWidget] = []
        self._category_sections: dict[str, tuple[QPushButton, QWidget]] = {}
        self._category_cards: dict[str, list[PartCardWidget]] = {}
        self._saved_expanded_state: dict[str, bool] = {}
        self._search_active: bool = False
        self._no_matches_label: QLabel | None = None

        i18n = get_i18n()

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Tier 1 Brand Dropdown
        self.brand_label = QLabel(i18n.tr("track_designer.palette.brand", default="Brand"), self)
        root.addWidget(self.brand_label)
        self.brand_combo = QComboBox(self)
        self.brand_combo.setObjectName("palette_brand_combo")
        root.addWidget(self.brand_combo)

        # Tier 2 Track System Dropdown
        self.system_label = QLabel(
            i18n.tr("track_designer.palette.track_system", default="Track System"),
            self,
        )
        root.addWidget(self.system_label)
        self.system_combo = QComboBox(self)
        self.system_combo.setObjectName("palette_system_combo")
        root.addWidget(self.system_combo)

        # Interactive Search Input
        self.search_input = _PaletteSearchLineEdit(self)
        self.search_input.setObjectName("palette_search_input")
        self.search_input.setPlaceholderText(
            i18n.tr(
                "track_designer.palette.search_placeholder",
                default="Search parts (e.g. C8205, R2, hairpin)...",
            )
        )
        self.search_input.setClearButtonEnabled(True)
        search_icon = get_icon_manager().get_icon("search")
        if not search_icon.isNull():
            self.search_input.addAction(search_icon, QLineEdit.ActionPosition.LeadingPosition)
        self.search_input.textChanged.connect(self._filter_parts)
        self.search_input.escape_pressed.connect(self.search_escape_pressed.emit)
        root.addWidget(self.search_input)

        # Scrollable Category Accordion List
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        self._list_container = QWidget(self.scroll_area)
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setContentsMargins(0, 4, 0, 4)
        self._list_layout.setSpacing(6)
        self._list_layout.addStretch(1)
        self.scroll_area.setWidget(self._list_container)
        root.addWidget(self.scroll_area, 1)

        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)

        self.refresh_catalog()

    def focus_search(self) -> None:
        """Focus the palette search input and select any existing query text."""
        self.search_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_input.selectAll()

    @property
    def part_cards(self) -> list[PartCardWidget]:
        """Return the list of currently displayed ``PartCardWidget`` instances."""
        return list(self._cards)

    @property
    def selected_brand_id(self) -> str | None:
        """Return the currently selected Tier 1 ``brand_id``, or ``None`` for All."""
        data = self.brand_combo.currentData()
        return str(data) if isinstance(data, str) and data else None

    @property
    def selected_system_id(self) -> str | None:
        """Return the currently selected Tier 2 ``system_id``, or ``None`` for All."""
        data = self.system_combo.currentData()
        return str(data) if isinstance(data, str) and data else None

    def refresh_catalog(self) -> None:
        """Reload Brands, Track Systems, and filtered part cards from the engine."""
        i18n = get_i18n()
        prev_brand = self.selected_brand_id
        self.brand_combo.blockSignals(True)
        self.brand_combo.clear()
        self.brand_combo.addItem(
            i18n.tr("track_designer.palette.all_brands", default="All Brands"),
            "",
        )
        for brand in self._engine.get_brands():
            bid = str(brand.get("brand_id", ""))
            bname = str(brand.get("name", bid))
            if bid:
                self.brand_combo.addItem(bname, bid)

        if prev_brand:
            idx = self.brand_combo.findData(prev_brand)
            if idx >= 0:
                self.brand_combo.setCurrentIndex(idx)
        elif self.brand_combo.count() > 1:
            self.brand_combo.setCurrentIndex(1)
        self.brand_combo.blockSignals(False)

        self._populate_systems()
        self._populate_parts()

    def _populate_systems(self) -> None:
        i18n = get_i18n()
        brand_id = self.selected_brand_id
        self.system_combo.blockSignals(True)
        self.system_combo.clear()
        self.system_combo.addItem(
            i18n.tr("track_designer.palette.all_systems", default="All Systems"),
            "",
        )
        for system in self._engine.get_systems(brand_id=brand_id):
            sid = str(system.get("system_id", ""))
            sname = str(system.get("name", sid))
            if sid:
                self.system_combo.addItem(sname, sid)
        if self.system_combo.count() > 1:
            self.system_combo.setCurrentIndex(1)
        self.system_combo.blockSignals(False)

    def _clear_parts_list(self) -> None:
        self._cards.clear()
        self._category_sections.clear()
        self._category_cards.clear()
        self._saved_expanded_state.clear()
        self._search_active = False
        self._no_matches_label = None
        while self._list_layout.count() > 0:
            item = self._list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _populate_parts(self) -> None:
        self._clear_parts_list()
        parts = self._engine.get_parts(
            brand_id=self.selected_brand_id,
            system_id=self.selected_system_id,
        )
        if not parts:
            i18n = get_i18n()
            empty_lbl = QLabel(
                i18n.tr(
                    "track_designer.palette.empty",
                    default="No parts match the selected filter.",
                ),
                self._list_container,
            )
            empty_lbl.setProperty("role", "muted")
            empty_lbl.setWordWrap(True)
            self._list_layout.addWidget(empty_lbl)
            self._list_layout.addStretch(1)
            return

        grouped: dict[str, list[dict[str, Any]]] = {}
        for part in parts:
            cat = str(part.get("category", "Uncategorized")).strip() or "Uncategorized"
            grouped.setdefault(cat, []).append(part)

        for category in sorted(grouped.keys()):
            cat_parts = sorted(
                grouped[category],
                key=lambda p: (
                    str(p.get("name", "")).lower(),
                    str(p.get("part_number", "")).lower(),
                ),
            )
            header_btn = QPushButton(f"▾ {category} ({len(cat_parts)})", self._list_container)
            header_btn.setCheckable(True)
            header_btn.setChecked(True)
            header_btn.setFlat(True)
            header_btn.setCursor(Qt.CursorShape.PointingHandCursor)

            body = QWidget(self._list_container)
            body_layout = QVBoxLayout(body)
            body_layout.setContentsMargins(0, 2, 0, 4)
            body_layout.setSpacing(4)

            cat_cards: list[PartCardWidget] = []
            for part_def in cat_parts:
                card = PartCardWidget(part_def, body)
                card.clicked.connect(self.part_clicked.emit)
                card.hovered.connect(self.part_hovered.emit)
                card.unhovered.connect(lambda _pn: self.part_unhovered.emit())
                body_layout.addWidget(card)
                self._cards.append(card)
                cat_cards.append(card)

            def _toggle_section(
                checked: bool,
                btn: QPushButton = header_btn,
                sec_body: QWidget = body,
                cat_name: str = category,
                sec_cards: list[PartCardWidget] = cat_cards,
            ) -> None:
                sec_body.setVisible(checked)
                arrow = "▾" if checked else "▸"
                count = (
                    sum(1 for c in sec_cards if not c.isHidden())
                    if self._search_active
                    else len(sec_cards)
                )
                btn.setText(f"{arrow} {cat_name} ({count})")

            header_btn.toggled.connect(_toggle_section)
            self._list_layout.addWidget(header_btn)
            self._list_layout.addWidget(body)
            self._category_sections[category] = (header_btn, body)
            self._category_cards[category] = cat_cards

        self._no_matches_label = QLabel("", self._list_container)
        self._no_matches_label.setObjectName("palette_no_matches_label")
        self._no_matches_label.setProperty("role", "muted")
        self._no_matches_label.setWordWrap(True)
        self._no_matches_label.setVisible(False)
        self._list_layout.addWidget(self._no_matches_label)
        self._list_layout.addStretch(1)

        if self.search_input.text().strip():
            self._filter_parts(self.search_input.text())

    def _filter_parts(self, query: str) -> None:
        """Filter displayed part cards and category accordions in real time."""
        stripped = query.strip()
        if not self._category_sections:
            return

        if stripped:
            if not self._search_active:
                self._saved_expanded_state = {
                    cat: btn.isChecked() for cat, (btn, _body) in self._category_sections.items()
                }
                self._search_active = True

            total_visible = 0
            for category, (header_btn, body) in self._category_sections.items():
                cards = self._category_cards.get(category, [])
                visible_in_cat = 0
                for card in cards:
                    matched = card.matches_query(stripped)
                    card.setVisible(matched)
                    if matched:
                        visible_in_cat += 1

                if visible_in_cat > 0:
                    header_btn.setVisible(True)
                    header_btn.blockSignals(True)
                    header_btn.setChecked(True)
                    header_btn.blockSignals(False)
                    body.setVisible(True)
                    header_btn.setText(f"▾ {category} ({visible_in_cat})")
                    total_visible += visible_in_cat
                else:
                    header_btn.setVisible(False)
                    body.setVisible(False)

            if self._no_matches_label is not None:
                if total_visible == 0:
                    self._no_matches_label.setText(f"(No parts matching '{stripped}')")
                    self._no_matches_label.setVisible(True)
                else:
                    self._no_matches_label.setVisible(False)
        else:
            if self._no_matches_label is not None:
                self._no_matches_label.setVisible(False)

            for category, (header_btn, body) in self._category_sections.items():
                cards = self._category_cards.get(category, [])
                for card in cards:
                    card.setVisible(True)
                expanded = self._saved_expanded_state.get(category, True)
                header_btn.setVisible(True)
                header_btn.blockSignals(True)
                header_btn.setChecked(expanded)
                header_btn.blockSignals(False)
                body.setVisible(expanded)
                arrow = "▾" if expanded else "▸"
                header_btn.setText(f"{arrow} {category} ({len(cards)})")

            self._search_active = False
            self._saved_expanded_state.clear()

    def _on_brand_changed(self, _index: int) -> None:
        self._populate_systems()
        self._populate_parts()

    def _on_system_changed(self, _index: int) -> None:
        self._populate_parts()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)

    @override
    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    @override
    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F and bool(
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.focus_search()
            event.accept()
            return
        if event.key() == Qt.Key.Key_F:
            self.flip_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_H:
            self.toggle_head_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
