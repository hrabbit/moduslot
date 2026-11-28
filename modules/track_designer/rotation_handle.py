"""Visual rotation handle geometry, snapping math, and canvas overlay rendering."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

DEFAULT_ROTATION_SNAP_DEG = 15.0
HANDLE_STEM_PX = 30.0
HANDLE_RADIUS_PX = 8.0
HANDLE_HIT_RADIUS_PX = 14.0


@dataclass(frozen=True)
class RotationHandleGeometry:
    """Scene-space geometry for the selection bounding box and rotation handle."""

    bounds: QRectF
    pivot: QPointF
    stem_start: QPointF
    handle_center: QPointF
    handle_radius: float
    hit_radius: float


def snap_rotation_angle(
    angle_deg: float,
    *,
    free_rotation: bool = False,
    snap_increment_deg: float = DEFAULT_ROTATION_SNAP_DEG,
) -> float:
    """Snap ``angle_deg`` to ``snap_increment_deg`` unless ``free_rotation`` is True."""
    if free_rotation or snap_increment_deg <= 0.0:
        return float(angle_deg)
    return round(float(angle_deg) / snap_increment_deg) * snap_increment_deg


def rotate_point_around(
    px: float,
    py: float,
    cx: float,
    cy: float,
    delta_deg: float,
) -> tuple[float, float]:
    """Rotate ``(px, py)`` around ``(cx, cy)`` by ``delta_deg`` degrees."""
    rad = math.radians(delta_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    ox = px - cx
    oy = py - cy
    return (cx + ox * cos_a - oy * sin_a, cy + ox * sin_a + oy * cos_a)


def compute_rotation_handle_geometry(
    selection_bounds: QRectF,
    zoom_factor: float,
) -> RotationHandleGeometry:
    """Compute scene-space handle position above the top-center of ``selection_bounds``."""
    scale = max(float(zoom_factor), 1e-4)
    stem_len = HANDLE_STEM_PX / scale
    radius = HANDLE_RADIUS_PX / scale
    hit_radius = HANDLE_HIT_RADIUS_PX / scale

    pivot = selection_bounds.center()
    stem_start = QPointF(selection_bounds.center().x(), selection_bounds.top())
    handle_center = QPointF(stem_start.x(), stem_start.y() - stem_len)
    return RotationHandleGeometry(
        bounds=selection_bounds,
        pivot=pivot,
        stem_start=stem_start,
        handle_center=handle_center,
        handle_radius=radius,
        hit_radius=hit_radius,
    )


def hit_test_rotation_handle(geom: RotationHandleGeometry, scene_pos: QPointF) -> bool:
    """Return True when ``scene_pos`` falls inside the rotation handle's hit circle."""
    dist = math.hypot(
        scene_pos.x() - geom.handle_center.x(),
        scene_pos.y() - geom.handle_center.y(),
    )
    return dist <= geom.hit_radius


def compute_orbit_angle_deg(
    pivot: QPointF,
    start_pos: QPointF,
    current_pos: QPointF,
    *,
    free_rotation: bool = False,
    snap_increment_deg: float = DEFAULT_ROTATION_SNAP_DEG,
) -> float:
    """Compute the delta orbit angle (degrees) from ``start_pos`` to ``current_pos``."""
    start_rad = math.atan2(start_pos.y() - pivot.y(), start_pos.x() - pivot.x())
    cur_rad = math.atan2(current_pos.y() - pivot.y(), current_pos.x() - pivot.x())
    raw_deg = math.degrees(cur_rad - start_rad)
    # Normalize to (-180, 180]
    while raw_deg > 180.0:
        raw_deg -= 360.0
    while raw_deg <= -180.0:
        raw_deg += 360.0
    return snap_rotation_angle(
        raw_deg,
        free_rotation=free_rotation,
        snap_increment_deg=snap_increment_deg,
    )


def draw_rotation_handle(
    painter: QPainter,
    geom: RotationHandleGeometry,
    zoom_factor: float,
    tokens: dict[str, str],
    *,
    active: bool = False,
    preview_delta_deg: float | None = None,
) -> None:
    """Render the selection bounding box, stem line, and circular rotation handle."""
    scale = max(float(zoom_factor), 1e-4)
    accent = QColor(tokens.get("accent_electric", "#38BDF8"))
    handle_fill = QColor("#F59E0B") if active else accent

    painter.save()
    # Selection bounding box
    box_pen = QPen(accent, 1.2 / scale, Qt.PenStyle.DashLine)
    painter.setPen(box_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(geom.bounds)

    # Stem line connecting top-center of bounding box to circular handle
    stem_pen = QPen(accent, 1.5 / scale)
    painter.setPen(stem_pen)
    painter.drawLine(geom.stem_start, geom.handle_center)

    # Circular rotation handle
    painter.setBrush(QBrush(handle_fill))
    painter.setPen(QPen(QColor("#FFFFFF"), 1.6 / scale))
    painter.drawEllipse(geom.handle_center, geom.handle_radius, geom.handle_radius)

    # Pivot crosshair dot when actively rotating
    if active:
        pivot_r = 3.5 / scale
        painter.setBrush(QBrush(QColor("#F59E0B")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(geom.pivot, pivot_r, pivot_r)
        if preview_delta_deg is not None:
            painter.save()
            painter.translate(geom.handle_center)
            painter.scale(1.0 / scale, 1.0 / scale)
            painter.setPen(QColor("#F9FAFB"))
            painter.drawText(QPointF(12.0, 4.0), f"{preview_delta_deg:+.1f}°")
            painter.restore()

    painter.restore()
