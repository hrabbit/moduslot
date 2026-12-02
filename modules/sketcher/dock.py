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

IDLE_PROMPT_TEXT = "Draw a closed track loop with Pen (P), then click Snap."
SNAP_BUTTON_TEXT = "⚡ Snap to Modular Track"
CALCULATING_BUTTON_TEXT = "Calculating..."


class SketcherPropertiesDock(QWidget):
    """280px Inverse Discretizer panel with tolerance slider, on-demand snap, metrics, and BOM."""

    tolerance_changed = Signal(float)
    snap_requested = Signal()
    export_json_requested = Signal()
    send_to_designer_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPropertiesDock")
        self.setMinimumWidth(260)

        self._is_calculating: bool = False
        self._has_closed_loop: bool = False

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

        # Action Button: ⚡ Snap to Modular Track
        self.btn_snap = QPushButton(SNAP_BUTTON_TEXT, self)
        self.btn_snap.setObjectName("btn_snap_modular_track")
        self.btn_snap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_snap.setEnabled(False)
        self.btn_snap.setMinimumHeight(38)
        self.btn_snap.setStyleSheet(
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
        self.btn_snap.clicked.connect(self.snap_requested.emit)
        layout.addWidget(self.btn_snap)

        # Progress Indication
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("bar_sketcher_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress_bar)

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

    def set_snap_enabled(self, enabled: bool) -> None:
        """Enable ``⚡ Snap to Modular Track`` only when a closed loop sketch is available."""
        self._has_closed_loop = bool(enabled)
        self.btn_snap.setEnabled(self._has_closed_loop and not self._is_calculating)

    def set_calculating(self, calculating: bool) -> None:
        """Toggle calculating visual state on the Snap button."""
        self._is_calculating = bool(calculating)
        if self._is_calculating:
            self.btn_snap.setText(CALCULATING_BUTTON_TEXT)
            self.btn_snap.setEnabled(False)
        else:
            self.btn_snap.setText(SNAP_BUTTON_TEXT)
            self.btn_snap.setEnabled(self._has_closed_loop)

    def set_progress(self, percent: int, message: str = "") -> None:
        """Update the progress bar (0..100) and live progress text label."""
        clamped = max(0, min(100, int(percent)))
        self.progress_bar.setValue(clamped)
        if message:
            self.progress_label.setText(message)

    def clear_metrics(self) -> None:
        """Reset all metrics labels, progress bar, export buttons, and BOM table."""
        self.progress_bar.setValue(0)
        self.progress_label.setText(IDLE_PROMPT_TEXT)
        self.loop_status_label.setText("No track fitted yet")
        self.length_label.setText("Fitted: 0.00 m  |  Sketch: 0.00 m")
        self.accuracy_label.setText("Accuracy: --")
        self.overpasses_label.setText("Overpasses: 0")
        self.btn_export_json.setEnabled(False)
        self.btn_send_to_designer.setEnabled(False)
        self.bom_table.setRowCount(0)

    def update_metrics(self, result: SolverResult | None) -> None:
        """Populate metrics summary card, progress bar (100%), export actions, and live BOM."""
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
        self.progress_label.setText("\n".join(summary_lines))

        if result.is_closed:
            status_text = (
                f"✓ Closed Loop (gap {result.gap_mm:.1f} mm, Δθ {result.angle_deflection_deg:.1f}°)"
            )
        else:
            status_text = (
                f"⚠ Open Path (gap {result.gap_mm:.1f} mm, Δθ {result.angle_deflection_deg:.1f}°)"
            )
        self.loop_status_label.setText(status_text)
        self.length_label.setText(f"Fitted: {fitted_m:.2f} m  |  Sketch: {sketch_m:.2f} m")
        self.accuracy_label.setText(f"Accuracy: ± {result.mean_deviation_mm:.1f} mm")
        self.overpasses_label.setText(overpasses_line)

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
