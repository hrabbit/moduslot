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
    QPushButton,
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

        # Tool Mode Button Group: Line/Bézier (P), Eraser (E), Pan/Select (V)
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)

        self.action_pen = QAction(icons.get_icon("tool_draw"), "🖊️ Line / Bézier (P)", self)
        self.action_pen.setCheckable(True)
        self.action_pen.setChecked(True)
        self.action_pen.setShortcut(QKeySequence("P"))
        self.action_pen.setToolTip("Draw straight or smooth Bézier track strokes (P)")
        self._tool_group.addAction(self.action_pen)

        self.action_eraser = QAction(icons.get_icon("delete"), "🧹 Eraser (E)", self)
        self.action_eraser.setCheckable(True)
        self.action_eraser.setShortcut(QKeySequence("E"))
        self.action_eraser.setToolTip("Trim or delete drawn line segments and vertices (E)")
        self._tool_group.addAction(self.action_eraser)

        self.action_pan = QAction(icons.get_icon("tool_select"), "✋ Pan / Select (V)", self)
        self.action_pan.setCheckable(True)
        self.action_pan.setShortcut(QKeySequence("V"))
        self.action_pan.setToolTip("Pan viewport or select/drag anchor handles (V)")
        self._tool_group.addAction(self.action_pan)

        # Grouped Viewport Navigation: [ ⌖ Center | ⤢ Zoom to Fit ]
        self.viewport_nav_widget = QWidget(self)
        self.viewport_nav_widget.setObjectName("SketcherViewportNavGroup")
        nav_layout = QHBoxLayout(self.viewport_nav_widget)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)

        self.viewport_button_group = QButtonGroup(self.viewport_nav_widget)
        self.viewport_button_group.setExclusive(False)

        self.btn_center = QPushButton("⌖ Center", self.viewport_nav_widget)
        self.btn_center.setObjectName("btn_sketcher_center")
        self.btn_center.setToolTip("Center viewport on scene origin (0, 0)")
        self.btn_center.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_center.setStyleSheet(
            "QPushButton { border-top-right-radius: 0px; border-bottom-right-radius: 0px; "
            "padding: 4px 10px; }"
        )

        self.btn_zoom_to_fit = QPushButton("⤢ Zoom to Fit", self.viewport_nav_widget)
        self.btn_zoom_to_fit.setObjectName("btn_sketcher_zoom_to_fit")
        self.btn_zoom_to_fit.setToolTip("Fit space boundary and drawn strokes to viewport")
        self.btn_zoom_to_fit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_zoom_to_fit.setStyleSheet(
            "QPushButton { border-top-left-radius: 0px; border-bottom-left-radius: 0px; "
            "border-left: none; padding: 4px 10px; }"
        )

        self.viewport_button_group.addButton(self.btn_center)
        self.viewport_button_group.addButton(self.btn_zoom_to_fit)
        nav_layout.addWidget(self.btn_center)
        nav_layout.addWidget(self.btn_zoom_to_fit)

    def _connect_signals(self) -> None:
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.space_combo.currentIndexChanged.connect(self._on_space_changed)

        self.action_pen.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PEN))
        self.action_eraser.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_ERASER))
        self.action_pan.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PAN))

        self.btn_center.clicked.connect(self.center_viewport)
        self.btn_zoom_to_fit.clicked.connect(self.zoom_to_fit_viewport)

        # Right Inspector Dock (Inverse Discretizer) signals
        self.properties_dock.tolerance_changed.connect(self._on_tolerance_changed)
        self.properties_dock.process_requested.connect(self.process_track_async)
        self.properties_dock.export_json_requested.connect(self.export_trackset_json)
        self.properties_dock.send_to_designer_requested.connect(
            self.open_in_designer_requested.emit
        )

        # Passive canvas observation ONLY (never auto-solves on sketch edits or node release)
        self.canvas.sketch_modified.connect(self._on_sketch_modified)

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
        _track_set: dict[str, Any],
        result: SolverResult,
        is_closed: bool,
    ) -> None:
        self._sketcher_engine.set_last_result(result)
        self.canvas.set_fitted_pieces(
            result.pieces,
            overpasses=result.overpasses,
            is_closed=is_closed,
            open_gap_endpoints=result.open_gap_endpoints,
        )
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
            )
            self.canvas.set_fitted_pieces(
                result.pieces,
                overpasses=result.overpasses,
                is_closed=result.is_closed,
                open_gap_endpoints=result.open_gap_endpoints,
            )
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
