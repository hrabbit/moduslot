"""Visual open-circuit gap highlighter and dimension badge item for TrackCanvas."""

from __future__ import annotations

import math
from typing import override

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from modules.track_designer.models import OpenPortInfo

GAP_HIGHLIGHT_MAX_MM = 200.0

_AMBER_HEX = "#F59E0B"
_CORAL_HEX = "#EF4444"
_BADGE_BG_HEX = "#111827"
_BADGE_TEXT_HEX = "#FEF3C7"


class GapIndicatorItem(QGraphicsItem):
    """High-contrast warning beacon and CAD dimension callout for an open circuit seam.

    Renders:
      * Pulsating amber/red warning rings centered on both disconnected port faces.
      * A dashed dimension line spanning the open gap vector.
      * A floating CAD badge pill at the midpoint displaying gap distance and angle.
    """

    def __init__(
        self,
        port_a: OpenPortInfo,
        port_b: OpenPortInfo,
        gap_mm: float,
        angle_deg: float,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self._port_a = port_a
        self._port_b = port_b
        self._gap_mm = float(gap_mm)
        self._angle_deg = float(angle_deg)
        self._pulse_phase: float = 0.0
        self.setZValue(9500.0)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    @property
    def port_a(self) -> OpenPortInfo:
        """Return the first disconnected open port."""
        return self._port_a

    @property
    def port_b(self) -> OpenPortInfo:
        """Return the opposing disconnected open port."""
        return self._port_b

    @property
    def gap_mm(self) -> float:
        """Return the Euclidean gap distance in millimeters."""
        return self._gap_mm

    @property
    def angle_deg(self) -> float:
        """Return the angular deflection in degrees."""
        return self._angle_deg

    @property
    def midpoint(self) -> QPointF:
        """Return the world-space midpoint of the open gap."""
        return QPointF(
            0.5 * (self._port_a.world_pos[0] + self._port_b.world_pos[0]),
            0.5 * (self._port_a.world_pos[1] + self._port_b.world_pos[1]),
        )

    @property
    def badge_text(self) -> str:
        """Return the formatted CAD callout badge text."""
        return f"⚠️ Gap: {self._gap_mm:.1f} mm | θ: {self._angle_deg:.1f}°"

    def set_pulse_phase(self, phase: float) -> None:
        """Advance the normalized pulsation phase ``[0.0, 1.0)`` and schedule repaint."""
        self._pulse_phase = float(phase) % 1.0
        self.update()

    @override
    def boundingRect(self) -> QRectF:
        ax, ay = self._port_a.world_pos
        bx, by = self._port_b.world_pos
        min_x = min(ax, bx)
        max_x = max(ax, bx)
        min_y = min(ay, by)
        max_y = max(ay, by)
        pad = 260.0
        return QRectF(
            min_x - pad,
            min_y - pad,
            (max_x - min_x) + 2.0 * pad,
            (max_y - min_y) + 2.0 * pad,
        )

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        scale = max(abs(painter.worldTransform().m11()), 1e-4)
        pa = QPointF(self._port_a.world_pos[0], self._port_a.world_pos[1])
        pb = QPointF(self._port_b.world_pos[0], self._port_b.world_pos[1])

        pulse = 0.5 + 0.5 * math.sin(self._pulse_phase * 2.0 * math.pi)
        base_r = max(14.0, 14.0 / scale)
        outer_r = base_r * (1.25 + 0.35 * pulse)

        amber = QColor(_AMBER_HEX)
        coral = QColor(_CORAL_HEX)
        ring_color = coral if self._gap_mm > 15.0 else amber
        halo_color = QColor(ring_color)
        halo_color.setAlpha(int(45 + 55 * pulse))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Dashed dimension line connecting the two open port faces
        dash_pen = QPen(ring_color, max(1.5, 2.0 / scale), Qt.PenStyle.DashLine)
        dash_pen.setDashPattern([6.0, 4.0])
        painter.setPen(dash_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(pa, pb)

        # 2. Pulsating amber/red warning beacons at both disconnected port faces
        ring_pen = QPen(ring_color, max(1.8, 2.4 / scale))
        inner_pen = QPen(amber, max(1.2, 1.6 / scale))
        for pt in (pa, pb):
            painter.setBrush(QBrush(halo_color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(pt, outer_r, outer_r)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(ring_pen)
            painter.drawEllipse(pt, base_r, base_r)

            painter.setBrush(QBrush(amber))
            painter.setPen(inner_pen)
            painter.drawEllipse(pt, base_r * 0.28, base_r * 0.28)

        # 3. Floating CAD badge pill at midpoint (device-pixel sized for legibility)
        mid = self.midpoint
        painter.save()
        painter.translate(mid)
        painter.scale(1.0 / scale, 1.0 / scale)

        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        text = self.badge_text
        text_rect = metrics.boundingRect(text)
        pad_x = 8.0
        pad_y = 4.0
        pill_w = text_rect.width() + 2.0 * pad_x
        pill_h = text_rect.height() + 2.0 * pad_y
        pill_rect = QRectF(-pill_w * 0.5, -pill_h - 10.0, pill_w, pill_h)

        bg = QColor(_BADGE_BG_HEX)
        bg.setAlpha(232)
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(ring_color, 1.5))
        painter.drawRoundedRect(pill_rect, 6.0, 6.0)

        painter.setPen(QPen(QColor(_BADGE_TEXT_HEX)))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

        painter.restore()
