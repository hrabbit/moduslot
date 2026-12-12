"""Primary visual workspace view for the Sketcher module."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

from PySide6.QtWidgets import QFileDialog, QMessageBox, QVBoxLayout, QWidget

from modules.sketcher.canvas import TOOL_ERASER, TOOL_PAN, TOOL_PEN, SketcherCanvas
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine, load_space_polygons
from modules.sketcher.items import polyline_length
from modules.sketcher.preferences_widget import DEFAULT_SKETCHER_CONFIG
from modules.sketcher.solver import SolverResult, SolverWorker
from modules.sketcher.storage import SKETCH_FILE_EXTENSION, get_sketches_dir
from modules.sketcher.toolbar import SketcherToolbarControls
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus


class SketcherView(BaseView):
    """Interactive Sketcher view uniting canvas, toolbar, properties dock, and async solver."""

    def __init__(
        self,
        engine: SketcherEngine,
        event_bus: EventBus | None = None,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self._sketcher_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._config_manager = config_manager
        self._active_worker: SolverWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.canvas = SketcherCanvas(self)
        layout.addWidget(self.canvas, 1)

        self.toolbar = SketcherToolbarControls(self)
        self.properties_dock = SketcherPropertiesDock(
            self,
            config_manager=config_manager,
            event_bus=self._event_bus,
        )
        self.properties_dock.hide()

        self._connect_signals()
        self.apply_preferences()
        self.refresh_catalog_selectors()
        self.refresh_spaces_selector()
        self.toolbar.set_drawing_tools_enabled(False)

    @property
    def sketcher_engine(self) -> SketcherEngine:
        """Return the typed ``SketcherEngine`` instance."""
        return self._sketcher_engine

    @property
    def is_solving(self) -> bool:
        """Return True while an asynchronous ``SolverWorker`` is running."""
        return self._active_worker is not None and self._active_worker.isRunning()

    def _connect_signals(self) -> None:
        # Toolbar controls
        self.toolbar.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.toolbar.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.toolbar.space_combo.currentIndexChanged.connect(self._on_space_changed)

        self.toolbar.action_pen.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PEN))
        self.toolbar.action_eraser.triggered.connect(
            lambda: self.canvas.set_active_tool(TOOL_ERASER)
        )
        self.toolbar.action_pan.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PAN))
        self.toolbar.action_check_radii.triggered.connect(self.check_turn_radii)
        self.toolbar.action_grid.toggled.connect(self.canvas.set_grid_visible)
        self.toolbar.btn_center.clicked.connect(self.canvas.center_on_origin)
        self.toolbar.btn_zoom_fit.clicked.connect(lambda: self.canvas.zoom_to_fit(padding_px=40.0))
        self.toolbar.action_clear_lines.triggered.connect(self.clear_lines)
        self.toolbar.action_clear_track.triggered.connect(self.clear_track)

        # File menu actions
        self.toolbar.action_new_sketch.triggered.connect(lambda: self.new_sketch(confirm=True))
        self.toolbar.action_open_sketch.triggered.connect(self.open_sketch_dialog)
        self.toolbar.action_save_sketch.triggered.connect(self.save_sketch)
        self.toolbar.action_save_sketch_as.triggered.connect(self.save_sketch_as_dialog)

        # Dock controls
        self.properties_dock.strategy_changed.connect(self._sketcher_engine.set_strategy)
        self.properties_dock.generate_requested.connect(self.generate_track_async)
        self.properties_dock.track_opacity_changed.connect(
            lambda pct: self.canvas.set_track_opacity(pct / 100.0)
        )
        self.properties_dock.export_to_designer_requested.connect(self.export_to_track_designer)
        self.properties_dock.settings_form.settings_changed.connect(
            lambda _vals: self.apply_preferences()
        )
        self.properties_dock.profile_changed.connect(lambda _name: self.apply_preferences())

        # Canvas & EventBus signals
        self.canvas.sketch_changed.connect(self._on_sketch_changed)
        self.canvas.loop_closed_changed.connect(self.properties_dock.set_loop_closed)
        self.canvas.tool_changed.connect(self._on_canvas_tool_changed)
        self._event_bus.preferences_updated.connect(self._on_preferences_updated)
        self._event_bus.space_saved.connect(self._on_space_saved)

    # ------------------------------------------------------------------
    # Preferences & Selectors
    # ------------------------------------------------------------------

    def apply_preferences(self) -> None:
        """Apply persisted ``sketcher`` preferences to canvas, dock, and engine."""
        cfg = self._config_manager if self._config_manager is not None else get_config_manager()
        section = cfg.get_section("sketcher") or {}
        grid_vis = bool(
            section.get("grid_default_visible", DEFAULT_SKETCHER_CONFIG["grid_default_visible"])
        )
        grid_spacing = int(
            section.get("grid_spacing_mm", DEFAULT_SKETCHER_CONFIG["grid_spacing_mm"])
        )
        snap_mm = int(
            section.get("loop_snap_distance_mm", DEFAULT_SKETCHER_CONFIG["loop_snap_distance_mm"])
        )
        smoothing = float(
            section.get("smoothing_strength", DEFAULT_SKETCHER_CONFIG["smoothing_strength"])
        )
        strategy = str(section.get("default_strategy", DEFAULT_SKETCHER_CONFIG["default_strategy"]))
        max_gap = float(
            section.get("max_allowed_gap_mm", DEFAULT_SKETCHER_CONFIG["max_allowed_gap_mm"])
        )

        self.toolbar.action_grid.setChecked(grid_vis)
        self.canvas.set_grid_visible(grid_vis)
        self.canvas.set_grid_spacing_mm(grid_spacing)
        self.canvas.set_loop_snap_distance_mm(snap_mm)
        self.canvas.set_smoothing_strength(smoothing)
        self._sketcher_engine.set_strategy(strategy)
        self._sketcher_engine.set_max_allowed_gap_mm(max_gap)
        self.properties_dock.set_strategy(strategy)
        self.properties_dock.sync_advanced_settings()

    def _on_preferences_updated(self, _cfg: dict[str, Any]) -> None:
        self.apply_preferences()

    def _on_space_saved(self, _space_path: str) -> None:
        self.refresh_spaces_selector()

    def refresh_catalog_selectors(self) -> None:
        """Populate Brand and Track System dropdowns from ``parts_manager``."""
        brands = self._sketcher_engine.get_brands()
        self.toolbar.brand_combo.blockSignals(True)
        self.toolbar.brand_combo.clear()
        for brand in brands:
            bid = str(brand.get("brand_id", brand.get("name", ""))).strip().lower()
            name = str(brand.get("name", bid))
            self.toolbar.brand_combo.addItem(name, bid)
        idx = self.toolbar.brand_combo.findData(self._sketcher_engine.brand_id)
        if idx >= 0:
            self.toolbar.brand_combo.setCurrentIndex(idx)
        self.toolbar.brand_combo.blockSignals(False)
        self._refresh_systems_for_brand()

    def _refresh_systems_for_brand(self) -> None:
        brand_id = str(self.toolbar.brand_combo.currentData() or "")
        systems = self._sketcher_engine.get_systems(brand_id=brand_id or None)
        self.toolbar.system_combo.blockSignals(True)
        self.toolbar.system_combo.clear()
        for item in systems:
            sid = str(item.get("system_id", "")).strip()
            name = str(item.get("name", sid))
            self.toolbar.system_combo.addItem(name, sid)
        idx = self.toolbar.system_combo.findData(self._sketcher_engine.system_id)
        if idx >= 0:
            self.toolbar.system_combo.setCurrentIndex(idx)
        elif self.toolbar.system_combo.count() > 0:
            self.toolbar.system_combo.setCurrentIndex(0)
            self._sketcher_engine.set_track_system(
                brand_id,
                str(self.toolbar.system_combo.currentData() or ""),
            )
        self.toolbar.system_combo.blockSignals(False)

    def refresh_spaces_selector(self) -> None:
        """Populate Space Diagram dropdown from ``~/.moduslot/documents/spaces/``."""
        self.toolbar.space_combo.blockSignals(True)
        current_data = self.toolbar.space_combo.currentData()
        self.toolbar.space_combo.clear()
        self.toolbar.space_combo.addItem("None / No Space", None)
        for space_file in self._sketcher_engine.list_saved_spaces():
            self.toolbar.space_combo.addItem(space_file.stem, str(space_file))
        if current_data is not None:
            idx = self.toolbar.space_combo.findData(current_data)
            if idx >= 0:
                self.toolbar.space_combo.setCurrentIndex(idx)
        self.toolbar.space_combo.blockSignals(False)

    def _on_brand_changed(self, _index: int) -> None:
        self._refresh_systems_for_brand()
        self._on_system_changed(self.toolbar.system_combo.currentIndex())

    def _on_system_changed(self, _index: int) -> None:
        brand_id = str(self.toolbar.brand_combo.currentData() or "")
        system_id = str(self.toolbar.system_combo.currentData() or "")
        self._sketcher_engine.set_track_system(brand_id, system_id)

    def _on_space_changed(self, _index: int) -> None:
        raw_path = self.toolbar.space_combo.currentData()
        if not isinstance(raw_path, str) or not raw_path:
            self._sketcher_engine.set_active_space(None, "")
            self.canvas.clear_space()
            self.toolbar.set_drawing_tools_enabled(False)
            return
        self.select_space_file(Path(raw_path))

    def select_space_file(self, space_path: Path) -> bool:
        """Load ``space_path`` onto the canvas, unlock drafting, and Zoom to Fit."""
        parsed = load_space_polygons(space_path)
        if parsed is None:
            return False
        name, outers, holes = parsed
        self._sketcher_engine.set_active_space(space_path, space_id=space_path.stem)
        self.canvas.set_space_polygons(outers, hole_polygons=holes, name=name)
        self.toolbar.set_drawing_tools_enabled(True)
        idx = self.toolbar.space_combo.findData(str(space_path))
        if idx >= 0:
            self.toolbar.space_combo.blockSignals(True)
            self.toolbar.space_combo.setCurrentIndex(idx)
            self.toolbar.space_combo.blockSignals(False)
        return True

    def _on_canvas_tool_changed(self, tool: str) -> None:
        if tool == TOOL_PEN:
            self.toolbar.action_pen.setChecked(True)
        elif tool == TOOL_ERASER:
            self.toolbar.action_eraser.setChecked(True)
        elif tool == TOOL_PAN:
            self.toolbar.action_pan.setChecked(True)

    def _on_sketch_changed(self) -> None:
        pts = self.canvas.stroke_points
        length_mm = polyline_length(pts, closed=self.canvas.is_loop_closed)
        self.properties_dock.set_sketch_length_mm(length_mm)
        self._sketcher_engine.set_dirty(bool(pts))
        self._event_bus.document_state_changed.emit()

    # ------------------------------------------------------------------
    # Advisory Turn-Radius Validation
    # ------------------------------------------------------------------

    def check_turn_radii(self) -> list[Any]:
        """Run on-demand advisory curvature validation and highlight sharp turns in red."""
        pts = self.canvas.stroke_points
        if len(pts) < 4:
            self.canvas.set_curvature_violations([])
            return []
        violations = self._sketcher_engine.check_curvature(
            pts,
            closed=self.canvas.is_loop_closed,
        )
        self.canvas.set_curvature_violations(violations)
        if violations:
            self._event_bus.toast_requested.emit(
                "Sketcher",
                f"Advisory: {len(violations)} turn(s) tighter than system minimum radius.",
                "warning",
            )
        else:
            self._event_bus.toast_requested.emit(
                "Sketcher",
                "All turns meet the selected track system minimum radius.",
                "info",
            )
        return violations

    # ------------------------------------------------------------------
    # Clear Actions (Strictly Separated)
    # ------------------------------------------------------------------

    def clear_lines(self) -> None:
        """Clear ONLY drawn strokes (keeps generated track pieces and Space intact)."""
        self.canvas.clear_lines()

    def clear_track(self) -> None:
        """Clear ONLY generated modular track pieces & BOM (keeps sketch lines intact)."""
        self.canvas.clear_track()
        self._sketcher_engine.clear_last_result()
        self.properties_dock.clear_track_metrics()
        self.toolbar.set_has_generated_track(False)

    # ------------------------------------------------------------------
    # Dual-Strategy Track Generation (Async QThread & Sync Helper)
    # ------------------------------------------------------------------

    def generate_track_async(self) -> bool:
        """Launch asynchronous ``SolverWorker(QThread)`` for the closed sketch loop."""
        if self.is_solving or not self.canvas.is_loop_closed:
            return False
        pts = self.canvas.stroke_points
        if len(pts) < 4:
            return False

        self.properties_dock.set_solving(True)
        self.properties_dock.set_progress(5, "Starting solver...")
        solver = self._sketcher_engine.build_solver(self.properties_dock.selected_strategy)
        space_str = (
            str(self._sketcher_engine.space_path)
            if self._sketcher_engine.space_path is not None
            else None
        )
        worker = SolverWorker(
            solver=solver,
            stroke_points=pts,
            system_id=self._sketcher_engine.system_id,
            parts_engine=self._sketcher_engine.parts_engine,
            space_underlay_path=space_str,
            parent=self,
        )
        worker.progress_changed.connect(self.properties_dock.set_progress)
        worker.solution_ready.connect(self._on_worker_solution_ready)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._active_worker = worker
        worker.start()
        return True

    def generate_track_sync(self) -> SolverResult | None:
        """Synchronously solve the closed sketch loop (convenience helper for tests/UI)."""
        if not self.canvas.is_loop_closed or len(self.canvas.stroke_points) < 4:
            return None
        self.properties_dock.set_solving(True)
        try:
            result = self._sketcher_engine.solve_sync(
                stroke_points=self.canvas.stroke_points,
                strategy=self.properties_dock.selected_strategy,
                progress_callback=self.properties_dock.set_progress,
            )
            self._apply_solver_result(result)
            return result
        finally:
            self.properties_dock.set_solving(False)

    def _apply_solver_result(self, result: SolverResult) -> None:
        if result.success and result.is_closed and result.pieces:
            self.canvas.set_fitted_pieces(result.pieces)
            self.toolbar.set_has_generated_track(True)
        else:
            # Strict Closed-Circuit Invariant: leave canvas clean, preserve sketch
            self.canvas.clear_track()
            self.toolbar.set_has_generated_track(False)
        self.properties_dock.update_from_result(result)

    def _on_worker_solution_ready(self, result: SolverResult) -> None:
        if result.success and result.is_closed and result.track_set is None:
            space_path = self._sketcher_engine.space_path
            result.track_set = result.to_track_set_dict(
                space_underlay_path=str(space_path) if space_path else None,
                track_mode=self._sketcher_engine.resolve_track_mode(result.pieces),
                flow_direction="forward",
            )
        self._sketcher_engine.set_last_result(result)
        self._apply_solver_result(result)

    def _on_worker_failed(self, error_msg: str) -> None:
        self._event_bus.toast_requested.emit("Sketcher", f"Solver error: {error_msg}", "warning")

    def _on_worker_finished(self) -> None:
        self.properties_dock.set_solving(False)
        worker = self._active_worker
        self._active_worker = None
        if worker is not None:
            worker.deleteLater()

    def wait_for_worker(self, timeout_ms: int = 10000) -> bool:
        """Wait for any active background ``SolverWorker`` to complete."""
        if self._active_worker is not None and self._active_worker.isRunning():
            return self._active_worker.wait(timeout_ms)
        return True

    # ------------------------------------------------------------------
    # Track Designer Hand-Off
    # ------------------------------------------------------------------

    def export_to_track_designer(self) -> dict[str, Any] | None:
        """Bundle generated track + Space and emit ``EventBus.module_switch_requested``."""
        payload = self._sketcher_engine.export_handoff_payload()
        if payload is None:
            self._event_bus.toast_requested.emit(
                "Sketcher",
                "Generate a closed track before exporting to Track Designer.",
                "warning",
            )
            return None
        self._event_bus.module_switch_requested.emit("track_designer", payload)
        return payload

    # ------------------------------------------------------------------
    # File Persistence (.mssketch)
    # ------------------------------------------------------------------

    def new_sketch(self, *, confirm: bool = True) -> bool:
        """Prompt if dirty, then reset canvas strokes, track, and document path."""
        if confirm and self.is_dirty():
            reply = QMessageBox.question(
                self,
                "New Sketch",
                "Discard unsaved sketch changes and start a new sketch?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        self.canvas.clear_all_content()
        self._sketcher_engine.clear_last_result()
        self._sketcher_engine.current_file_path = None
        self._sketcher_engine.set_dirty(False)
        self.properties_dock.clear_track_metrics()
        self.toolbar.set_has_generated_track(False)
        self._event_bus.document_state_changed.emit()
        return True

    def open_sketch_dialog(self) -> bool:
        """Open a ``.mssketch`` document via file dialog."""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open Sketch",
            str(get_sketches_dir()),
            f"ModuSlot Sketch (*{SKETCH_FILE_EXTENSION});;All Files (*)",
        )
        if not path_str:
            return False
        return self.open_sketch_file(Path(path_str))

    def open_sketch_file(self, path: Path) -> bool:
        """Load a ``.mssketch`` file onto the canvas and restore Space/brand/system."""
        doc = self._sketcher_engine.load_document(path)
        if doc is None:
            self._event_bus.toast_requested.emit(
                "Sketcher", f"Failed to load sketch: {path.name}", "warning"
            )
            return False
        self.refresh_catalog_selectors()
        if doc.space_path and Path(doc.space_path).is_file():
            self.select_space_file(Path(doc.space_path))
        self.canvas.set_stroke(doc.stroke_points, closed=doc.is_closed)
        self._sketcher_engine.set_dirty(False)
        self._event_bus.document_state_changed.emit()
        return True

    def save_sketch(self) -> Path | None:
        """Save to active ``.mssketch`` path or prompt via Save As."""
        target = self._sketcher_engine.current_file_path
        if target is None:
            return self.save_sketch_as_dialog()
        return self.save_sketch_to_path(target)

    def save_sketch_as_dialog(self) -> Path | None:
        """Prompt user for a ``.mssketch`` destination path and save."""
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save Sketch As",
            str(get_sketches_dir() / f"sketch{SKETCH_FILE_EXTENSION}"),
            f"ModuSlot Sketch (*{SKETCH_FILE_EXTENSION})",
        )
        if not path_str:
            return None
        return self.save_sketch_to_path(Path(path_str))

    def save_sketch_to_path(self, path: Path) -> Path:
        """Persist current sketch directly to ``path``."""
        saved = self._sketcher_engine.save_document(
            target_path=path,
            stroke_points=self.canvas.stroke_points,
            is_closed=self.canvas.is_loop_closed,
        )
        self._event_bus.document_state_changed.emit()
        return saved

    def get_document_name(self) -> str | None:
        """Return active ``.mssketch`` filename for the shell title bar."""
        if self._sketcher_engine.current_file_path is not None:
            return self._sketcher_engine.current_file_path.name
        return None

    @override
    def is_dirty(self) -> bool:
        return self._sketcher_engine.is_dirty

    @override
    def get_dock_widget(self) -> QWidget | None:
        return self.properties_dock
