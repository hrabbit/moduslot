"""Preferences configuration page for the Spaces & Room Boundary Designer module."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.spaces.engine import DEFAULT_SPACES_CONFIG, SpacesEngine
from moduslot.services.event_bus import EventBus
from moduslot.ui.preferences.dashboard_section import DashboardWidgetPreferencesSection


class SpacesPreferencesWidget(QWidget):
    """Vertical-sidebar Preferences page configuring Spaces grid spacing and colors."""

    settings_saved = Signal(dict)

    def __init__(
        self,
        engine: SpacesEngine,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SpacesPreferencesWidget")
        self._engine = engine
        self._event_bus = event_bus

        settings = engine.get_settings()
        self._fill_color: str = str(settings.get("fill_color", DEFAULT_SPACES_CONFIG["fill_color"]))
        self._stroke_color: str = str(
            settings.get("stroke_color", DEFAULT_SPACES_CONFIG["stroke_color"])
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        grid_group = QGroupBox("Grid & Alignment", self)
        grid_form = QFormLayout(grid_group)
        grid_form.setSpacing(10)

        self.grid_spacing_spin = QDoubleSpinBox(grid_group)
        self.grid_spacing_spin.setObjectName("spin_spaces_grid_spacing")
        self.grid_spacing_spin.setRange(5.0, 2000.0)
        self.grid_spacing_spin.setSingleStep(10.0)
        self.grid_spacing_spin.setDecimals(1)
        self.grid_spacing_spin.setSuffix(" mm")
        self.grid_spacing_spin.setValue(
            float(settings.get("grid_spacing_mm", DEFAULT_SPACES_CONFIG["grid_spacing_mm"]))
        )
        grid_form.addRow("Grid Spacing:", self.grid_spacing_spin)
        root.addWidget(grid_group)

        colors_group = QGroupBox("Boundary Appearance", self)
        colors_form = QFormLayout(colors_group)
        colors_form.setSpacing(10)

        self.fill_swatch = QLabel(colors_group)
        self.fill_swatch.setFixedSize(24, 24)
        self.btn_fill_color = QPushButton(self._fill_color, colors_group)
        self.btn_fill_color.setObjectName("btn_spaces_fill_color")
        self.btn_fill_color.clicked.connect(self._pick_fill_color)
        fill_row = QHBoxLayout()
        fill_row.addWidget(self.fill_swatch)
        fill_row.addWidget(self.btn_fill_color)
        fill_row.addStretch(1)
        colors_form.addRow("Polygon Fill Color:", fill_row)

        self.stroke_swatch = QLabel(colors_group)
        self.stroke_swatch.setFixedSize(24, 24)
        self.btn_stroke_color = QPushButton(self._stroke_color, colors_group)
        self.btn_stroke_color.setObjectName("btn_spaces_stroke_color")
        self.btn_stroke_color.clicked.connect(self._pick_stroke_color)
        stroke_row = QHBoxLayout()
        stroke_row.addWidget(self.stroke_swatch)
        stroke_row.addWidget(self.btn_stroke_color)
        stroke_row.addStretch(1)
        colors_form.addRow("Boundary Stroke Color:", stroke_row)

        root.addWidget(colors_group)

        self.dashboard_section = DashboardWidgetPreferencesSection(
            "spaces",
            event_bus=event_bus,
            parent=self,
        )
        self.show_dashboard_checkbox = self.dashboard_section.show_dashboard_checkbox
        root.addWidget(self.dashboard_section)
        root.addStretch(1)
        self._refresh_swatches()

    @property
    def fill_color(self) -> str:
        """Return currently selected polygon fill hex color."""
        return self._fill_color

    @property
    def stroke_color(self) -> str:
        """Return currently selected boundary stroke hex color."""
        return self._stroke_color

    def set_fill_color(self, hex_color: str) -> None:
        """Programmatically set polygon fill color."""
        color = QColor(hex_color)
        if color.isValid():
            self._fill_color = color.name().upper()
            self._refresh_swatches()

    def set_stroke_color(self, hex_color: str) -> None:
        """Programmatically set boundary stroke color."""
        color = QColor(hex_color)
        if color.isValid():
            self._stroke_color = color.name().upper()
            self._refresh_swatches()

    def _refresh_swatches(self) -> None:
        self.fill_swatch.setStyleSheet(
            f"background-color: {self._fill_color}; border: 1px solid #374151; border-radius: 3px;"
        )
        self.btn_fill_color.setText(self._fill_color)
        self.stroke_swatch.setStyleSheet(
            f"background-color: {self._stroke_color};"
            " border: 1px solid #374151; border-radius: 3px;"
        )
        self.btn_stroke_color.setText(self._stroke_color)

    def _pick_fill_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._fill_color), self, "Select Polygon Fill Color")
        if chosen.isValid():
            self.set_fill_color(chosen.name())

    def _pick_stroke_color(self) -> None:
        chosen = QColorDialog.getColor(
            QColor(self._stroke_color),
            self,
            "Select Boundary Stroke Color",
        )
        if chosen.isValid():
            self.set_stroke_color(chosen.name())

    def save_settings(self) -> dict[str, object]:
        """Persist settings into ``ConfigManager`` via ``SpacesEngine``."""
        updated = self._engine.update_settings(
            {
                "grid_spacing_mm": float(self.grid_spacing_spin.value()),
                "fill_color": self._fill_color,
                "stroke_color": self._stroke_color,
            }
        )
        self.dashboard_section.save_settings()
        self.settings_saved.emit(updated)
        return updated
