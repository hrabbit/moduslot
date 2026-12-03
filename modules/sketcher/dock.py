"""Right-hand Inverse Discretizer inspector dock for Track Sketcher."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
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

from modules.sketcher.solver import DEFAULT_TRACING_TOLERANCE, SolverResult

IDLE_PROMPT_TEXT = "Draw a track loop with Line / Bézier (P), then click Process."
PROCESS_BUTTON_TEXT = "⚡ Process"
CALCULATING_BUTTON_TEXT = "Processing..."


def format_progress_bar_text(percent: int, stage_text: str = "") -> str:
    """Format progress bar status as ``'[████████░░] 80% — Stage...'``."""
    clamped = max(0, min(100, int(percent)))
    filled = round(clamped / 10)
    bar = "█" * filled + "░" * (10 - filled)
    if stage_text:
        return f"[{bar}] {clamped}% — {stage_text}"
    return f"[{bar}] {clamped}%"


class SketcherPropertiesDock(QWidget):
    """280px Inverse Discretizer panel with tolerance slider, Process action, warnings, and BOM."""

    tolerance_changed = Signal(float)
    track_opacity_changed = Signal(int)
    snap_requested = Signal()
    process_requested = Signal()
    clear_track_requested = Signal()
    export_json_requested = Signal()
    send_to_designer_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPropertiesDock")
        self.setMinimumWidth(260)

        self._is_calculating: bool = False
        self._has_drawable_stroke: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # Header: INVERSE DISCRETIZER
        self.header_label = QLabel("INVERSE DISCRETIZER", self)
        self.header_label.setObjectName("lbl_inverse_discretizer_header")
        self.header_label.setProperty("role", "section_title")
        self.header_label.setStyleSheet(
            "color: #00E5FF; font-weight: 700; letter-spacing: 1px; font-size: 12px;"
        )
        layout.addWidget(self.header_label)

        # Tracing Tolerance Control
        default_pct = round(DEFAULT_TRACING_TOLERANCE * 100)
        self.tolerance_label = QLabel(
            f"Tracing Tolerance: {DEFAULT_TRACING_TOLERANCE:.2f}",
            self,
        )
        self.tolerance_label.setObjectName("lbl_tracing_tolerance")
        self.tolerance_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(self.tolerance_label)

        self.tolerance_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.tolerance_slider.setObjectName("slider_tracing_tolerance")
        self.tolerance_slider.setRange(0, 100)
        self.tolerance_slider.setValue(default_pct)
        self.tolerance_slider.setToolTip(
            "0.00 = Strict Tracing (high fidelity)  |  1.00 = Loose Creative Flow (smoother)"
        )
        self.tolerance_slider.valueChanged.connect(self._on_tolerance_slider_changed)
        layout.addWidget(self.tolerance_slider)

        bounds_row = QHBoxLayout()
        bounds_row.setContentsMargins(0, 0, 0, 0)
        bounds_row.setSpacing(4)
        self.strict_label = QLabel("Strict Tracing", self)
        self.strict_label.setProperty("role", "muted")
        self.strict_label.setStyleSheet("color: #94A3B8; font-size: 10px;")
        self.loose_label = QLabel("Loose Creative Flow", self)
        self.loose_label.setProperty("role", "muted")
        self.loose_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.loose_label.setStyleSheet("color: #94A3B8; font-size: 10px;")
        bounds_row.addWidget(self.strict_label)
        bounds_row.addStretch(1)
        bounds_row.addWidget(self.loose_label)
        layout.addLayout(bounds_row)

        # Track Opacity Control (0%..100%, default 85%)
        self.track_opacity_label = QLabel("Track Opacity: 85%", self)
        self.track_opacity_label.setObjectName("lbl_track_opacity")
        self.track_opacity_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(self.track_opacity_label)

        self.track_opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.track_opacity_slider.setObjectName("slider_track_opacity")
        self.track_opacity_slider.setRange(0, 100)
        self.track_opacity_slider.setValue(85)
        self.track_opacity_slider.setToolTip(
            "Adjust placed modular track opacity (0–100%) to inspect against underlying sketch"
        )
        self.track_opacity_slider.valueChanged.connect(self._on_track_opacity_slider_changed)
        layout.addWidget(self.track_opacity_slider)

        # Action Button: ⚡ Process
        self.btn_process = QPushButton(PROCESS_BUTTON_TEXT, self)
        self.btn_process.setObjectName("btn_process_modular_track")
        self.btn_process.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_process.setEnabled(False)
        self.btn_process.setMinimumHeight(38)
        self.btn_process.setStyleSheet(
            "QPushButton {"
            "  background-color: #06B6D4;"
            "  color: #0B0F19;"
            "  font-weight: 700;"
            "  border: 1px solid #22D3EE;"
            "  border-radius: 5px;"
            "  padding: 8px 12px;"
            "}"
            "QPushButton:hover { background-color: #22D3EE; }"
            "QPushButton:disabled {"
            "  background-color: #1F2937;"
            "  color: #64748B;"
            "  border-color: #374151;"
            "}"
        )
        self.btn_process.clicked.connect(self._on_process_clicked)
        self.btn_snap = self.btn_process
        layout.addWidget(self.btn_process)

        # Prominent Progress Bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("bar_sketcher_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress_bar)

        # Prominent Closure Status Badge (Case A: Closed)
        self.closure_badge = QLabel("", self)
        self.closure_badge.setObjectName("lbl_sketcher_closure_badge")
        self.closure_badge.setWordWrap(True)
        self.closure_badge.setVisible(False)
        self.closure_badge.setStyleSheet(
            "background-color: #064E3B; color: #6EE7B7; "
            "border: 1px solid #10B981; border-radius: 4px; "
            "padding: 6px 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.closure_badge)

        # Prominent Unclosed Warning Banner (Case B: Unclosed Gap)
        self.warning_banner = QLabel("", self)
        self.warning_banner.setObjectName("lbl_sketcher_unclosed_warning")
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setVisible(False)
        self.warning_banner.setStyleSheet(
            "background-color: #451A03; color: #FDE68A; "
            "border: 1px solid #F59E0B; border-radius: 4px; "
            "padding: 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.warning_banner)

        # Pre-solve Scale / Space Conformance Notice
        self.scale_notice_banner = QLabel("", self)
        self.scale_notice_banner.setObjectName("lbl_sketcher_scale_notice")
        self.scale_notice_banner.setWordWrap(True)
        self.scale_notice_banner.setVisible(False)
        self.scale_notice_banner.setStyleSheet(
            "background-color: #1E3A5F; color: #BAE6FD; "
            "border: 1px solid #38BDF8; border-radius: 4px; "
            "padding: 6px 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.scale_notice_banner)

        # Status & Result Metrics Summary Card
        self.metrics_card = QFrame(self)
        self.metrics_card.setObjectName("SketcherMetricsCard")
        self.metrics_card.setProperty("role", "card")
        card_layout = QVBoxLayout(self.metrics_card)
        card_layout.setContentsMargins(10, 10, 10, 10)
        card_layout.setSpacing(4)

        self.progress_label = QLabel(IDLE_PROMPT_TEXT, self.metrics_card)
        self.progress_label.setObjectName("lbl_sketcher_progress")
        self.progress_label.setWordWrap(True)
        self.progress_label.setStyleSheet("font-family: monospace; font-size: 11px;")
        card_layout.addWidget(self.progress_label)

        self.loop_status_label = QLabel("No track fitted yet", self.metrics_card)
        self.loop_status_label.setObjectName("lbl_sketcher_loop_status")
        self.loop_status_label.setWordWrap(True)
        self.loop_status_label.setVisible(False)
        card_layout.addWidget(self.loop_status_label)

        self.length_label = QLabel("Fitted: 0.00 m  |  Sketch: 0.00 m", self.metrics_card)
        self.length_label.setObjectName("lbl_sketcher_length")
        self.length_label.setProperty("role", "muted")
        self.length_label.setWordWrap(True)
        self.length_label.setVisible(False)
        card_layout.addWidget(self.length_label)

        self.accuracy_label = QLabel("Accuracy: --", self.metrics_card)
        self.accuracy_label.setObjectName("lbl_sketcher_accuracy")
        self.accuracy_label.setProperty("role", "muted")
        self.accuracy_label.setVisible(False)
        card_layout.addWidget(self.accuracy_label)

        self.overpasses_label = QLabel("Overpasses: 0", self.metrics_card)
        self.overpasses_label.setObjectName("lbl_sketcher_overpasses")
        self.overpasses_label.setProperty("role", "muted")
        self.overpasses_label.setVisible(False)
        card_layout.addWidget(self.overpasses_label)

        layout.addWidget(self.metrics_card)

        # Export & Next Step Actions
        self.btn_clear_track = QPushButton("🗑️ Clear Track", self)
        self.btn_clear_track.setObjectName("btn_clear_generated_track")
        self.btn_clear_track.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_track.setEnabled(False)
        self.btn_clear_track.setToolTip(
            "Clear generated modular track pieces while keeping drawn sketch and space intact"
        )
        self.btn_clear_track.clicked.connect(self.clear_track_requested.emit)
        layout.addWidget(self.btn_clear_track)

        self.btn_export_json = QPushButton("💾 Export TrackSet JSON", self)
        self.btn_export_json.setObjectName("btn_export_trackset_json")
        self.btn_export_json.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_json.setEnabled(False)
        self.btn_export_json.clicked.connect(self.export_json_requested.emit)
        layout.addWidget(self.btn_export_json)

        self.btn_send_to_designer = QPushButton("🚀 Send to Track Designer as Seed", self)
        self.btn_send_to_designer.setObjectName("btn_send_to_track_designer")
        self.btn_send_to_designer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send_to_designer.setEnabled(False)
        self.btn_send_to_designer.clicked.connect(self.send_to_designer_requested.emit)
        layout.addWidget(self.btn_send_to_designer)

        # Live Bill of Materials (BOM)
        bom_header = QLabel("Bill of Materials (BOM)", self)
        bom_header.setProperty("role", "section_title")
        layout.addWidget(bom_header)

        self.bom_table = QTableWidget(0, 3, self)
        self.bom_table.setObjectName("tbl_sketcher_bom")
        self.bom_table.setHorizontalHeaderLabels(["SKU", "Name", "Qty"])
        self.bom_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.bom_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.bom_table.setAlternatingRowColors(True)
        self.bom_table.verticalHeader().setVisible(False)

        h_header = self.bom_table.horizontalHeader()
        h_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        layout.addWidget(self.bom_table, 1)

    @property
    def tolerance(self) -> float:
        """Return the current tracing tolerance in ``[0.00, 1.00]``."""
        return self.tolerance_slider.value() / 100.0

    def set_tolerance(self, value: float) -> None:
        """Set the tracing tolerance slider programmatically."""
        clamped = max(0.0, min(1.0, float(value)))
        self.tolerance_slider.setValue(round(clamped * 100))

    def _on_tolerance_slider_changed(self, raw_val: int) -> None:
        tol = raw_val / 100.0
        self.tolerance_label.setText(f"Tracing Tolerance: {tol:.2f}")
        self.tolerance_changed.emit(tol)

    def _on_track_opacity_slider_changed(self, raw_val: int) -> None:
        clamped = max(0, min(100, int(raw_val)))
        self.track_opacity_label.setText(f"Track Opacity: {clamped}%")
        self.track_opacity_changed.emit(clamped)

    def set_scale_notice(self, message: str | None) -> None:
        """Display or hide a pre-solve space/scale conformance notice banner."""
        if message:
            self.scale_notice_banner.setText(message)
            self.scale_notice_banner.setVisible(True)
        else:
            self.scale_notice_banner.setText("")
            self.scale_notice_banner.setVisible(False)

    def _on_process_clicked(self) -> None:
        self.process_requested.emit()
        self.snap_requested.emit()

    def set_snap_enabled(self, enabled: bool) -> None:
        """Enable ``⚡ Process`` when a drawable stroke is available."""
        self._has_drawable_stroke = bool(enabled)
        self.btn_process.setEnabled(self._has_drawable_stroke and not self._is_calculating)

    def set_calculating(self, calculating: bool) -> None:
        """Toggle processing visual state on the Process button."""
        self._is_calculating = bool(calculating)
        if self._is_calculating:
            self.btn_process.setText(CALCULATING_BUTTON_TEXT)
            self.btn_process.setEnabled(False)
        else:
            self.btn_process.setText(PROCESS_BUTTON_TEXT)
            self.btn_process.setEnabled(self._has_drawable_stroke)

    def set_progress(self, percent: int, message: str = "") -> None:
        """Update the progress bar (0..100) and formatted stage text."""
        clamped = max(0, min(100, int(percent)))
        self.progress_bar.setValue(clamped)
        formatted = format_progress_bar_text(clamped, message)
        self.progress_bar.setFormat(formatted)
        if message:
            self.progress_label.setText(formatted)

    def clear_metrics(self) -> None:
        """Reset all metrics labels, banners, progress bar, export buttons, and BOM table."""
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.progress_label.setText(IDLE_PROMPT_TEXT)
        self.closure_badge.setVisible(False)
        self.closure_badge.setText("")
        self.warning_banner.setVisible(False)
        self.warning_banner.setText("")
        self.scale_notice_banner.setVisible(False)
        self.scale_notice_banner.setText("")
        self.loop_status_label.setText("No track fitted yet")
        self.length_label.setText("Fitted: 0.00 m  |  Sketch: 0.00 m")
        self.accuracy_label.setText("Accuracy: --")
        self.overpasses_label.setText("Overpasses: 0")
        self.btn_clear_track.setEnabled(False)
        self.btn_export_json.setEnabled(False)
        self.btn_send_to_designer.setEnabled(False)
        self.bom_table.setRowCount(0)

    def update_metrics(self, result: SolverResult | None) -> None:
        """Populate closure badge or unclosed warning banner, metrics card, actions, and BOM."""
        if result is None or not result.pieces:
            self.clear_metrics()
            return

        fitted_m = result.fitted_length_mm / 1000.0
        sketch_m = result.sketch_length_mm / 1000.0
        overpass_count = len(result.overpasses)
        if overpass_count > 0:
            angles_str = ", ".join(f"{round(ov.angle_deg)}°" for ov in result.overpasses)
            overpasses_line = f"Overpasses: {overpass_count} ({angles_str})"
        else:
            overpasses_line = "Overpasses: 0"

        summary_lines = [
            f"Snapped {len(result.pieces)} pcs ({fitted_m:.2f}m)",
            f"Slop: Δd={result.gap_mm:.2f}mm, Δθ={result.angle_deflection_deg:.2f}°",
            f"Centerline Err: {result.mean_deviation_mm:.1f}mm",
            overpasses_line,
        ]
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat(format_progress_bar_text(100, "Complete"))
        self.progress_label.setText("\n".join(summary_lines))

        if result.is_closed:
            status_text = (
                f"✅ Closed Circuit (Slop: Δd = {result.gap_mm:.1f}mm, "
                f"Δθ = {result.angle_deflection_deg:.1f}°)"
            )
            self.closure_badge.setText(status_text)
            self.closure_badge.setVisible(True)
            self.warning_banner.setVisible(False)
            self.warning_banner.setText("")
        else:
            status_text = (
                f"⚠ Open Path (gap {result.gap_mm:.1f} mm, Δθ {result.angle_deflection_deg:.1f}°)"
            )
            warning_text = (
                f"⚠️ Circuit could not be fully closed within tolerance "
                f"(Gap: Δd = {result.gap_mm:.1f} mm, Δθ = {result.angle_deflection_deg:.1f}°). "
                "You can tweak the drawn stroke, adjust the tolerance slider, "
                "or bridge the gap in Track Designer."
            )
            self.closure_badge.setVisible(False)
            self.closure_badge.setText("")
            self.warning_banner.setText(warning_text)
            self.warning_banner.setVisible(True)

        self.loop_status_label.setText(status_text)
        self.length_label.setText(f"Fitted: {fitted_m:.2f} m  |  Sketch: {sketch_m:.2f} m")
        self.accuracy_label.setText(f"Accuracy: ± {result.mean_deviation_mm:.1f} mm")
        self.overpasses_label.setText(overpasses_line)

        # Next-step actions remain fully enabled even on unclosed best-effort tracks
        self.btn_clear_track.setEnabled(True)
        self.btn_export_json.setEnabled(True)
        self.btn_send_to_designer.setEnabled(True)

        self.bom_table.setRowCount(len(result.bom))
        for row, item in enumerate(result.bom):
            sku_item = QTableWidgetItem(item.part_number)
            name_item = QTableWidgetItem(item.name)
            qty_item = QTableWidgetItem(str(item.quantity))
            qty_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.bom_table.setItem(row, 0, sku_item)
            self.bom_table.setItem(row, 1, name_item)
            self.bom_table.setItem(row, 2, qty_item)
