"""Single-page vector PDF technical datasheet exporter for Universal Track Parts."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
    QPolygonF,
)

from modules.parts_manager.geometry import geometry_from_dict
from modules.parts_manager.validator import (
    TrackPart,
    format_scales,
    format_system_types,
    normalize_part_metadata,
)

_PDF_DPI = 150

# Clean print-optimized palette (crisp vector lines on white paper)
_COLOR_BG = QColor("#FFFFFF")
_COLOR_HEADER_BG = QColor("#0F172A")
_COLOR_HEADER_TEXT = QColor("#FFFFFF")
_COLOR_HEADER_SUB = QColor("#CBD5E1")
_COLOR_ACCENT = QColor("#0284C7")
_COLOR_TEXT = QColor("#0F172A")
_COLOR_MUTED = QColor("#475569")
_COLOR_BORDER = QColor("#CBD5E1")
_COLOR_TABLE_HEADER_BG = QColor("#F1F5F9")
_COLOR_TABLE_ALT_BG = QColor("#F8FAFC")
_COLOR_ROADBED_FILL = QColor("#E2E8F0")
_COLOR_ROADBED_EDGE = QColor("#1E293B")
_COLOR_RAIL = QColor("#334155")
_COLOR_SLOT = QColor("#64748B")
_COLOR_PORT = QColor("#D97706")
_COLOR_SENSOR = QColor("#16A34A")
_COLOR_SWITCH = QColor("#DC2626")


def _sample_slot_polylines(
    slot: dict[str, Any],
    num_samples: int = 48,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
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


def _compute_slot_length(slot: dict[str, Any]) -> float:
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


def _draw_section_heading(
    painter: QPainter,
    x: float,
    y: float,
    width: float,
    title: str,
) -> float:
    """Draw a compact section heading bar and return the next Y cursor."""
    bar_h = 26.0
    painter.fillRect(QRectF(x, y, 5.0, bar_h - 4.0), _COLOR_ACCENT)

    font = QFont("Sans", 9)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(_COLOR_TEXT)
    painter.drawText(
        QRectF(x + 12.0, y, width - 12.0, bar_h),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        title,
    )

    painter.setPen(QPen(_COLOR_BORDER, 1.0))
    painter.drawLine(QPointF(x, y + bar_h), QPointF(x + width, y + bar_h))
    return y + bar_h + 6.0


def _draw_table(
    painter: QPainter,
    x: float,
    y: float,
    width: float,
    headers: list[str],
    col_weights: list[float],
    rows: list[list[str]],
    *,
    max_rows: int = 8,
) -> float:
    """Draw a clean vector table and return the next Y cursor."""
    total_weight = sum(col_weights) or 1.0
    col_widths = [width * (w / total_weight) for w in col_weights]
    header_h = 24.0
    row_h = 22.0

    # Header row
    painter.fillRect(QRectF(x, y, width, header_h), _COLOR_TABLE_HEADER_BG)
    painter.setPen(QPen(_COLOR_BORDER, 0.8))
    painter.drawRect(QRectF(x, y, width, header_h))

    h_font = QFont("Sans", 7)
    h_font.setBold(True)
    painter.setFont(h_font)
    painter.setPen(_COLOR_TEXT)
    cx = x
    for text, cw in zip(headers, col_widths, strict=True):
        painter.drawText(
            QRectF(cx + 6.0, y, cw - 12.0, header_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        cx += cw
    y += header_h

    r_font = QFont("Sans", 7)
    painter.setFont(r_font)

    display_rows = rows[:max_rows]
    if not display_rows:
        painter.setPen(_COLOR_MUTED)
        painter.drawRect(QRectF(x, y, width, row_h))
        painter.drawText(
            QRectF(x + 6.0, y, width - 12.0, row_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "—",
        )
        return y + row_h + 10.0

    for row_idx, row in enumerate(display_rows):
        if row_idx % 2 == 1:
            painter.fillRect(QRectF(x, y, width, row_h), _COLOR_TABLE_ALT_BG)
        painter.setPen(QPen(_COLOR_BORDER, 0.6))
        painter.drawRect(QRectF(x, y, width, row_h))
        painter.setPen(_COLOR_TEXT)
        cx = x
        for cell, cw in zip(row, col_widths, strict=True):
            painter.drawText(
                QRectF(cx + 6.0, y, cw - 12.0, row_h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                cell,
            )
            cx += cw
        y += row_h

    if len(rows) > max_rows:
        extra = len(rows) - max_rows
        painter.setPen(_COLOR_MUTED)
        painter.drawText(
            QRectF(x + 6.0, y, width - 12.0, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"... and {extra} additional row(s) omitted to fit single-page datasheet.",
        )
        y += 18.0

    return y + 10.0


def _draw_2d_blueprint(
    painter: QPainter,
    box: QRectF,
    part: dict[str, Any],
) -> None:
    """Render a crisp 2D top-down CAD schematic vector diagram inside ``box``."""
    painter.fillRect(box, _COLOR_TABLE_ALT_BG)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(_COLOR_BORDER, 1.2))
    painter.drawRect(box)

    surface = part.get("surface", {})
    raw_poly = surface.get("boundary_polygon", []) if isinstance(surface, dict) else []
    poly_pts = [
        (float(v["x"]), float(v["y"]))
        for v in raw_poly
        if isinstance(v, dict) and "x" in v and "y" in v
    ]
    if len(poly_pts) < 3:
        painter.setPen(_COLOR_MUTED)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "No valid 2D boundary polygon")
        return

    xs = [p[0] for p in poly_pts]
    ys = [p[1] for p in poly_pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 20.0)
    span_y = max(max_y - min_y, 20.0)
    pad_mm = max(span_x, span_y) * 0.16

    w_min_x, w_max_x = min_x - pad_mm, max_x + pad_mm
    w_min_y, w_max_y = min_y - pad_mm, max_y + pad_mm

    inner = box.adjusted(26.0, 22.0, -26.0, -26.0)
    scale = min(inner.width() / (w_max_x - w_min_x), inner.height() / (w_max_y - w_min_y))
    cx_w = 0.5 * (w_min_x + w_max_x)
    cy_w = 0.5 * (w_min_y + w_max_y)
    cx_s = inner.center().x()
    cy_s = inner.center().y()

    def to_pdf(wx: float, wy: float) -> QPointF:
        return QPointF(cx_s + (wx - cx_w) * scale, cy_s - (wy - cy_w) * scale)

    # Layer 1: Roadbed polygon
    painter.setBrush(QBrush(_COLOR_ROADBED_FILL))
    painter.setPen(QPen(_COLOR_ROADBED_EDGE, 1.8))
    painter.drawPolygon(QPolygonF([to_pdf(x, y) for x, y in poly_pts]))

    # Layer 3: Conductor rails & dashed slot centerlines
    painter.setBrush(Qt.BrushStyle.NoBrush)
    rail_pen = QPen(_COLOR_RAIL, 1.2, Qt.PenStyle.SolidLine)
    slot_pen = QPen(_COLOR_SLOT, 1.1, Qt.PenStyle.DashLine)

    def make_path(pts: list[tuple[float, float]]) -> QPainterPath:
        path = QPainterPath()
        if pts:
            path.moveTo(to_pdf(*pts[0]))
            for px, py in pts[1:]:
                path.lineTo(to_pdf(px, py))
        return path

    for slot in part.get("slots", []):
        if not isinstance(slot, dict):
            continue
        center, left_r, right_r = _sample_slot_polylines(slot)
        if not center:
            continue
        painter.setPen(rail_pen)
        painter.drawPath(make_path(left_r))
        painter.drawPath(make_path(right_r))
        painter.setPen(slot_pen)
        painter.drawPath(make_path(center))

    # Layer 2: Ports & outward normals
    arrow_len = max(18.0, min(42.0, max(span_x, span_y) * 0.12))
    badge_font = QFont("Sans", 6)
    badge_font.setBold(True)
    for port in part.get("ports", []):
        if not isinstance(port, dict):
            continue
        pos = port.get("position", {})
        nrm = port.get("normal", {})
        if not isinstance(pos, dict) or not isinstance(nrm, dict):
            continue
        px, py = float(pos.get("x", 0.0)), float(pos.get("y", 0.0))
        nx, ny = float(nrm.get("dx", 0.0)), float(nrm.get("dy", 0.0))
        width_mm = float(port.get("width_mm", 0.0))
        tx, ty = -ny, nx
        half_w = 0.5 * width_mm

        painter.setPen(QPen(_COLOR_PORT, 2.2))
        painter.drawLine(
            to_pdf(px - tx * half_w, py - ty * half_w),
            to_pdf(px + tx * half_w, py + ty * half_w),
        )
        p0 = to_pdf(px, py)
        p1 = to_pdf(px + nx * arrow_len, py + ny * arrow_len)
        painter.setPen(QPen(_COLOR_PORT, 1.6))
        painter.drawLine(p0, p1)

        # Arrowhead
        dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
        dist = math.hypot(dx, dy)
        if dist > 1e-6:
            ux, uy = dx / dist, dy / dist
            sz = 6.0
            painter.setBrush(QBrush(_COLOR_PORT))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(
                QPolygonF(
                    [
                        p1,
                        QPointF(p1.x() - ux * sz - uy * sz * 0.5, p1.y() - uy * sz + ux * sz * 0.5),
                        QPointF(p1.x() - ux * sz + uy * sz * 0.5, p1.y() - uy * sz - ux * sz * 0.5),
                    ]
                )
            )

        # Port ID label
        port_id = str(port.get("port_id", ""))
        if port_id:
            lbl_pt = to_pdf(px + nx * (arrow_len + 12.0), py + ny * (arrow_len + 12.0))
            painter.setFont(badge_font)
            painter.setPen(_COLOR_TEXT)
            painter.drawText(
                QRectF(lbl_pt.x() - 32.0, lbl_pt.y() - 9.0, 64.0, 18.0),
                Qt.AlignmentFlag.AlignCenter,
                port_id,
            )

        # Terminal dots
        painter.setBrush(QBrush(_COLOR_PORT))
        painter.setPen(QPen(_COLOR_BG, 0.8))
        for term in port.get("terminals", []):
            if isinstance(term, dict) and isinstance(term.get("position"), dict):
                tpos = term["position"]
                painter.drawEllipse(
                    to_pdf(float(tpos.get("x", 0.0)), float(tpos.get("y", 0.0))),
                    3.2,
                    3.2,
                )

    # Layer 4: Sensors & Switches
    interaction = part.get("interaction", {})
    if isinstance(interaction, dict):
        painter.setBrush(QBrush(_COLOR_SENSOR))
        painter.setPen(QPen(_COLOR_BG, 0.8))
        for sensor in interaction.get("sensors", []):
            if isinstance(sensor, dict) and isinstance(sensor.get("position"), dict):
                sp = sensor["position"]
                painter.drawEllipse(
                    to_pdf(float(sp.get("x", 0.0)), float(sp.get("y", 0.0))),
                    4.2,
                    4.2,
                )

        painter.setBrush(QBrush(_COLOR_SWITCH))
        painter.setPen(QPen(_COLOR_BG, 0.8))
        for switch in interaction.get("switches", []):
            if isinstance(switch, dict) and isinstance(switch.get("pivot_position"), dict):
                pp = switch["pivot_position"]
                pt = to_pdf(float(pp.get("x", 0.0)), float(pp.get("y", 0.0)))
                painter.drawPolygon(
                    QPolygonF(
                        [
                            QPointF(pt.x(), pt.y() - 5.0),
                            QPointF(pt.x() + 5.0, pt.y()),
                            QPointF(pt.x(), pt.y() + 5.0),
                            QPointF(pt.x() - 5.0, pt.y()),
                        ]
                    )
                )

    # Caption
    cap_font = QFont("Sans", 7)
    painter.setFont(cap_font)
    painter.setPen(_COLOR_MUTED)
    painter.drawText(
        QRectF(box.left() + 8.0, box.bottom() - 20.0, box.width() - 16.0, 16.0),
        Qt.AlignmentFlag.AlignCenter,
        "FIG 1. TOP-DOWN 2D TECHNICAL CAD SCHEMATIC (MM)",
    )


def export_part_to_pdf(part: TrackPart | dict[str, Any], output_path: Path | str) -> bool:
    """Export a single-page vector technical PDF datasheet for ``part`` to ``output_path``."""
    if isinstance(part, TrackPart):
        part_dict = part.to_dict()
    elif isinstance(part, dict):
        part_dict = normalize_part_metadata(part)
    else:
        return False

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    writer = QPdfWriter(str(target))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Portrait)
    writer.setPageMargins(QMarginsF(12.0, 12.0, 12.0, 12.0), QPageLayout.Unit.Millimeter)
    writer.setResolution(_PDF_DPI)

    resolved_brand_raw = part_dict.get("resolved_brand")
    if isinstance(resolved_brand_raw, dict) and resolved_brand_raw.get("name"):
        brand = str(resolved_brand_raw["name"])
    else:
        brand = str(part_dict.get("brand", "Unknown"))
    sku = str(
        part_dict.get("catalog_sku")
        or part_dict.get("part_number")
        or part_dict.get("set_number")
        or part_dict.get("id", "PART")
    )
    name = str(part_dict.get("name", sku))
    writer.setTitle(f"{brand} {sku} — {name}")
    writer.setCreator("SlotForge Parts Manager")

    painter = QPainter()
    if not painter.begin(writer):
        return False

    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        page_w = float(writer.width())
        page_h = float(writer.height())
        painter.fillRect(QRectF(0.0, 0.0, page_w, page_h), _COLOR_BG)

        margin_x = 12.0
        content_w = page_w - 2.0 * margin_x
        cursor_y = 8.0

        # 1. Header Banner
        banner_h = 104.0
        painter.fillRect(QRectF(margin_x, cursor_y, content_w, banner_h), _COLOR_HEADER_BG)
        painter.fillRect(QRectF(margin_x, cursor_y + banner_h - 4.0, content_w, 4.0), _COLOR_ACCENT)

        title_font = QFont("Sans", 13)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(_COLOR_HEADER_TEXT)
        painter.drawText(
            QRectF(margin_x + 16.0, cursor_y + 8.0, content_w - 32.0, 28.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"{brand} {sku} — {name}",
        )

        scales_str = format_scales(part_dict)
        systems_str = format_system_types(part_dict)
        category = str(part_dict.get("category", "Uncategorized"))
        revision = str(part_dict.get("schema_version", "2.5"))
        meta_font = QFont("Sans", 8)
        painter.setFont(meta_font)
        painter.setPen(_COLOR_HEADER_SUB)
        painter.drawText(
            QRectF(margin_x + 16.0, cursor_y + 38.0, content_w - 32.0, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            (
                f"SKU: {sku}   |   Brand: {brand}   |   Scales: {scales_str}   |   "
                f"Systems: {systems_str}   |   Category: {category}   |   Spec: {revision}"
            ),
        )

        # v2.5 Tier 1 Corporate Brand Entity & Tier 2 System Standard subtitle line
        resolved_brand = part_dict.get("resolved_brand")
        resolved_system = part_dict.get("resolved_system")
        sub_parts: list[str] = []
        if isinstance(resolved_brand, dict):
            company = str(resolved_brand.get("company_name") or resolved_brand.get("name", ""))
            website = str(resolved_brand.get("website") or "")
            if company and website:
                sub_parts.append(f"{company} ({website})")
            elif company:
                sub_parts.append(company)
        sys_id = part_dict.get("system_id")
        if isinstance(resolved_system, dict) and resolved_system.get("name"):
            sys_title = str(resolved_system["name"])
            if sys_id:
                sub_parts.append(f"System: {sys_title} [{sys_id}]")
            else:
                sub_parts.append(f"System: {sys_title}")
        elif sys_id:
            sub_parts.append(f"System: {sys_id}")

        if sub_parts:
            sub_font = QFont("Sans", 7)
            painter.setFont(sub_font)
            painter.setPen(_COLOR_HEADER_SUB)
            painter.drawText(
                QRectF(margin_x + 16.0, cursor_y + 64.0, content_w - 32.0, 22.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "   •   ".join(sub_parts),
            )
        cursor_y += banner_h + 12.0

        # 2. Visual Blueprint (2D CAD Schematic)
        blueprint_h = 324.0
        _draw_2d_blueprint(painter, QRectF(margin_x, cursor_y, content_w, blueprint_h), part_dict)
        cursor_y += blueprint_h + 14.0

        # 3. Layer 1: Dimensions & Surface Summary
        cursor_y = _draw_section_heading(
            painter, margin_x, cursor_y, content_w, "LAYER 1: DIMENSIONS & SURFACE SUMMARY"
        )
        surface = part_dict.get("surface", {})
        if not isinstance(surface, dict):
            surface = {}
        finish = surface.get("finish", {})
        if not isinstance(finish, dict):
            finish = {}
        width_mm = float(surface.get("width_mm", surface.get("track_width_mm", 0.0)))
        sweep = surface.get("sweep_angle_deg")
        has_sweep = sweep is not None and float(sweep) != 0.0
        length_raw = surface.get("length_mm")
        length_str = "—" if has_sweep else (f"{float(length_raw):.1f} mm" if length_raw else "—")
        sweep_str = f"{float(sweep):.1f}°" if has_sweep else "—"
        thickness_mm = float(surface.get("thickness_mm", 8.0))
        vertices = (
            len(surface.get("boundary_polygon", []))
            if isinstance(surface.get("boundary_polygon"), list)
            else 0
        )
        grip = float(finish.get("grip_coefficient", 0.85))
        material = (
            f"{finish.get('material', 'ABS-Polymer')} / {finish.get('texture', 'textured_asphalt')}"
        )

        cursor_y = _draw_table(
            painter,
            margin_x,
            cursor_y,
            content_w,
            [
                "Width",
                "Length",
                "Thickness",
                "Sweep",
                "Vertices",
                "Friction (μ)",
                "Material / Texture",
            ],
            [1.0, 1.0, 1.0, 0.9, 1.0, 1.0, 2.2],
            [
                [
                    f"{width_mm:.1f} mm",
                    length_str,
                    f"{thickness_mm:.1f} mm",
                    sweep_str,
                    str(vertices),
                    f"{grip:.2f}",
                    material,
                ]
            ],
            max_rows=2,
        )

        # 4. Layer 2: Connection Ports Table
        ports = part_dict.get("ports", [])
        if not isinstance(ports, list):
            ports = []
        cursor_y = _draw_section_heading(
            painter,
            margin_x,
            cursor_y,
            content_w,
            f"LAYER 2: CONNECTION PORTS ({len(ports)} PORTS)",
        )
        port_rows: list[list[str]] = []
        for port in ports:
            if not isinstance(port, dict):
                continue
            pos = port.get("position", {}) if isinstance(port.get("position"), dict) else {}
            nrm = port.get("normal", {}) if isinstance(port.get("normal"), dict) else {}
            px, py = float(pos.get("x", 0.0)), float(pos.get("y", 0.0))
            pz = float(pos.get("z", 0.0))
            nx, ny = float(nrm.get("dx", 0.0)), float(nrm.get("dy", 0.0))
            terms = port.get("terminals", [])
            term_count = len(terms) if isinstance(terms, list) else 0
            port_rows.append(
                [
                    str(port.get("port_id", "")),
                    f"({px:.1f}, {py:.1f}, {pz:.1f})",
                    f"({nx:.3f}, {ny:.3f})",
                    str(port.get("latch_type", "both")),
                    str(port.get("direction", "both")),
                    f"{term_count} terminal(s)",
                ]
            )
        cursor_y = _draw_table(
            painter,
            margin_x,
            cursor_y,
            content_w,
            [
                "Port ID",
                "Position (x, y, z) mm",
                "Normal (dx, dy)",
                "Latch",
                "Direction",
                "Terminals",
            ],
            [1.1, 1.8, 1.4, 0.9, 0.9, 1.3],
            port_rows,
            max_rows=6,
        )

        # 5. Layer 3: Guide Slots Table
        slots = part_dict.get("slots", [])
        if not isinstance(slots, list):
            slots = []
        cursor_y = _draw_section_heading(
            painter,
            margin_x,
            cursor_y,
            content_w,
            f"LAYER 3: GUIDE SLOTS ({len(slots)} SLOTS)",
        )
        slot_rows: list[list[str]] = []
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            geom = slot.get("geometry", {}) if isinstance(slot.get("geometry"), dict) else {}
            profile = slot.get("profile", {}) if isinstance(slot.get("profile"), dict) else {}
            arc_len = _compute_slot_length(slot)
            sw = float(profile.get("slot_width_mm", 3.2))
            sd = float(profile.get("slot_depth_mm", 7.0))
            inset = float(profile.get("rail_inset_mm", 6.0))
            bidir = "Bidirectional" if bool(slot.get("bidirectional", True)) else "One-Way"
            slot_rows.append(
                [
                    str(slot.get("slot_id", "")),
                    str(geom.get("type", "unknown")),
                    f"{slot.get('start_terminal_id', '')} -> {slot.get('end_terminal_id', '')}",
                    f"{arc_len:.2f} mm",
                    f"{sw:.1f} x {sd:.1f} mm",
                    f"{inset:.1f} mm",
                    bidir,
                ]
            )
        cursor_y = _draw_table(
            painter,
            margin_x,
            cursor_y,
            content_w,
            [
                "Slot ID",
                "Curve",
                "Connectivity",
                "Arc Length",
                "Channel (W x D)",
                "Rail Inset",
                "Flow",
            ],
            [1.1, 0.8, 1.9, 1.0, 1.2, 0.9, 1.0],
            slot_rows,
            max_rows=6,
        )

        # 6. Layer 4: Electronics & Logic
        interaction = part_dict.get("interaction", {})
        if not isinstance(interaction, dict):
            interaction = {}
        sensors = interaction.get("sensors", [])
        switches = interaction.get("switches", [])
        if not isinstance(sensors, list):
            sensors = []
        if not isinstance(switches, list):
            switches = []

        electrical = part_dict.get("electrical")
        has_power_feed = isinstance(electrical, dict) and bool(electrical.get("is_power_feed"))

        cursor_y = _draw_section_heading(
            painter, margin_x, cursor_y, content_w, "LAYER 4: ELECTRONICS & LOGIC"
        )
        if not sensors and not switches and not has_power_feed:
            status_rect = QRectF(margin_x, cursor_y, content_w, 28.0)
            painter.fillRect(status_rect, _COLOR_TABLE_ALT_BG)
            painter.setPen(QPen(_COLOR_BORDER, 0.8))
            painter.drawRect(status_rect)
            info_font = QFont("Sans", 8)
            painter.setFont(info_font)
            painter.setPen(_COLOR_MUTED)
            painter.drawText(
                status_rect.adjusted(10.0, 0.0, -10.0, 0.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "Passive component — no active sensors, switches, or powerbase feed declared.",
            )
        else:
            l4_rows: list[list[str]] = []
            if has_power_feed and isinstance(electrical, dict):
                feed_type = str(electrical.get("feed_type") or "unknown")
                e_parts: list[str] = [f"feed={feed_type}"]
                if electrical.get("supply_voltage_v") is not None:
                    e_parts.append(f"{float(electrical['supply_voltage_v']):.1f} V")
                if electrical.get("max_current_a") is not None:
                    e_parts.append(f"max {float(electrical['max_current_a']):.1f} A")
                telemetry = electrical.get("telemetry_support")
                if isinstance(telemetry, list) and telemetry:
                    e_parts.append(f"telemetry={', '.join(str(t) for t in telemetry)}")
                l4_rows.append(["Power Feed", feed_type, "; ".join(e_parts)])
            for sensor in sensors:
                if not isinstance(sensor, dict):
                    continue
                pos = sensor.get("position", {}) if isinstance(sensor.get("position"), dict) else {}
                l4_rows.append(
                    [
                        "Sensor",
                        str(sensor.get("sensor_id", "")),
                        (
                            f"{sensor.get('sensor_type', 'ir_optical')} on "
                            f"{sensor.get('monitored_slot_id', '')} @ "
                            f"({float(pos.get('x', 0.0)):.1f}, {float(pos.get('y', 0.0)):.1f})"
                        ),
                    ]
                )
            for switch in switches:
                if not isinstance(switch, dict):
                    continue
                l4_rows.append(
                    [
                        "Switch",
                        str(switch.get("switch_id", "")),
                        (
                            f"{switch.get('actuation_type', 'solenoid')}; "
                            f"default={switch.get('default_slot_id', '')}"
                        ),
                    ]
                )
            _draw_table(
                painter,
                margin_x,
                cursor_y,
                content_w,
                ["Element", "ID", "Details"],
                [1.0, 1.5, 4.5],
                l4_rows,
                max_rows=5,
            )

        # 7. Footer
        footer_y = page_h - 24.0
        painter.setPen(QPen(_COLOR_BORDER, 0.8))
        painter.drawLine(
            QPointF(margin_x, footer_y - 4.0), QPointF(margin_x + content_w, footer_y - 4.0)
        )
        foot_font = QFont("Sans", 7)
        painter.setFont(foot_font)
        painter.setPen(_COLOR_MUTED)
        qualified_id = str(part_dict.get("qualified_id", part_dict.get("id", sku)))
        painter.drawText(
            QRectF(margin_x, footer_y, content_w, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"SlotForge Technical Datasheet  •  Qualified ID: {qualified_id}",
        )
        painter.drawText(
            QRectF(margin_x, footer_y, content_w, 18.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "Universal Track Part Specification v2.5",
        )
    finally:
        painter.end()

    return target.is_file() and target.stat().st_size > 0
