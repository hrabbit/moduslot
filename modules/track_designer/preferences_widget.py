"""Preferences configuration page for the Track Designer module."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    DEFAULT_MAX_GAP_CEILING_MM,
    DEFAULT_MIN_GAP_FLOOR_MM,
    DEFAULT_SLOP_ANGLE_TOLERANCE_DEG,
    DEFAULT_SLOP_PER_PIECE_MM,
    DEFAULT_TOLERANCE_MODE,
    DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG,
    calculate_allowed_gap_mm,
)
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.services.event_bus import EventBus
from moduslot.ui.preferences.dashboard_section import DashboardWidgetPreferencesSection

DEFAULT_PREVIEW_PIECE_COUNT = 14


class TrackDesignerPreferencesWidget(QWidget):
    """Vertical-sidebar Preferences page configuring Track Designer closure tolerances."""

    settings_saved = Signal(dict)

    def __init__(
        self,
        engine: TrackDesignerEngine | None = None,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackDesignerPreferencesWidget")
        self._engine = engine
        self._config_manager = config_manager
        self._event_bus = event_bus
        self._min_gap_floor_mm: float = DEFAULT_MIN_GAP_FLOOR_MM
        self._preview_piece_count: int = self._initial_preview_piece_count()

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        tolerance_group = QGroupBox("Circuit Closure Tolerance", self)
        form = QFormLayout(tolerance_group)
        form.setSpacing(10)

        self.tolerance_mode_combo = QComboBox(tolerance_group)
        self.tolerance_mode_combo.setObjectName("combo_track_tolerance_mode")
        self.tolerance_mode_combo.addItem("Dynamic (Per-Piece Joint Slop)", "dynamic")
        self.tolerance_mode_combo.addItem("Fixed Absolute Limit", "fixed")
        form.addRow("Tolerance Mode:", self.tolerance_mode_combo)

        self.slop_per_piece_spin = QDoubleSpinBox(tolerance_group)
        self.slop_per_piece_spin.setObjectName("spin_track_slop_per_piece")
        self.slop_per_piece_spin.setRange(0.5, 10.0)
        self.slop_per_piece_spin.setSingleStep(0.5)
        self.slop_per_piece_spin.setDecimals(1)
        self.slop_per_piece_spin.setSuffix(" mm/piece")
        self.slop_per_piece_spin.setValue(DEFAULT_SLOP_PER_PIECE_MM)
        form.addRow("Slop Per Part:", self.slop_per_piece_spin)

        self.max_gap_ceiling_spin = QDoubleSpinBox(tolerance_group)
        self.max_gap_ceiling_spin.setObjectName("spin_track_max_gap_ceiling")
        self.max_gap_ceiling_spin.setRange(2.0, 50.0)
        self.max_gap_ceiling_spin.setSingleStep(1.0)
        self.max_gap_ceiling_spin.setDecimals(1)
        self.max_gap_ceiling_spin.setSuffix(" mm")
        self.max_gap_ceiling_spin.setValue(DEFAULT_MAX_GAP_CEILING_MM)
        form.addRow("Maximum Allowed Gap:", self.max_gap_ceiling_spin)

        self.angular_deflection_spin = QDoubleSpinBox(tolerance_group)
        self.angular_deflection_spin.setObjectName("spin_track_angular_deflection")
        self.angular_deflection_spin.setRange(1.0, 20.0)
        self.angular_deflection_spin.setSingleStep(0.5)
        self.angular_deflection_spin.setDecimals(1)
        self.angular_deflection_spin.setSuffix(" °")
        self.angular_deflection_spin.setValue(DEFAULT_SLOP_ANGLE_TOLERANCE_DEG)
        form.addRow("Angular Deflection Limit:", self.angular_deflection_spin)

        self.feedback_label = QLabel("", tolerance_group)
        self.feedback_label.setObjectName("lbl_track_tolerance_feedback")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setProperty("role", "muted")
        form.addRow("Calculation:", self.feedback_label)

        root.addWidget(tolerance_group)

        self.dashboard_section = DashboardWidgetPreferencesSection(
            "track_designer",
            config_manager=config_manager,
            event_bus=event_bus,
            parent=self,
        )
        self.show_dashboard_checkbox = self.dashboard_section.show_dashboard_checkbox
        root.addWidget(self.dashboard_section)
        root.addStretch(1)

        self.tolerance_mode_combo.currentIndexChanged.connect(self._on_controls_changed)
        self.slop_per_piece_spin.valueChanged.connect(self._on_controls_changed)
        self.max_gap_ceiling_spin.valueChanged.connect(self._on_controls_changed)
        self.angular_deflection_spin.valueChanged.connect(self._on_controls_changed)

        self.load_settings()

    def _resolve_config_manager(self) -> ConfigManager:
        if self._config_manager is not None:
            return self._config_manager
        return get_config_manager()

    def _initial_preview_piece_count(self) -> int:
        if self._engine is not None:
            count = len(self._engine.graph.pieces)
            if count > 0:
                return count
        return DEFAULT_PREVIEW_PIECE_COUNT

    @property
    def tolerance_mode(self) -> str:
        """Return currently selected tolerance mode (``'dynamic'`` or ``'fixed'``)."""
        data = self.tolerance_mode_combo.currentData()
        return str(data) if data in {"dynamic", "fixed"} else DEFAULT_TOLERANCE_MODE

    def set_preview_piece_count(self, piece_count: int) -> None:
        """Set the circuit piece count used by the live calculation feedback label."""
        self._preview_piece_count = max(1, int(piece_count))
        self._update_feedback_label()

    def format_feedback_text(self, piece_count: int | None = None) -> str:
        """Return the human-readable tolerance calculation summary for ``piece_count``."""
        count = self._preview_piece_count if piece_count is None else max(1, int(piece_count))
        mode = self.tolerance_mode
        allowed_gap = calculate_allowed_gap_mm(
            count,
            tolerance_mode=mode,
            slop_per_piece_mm=float(self.slop_per_piece_spin.value()),
            min_gap_floor_mm=self._min_gap_floor_mm,
            max_gap_ceiling_mm=float(self.max_gap_ceiling_spin.value()),
        )
        angle = float(self.angular_deflection_spin.value())
        if mode == "fixed":
            return (
                f"For any circuit, max allowable closure gap is "
                f"{allowed_gap:.1f} mm at {angle:.1f}° deflection."
            )
        return (
            f"For a {count}-piece circuit, max allowable closure gap is "
            f"{allowed_gap:.1f} mm at {angle:.1f}° deflection."
        )

    def _on_controls_changed(self, *_args: object) -> None:
        self.slop_per_piece_spin.setEnabled(self.tolerance_mode == "dynamic")
        self._update_feedback_label()

    def _update_feedback_label(self) -> None:
        self.feedback_label.setText(self.format_feedback_text())

    def load_settings(self) -> None:
        """Read current Track Designer tolerance settings from ``ConfigManager``."""
        cfg = self._resolve_config_manager()
        section = cfg.get_section(
            "track_designer",
            defaults=DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG,
        )
        mode = str(section.get("tolerance_mode", DEFAULT_TOLERANCE_MODE)).strip().lower()
        mode_index = self.tolerance_mode_combo.findData(mode)
        if mode_index < 0:
            mode_index = 0

        self._min_gap_floor_mm = float(section.get("min_gap_floor_mm", DEFAULT_MIN_GAP_FLOOR_MM))

        widgets = (
            self.tolerance_mode_combo,
            self.slop_per_piece_spin,
            self.max_gap_ceiling_spin,
            self.angular_deflection_spin,
        )
        for widget in widgets:
            widget.blockSignals(True)
        try:
            self.tolerance_mode_combo.setCurrentIndex(mode_index)
            self.slop_per_piece_spin.setValue(
                float(section.get("slop_per_piece_mm", DEFAULT_SLOP_PER_PIECE_MM))
            )
            self.max_gap_ceiling_spin.setValue(
                float(section.get("max_gap_ceiling_mm", DEFAULT_MAX_GAP_CEILING_MM))
            )
            self.angular_deflection_spin.setValue(
                float(section.get("angular_deflection_deg", DEFAULT_SLOP_ANGLE_TOLERANCE_DEG))
            )
        finally:
            for widget in widgets:
                widget.blockSignals(False)

        self._on_controls_changed()
        self.dashboard_section.load_settings()

    def save_settings(self) -> None:
        """Persist tolerance settings into ``ConfigManager`` and notify the analyzer."""
        cfg = self._resolve_config_manager()
        section: dict[str, Any] = cfg.get_section(
            "track_designer",
            defaults=DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG,
        )
        section["tolerance_mode"] = self.tolerance_mode
        section["slop_per_piece_mm"] = float(self.slop_per_piece_spin.value())
        section["min_gap_floor_mm"] = float(self._min_gap_floor_mm)
        section["max_gap_ceiling_mm"] = float(self.max_gap_ceiling_spin.value())
        section["angular_deflection_deg"] = float(self.angular_deflection_spin.value())

        cfg.set_section("track_designer", section)
        cfg.save_config(cfg.get_all())
        self.dashboard_section.save_settings()

        if self._engine is not None:
            self._engine.reload_tolerance_settings()

        self.settings_saved.emit(dict(section))
