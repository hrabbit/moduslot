"""Properties & Diagnostics Dock for Sketcher (Persistent Header + Properties & Profiles tabs)."""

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
from modules.sketcher.profiles import DEFAULT_PROFILE_NAME, SketcherProfileManager
from modules.sketcher.solver import (
    STRATEGY_CONTINUOUS,
    STRATEGY_SECTIONAL,
    SolverResult,
)
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.services.event_bus import EventBus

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
    """Right-hand Sketcher dock with persistent Generate/Profile header and Properties/Profiles."""

    strategy_changed = Signal(str)
    generate_requested = Signal()
    track_opacity_changed = Signal(int)
    export_to_designer_requested = Signal()
    profile_changed = Signal(str)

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
        self._active_profile_name: str = DEFAULT_PROFILE_NAME
        self._profile_modified: bool = False
        self._applying_profile: bool = False

        self._loop_closed: bool = False
        self._is_solving: bool = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # ------------------------------------------------------------------
        # A. Persistent Header (Always Visible Above Tabs)
        # ------------------------------------------------------------------
        self.header_label = QLabel("SKETCHER", self)
        self.header_label.setObjectName("lbl_sketcher_header")
        self.header_label.setProperty("role", "section_title")
        self.header_label.setStyleSheet(
            "color: #38BDF8; font-weight: 700; letter-spacing: 1px; font-size: 12px;"
        )
        root_layout.addWidget(self.header_label)

        # Active Profile Selector Row
        profile_row = QHBoxLayout()
        profile_row.setSpacing(6)
        profile_lbl = QLabel("Profile:", self)
        profile_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        profile_row.addWidget(profile_lbl)

        self.profile_combo = QComboBox(self)
        self.profile_combo.setObjectName("combo_sketcher_profile")
        self.profile_combo.activated.connect(self._on_profile_activated)
        profile_row.addWidget(self.profile_combo, 1)
        root_layout.addLayout(profile_row)

        # Primary Generate Action (anchored above tabs)
        self.btn_generate = QPushButton(GENERATE_BTN_TEXT, self)
        self.btn_generate.setObjectName("btn_generate_track")
        self.btn_generate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_generate.setEnabled(False)
        self.btn_generate.setMinimumHeight(38)
        self.btn_generate.setStyleSheet(_GENERATE_BTN_STYLE)
        self.btn_generate.clicked.connect(self.generate_requested.emit)
        self.generate_btn = self.btn_generate
        root_layout.addWidget(self.btn_generate)

        # Shared Progress Bar & Stage Label (always visible on both tabs)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setObjectName("bar_sketcher_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root_layout.addWidget(self.progress_bar)

        self.stage_label = QLabel("Close a sketch loop to enable track generation.", self)
        self.stage_label.setObjectName("lbl_solver_stage")
        self.stage_label.setWordWrap(True)
        self.stage_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        root_layout.addWidget(self.stage_label)

        # ------------------------------------------------------------------
        # B. Two-Tab Container (Properties + Profiles)
        # ------------------------------------------------------------------
        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("tab_sketcher_dock")
        root_layout.addWidget(self.tab_widget, 1)

        # Tab 0: Properties (Runtime Diagnostics & Output Controls)
        self.properties_tab = QWidget(self.tab_widget)
        self.properties_tab.setObjectName("tab_sketcher_properties")
        layout = QVBoxLayout(self.properties_tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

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

        # Tab 1: Profiles (Deferred-Commit Settings Form + Profile Action Bar)
        self.profiles_tab = QWidget(self.tab_widget)
        self.profiles_tab.setObjectName("tab_sketcher_profiles")
        prof_layout = QVBoxLayout(self.profiles_tab)
        prof_layout.setContentsMargins(6, 6, 6, 6)
        prof_layout.setSpacing(8)

        # Pinned Profile Management Action Bar
        actions_box = QGroupBox("Profile Actions", self.profiles_tab)
        actions_box.setObjectName("grp_sketcher_profiles")
        actions_layout = QVBoxLayout(actions_box)
        actions_layout.setContentsMargins(8, 10, 8, 8)
        actions_layout.setSpacing(6)

        status_row = QHBoxLayout()
        status_row.setSpacing(4)
        self.editing_profile_label = QLabel(f"Editing: {DEFAULT_PROFILE_NAME}", actions_box)
        self.editing_profile_label.setObjectName("lbl_editing_profile")
        self.editing_profile_label.setStyleSheet("font-weight: 600; font-size: 11px;")
        status_row.addWidget(self.editing_profile_label, 1)

        self.profile_modified_label = QLabel("(Modified)", actions_box)
        self.profile_modified_label.setObjectName("lbl_profile_modified")
        self.profile_modified_label.setStyleSheet(
            "color: #F59E0B; font-weight: 700; font-size: 10px;"
        )
        self.profile_modified_label.setVisible(False)
        status_row.addWidget(self.profile_modified_label)
        actions_layout.addLayout(status_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.save_profile_btn = QPushButton("Save As...", actions_box)
        self.save_profile_btn.setObjectName("btn_save_profile_as")
        self.save_profile_btn.clicked.connect(self._on_save_profile_clicked)
        btn_row.addWidget(self.save_profile_btn)

        self.update_profile_btn = QPushButton("Update", actions_box)
        self.update_profile_btn.setObjectName("btn_update_profile")
        self.update_profile_btn.setEnabled(False)
        self.update_profile_btn.clicked.connect(self._on_update_profile_clicked)
        btn_row.addWidget(self.update_profile_btn)

        self.delete_profile_btn = QPushButton("Delete", actions_box)
        self.delete_profile_btn.setObjectName("btn_delete_profile")
        self.delete_profile_btn.setEnabled(False)
        self.delete_profile_btn.clicked.connect(self._on_delete_profile_clicked)
        btn_row.addWidget(self.delete_profile_btn)
        actions_layout.addLayout(btn_row)

        self.restore_presets_btn = QPushButton("Restore Presets", actions_box)
        self.restore_presets_btn.setObjectName("btn_restore_presets")
        self.restore_presets_btn.setToolTip(
            "Restore the built-in sample variance profiles without removing your custom profiles."
        )
        self.restore_presets_btn.clicked.connect(self._on_restore_presets_clicked)
        actions_layout.addWidget(self.restore_presets_btn)
        prof_layout.addWidget(actions_box)

        # Pinned Solver Strategy Selector directly above the scrollable parameter groups
        strategy_row = QHBoxLayout()
        strategy_row.setSpacing(6)
        strategy_lbl = QLabel("Solver Strategy:", self.profiles_tab)
        strategy_lbl.setObjectName("lbl_solver_strategy")
        strategy_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        strategy_row.addWidget(strategy_lbl)

        self.strategy_combo = QComboBox(self.profiles_tab)
        self.strategy_combo.setObjectName("combo_solver_strategy")
        self.strategy_combo.addItem("Sectional (Chunk-Based)", STRATEGY_SECTIONAL)
        self.strategy_combo.addItem("Continuous Chain", STRATEGY_CONTINUOUS)
        self.strategy_combo.currentIndexChanged.connect(self._on_strategy_index_changed)
        strategy_row.addWidget(self.strategy_combo, 1)
        prof_layout.addLayout(strategy_row)

        self.profiles_scroll = QScrollArea(self.profiles_tab)
        self.profiles_scroll.setWidgetResizable(True)
        self.settings_form = SketcherSettingsForm(
            config_manager=config_manager,
            event_bus=event_bus,
            live_commit=False,
            persist_reset=False,
            external_strategy_combo=self.strategy_combo,
            parent=self.profiles_scroll,
        )
        self.advanced_settings_form = self.settings_form
        self.settings_form.form_modified.connect(self._on_form_edited)
        self.profiles_scroll.setWidget(self.settings_form)
        prof_layout.addWidget(self.profiles_scroll, 1)

        self.tab_widget.addTab(self.profiles_tab, "Profiles")
        self._init_profiles_bar()

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    @property
    def profile_manager(self) -> SketcherProfileManager:
        """Return the ``SketcherProfileManager`` bound to this dock."""
        return self._profile_manager

    @property
    def active_profile_name(self) -> str:
        """Return the currently active profile name."""
        return self._active_profile_name

    @property
    def is_profile_modified(self) -> bool:
        """Return True when the Profiles tab has uncommitted parameter edits."""
        return self._profile_modified

    def _init_profiles_bar(self) -> None:
        cfg_active = self._cfg().get("sketcher", "active_profile")
        active_name = (
            str(cfg_active).strip()
            if isinstance(cfg_active, str) and cfg_active.strip()
            else DEFAULT_PROFILE_NAME
        )
        self.refresh_profiles_combo(selected_name=active_name)

    def refresh_profiles_combo(self, selected_name: str | None = None) -> None:
        """Rebuild ``profile_combo`` with ``Default`` first followed by saved user profiles."""
        self.profile_combo.blockSignals(True)
        try:
            self.profile_combo.clear()
            for name in self._profile_manager.list_profiles():
                self.profile_combo.addItem(name, name)

            target = selected_name or DEFAULT_PROFILE_NAME
            found = self.profile_combo.findData(target)
            self.profile_combo.setCurrentIndex(found if found >= 0 else 0)
        finally:
            self.profile_combo.blockSignals(False)

        self._active_profile_name = str(self.profile_combo.currentData() or DEFAULT_PROFILE_NAME)
        self._set_profile_modified(False)
        self._sync_profile_buttons()

    def _sync_profile_buttons(self) -> None:
        is_protected = self._profile_manager.is_protected(self._active_profile_name)
        self.update_profile_btn.setEnabled(not is_protected)
        self.delete_profile_btn.setEnabled(not is_protected)

    def _set_profile_modified(self, modified: bool) -> None:
        self._profile_modified = bool(modified)
        self.profile_modified_label.setVisible(self._profile_modified)
        suffix = " *" if self._profile_modified else ""
        self.editing_profile_label.setText(f"Editing: {self._active_profile_name}{suffix}")

    def _persist_active_profile_name(self, name: str) -> None:
        cfg = self._cfg()
        cfg.set("sketcher", "active_profile", name)
        cfg.save_config(cfg.get_all())

    def _notify_profile_status(self, message: str) -> None:
        self.stage_label.setText(message)
        if self._event_bus is not None:
            self._event_bus.toast_requested.emit("Sketcher Profiles", message, "info")

    def _on_form_edited(self) -> None:
        if self._applying_profile:
            return
        self._set_profile_modified(True)

    def _on_profile_activated(self, index: int) -> None:
        name = str(self.profile_combo.itemData(index) or DEFAULT_PROFILE_NAME)
        settings = self._profile_manager.get_profile(name)
        if settings is None:
            self.refresh_profiles_combo(selected_name=DEFAULT_PROFILE_NAME)
            return

        self._applying_profile = True
        try:
            self.settings_form.apply_settings(settings, persist=True)
        finally:
            self._applying_profile = False

        self._active_profile_name = name
        self._set_profile_modified(False)
        self._sync_profile_buttons()
        self._persist_active_profile_name(name)
        self.profile_changed.emit(name)
        self._notify_profile_status(f"Loaded profile '{name}'.")

    def _on_save_profile_clicked(self) -> None:
        default_text = (
            ""
            if self._profile_manager.is_protected(self._active_profile_name)
            else self._active_profile_name
        )
        name, ok = QInputDialog.getText(
            self,
            "Save Sketcher Profile",
            "Profile name:",
            text=default_text,
        )
        if not ok:
            return
        clean = name.strip()
        if not clean:
            self._notify_profile_status("Profile name cannot be empty.")
            return
        if self._profile_manager.is_protected(clean):
            QMessageBox.warning(
                self,
                "Protected Profile",
                "Cannot save over the built-in 'Default' profile. Please choose a different name.",
            )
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

        settings = self.settings_form.get_settings()
        self._profile_manager.save_profile(clean, settings, overwrite=overwrite)
        self._applying_profile = True
        try:
            self.settings_form.apply_settings(settings, persist=True)
        finally:
            self._applying_profile = False

        self.refresh_profiles_combo(selected_name=clean)
        self._persist_active_profile_name(clean)
        self.profile_changed.emit(clean)
        self._notify_profile_status(f"Saved profile '{clean}'.")

    def _on_update_profile_clicked(self) -> None:
        if self._profile_manager.is_protected(self._active_profile_name):
            return
        name = self._active_profile_name
        settings = self.settings_form.get_settings()
        self._profile_manager.update_profile(name, settings)
        self._applying_profile = True
        try:
            self.settings_form.apply_settings(settings, persist=True)
        finally:
            self._applying_profile = False
        self._set_profile_modified(False)
        self.profile_changed.emit(name)
        self._notify_profile_status(f"Updated profile '{name}'.")

    def _on_delete_profile_clicked(self) -> None:
        if self._profile_manager.is_protected(self._active_profile_name):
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
        default_settings = self._profile_manager.get_profile(DEFAULT_PROFILE_NAME) or {}
        self._applying_profile = True
        try:
            self.settings_form.apply_settings(default_settings, persist=True)
        finally:
            self._applying_profile = False
        self.refresh_profiles_combo(selected_name=DEFAULT_PROFILE_NAME)
        self._persist_active_profile_name(DEFAULT_PROFILE_NAME)
        self.profile_changed.emit(DEFAULT_PROFILE_NAME)
        self._notify_profile_status(f"Deleted profile '{name}'. Switched to Default.")

    def _on_restore_presets_clicked(self) -> None:
        self._profile_manager.seed_variance_profiles(force=True)
        self.refresh_profiles_combo(selected_name=self._active_profile_name)
        self._notify_profile_status("Restored built-in sample variance profiles.")

    def sync_advanced_settings(self) -> None:
        """Reload Profiles tab controls from ``ConfigManager`` when not mid-edit."""
        if self._profile_modified:
            return
        self._applying_profile = True
        try:
            self.settings_form.load_settings()
        finally:
            self._applying_profile = False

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
            msg = (
                "Loop closed — click ⚡ Generate Track."
                if self._loop_closed
                else "Close a sketch loop to enable track generation."
            )
            self.stage_label.setText(msg)

    def set_sketch_length_mm(self, length_mm: float) -> None:
        """Update the Drawn Sketch Length metric."""
        self.sketch_length_label.setText(f"Drawn Sketch: {length_mm / 1000.0:.2f} m")

    def set_solving(self, solving: bool) -> None:
        """Toggle solving visual state on Generate button and progress bar."""
        self._is_solving = bool(solving)
        if self._is_solving:
            self.btn_generate.setText(GENERATING_BTN_TEXT)
            self.btn_generate.setEnabled(False)
        else:
            self.btn_generate.setText(GENERATE_BTN_TEXT)
            self.btn_generate.setEnabled(self._loop_closed)

    def set_progress(self, percent: int, stage: str = "") -> None:
        """Update shared progress bar and stage description."""
        clamped = max(0, min(100, int(percent)))
        fmt = f"{clamped}% — {stage}" if stage else f"{clamped}%"
        self.progress_bar.setValue(clamped)
        self.progress_bar.setFormat(fmt)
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
            fail_text = result.failure_reason or (
                f"⚠️ Could not close loop (Δd = {result.gap_mm:.1f} mm, "
                f"Δθ = {result.angle_deflection_deg:.1f}°)."
            )
            self.alert_banner.setText(fail_text)
            self.alert_banner.setVisible(True)
            self.stage_label.setText(fail_text)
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
        self.stage_label.setText(summary)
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
