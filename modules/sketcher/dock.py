"""Right-hand Properties Dock displaying Track Sketcher fitting metrics and live BOM."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.solver import SolverResult


class SketcherPropertiesDock(QWidget):
    """280px properties panel displaying real-time loop status, lengths, accuracy, and BOM."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPropertiesDock")
        self.setMinimumWidth(260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        header = QLabel("Fitting Metrics", self)
        header.setProperty("role", "section_title")
        layout.addWidget(header)

        # Metrics summary card
        metrics_card = QFrame(self)
        metrics_card.setObjectName("SketcherMetricsCard")
        metrics_card.setProperty("role", "card")
        card_layout = QVBoxLayout(metrics_card)
        card_layout.setContentsMargins(10, 10, 10, 10)
        card_layout.setSpacing(6)

        self.loop_status_label = QLabel("No track fitted yet", metrics_card)
        self.loop_status_label.setObjectName("lbl_sketcher_loop_status")
        self.loop_status_label.setWordWrap(True)
        card_layout.addWidget(self.loop_status_label)

        self.length_label = QLabel("Fitted: 0.00 m  |  Sketch: 0.00 m", metrics_card)
        self.length_label.setObjectName("lbl_sketcher_length")
        self.length_label.setProperty("role", "muted")
        self.length_label.setWordWrap(True)
        card_layout.addWidget(self.length_label)

        self.accuracy_label = QLabel("Accuracy: --", metrics_card)
        self.accuracy_label.setObjectName("lbl_sketcher_accuracy")
        self.accuracy_label.setProperty("role", "muted")
        card_layout.addWidget(self.accuracy_label)

        layout.addWidget(metrics_card)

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

    def clear_metrics(self) -> None:
        """Reset all metrics labels and clear the BOM table."""
        self.loop_status_label.setText("No track fitted yet")
        self.length_label.setText("Fitted: 0.00 m  |  Sketch: 0.00 m")
        self.accuracy_label.setText("Accuracy: --")
        self.bom_table.setRowCount(0)

    def update_metrics(self, result: SolverResult | None) -> None:
        """Populate fitting status, length comparison, accuracy, and live BOM table."""
        if result is None or not result.pieces:
            self.clear_metrics()
            return

        if result.is_closed:
            status_text = (
                f"✓ Closed Loop (gap {result.gap_mm:.1f} mm, Δθ {result.angle_deflection_deg:.1f}°)"
            )
        else:
            status_text = (
                f"⚠ Open Path (gap {result.gap_mm:.1f} mm, Δθ {result.angle_deflection_deg:.1f}°)"
            )
        self.loop_status_label.setText(status_text)

        fitted_m = result.fitted_length_mm / 1000.0
        sketch_m = result.sketch_length_mm / 1000.0
        self.length_label.setText(f"Fitted: {fitted_m:.2f} m  |  Sketch: {sketch_m:.2f} m")
        self.accuracy_label.setText(f"Accuracy: ± {result.mean_deviation_mm:.1f} mm")

        self.bom_table.setRowCount(len(result.bom))
        for row, item in enumerate(result.bom):
            sku_item = QTableWidgetItem(item.part_number)
            name_item = QTableWidgetItem(item.name)
            qty_item = QTableWidgetItem(str(item.quantity))
            qty_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.bom_table.setItem(row, 0, sku_item)
            self.bom_table.setItem(row, 1, name_item)
            self.bom_table.setItem(row, 2, qty_item)
