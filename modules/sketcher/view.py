"""Primary visual view for the Track Sketcher module."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QMessageBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.canvas import (
    TOOL_ERASER,
    TOOL_PAN,
    TOOL_PEN,
    SketcherCanvas,
)
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine, SolverWorker
from modules.sketcher.solver import SolverResult
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import get_icon_manager


class SketcherView(BaseView):
    """Interactive Track Sketcher workspace hosting passive sketching and async discretization."""

    open_in_designer_requested = Signal()
    processing_finished = Signal(object)

    def __init__(
        self,
        engine: SketcherEngine,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self._sketcher_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._spaces_enabled: bool = True
        self._active_worker: SolverWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.canvas = SketcherCanvas(self)
        layout.addWidget(self.canvas, 1)

        self.properties_dock = SketcherPropertiesDock(self)
        self.properties_dock.hide()

        self._build_controls()
        self._connect_signals()
        self.refresh_catalog_selectors()
        self.refresh_spaces_selector()

    @property
    def sketcher_engine(self) -> SketcherEngine:
        """Return the typed ``SketcherEngine`` instance."""
        return self._sketcher_engine

    @property
    def is_processing(self) -> bool:
        """Return True while an asynchronous ``SolverWorker`` is running."""
        return self._active_worker is not None and self._active_worker.isRunning()

    def set_spaces_enabled(self, enabled: bool) -> None:
        """Enable or disable the Space Diagram dropdown based on soft dependency check."""
        self._spaces_enabled = bool(enabled)
        self.space_combo.setEnabled(self._spaces_enabled)
        if not self._spaces_enabled:
            self.space_combo.blockSignals(True)
            self.space_combo.clear()
            self.space_combo.addItem("None / No Space", None)
            self.space_combo.blockSignals(False)
        else:
            self.refresh_spaces_selector()

    def _build_controls(self) -> None:
        icons = get_icon_manager()

        # Brand, Track System, and Space Diagram Dropdowns
        self.brand_combo = QComboBox(self)
        self.brand_combo.setObjectName("combo_sketcher_brand")
        self.brand_combo.setToolTip("Select Track Brand")
        self.brand_combo.setMinimumWidth(140)

        self.system_combo = QComboBox(self)
        self.system_combo.setObjectName("combo_sketcher_system")
        self.system_combo.setToolTip("Select Track System")
        self.system_combo.setMinimumWidth(170)

        self.space_combo = QComboBox(self)
        self.space_combo.setObjectName("combo_sketcher_space")
        self.space_combo.setToolTip("Select Space Diagram (table/room boundary)")
        self.space_combo.setMinimumWidth(180)
        self.boundary_combo = self.space_combo

        # File -> New Sketch (Ctrl+N)
        self.action_new_sketch = QAction(icons.get_icon("file_new"), "New Sketch", self)
        self.action_new_sketch.setProperty("sf_icon_name", "file_new")
        self.action_new_sketch.setShortcut(QKeySequence.StandardKey.New)
        self.action_new_sketch.setToolTip(
            "Start a new sketch (clears drawn lines and generated track; keeps space)"
        )

        # Tool Mode Button Group: Freehand Pen (P), Eraser (E), Pan/Select (V)
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)

        self.action_pen = QAction(icons.get_icon("tool_draw"), "Freehand Pen (P)", self)
        self.action_pen.setProperty("sf_icon_name", "tool_draw")
        self.action_pen.setCheckable(True)
        self.action_pen.setChecked(True)
        self.action_pen.setShortcut(QKeySequence("P"))
        self.action_pen.setToolTip("Draw fluid freehand track strokes with automatic smoothing (P)")
        self._tool_group.addAction(self.action_pen)

        self.action_eraser = QAction(icons.get_icon("delete"), "Eraser (E)", self)
        self.action_eraser.setProperty("sf_icon_name", "delete")
        self.action_eraser.setCheckable(True)
        self.action_eraser.setShortcut(QKeySequence("E"))
        self.action_eraser.setToolTip("Trim or delete drawn line segments and vertices (E)")
        self._tool_group.addAction(self.action_eraser)

        self.action_pan = QAction(icons.get_icon("tool_select"), "Pan / Select (V)", self)
        self.action_pan.setProperty("sf_icon_name", "tool_select")
        self.action_pan.setCheckable(True)
        self.action_pan.setShortcut(QKeySequence("V"))
        self.action_pan.setToolTip("Pan viewport or select/drag anchor handles (V)")
        self._tool_group.addAction(self.action_pan)

        # Distinct Clear Actions: Clear Drawn Lines vs Clear Generated Track
        self.action_clear_lines = QAction(icons.get_icon("delete"), "Clear Lines", self)
        self.action_clear_lines.setProperty("sf_icon_name", "delete")
        self.action_clear_lines.setToolTip(
            "Clear Drawn Sketch Lines (keeps generated track pieces and space)"
        )

        self.action_clear_track = QAction(icons.get_icon("clear_track"), "Clear Track", self)
        self.action_clear_track.setProperty("sf_icon_name", "clear_track")
        self.action_clear_track.setToolTip("Clear Generated Track Pieces (keeps your sketch lines)")

        # Grouped Viewport Navigation: Icon-Only QToolButtons [ Center | Zoom to Fit ]
        self.viewport_nav_widget = QWidget(self)
        self.viewport_nav_widget.setObjectName("SketcherViewportNavGroup")
        nav_layout = QHBoxLayout(self.viewport_nav_widget)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)

        self.viewport_button_group = QButtonGroup(self.viewport_nav_widget)
        self.viewport_button_group.setExclusive(False)

        self.btn_center = QToolButton(self.viewport_nav_widget)
        self.btn_center.setObjectName("btn_sketcher_center")
        self.btn_center.setText("Center")
        self.btn_center.setIcon(icons.get_icon("search"))
        self.btn_center.setProperty("sf_icon_name", "search")
        self.btn_center.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_center.setToolTip("Center viewport on scene origin (0, 0)")
        self.btn_center.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_zoom_to_fit = QToolButton(self.viewport_nav_widget)
        self.btn_zoom_to_fit.setObjectName("btn_sketcher_zoom_to_fit")
        self.btn_zoom_to_fit.setText("Zoom to Fit")
        self.btn_zoom_to_fit.setIcon(icons.get_icon("zoom_fit"))
        self.btn_zoom_to_fit.setProperty("sf_icon_name", "zoom_fit")
        self.btn_zoom_to_fit.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_zoom_to_fit.setToolTip("Fit space boundary and drawn strokes to viewport")
        self.btn_zoom_to_fit.setCursor(Qt.CursorShape.PointingHandCursor)

        self.viewport_button_group.addButton(self.btn_center)
        self.viewport_button_group.addButton(self.btn_zoom_to_fit)
        nav_layout.addWidget(self.btn_center)
        nav_layout.addWidget(self.btn_zoom_to_fit)

    def _connect_signals(self) -> None:
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.space_combo.currentIndexChanged.connect(self._on_space_changed)

        self.action_new_sketch.triggered.connect(lambda: self.new_sketch(confirm=True))
        self.action_pen.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PEN))
        self.action_eraser.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_ERASER))
        self.action_pan.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PAN))
        self.action_clear_lines.triggered.connect(self.clear_lines)
        self.action_clear_track.triggered.connect(self.clear_track)

        self.btn_center.clicked.connect(self.center_viewport)
        self.btn_zoom_to_fit.clicked.connect(self.zoom_to_fit_viewport)

        # Right Inspector Dock (Track Generator) signals
        self.properties_dock.tolerance_changed.connect(self._on_tolerance_changed)
        self.properties_dock.track_opacity_changed.connect(self._on_track_opacity_changed)
        self.properties_dock.process_requested.connect(self.process_track_async)
        self.properties_dock.clear_lines_requested.connect(self.clear_lines)
        self.properties_dock.clear_track_requested.connect(self.clear_track)
        self.properties_dock.export_json_requested.connect(self.export_trackset_json)
        self.properties_dock.send_to_designer_requested.connect(
            self.open_in_designer_requested.emit
        )

        # Passive canvas observation ONLY (never auto-solves on sketch edits or node release)
        self.canvas.sketch_modified.connect(self._on_sketch_modified)
        self.canvas.tool_changed.connect(self._on_canvas_tool_changed)

    def refresh_catalog_selectors(self) -> None:
        """Populate Brand and Track System dropdowns from ``SketcherEngine``."""
        brands = self._sketcher_engine.get_brands()
        self.brand_combo.blockSignals(True)
        self.brand_combo.clear()
        for brand in brands:
            bid = str(brand.get("brand_id", brand.get("name", ""))).strip().lower()
            name = str(brand.get("name", bid))
            self.brand_combo.addItem(name, bid)
        idx = self.brand_combo.findData(self._sketcher_engine.brand_id)
        if idx >= 0:
            self.brand_combo.setCurrentIndex(idx)
        self.brand_combo.blockSignals(False)
        self._refresh_systems_for_brand()

    def _refresh_systems_for_brand(self) -> None:
        brand_id = str(self.brand_combo.currentData() or "")
        systems = self._sketcher_engine.get_systems(brand_id=brand_id or None)
        self.system_combo.blockSignals(True)
        self.system_combo.clear()
        for sys_item in systems:
            sid = str(sys_item.get("system_id", "")).strip()
            name = str(sys_item.get("name", sid))
            self.system_combo.addItem(name, sid)
        idx = self.system_combo.findData(self._sketcher_engine.system_id)
        if idx >= 0:
            self.system_combo.setCurrentIndex(idx)
        elif self.system_combo.count() > 0:
            self.system_combo.setCurrentIndex(0)
            self._sketcher_engine.set_track_system(
                brand_id,
                str(self.system_combo.currentData() or ""),
            )
        self.system_combo.blockSignals(False)

    def refresh_spaces_selector(self) -> None:
        """Populate Space Diagram dropdown from ``~/.moduslot/documents/spaces/*.json``."""
        if not self._spaces_enabled:
            return
        self.space_combo.blockSignals(True)
        current_data = self.space_combo.currentData()
        self.space_combo.clear()
        self.space_combo.addItem("None / No Space", None)
        for space_file in self._sketcher_engine.list_saved_spaces():
            label = self._sketcher_engine.describe_space_file(space_file)
            self.space_combo.addItem(label, str(space_file))
        if current_data is not None:
            idx = self.space_combo.findData(current_data)
            if idx >= 0:
                self.space_combo.setCurrentIndex(idx)
        self.space_combo.blockSignals(False)

    def _on_brand_changed(self, _index: int) -> None:
        self._refresh_systems_for_brand()
        self._on_system_changed(self.system_combo.currentIndex())

    def _on_system_changed(self, _index: int) -> None:
        brand_id = str(self.brand_combo.currentData() or "")
        system_id = str(self.system_combo.currentData() or "")
        self._sketcher_engine.set_track_system(brand_id, system_id)

    def _on_space_changed(self, _index: int) -> None:
        raw_data = self.space_combo.currentData()
        path = Path(raw_data) if isinstance(raw_data, str) and raw_data else None
        self._sketcher_engine.space_underlay_path = str(path) if path is not None else None
        self.canvas.set_space_underlay(path)
        self.canvas.center_and_fit_workspace()

    def _on_tolerance_changed(self, tolerance: float) -> None:
        """Update solver tolerance without triggering a calculation."""
        self._sketcher_engine.set_tolerance(tolerance)

    def _on_track_opacity_changed(self, percent: int) -> None:
        """Adjust Layer 3 placed modular track opacity smoothly in real time."""
        self.canvas.set_track_opacity(percent / 100.0)

    def _on_canvas_tool_changed(self, tool: str) -> None:
        """Synchronize toolbar tool actions when canvas exits Draw mode (right-click/Esc)."""
        if tool == TOOL_PEN:
            self.action_pen.setChecked(True)
        elif tool == TOOL_ERASER:
            self.action_eraser.setChecked(True)
        elif tool == TOOL_PAN:
            self.action_pan.setChecked(True)

    def new_sketch(self, *, confirm: bool = True) -> bool:
        """Start a clean sketch, preserving selected Space boundary and viewport zoom."""
        has_content = bool(self.canvas.sketch_layer.nodes or self.canvas.track_layer.pieces)
        if confirm and has_content:
            reply = QMessageBox.question(
                self,
                "New Sketch",
                "Start a new sketch? Unsaved lines and generated track pieces will be cleared.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        self.clear_sketch()
        return True

    def clear_lines(self) -> None:
        """Clear ONLY Layer 2 hand-drawn strokes (keeps generated track, space, and backdrop)."""
        self.canvas.clear_drawn_lines()
        self.properties_dock.set_snap_enabled(False)
        self._sketcher_engine.set_dirty(False)

    def clear_track(self) -> None:
        """Clear ONLY Layer 3 generated modular track pieces & BOM (keeps sketch & space)."""
        self.canvas.clear_fitted_track()
        self._sketcher_engine.clear_last_result()
        self.properties_dock.clear_metrics()

    def center_viewport(self) -> None:
        """Translate viewport to center on scene ``(0, 0)``."""
        self.canvas.center_on_origin()

    def zoom_to_fit_viewport(self) -> None:
        """Fit space boundary and all drawn strokes into viewport with 40 px margin."""
        self.canvas.zoom_to_fit(margin_px=40.0)

    def apply_scale_calibration(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        real_world_mm: float,
    ) -> float:
        """Apply two-point calibration to the reference backdrop image."""
        new_scale = self.canvas.backdrop_layer.apply_calibration(p1, p2, real_world_mm)
        self._event_bus.toast_requested.emit(
            "Track Sketcher",
            f"Backdrop calibrated ({new_scale:.2f} mm/px)",
            "info",
        )
        return new_scale

    def import_image(self, path: Path | str, scale_mm_per_px: float = 2.0) -> bool:
        """Load image into Layer 1 and extract editable spline into Layer 2 (passive)."""
        file_path = Path(path)
        if not file_path.is_file():
            return False

        self.canvas.set_backdrop_image(file_path, mm_per_pixel=scale_mm_per_px)
        extraction = self._sketcher_engine.extract_image(
            file_path,
            scale_mm_per_px=scale_mm_per_px,
        )
        if extraction.spline_nodes:
            self.canvas.sketch_layer.set_nodes(
                extraction.spline_nodes,
                closed=extraction.is_closed,
                smooth=True,
            )
        self.canvas.zoom_to_fit()
        return True

    def clear_sketch(self) -> None:
        """Clear Layer 2 sketch strokes, Layer 3 fitted track pieces, and reset dock."""
        self.canvas.clear_sketch()
        self._sketcher_engine.clear_last_result()
        self.properties_dock.clear_metrics()
        self.properties_dock.set_snap_enabled(False)
        self._sketcher_engine.set_dirty(False)

    def _on_sketch_modified(self) -> None:
        nodes = self.canvas.sketch_layer.nodes
        has_nodes = bool(nodes)
        can_process = len(nodes) >= 3
        self._sketcher_engine.set_dirty(has_nodes)
        self.properties_dock.set_snap_enabled(can_process)

    def _active_space_bounds(self) -> tuple[float, float, float, float] | None:
        """Return ``(min_x, min_y, max_x, max_y)`` of the loaded Space underlay, if any."""
        data = self.canvas.space_layer.underlay_data
        if data is None or not data.is_valid:
            return None
        xs = [pt[0] for poly in data.outer_polygons for pt in poly]
        ys = [pt[1] for poly in data.outer_polygons for pt in poly]
        if not xs or not ys:
            return None
        return (min(xs), min(ys), max(xs), max(ys))

    def process_track_async(self) -> bool:
        """Launch asynchronous ``SolverWorker(QThread)`` to discretize the current sketch."""
        if self.is_processing:
            return False
        curve_pts = self.canvas.sketch_layer.get_evaluated_curve(samples_per_segment=12)
        if len(curve_pts) < 3:
            self.canvas.set_fitted_pieces([])
            self.properties_dock.clear_metrics()
            return False

        self.properties_dock.set_calculating(True)
        self.properties_dock.set_progress(5, "Starting discretizer...")

        worker = SolverWorker(
            solver=self._sketcher_engine.solver,
            spline_points=curve_pts,
            system_id=self._sketcher_engine.system_id,
            closed=self.canvas.sketch_layer.is_closed,
            parts_engine=self._sketcher_engine.parts_engine,
            tolerance=self.properties_dock.tolerance,
            space_underlay_path=self._sketcher_engine.space_underlay_path,
            reference_image_path=self._sketcher_engine.reference_image_path,
            space_bounds=self._active_space_bounds(),
            parent=self,
        )
        worker.progress_changed.connect(self.properties_dock.set_progress)
        worker.solution_ready.connect(self._on_worker_solution_ready)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._active_worker = worker
        worker.start()
        return True

    def _on_worker_solution_ready(
        self,
        _track_set: dict[str, Any] | None,
        result: SolverResult,
        is_closed: bool,
    ) -> None:
        self._sketcher_engine.set_last_result(result)
        if result.success and is_closed and result.pieces:
            self.canvas.set_fitted_pieces(
                result.pieces,
                overpasses=result.overpasses,
                is_closed=True,
                open_gap_endpoints=None,
            )
        else:
            # Strict Closed-Circuit Invariant: never render unclosed or runaway tracks
            self.canvas.clear_fitted_track()
        self.properties_dock.set_scale_notice(result.scale_notice)
        self.properties_dock.update_metrics(result)
        self.processing_finished.emit(result)

    def _on_worker_failed(self, error_msg: str) -> None:
        self._event_bus.toast_requested.emit(
            "Track Sketcher",
            f"Discretizer error: {error_msg}",
            "warning",
        )
        self.processing_finished.emit(None)

    def _on_worker_finished(self) -> None:
        self.properties_dock.set_calculating(False)
        worker = self._active_worker
        self._active_worker = None
        if worker is not None:
            worker.deleteLater()

    def snap_to_modular_track(self) -> SolverResult | None:
        """Synchronously run the Inverse Discretizer on Layer 2 and overlay track on Layer 3."""
        return self.regenerate_track()

    def regenerate_track(self) -> SolverResult | None:
        """Synchronously run ``DiscreteTrackSolver`` on Layer 2 and update Layer 3 & Dock."""
        curve_pts = self.canvas.sketch_layer.get_evaluated_curve(samples_per_segment=12)
        if len(curve_pts) < 3:
            self.canvas.set_fitted_pieces([])
            self.properties_dock.clear_metrics()
            return None

        self.properties_dock.set_calculating(True)
        try:
            result = self._sketcher_engine.solve_spline(
                spline_points=curve_pts,
                closed=self.canvas.sketch_layer.is_closed,
                tolerance=self.properties_dock.tolerance,
                progress_callback=self.properties_dock.set_progress,
                space_bounds=self._active_space_bounds(),
            )
            if result.success and result.is_closed and result.pieces:
                self.canvas.set_fitted_pieces(
                    result.pieces,
                    overpasses=result.overpasses,
                    is_closed=True,
                    open_gap_endpoints=None,
                )
            else:
                # Strict Closed-Circuit Invariant: keep Z-Layer 3 completely empty
                self.canvas.clear_fitted_track()
            self.properties_dock.set_scale_notice(result.scale_notice)
            self.properties_dock.update_metrics(result)
            return result
        finally:
            self.properties_dock.set_calculating(False)

    def export_trackset_json(
        self,
        output_path: Path | None = None,
        name: str = "Sketched Track Layout",
    ) -> Path | None:
        """Save the snapped layout as Tier 5 TrackSet JSON to ``~/.moduslot/documents/tracks/``."""
        saved = self._sketcher_engine.export_track_set_json(
            output_path=output_path,
            name=name,
        )
        if saved is None:
            self._event_bus.toast_requested.emit(
                "Track Sketcher",
                "Process a track loop before exporting TrackSet JSON.",
                "warning",
            )
            return None
        self._event_bus.track_saved.emit(str(saved))
        self._event_bus.toast_requested.emit(
            "Track Sketcher",
            f"Exported TrackSet JSON to {saved.name}",
            "info",
        )
        return saved

    def wait_for_worker(self, timeout_ms: int = 10000) -> bool:
        """Wait for any active background ``SolverWorker`` to complete cleanly."""
        if self._active_worker is not None and self._active_worker.isRunning():
            return self._active_worker.wait(timeout_ms)
        return True

    @override
    def is_dirty(self) -> bool:
        """Return True if the active sketch has unsaved edits."""
        return self._sketcher_engine.is_dirty

    @override
    def get_dock_widget(self) -> QWidget | None:
        """Return the ``SketcherPropertiesDock`` widget."""
        return self.properties_dock
