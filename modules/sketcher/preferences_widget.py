"""Sketcher module Preferences widget registered in PreferencesDialog."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.solver import STRATEGY_CONTINUOUS, STRATEGY_SECTIONAL
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.services.event_bus import EventBus, get_event_bus

DEFAULT_SKETCHER_CONFIG: dict[str, Any] = {
    "grid_default_visible": True,
    "grid_spacing_mm": 100,
    "loop_snap_distance_mm": 30,
    "smoothing_strength": 2.0,
    "default_strategy": STRATEGY_SECTIONAL,
    "max_allowed_gap_mm": 10.0,
}


class SketcherPreferencesWidget(QWidget):
    """Preferences page for Sketcher Grid, Drawing, and Solver settings."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPreferencesWidget")
        self._config_manager = config_manager
        self._event_bus = event_bus

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Grid Group
        grid_group = QGroupBox("Grid", self)
        grid_form = QFormLayout(grid_group)

        self.grid_visible_checkbox = QCheckBox("Show grid by default", grid_group)
        grid_form.addRow(self.grid_visible_checkbox)

        self.grid_spacing_spin = QSpinBox(grid_group)
        self.grid_spacing_spin.setRange(25, 500)
        self.grid_spacing_spin.setSingleStep(25)
        self.grid_spacing_spin.setSuffix(" mm")
        grid_form.addRow("Grid Spacing:", self.grid_spacing_spin)
        layout.addWidget(grid_group)

        # Drawing Group
        draw_group = QGroupBox("Drawing", self)
        draw_form = QFormLayout(draw_group)

        self.loop_snap_spin = QSpinBox(draw_group)
        self.loop_snap_spin.setRange(15, 50)
        self.loop_snap_spin.setSuffix(" mm")
        draw_form.addRow("Loop Snap Distance:", self.loop_snap_spin)

        self.smoothing_spin = QDoubleSpinBox(draw_group)
        self.smoothing_spin.setRange(1.0, 4.0)
        self.smoothing_spin.setSingleStep(0.25)
        self.smoothing_spin.setDecimals(2)
        draw_form.addRow("Smoothing Strength:", self.smoothing_spin)
        layout.addWidget(draw_group)

        # Solver Group
        solver_group = QGroupBox("Solver", self)
        solver_form = QFormLayout(solver_group)

        self.strategy_combo = QComboBox(solver_group)
        self.strategy_combo.addItem("Sectional (Chunk-Based)", STRATEGY_SECTIONAL)
        self.strategy_combo.addItem("Continuous Chain", STRATEGY_CONTINUOUS)
        solver_form.addRow("Default Strategy:", self.strategy_combo)

        self.max_gap_spin = QDoubleSpinBox(solver_group)
        self.max_gap_spin.setRange(1.0, 25.0)
        self.max_gap_spin.setSingleStep(1.0)
        self.max_gap_spin.setDecimals(1)
        self.max_gap_spin.setSuffix(" mm")
        solver_form.addRow("Max Allowed Gap:", self.max_gap_spin)
        layout.addWidget(solver_group)

        layout.addStretch(1)
        self.load_settings()

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def load_settings(self) -> None:
        """Populate widgets from ``ConfigManager`` (with module defaults)."""
        section = self._cfg().get_section("sketcher") or {}
        self.grid_visible_checkbox.setChecked(
            bool(
                section.get("grid_default_visible", DEFAULT_SKETCHER_CONFIG["grid_default_visible"])
            )
        )
        self.grid_spacing_spin.setValue(
            int(section.get("grid_spacing_mm", DEFAULT_SKETCHER_CONFIG["grid_spacing_mm"]))
        )
        self.loop_snap_spin.setValue(
            int(
                section.get(
                    "loop_snap_distance_mm", DEFAULT_SKETCHER_CONFIG["loop_snap_distance_mm"]
                )
            )
        )
        self.smoothing_spin.setValue(
            float(section.get("smoothing_strength", DEFAULT_SKETCHER_CONFIG["smoothing_strength"]))
        )
        strat = str(section.get("default_strategy", DEFAULT_SKETCHER_CONFIG["default_strategy"]))
        idx = self.strategy_combo.findData(strat)
        if idx >= 0:
            self.strategy_combo.setCurrentIndex(idx)
        self.max_gap_spin.setValue(
            float(section.get("max_allowed_gap_mm", DEFAULT_SKETCHER_CONFIG["max_allowed_gap_mm"]))
        )

    def save_settings(self) -> dict[str, Any]:
        """Persist current widget values to ``ConfigManager`` and emit ``preferences_updated``."""
        values: dict[str, Any] = {
            "grid_default_visible": self.grid_visible_checkbox.isChecked(),
            "grid_spacing_mm": int(self.grid_spacing_spin.value()),
            "loop_snap_distance_mm": int(self.loop_snap_spin.value()),
            "smoothing_strength": float(self.smoothing_spin.value()),
            "default_strategy": str(self.strategy_combo.currentData() or STRATEGY_SECTIONAL),
            "max_allowed_gap_mm": float(self.max_gap_spin.value()),
        }
        cfg = self._cfg()
        for k, v in values.items():
            cfg.set("sketcher", k, v)
        cfg.save_config(cfg.get_all())
        bus = self._event_bus if self._event_bus is not None else get_event_bus()
        bus.preferences_updated.emit(cfg.get_all())
        return values
