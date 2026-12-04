"""Properties & Diagnostics Dock for the Sketcher module."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.solver import (
    STRATEGY_CONTINUOUS,
    STRATEGY_SECTIONAL,
    SolverResult,
)

GENERATE_BTN_TEXT = "⚡ Generate Track"
GENERATING_BTN_TEXT = "Generating..."


class SketcherPropertiesDock(QWidget):
    """Right-hand 280px Sketcher panel with solver switcher, progress, metrics, BOM & export."""

    strategy_changed = Signal(str)
    generate_requested = Signal()
    track_opacity_changed = Signal(int)
    export_to_designer_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPropertiesDock")
        self.setMinimumWidth(260)

        self._loop_closed: bool = False
        self._is_solving: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Header
        self.header_label = QLabel("SKETCHER", self)
        self.header_label.setObjectName("lbl_sketcher_header")
        self.header_label.setProperty("role", "section_title")
        self.header_label.setStyleSheet(
            "color: #38BDF8; font-weight: 700; letter-spacing: 1px; font-size: 12px;"
        )
        layout.addWidget(self.header_label)

        # Solver Quick Selector directly above Generate Track
        strategy_lbl = QLabel("Solver Strategy:", self)
        strategy_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(strategy_lbl)

        self.strategy_combo = QComboBox(self)
        self.strategy_combo.setObjectName("combo_solver_strategy")
        self.strategy_combo.addItem("Sectional (Chunk-Based)", STRATEGY_SECTIONAL)
        self.strategy_combo.addItem("Continuous Chain", STRATEGY_CONTINUOUS)
        self.strategy_combo.currentIndexChanged.connect(self._on_strategy_index_changed)
        layout.addWidget(self.strategy_combo)

        # Primary Action Button: ⚡ Generate Track
        self.btn_generate = QPushButton(GENERATE_BTN_TEXT, self)
        self.btn_generate.setObjectName("btn_generate_track")
        self.btn_generate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_generate.setEnabled(False)
        self.btn_generate.setMinimumHeight(38)
        self.btn_generate.setStyleSheet(
            "QPushButton {"
            "  background-color: #0284C7; color: #F8FAFC; font-weight: 700;"
            "  border: 1px solid #38BDF8; border-radius: 5px; padding: 8px 12px;"
            "}"
            "QPushButton:hover { background-color: #0EA5E9; }"
            "QPushButton:disabled {"
            "  background-color: #1F2937; color: #64748B; border-color: #374151;"
            "}"
        )
        self.btn_generate.clicked.connect(self.generate_requested.emit)
        layout.addWidget(self.btn_generate)

        # Animated Progress Bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("bar_sketcher_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress_bar)

        self.stage_label = QLabel("Close a sketch loop to enable track generation.", self)
        self.stage_label.setObjectName("lbl_solver_stage")
        self.stage_label.setWordWrap(True)
        self.stage_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self.stage_label)

        # Success Badge & Advisory Failure Banner
        self.success_badge = QLabel("", self)
        self.success_badge.setObjectName("lbl_sketcher_success_badge")
        self.success_badge.setWordWrap(True)
        self.success_badge.setVisible(False)
        self.success_badge.setStyleSheet(
            "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981;"
            "border-radius: 4px; padding: 6px 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.success_badge)

        self.alert_banner = QLabel("", self)
        self.alert_banner.setObjectName("lbl_sketcher_alert_banner")
        self.alert_banner.setWordWrap(True)
        self.alert_banner.setVisible(False)
        self.alert_banner.setStyleSheet(
            "background-color: #451A03; color: #FDE68A; border: 1px solid #F59E0B;"
            "border-radius: 4px; padding: 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.alert_banner)

        # Metrics Card
        self.metrics_card = QFrame(self)
        self.metrics_card.setObjectName("SketcherMetricsCard")
        self.metrics_card.setProperty("role", "card")
        card_layout = QVBoxLayout(self.metrics_card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(4)

        self.sketch_length_label = QLabel("Drawn Sketch: 0.00 m", self.metrics_card)
        self.sketch_length_label.setObjectName("lbl_sketch_length")
        card_layout.addWidget(self.sketch_length_label)

        self.track_length_label = QLabel("Generated Track: -- (ΔL: --)", self.metrics_card)
        self.track_length_label.setObjectName("lbl_track_length")
        card_layout.addWidget(self.track_length_label)

        self.slop_label = QLabel("Loop Closure Slop: --", self.metrics_card)
        self.slop_label.setObjectName("lbl_closure_slop")
        card_layout.addWidget(self.slop_label)

        layout.addWidget(self.metrics_card)

        # Track Opacity Slider (0%..100%, default 85%)
        self.opacity_label = QLabel("Track Opacity: 85%", self)
        self.opacity_label.setObjectName("lbl_track_opacity")
        self.opacity_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(self.opacity_label)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setObjectName("slider_track_opacity")
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(85)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        layout.addWidget(self.opacity_slider)

        # Bill of Materials (BOM)
        bom_hdr = QLabel("Bill of Materials (BOM)", self)
        bom_hdr.setProperty("role", "section_title")
        layout.addWidget(bom_hdr)

        self.bom_table = QTableWidget(0, 3, self)
        self.bom_table.setObjectName("tbl_sketcher_bom")
        self.bom_table.setHorizontalHeaderLabels(["SKU", "Part Name", "Qty"])
        self.bom_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.bom_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.bom_table.setAlternatingRowColors(True)
        self.bom_table.verticalHeader().setVisible(False)
        header = self.bom_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.bom_table, 1)

        # Workflow Hand-Off Button: [ 🚀 Export to Track Designer ]
        self.btn_export_designer = QPushButton("🚀 Export to Track Designer", self)
        self.btn_export_designer.setObjectName("btn_export_to_track_designer")
        self.btn_export_designer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_designer.setEnabled(False)
        self.btn_export_designer.clicked.connect(self.export_to_designer_requested.emit)
        layout.addWidget(self.btn_export_designer)

    @property
    def selected_strategy(self) -> str:
        """Return currently selected solver strategy key."""
        return str(self.strategy_combo.currentData() or STRATEGY_SECTIONAL)

    def set_strategy(self, strategy: str) -> None:
        """Select ``strategy`` in the solver quick-switch dropdown."""
        idx = self.strategy_combo.findData(strategy.strip().lower())
        if idx >= 0:
            self.strategy_combo.setCurrentIndex(idx)

    def _on_strategy_index_changed(self, _idx: int) -> None:
        self.strategy_changed.emit(self.selected_strategy)

    def _on_opacity_changed(self, value: int) -> None:
        clamped = max(0, min(100, int(value)))
        self.opacity_label.setText(f"Track Opacity: {clamped}%")
        self.track_opacity_changed.emit(clamped)

    def set_loop_closed(self, closed: bool) -> None:
        """Enable ``⚡ Generate Track`` strictly when a closed loop is completed."""
        self._loop_closed = bool(closed)
        self.btn_generate.setEnabled(self._loop_closed and not self._is_solving)
        if not self._is_solving:
            if self._loop_closed:
                self.stage_label.setText("Loop closed — click ⚡ Generate Track.")
            else:
                self.stage_label.setText("Close a sketch loop to enable track generation.")

    def set_sketch_length_mm(self, length_mm: float) -> None:
        """Update the Drawn Sketch Length metric."""
        self.sketch_length_label.setText(f"Drawn Sketch: {length_mm / 1000.0:.2f} m")

    def set_solving(self, solving: bool) -> None:
        """Toggle solving visual state on button and progress bar."""
        self._is_solving = bool(solving)
        if self._is_solving:
            self.btn_generate.setText(GENERATING_BTN_TEXT)
            self.btn_generate.setEnabled(False)
        else:
            self.btn_generate.setText(GENERATE_BTN_TEXT)
            self.btn_generate.setEnabled(self._loop_closed)

    def set_progress(self, percent: int, stage: str = "") -> None:
        """Update progress bar value and stage description."""
        clamped = max(0, min(100, int(percent)))
        self.progress_bar.setValue(clamped)
        self.progress_bar.setFormat(f"{clamped}% — {stage}" if stage else f"{clamped}%")
        if stage:
            self.stage_label.setText(stage)

    def clear_track_metrics(self) -> None:
        """Reset generated track metrics, BOM, banners, and Export button."""
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.success_badge.setVisible(False)
        self.success_badge.setText("")
        self.alert_banner.setVisible(False)
        self.alert_banner.setText("")
        self.track_length_label.setText("Generated Track: -- (ΔL: --)")
        self.slop_label.setText("Loop Closure Slop: --")
        self.bom_table.setRowCount(0)
        self.btn_export_designer.setEnabled(False)

    def update_from_result(self, result: SolverResult | None) -> None:
        """Populate diagnostics, metrics card, BOM, and export action from ``SolverResult``."""
        if result is None:
            self.clear_track_metrics()
            return

        sketch_m = result.sketch_length_mm / 1000.0
        self.sketch_length_label.setText(f"Drawn Sketch: {sketch_m:.2f} m")

        if not result.success or not result.is_closed or not result.pieces:
            self.success_badge.setVisible(False)
            self.alert_banner.setText(
                result.failure_reason
                or (
                    f"⚠️ Could not close loop (Δd = {result.gap_mm:.1f} mm, "
                    f"Δθ = {result.angle_deflection_deg:.1f}°)."
                )
            )
            self.alert_banner.setVisible(True)
            self.track_length_label.setText("Generated Track: 0.00 m (ΔL: --)")
            self.slop_label.setText(
                f"Loop Closure Slop: Δd = {result.gap_mm:.1f} mm, "
                f"Δθ = {result.angle_deflection_deg:.1f}°"
            )
            self.bom_table.setRowCount(0)
            self.btn_export_designer.setEnabled(False)
            return

        fitted_m = result.fitted_length_mm / 1000.0
        delta_m = fitted_m - sketch_m
        self.alert_banner.setVisible(False)
        self.success_badge.setText(
            f"✔ Closed Circuit ({len(result.pieces)} pcs) — "
            f"Δd = {result.gap_mm:.1f} mm, Δθ = {result.angle_deflection_deg:.1f}°"
        )
        self.success_badge.setVisible(True)
        self.track_length_label.setText(f"Generated Track: {fitted_m:.2f} m (ΔL: {delta_m:+.2f} m)")
        self.slop_label.setText(
            f"Loop Closure Slop: Δd = {result.gap_mm:.1f} mm, "
            f"Δθ = {result.angle_deflection_deg:.1f}°"
        )

        self.bom_table.setRowCount(len(result.bom))
        for row, item in enumerate(result.bom):
            sku_it = QTableWidgetItem(item.part_number)
            name_it = QTableWidgetItem(item.name)
            qty_it = QTableWidgetItem(str(item.quantity))
            qty_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.bom_table.setItem(row, 0, sku_it)
            self.bom_table.setItem(row, 1, name_it)
            self.bom_table.setItem(row, 2, qty_it)

        self.btn_export_designer.setEnabled(True)
