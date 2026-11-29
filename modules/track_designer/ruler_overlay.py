"""Live CAD dimension overlay item for the Track Designer Ruler / Measurement Tool."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import override

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from slotforge.core.config import get_config_manager

MM_PER_INCH = 25.4
DEFAULT_RULER_ACCENT = "#00B4D8"
RULER_OVERLAY_Z_VALUE = 20000.0

_BADGE_BG_COLOR = QColor(15, 23, 42, 220)
_BADGE_BORDER_COLOR = QColor(255, 255, 255, 40)
_PRIMARY_TEXT_COLOR = QColor("#F8FAFC")
_SECONDARY_TEXT_COLOR = QColor("#94A3B8")


@dataclass(frozen=True)
class RulerMetrics:
    """Computed geometric metrics between two scene-space measurement anchors."""

    distance_mm: float
    dx_mm: float
    dy_mm: float
    angle_deg: float


def get_active_unit_system() -> str:
    """Return ``'imperial'`` or ``'metric'`` from ``ConfigManager`` preferences."""
    raw = str(get_config_manager().get("general", "units", "metric")).strip().lower()
    return "imperial" if raw == "imperial" else "metric"


def format_distance(distance_mm: float, unit_system: str | None = None) -> str:
    """Format an unsigned distance in mm or inches according to ``unit_system``."""
    unit = get_active_unit_system() if unit_system is None else unit_system.strip().lower()
    if unit == "imperial":
        return f"{distance_mm / MM_PER_INCH:.2f} in"
    return f"{distance_mm:.1f} mm"


def format_signed_distance(delta_mm: float, unit_system: str | None = None) -> str:
    """Format a signed coordinate delta in mm or inches according to ``unit_system``."""
    unit = get_active_unit_system() if unit_system is None else unit_system.strip().lower()
    # Avoid displaying '-0.0' for tiny negative floating-point zeros.
    clean = 0.0 if abs(delta_mm) < 1e-6 else delta_mm
    if unit == "imperial":
        return f"{clean / MM_PER_INCH:+.2f} in"
    return f"{clean:+.1f} mm"


def compute_ruler_metrics(p1: QPointF, p2: QPointF) -> RulerMetrics:
    """Compute Euclidean distance, ΔX, ΔY, and angle θ (degrees) from ``p1`` to ``p2``."""
    dx = float(p2.x() - p1.x())
    dy = float(p2.y() - p1.y())
    dist = math.hypot(dx, dy)
    angle_deg = 0.0 if dist <= 1e-9 else math.degrees(math.atan2(dy, dx))
    if abs(angle_deg) < 1e-6:
        angle_deg = 0.0
    return RulerMetrics(
        distance_mm=dist,
        dx_mm=dx,
        dy_mm=dy,
        angle_deg=angle_deg,
    )


def format_status_telemetry(
    p1: QPointF,
    p2: QPointF,
    *,
    unit_system: str | None = None,
) -> str:
    """Format live ruler telemetry for the main application status bar."""
    metrics = compute_ruler_metrics(p1, p2)
    unit = get_active_unit_system() if unit_system is None else unit_system.strip().lower()
    length_txt = format_distance(metrics.distance_mm, unit)
    dx_txt = format_signed_distance(metrics.dx_mm, unit)
    dy_txt = format_signed_distance(metrics.dy_mm, unit)
    return f"📏 Length: {length_txt} | ΔX: {dx_txt} | ΔY: {dy_txt} | θ: {metrics.angle_deg:.1f}°"


def format_badge_lines(
    p1: QPointF,
    p2: QPointF,
    *,
    unit_system: str | None = None,
) -> tuple[str, str]:
    """Return ``(primary_line, secondary_line)`` strings for the CAD midpoint badge pill."""
    metrics = compute_ruler_metrics(p1, p2)
    unit = get_active_unit_system() if unit_system is None else unit_system.strip().lower()
    primary = format_distance(metrics.distance_mm, unit)
    dx_txt = format_signed_distance(metrics.dx_mm, unit)
    dy_txt = format_signed_distance(metrics.dy_mm, unit)
    secondary = f"ΔX: {dx_txt} | ΔY: {dy_txt} | θ: {metrics.angle_deg:.1f}°"
    return primary, secondary


class RulerOverlayItem(QGraphicsItem):
    """Top Z-order CAD dimension overlay displaying a two-point ruler and floating badge pill."""

    def __init__(
        self,
        *,
        accent_color: str = DEFAULT_RULER_ACCENT,
        unit_system: str | None = None,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self._p1: QPointF | None = None
        self._p2: QPointF | None = None
        self._snap_point: QPointF | None = None
        self._snap_source: str = ""
        self._accent_color = QColor(accent_color)
        self._unit_system_override: str | None = unit_system

        self.setZValue(RULER_OVERLAY_Z_VALUE)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    @property
    def p1(self) -> QPointF | None:
        """Return the origin anchor in scene coordinates, or ``None``."""
        return QPointF(self._p1) if self._p1 is not None else None

    @property
    def p2(self) -> QPointF | None:
        """Return the target anchor in scene coordinates, or ``None``."""
        return QPointF(self._p2) if self._p2 is not None else None

    @property
    def snap_point(self) -> QPointF | None:
        """Return the active hover/snap indicator point in scene coordinates, or ``None``."""
        return QPointF(self._snap_point) if self._snap_point is not None else None

    @property
    def snap_source(self) -> str:
        """Return the semantic source of the active snap anchor (e.g. ``'port'``)."""
        return self._snap_source

    @property
    def has_measurement(self) -> bool:
        """Return True when both origin and target anchors are active."""
        return self._p1 is not None and self._p2 is not None

    def set_accent_color(self, color: str | QColor) -> None:
        """Update the dimension line and anchor accent color."""
        self._accent_color = QColor(color)
        self.update()

    def set_unit_system(self, unit_system: str | None) -> None:
        """Override unit system (``'metric'`` / ``'imperial'``) or ``None`` for ConfigManager."""
        self._unit_system_override = unit_system
        self.prepareGeometryChange()
        self.update()

    def set_points(self, p1: QPointF | None, p2: QPointF | None) -> None:
        """Update the origin and target anchors in scene coordinates."""
        self.prepareGeometryChange()
        self._p1 = QPointF(p1) if p1 is not None else None
        self._p2 = QPointF(p2) if p2 is not None else None
        self.update()

    def set_snap_indicator(self, point: QPointF | None, source: str = "") -> None:
        """Update or clear the subtle snap halo reticle rendered at ``point``."""
        self.prepareGeometryChange()
        self._snap_point = QPointF(point) if point is not None else None
        self._snap_source = source if point is not None else ""
        self.update()

    def clear(self) -> None:
        """Clear both anchors and any active snap halo."""
        self.prepareGeometryChange()
        self._p1 = None
        self._p2 = None
        self._snap_point = None
        self._snap_source = ""
        self.update()

    def metrics(self) -> RulerMetrics | None:
        """Return computed ``RulerMetrics`` for the active endpoints, or ``None``."""
        if self._p1 is None or self._p2 is None:
            return None
        return compute_ruler_metrics(self._p1, self._p2)

    @override
    def boundingRect(self) -> QRectF:
        points: list[QPointF] = []
        if self._p1 is not None:
            points.append(self._p1)
        if self._p2 is not None:
            points.append(self._p2)
        if self._snap_point is not None:
            points.append(self._snap_point)
        if not points:
            return QRectF()

        min_x = min(pt.x() for pt in points)
        max_x = max(pt.x() for pt in points)
        min_y = min(pt.y() for pt in points)
        max_y = max(pt.y() for pt in points)

        # Generous padding for witness marks, endpoint dots, snap reticle, and midpoint badge pill.
        pad = 320.0
        return QRectF(
            min_x - pad,
            min_y - pad,
            (max_x - min_x) + pad * 2.0,
            (max_y - min_y) + pad * 2.0,
        )

    @override
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        if self._p1 is None and self._p2 is None and self._snap_point is None:
            return

        scale = max(abs(painter.worldTransform().m11()), 1e-4)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if self._snap_point is not None:
            self._paint_snap_halo(painter, self._snap_point, scale)

        if self._p1 is not None and self._p2 is not None:
            self._paint_dimension_line(painter, self._p1, self._p2, scale)
            self._paint_midpoint_badge(painter, self._p1, self._p2, scale)

        painter.restore()

    def _paint_snap_halo(self, painter: QPainter, pt: QPointF, scale: float) -> None:
        halo_r = 10.0 / scale
        ring_r = 6.5 / scale
        tick_r = 9.0 / scale

        halo_fill = QColor(self._accent_color)
        halo_fill.setAlpha(55)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(halo_fill))
        painter.drawEllipse(pt, halo_r, halo_r)

        ring_pen = QPen(self._accent_color, 1.5 / scale)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(pt, ring_r, ring_r)

        # Subtle target reticle ticks
        painter.drawLine(QPointF(pt.x() - tick_r, pt.y()), QPointF(pt.x() - ring_r, pt.y()))
        painter.drawLine(QPointF(pt.x() + ring_r, pt.y()), QPointF(pt.x() + tick_r, pt.y()))
        painter.drawLine(QPointF(pt.x(), pt.y() - tick_r), QPointF(pt.x(), pt.y() - ring_r))
        painter.drawLine(QPointF(pt.x(), pt.y() + ring_r), QPointF(pt.x(), pt.y() + tick_r))

    def _paint_dimension_line(
        self,
        painter: QPainter,
        p1: QPointF,
        p2: QPointF,
        scale: float,
    ) -> None:
        line_pen = QPen(self._accent_color, 2.0 / scale, Qt.PenStyle.SolidLine)
        line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(line_pen)
        painter.drawLine(p1, p2)

        # Perpendicular witness tick marks (~12px total length in screen space)
        dx = p2.x() - p1.x()
        dy = p2.y() - p1.y()
        dist = math.hypot(dx, dy)
        if dist > 1e-6:
            px_u, py_u = -dy / dist, dx / dist
        else:
            px_u, py_u = 0.0, 1.0

        half_tick = 6.0 / scale
        tick_pen = QPen(self._accent_color, 1.8 / scale, Qt.PenStyle.SolidLine)
        tick_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(tick_pen)
        for anchor in (p1, p2):
            painter.drawLine(
                QPointF(anchor.x() - px_u * half_tick, anchor.y() - py_u * half_tick),
                QPointF(anchor.x() + px_u * half_tick, anchor.y() + py_u * half_tick),
            )

        # Endpoint snap indicator circles (r = 3.5px) filled with accent color
        dot_r = 3.5 / scale
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._accent_color))
        painter.drawEllipse(p1, dot_r, dot_r)
        painter.drawEllipse(p2, dot_r, dot_r)

    def _paint_midpoint_badge(
        self,
        painter: QPainter,
        p1: QPointF,
        p2: QPointF,
        scale: float,
    ) -> None:
        primary_text, secondary_text = format_badge_lines(
            p1,
            p2,
            unit_system=self._unit_system_override,
        )

        primary_font = QFont("Monospace")
        primary_font.setStyleHint(QFont.StyleHint.Monospace)
        primary_font.setPointSize(11)
        primary_font.setBold(True)

        secondary_font = QFont("Monospace")
        secondary_font.setStyleHint(QFont.StyleHint.Monospace)
        secondary_font.setPointSize(9)
        secondary_font.setBold(False)

        fm_primary = QFontMetricsF(primary_font)
        fm_secondary = QFontMetricsF(secondary_font)

        primary_w = fm_primary.horizontalAdvance(primary_text)
        secondary_w = fm_secondary.horizontalAdvance(secondary_text)
        primary_h = fm_primary.height()
        secondary_h = fm_secondary.height()

        pad_x = 12.0
        pad_y = 7.0
        line_gap = 2.0
        pill_w = max(primary_w, secondary_w) + pad_x * 2.0
        pill_h = primary_h + line_gap + secondary_h + pad_y * 2.0

        mid = QPointF((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5)

        painter.save()
        painter.translate(mid)
        painter.scale(1.0 / scale, 1.0 / scale)

        # Offset badge slightly above the line midpoint so the dimension line stays clear
        pill_rect = QRectF(-pill_w * 0.5, -pill_h - 10.0, pill_w, pill_h)
        pill_path = QPainterPath()
        pill_path.addRoundedRect(pill_rect, 8.0, 8.0)

        painter.setBrush(QBrush(_BADGE_BG_COLOR))
        painter.setPen(QPen(_BADGE_BORDER_COLOR, 1.0))
        painter.drawPath(pill_path)

        primary_rect = QRectF(
            pill_rect.left() + pad_x,
            pill_rect.top() + pad_y,
            pill_rect.width() - pad_x * 2.0,
            primary_h,
        )
        painter.setFont(primary_font)
        painter.setPen(_PRIMARY_TEXT_COLOR)
        painter.drawText(primary_rect, Qt.AlignmentFlag.AlignCenter, primary_text)

        secondary_rect = QRectF(
            pill_rect.left() + pad_x,
            primary_rect.bottom() + line_gap,
            pill_rect.width() - pad_x * 2.0,
            secondary_h,
        )
        painter.setFont(secondary_font)
        painter.setPen(_SECONDARY_TEXT_COLOR)
        painter.drawText(secondary_rect, Qt.AlignmentFlag.AlignCenter, secondary_text)

        painter.restore()
