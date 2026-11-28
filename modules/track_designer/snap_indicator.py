"""Layer 2 discrete terminal snap indicator graphics item for TrackCanvas."""

from __future__ import annotations

from typing import override

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

_EMERALD_RING = "#10B981"
_EMERALD_PULSE = "#34D399"


class SnapIndicatorItem(QGraphicsItem):
    """High-contrast emerald snap ring rendered strictly at a Layer 2 ``SlotTerminal`` pin.

    Positioned directly at the mating terminal's world coordinates in scene space so
    ``item.pos()`` and ``item.scenePos()`` always equal ``SlotTerminal.position`` in
    world coordinates — never a port origin or Layer 1 roadbed midpoint.
    """

    def __init__(
        self,
        world_x: float,
        world_y: float,
        *,
        terminal_id: str = "",
        port_id: str = "",
        instance_id: str = "",
        ring_radius_mm: float = 11.0,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self._terminal_id = terminal_id
        self._port_id = port_id
        self._instance_id = instance_id
        self._ring_radius_mm = float(ring_radius_mm)
        self.setPos(float(world_x), float(world_y))
        self.setZValue(10000.0)

    @property
    def terminal_id(self) -> str:
        """Return the mated ``SlotTerminal`` identifier, if set."""
        return self._terminal_id

    @property
    def port_id(self) -> str:
        """Return the owning ``ConnectionPort`` identifier, if set."""
        return self._port_id

    @property
    def instance_id(self) -> str:
        """Return the owning placed piece ``instance_id``, if set."""
        return self._instance_id

    @override
    def boundingRect(self) -> QRectF:
        pad = max(24.0, self._ring_radius_mm * 2.5)
        return QRectF(-pad, -pad, pad * 2.0, pad * 2.0)

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        scale = max(abs(painter.worldTransform().m11()), 1e-4)
        ring_r = max(self._ring_radius_mm, 12.0 / scale)
        dot_r = ring_r * 0.36

        ring_color = QColor(_EMERALD_RING)
        glow_color = QColor(_EMERALD_RING)
        glow_color.setAlpha(45)
        pulse_color = QColor(_EMERALD_PULSE)

        painter.save()
        # Subtle outer halo glow
        painter.setBrush(QBrush(glow_color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(0.0, 0.0), ring_r * 1.25, ring_r * 1.25)

        # High-contrast emerald snap ring
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ring_color, max(1.6, 2.2 / scale)))
        painter.drawEllipse(QPointF(0.0, 0.0), ring_r, ring_r)

        # Inner pulse dot
        painter.setBrush(QBrush(pulse_color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(0.0, 0.0), dot_r, dot_r)
        painter.restore()
