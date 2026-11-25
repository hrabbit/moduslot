"""Four-Layer Technical Specifications Properties Dock for the Parts Manager module."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.parts_manager.geometry import geometry_from_dict

PASSIVE_LAYER4_TEXT = "Passive component — no active Layer 4 sensors or solenoid switches."


def _make_section_header(title: str, parent: QWidget) -> QLabel:
    label = QLabel(title, parent)
    label.setStyleSheet(
        "color: #38BDF8; font-weight: 700; font-size: 11px; "
        "border-left: 3px solid #38BDF8; padding-left: 6px; margin-top: 8px;"
    )
    return label


def _make_spec_table(headers: list[str], parent: QWidget) -> QTableWidget:
    table = QTableWidget(0, len(headers), parent)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.setStyleSheet(
        "QTableWidget {"
        "  background-color: #111827;"
        "  alternate-background-color: #1F2937;"
        "  color: #F9FAFB;"
        "  gridline-color: #374151;"
        "  border: 1px solid #374151;"
        "  font-size: 11px;"
        "}"
        "QHeaderView::section {"
        "  background-color: #1F2937;"
        "  color: #9CA3AF;"
        "  border: 1px solid #374151;"
        "  padding: 4px;"
        "  font-weight: 600;"
        "}"
    )
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setStretchLastSection(True)
    return table


def _resolve_slot_arc_length(slot: dict[str, Any]) -> float:
    if "arc_length_mm" in slot:
        try:
            return float(slot["arc_length_mm"])
        except (TypeError, ValueError):
            pass
    geom_raw = slot.get("geometry")
    if isinstance(geom_raw, dict):
        try:
            return float(geometry_from_dict(geom_raw).length_mm())
        except (KeyError, TypeError, ValueError):
            return 0.0
    return 0.0


class PartsSpecificationsDock(QDockWidget):
    """Properties dock rendering the canonical Layer 1–4 technical blueprint tables."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Technical Specifications", parent)
        self.setObjectName("PartsSpecificationsDock")
        self._current_part: dict[str, Any] | None = None

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: #0B0F19; }")

        container = QWidget(scroll)
        container.setStyleSheet("background-color: #0B0F19; color: #F9FAFB;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Header Card
        self.header_card = QFrame(container)
        self.header_card.setObjectName("PartHeaderCard")
        self.header_card.setStyleSheet(
            "QFrame#PartHeaderCard {"
            "  background-color: #1F2937;"
            "  border: 1px solid #374151;"
            "  border-radius: 6px;"
            "}"
        )
        header_layout = QVBoxLayout(self.header_card)
        header_layout.setContentsMargins(10, 10, 10, 10)
        header_layout.setSpacing(4)

        title_row = QHBoxLayout()
        self.part_title_label = QLabel("No Part Selected", self.header_card)
        self.part_title_label.setWordWrap(True)
        self.part_title_label.setStyleSheet(
            "color: #F9FAFB; font-weight: 700; font-size: 13px; background: transparent;"
        )
        self.origin_badge = QLabel("—", self.header_card)
        self.origin_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.origin_badge.setStyleSheet(
            "background-color: #374151; color: #F9FAFB; border-radius: 4px; "
            "padding: 2px 6px; font-size: 10px; font-weight: 700;"
        )
        title_row.addWidget(self.part_title_label, 1)
        title_row.addWidget(self.origin_badge)
        header_layout.addLayout(title_row)

        self.qualified_id_label = QLabel("Qualified ID: —", self.header_card)
        self.qualified_id_label.setWordWrap(True)
        self.qualified_id_label.setStyleSheet(
            "color: #9CA3AF; font-size: 11px; background: transparent;"
        )
        header_layout.addWidget(self.qualified_id_label)

        self.metadata_label = QLabel(
            "Brand: — | Scale: — | Category: — | System: —",
            self.header_card,
        )
        self.metadata_label.setWordWrap(True)
        self.metadata_label.setStyleSheet(
            "color: #D1D5DB; font-size: 11px; background: transparent;"
        )
        header_layout.addWidget(self.metadata_label)
        layout.addWidget(self.header_card)

        # Layer 1: Surface & Boundary
        layout.addWidget(_make_section_header("LAYER 1: SURFACE & BOUNDARY", container))
        self.layer1_table = _make_spec_table(["Property", "Value"], container)
        self.layer1_table.setMinimumHeight(190)
        layout.addWidget(self.layer1_table)

        # Layer 2: Connection Ports & Terminals
        self.layer2_header = _make_section_header(
            "LAYER 2: CONNECTION PORTS & TERMINALS",
            container,
        )
        layout.addWidget(self.layer2_header)
        self.layer2_table = _make_spec_table(
            [
                "Port ID",
                "Center (mm)",
                "Outward Normal",
                "Width",
                "Direction",
                "Latch Type",
                "Terminals",
            ],
            container,
        )
        self.layer2_table.setMinimumHeight(110)
        layout.addWidget(self.layer2_table)

        # Layer 3: Procedural Guide Slots
        self.layer3_header = _make_section_header(
            "LAYER 3: PROCEDURAL GUIDE SLOTS",
            container,
        )
        layout.addWidget(self.layer3_header)
        self.layer3_table = _make_spec_table(
            [
                "Slot ID",
                "Curve Type",
                "Connectivity",
                "Arc Length",
                "Channel (W × D)",
                "Rail Inset",
                "Bidirectional",
            ],
            container,
        )
        self.layer3_table.setMinimumHeight(110)
        layout.addWidget(self.layer3_table)

        # Layer 4: Interaction & Logic
        layout.addWidget(_make_section_header("LAYER 4: INTERACTION & LOGIC", container))
        self.layer4_passive_badge = QLabel(PASSIVE_LAYER4_TEXT, container)
        self.layer4_passive_badge.setWordWrap(True)
        self.layer4_passive_badge.setStyleSheet(
            "background-color: #064E3B; color: #A7F3D0; border: 1px solid #10B981; "
            "border-radius: 4px; padding: 6px 8px; font-size: 11px;"
        )
        layout.addWidget(self.layer4_passive_badge)

        self.layer4_table = _make_spec_table(["Element", "ID", "Details"], container)
        self.layer4_table.setMinimumHeight(100)
        self.layer4_table.hide()
        layout.addWidget(self.layer4_table)

        layout.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)

    @property
    def current_part(self) -> dict[str, Any] | None:
        """Return the currently displayed part dictionary, if any."""
        return self._current_part

    def clear(self) -> None:
        """Reset all specification cards and tables to the empty state."""
        self._current_part = None
        self.part_title_label.setText("No Part Selected")
        self.origin_badge.setText("—")
        self.origin_badge.setStyleSheet(
            "background-color: #374151; color: #F9FAFB; border-radius: 4px; "
            "padding: 2px 6px; font-size: 10px; font-weight: 700;"
        )
        self.qualified_id_label.setText("Qualified ID: —")
        self.metadata_label.setText("Brand: — | Scale: — | Category: — | System: —")
        self.layer1_table.setRowCount(0)
        self.layer2_table.setRowCount(0)
        self.layer3_table.setRowCount(0)
        self.layer4_table.setRowCount(0)
        self.layer4_table.hide()
        self.layer4_passive_badge.show()

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Populate Header Card and Layers 1–4 tables from ``part``."""
        if part is None:
            self.clear()
            return

        self._current_part = part
        self._populate_header(part)
        self._populate_layer1(part)
        self._populate_layer2(part)
        self._populate_layer3(part)
        self._populate_layer4(part)

    def _populate_header(self, part: dict[str, Any]) -> None:
        brand = str(part.get("brand", "Unknown"))
        part_num = str(part.get("part_number", part.get("id", "")))
        name = str(part.get("name", part_num))
        scale = str(part.get("scale", "—"))
        category = str(part.get("category", "—"))
        system = str(part.get("system_type", "Analogue"))
        qualified_id = str(part.get("qualified_id", part.get("id", "—")))
        origin = str(part.get("origin", "bundled")).lower()

        self.part_title_label.setText(f"{brand} {part_num} — {name}")
        self.qualified_id_label.setText(f"Qualified ID: {qualified_id}")
        self.metadata_label.setText(
            f"Part #: {part_num} | Brand: {brand} | Scale: {scale} | "
            f"Category: {category} | System: {system}"
        )

        if origin == "user":
            self.origin_badge.setText("User")
            self.origin_badge.setStyleSheet(
                "background-color: #059669; color: #ECFDF5; border-radius: 4px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )
        else:
            self.origin_badge.setText("Bundled")
            self.origin_badge.setStyleSheet(
                "background-color: #0284C7; color: #F0F9FF; border-radius: 4px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )

    def _populate_layer1(self, part: dict[str, Any]) -> None:
        surface = part.get("surface", {})
        if not isinstance(surface, dict):
            surface = {}
        finish = surface.get("finish", {})
        if not isinstance(finish, dict):
            finish = {}

        width_mm = float(surface.get("width_mm", surface.get("track_width_mm", 0.0)))
        length_mm = float(surface.get("length_mm", 0.0))
        thickness_mm = float(surface.get("thickness_mm", 8.0))
        sweep_angle = surface.get("sweep_angle_deg")
        sweep_str = f"{float(sweep_angle):.1f}°" if sweep_angle is not None else "—"
        poly = surface.get("boundary_polygon", [])
        vertex_count = len(poly) if isinstance(poly, list) else 0
        material = str(finish.get("material", "ABS-Polymer"))
        texture = str(finish.get("texture", "textured_asphalt"))
        grip = float(finish.get("grip_coefficient", 0.85))

        rows = [
            ("Nominal Width", f"{width_mm:.1f} mm"),
            ("Nominal Length", f"{length_mm:.1f} mm"),
            ("Thickness", f"{thickness_mm:.1f} mm"),
            ("Sweep Angle", sweep_str),
            ("Boundary Vertices", str(vertex_count)),
            ("Material / Texture", f"{material} / {texture}"),
            ("Friction (μ)", f"{grip:.2f}"),
        ]

        self.layer1_table.setRowCount(len(rows))
        for row_idx, (prop_name, prop_val) in enumerate(rows):
            self.layer1_table.setItem(row_idx, 0, QTableWidgetItem(prop_name))
            self.layer1_table.setItem(row_idx, 1, QTableWidgetItem(prop_val))

    def _populate_layer2(self, part: dict[str, Any]) -> None:
        ports = part.get("ports", [])
        if not isinstance(ports, list):
            ports = []

        self.layer2_header.setText(f"LAYER 2: CONNECTION PORTS & TERMINALS ({len(ports)} PORTS)")
        self.layer2_table.setRowCount(len(ports))
        for row_idx, port in enumerate(ports):
            if not isinstance(port, dict):
                continue
            port_id = str(port.get("port_id", ""))
            pos = port.get("position", {})
            px = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
            py = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0

            nrm = port.get("normal", {})
            nx = float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0
            ny = float(nrm.get("dy", 0.0)) if isinstance(nrm, dict) else 0.0

            width_mm = float(port.get("width_mm", 0.0))
            direction = str(port.get("direction", "both"))
            latch_type = str(port.get("latch_type", "both"))

            terms_parts: list[str] = []
            for term in port.get("terminals", []):
                if not isinstance(term, dict):
                    continue
                tid = str(term.get("terminal_id", ""))
                tpos = term.get("position", {})
                tx = float(tpos.get("x", 0.0)) if isinstance(tpos, dict) else 0.0
                ty = float(tpos.get("y", 0.0)) if isinstance(tpos, dict) else 0.0
                polarity = str(term.get("polarity", "standard"))
                terms_parts.append(f"{tid} ({tx:.1f}, {ty:.1f}) [{polarity}]")

            values = [
                port_id,
                f"({px:.2f}, {py:.2f})",
                f"({nx:.3f}, {ny:.3f})",
                f"{width_mm:.1f} mm",
                direction,
                latch_type,
                ", ".join(terms_parts),
            ]
            for col_idx, text in enumerate(values):
                self.layer2_table.setItem(row_idx, col_idx, QTableWidgetItem(text))

    def _populate_layer3(self, part: dict[str, Any]) -> None:
        slots = part.get("slots", [])
        if not isinstance(slots, list):
            slots = []

        self.layer3_header.setText(f"LAYER 3: PROCEDURAL GUIDE SLOTS ({len(slots)} SLOTS)")
        self.layer3_table.setRowCount(len(slots))
        for row_idx, slot in enumerate(slots):
            if not isinstance(slot, dict):
                continue
            slot_id = str(slot.get("slot_id", ""))
            geom = slot.get("geometry", {})
            curve_type = str(geom.get("type", "unknown")) if isinstance(geom, dict) else "unknown"
            start_tid = str(slot.get("start_terminal_id", ""))
            end_tid = str(slot.get("end_terminal_id", ""))
            arc_len = _resolve_slot_arc_length(slot)

            profile = slot.get("profile", {})
            if not isinstance(profile, dict):
                profile = {}
            sw = float(profile.get("slot_width_mm", 3.2))
            sd = float(profile.get("slot_depth_mm", 7.0))
            inset = float(profile.get("rail_inset_mm", 6.0))
            bidir = "Yes" if bool(slot.get("bidirectional", True)) else "No"

            values = [
                slot_id,
                curve_type,
                f"{start_tid} → {end_tid}",
                f"{arc_len:.2f} mm",
                f"{sw:.1f} × {sd:.1f} mm",
                f"{inset:.1f} mm",
                bidir,
            ]
            for col_idx, text in enumerate(values):
                self.layer3_table.setItem(row_idx, col_idx, QTableWidgetItem(text))

    def _populate_layer4(self, part: dict[str, Any]) -> None:
        interaction = part.get("interaction", {})
        if not isinstance(interaction, dict):
            interaction = {}

        sensors = interaction.get("sensors", [])
        switches = interaction.get("switches", [])
        if not isinstance(sensors, list):
            sensors = []
        if not isinstance(switches, list):
            switches = []

        if not sensors and not switches:
            self.layer4_passive_badge.show()
            self.layer4_table.setRowCount(0)
            self.layer4_table.hide()
            return

        self.layer4_passive_badge.hide()
        self.layer4_table.show()

        entries: list[tuple[str, str, str]] = []
        for sensor in sensors:
            if not isinstance(sensor, dict):
                continue
            sid = str(sensor.get("sensor_id", ""))
            stype = str(sensor.get("sensor_type", "ir_optical"))
            slot_id = str(sensor.get("monitored_slot_id", ""))
            pos = sensor.get("position", {})
            px = float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0
            py = float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0
            entries.append(("Sensor", sid, f"{stype} on {slot_id} @ ({px:.1f}, {py:.1f})"))

        for switch in switches:
            if not isinstance(switch, dict):
                continue
            sw_id = str(switch.get("switch_id", ""))
            actuation = str(switch.get("actuation_type", "solenoid"))
            default_slot = str(switch.get("default_slot_id", ""))
            branches = switch.get("branches", [])
            branch_names = [
                f"{br.get('state_name', '?')}={br.get('active_slot_id', '?')}"
                for br in branches
                if isinstance(br, dict)
            ]
            entries.append(
                (
                    "Switch",
                    sw_id,
                    f"{actuation}; default={default_slot}; branches: {', '.join(branch_names)}",
                )
            )

        self.layer4_table.setRowCount(len(entries))
        for row_idx, (elem_type, elem_id, details) in enumerate(entries):
            self.layer4_table.setItem(row_idx, 0, QTableWidgetItem(elem_type))
            self.layer4_table.setItem(row_idx, 1, QTableWidgetItem(elem_id))
            self.layer4_table.setItem(row_idx, 2, QTableWidgetItem(details))
