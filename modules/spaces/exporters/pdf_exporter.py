"""Single-page vector PDF technical blueprint exporter for Spaces."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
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
)

from modules.spaces.geometry import Point2D, chord_unit_normal, compute_arc_geometry
from modules.spaces.models import MM2_PER_M2, SQFT_PER_M2, SpaceDocument


def _build_loop_path(
    points: list[Point2D],
    to_page: Callable[[Point2D], QPointF],
    *,
    closed: bool = True,
) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(to_page(points[0]))
    for pt in points[1:]:
        path.lineTo(to_page(pt))
    if closed:
        path.closeSubpath()
    return path


class SpaceBlueprintPdfExporter:
    """Exports a ``SpaceDocument`` to a single-page dimensioned technical PDF blueprint."""

    def __init__(self, dpi: int = 300) -> None:
        self._dpi = max(72, int(dpi))

    def export(
        self,
        document: SpaceDocument,
        output_path: Path,
        *,
        source_file_path: Path | None = None,
        fill_color: str = "#0284C7",
        stroke_color: str = "#0F172A",
    ) -> bool:
        """Render ``document`` onto a single landscape A4 vector PDF page."""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        writer = QPdfWriter(str(output_path))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QPageLayout.Orientation.Landscape)
        writer.setResolution(self._dpi)
        writer.setTitle(f"SlotForge Space Blueprint - {document.name}")
        writer.setCreator("SlotForge Spaces & Boundaries")

        painter = QPainter()
        if not painter.begin(writer):
            return False

        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            page_rect = QRectF(0.0, 0.0, float(writer.width()), float(writer.height()))
            margin = page_rect.width() * 0.035
            frame_rect = page_rect.adjusted(margin, margin, -margin, -margin)

            # White technical sheet background + crisp outer border frame
            painter.fillRect(page_rect, QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#1E293B"), max(2.0, self._dpi * 0.015)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(frame_rect)

            legend_h = frame_rect.height() * 0.22
            drawing_rect = QRectF(
                frame_rect.left() + margin * 0.6,
                frame_rect.top() + margin * 0.6,
                frame_rect.width() - margin * 1.2,
                frame_rect.height() - legend_h - margin * 1.0,
            )
            legend_rect = QRectF(
                frame_rect.left(),
                frame_rect.bottom() - legend_h,
                frame_rect.width(),
                legend_h,
            )

            self._draw_blueprint_geometry(
                painter,
                document,
                drawing_rect,
                fill_color=fill_color,
                stroke_color=stroke_color,
            )
            self._draw_title_block(
                painter,
                document,
                legend_rect,
                source_file_path=source_file_path,
            )
        finally:
            painter.end()

        return output_path.is_file() and output_path.stat().st_size > 0

    def _draw_blueprint_geometry(
        self,
        painter: QPainter,
        document: SpaceDocument,
        drawing_rect: QRectF,
        *,
        fill_color: str,
        stroke_color: str,
    ) -> None:
        if not document.handles:
            painter.setPen(QColor("#64748B"))
            font = QFont("Sans", 11)
            painter.setFont(font)
            painter.drawText(drawing_rect, Qt.AlignmentFlag.AlignCenter, "Empty Space Document")
            return

        min_pt, max_pt = document.bounding_box()
        span_x = max(100.0, max_pt.x - min_pt.x)
        span_y = max(100.0, max_pt.y - min_pt.y)
        scale = min(
            (drawing_rect.width() * 0.78) / span_x,
            (drawing_rect.height() * 0.78) / span_y,
        )
        cx = (min_pt.x + max_pt.x) * 0.5
        cy = (min_pt.y + max_pt.y) * 0.5
        center_page = drawing_rect.center()

        def to_page(pt: Point2D) -> QPointF:
            return QPointF(
                center_page.x() + (pt.x - cx) * scale,
                center_page.y() + (pt.y - cy) * scale,
            )

        # Subtle blueprint origin crosshair
        origin_pg = to_page(Point2D(0.0, 0.0))
        cross_size = self._dpi * 0.14
        cross_pen = QPen(QColor("#94A3B8"), max(1.0, self._dpi * 0.006), Qt.PenStyle.DashLine)
        painter.setPen(cross_pen)
        painter.drawLine(
            QPointF(origin_pg.x() - cross_size, origin_pg.y()),
            QPointF(origin_pg.x() + cross_size, origin_pg.y()),
        )
        painter.drawLine(
            QPointF(origin_pg.x(), origin_pg.y() - cross_size),
            QPointF(origin_pg.x(), origin_pg.y() + cross_size),
        )

        # Render valid outer polygons with Boolean hole subtraction
        valid_outers = [lp for lp in document.loops if lp.is_valid and not lp.is_hole]
        valid_holes = [lp for lp in document.loops if lp.is_valid and lp.is_hole]

        fill_qcolor = QColor(fill_color)
        fill_qcolor.setAlpha(45)
        boundary_pen = QPen(QColor(stroke_color), max(2.0, self._dpi * 0.014))

        for outer in valid_outers:
            outer_path = self._points_to_path(outer.to_polyline(), to_page, closed=True)
            for hole in valid_holes:
                if hole.parent_loop_id == outer.id:
                    hole_path = self._points_to_path(hole.to_polyline(), to_page, closed=True)
                    outer_path = outer_path.subtracted(hole_path)
            painter.setBrush(QBrush(fill_qcolor))
            painter.setPen(boundary_pen)
            painter.drawPath(outer_path)

        # Stroke holes and any open/invalid chains
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for hole in valid_holes:
            painter.setPen(boundary_pen)
            painter.drawPath(self._points_to_path(hole.to_polyline(), to_page, closed=True))

        invalid_pen = QPen(QColor("#DC2626"), max(2.0, self._dpi * 0.014), Qt.PenStyle.DashLine)
        for loop in document.loops:
            if not loop.is_valid and len(loop.to_polyline()) >= 2:
                painter.setPen(invalid_pen)
                painter.drawPath(
                    self._points_to_path(loop.to_polyline(), to_page, closed=loop.is_closed)
                )

        # Dimension callouts: segment lengths & circular arc radii
        dim_font = QFont("Sans", 8)
        painter.setFont(dim_font)
        label_offset_px = self._dpi * 0.14

        for seg in document.segments.values():
            mid = seg.midpoint_bow_position
            normal = chord_unit_normal(seg.point_a, seg.point_b)
            mid_pg = to_page(mid)
            lbl_pt = QPointF(
                mid_pg.x() + normal.x * label_offset_px,
                mid_pg.y() + normal.y * label_offset_px,
            )
            painter.setPen(QColor("#0F172A"))
            length_text = f"{seg.length:.0f} mm"
            text_rect = QRectF(lbl_pt.x() - 160.0, lbl_pt.y() - 36.0, 320.0, 72.0)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, length_text)

            if seg.is_curve:
                arc = compute_arc_geometry(seg.point_a, seg.point_b, seg.bow_offset)
                if arc is not None:
                    center_pg = to_page(arc.center)
                    rad_pen = QPen(
                        QColor("#0284C7"),
                        max(1.0, self._dpi * 0.006),
                        Qt.PenStyle.DashDotLine,
                    )
                    painter.setPen(rad_pen)
                    painter.drawLine(center_pg, mid_pg)
                    rad_mid = QPointF(
                        (center_pg.x() + mid_pg.x()) * 0.5,
                        (center_pg.y() + mid_pg.y()) * 0.5,
                    )
                    rad_rect = QRectF(rad_mid.x() - 180.0, rad_mid.y() - 36.0, 360.0, 72.0)
                    painter.setPen(QColor("#0369A1"))
                    painter.drawText(
                        rad_rect,
                        Qt.AlignmentFlag.AlignCenter,
                        f"R = {arc.radius:.0f} mm",
                    )

        # Corner angle callouts at 2-connected vertices
        angle_font = QFont("Sans", 7)
        painter.setFont(angle_font)
        arc_radius_px = self._dpi * 0.12
        angle_pen = QPen(QColor("#475569"), max(1.0, self._dpi * 0.005))

        for hid, handle in document.handles.items():
            if handle.degree != 2:
                continue
            seg1 = document.segments.get(handle.connected_segment_ids[0])
            seg2 = document.segments.get(handle.connected_segment_ids[1])
            if seg1 is None or seg2 is None:
                continue
            n1 = document.handles[seg1.other_handle_id(hid)].position
            n2 = document.handles[seg2.other_handle_id(hid)].position
            v1 = (n1 - handle.position).normalized()
            v2 = (n2 - handle.position).normalized()
            dot_val = max(-1.0, min(1.0, v1.dot(v2)))
            corner_deg = math.degrees(math.acos(dot_val))

            v_pg = to_page(handle.position)
            bisector = (v1 + v2).normalized()
            if bisector.length() <= 1e-3:
                bisector = Point2D(-v1.y, v1.x)

            painter.setPen(angle_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            arc_box = QRectF(
                v_pg.x() - arc_radius_px,
                v_pg.y() - arc_radius_px,
                arc_radius_px * 2.0,
                arc_radius_px * 2.0,
            )
            a1_deg = -math.degrees(math.atan2(v1.y, v1.x))
            a2_deg = -math.degrees(math.atan2(v2.y, v2.x))
            span_deg = (a2_deg - a1_deg + 180.0) % 360.0 - 180.0
            painter.drawArc(arc_box, int(a1_deg * 16), int(span_deg * 16))

            lbl_pos = QPointF(
                v_pg.x() + bisector.x * (arc_radius_px * 1.9),
                v_pg.y() + bisector.y * (arc_radius_px * 1.9),
            )
            painter.setPen(QColor("#334155"))
            painter.drawText(
                QRectF(lbl_pos.x() - 100.0, lbl_pos.y() - 32.0, 200.0, 64.0),
                Qt.AlignmentFlag.AlignCenter,
                f"{corner_deg:.1f}°",
            )

    @staticmethod
    def _points_to_path(
        points: list[Point2D],
        to_page: Callable[[Point2D], QPointF],
        *,
        closed: bool = True,
    ) -> QPainterPath:
        return _build_loop_path(points, to_page, closed=closed)

    def _draw_title_block(
        self,
        painter: QPainter,
        document: SpaceDocument,
        legend_rect: QRectF,
        *,
        source_file_path: Path | None = None,
    ) -> None:
        painter.setBrush(QBrush(QColor("#F8FAFC")))
        painter.setPen(QPen(QColor("#1E293B"), max(1.5, self._dpi * 0.01)))
        painter.drawRect(legend_rect)

        col_w = legend_rect.width() / 3.0
        col1 = QRectF(legend_rect.left(), legend_rect.top(), col_w, legend_rect.height())
        col2 = QRectF(legend_rect.left() + col_w, legend_rect.top(), col_w, legend_rect.height())
        col3 = QRectF(
            legend_rect.left() + col_w * 2.0,
            legend_rect.top(),
            col_w,
            legend_rect.height(),
        )
        painter.drawLine(col1.topRight(), col1.bottomRight())
        painter.drawLine(col2.topRight(), col2.bottomRight())

        pad = self._dpi * 0.08

        # Column 1: Space Name & File Path
        title_font = QFont("Sans", 11, QFont.Weight.Bold)
        body_font = QFont("Sans", 8)
        painter.setPen(QColor("#0F172A"))
        painter.setFont(title_font)
        painter.drawText(
            col1.adjusted(pad, pad, -pad, -pad),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
            f"SPACE: {document.name}",
        )
        painter.setFont(body_font)
        painter.setPen(QColor("#475569"))
        path_str = str(source_file_path) if source_file_path is not None else "(Unsaved Document)"
        painter.drawText(
            col1.adjusted(pad, pad * 3.8, -pad, -pad),
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
            f"File: {path_str}",
        )

        # Column 2: Gross, Obstacle, and Net Usable Area (m² & sq ft)
        gross_m2 = document.calculate_gross_area() / MM2_PER_M2
        hole_m2 = document.calculate_hole_area() / MM2_PER_M2
        net_m2 = document.calculate_net_area_m2()
        net_sqft = net_m2 * SQFT_PER_M2
        gross_sqft = gross_m2 * SQFT_PER_M2
        hole_sqft = hole_m2 * SQFT_PER_M2

        area_text = (
            f"Gross Area:     {gross_m2:.2f} m² ({gross_sqft:.1f} sq ft)\n"
            f"Obstacles:      {hole_m2:.2f} m² ({hole_sqft:.1f} sq ft)\n"
            f"Net Usable:     {net_m2:.2f} m² ({net_sqft:.1f} sq ft)"
        )
        painter.setPen(QColor("#0F172A"))
        painter.setFont(body_font)
        painter.drawText(
            col2.adjusted(pad, pad, -pad, -pad),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            area_text,
        )

        # Column 3: Timestamps & Notes
        created = str(document.metadata.get("created_at", ""))[:19].replace("T", " ")
        modified = str(document.metadata.get("modified_at", ""))[:19].replace("T", " ")
        notes = str(document.metadata.get("notes", "")).strip() or "—"
        meta_text = f"Created:  {created}\nModified: {modified}\nNotes:    {notes}"
        painter.drawText(
            col3.adjusted(pad, pad, -pad, -pad),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
            meta_text,
        )
