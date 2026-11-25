"""Dual 2D CAD Schematic and 3D Isometric Extrusion Blueprint Inspector View."""

from __future__ import annotations

import math
from typing import Any

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Slot
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import geometry_from_dict
from slotforge.modules.base import BaseView
from slotforge.services.event_bus import EventBus

# Standardized SlotForge Dark Theme & Technical Blueprint Tokens
BG_CANVAS = "#0B0F19"
SURFACE_DARK = "#111827"
ROADBED_FILL = "#1F2937"
BORDER_MUTED = "#374151"
ACCENT_BLUE = "#38BDF8"
ACCENT_BLUE_DARK = "#0284C7"
RAIL_SILVER = "#E5E7EB"
SLOT_DASH = "#9CA3AF"
PORT_ORANGE = "#F77F00"
SENSOR_GREEN = "#2EC4B6"
SWITCH_RED = "#E63946"
RECESSED_CYAN = "#00F5D4"
GROOVE_DARK = "#050811"

ISOMETRIC_ELEV_DEG = 32.0
ISOMETRIC_AZIM_DEG = -60.0

VIEW_MODE_2D = "2d"
VIEW_MODE_3D = "3d"
VIEW_MODE_SPLIT = "split"


def _sample_slot_curves(
    slot: dict[str, Any],
    num_samples: int = 64,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    """Sample slot centerline and left/right conductor rail polylines in mm."""
    geom_raw = slot.get("geometry")
    if not isinstance(geom_raw, dict):
        return [], [], []
    try:
        evaluator = geometry_from_dict(geom_raw)
    except (KeyError, TypeError, ValueError):
        return [], [], []

    profile = slot.get("profile", {})
    inset = float(profile.get("rail_inset_mm", 6.0)) if isinstance(profile, dict) else 6.0
    half_inset = 0.5 * inset

    center: list[tuple[float, float]] = []
    left_rail: list[tuple[float, float]] = []
    right_rail: list[tuple[float, float]] = []

    steps = max(2, num_samples)
    for idx in range(steps):
        t = idx / (steps - 1)
        pt = evaluator.point_at(t)
        nrm = evaluator.normal_at(t)
        center.append((pt.x, pt.y))
        left_rail.append((pt.x + nrm.dx * half_inset, pt.y + nrm.dy * half_inset))
        right_rail.append((pt.x - nrm.dx * half_inset, pt.y - nrm.dy * half_inset))

    return center, left_rail, right_rail


def _extract_polygon_points(part: dict[str, Any]) -> list[tuple[float, float]]:
    surface = part.get("surface", {})
    if not isinstance(surface, dict):
        return []
    raw_poly = surface.get("boundary_polygon", [])
    if not isinstance(raw_poly, list):
        return []
    pts: list[tuple[float, float]] = []
    for vertex in raw_poly:
        if isinstance(vertex, dict) and "x" in vertex and "y" in vertex:
            pts.append((float(vertex["x"]), float(vertex["y"])))
    return pts


def _project_isometric(
    x: float,
    y: float,
    z: float,
    elev_deg: float = ISOMETRIC_ELEV_DEG,
    azim_deg: float = ISOMETRIC_AZIM_DEG,
) -> tuple[float, float]:
    """Project 3D coordinates (mm) to 2D isometric plane at ``(elev_deg, azim_deg)``."""
    elev = math.radians(elev_deg)
    azim = math.radians(azim_deg)
    # Standard right-handed isometric camera aligned with Matplotlib elev=32, azim=-60
    cos_a = math.cos(azim)
    sin_a = math.sin(azim)
    cos_e = math.cos(elev)
    sin_e = math.sin(elev)

    u = -x * sin_a + y * cos_a
    v = (-x * cos_a - y * sin_a) * sin_e + z * cos_e
    return (u, v)


class Blueprint2DCanvas(QWidget):
    """2D Technical CAD Schematic canvas matching Fig 1 of the Technical Blueprint."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Blueprint2DCanvas")
        self.setMinimumSize(240, 240)
        self._part: dict[str, Any] | None = None

    @property
    def part(self) -> dict[str, Any] | None:
        """Return the currently rendered part definition."""
        return self._part

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Assign the active part and trigger a repaint."""
        self._part = part
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QColor(BG_CANVAS))

        # Outer card border
        painter.setPen(QPen(QColor(BORDER_MUTED), 1.0))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        if self._part is None:
            painter.setPen(QColor(SLOT_DASH))
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "Select a part to render 2D CAD Schematic",
            )
            painter.end()
            return

        poly_pts = _extract_polygon_points(self._part)
        if len(poly_pts) < 3:
            painter.setPen(QColor(SLOT_DASH))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Invalid Layer 1 Boundary")
            painter.end()
            return

        # Compute world bounding box including port normals
        xs = [p[0] for p in poly_pts]
        ys = [p[1] for p in poly_pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(max_x - min_x, 20.0)
        span_y = max(max_y - min_y, 20.0)
        pad_mm = max(span_x, span_y) * 0.16

        world_min_x = min_x - pad_mm
        world_max_x = max_x + pad_mm
        world_min_y = min_y - pad_mm
        world_max_y = max_y + pad_mm

        plot_rect = QRectF(
            rect.left() + 48.0,
            rect.top() + 34.0,
            max(40.0, rect.width() - 68.0),
            max(40.0, rect.height() - 68.0),
        )

        scale_x = plot_rect.width() / (world_max_x - world_min_x)
        scale_y = plot_rect.height() / (world_max_y - world_min_y)
        scale = min(scale_x, scale_y)

        cx_world = 0.5 * (world_min_x + world_max_x)
        cy_world = 0.5 * (world_min_y + world_max_y)
        cx_screen = plot_rect.center().x()
        cy_screen = plot_rect.center().y()

        def to_screen(wx: float, wy: float) -> QPointF:
            sx = cx_screen + (wx - cx_world) * scale
            sy = cy_screen - (wy - cy_world) * scale
            return QPointF(sx, sy)

        # Engineering millimeter grid and axes
        self._draw_grid_and_axes(
            painter,
            plot_rect,
            world_min_x,
            world_max_x,
            world_min_y,
            world_max_y,
            to_screen,
        )

        # Layer 1: Roadbed boundary polygon
        qpoly = QPolygonF([to_screen(x, y) for x, y in poly_pts])
        painter.setBrush(QBrush(QColor(ROADBED_FILL)))
        painter.setPen(QPen(QColor(ACCENT_BLUE), 2.0))
        painter.drawPolygon(qpoly)

        # Layer 3: Conductor rails & dashed slot centerlines
        for slot in self._part.get("slots", []):
            if not isinstance(slot, dict):
                continue
            center, left_rail, right_rail = _sample_slot_curves(slot)
            if not center:
                continue

            rail_pen = QPen(QColor(RAIL_SILVER), 1.3)
            painter.setPen(rail_pen)
            for rail_pts in (left_rail, right_rail):
                path = QPainterPath()
                path.moveTo(to_screen(*rail_pts[0]))
                for pt in rail_pts[1:]:
                    path.lineTo(to_screen(*pt))
                painter.drawPath(path)

            slot_pen = QPen(QColor(SLOT_DASH), 1.5, Qt.PenStyle.DashLine)
            painter.setPen(slot_pen)
            slot_path = QPainterPath()
            slot_path.moveTo(to_screen(*center[0]))
            for pt in center[1:]:
                slot_path.lineTo(to_screen(*pt))
            painter.drawPath(slot_path)

        # Layer 2: Connection Ports, outward normals, badges & terminal markers
        arrow_len_mm = max(22.0, min(48.0, max(span_x, span_y) * 0.12))
        for port in self._part.get("ports", []):
            if not isinstance(port, dict):
                continue
            pos = port.get("position", {})
            nrm = port.get("normal", {})
            if not isinstance(pos, dict) or not isinstance(nrm, dict):
                continue
            px, py = float(pos.get("x", 0.0)), float(pos.get("y", 0.0))
            nx, ny = float(nrm.get("dx", 0.0)), float(nrm.get("dy", 0.0))
            width_mm = float(port.get("width_mm", 0.0))

            # Tangent perpendicular to outward normal along mating face
            tx, ty = -ny, nx
            half_w = 0.5 * width_mm
            face_start = to_screen(px - tx * half_w, py - ty * half_w)
            face_end = to_screen(px + tx * half_w, py + ty * half_w)
            painter.setPen(QPen(QColor(PORT_ORANGE), 2.8))
            painter.drawLine(face_start, face_end)

            # Outward normal arrow
            origin_pt = to_screen(px, py)
            tip_pt = to_screen(px + nx * arrow_len_mm, py + ny * arrow_len_mm)
            painter.setPen(QPen(QColor(PORT_ORANGE), 2.0))
            painter.drawLine(origin_pt, tip_pt)
            self._draw_arrowhead(painter, origin_pt, tip_pt, QColor(PORT_ORANGE))

            # Port badge
            port_id = str(port.get("port_id", ""))
            badge_center = to_screen(
                px + nx * (arrow_len_mm + 14.0),
                py + ny * (arrow_len_mm + 14.0),
            )
            self._draw_badge(painter, badge_center, port_id)

            # Circular terminal pin markers
            painter.setBrush(QBrush(QColor(PORT_ORANGE)))
            painter.setPen(QPen(QColor(BG_CANVAS), 1.0))
            for term in port.get("terminals", []):
                if not isinstance(term, dict):
                    continue
                tpos = term.get("position", {})
                if isinstance(tpos, dict):
                    t_pt = to_screen(float(tpos.get("x", 0.0)), float(tpos.get("y", 0.0)))
                    painter.drawEllipse(t_pt, 3.5, 3.5)

        # Layer 4: Sensors & Switches overlays
        interaction = self._part.get("interaction", {})
        if isinstance(interaction, dict):
            painter.setBrush(QBrush(QColor(SENSOR_GREEN)))
            painter.setPen(QPen(QColor(BG_CANVAS), 1.0))
            for sensor in interaction.get("sensors", []):
                if isinstance(sensor, dict) and isinstance(sensor.get("position"), dict):
                    sp = sensor["position"]
                    s_pt = to_screen(float(sp.get("x", 0.0)), float(sp.get("y", 0.0)))
                    painter.drawEllipse(s_pt, 4.5, 4.5)

            painter.setBrush(QBrush(QColor(SWITCH_RED)))
            painter.setPen(QPen(QColor(BG_CANVAS), 1.0))
            for switch in interaction.get("switches", []):
                if isinstance(switch, dict) and isinstance(switch.get("pivot_position"), dict):
                    pp = switch["pivot_position"]
                    p_pt = to_screen(float(pp.get("x", 0.0)), float(pp.get("y", 0.0)))
                    diamond = QPolygonF(
                        [
                            QPointF(p_pt.x(), p_pt.y() - 5.5),
                            QPointF(p_pt.x() + 5.5, p_pt.y()),
                            QPointF(p_pt.x(), p_pt.y() + 5.5),
                            QPointF(p_pt.x() - 5.5, p_pt.y()),
                        ]
                    )
                    painter.drawPolygon(diamond)

        # Header & Footer Captions
        brand = str(self._part.get("brand", ""))
        part_num = str(self._part.get("part_number", self._part.get("id", "")))
        name = str(self._part.get("name", ""))
        title_font = QFont()
        title_font.setPointSize(9)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#F9FAFB"))
        painter.drawText(
            QRectF(rect.left() + 8, rect.top() + 6, rect.width() - 16, 20),
            Qt.AlignmentFlag.AlignCenter,
            f"{brand.upper()} {part_num} — {name}",
        )

        caption_font = QFont()
        caption_font.setPointSize(8)
        painter.setFont(caption_font)
        painter.setPen(QColor(SLOT_DASH))
        painter.drawText(
            QRectF(rect.left() + 8, rect.bottom() - 22, rect.width() - 16, 18),
            Qt.AlignmentFlag.AlignCenter,
            "FIG 1. TOP-DOWN 2D TECHNICAL CAD SCHEMATIC (MM)",
        )
        painter.end()

    def _draw_grid_and_axes(
        self,
        painter: QPainter,
        plot_rect: QRectF,
        min_x: float,
        max_x: float,
        min_y: float,
        max_y: float,
        to_screen: Any,
    ) -> None:
        span = max(max_x - min_x, max_y - min_y)
        step = 50.0 if span <= 500.0 else 100.0

        grid_pen = QPen(QColor("#1B2A4A"), 0.8)
        axis_font = QFont()
        axis_font.setPointSize(7)
        painter.setFont(axis_font)

        start_x = math.floor(min_x / step) * step
        x = start_x
        while x <= max_x:
            p_top = to_screen(x, max_y)
            p_bot = to_screen(x, min_y)
            if plot_rect.left() <= p_top.x() <= plot_rect.right():
                painter.setPen(grid_pen)
                painter.drawLine(
                    QPointF(p_top.x(), plot_rect.top()),
                    QPointF(p_bot.x(), plot_rect.bottom()),
                )
                painter.setPen(QColor(SLOT_DASH))
                painter.drawText(
                    QRectF(p_top.x() - 20, plot_rect.bottom() + 2, 40, 14),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{int(round(x))}",
                )
            x += step

        start_y = math.floor(min_y / step) * step
        y = start_y
        while y <= max_y:
            p_left = to_screen(min_x, y)
            if plot_rect.top() <= p_left.y() <= plot_rect.bottom():
                painter.setPen(grid_pen)
                painter.drawLine(
                    QPointF(plot_rect.left(), p_left.y()),
                    QPointF(plot_rect.right(), p_left.y()),
                )
                painter.setPen(QColor(SLOT_DASH))
                painter.drawText(
                    QRectF(4, p_left.y() - 7, 40, 14),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    f"{int(round(y))}",
                )
            y += step

    def _draw_arrowhead(
        self,
        painter: QPainter,
        start: QPointF,
        end: QPointF,
        color: QColor,
    ) -> None:
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        ux, uy = dx / length, dy / length
        size = 6.0
        left = QPointF(
            end.x() - ux * size - uy * size * 0.5,
            end.y() - uy * size + ux * size * 0.5,
        )
        right = QPointF(
            end.x() - ux * size + uy * size * 0.5,
            end.y() - uy * size - ux * size * 0.5,
        )
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([end, left, right]))

    def _draw_badge(self, painter: QPainter, center: QPointF, text: str) -> None:
        if not text:
            return
        font = QFont()
        font.setPointSize(7)
        font.setBold(True)
        painter.setFont(font)
        w = max(42.0, len(text) * 6.5 + 10.0)
        h = 16.0
        box = QRectF(center.x() - w / 2.0, center.y() - h / 2.0, w, h)
        painter.setBrush(QBrush(QColor(SURFACE_DARK)))
        painter.setPen(QPen(QColor(ACCENT_BLUE), 1.0))
        painter.drawRoundedRect(box, 3.0, 3.0)
        painter.setPen(QColor("#F9FAFB"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Blueprint3DCanvas(QWidget):
    """3D Isometric Extrusion canvas (elev=32°, azim=-60°) matching Fig 2 of Blueprint."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Blueprint3DCanvas")
        self.setMinimumSize(240, 240)
        self._part: dict[str, Any] | None = None

    @property
    def part(self) -> dict[str, Any] | None:
        """Return the currently rendered part definition."""
        return self._part

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Assign the active part and trigger a repaint."""
        self._part = part
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QColor(BG_CANVAS))

        painter.setPen(QPen(QColor(BORDER_MUTED), 1.0))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        if self._part is None:
            painter.setPen(QColor(SLOT_DASH))
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "Select a part to render 3D Isometric Extrusion",
            )
            painter.end()
            return

        poly_pts = _extract_polygon_points(self._part)
        if len(poly_pts) < 3:
            painter.setPen(QColor(SLOT_DASH))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Invalid Layer 1 Boundary")
            painter.end()
            return

        surface = self._part.get("surface", {})
        thickness = float(surface.get("thickness_mm", 8.0)) if isinstance(surface, dict) else 8.0
        # Visually amplify Z slightly when part footprint is very large so extrusion reads clearly
        z_visual = thickness * 2.2

        projected_all: list[tuple[float, float]] = []
        for x, y in poly_pts:
            projected_all.append(_project_isometric(x, y, 0.0))
            projected_all.append(_project_isometric(x, y, z_visual))

        us = [p[0] for p in projected_all]
        vs = [p[1] for p in projected_all]
        min_u, max_u = min(us), max(us)
        min_v, max_v = min(vs), max(vs)
        span_u = max(max_u - min_u, 20.0)
        span_v = max(max_v - min_v, 20.0)

        plot_rect = QRectF(
            rect.left() + 24.0,
            rect.top() + 34.0,
            max(40.0, rect.width() - 48.0),
            max(40.0, rect.height() - 68.0),
        )
        scale = min(plot_rect.width() / (span_u * 1.25), plot_rect.height() / (span_v * 1.25))
        cu = 0.5 * (min_u + max_u)
        cv = 0.5 * (min_v + max_v)
        cx_s = plot_rect.center().x()
        cy_s = plot_rect.center().y()

        def project_pt(x: float, y: float, z: float) -> QPointF:
            u, v = _project_isometric(x, y, z)
            return QPointF(cx_s + (u - cu) * scale, cy_s - (v - cv) * scale)

        # 1. Bottom roadbed face (Z = 0)
        bot_poly = QPolygonF([project_pt(x, y, 0.0) for x, y in poly_pts])
        painter.setBrush(QBrush(QColor("#0E1528")))
        painter.setPen(QPen(QColor("#1B2A4A"), 0.8))
        painter.drawPolygon(bot_poly)

        # 2. Perimeter side-wall bevels (Z = 0 to Z = z_visual)
        n_pts = len(poly_pts)
        painter.setBrush(QBrush(QColor("#141F3A")))
        painter.setPen(QPen(QColor(ACCENT_BLUE), 0.7))
        for idx in range(n_pts):
            x0, y0 = poly_pts[idx]
            x1, y1 = poly_pts[(idx + 1) % n_pts]
            quad = QPolygonF(
                [
                    project_pt(x0, y0, 0.0),
                    project_pt(x1, y1, 0.0),
                    project_pt(x1, y1, z_visual),
                    project_pt(x0, y0, z_visual),
                ]
            )
            painter.drawPolygon(quad)

        # 3. Translucent top roadbed face (Z = z_visual)
        top_poly = QPolygonF([project_pt(x, y, z_visual) for x, y in poly_pts])
        top_fill = QColor("#1C2541")
        top_fill.setAlpha(212)
        painter.setBrush(QBrush(top_fill))
        painter.setPen(QPen(QColor(ACCENT_BLUE), 1.6))
        painter.drawPolygon(top_poly)

        # 4. Recessed slot depth floors, surface groove & extruded metallic rails
        for slot in self._part.get("slots", []):
            if not isinstance(slot, dict):
                continue
            center, left_rail, right_rail = _sample_slot_curves(slot)
            if not center:
                continue

            profile = slot.get("profile", {})
            slot_depth = (
                float(profile.get("slot_depth_mm", 7.0)) if isinstance(profile, dict) else 7.0
            )
            z_floor = max(1.0, z_visual - slot_depth * 1.6)

            # Recessed channel floor (visible through translucent top)
            floor_pen = QPen(QColor(RECESSED_CYAN), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(floor_pen)
            floor_path = QPainterPath()
            floor_path.moveTo(project_pt(center[0][0], center[0][1], z_floor))
            for cx_p, cy_p in center[1:]:
                floor_path.lineTo(project_pt(cx_p, cy_p, z_floor))
            painter.drawPath(floor_path)

            # Flanking extruded metallic conductor rails
            rail_pen = QPen(QColor(RAIL_SILVER), 1.6)
            painter.setPen(rail_pen)
            for rail_pts in (left_rail, right_rail):
                r_path = QPainterPath()
                r_path.moveTo(project_pt(rail_pts[0][0], rail_pts[0][1], z_visual + 0.35))
                for rx_p, ry_p in rail_pts[1:]:
                    r_path.lineTo(project_pt(rx_p, ry_p, z_visual + 0.35))
                painter.drawPath(r_path)

            # Surface slot mouth groove
            groove_pen = QPen(QColor(GROOVE_DARK), 2.6)
            painter.setPen(groove_pen)
            groove_path = QPainterPath()
            groove_path.moveTo(project_pt(center[0][0], center[0][1], z_visual + 0.2))
            for cx_p, cy_p in center[1:]:
                groove_path.lineTo(project_pt(cx_p, cy_p, z_visual + 0.2))
            painter.drawPath(groove_path)

        # 5. Port normal indicators on extruded face
        painter.setPen(QPen(QColor(PORT_ORANGE), 2.0))
        for port in self._part.get("ports", []):
            if not isinstance(port, dict):
                continue
            pos = port.get("position", {})
            nrm = port.get("normal", {})
            if isinstance(pos, dict) and isinstance(nrm, dict):
                px, py = float(pos.get("x", 0.0)), float(pos.get("y", 0.0))
                nx, ny = float(nrm.get("dx", 0.0)), float(nrm.get("dy", 0.0))
                p0 = project_pt(px, py, z_visual * 0.5)
                p1 = project_pt(px + nx * 28.0, py + ny * 28.0, z_visual * 0.5)
                painter.drawLine(p0, p1)

        # Header & Caption
        brand = str(self._part.get("brand", ""))
        part_num = str(self._part.get("part_number", self._part.get("id", "")))
        title_font = QFont()
        title_font.setPointSize(9)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#F9FAFB"))
        painter.drawText(
            QRectF(rect.left() + 8, rect.top() + 6, rect.width() - 16, 20),
            Qt.AlignmentFlag.AlignCenter,
            f"3D ISOMETRIC EXTRUSION — {brand.upper()} {part_num} (H={thickness:.1f} mm)",
        )

        caption_font = QFont()
        caption_font.setPointSize(8)
        painter.setFont(caption_font)
        painter.setPen(QColor(SLOT_DASH))
        painter.drawText(
            QRectF(rect.left() + 8, rect.bottom() - 22, rect.width() - 16, 18),
            Qt.AlignmentFlag.AlignCenter,
            f"FIG 2. 3D ISOMETRIC EXTRUSION (ELEV {int(ISOMETRIC_ELEV_DEG)}°, "
            f"AZIM {int(ISOMETRIC_AZIM_DEG)}°)",
        )
        painter.end()


class PartsManagerView(BaseView):
    """Universal Parts Catalog navigation tree and dual 2D/3D technical blueprint inspector."""

    def __init__(
        self,
        engine: PartsManagerEngine,
        dock: PartsSpecificationsDock | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("PartsManagerView")
        self._parts_engine = engine
        self._event_bus = event_bus
        self._dock = dock if dock is not None else PartsSpecificationsDock(self)
        self._view_mode = VIEW_MODE_SPLIT
        self._selected_part: dict[str, Any] | None = None

        self._build_ui()
        self._build_ribbon_actions()

    @property
    def view_mode(self) -> str:
        """Return the active blueprint canvas mode (``'2d'``, ``'3d'``, or ``'split'``)."""
        return self._view_mode

    @property
    def dock(self) -> PartsSpecificationsDock:
        """Return the Four-Layer Technical Specifications dock widget."""
        return self._dock

    def _build_ui(self) -> None:
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # Left sub-panel: filterable Brand -> Scale -> Category -> Part navigation tree
        nav_panel = QWidget(self.main_splitter)
        nav_panel.setObjectName("CatalogNavPanel")
        nav_panel.setMinimumWidth(240)
        nav_panel.setMaximumWidth(360)
        nav_panel.setStyleSheet(
            f"QWidget#CatalogNavPanel {{ background-color: {SURFACE_DARK}; "
            f"border-right: 1px solid {BORDER_MUTED}; }}"
        )
        nav_layout = QVBoxLayout(nav_panel)
        nav_layout.setContentsMargins(8, 8, 8, 8)
        nav_layout.setSpacing(6)

        header_label = QLabel("Parts Catalog", nav_panel)
        header_label.setStyleSheet("color: #F9FAFB; font-weight: 700; font-size: 13px;")
        nav_layout.addWidget(header_label)

        self.search_input = QLineEdit(nav_panel)
        self.search_input.setPlaceholderText("Filter parts by name, number, or brand...")
        self.search_input.textChanged.connect(self._apply_filters)
        nav_layout.addWidget(self.search_input)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(4)
        self.brand_filter = QComboBox(nav_panel)
        self.brand_filter.addItem("All Brands")
        self.brand_filter.currentTextChanged.connect(self._apply_filters)

        self.scale_filter = QComboBox(nav_panel)
        self.scale_filter.addItem("All Scales")
        self.scale_filter.currentTextChanged.connect(self._apply_filters)

        self.category_filter = QComboBox(nav_panel)
        self.category_filter.addItem("All Categories")
        self.category_filter.currentTextChanged.connect(self._apply_filters)

        filter_row.addWidget(self.brand_filter)
        filter_row.addWidget(self.scale_filter)
        nav_layout.addLayout(filter_row)
        nav_layout.addWidget(self.category_filter)

        self.catalog_tree = QTreeWidget(nav_panel)
        self.catalog_tree.setObjectName("CatalogTree")
        self.catalog_tree.setHeaderHidden(True)
        self.catalog_tree.currentItemChanged.connect(self._on_tree_item_changed)
        nav_layout.addWidget(self.catalog_tree, 1)

        self.catalog_count_label = QLabel("0 parts", nav_panel)
        self.catalog_count_label.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        nav_layout.addWidget(self.catalog_count_label)

        # Central viewport: mode toggles + 2D / 3D blueprint canvases
        canvas_panel = QWidget(self.main_splitter)
        canvas_panel.setStyleSheet(f"background-color: {BG_CANVAS};")
        canvas_layout = QVBoxLayout(canvas_panel)
        canvas_layout.setContentsMargins(8, 8, 8, 8)
        canvas_layout.setSpacing(8)

        toggle_bar = QHBoxLayout()
        toggle_bar.setSpacing(6)
        self.btn_mode_2d = QPushButton("2D CAD Schematic", canvas_panel)
        self.btn_mode_2d.setCheckable(True)
        self.btn_mode_2d.clicked.connect(lambda: self.set_view_mode(VIEW_MODE_2D))

        self.btn_mode_3d = QPushButton("3D Isometric View", canvas_panel)
        self.btn_mode_3d.setCheckable(True)
        self.btn_mode_3d.clicked.connect(lambda: self.set_view_mode(VIEW_MODE_3D))

        self.btn_mode_split = QPushButton("Split View", canvas_panel)
        self.btn_mode_split.setCheckable(True)
        self.btn_mode_split.setChecked(True)
        self.btn_mode_split.clicked.connect(lambda: self.set_view_mode(VIEW_MODE_SPLIT))

        toggle_bar.addWidget(self.btn_mode_2d)
        toggle_bar.addWidget(self.btn_mode_3d)
        toggle_bar.addWidget(self.btn_mode_split)
        toggle_bar.addStretch(1)
        canvas_layout.addLayout(toggle_bar)

        self.blueprint_splitter = QSplitter(Qt.Orientation.Horizontal, canvas_panel)
        self.canvas_2d = Blueprint2DCanvas(self.blueprint_splitter)
        self.canvas_3d = Blueprint3DCanvas(self.blueprint_splitter)
        self.blueprint_splitter.addWidget(self.canvas_2d)
        self.blueprint_splitter.addWidget(self.canvas_3d)
        self.blueprint_splitter.setSizes([500, 500])

        canvas_layout.addWidget(self.blueprint_splitter, 1)

        self.main_splitter.addWidget(nav_panel)
        self.main_splitter.addWidget(canvas_panel)
        self.main_splitter.setSizes([280, 900])
        root_layout.addWidget(self.main_splitter)

    def _build_ribbon_actions(self) -> None:
        self.action_view_2d = QAction("2D Schematic", self)
        self.action_view_2d.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_2D))

        self.action_view_3d = QAction("3D Isometric", self)
        self.action_view_3d.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_3D))

        self.action_view_split = QAction("Split View", self)
        self.action_view_split.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_SPLIT))

        self.action_reload_catalog = QAction("Reload Catalog", self)
        self.action_reload_catalog.triggered.connect(self.reload_catalog)

        self.action_validate_part = QAction("Validate Part JSON", self)
        self.action_validate_part.triggered.connect(self.validate_selected_part)

        self.action_open_user_folder = QAction("Open User Parts Folder", self)
        self.action_open_user_folder.triggered.connect(self.open_user_parts_folder)

    def get_ribbon_groups(self) -> list[dict[str, Any]]:
        """Return grouped ribbon categories for the Contextual Ribbon."""
        return [
            {
                "title": "View Mode",
                "actions": [
                    self.action_view_2d,
                    self.action_view_3d,
                    self.action_view_split,
                ],
            },
            {
                "title": "Catalog Actions",
                "actions": [
                    self.action_reload_catalog,
                    self.action_validate_part,
                    self.action_open_user_folder,
                ],
            },
        ]

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return flattened contextual ribbon actions for ``MainWindow.ribbon``."""
        actions: list[QAction | QWidget] = []
        for group in self.get_ribbon_groups():
            actions.extend(group["actions"])
        return actions

    def get_dock_widget(self) -> QWidget | None:
        """Return the Four-Layer Technical Specifications dock widget."""
        return self._dock

    def set_view_mode(self, mode: str) -> None:
        """Switch canvas layout between ``'2d'``, ``'3d'``, and ``'split'`` modes."""
        normalized = mode.strip().lower()
        if normalized not in {VIEW_MODE_2D, VIEW_MODE_3D, VIEW_MODE_SPLIT}:
            msg = f"Unsupported view mode: {mode!r}"
            raise ValueError(msg)

        self._view_mode = normalized
        self.btn_mode_2d.setChecked(normalized == VIEW_MODE_2D)
        self.btn_mode_3d.setChecked(normalized == VIEW_MODE_3D)
        self.btn_mode_split.setChecked(normalized == VIEW_MODE_SPLIT)

        self.canvas_2d.setVisible(normalized in {VIEW_MODE_2D, VIEW_MODE_SPLIT})
        self.canvas_3d.setVisible(normalized in {VIEW_MODE_3D, VIEW_MODE_SPLIT})

    @Slot(int)
    def on_catalog_reindexed(self, _count: int) -> None:
        """Thread-safe Qt slot invoked when the background engine finishes indexing."""
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.catalog_tree):
            return
        self.refresh_catalog_tree()

    def refresh_catalog_tree(self) -> None:
        """Refresh filter dropdowns and rebuild the Brand -> Scale -> Category -> Part tree."""
        facets = self._parts_engine.get_index_facets()
        self._sync_combo(self.brand_filter, "All Brands", facets["brands"])
        self._sync_combo(self.scale_filter, "All Scales", facets["scales"])
        self._sync_combo(self.category_filter, "All Categories", facets["categories"])
        self._apply_filters()

    def _sync_combo(self, combo: QComboBox, all_label: str, values: list[str]) -> None:
        previous = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(all_label)
        for val in values:
            combo.addItem(val)
        idx = combo.findText(previous)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _apply_filters(self) -> None:
        criteria: dict[str, Any] = {}
        search_text = self.search_input.text().strip()
        if search_text:
            criteria["search"] = search_text

        brand = self.brand_filter.currentText()
        if brand and brand != "All Brands":
            criteria["brand"] = brand

        scale = self.scale_filter.currentText()
        if scale and scale != "All Scales":
            criteria["scale"] = scale

        category = self.category_filter.currentText()
        if category and category != "All Categories":
            criteria["category"] = category

        parts = self._parts_engine.get_catalog(criteria or None)
        self._populate_tree(parts)

    def _populate_tree(self, parts: list[dict[str, Any]]) -> None:
        self.catalog_tree.blockSignals(True)
        self.catalog_tree.clear()

        hierarchy: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {}
        for part in parts:
            brand = str(part.get("brand", "Unknown"))
            scale = str(part.get("scale", "Unknown"))
            category = str(part.get("category", "Uncategorized"))
            hierarchy.setdefault(brand, {}).setdefault(scale, {}).setdefault(category, []).append(
                part
            )

        first_leaf: QTreeWidgetItem | None = None
        for brand in sorted(hierarchy.keys()):
            brand_item = QTreeWidgetItem([brand])
            self.catalog_tree.addTopLevelItem(brand_item)
            for scale in sorted(hierarchy[brand].keys()):
                scale_item = QTreeWidgetItem([scale])
                brand_item.addChild(scale_item)
                for category in sorted(hierarchy[brand][scale].keys()):
                    cat_item = QTreeWidgetItem([category])
                    scale_item.addChild(cat_item)
                    for part in hierarchy[brand][scale][category]:
                        part_num = str(part.get("part_number", part.get("id", "")))
                        name = str(part.get("name", part_num))
                        origin_tag = " [User]" if part.get("origin") == "user" else ""
                        leaf = QTreeWidgetItem([f"{part_num} — {name}{origin_tag}"])
                        leaf.setData(0, Qt.ItemDataRole.UserRole, str(part["id"]))
                        cat_item.addChild(leaf)
                        if first_leaf is None:
                            first_leaf = leaf

        self.catalog_tree.expandAll()
        self.catalog_tree.blockSignals(False)
        self.catalog_count_label.setText(f"{len(parts)} parts")

        if self._selected_part is None and first_leaf is not None:
            self.catalog_tree.setCurrentItem(first_leaf)

    def _on_tree_item_changed(
        self,
        current: QTreeWidgetItem | None,
        previous: QTreeWidgetItem | None,
    ) -> None:
        del previous
        if current is None:
            return
        part_id = current.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(part_id, str) and part_id:
            self._parts_engine.select_part(part_id)

    @Slot(dict)
    def display_part(self, part: dict[str, Any] | None) -> None:
        """Render ``part`` across both blueprint canvases and the specifications dock."""
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.canvas_2d):
            return
        self._selected_part = part
        self.canvas_2d.set_part(part)
        self.canvas_3d.set_part(part)
        if shiboken6.isValid(self._dock):
            self._dock.set_part(part)

    def reload_catalog(self) -> int:
        """Trigger a full two-tier catalog rescan in the engine."""
        return self._parts_engine.reload_catalog()

    def validate_selected_part(self) -> list[str]:
        """Validate the currently selected part and emit a toast notification."""
        if self._selected_part is None:
            if self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "Parts Manager",
                    "No part selected to validate.",
                    "warning",
                )
            return ["No part selected."]

        errors = self._parts_engine.validate_part(self._selected_part)
        if self._event_bus is not None:
            if not errors:
                self._event_bus.toast_requested.emit(
                    "Part Validation Passed",
                    f"{self._selected_part.get('id')} passed all 4-layer checks.",
                    "success",
                )
            else:
                self._event_bus.toast_requested.emit(
                    "Part Validation Failed",
                    f"{len(errors)} issue(s) found: {errors[0]}",
                    "error",
                )
        return errors

    def open_user_parts_folder(self) -> str:
        """Ensure the user parts directory exists and open it in the system file manager."""
        user_dir = self._parts_engine.ensure_user_parts_directories()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(user_dir)))
        return str(user_dir)
