"""Dual 2D CAD Schematic and 3D Isometric Extrusion Blueprint Inspector View."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QUrl, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.exporters.pdf_exporter import export_part_to_pdf
from modules.parts_manager.geometry import geometry_from_dict
from moduslot.core.logger import get_logger
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus
from moduslot.ui.icons import get_icon_manager

_logger = get_logger("modules.parts_manager.view")

ISOMETRIC_ELEV_DEG = 32.0
ISOMETRIC_AZIM_DEG = -60.0

VIEW_MODE_2D = "2d"
VIEW_MODE_3D = "3d"
VIEW_MODE_SPLIT = "split"

PASSIVE_LAYER4_TEXT = "Passive component — no active Layer 4 sensors or solenoid switches."

LAYER1_TABLE_HEADERS: list[str] = [
    "Width",
    "Length",
    "Thickness",
    "Sweep Angle",
    "Boundary Vertices",
    "Friction (μ)",
    "Material / Texture",
]


def _make_section_header(title: str, parent: QWidget) -> QLabel:
    label = QLabel(title, parent)
    font = QFont()
    font.setPointSize(9)
    font.setBold(True)
    label.setFont(font)
    return label


def _make_hairline_divider(parent: QWidget) -> QFrame:
    divider = QFrame(parent)
    divider.setFrameShape(QFrame.Shape.HLine)
    divider.setFrameShadow(QFrame.Shadow.Plain)
    divider.setFixedHeight(1)
    return divider


def _make_spec_table(headers: list[str], parent: QWidget) -> QTableWidget:
    table = QTableWidget(0, len(headers), parent)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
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


@dataclass(frozen=True)
class BlueprintThemePalette:
    """Resolved ``QColor`` palette derived dynamically from ``ThemeManager`` design tokens."""

    canvas_bg: QColor
    surface_bg: QColor
    roadbed_fill: QColor
    border_subtle: QColor
    grid_line: QColor
    text_primary: QColor
    text_secondary: QColor
    hull_outline: QColor
    accent_electric: QColor
    port_accent: QColor
    sensor_accent: QColor
    switch_accent: QColor
    slot_centerline: QColor
    conductor_rail: QColor
    recessed_floor: QColor
    groove_dark: QColor
    roadbed_bottom_3d: QColor
    roadbed_side_3d: QColor
    roadbed_top_3d: QColor

    @classmethod
    def from_tokens(cls, tokens: dict[str, str]) -> BlueprintThemePalette:
        """Build a full 2D/3D canvas palette from a ``ThemeManager`` token dictionary."""
        canvas_bg = QColor(tokens["bg_canvas"])
        surface_bg = QColor(tokens["bg_surface"])
        roadbed_fill = QColor(tokens["bg_card"])
        border_subtle = QColor(tokens["border_subtle"])
        text_primary = QColor(tokens["text_primary"])
        text_secondary = QColor(tokens["text_secondary"])
        hull_outline = QColor(tokens["border_focused"])
        accent_electric = QColor(tokens["accent_electric"])
        port_accent = QColor(tokens["accent_warning"])
        sensor_accent = QColor(tokens["accent_success"])
        switch_accent = QColor(tokens["accent_danger"])

        grid_line = QColor(border_subtle)
        grid_line.setAlpha(140)

        is_light_surface = roadbed_fill.lightness() >= 128
        if is_light_surface:
            conductor_rail = QColor("#64748B")
            slot_centerline = QColor(text_secondary)
            groove_dark = QColor("#334155")
            roadbed_bottom_3d = roadbed_fill.darker(120)
            roadbed_side_3d = roadbed_fill.darker(110)
        else:
            conductor_rail = QColor("#E5E7EB")
            slot_centerline = QColor("#D1D5DB")
            groove_dark = canvas_bg.darker(140) if canvas_bg.lightness() > 0 else QColor("#050811")
            roadbed_bottom_3d = (
                surface_bg.darker(125) if surface_bg.lightness() > 0 else QColor("#0A0A0A")
            )
            roadbed_side_3d = (
                roadbed_fill.darker(120) if roadbed_fill.lightness() > 0 else QColor("#141414")
            )

        roadbed_top_3d = QColor(roadbed_fill)
        roadbed_top_3d.setAlpha(216)

        return cls(
            canvas_bg=canvas_bg,
            surface_bg=surface_bg,
            roadbed_fill=roadbed_fill,
            border_subtle=border_subtle,
            grid_line=grid_line,
            text_primary=text_primary,
            text_secondary=text_secondary,
            hull_outline=hull_outline,
            accent_electric=accent_electric,
            port_accent=port_accent,
            sensor_accent=sensor_accent,
            switch_accent=switch_accent,
            slot_centerline=slot_centerline,
            conductor_rail=conductor_rail,
            recessed_floor=QColor(hull_outline),
            groove_dark=groove_dark,
            roadbed_bottom_3d=roadbed_bottom_3d,
            roadbed_side_3d=roadbed_side_3d,
            roadbed_top_3d=roadbed_top_3d,
        )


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


def _polyline_to_path(
    points: list[tuple[float, float]],
    transform: Callable[[float, float], QPointF],
) -> QPainterPath:
    """Compile a sequence of 2D coordinates into a single continuous ``QPainterPath``."""
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(transform(*points[0]))
    for x, y in points[1:]:
        path.lineTo(transform(x, y))
    return path


def _build_rumble_curb_segments(
    part: dict[str, Any],
    *,
    num_segments: int = 12,
) -> list[tuple[list[tuple[float, float]], str]]:
    """Build alternating colored rumble-strip curb quads along an outer perimeter arc."""
    surface = part.get("surface")
    if not isinstance(surface, dict):
        return []
    curbs = surface.get("integrated_curbs")
    if not isinstance(curbs, dict) or curbs.get("type") != "rumble_strip":
        return []

    center_raw = curbs.get("center")
    if isinstance(center_raw, dict):
        cx = float(center_raw.get("x", 0.0))
        cy = float(center_raw.get("y", 0.0))
    else:
        cx = 0.0
        cy = float(surface.get("straight_length_mm", 0.0))

    outer_r = float(curbs.get("outer_radius_mm", surface.get("turn_radius_outer_mm", 0.0)))
    width_mm = float(curbs.get("width_mm", 0.0))
    if outer_r <= 0.0 or width_mm <= 0.0:
        return []
    inner_r = max(0.0, outer_r - width_mm)

    start_deg = float(curbs.get("start_angle_deg", 0.0))
    sweep_deg = float(curbs.get("sweep_angle_deg", curbs.get("span_angle_deg", 180.0)))
    raw_colors = curbs.get("colors")
    colors = (
        [str(c) for c in raw_colors if str(c).strip()]
        if isinstance(raw_colors, list) and raw_colors
        else ["#EF4444", "#FFFFFF"]
    )

    segments: list[tuple[list[tuple[float, float]], str]] = []
    sub_steps = 3
    for idx in range(num_segments):
        a0 = math.radians(start_deg + sweep_deg * idx / num_segments)
        a1 = math.radians(start_deg + sweep_deg * (idx + 1) / num_segments)
        outer_arc = [
            (
                cx + outer_r * math.cos(a0 + (a1 - a0) * k / sub_steps),
                cy + outer_r * math.sin(a0 + (a1 - a0) * k / sub_steps),
            )
            for k in range(sub_steps + 1)
        ]
        inner_arc = [
            (
                cx + inner_r * math.cos(a1 - (a1 - a0) * k / sub_steps),
                cy + inner_r * math.sin(a1 - (a1 - a0) * k / sub_steps),
            )
            for k in range(sub_steps + 1)
        ]
        segments.append((outer_arc + inner_arc, colors[idx % len(colors)]))
    return segments


class Blueprint2DCanvas(QWidget):
    """2D Technical CAD Schematic canvas matching Fig 1 of the Technical Blueprint."""

    def __init__(
        self,
        parent: QWidget | None = None,
        theme_tokens: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Blueprint2DCanvas")
        self.setMinimumSize(240, 240)
        self._part: dict[str, Any] | None = None
        tokens = theme_tokens if theme_tokens is not None else get_theme_manager().get_tokens()
        self._palette = BlueprintThemePalette.from_tokens(tokens)

    @property
    def part(self) -> dict[str, Any] | None:
        """Return the currently rendered part definition."""
        return self._part

    @property
    def theme_palette(self) -> BlueprintThemePalette:
        """Return the active resolved ``BlueprintThemePalette``."""
        return self._palette

    def apply_theme_tokens(self, tokens: dict[str, str]) -> None:
        """Update canvas colors from ``ThemeManager`` tokens and trigger repaint."""
        self._palette = BlueprintThemePalette.from_tokens(tokens)
        self.update()

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Assign the active part and trigger a repaint."""
        self._part = part
        self.update()

    def make_rail_pen(self) -> QPen:
        """Create the full-opacity solid pen used for straight, arc, and Bézier conductor rails."""
        color = QColor(self._palette.conductor_rail)
        color.setAlpha(255)
        return QPen(
            color,
            1.5,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def make_slot_pen(self) -> QPen:
        """Create the full-opacity dashed pen used for guide slot centerlines."""
        color = QColor(self._palette.slot_centerline)
        color.setAlpha(255)
        return QPen(
            color,
            1.5,
            Qt.PenStyle.DashLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def build_slot_paths(
        self,
        slot: dict[str, Any],
        to_screen: Callable[[float, float], QPointF],
    ) -> tuple[QPainterPath, QPainterPath, QPainterPath]:
        """Build unified ``QPainterPath`` objects for ``(center, left_rail, right_rail)``."""
        center, left_rail, right_rail = _sample_slot_curves(slot)
        if not center:
            return QPainterPath(), QPainterPath(), QPainterPath()
        return (
            _polyline_to_path(center, to_screen),
            _polyline_to_path(left_rail, to_screen),
            _polyline_to_path(right_rail, to_screen),
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        pal = self._palette
        painter.fillRect(rect, pal.canvas_bg)

        # Outer card border
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(pal.border_subtle, 1.0))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        if self._part is None:
            painter.setPen(pal.text_secondary)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "Select a part to render 2D CAD Schematic",
            )
            painter.end()
            return

        poly_pts = _extract_polygon_points(self._part)
        if len(poly_pts) < 3:
            painter.setPen(pal.text_secondary)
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
        painter.setBrush(QBrush(pal.roadbed_fill))
        painter.setPen(QPen(pal.hull_outline, 2.0))
        painter.drawPolygon(qpoly)

        # Layer 1b: Optional integrated safety rumble curbs along outer turnaround arc
        self._draw_integrated_curbs_2d(painter, to_screen)

        # Layer 3: Conductor rails & dashed slot centerlines
        # Clear brush before stroking open paths so curved/Bézier paths never chord-fill.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rail_pen = self.make_rail_pen()
        slot_pen = self.make_slot_pen()
        for slot in self._part.get("slots", []):
            if not isinstance(slot, dict):
                continue
            slot_path, left_path, right_path = self.build_slot_paths(slot, to_screen)
            if slot_path.isEmpty():
                continue

            painter.setPen(rail_pen)
            painter.drawPath(left_path)
            painter.drawPath(right_path)

            painter.setPen(slot_pen)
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
            painter.setPen(QPen(pal.port_accent, 2.8))
            painter.drawLine(face_start, face_end)

            # Outward normal arrow
            origin_pt = to_screen(px, py)
            tip_pt = to_screen(px + nx * arrow_len_mm, py + ny * arrow_len_mm)
            painter.setPen(QPen(pal.port_accent, 2.0))
            painter.drawLine(origin_pt, tip_pt)
            self._draw_arrowhead(painter, origin_pt, tip_pt, pal.port_accent)

            # Port badge
            port_id = str(port.get("port_id", ""))
            badge_center = to_screen(
                px + nx * (arrow_len_mm + 14.0),
                py + ny * (arrow_len_mm + 14.0),
            )
            self._draw_badge(painter, badge_center, port_id)

            # Circular terminal pin markers
            painter.setBrush(QBrush(pal.port_accent))
            painter.setPen(QPen(pal.canvas_bg, 1.0))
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
            painter.setBrush(QBrush(pal.sensor_accent))
            painter.setPen(QPen(pal.canvas_bg, 1.0))
            for sensor in interaction.get("sensors", []):
                if isinstance(sensor, dict) and isinstance(sensor.get("position"), dict):
                    sp = sensor["position"]
                    s_pt = to_screen(float(sp.get("x", 0.0)), float(sp.get("y", 0.0)))
                    painter.drawEllipse(s_pt, 4.5, 4.5)

            painter.setBrush(QBrush(pal.switch_accent))
            painter.setPen(QPen(pal.canvas_bg, 1.0))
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
        painter.setPen(pal.text_primary)
        painter.drawText(
            QRectF(rect.left() + 8, rect.top() + 6, rect.width() - 16, 20),
            Qt.AlignmentFlag.AlignCenter,
            f"{brand.upper()} {part_num} — {name}",
        )

        caption_font = QFont()
        caption_font.setPointSize(8)
        painter.setFont(caption_font)
        painter.setPen(pal.text_secondary)
        painter.drawText(
            QRectF(rect.left() + 8, rect.bottom() - 22, rect.width() - 16, 18),
            Qt.AlignmentFlag.AlignCenter,
            "FIG 1. TOP-DOWN 2D TECHNICAL CAD SCHEMATIC (MM)",
        )
        painter.end()

    def _draw_integrated_curbs_2d(
        self,
        painter: QPainter,
        to_screen: Callable[[float, float], QPointF],
    ) -> None:
        """Render optional Layer 1 integrated rumble-strip curbs along an outer perimeter arc."""
        if self._part is None:
            return
        for quad_xy, hex_color in _build_rumble_curb_segments(self._part):
            qpoly = QPolygonF([to_screen(x, y) for x, y in quad_xy])
            painter.setBrush(QBrush(QColor(hex_color)))
            painter.setPen(QPen(self._palette.hull_outline, 0.8))
            painter.drawPolygon(qpoly)

    def _draw_grid_and_axes(
        self,
        painter: QPainter,
        plot_rect: QRectF,
        min_x: float,
        max_x: float,
        min_y: float,
        max_y: float,
        to_screen: Callable[[float, float], QPointF],
    ) -> None:
        pal = self._palette
        span = max(max_x - min_x, max_y - min_y)
        step = 50.0 if span <= 500.0 else 100.0

        grid_pen = QPen(pal.grid_line, 0.8)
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
                painter.setPen(pal.text_secondary)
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
                painter.setPen(pal.text_secondary)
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
        pal = self._palette
        font = QFont()
        font.setPointSize(7)
        font.setBold(True)
        painter.setFont(font)
        w = max(42.0, len(text) * 6.5 + 10.0)
        h = 16.0
        box = QRectF(center.x() - w / 2.0, center.y() - h / 2.0, w, h)
        painter.setBrush(QBrush(pal.surface_bg))
        painter.setPen(QPen(pal.hull_outline, 1.0))
        painter.drawRoundedRect(box, 3.0, 3.0)
        painter.setPen(pal.text_primary)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Blueprint3DCanvas(QWidget):
    """3D Isometric Extrusion canvas (elev=32°, azim=-60°) matching Fig 2 of Blueprint."""

    def __init__(
        self,
        parent: QWidget | None = None,
        theme_tokens: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Blueprint3DCanvas")
        self.setMinimumSize(240, 240)
        self._part: dict[str, Any] | None = None
        tokens = theme_tokens if theme_tokens is not None else get_theme_manager().get_tokens()
        self._palette = BlueprintThemePalette.from_tokens(tokens)

    @property
    def part(self) -> dict[str, Any] | None:
        """Return the currently rendered part definition."""
        return self._part

    @property
    def theme_palette(self) -> BlueprintThemePalette:
        """Return the active resolved ``BlueprintThemePalette``."""
        return self._palette

    def apply_theme_tokens(self, tokens: dict[str, str]) -> None:
        """Update canvas colors from ``ThemeManager`` tokens and trigger repaint."""
        self._palette = BlueprintThemePalette.from_tokens(tokens)
        self.update()

    def set_part(self, part: dict[str, Any] | None) -> None:
        """Assign the active part and trigger a repaint."""
        self._part = part
        self.update()

    def make_floor_pen(self) -> QPen:
        """Create the full-opacity dashed pen for recessed slot channel floors."""
        color = QColor(self._palette.recessed_floor)
        color.setAlpha(255)
        return QPen(
            color,
            1.2,
            Qt.PenStyle.DashLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def make_groove_pen(self) -> QPen:
        """Create the full-opacity solid pen for the surface slot mouth groove."""
        color = QColor(self._palette.groove_dark)
        color.setAlpha(255)
        return QPen(
            color,
            2.4,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def make_rail_pen(self) -> QPen:
        """Create the full-opacity solid pen for extruded metallic conductor rails."""
        color = QColor(self._palette.conductor_rail)
        color.setAlpha(255)
        return QPen(
            color,
            1.6,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def build_extrusion_geometry(self, part: dict[str, Any]) -> dict[str, Any] | None:
        """Build 3D roadbed vertices, side quads, and per-slot extruded polylines."""
        poly_pts = _extract_polygon_points(part)
        if len(poly_pts) < 3:
            return None

        surface = part.get("surface", {})
        thickness = float(surface.get("thickness_mm", 8.0)) if isinstance(surface, dict) else 8.0
        z_visual = thickness * 2.2

        bottom_vertices = [(x, y, 0.0) for x, y in poly_pts]
        top_vertices = [(x, y, z_visual) for x, y in poly_pts]
        side_quads: list[list[tuple[float, float, float]]] = []
        n_pts = len(poly_pts)
        for idx in range(n_pts):
            x0, y0 = poly_pts[idx]
            x1, y1 = poly_pts[(idx + 1) % n_pts]
            side_quads.append(
                [
                    (x0, y0, 0.0),
                    (x1, y1, 0.0),
                    (x1, y1, z_visual),
                    (x0, y0, z_visual),
                ]
            )

        slots_3d: list[dict[str, Any]] = []
        for slot in part.get("slots", []):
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
            slots_3d.append(
                {
                    "slot_id": str(slot.get("slot_id", "")),
                    "floor": [(x, y, z_floor) for x, y in center],
                    "groove": [(x, y, z_visual + 0.2) for x, y in center],
                    "left_rail": [(x, y, z_visual + 0.35) for x, y in left_rail],
                    "right_rail": [(x, y, z_visual + 0.35) for x, y in right_rail],
                }
            )

        return {
            "thickness_mm": thickness,
            "z_visual": z_visual,
            "bottom_vertices": bottom_vertices,
            "top_vertices": top_vertices,
            "side_quads": side_quads,
            "slots": slots_3d,
        }

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        pal = self._palette
        painter.fillRect(rect, pal.canvas_bg)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(pal.border_subtle, 1.0))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        if self._part is None:
            painter.setPen(pal.text_secondary)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "Select a part to render 3D Isometric Extrusion",
            )
            painter.end()
            return

        extrusion = self.build_extrusion_geometry(self._part)
        if extrusion is None:
            painter.setPen(pal.text_secondary)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Invalid Layer 1 Boundary")
            painter.end()
            return

        thickness = float(extrusion["thickness_mm"])
        z_visual = float(extrusion["z_visual"])
        bottom_vertices: list[tuple[float, float, float]] = extrusion["bottom_vertices"]
        top_vertices: list[tuple[float, float, float]] = extrusion["top_vertices"]

        projected_all: list[tuple[float, float]] = [
            _project_isometric(x, y, z) for x, y, z in (*bottom_vertices, *top_vertices)
        ]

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

        def polyline_3d_to_path(pts: list[tuple[float, float, float]]) -> QPainterPath:
            path = QPainterPath()
            if not pts:
                return path
            path.moveTo(project_pt(*pts[0]))
            for vx, vy, vz in pts[1:]:
                path.lineTo(project_pt(vx, vy, vz))
            return path

        # 1. Bottom roadbed face (Z = 0)
        bot_poly = QPolygonF([project_pt(*v) for v in bottom_vertices])
        painter.setBrush(QBrush(pal.roadbed_bottom_3d))
        painter.setPen(QPen(pal.border_subtle, 0.8))
        painter.drawPolygon(bot_poly)

        # 2. Perimeter side-wall bevels (Z = 0 to Z = z_visual)
        painter.setBrush(QBrush(pal.roadbed_side_3d))
        painter.setPen(QPen(pal.hull_outline, 0.7))
        for quad_verts in extrusion["side_quads"]:
            painter.drawPolygon(QPolygonF([project_pt(*v) for v in quad_verts]))

        # 3. Translucent top roadbed face (Z = z_visual)
        top_poly = QPolygonF([project_pt(*v) for v in top_vertices])
        painter.setBrush(QBrush(pal.roadbed_top_3d))
        painter.setPen(QPen(pal.hull_outline, 1.6))
        painter.drawPolygon(top_poly)

        # 3b. Optional integrated safety rumble curbs on top face (Z = z_visual)
        for quad_xy, hex_color in _build_rumble_curb_segments(self._part):
            curb_poly = QPolygonF([project_pt(x, y, z_visual) for x, y in quad_xy])
            curb_color = QColor(hex_color)
            curb_color.setAlpha(220)
            painter.setBrush(QBrush(curb_color))
            painter.setPen(QPen(pal.hull_outline, 0.6))
            painter.drawPolygon(curb_poly)

        # 4. Recessed slot depth floors, surface groove & extruded metallic rails
        # Clear brush before stroking open 3D paths so curved/Bézier slots never wash out.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        floor_pen = self.make_floor_pen()
        groove_pen = self.make_groove_pen()
        rail_pen = self.make_rail_pen()

        for slot_geom in extrusion["slots"]:
            painter.setPen(floor_pen)
            painter.drawPath(polyline_3d_to_path(slot_geom["floor"]))

            painter.setPen(groove_pen)
            painter.drawPath(polyline_3d_to_path(slot_geom["groove"]))

            painter.setPen(rail_pen)
            painter.drawPath(polyline_3d_to_path(slot_geom["left_rail"]))
            painter.drawPath(polyline_3d_to_path(slot_geom["right_rail"]))

        # 5. Port normal indicators on extruded face
        painter.setPen(QPen(pal.port_accent, 2.0))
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
        painter.setPen(pal.text_primary)
        painter.drawText(
            QRectF(rect.left() + 8, rect.top() + 6, rect.width() - 16, 20),
            Qt.AlignmentFlag.AlignCenter,
            f"3D ISOMETRIC EXTRUSION — {brand.upper()} {part_num} (H={thickness:.1f} mm)",
        )

        caption_font = QFont()
        caption_font.setPointSize(8)
        painter.setFont(caption_font)
        painter.setPen(pal.text_secondary)
        painter.drawText(
            QRectF(rect.left() + 8, rect.bottom() - 22, rect.width() - 16, 18),
            Qt.AlignmentFlag.AlignCenter,
            f"FIG 2. 3D ISOMETRIC EXTRUSION (ELEV {int(ISOMETRIC_ELEV_DEG)}°, "
            f"AZIM {int(ISOMETRIC_AZIM_DEG)}°)",
        )
        painter.end()


class PartsManagerView(BaseView):
    """Universal Parts Catalog navigation tree and dual 2D/3D technical blueprint inspector."""

    view_mode_changed = Signal(str)

    def __init__(
        self,
        engine: PartsManagerEngine,
        dock: PartsSpecificationsDock | None = None,
        event_bus: EventBus | None = None,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("PartsManagerView")
        self._parts_engine = engine
        self._event_bus = event_bus
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._dock = (
            dock
            if dock is not None
            else PartsSpecificationsDock(self, theme_manager=self._theme_manager)
        )
        self._view_mode = VIEW_MODE_SPLIT
        self._selected_part: dict[str, Any] | None = None

        self._build_ui()
        self._build_ribbon_actions()
        self._dock.jump_to_schematics_requested.connect(self.scroll_to_schematics)
        self._dock.jump_to_layer_requested.connect(self.scroll_to_layer)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self.apply_theme(self._theme_manager.current_color_mode)

    @property
    def view_mode(self) -> str:
        """Return the active blueprint canvas mode (``'2d'``, ``'3d'``, or ``'split'``)."""
        return self._view_mode

    @property
    def dock(self) -> PartsSpecificationsDock:
        """Return the Four-Layer Technical Specifications dock widget."""
        return self._dock

    @property
    def theme_manager(self) -> ThemeManager:
        """Return the ``ThemeManager`` driving this view's palette."""
        return self._theme_manager

    @Slot(str, str)
    def _on_theme_changed(self, _style: str, color_mode: str) -> None:
        if not shiboken6.isValid(self):
            return
        self.apply_theme(color_mode)

    def apply_theme(self, theme_name: str | None = None) -> None:
        """Apply design tokens from ``ThemeManager`` to canvases, layer headers, and dock."""
        tokens = self._theme_manager.get_tokens(theme_name)
        if shiboken6.isValid(self.canvas_2d):
            self.canvas_2d.apply_theme_tokens(tokens)
        if shiboken6.isValid(self.canvas_3d):
            self.canvas_3d.apply_theme_tokens(tokens)
        if shiboken6.isValid(self._dock):
            self._dock.apply_theme_tokens(tokens)

        accent = tokens["border_focused"]
        header_qss = (
            f"color: {accent}; border-left: 3px solid {accent}; "
            "padding-left: 8px; background: transparent;"
        )
        for header in self._spec_section_headers:
            if shiboken6.isValid(header):
                header.setStyleSheet(header_qss)

        divider_qss = f"background-color: {tokens['border_subtle']}; border: none;"
        for divider in self._section_dividers:
            if shiboken6.isValid(divider):
                divider.setStyleSheet(divider_qss)

        if shiboken6.isValid(self.layer4_passive_badge):
            self.layer4_passive_badge.setStyleSheet(
                f"background-color: {tokens['bg_card']}; "
                f"color: {tokens['accent_success']}; "
                f"border: 1px solid {tokens['accent_success']}; "
                "border-radius: 4px; padding: 8px 10px;"
            )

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
        nav_layout = QVBoxLayout(nav_panel)
        nav_layout.setContentsMargins(8, 8, 8, 8)
        nav_layout.setSpacing(6)

        header_label = QLabel("Parts Catalog", nav_panel)
        header_font = QFont()
        header_font.setPointSize(10)
        header_font.setBold(True)
        header_label.setFont(header_font)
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

        self.system_filter = QComboBox(nav_panel)
        self.system_filter.addItem("All Systems")
        self.system_filter.currentTextChanged.connect(self._apply_filters)

        filter_row.addWidget(self.brand_filter)
        filter_row.addWidget(self.scale_filter)
        nav_layout.addLayout(filter_row)

        filter_row_2 = QHBoxLayout()
        filter_row_2.setSpacing(4)
        filter_row_2.addWidget(self.category_filter)
        filter_row_2.addWidget(self.system_filter)
        nav_layout.addLayout(filter_row_2)

        self.catalog_tree = QTreeWidget(nav_panel)
        self.catalog_tree.setObjectName("CatalogTree")
        self.catalog_tree.setHeaderHidden(True)
        self.catalog_tree.currentItemChanged.connect(self._on_tree_item_changed)
        nav_layout.addWidget(self.catalog_tree, 1)

        self.catalog_count_label = QLabel("0 parts", nav_panel)
        self.catalog_count_label.setProperty("role", "secondary")
        count_font = QFont()
        count_font.setPointSize(8)
        self.catalog_count_label.setFont(count_font)
        nav_layout.addWidget(self.catalog_count_label)

        # Central scrollable workspace: 2D/3D Schematics + Four-Layer Specification tables
        self.central_scroll_area = QScrollArea(self.main_splitter)
        self.central_scroll_area.setObjectName("BlueprintCentralScrollArea")
        self.central_scroll_area.setWidgetResizable(True)
        self.central_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.central_scroll_area.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.central_scroll_content = QWidget(self.central_scroll_area)
        self.central_scroll_content.setObjectName("BlueprintCanvasPanel")
        self.central_scroll_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        canvas_layout = QVBoxLayout(self.central_scroll_content)
        canvas_layout.setContentsMargins(16, 12, 16, 24)
        canvas_layout.setSpacing(16)

        # Top Section: Dual 2D / 3D schematics (view mode controlled via top toolbar)
        self.schematics_section = QWidget(self.central_scroll_content)
        self.schematics_section.setObjectName("SchematicsSection")
        schematics_layout = QVBoxLayout(self.schematics_section)
        schematics_layout.setContentsMargins(0, 0, 0, 0)
        schematics_layout.setSpacing(0)

        initial_tokens = self._theme_manager.get_tokens()
        self.blueprint_splitter = QSplitter(Qt.Orientation.Horizontal, self.schematics_section)
        self.blueprint_splitter.setMinimumHeight(400)
        self.canvas_2d = Blueprint2DCanvas(self.blueprint_splitter, theme_tokens=initial_tokens)
        self.canvas_3d = Blueprint3DCanvas(self.blueprint_splitter, theme_tokens=initial_tokens)
        self.blueprint_splitter.addWidget(self.canvas_2d)
        self.blueprint_splitter.addWidget(self.canvas_3d)
        self.blueprint_splitter.setSizes([500, 500])

        schematics_layout.addWidget(self.blueprint_splitter, 1)
        canvas_layout.addWidget(self.schematics_section)

        self._section_dividers: list[QFrame] = []

        # Layer 1: Surface & Boundary
        div1 = _make_hairline_divider(self.central_scroll_content)
        self._section_dividers.append(div1)
        canvas_layout.addWidget(div1)

        self.layer1_section = QWidget(self.central_scroll_content)
        self.layer1_section.setObjectName("Layer1Section")
        l1_layout = QVBoxLayout(self.layer1_section)
        l1_layout.setContentsMargins(0, 4, 0, 4)
        l1_layout.setSpacing(8)
        self.layer1_header = _make_section_header(
            "LAYER 1: SURFACE & BOUNDARY",
            self.layer1_section,
        )
        l1_layout.addWidget(self.layer1_header)
        self.layer1_table = _make_spec_table(LAYER1_TABLE_HEADERS, self.layer1_section)
        self.layer1_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._fit_layer1_table_height()
        l1_layout.addWidget(self.layer1_table)
        self.layer1_inherited_label = QLabel("", self.layer1_section)
        self.layer1_inherited_label.setObjectName("Layer1InheritedDefaultsLabel")
        self.layer1_inherited_label.setWordWrap(True)
        self.layer1_inherited_label.setProperty("role", "secondary")
        self.layer1_inherited_label.hide()
        l1_layout.addWidget(self.layer1_inherited_label)
        canvas_layout.addWidget(self.layer1_section)

        # Layer 2: Connection Ports & Terminals
        div2 = _make_hairline_divider(self.central_scroll_content)
        self._section_dividers.append(div2)
        canvas_layout.addWidget(div2)

        self.layer2_section = QWidget(self.central_scroll_content)
        self.layer2_section.setObjectName("Layer2Section")
        l2_layout = QVBoxLayout(self.layer2_section)
        l2_layout.setContentsMargins(0, 4, 0, 4)
        l2_layout.setSpacing(8)
        self.layer2_header = _make_section_header(
            "LAYER 2: CONNECTION PORTS & TERMINALS",
            self.layer2_section,
        )
        l2_layout.addWidget(self.layer2_header)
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
            self.layer2_section,
        )
        self.layer2_table.setMinimumHeight(140)
        l2_layout.addWidget(self.layer2_table)
        self.layer2_inherited_label = QLabel("", self.layer2_section)
        self.layer2_inherited_label.setObjectName("Layer2InheritedElectricalLabel")
        self.layer2_inherited_label.setWordWrap(True)
        self.layer2_inherited_label.setProperty("role", "secondary")
        self.layer2_inherited_label.hide()
        l2_layout.addWidget(self.layer2_inherited_label)
        canvas_layout.addWidget(self.layer2_section)

        # Layer 3: Procedural Guide Slots
        div3 = _make_hairline_divider(self.central_scroll_content)
        self._section_dividers.append(div3)
        canvas_layout.addWidget(div3)

        self.layer3_section = QWidget(self.central_scroll_content)
        self.layer3_section.setObjectName("Layer3Section")
        l3_layout = QVBoxLayout(self.layer3_section)
        l3_layout.setContentsMargins(0, 4, 0, 4)
        l3_layout.setSpacing(8)
        self.layer3_header = _make_section_header(
            "LAYER 3: PROCEDURAL GUIDE SLOTS",
            self.layer3_section,
        )
        l3_layout.addWidget(self.layer3_header)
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
            self.layer3_section,
        )
        self.layer3_table.setMinimumHeight(140)
        l3_layout.addWidget(self.layer3_table)
        canvas_layout.addWidget(self.layer3_section)

        # Layer 4: Interaction & Logic
        div4 = _make_hairline_divider(self.central_scroll_content)
        self._section_dividers.append(div4)
        canvas_layout.addWidget(div4)

        self.layer4_section = QWidget(self.central_scroll_content)
        self.layer4_section.setObjectName("Layer4Section")
        l4_layout = QVBoxLayout(self.layer4_section)
        l4_layout.setContentsMargins(0, 4, 0, 4)
        l4_layout.setSpacing(8)
        self.layer4_header = _make_section_header(
            "LAYER 4: INTERACTION & LOGIC",
            self.layer4_section,
        )
        l4_layout.addWidget(self.layer4_header)
        self.layer4_passive_badge = QLabel(PASSIVE_LAYER4_TEXT, self.layer4_section)
        self.layer4_passive_badge.setWordWrap(True)
        l4_layout.addWidget(self.layer4_passive_badge)
        self.layer4_table = _make_spec_table(
            ["Element", "ID", "Details"],
            self.layer4_section,
        )
        self.layer4_table.setMinimumHeight(130)
        self.layer4_table.hide()
        l4_layout.addWidget(self.layer4_table)
        canvas_layout.addWidget(self.layer4_section)

        canvas_layout.addStretch(1)
        self.central_scroll_area.setWidget(self.central_scroll_content)

        self._spec_section_headers: list[QLabel] = [
            self.layer1_header,
            self.layer2_header,
            self.layer3_header,
            self.layer4_header,
        ]
        self._layer_sections: dict[int, QWidget] = {
            1: self.layer1_section,
            2: self.layer2_section,
            3: self.layer3_section,
            4: self.layer4_section,
        }

        self.main_splitter.addWidget(nav_panel)
        self.main_splitter.addWidget(self.central_scroll_area)
        self.main_splitter.setSizes([280, 900])
        root_layout.addWidget(self.main_splitter)

    def _build_ribbon_actions(self) -> None:
        from PySide6.QtGui import QActionGroup

        self.view_mode_action_group = QActionGroup(self)
        self.view_mode_action_group.setExclusive(True)

        self.action_view_2d = QAction("2D Schematic", self)
        self.action_view_2d.setCheckable(True)
        self.action_view_2d.setToolTip("Switch to 2D Blueprint Schematic View")
        self.action_view_2d.setProperty("sf_icon_name", "view_2d")
        self.action_view_2d.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_2D))
        self.view_mode_action_group.addAction(self.action_view_2d)

        self.action_view_3d = QAction("3D Isometric", self)
        self.action_view_3d.setCheckable(True)
        self.action_view_3d.setToolTip("Switch to 3D Isometric View")
        self.action_view_3d.setProperty("sf_icon_name", "view_3d")
        self.action_view_3d.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_3D))
        self.view_mode_action_group.addAction(self.action_view_3d)

        self.action_view_split = QAction("Split View", self)
        self.action_view_split.setCheckable(True)
        self.action_view_split.setChecked(True)
        self.action_view_split.setToolTip("Switch to Side-by-Side 2D & 3D Split View")
        self.action_view_split.setProperty("sf_icon_name", "view_split")
        self.action_view_split.triggered.connect(lambda: self.set_view_mode(VIEW_MODE_SPLIT))
        self.view_mode_action_group.addAction(self.action_view_split)

        self.action_reload_catalog = QAction("Reload Catalog", self)
        self.action_reload_catalog.setShortcut(QKeySequence("Ctrl+R"))
        self.action_reload_catalog.setProperty("sf_icon_name", "reload_catalog")
        self.action_reload_catalog.triggered.connect(self.reload_catalog)

        self.action_validate_part = QAction("Validate Schema", self)
        self.action_validate_part.setProperty("sf_icon_name", "validate_schema")
        self.action_validate_part.triggered.connect(self.validate_selected_part)

        self.action_export_part = QAction("Export as ModuSlot part...", self)
        self.action_export_part.setProperty("sf_icon_name", "file_export")
        self.action_export_part.triggered.connect(self.export_selected_part_sheet)
        self.action_export_sheet = self.action_export_part

        self.action_export_pdf = QAction("Export as PDF...", self)
        self.action_export_pdf.setProperty("sf_icon_name", "file_export")
        self.action_export_pdf.triggered.connect(lambda: self.export_selected_part_pdf())

        self.action_open_user_folder = QAction("Open User Catalog Folder", self)
        self.action_open_user_folder.setProperty("sf_icon_name", "file_open")
        self.action_open_user_folder.triggered.connect(self.open_user_catalog_folder)
        self.action_open_user_catalog = self.action_open_user_folder
        self._apply_ribbon_icons()
        get_icon_manager().icons_updated.connect(self._apply_ribbon_icons)

    def _apply_ribbon_icons(self) -> None:
        if not shiboken6.isValid(self):
            return
        icon_mgr = get_icon_manager()
        self.action_view_2d.setIcon(icon_mgr.get_icon("view_2d"))
        self.action_view_3d.setIcon(icon_mgr.get_icon("view_3d"))
        self.action_view_split.setIcon(icon_mgr.get_icon("view_split"))
        self.action_reload_catalog.setIcon(icon_mgr.get_icon("reload_catalog"))
        self.action_validate_part.setIcon(icon_mgr.get_icon("validate_schema"))
        self.action_export_part.setIcon(icon_mgr.get_icon("file_export"))
        self.action_export_pdf.setIcon(icon_mgr.get_icon("file_export"))
        self.action_open_user_folder.setIcon(icon_mgr.get_icon("file_open"))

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
        self.action_view_2d.setChecked(normalized == VIEW_MODE_2D)
        self.action_view_3d.setChecked(normalized == VIEW_MODE_3D)
        self.action_view_split.setChecked(normalized == VIEW_MODE_SPLIT)

        self.canvas_2d.setVisible(normalized in {VIEW_MODE_2D, VIEW_MODE_SPLIT})
        self.canvas_3d.setVisible(normalized in {VIEW_MODE_3D, VIEW_MODE_SPLIT})
        self.view_mode_changed.emit(normalized)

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
        self._sync_combo(self.system_filter, "All Systems", facets["systems"])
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

        system = self.system_filter.currentText()
        if system and system != "All Systems":
            criteria["system"] = system

        parts = self._parts_engine.get_catalog(criteria or None)
        set_criteria = {k: v for k, v in criteria.items() if k != "category"}
        sets = [] if "category" in criteria else self._parts_engine.get_sets(set_criteria or None)
        self._populate_tree(parts, sets)

    @staticmethod
    def _make_brand_pill_icon(hex_color: str) -> QIcon:
        """Render a crisp rounded brand color pill icon for top-level catalog tree items."""
        pix = QPixmap(16, 12)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(hex_color)
        if not color.isValid():
            color = QColor("#0284C7")
        painter.setBrush(QBrush(color))
        painter.setPen(QPen(color.darker(130), 1.0))
        painter.drawRoundedRect(QRectF(1.0, 1.0, 14.0, 10.0), 4.0, 4.0)
        painter.end()
        return QIcon(pix)

    @staticmethod
    def _resolve_tree_system_label(item: dict[str, Any], brand_name: str) -> str:
        resolved_sys = item.get("resolved_system")
        if isinstance(resolved_sys, dict) and resolved_sys.get("name"):
            return str(resolved_sys["name"])
        if item.get("system_id"):
            return str(item["system_id"])
        raw_scales = item.get("scales")
        if isinstance(raw_scales, list) and raw_scales:
            scale_str = ", ".join(str(s).strip() for s in raw_scales if str(s).strip())
        else:
            scale_str = str(item.get("scale", "Standard")).strip() or "Standard"
        return f"{brand_name} ({scale_str})"

    def _populate_tree(
        self,
        parts: list[dict[str, Any]],
        sets: list[dict[str, Any]] | None = None,
    ) -> None:
        self.catalog_tree.blockSignals(True)
        self.catalog_tree.clear()

        registered_brands = self._parts_engine.get_brands()
        registered_by_id = {str(b["brand_id"]).lower(): b for b in registered_brands}
        registered_by_name = {str(b["name"]).strip().lower(): b for b in registered_brands}

        def resolve_brand(item: dict[str, Any]) -> tuple[str, str] | None:
            resolved_brand = item.get("resolved_brand")
            if isinstance(resolved_brand, dict) and resolved_brand.get("name"):
                ui_pres = resolved_brand.get("ui_presentation", {})
                color = (
                    str(ui_pres["brand_color_primary"])
                    if isinstance(ui_pres, dict) and ui_pres.get("brand_color_primary")
                    else "#0284C7"
                )
                return str(resolved_brand["name"]), color

            if registered_brands:
                raw_bid = str(item.get("brand_id", "")).strip().lower()
                raw_bname = str(item.get("brand", "")).strip().lower()
                matched = registered_by_id.get(raw_bid) or registered_by_name.get(raw_bname)
                if matched is None:
                    return None
                ui_pres = matched.get("ui_presentation", {})
                color = (
                    str(ui_pres["brand_color_primary"])
                    if isinstance(ui_pres, dict) and ui_pres.get("brand_color_primary")
                    else "#0284C7"
                )
                return str(matched["name"]), color

            return str(item.get("brand", "Unknown")), "#0284C7"

        hierarchy: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {}
        sets_hierarchy: dict[str, dict[str, list[dict[str, Any]]]] = {}
        brand_colors: dict[str, str] = {}
        displayed_parts_count = 0

        for part in parts:
            resolved = resolve_brand(part)
            if resolved is None:
                continue
            brand, primary_color = resolved
            brand_colors[brand] = primary_color
            category = str(part.get("category", "Uncategorized"))
            system_label = self._resolve_tree_system_label(part, brand)
            hierarchy.setdefault(brand, {}).setdefault(system_label, {}).setdefault(
                category, []
            ).append(part)
            displayed_parts_count += 1

        for track_set in sets or []:
            resolved = resolve_brand(track_set)
            if resolved is None:
                continue
            brand, primary_color = resolved
            brand_colors[brand] = primary_color
            system_label = self._resolve_tree_system_label(track_set, brand)
            sets_hierarchy.setdefault(brand, {}).setdefault(system_label, []).append(track_set)
            hierarchy.setdefault(brand, {}).setdefault(system_label, {})

        first_leaf: QTreeWidgetItem | None = None
        for brand in sorted(hierarchy.keys()):
            brand_item = QTreeWidgetItem([brand])
            primary_color = brand_colors.get(brand, "#0284C7")
            brand_item.setIcon(0, self._make_brand_pill_icon(primary_color))
            brand_item.setData(0, Qt.ItemDataRole.UserRole + 1, primary_color)
            brand_item.setData(0, Qt.ItemDataRole.UserRole + 2, "brand")
            self.catalog_tree.addTopLevelItem(brand_item)
            for system_label in sorted(hierarchy[brand].keys()):
                system_item = QTreeWidgetItem([system_label])
                system_item.setData(0, Qt.ItemDataRole.UserRole + 2, "system")
                brand_item.addChild(system_item)
                for category in sorted(hierarchy[brand][system_label].keys()):
                    cat_item = QTreeWidgetItem([category])
                    cat_item.setData(0, Qt.ItemDataRole.UserRole + 2, "category")
                    system_item.addChild(cat_item)
                    for part in hierarchy[brand][system_label][category]:
                        part_num = str(part.get("part_number", part.get("id", "")))
                        name = str(part.get("name", part_num))
                        is_user = part.get("origin") == "user"
                        origin_tag = " [ User ]" if is_user else ""
                        leaf = QTreeWidgetItem([f"{part_num} — {name}{origin_tag}"])
                        leaf.setData(0, Qt.ItemDataRole.UserRole, str(part["id"]))
                        leaf.setData(0, Qt.ItemDataRole.UserRole + 2, "part")
                        leaf.setData(
                            0,
                            Qt.ItemDataRole.UserRole + 3,
                            "user" if is_user else "bundled",
                        )
                        leaf.setData(0, Qt.ItemDataRole.UserRole + 4, part_num)
                        leaf.setData(
                            0,
                            Qt.ItemDataRole.UserRole + 5,
                            str(part.get("system_id") or ""),
                        )
                        leaf.setData(
                            0,
                            Qt.ItemDataRole.UserRole + 6,
                            str(part.get("catalog_sku") or ""),
                        )
                        if is_user:
                            leaf.setToolTip(0, "User-Defined Track Part")
                        cat_item.addChild(leaf)
                        if first_leaf is None:
                            first_leaf = leaf
                for track_set in sets_hierarchy.get(brand, {}).get(system_label, []):
                    set_name = str(
                        track_set.get("name", track_set.get("set_number", track_set.get("id", "")))
                    )
                    is_user_set = track_set.get("origin") == "user"
                    set_origin_tag = " [ User ]" if is_user_set else ""
                    set_leaf = QTreeWidgetItem([f"Set: {set_name}{set_origin_tag}"])
                    set_leaf.setData(0, Qt.ItemDataRole.UserRole, f"set:{track_set['id']}")
                    set_leaf.setData(0, Qt.ItemDataRole.UserRole + 2, "set")
                    set_leaf.setData(
                        0,
                        Qt.ItemDataRole.UserRole + 3,
                        "user" if is_user_set else "bundled",
                    )
                    if is_user_set:
                        set_leaf.setToolTip(0, "User-Defined Track Set")
                    system_item.addChild(set_leaf)

        self.catalog_tree.expandAll()
        self.catalog_tree.blockSignals(False)
        self.catalog_count_label.setText(f"{displayed_parts_count} parts")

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
            if part_id.startswith("set:"):
                track_set = self._parts_engine.get_set(part_id[4:])
                if track_set is not None and shiboken6.isValid(self._dock):
                    self._dock.set_part(track_set)
                return
            self._parts_engine.select_part(part_id)

    def _find_tree_item_by_sku(
        self,
        target_sku: str,
        target_system: str,
    ) -> QTreeWidgetItem | None:
        """Locate a catalog tree leaf matching ``target_sku`` and optional ``target_system``."""
        exact_match: QTreeWidgetItem | None = None
        sku_match: QTreeWidgetItem | None = None
        fallback_match: QTreeWidgetItem | None = None

        iterator = QTreeWidgetItemIterator(self.catalog_tree)
        while iterator.value() is not None:
            item = iterator.value()
            iterator += 1
            if item.data(0, Qt.ItemDataRole.UserRole + 2) != "part":
                continue

            item_id = str(item.data(0, Qt.ItemDataRole.UserRole) or "").strip().lower()
            item_pn = str(item.data(0, Qt.ItemDataRole.UserRole + 4) or "").strip().lower()
            item_sys = str(item.data(0, Qt.ItemDataRole.UserRole + 5) or "").strip().lower()
            item_sku = str(item.data(0, Qt.ItemDataRole.UserRole + 6) or "").strip().lower()

            matches_exact = target_sku in {item_id, item_pn}
            matches_sku = bool(item_sku) and target_sku == item_sku
            if not matches_exact and not matches_sku:
                continue

            system_matches = not target_system or item_sys == target_system
            if system_matches:
                if matches_exact:
                    exact_match = item
                    break
                if sku_match is None:
                    sku_match = item
            elif not item_sys and fallback_match is None:
                fallback_match = item

        return exact_match or sku_match or fallback_match

    def _clear_catalog_filters(self) -> bool:
        """Reset all catalog search/facet filters if any are active.

        Returns:
            True if at least one filter was modified and the tree was repopulated.
        """
        changed = False
        if self.search_input.text().strip():
            self.search_input.blockSignals(True)
            self.search_input.clear()
            self.search_input.blockSignals(False)
            changed = True

        for combo in (
            self.brand_filter,
            self.scale_filter,
            self.category_filter,
            self.system_filter,
        ):
            if combo.currentIndex() != 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(0)
                combo.blockSignals(False)
                changed = True

        if changed:
            self._apply_filters()
        return changed

    def select_part_by_sku(
        self,
        part_number: str,
        system_id: str | None = None,
    ) -> bool:
        """Programmatically locate, select, and inspect a part in the catalog tree.

        Args:
            part_number: SKU or part identifier (e.g. ``'C8201'``, ``'C8205'``).
            system_id: Optional system identifier (e.g. ``'scalextric_sport_132'``)
                for disambiguation.

        Returns:
            True if the part was found and selected, False otherwise.
        """
        target_sku = str(part_number).strip().lower()
        target_system = str(system_id).strip().lower() if system_id else ""
        if not target_sku:
            _logger.warning("Cannot inspect part with empty part_number.")
            return False

        matched = self._find_tree_item_by_sku(target_sku, target_system)
        if matched is None and self._clear_catalog_filters():
            matched = self._find_tree_item_by_sku(target_sku, target_system)

        if matched is None:
            _logger.warning(
                "Requested part %r (system_id=%r) not found in Parts Manager catalog.",
                part_number,
                system_id,
            )
            return False

        parent = matched.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()

        already_current = self.catalog_tree.currentItem() is matched
        self.catalog_tree.setCurrentItem(matched)
        self.catalog_tree.scrollToItem(matched)

        part_id = str(matched.data(0, Qt.ItemDataRole.UserRole) or "")
        if part_id and (
            already_current
            or self._selected_part is None
            or str(self._selected_part.get("id", "")) != part_id
        ):
            self._parts_engine.select_part(part_id)

        self.scroll_to_schematics()
        return True

    def _scroll_to_widget(self, target: QWidget) -> None:
        """Scroll ``central_scroll_area`` so ``target`` aligns near the top of the viewport."""
        vbar = self.central_scroll_area.verticalScrollBar()
        pos_in_content = target.mapTo(self.central_scroll_content, QPoint(0, 0))
        target_y = max(vbar.minimum(), min(pos_in_content.y(), vbar.maximum()))
        vbar.setValue(target_y)

    @Slot()
    def scroll_to_schematics(self) -> None:
        """Scroll the central blueprint canvas to the top 2D/3D Schematics section."""
        self.central_scroll_area.verticalScrollBar().setValue(0)

    @Slot(int)
    def scroll_to_layer(self, layer_num: int) -> None:
        """Scroll the central blueprint canvas to Technical Specification Layer 1–4."""
        target = self._layer_sections.get(layer_num)
        if target is None:
            msg = f"Unsupported specification layer: {layer_num!r} (expected 1..4)"
            raise ValueError(msg)
        self._scroll_to_widget(target)

    def _clear_spec_layers(self) -> None:
        """Reset Layers 1–4 specification tables to their empty state."""
        self.layer1_table.setRowCount(0)
        self._fit_layer1_table_height()
        self.layer1_inherited_label.setText("")
        self.layer1_inherited_label.hide()
        self.layer2_header.setText("LAYER 2: CONNECTION PORTS & TERMINALS")
        self.layer2_table.setRowCount(0)
        self.layer2_inherited_label.setText("")
        self.layer2_inherited_label.hide()
        self.layer3_header.setText("LAYER 3: PROCEDURAL GUIDE SLOTS")
        self.layer3_table.setRowCount(0)
        self.layer4_table.setRowCount(0)
        self.layer4_table.hide()
        self.layer4_passive_badge.show()

    def _fit_layer1_table_height(self) -> None:
        """Size the Layer 1 table compactly to fit its rows without vertical scrolling."""
        header_h = max(
            self.layer1_table.horizontalHeader().sizeHint().height(),
            self.layer1_table.horizontalHeader().height(),
            28,
        )
        row_count = self.layer1_table.rowCount()
        if row_count == 0:
            rows_h = 34
        else:
            self.layer1_table.resizeRowsToContents()
            rows_h = sum(max(self.layer1_table.rowHeight(r), 30) for r in range(row_count))
        frame = self.layer1_table.frameWidth() * 2
        total_h = header_h + rows_h + frame + 4
        self.layer1_table.setFixedHeight(total_h)

    @staticmethod
    def _format_layer1_surface_row(surface: dict[str, Any]) -> list[str]:
        """Format a single Layer 1 surface definition into 7 horizontal table cell values."""
        finish = surface.get("finish", {})
        if not isinstance(finish, dict):
            finish = {}

        width_mm = float(surface.get("width_mm", surface.get("track_width_mm", 0.0)))
        sweep_angle = surface.get("sweep_angle_deg")
        has_sweep = sweep_angle is not None and float(sweep_angle) != 0.0
        if has_sweep:
            length_str = "—"
            sweep_str = f"{float(sweep_angle):.1f}°"
        else:
            raw_length = surface.get("length_mm")
            length_val = float(raw_length) if raw_length is not None else 0.0
            length_str = f"{length_val:.1f} mm" if length_val > 0.0 else "—"
            sweep_str = "—"

        thickness_mm = float(surface.get("thickness_mm", surface.get("track_thickness_mm", 8.0)))
        poly = surface.get("boundary_polygon", [])
        vertex_count = len(poly) if isinstance(poly, list) else 0
        material = str(finish.get("material", "ABS-Polymer"))
        texture = str(finish.get("texture", "textured_asphalt"))
        grip = float(
            finish.get(
                "friction_coefficient",
                finish.get("grip_coefficient", surface.get("friction_coefficient", 0.85)),
            )
        )

        return [
            f"{width_mm:.1f} mm",
            length_str,
            f"{thickness_mm:.1f} mm",
            sweep_str,
            f"{vertex_count} vertices",
            f"{grip:.2f}",
            f"{material} / {texture}",
        ]

    def _populate_layer1(self, part: dict[str, Any]) -> None:
        surfaces: list[dict[str, Any]] = []
        raw_surfaces = part.get("surfaces")
        if isinstance(raw_surfaces, list) and raw_surfaces:
            surfaces.extend(item for item in raw_surfaces if isinstance(item, dict))
        else:
            primary = part.get("surface", {})
            if not isinstance(primary, dict):
                primary = {}
            surfaces.append(primary)
            sub_sections = primary.get("sub_sections")
            if isinstance(sub_sections, list):
                surfaces.extend(item for item in sub_sections if isinstance(item, dict))

        self.layer1_table.setRowCount(len(surfaces))
        for row_idx, surf in enumerate(surfaces):
            row_values = self._format_layer1_surface_row(surf)
            for col_idx, text in enumerate(row_values):
                self.layer1_table.setItem(row_idx, col_idx, QTableWidgetItem(text))
        self._fit_layer1_table_height()

        resolved_sys = part.get("resolved_system")
        baseline = part.get("electrical_baseline")
        if isinstance(resolved_sys, dict) and isinstance(baseline, dict):
            sys_name = str(resolved_sys.get("name", part.get("system_id", "")))
            r_rail = baseline.get("linear_rail_resistance_ohms_per_m")
            r_joint = baseline.get("joint_contact_resistance_ohms")
            self.layer1_inherited_label.setText(
                f"Inherited from {sys_name}: "
                f"R_rail = {float(r_rail):.3g} Ω/m, R_joint = {float(r_joint):.3g} Ω"
                if r_rail is not None and r_joint is not None
                else f"Inherited tooling defaults from {sys_name}"
            )
            self.layer1_inherited_label.show()
        else:
            self.layer1_inherited_label.setText("")
            self.layer1_inherited_label.hide()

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

        resolved_sys = part.get("resolved_system")
        baseline = part.get("electrical_baseline")
        if isinstance(resolved_sys, dict) and isinstance(baseline, dict):
            sys_name = str(resolved_sys.get("name", part.get("system_id", "")))
            r_joint = baseline.get("joint_contact_resistance_ohms")
            if r_joint is not None:
                self.layer2_inherited_label.setText(
                    f"Joint Contact Resistance (Inherited from {sys_name}): "
                    f"R_joint = {float(r_joint):.3g} Ω"
                )
                self.layer2_inherited_label.show()
            else:
                self.layer2_inherited_label.hide()
        else:
            self.layer2_inherited_label.setText("")
            self.layer2_inherited_label.hide()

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

        electrical = part.get("electrical")
        has_power_feed = isinstance(electrical, dict) and bool(electrical.get("is_power_feed"))

        if not sensors and not switches and not has_power_feed:
            self.layer4_passive_badge.show()
            self.layer4_table.setRowCount(0)
            self.layer4_table.hide()
            return

        self.layer4_passive_badge.hide()
        self.layer4_table.show()

        entries: list[tuple[str, str, str]] = []
        if has_power_feed and isinstance(electrical, dict):
            feed_type = str(electrical.get("feed_type") or "unknown")
            elec_parts: list[str] = [f"feed={feed_type}"]
            if electrical.get("supply_voltage_v") is not None:
                elec_parts.append(f"{float(electrical['supply_voltage_v']):.1f} V")
            if electrical.get("max_current_a") is not None:
                elec_parts.append(f"max {float(electrical['max_current_a']):.1f} A")
            telemetry = electrical.get("telemetry_support")
            if isinstance(telemetry, list) and telemetry:
                elec_parts.append(f"telemetry: {', '.join(str(t) for t in telemetry)}")
            entries.append(("Power Feed", feed_type, "; ".join(elec_parts)))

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

    @Slot(dict)
    def display_part(self, part: dict[str, Any] | None) -> None:
        """Render ``part`` across blueprint canvases, Layers 1–4 tables, and the dock."""
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.canvas_2d):
            return
        self._selected_part = part
        self.canvas_2d.set_part(part)
        self.canvas_3d.set_part(part)
        if part is None:
            self._clear_spec_layers()
        else:
            self._populate_layer1(part)
            self._populate_layer2(part)
            self._populate_layer3(part)
            self._populate_layer4(part)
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

    def open_user_catalog_folder(self) -> str:
        """Ensure ``~/.moduslot/catalog/`` exists and open it in the system file manager."""
        catalog_dir = self._parts_engine.ensure_user_catalog_directories()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(catalog_dir)))
        return str(catalog_dir)

    def open_user_parts_folder(self) -> str:
        """Backward-compatible alias opening the user catalog overlay directory."""
        return self.open_user_catalog_folder()

    def export_selected_part_sheet(self) -> str | None:
        """Export the selected part's technical specification sheet as JSON."""
        if self._selected_part is None:
            if self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "Export Sheet",
                    "Select a part before exporting a specification sheet.",
                    "warning",
                )
            return None

        import json

        from moduslot.core import paths

        part_id = str(self._selected_part.get("id", "part")).replace(":", "_")
        export_dir = paths.get_documents_dir() / "parts_sheets"
        export_dir.mkdir(parents=True, exist_ok=True)
        target = export_dir / f"{part_id}.sheet.json"
        target.write_text(json.dumps(self._selected_part, indent=2), encoding="utf-8")
        if self._event_bus is not None:
            self._event_bus.toast_requested.emit(
                "Export Sheet",
                f"Exported specification sheet to {target.name}.",
                "success",
            )
        return str(target)

    def export_selected_part_pdf(self, output_path: Path | str | None = None) -> str | None:
        """Export the currently selected part to a single-page vector PDF datasheet."""
        if self._selected_part is None:
            if self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "Export PDF",
                    "Select a part before exporting to PDF.",
                    "warning",
                )
            return None

        target: Path
        if output_path is not None:
            target = Path(output_path)
        else:
            sku = str(
                self._selected_part.get("catalog_sku")
                or self._selected_part.get("part_number")
                or self._selected_part.get("id", "part")
            ).replace(":", "_")
            safe_name = "".join(
                ch if ch.isalnum() or ch in {"-", "_"} else "_"
                for ch in str(self._selected_part.get("name", "part"))
            ).strip("_")
            default_name = f"{sku}_{safe_name}.pdf" if safe_name else f"{sku}.pdf"
            selected_file, _ = QFileDialog.getSaveFileName(
                self,
                "Export Part as PDF",
                default_name,
                "PDF Files (*.pdf)",
            )
            if not selected_file:
                return None
            target = Path(selected_file)

        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")

        ok = export_part_to_pdf(self._selected_part, target)
        if not ok:
            if self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "Export PDF",
                    f"Failed to export PDF to {target.name}.",
                    "error",
                )
            return None

        if self._event_bus is not None:
            self._event_bus.toast_requested.emit(
                "Export PDF",
                f"Exported part datasheet to {target.name}.",
                "success",
            )
        return str(target)
