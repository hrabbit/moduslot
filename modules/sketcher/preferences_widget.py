"""Reusable Sketcher settings form and PreferencesDialog widget."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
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
from moduslot.ui.preferences.dashboard_section import DashboardWidgetPreferencesSection


class SketcherSettingsForm(QWidget):
    """Shared Sketcher settings form used by both PreferencesDialog and the Profiles dock tab."""

    settings_changed = Signal(dict)
    form_modified = Signal()

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        *,
        live_save: bool = False,
        live_commit: bool | None = None,
        persist_reset: bool = True,
        external_strategy_combo: QComboBox | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherSettingsForm")
        self._config_manager = config_manager
        self._event_bus = event_bus
        self._live_save = bool(live_commit if live_commit is not None else live_save)
        self._persist_reset = bool(persist_reset)
        self._loading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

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

        # 1. Solver Pre-Processing (De-Jitter) Group
        preproc_group = QGroupBox("Solver Pre-Processing (De-Jitter)", self)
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
        feature_group = QGroupBox("Tight-Feature Protection (Hairpins & Chicanes)", self)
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
        solver_group = QGroupBox("Solver Guardrails & Closure", self)
        solver_form = QFormLayout(solver_group)

        if external_strategy_combo is not None:
            self.strategy_combo = external_strategy_combo
        else:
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

        # Reset to Defaults button
        reset_row = QHBoxLayout()
        reset_row.addStretch(1)
        self.reset_defaults_btn = QPushButton("Reset to Defaults", self)
        self.reset_defaults_btn.setToolTip(
            "Restore all Sketcher de-jitter, feature-protection, and solver settings to defaults."
        )
        self.reset_defaults_btn.clicked.connect(self.reset_to_defaults)
        reset_row.addWidget(self.reset_defaults_btn)
        layout.addLayout(reset_row)
        layout.addStretch(1)

        self.load_settings()
        self._connect_control_signals()

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def _bus(self) -> EventBus:
        return self._event_bus if self._event_bus is not None else get_event_bus()

    def _connect_control_signals(self) -> None:
        self.grid_visible_checkbox.toggled.connect(self._on_control_changed)
        self.grid_spacing_spin.valueChanged.connect(self._on_control_changed)
        self.loop_snap_spin.valueChanged.connect(self._on_control_changed)
        self.smoothing_spin.valueChanged.connect(self._on_control_changed)
        self.resample_factor_spin.valueChanged.connect(self._on_control_changed)
        self.rdp_scale_spin.valueChanged.connect(self._on_control_changed)
        self.sagitta_clamp_spin.valueChanged.connect(self._on_control_changed)
        self.collinear_merge_spin.valueChanged.connect(self._on_control_changed)
        self.corner_low_spin.valueChanged.connect(self._on_control_changed)
        self.corner_high_spin.valueChanged.connect(self._on_control_changed)
        self.corner_tol_mult_spin.valueChanged.connect(self._on_control_changed)
        self.chicane_inflection_spin.valueChanged.connect(self._on_control_changed)
        self.strategy_combo.currentIndexChanged.connect(self._on_control_changed)
        self.max_length_dev_spin.valueChanged.connect(self._on_control_changed)
        self.enforce_space_boundary_checkbox.toggled.connect(self._on_control_changed)
        self.max_gap_spin.valueChanged.connect(self._on_control_changed)
        self.max_angle_gap_spin.valueChanged.connect(self._on_control_changed)

    def _on_control_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self.form_modified.emit()
        if self._live_save:
            values = self.save_settings()
            self.settings_changed.emit(values)

    def current_values(self) -> dict[str, Any]:
        """Collect all current form values as a ``sketcher`` config dictionary."""
        gap_mm = float(self.max_gap_spin.value())
        strategy = str(self.strategy_combo.currentData() or STRATEGY_SECTIONAL)
        return {
            "grid_default_visible": self.grid_visible_checkbox.isChecked(),
            "grid_spacing_mm": int(self.grid_spacing_spin.value()),
            "loop_snap_distance_mm": int(self.loop_snap_spin.value()),
            "smoothing_strength": float(self.smoothing_spin.value()),
            "default_strategy": strategy,
            "solver_strategy": strategy,
            "max_allowed_gap_mm": gap_mm,
            "preprocess_resample_factor": float(self.resample_factor_spin.value()),
            "preprocess_rdp_scale_factor": float(self.rdp_scale_spin.value()),
            "preprocess_sagitta_clamp_factor": float(self.sagitta_clamp_spin.value()),
            "preprocess_collinear_merge_deg": float(self.collinear_merge_spin.value()),
            "preprocess_corner_low_deg": float(self.corner_low_spin.value()),
            "preprocess_corner_high_deg": float(self.corner_high_spin.value()),
            "preprocess_corner_tol_mult": float(self.corner_tol_mult_spin.value()),
            "preprocess_chicane_inflection_deg": float(self.chicane_inflection_spin.value()),
            "solver_max_length_deviation_pct": int(self.max_length_dev_spin.value()),
            "solver_enforce_space_boundary": self.enforce_space_boundary_checkbox.isChecked(),
            "solver_max_gap_mm": gap_mm,
            "solver_max_angle_gap_deg": float(self.max_angle_gap_spin.value()),
        }

    def get_settings(self) -> dict[str, Any]:
        """Return a dictionary of all current form values."""
        return self.current_values()

    def apply_settings(
        self,
        settings: dict[str, Any],
        *,
        persist: bool = True,
    ) -> dict[str, Any]:
        """Apply ``settings`` to all controls (blocking per-widget signals) and optionally save."""
        merged = dict(DEFAULT_SKETCHER_CONFIG)
        if isinstance(settings, dict):
            merged.update(settings)

        self._loading = True
        try:
            self._populate_controls(merged)
        finally:
            self._loading = False

        values = self.current_values()
        if persist:
            cfg = self._cfg()
            for k, v in values.items():
                cfg.set("sketcher", k, v)
            cfg.save_config(cfg.get_all())
            self._bus().preferences_updated.emit(cfg.get_all())
            self.settings_changed.emit(values)
        return values

    def load_settings(self) -> None:
        """Populate controls from ``ConfigManager`` without firing live-save loops."""
        self._loading = True
        try:
            section = self._cfg().get_section("sketcher") or {}
            self._populate_controls(section)
        finally:
            self._loading = False

    def _populate_controls(self, section: dict[str, Any]) -> None:
        """Populate every widget control from ``section`` with ``DEFAULT_SKETCHER_CONFIG``."""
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
        strat = str(
            section.get(
                "solver_strategy",
                section.get("default_strategy", d["default_strategy"]),
            )
        )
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
        """Persist current form values to ``ConfigManager`` and emit ``preferences_updated``."""
        values = self.current_values()
        cfg = self._cfg()
        for k, v in values.items():
            cfg.set("sketcher", k, v)
        cfg.save_config(cfg.get_all())
        self._bus().preferences_updated.emit(cfg.get_all())
        return values

    def reset_to_defaults(self) -> dict[str, Any]:
        """Restore form controls to defaults (persisting only when ``persist_reset`` is True)."""
        defaults = {k: v for k, v in DEFAULT_SKETCHER_CONFIG.items() if k != "active_profile"}
        if self._persist_reset:
            return self.apply_settings(defaults, persist=True)
        self.apply_settings(defaults, persist=False)
        self.form_modified.emit()
        return self.current_values()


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
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        self.form = SketcherSettingsForm(
            config_manager=config_manager,
            event_bus=event_bus,
            live_save=False,
            parent=scroll,
        )
        scroll.setWidget(self.form)
        outer.addWidget(scroll, 1)

        self.dashboard_section = DashboardWidgetPreferencesSection(
            "sketcher",
            config_manager=config_manager,
            event_bus=event_bus,
            parent=self,
        )
        self.show_dashboard_checkbox = self.dashboard_section.show_dashboard_checkbox
        outer.addWidget(self.dashboard_section)

        # Expose direct control aliases for backwards compatibility with existing callers/tests
        self.grid_visible_checkbox = self.form.grid_visible_checkbox
        self.grid_spacing_spin = self.form.grid_spacing_spin
        self.loop_snap_spin = self.form.loop_snap_spin
        self.smoothing_spin = self.form.smoothing_spin
        self.resample_factor_spin = self.form.resample_factor_spin
        self.rdp_scale_spin = self.form.rdp_scale_spin
        self.sagitta_clamp_spin = self.form.sagitta_clamp_spin
        self.collinear_merge_spin = self.form.collinear_merge_spin
        self.corner_low_spin = self.form.corner_low_spin
        self.corner_high_spin = self.form.corner_high_spin
        self.corner_tol_mult_spin = self.form.corner_tol_mult_spin
        self.chicane_inflection_spin = self.form.chicane_inflection_spin
        self.strategy_combo = self.form.strategy_combo
        self.max_length_dev_spin = self.form.max_length_dev_spin
        self.enforce_space_boundary_checkbox = self.form.enforce_space_boundary_checkbox
        self.max_gap_spin = self.form.max_gap_spin
        self.max_angle_gap_spin = self.form.max_angle_gap_spin
        self.reset_defaults_btn = self.form.reset_defaults_btn

    def load_settings(self) -> None:
        """Populate widgets from ``ConfigManager``."""
        self.form.load_settings()
        self.dashboard_section.load_settings()

    def save_settings(self) -> dict[str, Any]:
        """Persist current widget values to ``ConfigManager``."""
        values = self.form.save_settings()
        self.dashboard_section.save_settings()
        return values

    def reset_to_defaults(self) -> dict[str, Any]:
        """Restore all Sketcher preferences to defaults."""
        return self.form.reset_to_defaults()
