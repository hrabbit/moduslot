"""Segment Properties Dock with Zoom-to-Fit Interactive Mini Preview."""

from __future__ import annotations

import math
from typing import override

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QDockWidget,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.spaces.geometry import EPSILON, Point2D, compute_arc_geometry, discretize_segment
from modules.spaces.models import Segment, SpaceDocument
from slotforge.core.theme import ThemeManager, get_theme_manager


class SegmentMiniPreview(QWidget):
    """Zoom-to-fit interactive preview showing Anchor vs Free handles and prospective edits."""

    anchor_toggled = Signal(str)

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SegmentMiniPreview")
        self.setMinimumHeight(150)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()

        self._handle_a_id: str = ""
        self._handle_b_id: str = ""
        self._anchor_id: str = ""
        self._p_a: Point2D = Point2D(0.0, 0.0)
        self._p_b: Point2D = Point2D(100.0, 0.0)
        self._bow_offset: float = 0.0

        self._prospective_free: Point2D | None = None
        self._prospective_bow: float | None = None

        self._screen_a: QPointF = QPointF()
        self._screen_b: QPointF = QPointF()
        self._has_segment: bool = False

    def set_segment_state(
        self,
        *,
        handle_a_id: str,
        handle_b_id: str,
        anchor_id: str,
        p_a: Point2D,
        p_b: Point2D,
        bow_offset: float,
    ) -> None:
        """Bind the active segment geometry and active anchor handle."""
        self._handle_a_id = handle_a_id
        self._handle_b_id = handle_b_id
        self._anchor_id = anchor_id
        self._p_a = p_a
        self._p_b = p_b
        self._bow_offset = bow_offset
        self._prospective_free = None
        self._prospective_bow = None
        self._has_segment = True
        self.update()

    def set_prospective(
        self,
        *,
        length: float,
        angle_degrees: float,
        bow_offset: float,
    ) -> None:
        """Update the ghosted prospective preview around the active anchor handle."""
        if not self._has_segment:
            return
        anchor_pt = self._p_a if self._anchor_id == self._handle_a_id else self._p_b
        rad = math.radians(angle_degrees)
        self._prospective_free = Point2D(
            anchor_pt.x + length * math.cos(rad),
            anchor_pt.y + length * math.sin(rad),
        )
        self._prospective_bow = bow_offset
        self.update()

    def clear_preview(self) -> None:
        """Reset preview to empty state."""
        self._has_segment = False
        self._prospective_free = None
        self._prospective_bow = None
        self.update()

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._has_segment or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        click = event.position()
        dist_a = math.hypot(click.x() - self._screen_a.x(), click.y() - self._screen_a.y())
        dist_b = math.hypot(click.x() - self._screen_b.x(), click.y() - self._screen_b.y())
        chosen = self._handle_a_id if dist_a <= dist_b else self._handle_b_id
        if chosen != self._anchor_id:
            self._anchor_id = chosen
            self.anchor_toggled.emit(chosen)
            self.update()
        event.accept()

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tokens = self._theme_manager.get_tokens()

        bg = QColor(tokens.get("bg_canvas", "#0B0F19"))
        border = QColor(tokens.get("border_default", "#374151"))
        painter.fillRect(self.rect(), bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        if not self._has_segment:
            painter.setPen(QColor(tokens.get("text_secondary", "#9CA3AF")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No Segment Selected")
            painter.end()
            return

        current_pts = discretize_segment(
            self._p_a, self._p_b, bow_offset=self._bow_offset, steps=32
        )
        all_pts: list[Point2D] = list(current_pts)

        prospective_pts: list[Point2D] = []
        if self._prospective_free is not None:
            if self._anchor_id == self._handle_a_id:
                pa_new, pb_new = self._p_a, self._prospective_free
            else:
                pa_new, pb_new = self._prospective_free, self._p_b
            bow_new = (
                self._prospective_bow if self._prospective_bow is not None else self._bow_offset
            )
            prospective_pts = discretize_segment(pa_new, pb_new, bow_offset=bow_new, steps=32)
            all_pts.extend(prospective_pts)

        min_x = min(p.x for p in all_pts)
        max_x = max(p.x for p in all_pts)
        min_y = min(p.y for p in all_pts)
        max_y = max(p.y for p in all_pts)

        span_x = max(10.0, max_x - min_x)
        span_y = max(10.0, max_y - min_y)
        pad = 24.0
        avail_w = max(20.0, self.width() - pad * 2.0)
        avail_h = max(20.0, self.height() - pad * 2.0)
        scale = min(avail_w / span_x, avail_h / span_y)

        cx = (min_x + max_x) * 0.5
        cy = (min_y + max_y) * 0.5
        mid_w = self.width() * 0.5
        mid_h = self.height() * 0.5

        def to_screen(pt: Point2D) -> QPointF:
            return QPointF(mid_w + (pt.x - cx) * scale, mid_h + (pt.y - cy) * scale)

        self._screen_a = to_screen(self._p_a)
        self._screen_b = to_screen(self._p_b)

        # Draw current segment
        cur_path = QPainterPath()
        p0 = to_screen(current_pts[0])
        cur_path.moveTo(p0)
        for pt in current_pts[1:]:
            cur_path.lineTo(to_screen(pt))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#38BDF8"), 2.2))
        painter.drawPath(cur_path)

        # Draw prospective ghost preview
        if prospective_pts:
            ghost_path = QPainterPath()
            gp0 = to_screen(prospective_pts[0])
            ghost_path.moveTo(gp0)
            for pt in prospective_pts[1:]:
                ghost_path.lineTo(to_screen(pt))
            painter.setPen(QPen(QColor("#F59E0B"), 2.0, Qt.PenStyle.DashLine))
            painter.drawPath(ghost_path)

        # Draw endpoints (Anchor vs Free)
        for hid, spt in ((self._handle_a_id, self._screen_a), (self._handle_b_id, self._screen_b)):
            is_anchor = hid == self._anchor_id
            if is_anchor:
                painter.setPen(QPen(QColor("#38BDF8"), 2.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(spt, 10.0, 10.0)
                painter.setBrush(QBrush(QColor("#0284C7")))
                painter.setPen(QPen(QColor("#F9FAFB"), 1.5))
                painter.drawEllipse(spt, 6.0, 6.0)
            else:
                painter.setBrush(QBrush(QColor(tokens.get("bg_surface", "#111827"))))
                painter.setPen(QPen(QColor("#9CA3AF"), 2.0))
                painter.drawEllipse(spt, 6.0, 6.0)

        painter.end()


class SpacePropertiesDock(QDockWidget):
    """Right-hand dock displaying numeric segment controls and zoom-to-fit mini preview."""

    apply_requested = Signal(str, str, float, float, float)
    anchor_changed = Signal(str)

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Segment Properties", parent)
        self.setObjectName("SpacePropertiesDock")
        self.setMinimumWidth(280)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )

        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._segment_id: str | None = None
        self._anchor_handle_id: str | None = None
        self._handle_a_id: str = ""
        self._handle_b_id: str = ""
        self._p_a: Point2D = Point2D(0.0, 0.0)
        self._p_b: Point2D = Point2D(0.0, 0.0)
        self._updating_ui: bool = False

        container = QWidget(self)
        root = QVBoxLayout(container)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        self.hint_label = QLabel(
            "Select a segment on the canvas to inspect or edit its length, angle, and arc bow.",
            container,
        )
        self.hint_label.setWordWrap(True)
        self.hint_label.setProperty("role", "muted")
        root.addWidget(self.hint_label)

        self.editor_container = QWidget(container)
        editor_layout = QVBoxLayout(self.editor_container)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(10)

        self.mini_preview = SegmentMiniPreview(
            theme_manager=self._theme_manager,
            parent=self.editor_container,
        )
        self.mini_preview.anchor_toggled.connect(self._on_anchor_changed)
        editor_layout.addWidget(self.mini_preview)

        self.btn_flip_anchor = QPushButton("⇄ Flip Anchor", self.editor_container)
        self.btn_flip_anchor.setObjectName("btn_flip_anchor")
        self.btn_flip_anchor.clicked.connect(self.flip_anchor)
        editor_layout.addWidget(self.btn_flip_anchor)

        form = QFormLayout()
        form.setSpacing(8)

        self.spin_length = QDoubleSpinBox(self.editor_container)
        self.spin_length.setObjectName("spin_segment_length")
        self.spin_length.setRange(1.0, 100000.0)
        self.spin_length.setDecimals(1)
        self.spin_length.setSuffix(" mm")
        self.spin_length.valueChanged.connect(self._on_inputs_edited)
        self.spin_length.editingFinished.connect(self._on_enter_pressed)
        form.addRow("Length:", self.spin_length)

        self.spin_angle = QDoubleSpinBox(self.editor_container)
        self.spin_angle.setObjectName("spin_segment_angle")
        self.spin_angle.setRange(0.0, 359.99)
        self.spin_angle.setWrapping(True)
        self.spin_angle.setDecimals(2)
        self.spin_angle.setSuffix(" °")
        self.spin_angle.valueChanged.connect(self._on_inputs_edited)
        self.spin_angle.editingFinished.connect(self._on_enter_pressed)
        form.addRow("Angle:", self.spin_angle)

        self.spin_bow = QDoubleSpinBox(self.editor_container)
        self.spin_bow.setObjectName("spin_segment_bow")
        self.spin_bow.setRange(-50000.0, 50000.0)
        self.spin_bow.setDecimals(1)
        self.spin_bow.setSuffix(" mm")
        self.spin_bow.valueChanged.connect(self._on_inputs_edited)
        self.spin_bow.editingFinished.connect(self._on_enter_pressed)
        form.addRow("Bow Offset:", self.spin_bow)

        self.lbl_radius = QLabel("Straight", self.editor_container)
        self.lbl_radius.setObjectName("lbl_segment_radius")
        form.addRow("Arc Radius:", self.lbl_radius)

        editor_layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_apply = QPushButton("Apply", self.editor_container)
        self.btn_apply.setObjectName("btn_apply_segment")
        self.btn_apply.setDefault(True)
        self.btn_apply.clicked.connect(self.apply_changes)
        btn_row.addWidget(self.btn_apply)
        editor_layout.addLayout(btn_row)

        root.addWidget(self.editor_container)
        root.addStretch(1)
        self.setWidget(container)
        self.clear_selection()

    @property
    def active_segment_id(self) -> str | None:
        """Return currently bound segment ID, if any."""
        return self._segment_id

    @property
    def active_anchor_id(self) -> str | None:
        """Return currently active anchor handle ID, if any."""
        return self._anchor_handle_id

    def load_segment(
        self,
        document: SpaceDocument,
        segment_id: str,
        anchor_handle_id: str | None = None,
    ) -> None:
        """Populate controls and mini preview from ``segment_id`` in ``document``."""
        seg: Segment | None = document.segments.get(segment_id)
        if seg is None:
            self.clear_selection()
            return

        self._segment_id = seg.id
        self._handle_a_id = seg.handle_a_id
        self._handle_b_id = seg.handle_b_id
        self._p_a = seg.point_a
        self._p_b = seg.point_b
        self._anchor_handle_id = (
            anchor_handle_id
            if anchor_handle_id in (seg.handle_a_id, seg.handle_b_id)
            else seg.handle_a_id
        )

        self._sync_inputs_from_segment(seg)
        self.hint_label.hide()
        self.editor_container.show()

    def _sync_inputs_from_segment(self, seg: Segment) -> None:
        anchor_pt = self._p_a if self._anchor_handle_id == self._handle_a_id else self._p_b
        free_pt = self._p_b if self._anchor_handle_id == self._handle_a_id else self._p_a

        self._updating_ui = True
        try:
            self.spin_length.setValue(anchor_pt.distance(free_pt))
            self.spin_angle.setValue(anchor_pt.angle_to(free_pt))
            self.spin_bow.setValue(seg.bow_offset if seg.is_curve else 0.0)
            self._update_radius_label(anchor_pt.distance(free_pt), self.spin_bow.value())
        finally:
            self._updating_ui = False

        self.mini_preview.set_segment_state(
            handle_a_id=self._handle_a_id,
            handle_b_id=self._handle_b_id,
            anchor_id=self._anchor_handle_id or self._handle_a_id,
            p_a=self._p_a,
            p_b=self._p_b,
            bow_offset=seg.bow_offset if seg.is_curve else 0.0,
        )

    def _update_radius_label(self, chord_len: float, bow: float) -> None:
        if abs(bow) <= EPSILON:
            self.lbl_radius.setText("Straight")
            return
        arc = compute_arc_geometry(Point2D(0.0, 0.0), Point2D(chord_len, 0.0), bow)
        if arc is None:
            self.lbl_radius.setText("Straight")
        else:
            self.lbl_radius.setText(f"R = {arc.radius:.1f} mm")

    def clear_selection(self) -> None:
        """Hide property editors and show the empty-state hint."""
        self._segment_id = None
        self._anchor_handle_id = None
        self.mini_preview.clear_preview()
        self.editor_container.hide()
        self.hint_label.show()

    def flip_anchor(self) -> None:
        """Toggle the active anchor between handle A and handle B."""
        if self._segment_id is None or self._anchor_handle_id is None:
            return
        new_anchor = (
            self._handle_b_id if self._anchor_handle_id == self._handle_a_id else self._handle_a_id
        )
        self._on_anchor_changed(new_anchor)

    def _on_anchor_changed(self, new_anchor_id: str) -> None:
        if new_anchor_id not in (self._handle_a_id, self._handle_b_id):
            return
        self._anchor_handle_id = new_anchor_id
        anchor_pt = self._p_a if new_anchor_id == self._handle_a_id else self._p_b
        free_pt = self._p_b if new_anchor_id == self._handle_a_id else self._p_a

        self._updating_ui = True
        try:
            self.spin_length.setValue(anchor_pt.distance(free_pt))
            self.spin_angle.setValue(anchor_pt.angle_to(free_pt))
        finally:
            self._updating_ui = False

        self.mini_preview.set_segment_state(
            handle_a_id=self._handle_a_id,
            handle_b_id=self._handle_b_id,
            anchor_id=new_anchor_id,
            p_a=self._p_a,
            p_b=self._p_b,
            bow_offset=self.spin_bow.value(),
        )
        self.anchor_changed.emit(new_anchor_id)

    def _on_inputs_edited(self) -> None:
        if self._updating_ui or self._segment_id is None:
            return
        length = self.spin_length.value()
        angle = self.spin_angle.value()
        bow = self.spin_bow.value()
        self._update_radius_label(length, bow)
        self.mini_preview.set_prospective(
            length=length,
            angle_degrees=angle,
            bow_offset=bow,
        )

    def _on_enter_pressed(self) -> None:
        if self._updating_ui or self._segment_id is None:
            return
        if self.spin_length.hasFocus() or self.spin_angle.hasFocus() or self.spin_bow.hasFocus():
            self.apply_changes()

    def apply_changes(self) -> None:
        """Commit prospective length, angle, and bow values around the active anchor."""
        if self._segment_id is None or self._anchor_handle_id is None:
            return
        self.apply_requested.emit(
            self._segment_id,
            self._anchor_handle_id,
            self.spin_length.value(),
            self.spin_angle.value(),
            self.spin_bow.value(),
        )
