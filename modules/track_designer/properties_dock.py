"""Track Properties panel with numeric Rotation Angle control and ghost preview."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.engine import TrackDesignerEngine
from slotforge.core.i18n import get_i18n


class TrackPropertiesPanel(QWidget):
    """Inspector panel for selected track piece(s) with Rotation Angle preview & Apply."""

    rotation_preview_changed = Signal(float)
    rotation_apply_requested = Signal(float)
    rotation_preview_cleared = Signal()

    def __init__(
        self,
        engine: TrackDesignerEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackPropertiesPanel")
        self._engine = engine
        self._base_angle_deg: float = 0.0
        self._updating_ui: bool = False

        i18n = get_i18n()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.header_label = QLabel(
            i18n.tr("track_designer.properties.title", default="Selection Properties"),
            self,
        )
        self.header_label.setProperty("role", "section_title")
        layout.addWidget(self.header_label)

        self.selection_summary_label = QLabel(
            i18n.tr("track_designer.properties.none", default="No pieces selected"),
            self,
        )
        self.selection_summary_label.setObjectName("lbl_track_selection_summary")
        self.selection_summary_label.setProperty("role", "muted")
        layout.addWidget(self.selection_summary_label)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        angle_row = QHBoxLayout()
        angle_row.setContentsMargins(0, 0, 0, 0)
        angle_row.setSpacing(6)

        self.rotation_spinbox = QDoubleSpinBox(self)
        self.rotation_spinbox.setObjectName("spin_track_rotation_angle")
        self.rotation_spinbox.setRange(-360.0, 360.0)
        self.rotation_spinbox.setDecimals(1)
        self.rotation_spinbox.setSingleStep(15.0)
        self.rotation_spinbox.setSuffix("°")
        self.rotation_spinbox.setWrapping(True)
        self.rotation_spinbox.setKeyboardTracking(True)
        self.rotation_spinbox.setEnabled(False)
        angle_row.addWidget(self.rotation_spinbox, 1)

        self.apply_button = QPushButton(
            i18n.tr("track_designer.properties.apply", default="Apply"),
            self,
        )
        self.apply_button.setObjectName("btn_track_rotation_apply")
        self.apply_button.setEnabled(False)
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        angle_row.addWidget(self.apply_button)

        form.addRow(
            i18n.tr("track_designer.properties.rotation_angle", default="Rotation Angle"),
            angle_row,
        )

        self.rotation_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.rotation_slider.setObjectName("slider_track_rotation_angle")
        self.rotation_slider.setRange(0, 360)
        self.rotation_slider.setSingleStep(15)
        self.rotation_slider.setPageStep(15)
        self.rotation_slider.setEnabled(False)
        form.addRow("", self.rotation_slider)

        layout.addLayout(form)

        # Wire UI controls
        self.rotation_spinbox.valueChanged.connect(self._on_spinbox_changed)
        self.rotation_spinbox.lineEdit().returnPressed.connect(self.apply_rotation)
        self.rotation_slider.valueChanged.connect(self._on_slider_changed)
        self.apply_button.clicked.connect(self.apply_rotation)

        # Wire engine state updates
        self._engine.selection_changed.connect(self.refresh_from_selection)
        self._engine.circuit_changed.connect(self.refresh_from_selection)

        self.refresh_from_selection()

    @property
    def base_angle_deg(self) -> float:
        """Return the committed baseline angle of the current selection."""
        return self._base_angle_deg

    def refresh_from_selection(self, *_args: object) -> None:
        """Synchronize the panel display with the engine's current selection."""
        ids = self._engine.selected_piece_ids
        self._updating_ui = True
        try:
            if not ids:
                self._base_angle_deg = 0.0
                self.selection_summary_label.setText("No pieces selected")
                self.rotation_spinbox.setValue(0.0)
                self.rotation_slider.setValue(0)
                self.rotation_spinbox.setEnabled(False)
                self.rotation_slider.setEnabled(False)
                self.apply_button.setEnabled(False)
                self.rotation_preview_cleared.emit()
                return

            if len(ids) == 1:
                only_id = next(iter(ids))
                piece = self._engine.graph.get_piece(only_id)
                if piece is not None:
                    self._base_angle_deg = float(piece.rotation_deg) % 360.0
                    self.selection_summary_label.setText(
                        f"{piece.part_number} ({piece.instance_id})"
                    )
                else:
                    self._base_angle_deg = 0.0
                    self.selection_summary_label.setText("1 piece selected")
            else:
                primary = (
                    self._engine.graph.get_piece(self._engine.selected_piece_id)
                    if self._engine.selected_piece_id is not None
                    else None
                )
                self._base_angle_deg = (
                    float(primary.rotation_deg) % 360.0 if primary is not None else 0.0
                )
                self.selection_summary_label.setText(f"{len(ids)} pieces selected")

            self.rotation_spinbox.setEnabled(True)
            self.rotation_slider.setEnabled(True)
            self.apply_button.setEnabled(True)
            self.rotation_spinbox.setValue(self._base_angle_deg)
            self.rotation_slider.setValue(int(round(self._base_angle_deg)) % 360)
        finally:
            self._updating_ui = False

    def _on_spinbox_changed(self, value: float) -> None:
        if self._updating_ui or not self._engine.selected_piece_ids:
            return
        self._updating_ui = True
        try:
            self.rotation_slider.setValue(int(round(value)) % 360)
        finally:
            self._updating_ui = False
        delta = float(value) - self._base_angle_deg
        self.rotation_preview_changed.emit(delta)

    def _on_slider_changed(self, value: int) -> None:
        if self._updating_ui or not self._engine.selected_piece_ids:
            return
        self._updating_ui = True
        try:
            self.rotation_spinbox.setValue(float(value))
        finally:
            self._updating_ui = False
        delta = float(value) - self._base_angle_deg
        self.rotation_preview_changed.emit(delta)

    def apply_rotation(self) -> None:
        """Commit the previewed rotation delta and clear the ghost outline."""
        if not self._engine.selected_piece_ids:
            return
        delta = float(self.rotation_spinbox.value()) - self._base_angle_deg
        self.rotation_preview_cleared.emit()
        if abs(delta) > 1e-6:
            self.rotation_apply_requested.emit(delta)
