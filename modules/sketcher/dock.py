"""Properties & Diagnostics Dock for the Sketcher module (Properties + Advanced tabs)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.preferences_widget import SketcherSettingsForm
from modules.sketcher.profiles import SketcherProfileManager
from modules.sketcher.solver import (
    STRATEGY_CONTINUOUS,
    STRATEGY_SECTIONAL,
    SolverResult,
)
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.services.event_bus import EventBus

CUSTOM_PROFILE_LABEL = "(Custom / Unsaved)"

GENERATE_BTN_TEXT = "⚡ Generate Track"
GENERATING_BTN_TEXT = "Generating..."

_GENERATE_BTN_STYLE = (
    "QPushButton {"
    "  background-color: #0284C7; color: #F8FAFC; font-weight: 700;"
    "  border: 1px solid #38BDF8; border-radius: 5px; padding: 8px 12px;"
    "}"
    "QPushButton:hover { background-color: #0EA5E9; }"
    "QPushButton:disabled {"
    "  background-color: #1F2937; color: #64748B; border-color: #374151;"
    "}"
)


class SketcherPropertiesDock(QWidget):
    """Right-hand 280px Sketcher dock with Properties and Advanced stacked tabs."""

    strategy_changed = Signal(str)
    generate_requested = Signal()
    track_opacity_changed = Signal(int)
    export_to_designer_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        profile_manager: SketcherProfileManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherPropertiesDock")
        self.setMinimumWidth(260)

        self._config_manager = config_manager
        self._event_bus = event_bus
        self._profile_manager = (
            profile_manager if profile_manager is not None else SketcherProfileManager()
        )
        self._active_profile_name: str | None = None
        self._profile_modified: bool = False
        self._applying_profile: bool = False

        self._loop_closed: bool = False
        self._is_solving: bool = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(6, 6, 6, 6)
        root_layout.setSpacing(6)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("tab_sketcher_dock")
        root_layout.addWidget(self.tab_widget, 1)

        # ------------------------------------------------------------------
        # Tab 0: Properties (Track Generator & Diagnostics)
        # ------------------------------------------------------------------
        self.properties_tab = QWidget(self.tab_widget)
        self.properties_tab.setObjectName("tab_sketcher_properties")
        layout = QVBoxLayout(self.properties_tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Header
        self.header_label = QLabel("SKETCHER", self.properties_tab)
        self.header_label.setObjectName("lbl_sketcher_header")
        self.header_label.setProperty("role", "section_title")
        self.header_label.setStyleSheet(
            "color: #38BDF8; font-weight: 700; letter-spacing: 1px; font-size: 12px;"
        )
        layout.addWidget(self.header_label)

        # Solver Quick Selector directly above Generate Track
        strategy_lbl = QLabel("Solver Strategy:", self.properties_tab)
        strategy_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(strategy_lbl)

        self.strategy_combo = QComboBox(self.properties_tab)
        self.strategy_combo.setObjectName("combo_solver_strategy")
        self.strategy_combo.addItem("Sectional (Chunk-Based)", STRATEGY_SECTIONAL)
        self.strategy_combo.addItem("Continuous Chain", STRATEGY_CONTINUOUS)
        self.strategy_combo.currentIndexChanged.connect(self._on_strategy_index_changed)
        layout.addWidget(self.strategy_combo)

        # Primary Action Button: ⚡ Generate Track
        self.btn_generate = QPushButton(GENERATE_BTN_TEXT, self.properties_tab)
        self.btn_generate.setObjectName("btn_generate_track")
        self.btn_generate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_generate.setEnabled(False)
        self.btn_generate.setMinimumHeight(38)
        self.btn_generate.setStyleSheet(_GENERATE_BTN_STYLE)
        self.btn_generate.clicked.connect(self.generate_requested.emit)
        self.generate_btn = self.btn_generate
        layout.addWidget(self.btn_generate)

        # Animated Progress Bar
        self.progress_bar = QProgressBar(self.properties_tab)
        self.progress_bar.setObjectName("bar_sketcher_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress_bar)

        self.stage_label = QLabel(
            "Close a sketch loop to enable track generation.", self.properties_tab
        )
        self.stage_label.setObjectName("lbl_solver_stage")
        self.stage_label.setWordWrap(True)
        self.stage_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self.stage_label)

        # Success Badge & Advisory Failure Banner
        self.success_badge = QLabel("", self.properties_tab)
        self.success_badge.setObjectName("lbl_sketcher_success_badge")
        self.success_badge.setWordWrap(True)
        self.success_badge.setVisible(False)
        self.success_badge.setStyleSheet(
            "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981;"
            "border-radius: 4px; padding: 6px 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.success_badge)

        self.alert_banner = QLabel("", self.properties_tab)
        self.alert_banner.setObjectName("lbl_sketcher_alert_banner")
        self.alert_banner.setWordWrap(True)
        self.alert_banner.setVisible(False)
        self.alert_banner.setStyleSheet(
            "background-color: #451A03; color: #FDE68A; border: 1px solid #F59E0B;"
            "border-radius: 4px; padding: 8px; font-weight: 600; font-size: 11px;"
        )
        layout.addWidget(self.alert_banner)

        # Metrics Card
        self.metrics_card = QFrame(self.properties_tab)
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
        self.opacity_label = QLabel("Track Opacity: 85%", self.properties_tab)
        self.opacity_label.setObjectName("lbl_track_opacity")
        self.opacity_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(self.opacity_label)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self.properties_tab)
        self.opacity_slider.setObjectName("slider_track_opacity")
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(85)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        layout.addWidget(self.opacity_slider)

        # Bill of Materials (BOM)
        bom_hdr = QLabel("Bill of Materials (BOM)", self.properties_tab)
        bom_hdr.setProperty("role", "section_title")
        layout.addWidget(bom_hdr)

        self.bom_table = QTableWidget(0, 3, self.properties_tab)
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
        self.btn_export_designer = QPushButton("🚀 Export to Track Designer", self.properties_tab)
        self.btn_export_designer.setObjectName("btn_export_to_track_designer")
        self.btn_export_designer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_designer.setEnabled(False)
        self.btn_export_designer.clicked.connect(self.export_to_designer_requested.emit)
        layout.addWidget(self.btn_export_designer)

        self.tab_widget.addTab(self.properties_tab, "Properties")

        # ------------------------------------------------------------------
        # Tab 1: Advanced (Profiles Bar + Live Preferences + Pinned Generate)
        # ------------------------------------------------------------------
        self.advanced_tab = QWidget(self.tab_widget)
        self.advanced_tab.setObjectName("tab_sketcher_advanced")
        adv_layout = QVBoxLayout(self.advanced_tab)
        adv_layout.setContentsMargins(6, 6, 6, 6)
        adv_layout.setSpacing(8)

        # Pinned Profiles bar above the scrollable settings form
        profiles_box = QGroupBox("Profiles", self.advanced_tab)
        profiles_box.setObjectName("grp_sketcher_profiles")
        profiles_layout = QVBoxLayout(profiles_box)
        profiles_layout.setContentsMargins(8, 10, 8, 8)
        profiles_layout.setSpacing(6)

        combo_row = QHBoxLayout()
        combo_row.setSpacing(4)
        self.profile_combo = QComboBox(profiles_box)
        self.profile_combo.setObjectName("combo_sketcher_profile")
        self.profile_combo.activated.connect(self._on_profile_activated)
        combo_row.addWidget(self.profile_combo, 1)

        self.profile_modified_label = QLabel("(Modified)", profiles_box)
        self.profile_modified_label.setObjectName("lbl_profile_modified")
        self.profile_modified_label.setStyleSheet(
            "color: #F59E0B; font-weight: 700; font-size: 10px;"
        )
        self.profile_modified_label.setVisible(False)
        combo_row.addWidget(self.profile_modified_label)
        profiles_layout.addLayout(combo_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.save_profile_btn = QPushButton("Save As...", profiles_box)
        self.save_profile_btn.setObjectName("btn_save_profile_as")
        self.save_profile_btn.clicked.connect(self._on_save_profile_clicked)
        btn_row.addWidget(self.save_profile_btn)

        self.update_profile_btn = QPushButton("Update", profiles_box)
        self.update_profile_btn.setObjectName("btn_update_profile")
        self.update_profile_btn.setEnabled(False)
        self.update_profile_btn.clicked.connect(self._on_update_profile_clicked)
        btn_row.addWidget(self.update_profile_btn)

        self.delete_profile_btn = QPushButton("Delete", profiles_box)
        self.delete_profile_btn.setObjectName("btn_delete_profile")
        self.delete_profile_btn.setEnabled(False)
        self.delete_profile_btn.clicked.connect(self._on_delete_profile_clicked)
        btn_row.addWidget(self.delete_profile_btn)
        profiles_layout.addLayout(btn_row)
        adv_layout.addWidget(profiles_box)

        self.advanced_scroll = QScrollArea(self.advanced_tab)
        self.advanced_scroll.setWidgetResizable(True)
        self.advanced_settings_form = SketcherSettingsForm(
            config_manager=config_manager,
            event_bus=event_bus,
            live_save=True,
            parent=self.advanced_scroll,
        )
        self.advanced_settings_form.settings_changed.connect(self._on_advanced_settings_edited)
        self.advanced_scroll.setWidget(self.advanced_settings_form)
        adv_layout.addWidget(self.advanced_scroll, 1)

        # Pinned footer in Advanced tab: ⚡ Generate Track + progress & compact status
        self.advanced_generate_btn = QPushButton(GENERATE_BTN_TEXT, self.advanced_tab)
        self.advanced_generate_btn.setObjectName("btn_advanced_generate_track")
        self.advanced_generate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_generate_btn.setEnabled(False)
        self.advanced_generate_btn.setMinimumHeight(36)
        self.advanced_generate_btn.setStyleSheet(_GENERATE_BTN_STYLE)
        self.advanced_generate_btn.clicked.connect(self.generate_requested.emit)
        adv_layout.addWidget(self.advanced_generate_btn)

        self.advanced_progress_bar = QProgressBar(self.advanced_tab)
        self.advanced_progress_bar.setObjectName("bar_advanced_progress")
        self.advanced_progress_bar.setRange(0, 100)
        self.advanced_progress_bar.setValue(0)
        self.advanced_progress_bar.setTextVisible(True)
        self.advanced_progress_bar.setFormat("%p%")
        self.advanced_progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        adv_layout.addWidget(self.advanced_progress_bar)

        self.advanced_status_label = QLabel(
            "Close a sketch loop to enable track generation.", self.advanced_tab
        )
        self.advanced_status_label.setObjectName("lbl_advanced_status")
        self.advanced_status_label.setWordWrap(True)
        self.advanced_status_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        adv_layout.addWidget(self.advanced_status_label)

        self.tab_widget.addTab(self.advanced_tab, "Advanced")
        self._init_profiles_bar()

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    @property
    def profile_manager(self) -> SketcherProfileManager:
        """Return the ``SketcherProfileManager`` bound to the Advanced tab."""
        return self._profile_manager

    @property
    def is_profile_modified(self) -> bool:
        """Return True when an active saved profile has unsaved parameter tweaks."""
        return self._profile_modified

    def _init_profiles_bar(self) -> None:
        cfg_active = self._cfg().get("sketcher", "active_profile")
        active_name = str(cfg_active).strip() if isinstance(cfg_active, str) and cfg_active else ""
        self.refresh_profiles_combo(selected_name=active_name or None)

    def refresh_profiles_combo(self, selected_name: str | None = None) -> None:
        """Rebuild ``profile_combo`` from saved profiles and select ``selected_name``."""
        self.profile_combo.blockSignals(True)
        try:
            self.profile_combo.clear()
            self.profile_combo.addItem(CUSTOM_PROFILE_LABEL, "")
            for name in self._profile_manager.list_profiles():
                self.profile_combo.addItem(name, name)

            target_idx = 0
            if selected_name:
                found = self.profile_combo.findData(selected_name)
                if found > 0:
                    target_idx = found
            self.profile_combo.setCurrentIndex(target_idx)
        finally:
            self.profile_combo.blockSignals(False)

        data = str(self.profile_combo.currentData() or "")
        self._active_profile_name = data or None
        self._set_profile_modified(False)
        self._sync_profile_buttons()

    def _sync_profile_buttons(self) -> None:
        has_saved = self._active_profile_name is not None
        self.update_profile_btn.setEnabled(has_saved)
        self.delete_profile_btn.setEnabled(has_saved)

    def _set_profile_modified(self, modified: bool) -> None:
        self._profile_modified = bool(modified) and self._active_profile_name is not None
        self.profile_modified_label.setVisible(self._profile_modified)

    def _persist_active_profile_name(self, name: str | None) -> None:
        cfg = self._cfg()
        cfg.set("sketcher", "active_profile", name)
        cfg.save_config(cfg.get_all())

    def _notify_profile_status(self, message: str) -> None:
        self.advanced_status_label.setText(message)
        if self._event_bus is not None:
            self._event_bus.toast_requested.emit("Sketcher Profiles", message, "info")

    def _on_advanced_settings_edited(self, _values: dict[str, object]) -> None:
        if self._applying_profile:
            return
        if self._active_profile_name is not None:
            self._set_profile_modified(True)

    def _on_profile_activated(self, index: int) -> None:
        name = str(self.profile_combo.itemData(index) or "")
        if not name:
            self._active_profile_name = None
            self._set_profile_modified(False)
            self._sync_profile_buttons()
            self._persist_active_profile_name(None)
            return

        settings = self._profile_manager.get_profile(name)
        if settings is None:
            self.refresh_profiles_combo(selected_name=None)
            return

        self._applying_profile = True
        try:
            self.advanced_settings_form.apply_settings(settings, persist=True)
        finally:
            self._applying_profile = False

        self._active_profile_name = name
        self._set_profile_modified(False)
        self._sync_profile_buttons()
        self._persist_active_profile_name(name)
        self._notify_profile_status(f"Loaded profile '{name}'.")

    def _on_save_profile_clicked(self) -> None:
        default_name = self._active_profile_name or ""
        name, ok = QInputDialog.getText(
            self,
            "Save Sketcher Profile",
            "Profile name:",
            text=default_name,
        )
        if not ok:
            return
        clean = name.strip()
        if not clean:
            self._notify_profile_status("Profile name cannot be empty.")
            return

        overwrite = False
        if self._profile_manager.get_profile(clean) is not None:
            reply = QMessageBox.question(
                self,
                "Overwrite Profile",
                f"Profile '{clean}' already exists. Overwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            overwrite = True

        self._profile_manager.save_profile(
            clean,
            self.advanced_settings_form.get_settings(),
            overwrite=overwrite,
        )
        self.refresh_profiles_combo(selected_name=clean)
        self._persist_active_profile_name(clean)
        self._notify_profile_status(f"Saved profile '{clean}'.")

    def _on_update_profile_clicked(self) -> None:
        if not self._active_profile_name:
            return
        name = self._active_profile_name
        self._profile_manager.update_profile(name, self.advanced_settings_form.get_settings())
        self._set_profile_modified(False)
        self._notify_profile_status(f"Updated profile '{name}'.")

    def _on_delete_profile_clicked(self) -> None:
        if not self._active_profile_name:
            return
        name = self._active_profile_name
        reply = QMessageBox.question(
            self,
            "Delete Profile",
            f"Delete saved profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._profile_manager.delete_profile(name)
        self.refresh_profiles_combo(selected_name=None)
        self._persist_active_profile_name(None)
        self._notify_profile_status(f"Deleted profile '{name}'.")

    def sync_advanced_settings(self) -> None:
        """Reload Advanced tab controls from ``ConfigManager`` (bidirectional sync)."""
        self.advanced_settings_form.load_settings()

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
        """Enable ``⚡ Generate Track`` buttons strictly when a closed loop is completed."""
        self._loop_closed = bool(closed)
        can_generate = self._loop_closed and not self._is_solving
        self.btn_generate.setEnabled(can_generate)
        self.advanced_generate_btn.setEnabled(can_generate)
        if not self._is_solving:
            msg = (
                "Loop closed — click ⚡ Generate Track."
                if self._loop_closed
                else "Close a sketch loop to enable track generation."
            )
            self.stage_label.setText(msg)
            self.advanced_status_label.setText(msg)

    def set_sketch_length_mm(self, length_mm: float) -> None:
        """Update the Drawn Sketch Length metric."""
        self.sketch_length_label.setText(f"Drawn Sketch: {length_mm / 1000.0:.2f} m")

    def set_solving(self, solving: bool) -> None:
        """Toggle solving visual state on both Generate buttons and progress bars."""
        self._is_solving = bool(solving)
        if self._is_solving:
            self.btn_generate.setText(GENERATING_BTN_TEXT)
            self.btn_generate.setEnabled(False)
            self.advanced_generate_btn.setText(GENERATING_BTN_TEXT)
            self.advanced_generate_btn.setEnabled(False)
        else:
            self.btn_generate.setText(GENERATE_BTN_TEXT)
            self.btn_generate.setEnabled(self._loop_closed)
            self.advanced_generate_btn.setText(GENERATE_BTN_TEXT)
            self.advanced_generate_btn.setEnabled(self._loop_closed)

    def set_progress(self, percent: int, stage: str = "") -> None:
        """Update both progress bars and stage descriptions."""
        clamped = max(0, min(100, int(percent)))
        fmt = f"{clamped}% — {stage}" if stage else f"{clamped}%"
        self.progress_bar.setValue(clamped)
        self.progress_bar.setFormat(fmt)
        self.advanced_progress_bar.setValue(clamped)
        self.advanced_progress_bar.setFormat(fmt)
        if stage:
            self.stage_label.setText(stage)
            self.advanced_status_label.setText(stage)

    def clear_track_metrics(self) -> None:
        """Reset generated track metrics, BOM, banners, and Export button."""
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.advanced_progress_bar.setValue(0)
        self.advanced_progress_bar.setFormat("%p%")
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
            fail_text = result.failure_reason or (
                f"⚠️ Could not close loop (Δd = {result.gap_mm:.1f} mm, "
                f"Δθ = {result.angle_deflection_deg:.1f}°)."
            )
            self.alert_banner.setText(fail_text)
            self.alert_banner.setVisible(True)
            self.advanced_status_label.setText(fail_text)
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
        summary = (
            f"✔ Closed Circuit ({len(result.pieces)} pcs) — "
            f"Δd = {result.gap_mm:.1f} mm, Δθ = {result.angle_deflection_deg:.1f}°"
        )
        self.success_badge.setText(summary)
        self.success_badge.setVisible(True)
        self.advanced_status_label.setText(summary)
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
