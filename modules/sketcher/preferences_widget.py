"""Sketcher module Preferences widget registered in PreferencesDialog."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.solver import STRATEGY_CONTINUOUS, STRATEGY_SECTIONAL
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.services.event_bus import EventBus, get_event_bus


class SketcherPreferencesWidget(QWidget):
    """Preferences page for Sketcher Grid, Drawing, Pre-Processing, and Solver settings."""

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

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Grid Group
        grid_group = QGroupBox("Grid", content)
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
        draw_group = QGroupBox("Drawing", content)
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

        # 1. Solver Pre-Processing (De-Jitter) Group
        preproc_group = QGroupBox("Solver Pre-Processing (De-Jitter)", content)
        preproc_form = QFormLayout(preproc_group)

        self.resample_factor_spin = QDoubleSpinBox(preproc_group)
        self.resample_factor_spin.setRange(0.05, 1.00)
        self.resample_factor_spin.setSingleStep(0.05)
        self.resample_factor_spin.setDecimals(2)
        self.resample_factor_spin.setSuffix(" × W")
        self.resample_factor_spin.setToolTip(
            "Uniform periodic resampling step as a fraction of active roadbed width (W)."
        )
        preproc_form.addRow("Resample Step Factor:", self.resample_factor_spin)

        self.rdp_scale_spin = QDoubleSpinBox(preproc_group)
        self.rdp_scale_spin.setRange(0.05, 0.60)
        self.rdp_scale_spin.setSingleStep(0.05)
        self.rdp_scale_spin.setDecimals(2)
        self.rdp_scale_spin.setSuffix(" × W")
        self.rdp_scale_spin.setToolTip(
            "Straight-corridor RDP simplification tolerance as a fraction of roadbed width (W)."
        )
        preproc_form.addRow("Straight Corridor RDP Factor:", self.rdp_scale_spin)

        self.sagitta_clamp_spin = QDoubleSpinBox(preproc_group)
        self.sagitta_clamp_spin.setRange(0.10, 1.00)
        self.sagitta_clamp_spin.setSingleStep(0.05)
        self.sagitta_clamp_spin.setDecimals(2)
        self.sagitta_clamp_spin.setSuffix(" × sagitta")
        self.sagitta_clamp_spin.setToolTip(
            "Caps base RDP tolerance against the smallest catalog curve sagitta."
        )
        preproc_form.addRow("Curve Sagitta Clamp Factor:", self.sagitta_clamp_spin)

        self.collinear_merge_spin = QDoubleSpinBox(preproc_group)
        self.collinear_merge_spin.setRange(2.0, 25.0)
        self.collinear_merge_spin.setSingleStep(1.0)
        self.collinear_merge_spin.setDecimals(1)
        self.collinear_merge_spin.setSuffix("°")
        self.collinear_merge_spin.setToolTip(
            "Maximum heading delta to merge adjacent straight segments."
        )
        preproc_form.addRow("Collinear Merge Angle:", self.collinear_merge_spin)
        layout.addWidget(preproc_group)

        # 2. Tight-Feature Protection (Hairpins & Chicanes) Group
        feature_group = QGroupBox("Tight-Feature Protection (Hairpins & Chicanes)", content)
        feature_form = QFormLayout(feature_group)

        self.corner_low_spin = QDoubleSpinBox(feature_group)
        self.corner_low_spin.setRange(5.0, 25.0)
        self.corner_low_spin.setSingleStep(1.0)
        self.corner_low_spin.setDecimals(1)
        self.corner_low_spin.setSuffix("°")
        self.corner_low_spin.setToolTip(
            "Sliding-window net turn below which a region is treated as straight."
        )
        feature_form.addRow("Corner Low Threshold:", self.corner_low_spin)

        self.corner_high_spin = QDoubleSpinBox(feature_group)
        self.corner_high_spin.setRange(10.0, 45.0)
        self.corner_high_spin.setSingleStep(1.0)
        self.corner_high_spin.setDecimals(1)
        self.corner_high_spin.setSuffix("°")
        self.corner_high_spin.setToolTip(
            "Sliding-window net turn above which full corner preservation activates."
        )
        feature_form.addRow("Corner High Threshold:", self.corner_high_spin)

        self.corner_tol_mult_spin = QDoubleSpinBox(feature_group)
        self.corner_tol_mult_spin.setRange(0.05, 0.80)
        self.corner_tol_mult_spin.setSingleStep(0.05)
        self.corner_tol_mult_spin.setDecimals(2)
        self.corner_tol_mult_spin.setSuffix(" ×")
        self.corner_tol_mult_spin.setToolTip(
            "RDP tolerance multiplier applied inside curved corner / hairpin regions."
        )
        feature_form.addRow("Corner Tolerance Multiplier:", self.corner_tol_mult_spin)

        self.chicane_inflection_spin = QDoubleSpinBox(feature_group)
        self.chicane_inflection_spin.setRange(5.0, 30.0)
        self.chicane_inflection_spin.setSingleStep(1.0)
        self.chicane_inflection_spin.setDecimals(1)
        self.chicane_inflection_spin.setSuffix("°")
        self.chicane_inflection_spin.setToolTip(
            "Minimum opposing turn angle on each lobe to pin a chicane S-bend inflection midpoint."
        )
        feature_form.addRow("Chicane Inflection Angle:", self.chicane_inflection_spin)
        layout.addWidget(feature_group)

        # 3. Solver Guardrails & Closure Group
        solver_group = QGroupBox("Solver Guardrails & Closure", content)
        solver_form = QFormLayout(solver_group)

        self.strategy_combo = QComboBox(solver_group)
        self.strategy_combo.addItem("Sectional (Chunk-Based)", STRATEGY_SECTIONAL)
        self.strategy_combo.addItem("Continuous Chain", STRATEGY_CONTINUOUS)
        solver_form.addRow("Default Strategy:", self.strategy_combo)

        self.max_length_dev_spin = QSpinBox(solver_group)
        self.max_length_dev_spin.setRange(10, 100)
        self.max_length_dev_spin.setSingleStep(5)
        self.max_length_dev_spin.setSuffix(" %")
        self.max_length_dev_spin.setToolTip(
            "Maximum allowed generated track length deviation relative to the drawn sketch."
        )
        solver_form.addRow("Max Length Deviation:", self.max_length_dev_spin)

        self.enforce_space_boundary_checkbox = QCheckBox(
            "Reject placements outside active Space perimeter",
            solver_group,
        )
        self.enforce_space_boundary_checkbox.setToolTip(
            "When enabled, prevents track pieces from overhanging outside the active Space."
        )
        solver_form.addRow(self.enforce_space_boundary_checkbox)

        self.max_gap_spin = QDoubleSpinBox(solver_group)
        self.max_gap_spin.setRange(1.0, 50.0)
        self.max_gap_spin.setSingleStep(1.0)
        self.max_gap_spin.setDecimals(1)
        self.max_gap_spin.setSuffix(" mm")
        self.max_gap_spin.setToolTip("Maximum positional closure slop (Δd) for circuit closure.")
        solver_form.addRow("Max Positional Closure Gap:", self.max_gap_spin)

        self.max_angle_gap_spin = QDoubleSpinBox(solver_group)
        self.max_angle_gap_spin.setRange(0.5, 15.0)
        self.max_angle_gap_spin.setSingleStep(0.5)
        self.max_angle_gap_spin.setDecimals(1)
        self.max_angle_gap_spin.setSuffix("°")
        self.max_angle_gap_spin.setToolTip("Maximum angular closure slop (Δθ) for circuit closure.")
        solver_form.addRow("Max Angular Closure Gap:", self.max_angle_gap_spin)
        layout.addWidget(solver_group)

        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Bottom action row with Reset to Defaults button
        footer = QHBoxLayout()
        footer.setContentsMargins(12, 0, 12, 8)
        footer.addStretch(1)
        self.reset_defaults_btn = QPushButton("Reset to Defaults", self)
        self.reset_defaults_btn.setToolTip(
            "Restore all Sketcher de-jitter, feature-protection, and solver settings to defaults."
        )
        self.reset_defaults_btn.clicked.connect(self.reset_to_defaults)
        footer.addWidget(self.reset_defaults_btn)
        outer.addLayout(footer)

        self.load_settings()

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def load_settings(self) -> None:
        """Populate widgets from ``ConfigManager`` (with module defaults)."""
        section = self._cfg().get_section("sketcher") or {}
        d = DEFAULT_SKETCHER_CONFIG

        self.grid_visible_checkbox.setChecked(
            bool(section.get("grid_default_visible", d["grid_default_visible"]))
        )
        self.grid_spacing_spin.setValue(int(section.get("grid_spacing_mm", d["grid_spacing_mm"])))
        self.loop_snap_spin.setValue(
            int(section.get("loop_snap_distance_mm", d["loop_snap_distance_mm"]))
        )
        self.smoothing_spin.setValue(
            float(section.get("smoothing_strength", d["smoothing_strength"]))
        )

        # Solver Pre-Processing (De-Jitter)
        self.resample_factor_spin.setValue(
            float(section.get("preprocess_resample_factor", d["preprocess_resample_factor"]))
        )
        self.rdp_scale_spin.setValue(
            float(section.get("preprocess_rdp_scale_factor", d["preprocess_rdp_scale_factor"]))
        )
        self.sagitta_clamp_spin.setValue(
            float(
                section.get("preprocess_sagitta_clamp_factor", d["preprocess_sagitta_clamp_factor"])
            )
        )
        self.collinear_merge_spin.setValue(
            float(
                section.get("preprocess_collinear_merge_deg", d["preprocess_collinear_merge_deg"])
            )
        )

        # Tight-Feature Protection
        self.corner_low_spin.setValue(
            float(section.get("preprocess_corner_low_deg", d["preprocess_corner_low_deg"]))
        )
        self.corner_high_spin.setValue(
            float(section.get("preprocess_corner_high_deg", d["preprocess_corner_high_deg"]))
        )
        self.corner_tol_mult_spin.setValue(
            float(section.get("preprocess_corner_tol_mult", d["preprocess_corner_tol_mult"]))
        )
        self.chicane_inflection_spin.setValue(
            float(
                section.get(
                    "preprocess_chicane_inflection_deg", d["preprocess_chicane_inflection_deg"]
                )
            )
        )

        # Solver Guardrails & Closure
        strat = str(section.get("default_strategy", d["default_strategy"]))
        idx = self.strategy_combo.findData(strat)
        if idx >= 0:
            self.strategy_combo.setCurrentIndex(idx)
        self.max_length_dev_spin.setValue(
            int(
                section.get("solver_max_length_deviation_pct", d["solver_max_length_deviation_pct"])
            )
        )
        self.enforce_space_boundary_checkbox.setChecked(
            bool(section.get("solver_enforce_space_boundary", d["solver_enforce_space_boundary"]))
        )
        raw_gap = section.get(
            "solver_max_gap_mm",
            section.get("max_allowed_gap_mm", d["solver_max_gap_mm"]),
        )
        self.max_gap_spin.setValue(float(raw_gap))
        self.max_angle_gap_spin.setValue(
            float(section.get("solver_max_angle_gap_deg", d["solver_max_angle_gap_deg"]))
        )

    def save_settings(self) -> dict[str, Any]:
        """Persist current widget values to ``ConfigManager`` and emit ``preferences_updated``."""
        gap_mm = float(self.max_gap_spin.value())
        values: dict[str, Any] = {
            "grid_default_visible": self.grid_visible_checkbox.isChecked(),
            "grid_spacing_mm": int(self.grid_spacing_spin.value()),
            "loop_snap_distance_mm": int(self.loop_snap_spin.value()),
            "smoothing_strength": float(self.smoothing_spin.value()),
            "default_strategy": str(self.strategy_combo.currentData() or STRATEGY_SECTIONAL),
            "max_allowed_gap_mm": gap_mm,
            # Solver Pre-Processing (De-Jitter)
            "preprocess_resample_factor": float(self.resample_factor_spin.value()),
            "preprocess_rdp_scale_factor": float(self.rdp_scale_spin.value()),
            "preprocess_sagitta_clamp_factor": float(self.sagitta_clamp_spin.value()),
            "preprocess_collinear_merge_deg": float(self.collinear_merge_spin.value()),
            # Tight-Feature Protection
            "preprocess_corner_low_deg": float(self.corner_low_spin.value()),
            "preprocess_corner_high_deg": float(self.corner_high_spin.value()),
            "preprocess_corner_tol_mult": float(self.corner_tol_mult_spin.value()),
            "preprocess_chicane_inflection_deg": float(self.chicane_inflection_spin.value()),
            # Solver Guardrails & Closure
            "solver_max_length_deviation_pct": int(self.max_length_dev_spin.value()),
            "solver_enforce_space_boundary": self.enforce_space_boundary_checkbox.isChecked(),
            "solver_max_gap_mm": gap_mm,
            "solver_max_angle_gap_deg": float(self.max_angle_gap_spin.value()),
        }
        cfg = self._cfg()
        for k, v in values.items():
            cfg.set("sketcher", k, v)
        cfg.save_config(cfg.get_all())
        bus = self._event_bus if self._event_bus is not None else get_event_bus()
        bus.preferences_updated.emit(cfg.get_all())
        return values

    def reset_to_defaults(self) -> dict[str, Any]:
        """Restore all Sketcher preferences to defaults, refresh UI controls, and persist."""
        cfg = self._cfg()
        for k, v in DEFAULT_SKETCHER_CONFIG.items():
            cfg.set("sketcher", k, v)
        cfg.save_config(cfg.get_all())
        self.load_settings()
        bus = self._event_bus if self._event_bus is not None else get_event_bus()
        bus.preferences_updated.emit(cfg.get_all())
        return dict(DEFAULT_SKETCHER_CONFIG)
