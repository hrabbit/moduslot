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


def compute_io_marker_world_pose(
    node: IoNode,
    piece: PlacedPiece,
    part_data: dict[str, Any] | None = None,
) -> tuple[float, float, float]:
    """Compute ``(wx, wy, rotation_deg)`` for ``node`` relative to its parent ``piece``."""
    lane_offset_x = 0.0
    if node.lane == "L0":
        lane_offset_x = -39.0
    elif node.lane == "L1":
        lane_offset_x = 39.0

    # If part_data specifies explicit lane pitch, derive lateral offset cleanly
    if part_data is not None and node.lane in {"L0", "L1"}:
        geom = part_data.get("geometry", {})
        if isinstance(geom, dict):
            width = float(geom.get("width_mm", 0.0) or 0.0)
            if width > 0.0:
                quarter = width * 0.25
                lane_offset_x = -quarter if node.lane == "L0" else quarter

    wx, wy = piece.world_point(lane_offset_x, float(node.offset_mm))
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
    ) -> None:
        """Synchronize marker metadata and world transform from ``node`` and ``piece``."""
        self._node = node
        self.node_id = node.node_id
        wx, wy, rot = compute_io_marker_world_pose(node, piece, part_data)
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
