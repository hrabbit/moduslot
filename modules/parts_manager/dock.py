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
PASSIVE_ELECTRICAL_BADGE = "Passive Component"


class PartsSpecificationsDock(QWidget):
    """Navigation & Summary Inspector dock for the Parts Manager module.

    Displays the selected part metadata card (including v2.4 System Standard and
    inherited electrical baseline), a Layer 4 Electrical / Powerbase summary card,
    and Anchor Navigation buttons that scroll the central blueprint canvas.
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

        # Header / Part Info Card (no origin badge)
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

        self.system_standard_label = QLabel("System: —", self.header_card)
        self.system_standard_label.setObjectName("SystemStandardLabel")
        self.system_standard_label.setWordWrap(True)
        header_layout.addWidget(self.system_standard_label)

        self.electrical_baseline_label = QLabel("Electrical Baseline: —", self.header_card)
        self.electrical_baseline_label.setObjectName("ElectricalBaselineLabel")
        self.electrical_baseline_label.setWordWrap(True)
        self.electrical_baseline_label.setProperty("role", "secondary")
        header_layout.addWidget(self.electrical_baseline_label)

        layout.addWidget(self.header_card)

        # Layer 4 Electrical / Powerbase Card
        self.electrical_card = QFrame(container)
        self.electrical_card.setObjectName("Layer4ElectricalCard")
        elec_layout = QVBoxLayout(self.electrical_card)
        elec_layout.setContentsMargins(12, 10, 12, 10)
        elec_layout.setSpacing(4)

        self.electrical_card_header = QLabel("LAYER 4: ELECTRICAL", self.electrical_card)
        elec_hdr_font = QFont()
        elec_hdr_font.setPointSize(8)
        elec_hdr_font.setBold(True)
        self.electrical_card_header.setFont(elec_hdr_font)
        elec_layout.addWidget(self.electrical_card_header)

        self.electrical_badge_label = QLabel(PASSIVE_ELECTRICAL_BADGE, self.electrical_card)
        self.electrical_badge_label.setObjectName("Layer4ElectricalBadge")
        self.electrical_badge_label.setWordWrap(True)
        elec_layout.addWidget(self.electrical_badge_label)

        self.electrical_details_label = QLabel("", self.electrical_card)
        self.electrical_details_label.setObjectName("Layer4ElectricalDetails")
        self.electrical_details_label.setWordWrap(True)
        self.electrical_details_label.hide()
        elec_layout.addWidget(self.electrical_details_label)

        layout.addWidget(self.electrical_card)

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

        if shiboken6.isValid(self.electrical_card):
            self.electrical_card.setStyleSheet(
                f"QFrame#Layer4ElectricalCard {{ "
                f"background-color: {bg_card}; "
                f"border: 1px solid {border_subtle}; "
                f"border-radius: 6px; "
                f"}}"
            )
        if shiboken6.isValid(self.electrical_card_header):
            self.electrical_card_header.setStyleSheet(
                f"color: {text_secondary}; letter-spacing: 0.6px; background: transparent;"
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
        """Reset the part metadata card and electrical card to the empty state."""
        self._current_part = None
        self.part_title_label.setText("No Part Selected")
        self.qualified_id_label.setText("Qualified ID: —")
        self.metadata_label.setText("Part #: — | Brand: — | Scales: — | Category: — | System: —")
        self.system_standard_label.setText("System: —")
        self.electrical_baseline_label.setText("Electrical Baseline: —")
        self.electrical_badge_label.setText(PASSIVE_ELECTRICAL_BADGE)
        self.electrical_details_label.setText("")
        self.electrical_details_label.hide()

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Populate the part metadata card and Layer 4 electrical card from ``part``."""
        if part is None:
            self.clear()
            return

        self._current_part = part
        self._populate_header(part)
        self._populate_electrical_card(part)

    def _populate_header(self, part: dict[str, Any]) -> None:
        resolved_brand = part.get("resolved_brand")
        if isinstance(resolved_brand, dict) and resolved_brand.get("name"):
            brand = str(resolved_brand["name"])
        else:
            brand = str(part.get("brand", "Unknown"))
        part_num = str(part.get("part_number") or part.get("set_number") or part.get("id", ""))
        name = str(part.get("name", part_num))
        scales = format_scales(part)
        entity_type = str(part.get("entity_type", "")).strip().lower()
        default_cat = "Boxed Set" if entity_type in {"set", "track_set"} else "—"
        category = str(part.get("category") or default_cat)
        system = format_system_types(part)
        qualified_id = str(part.get("qualified_id", part.get("id", "—")))

        self.part_title_label.setText(f"{brand} {part_num} — {name}")
        self.qualified_id_label.setText(f"Qualified ID: {qualified_id}")
        self.metadata_label.setText(
            f"Part #: {part_num} | Brand: {brand} | Scales: {scales} | "
            f"Category: {category} | System: {system}"
        )

        resolved_sys = part.get("resolved_system")
        sys_id = part.get("system_id")
        if isinstance(resolved_sys, dict) and resolved_sys.get("name"):
            sys_label = str(resolved_sys["name"])
        elif sys_id:
            sys_label = str(sys_id)
        else:
            sys_label = "—"
        self.system_standard_label.setText(f"System: {sys_label}")

        baseline = part.get("electrical_baseline")
        if isinstance(baseline, dict) and baseline:
            r_rail = baseline.get("linear_rail_resistance_ohms_per_m")
            r_joint = baseline.get("joint_contact_resistance_ohms")
            max_a = baseline.get("max_recommended_current_a")
            parts_str: list[str] = []
            if r_rail is not None:
                parts_str.append(f"R_rail: {float(r_rail):.3g} Ω/m")
            if r_joint is not None:
                parts_str.append(f"R_joint: {float(r_joint):.3g} Ω")
            if max_a is not None:
                parts_str.append(f"I_max: {float(max_a):.2g} A")
            summary = " | ".join(parts_str) if parts_str else "—"
            self.electrical_baseline_label.setText(f"Electrical Baseline (Inherited): {summary}")
        else:
            self.electrical_baseline_label.setText("Electrical Baseline: —")

    def _populate_electrical_card(self, part: dict[str, Any]) -> None:
        electrical = part.get("electrical")
        if isinstance(electrical, dict) and electrical.get("is_power_feed"):
            feed_type = str(electrical.get("feed_type") or "unknown")
            voltage = electrical.get("supply_voltage_v")
            current = electrical.get("max_current_a")
            telemetry = electrical.get("telemetry_support")

            self.electrical_badge_label.setText(f"Powerbase Feed ({feed_type})")
            details: list[str] = []
            if voltage is not None:
                details.append(f"Supply Voltage: {float(voltage):.1f} V")
            if current is not None:
                details.append(f"Max Current: {float(current):.1f} A")
            if isinstance(telemetry, list) and telemetry:
                details.append(f"Telemetry: {', '.join(str(t) for t in telemetry)}")
            self.electrical_details_label.setText("\n".join(details))
            self.electrical_details_label.setVisible(bool(details))
        else:
            self.electrical_badge_label.setText(PASSIVE_ELECTRICAL_BADGE)
            self.electrical_details_label.setText("")
            self.electrical_details_label.hide()
