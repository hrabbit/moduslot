"""Interactive 2D canvas item for logical I/O markers anchored to track pieces."""

from __future__ import annotations

from typing import Any, override

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from modules.track_designer.models import IoNode, PlacedPiece

_ROLE_BADGES: dict[str, str] = {
    "lap_gate": "LAP",
    "sector_gate": "SEC",
    "pit_entry": "PIN",
    "pit_exit": "POX",
    "speed_trap": "SPD",
    "start_lights": "LGT",
    "flag_indicator": "FLG",
    "power_relay": "PWR",
}


def get_available_slots(part_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return Layer 3 slot descriptors (``slot_id``, ``label``, ``length_mm``, ``x_offset_mm``).

    Reads actual Layer 3 ``slots`` from ``part_data`` so 1-lane, 2-lane, 4-lane, and
    crossover pieces expose their exact slot geometry without hardcoded lane counts.
    """
    surface_len = 350.0
    if isinstance(part_data, dict):
        surf = part_data.get("surface", {})
        if isinstance(surf, dict) and surf.get("length_mm"):
            surface_len = float(surf["length_mm"])
        geom = part_data.get("geometry", {})
        if isinstance(geom, dict) and geom.get("length_mm"):
            surface_len = float(geom["length_mm"])

    if not isinstance(part_data, dict):
        return [{"slot_id": "L0", "label": "Slot 1", "length_mm": surface_len, "x_offset_mm": 0.0}]

    # Map terminal_id -> local x coordinate for lateral slot positioning
    term_x_map: dict[str, float] = {}
    raw_ports = part_data.get("ports", [])
    if isinstance(raw_ports, list):
        for port in raw_ports:
            if not isinstance(port, dict):
                continue
            raw_terms = port.get("terminals", [])
            if isinstance(raw_terms, list):
                for term in raw_terms:
                    if not isinstance(term, dict):
                        continue
                    tid = str(term.get("terminal_id", "")).strip()
                    pos = term.get("position", {})
                    if tid and isinstance(pos, dict) and "x" in pos:
                        term_x_map[tid] = float(pos["x"])

    raw_slots = part_data.get("slots", [])
    slots_out: list[dict[str, Any]] = []
    if isinstance(raw_slots, list) and raw_slots:
        for idx, slot in enumerate(raw_slots):
            if not isinstance(slot, dict):
                continue
            slot_id = str(slot.get("slot_id") or f"L{idx}").strip()
            label = str(slot.get("name") or slot.get("label") or f"Slot {idx + 1}").strip()
            length_mm = float(
                slot.get("arc_length_mm") or slot.get("length_mm") or surface_len or 350.0
            )
            start_tid = str(slot.get("start_terminal_id", "")).strip()
            x_offset = term_x_map.get(start_tid, 0.0)
            slots_out.append(
                {
                    "slot_id": slot_id,
                    "label": label,
                    "length_mm": max(1.0, length_mm),
                    "x_offset_mm": x_offset,
                }
            )
    if slots_out:
        return slots_out

    return [{"slot_id": "L0", "label": "Slot 1", "length_mm": surface_len, "x_offset_mm": 0.0}]


def _normalize_slot_id(slot_id: str, slots: list[dict[str, Any]]) -> dict[str, Any] | None:
    cleaned = str(slot_id).strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    for s in slots:
        if s["slot_id"].lower() == cleaned.lower():
            return s
    # Backward compatibility for numeric string indices ("0" -> index 0, "1" -> index 1)
    if cleaned.isdigit():
        idx = int(cleaned)
        if 0 <= idx < len(slots):
            return slots[idx]
    if cleaned.upper().startswith("L") and cleaned[1:].isdigit():
        idx = int(cleaned[1:])
        if 0 <= idx < len(slots):
            return slots[idx]
    return None


def format_slot_label(slot_id: str, part_data: dict[str, Any] | None = None) -> str:
    """Return a human-readable slot label (``'All'`` or ``'Slot N'``) for ``slot_id``."""
    cleaned = str(slot_id).strip()
    if not cleaned or cleaned.lower() == "all":
        return "All"
    slots = get_available_slots(part_data)
    match = _normalize_slot_id(cleaned, slots)
    if match is not None:
        return str(match["label"])
    return cleaned


def compute_io_marker_world_pose(
    node: IoNode,
    piece: PlacedPiece,
    part_data: dict[str, Any] | None = None,
    *,
    stagger_index: int = 0,
) -> tuple[float, float, float]:
    """Compute ``(wx, wy, rotation_deg)`` for ``node`` relative to its parent ``piece``."""
    slots = get_available_slots(part_data)
    matched_slot = _normalize_slot_id(node.lane, slots)

    lane_offset_x = 0.0
    if matched_slot is not None:
        lane_offset_x = float(matched_slot["x_offset_mm"])
        if lane_offset_x == 0.0 and len(slots) == 2 and node.lane in {"L0", "L1"}:
            lane_offset_x = -39.0 if node.lane == "L0" else 39.0
    elif node.lane == "L0":
        lane_offset_x = -39.0
    elif node.lane == "L1":
        lane_offset_x = 39.0

    # Legacy width fallback when explicit terminal x-offsets are absent
    if part_data is not None and lane_offset_x in {-39.0, 39.0} and node.lane in {"L0", "L1"}:
        geom = part_data.get("geometry", {})
        if isinstance(geom, dict):
            width = float(geom.get("width_mm", 0.0) or 0.0)
            if width > 0.0:
                quarter = width * 0.25
                lane_offset_x = -quarter if node.lane == "L0" else quarter

    # Deterministic perpendicular stagger when multiple markers share the same piece/offset
    if stagger_index > 0:
        sign = 1.0 if (stagger_index % 2 == 1) else -1.0
        step = ((stagger_index + 1) // 2) * 26.0
        lane_offset_x += sign * step

    max_len = (
        float(matched_slot["length_mm"])
        if matched_slot is not None
        else max(float(s["length_mm"]) for s in slots)
    )
    clamped_offset = max(0.0, min(max_len, float(node.offset_mm)))
    wx, wy = piece.world_point(lane_offset_x, clamped_offset)
    return (wx, wy, piece.rotation_deg)


class IoMarkerItem(QGraphicsItem):
    """Canvas overlay badge representing a bound or virtual track I/O marker."""

    RADIUS_MM = 22.0
    PULSE_RADIUS_MM = 36.0

    def __init__(self, node: IoNode, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.node_id = node.node_id
        self._node = node
        self._pulsing = False
        self._pulse_timer = QTimer()
        self._pulse_timer.setSingleShot(True)
        self._pulse_timer.timeout.connect(self._end_pulse)

        self.setZValue(900.0)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setToolTip(f"{node.label} ({node.role})")

    @property
    def is_pulsing(self) -> bool:
        """Return True while the live sensor pulse highlight ring is active."""
        return self._pulsing

    def update_node(
        self,
        node: IoNode,
        piece: PlacedPiece,
        part_data: dict[str, Any] | None = None,
        *,
        stagger_index: int = 0,
    ) -> None:
        """Synchronize marker metadata and world transform from ``node`` and ``piece``."""
        self._node = node
        self.node_id = node.node_id
        wx, wy, rot = compute_io_marker_world_pose(
            node,
            piece,
            part_data,
            stagger_index=stagger_index,
        )
        self.setPos(QPointF(wx, wy))
        self.setRotation(rot)
        endpoint_desc = node.bound_endpoint or "Unbound / Virtual"
        self.setToolTip(f"{node.label} [{node.role}] -> {endpoint_desc}")
        self.update()

    def trigger_pulse(self, duration_ms: int = 600) -> None:
        """Flash a bright highlight ring around this marker for ``duration_ms``."""
        self._pulsing = True
        self.update()
        self._pulse_timer.start(max(50, int(duration_ms)))

    def _end_pulse(self) -> None:
        self._pulsing = False
        self.update()

    @override
    def boundingRect(self) -> QRectF:
        pad = self.PULSE_RADIUS_MM + 4.0
        return QRectF(-pad, -pad, pad * 2.0, pad * 2.0)

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_output = self._node.direction == "output"
        fill_color = QColor("#F59E0B") if is_output else QColor("#0284C7")
        ring_color = QColor("#FDE047") if is_output else QColor("#38BDF8")

        if self._pulsing:
            pulse_pen = QPen(QColor("#22C55E"), 4.0)
            painter.setPen(pulse_pen)
            painter.setBrush(QColor(34, 197, 94, 70))
            painter.drawEllipse(QPointF(0.0, 0.0), self.PULSE_RADIUS_MM, self.PULSE_RADIUS_MM)

        border_pen = QPen(ring_color if self.isSelected() else QColor("#0B0F19"), 3.0)
        painter.setPen(border_pen)
        painter.setBrush(QBrush(fill_color))
        painter.drawEllipse(QPointF(0.0, 0.0), self.RADIUS_MM, self.RADIUS_MM)

        painter.setPen(QColor("#FFFFFF"))
        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        painter.setFont(font)
        badge = _ROLE_BADGES.get(self._node.role, "IO")
        painter.drawText(
            QRectF(-self.RADIUS_MM, -self.RADIUS_MM, self.RADIUS_MM * 2.0, self.RADIUS_MM * 2.0),
            Qt.AlignmentFlag.AlignCenter,
            badge,
        )
        painter.restore()
