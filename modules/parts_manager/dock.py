"""Navigation & Summary Properties Dock for the Parts Manager module."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import QSize, Qt, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.parts_manager.validator import format_scales, format_system_types
from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.ui.icons import IconManager, get_icon_manager

NAV_ICON_SIZE = QSize(16, 16)


class PartsSpecificationsDock(QWidget):
    """Navigation & Summary Inspector dock for the Parts Manager module.

    Displays the selected part metadata card and provides quick Anchor Navigation
    buttons that scroll the central blueprint canvas to the schematics or any of
    the Four-Layer Technical Specification sections.
    """

    jump_to_schematics_requested = Signal()
    jump_to_layer_requested = Signal(int)

    def __init__(
        self,
        parent: QWidget | None = None,
        theme_manager: ThemeManager | None = None,
        icon_manager: IconManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PartsSpecificationsDock")
        self._current_part: dict[str, Any] | None = None
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._tokens: dict[str, str] = self._theme_manager.get_tokens()

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget(scroll)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Header / Part Info Card (no "Bundled" badge)
        self.header_card = QFrame(container)
        self.header_card.setObjectName("PartHeaderCard")
        header_layout = QVBoxLayout(self.header_card)
        header_layout.setContentsMargins(12, 12, 12, 12)
        header_layout.setSpacing(6)

        self.part_title_label = QLabel("No Part Selected", self.header_card)
        self.part_title_label.setWordWrap(True)
        title_font = QFont()
        title_font.setPointSize(10)
        title_font.setBold(True)
        self.part_title_label.setFont(title_font)
        header_layout.addWidget(self.part_title_label)

        self.qualified_id_label = QLabel("Qualified ID: —", self.header_card)
        self.qualified_id_label.setWordWrap(True)
        self.qualified_id_label.setProperty("role", "secondary")
        header_layout.addWidget(self.qualified_id_label)

        self.metadata_label = QLabel(
            "Part #: — | Brand: — | Scales: — | Category: — | System: —",
            self.header_card,
        )
        self.metadata_label.setWordWrap(True)
        header_layout.addWidget(self.metadata_label)
        layout.addWidget(self.header_card)

        # Subtle hairline divider
        self._divider = QFrame(container)
        self._divider.setFrameShape(QFrame.Shape.HLine)
        self._divider.setFrameShadow(QFrame.Shadow.Plain)
        self._divider.setFixedHeight(1)
        layout.addWidget(self._divider)

        # Anchor Navigation Section
        self.nav_section = QFrame(container)
        self.nav_section.setObjectName("AnchorNavigationSection")
        nav_layout = QVBoxLayout(self.nav_section)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(6)

        self.nav_header = QLabel("JUMP TO SECTION", self.nav_section)
        nav_header_font = QFont()
        nav_header_font.setPointSize(8)
        nav_header_font.setBold(True)
        self.nav_header.setFont(nav_header_font)
        nav_layout.addWidget(self.nav_header)

        self.btn_nav_schematics = self._make_nav_button(
            "Schematics && Viewports",
            "AnchorNavSchematics",
            self.nav_section,
        )
        self.btn_nav_schematics.clicked.connect(self.jump_to_schematics_requested.emit)

        self.btn_nav_layer1 = self._make_nav_button(
            "Layer 1: Surface && Boundary",
            "AnchorNavLayer1",
            self.nav_section,
        )
        self.btn_nav_layer1.clicked.connect(lambda: self.jump_to_layer_requested.emit(1))

        self.btn_nav_layer2 = self._make_nav_button(
            "Layer 2: Connection Ports",
            "AnchorNavLayer2",
            self.nav_section,
        )
        self.btn_nav_layer2.clicked.connect(lambda: self.jump_to_layer_requested.emit(2))

        self.btn_nav_layer3 = self._make_nav_button(
            "Layer 3: Procedural Guide Slots",
            "AnchorNavLayer3",
            self.nav_section,
        )
        self.btn_nav_layer3.clicked.connect(lambda: self.jump_to_layer_requested.emit(3))

        self.btn_nav_layer4 = self._make_nav_button(
            "Layer 4: Interaction && Logic",
            "AnchorNavLayer4",
            self.nav_section,
        )
        self.btn_nav_layer4.clicked.connect(lambda: self.jump_to_layer_requested.emit(4))

        self._nav_buttons: list[tuple[QPushButton, str]] = [
            (self.btn_nav_schematics, "view_split"),
            (self.btn_nav_layer1, "parts_manager"),
            (self.btn_nav_layer2, "tool_snap"),
            (self.btn_nav_layer3, "track_designer"),
            (self.btn_nav_layer4, "calibrate_sensors"),
        ]

        for btn, _ in self._nav_buttons:
            nav_layout.addWidget(btn)

        layout.addWidget(self.nav_section)
        layout.addStretch(1)

        scroll.setWidget(container)
        outer_layout.addWidget(scroll)

        self._refresh_nav_icons()
        self.apply_theme_tokens(self._tokens)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self._icon_manager.icons_updated.connect(self._refresh_nav_icons)

    @staticmethod
    def _make_nav_button(label: str, object_name: str, parent: QWidget) -> QPushButton:
        btn = QPushButton(label, parent)
        btn.setObjectName(object_name)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIconSize(NAV_ICON_SIZE)
        btn.setMinimumHeight(34)
        return btn

    @property
    def current_part(self) -> dict[str, Any] | None:
        """Return the currently displayed part dictionary, if any."""
        return self._current_part

    @property
    def nav_buttons(self) -> list[QPushButton]:
        """Return all anchor navigation buttons in display order."""
        return [btn for btn, _ in self._nav_buttons]

    @Slot(str, str)
    def _on_theme_changed(self, _style: str, color_mode: str) -> None:
        if not shiboken6.isValid(self):
            return
        self.apply_theme_tokens(self._theme_manager.get_tokens(color_mode))

    @Slot()
    def _refresh_nav_icons(self) -> None:
        """Re-tint anchor navigation button icons from ``IconManager``."""
        if not shiboken6.isValid(self):
            return
        for btn, icon_name in self._nav_buttons:
            if shiboken6.isValid(btn):
                btn.setIcon(
                    self._icon_manager.get_icon(
                        icon_name,
                        color_token="text-primary",
                        size=NAV_ICON_SIZE,
                    )
                )

    def apply_theme_tokens(self, tokens: dict[str, str]) -> None:
        """Apply active ``ThemeManager`` design tokens to dock cards and nav buttons."""
        self._tokens = dict(tokens)
        border_subtle = self._tokens["border_subtle"]
        border_focused = self._tokens["border_focused"]
        bg_card = self._tokens["bg_card"]
        bg_surface = self._tokens["bg_surface"]
        text_primary = self._tokens["text_primary"]
        text_secondary = self._tokens["text_secondary"]
        accent_electric = self._tokens["accent_electric"]

        if shiboken6.isValid(self._divider):
            self._divider.setStyleSheet(f"background-color: {border_subtle}; border: none;")

        if shiboken6.isValid(self.nav_header):
            self.nav_header.setStyleSheet(
                f"color: {text_secondary}; letter-spacing: 0.6px; "
                "padding: 2px 2px; background: transparent;"
            )

        btn_qss = (
            f"QPushButton {{ "
            f"background-color: {bg_card}; "
            f"color: {text_primary}; "
            f"border: 1px solid {border_subtle}; "
            f"border-radius: 6px; "
            f"padding: 7px 10px; "
            f"text-align: left; "
            f"font-weight: 500; "
            f"}} "
            f"QPushButton:hover {{ "
            f"background-color: {bg_surface}; "
            f"border: 1px solid {border_focused}; "
            f"color: {accent_electric}; "
            f"}} "
            f"QPushButton:pressed {{ "
            f"background-color: {bg_card}; "
            f"border: 1px solid {accent_electric}; "
            f"}}"
        )
        for btn, _ in self._nav_buttons:
            if shiboken6.isValid(btn):
                btn.setStyleSheet(btn_qss)

    def clear(self) -> None:
        """Reset the part metadata card to the empty state."""
        self._current_part = None
        self.part_title_label.setText("No Part Selected")
        self.qualified_id_label.setText("Qualified ID: —")
        self.metadata_label.setText("Part #: — | Brand: — | Scales: — | Category: — | System: —")

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Populate the part metadata card from ``part``."""
        if part is None:
            self.clear()
            return

        self._current_part = part
        self._populate_header(part)

    def _populate_header(self, part: dict[str, Any]) -> None:
        brand = str(part.get("brand", "Unknown"))
        part_num = str(part.get("part_number", part.get("id", "")))
        name = str(part.get("name", part_num))
        scales = format_scales(part)
        category = str(part.get("category", "—"))
        system = format_system_types(part)
        qualified_id = str(part.get("qualified_id", part.get("id", "—")))

        self.part_title_label.setText(f"{brand} {part_num} — {name}")
        self.qualified_id_label.setText(f"Qualified ID: {qualified_id}")
        self.metadata_label.setText(
            f"Part #: {part_num} | Brand: {brand} | Scales: {scales} | "
            f"Category: {category} | System: {system}"
        )
