"""Primary visual view for the Track Sketcher module."""

from __future__ import annotations

from pathlib import Path
from typing import override

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.canvas import (
    TOOL_CALIBRATE,
    TOOL_ERASER,
    TOOL_FREEHAND,
    TOOL_PEN,
    TOOL_POLYLINE,
    TOOL_SPLINE,
    SketcherCanvas,
)
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver import SolverResult
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import get_icon_manager


class SketcherView(BaseView):
    """Interactive Track Sketcher workspace hosting passive sketching and on-demand snapping."""

    open_in_designer_requested = Signal()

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

    def set_spaces_enabled(self, enabled: bool) -> None:
        """Enable or disable the Boundary / Space selector based on soft dependency check."""
        self._spaces_enabled = bool(enabled)
        self.space_combo.setEnabled(self._spaces_enabled)
        if not self._spaces_enabled:
            self.space_combo.blockSignals(True)
            self.space_combo.clear()
            self.space_combo.addItem("None", None)
            self.space_combo.blockSignals(False)
        else:
            self.refresh_spaces_selector()

    def _build_controls(self) -> None:
        icons = get_icon_manager()

        # Brand / System & Boundary Dropdowns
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
        self.space_combo.setToolTip("Select Table Boundary Preset or Space Underlay")
        self.space_combo.setMinimumWidth(150)
        self.boundary_combo = self.space_combo

        # Drawing Tool Group: Pen (P), Eraser (E), Eraser Size, plus Spline/Polyline/Freehand
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)

        self.action_pen = QAction(icons.get_icon("tool_draw"), "Pen (P)", self)
        self.action_pen.setCheckable(True)
        self.action_pen.setChecked(True)
        self.action_pen.setShortcut(QKeySequence("P"))
        self.action_pen.setToolTip("Draw smooth cyan track centerline stroke (P)")
        self._tool_group.addAction(self.action_pen)

        self.action_eraser = QAction(icons.get_icon("delete"), "Eraser (E)", self)
        self.action_eraser.setCheckable(True)
        self.action_eraser.setShortcut(QKeySequence("E"))
        self.action_eraser.setToolTip("Erase sketch stroke points (E)")
        self._tool_group.addAction(self.action_eraser)

        self.action_freehand = QAction(icons.get_icon("tool_draw"), "Freehand", self)
        self.action_freehand.setCheckable(True)
        self.action_freehand.setToolTip("Freehand Pencil (smoothed spline)")
        self._tool_group.addAction(self.action_freehand)

        self.action_spline = QAction(icons.get_icon("vector-polygon"), "Spline", self)
        self.action_spline.setCheckable(True)
        self.action_spline.setToolTip("Click to place smooth spline anchor nodes")
        self._tool_group.addAction(self.action_spline)

        self.action_polyline = QAction(icons.get_icon("tool_select"), "Polyline", self)
        self.action_polyline.setCheckable(True)
        self.action_polyline.setToolTip("Click to place straight polyline vertices")
        self._tool_group.addAction(self.action_polyline)

        self.eraser_size_widget = QWidget(self)
        er_layout = QHBoxLayout(self.eraser_size_widget)
        er_layout.setContentsMargins(4, 0, 4, 0)
        er_layout.setSpacing(4)
        self.eraser_size_slider = QSlider(Qt.Orientation.Horizontal, self.eraser_size_widget)
        self.eraser_size_slider.setObjectName("slider_sketcher_eraser_size")
        self.eraser_size_slider.setRange(20, 200)
        self.eraser_size_slider.setValue(80)
        self.eraser_size_slider.setFixedWidth(84)
        self.eraser_size_slider.setToolTip("Eraser radius (mm)")
        er_layout.addWidget(QLabel("Eraser Size:", self.eraser_size_widget))
        er_layout.addWidget(self.eraser_size_slider)

        # Canvas Action Group: + Obstacle, Undo, Redo, Clear (Ctrl+L)
        self.action_add_obstacle = QAction(icons.get_icon("vector-polygon"), "+ Obstacle", self)
        self.action_add_obstacle.setToolTip("Add rectangular keep-out obstacle boundary")

        self.action_undo = QAction("Undo", self)
        self.action_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.action_undo.setToolTip("Undo last sketch edit (Ctrl+Z)")
        self.action_undo.setEnabled(False)

        self.action_redo = QAction("Redo", self)
        self.action_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.action_redo.setToolTip("Redo sketch edit (Ctrl+Shift+Z)")
        self.action_redo.setEnabled(False)

        self.action_clear_sketch = QAction(icons.get_icon("delete"), "Clear (Ctrl+L)", self)
        self.action_clear_sketch.setShortcut(QKeySequence("Ctrl+L"))
        self.action_clear_sketch.setToolTip("Clear the current sketch stroke (Ctrl+L)")

        # Reference Image Group actions & widgets
        self.action_import_image = QAction(icons.get_icon("file_open"), "Import Image...", self)
        self.action_import_image.setToolTip("Import raster track diagram or blueprint")

        self.action_onion_skin = QAction(icons.get_icon("view_2d"), "Onion-Skin", self)
        self.action_onion_skin.setCheckable(True)
        self.action_onion_skin.setToolTip("Toggle reference image above/below fitted track")

        self.opacity_widget = QWidget(self)
        op_layout = QHBoxLayout(self.opacity_widget)
        op_layout.setContentsMargins(4, 0, 4, 0)
        op_layout.setSpacing(4)
        self.opacity_label = QLabel("60%", self.opacity_widget)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self.opacity_widget)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(60)
        self.opacity_slider.setFixedWidth(84)
        self.opacity_slider.setToolTip("Reference image opacity (0–100%)")
        op_layout.addWidget(QLabel("Opacity:", self.opacity_widget))
        op_layout.addWidget(self.opacity_slider)
        op_layout.addWidget(self.opacity_label)

        self.action_calibrate_scale = QAction(icons.get_icon("tool_ruler"), "Calibrate Scale", self)
        self.action_calibrate_scale.setCheckable(True)
        self.action_calibrate_scale.setToolTip("Click two points and enter real-world mm")

        # Explicit Snap & Export actions (no Auto-Regenerate)
        self.action_snap = QAction(icons.get_icon("refresh"), "⚡ Snap to Modular Track", self)
        self.action_snap.setShortcut(QKeySequence("Ctrl+R"))
        self.action_snap.setToolTip("Snap drawn loop to discrete catalog track pieces (Ctrl+R)")
        self.action_regenerate = self.action_snap

        self.action_open_in_designer = QAction(
            icons.get_icon("track_designer"),
            "Send to Track Designer",
            self,
        )
        self.action_open_in_designer.setShortcut(QKeySequence("Ctrl+Return"))
        self.action_open_in_designer.setToolTip("Send snapped layout to Track Designer as seed")

    def _connect_signals(self) -> None:
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.space_combo.currentIndexChanged.connect(self._on_space_changed)

        self.action_pen.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_PEN))
        self.action_eraser.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_ERASER))
        self.action_freehand.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_FREEHAND))
        self.action_spline.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_SPLINE))
        self.action_polyline.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_POLYLINE))
        self.eraser_size_slider.valueChanged.connect(self._on_eraser_size_changed)

        self.action_add_obstacle.triggered.connect(self.add_obstacle)
        self.action_undo.triggered.connect(self.canvas.undo_stack.undo)
        self.action_redo.triggered.connect(self.canvas.undo_stack.redo)
        self.canvas.undo_stack.canUndoChanged.connect(self.action_undo.setEnabled)
        self.canvas.undo_stack.canRedoChanged.connect(self.action_redo.setEnabled)
        self.action_clear_sketch.triggered.connect(self.clear_sketch_with_confirmation)

        self.action_import_image.triggered.connect(self.import_image_dialog)
        self.action_onion_skin.toggled.connect(self.canvas.set_onion_skin)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self.action_calibrate_scale.toggled.connect(self._on_calibrate_toggled)

        self.action_snap.triggered.connect(self.snap_to_modular_track)
        self.action_open_in_designer.triggered.connect(self.open_in_designer_requested.emit)

        # Right Inspector Dock (Inverse Discretizer) signals
        self.properties_dock.tolerance_changed.connect(self._on_tolerance_changed)
        self.properties_dock.snap_requested.connect(self.snap_to_modular_track)
        self.properties_dock.export_json_requested.connect(self.export_trackset_json)
        self.properties_dock.send_to_designer_requested.connect(
            self.open_in_designer_requested.emit
        )

        # Passive canvas observation ONLY (never auto-solves on sketch edits or node release)
        self.canvas.sketch_modified.connect(self._on_sketch_modified)
        self.canvas.calibration_points_ready.connect(self._on_calibration_points_ready)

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
        """Populate Boundary dropdown with table presets and saved Space files."""
        if not self._spaces_enabled:
            return
        self.space_combo.blockSignals(True)
        current_data = self.space_combo.currentData()
        self.space_combo.clear()
        self.space_combo.addItem("None", None)
        for label, w_mm, h_mm in self._sketcher_engine.list_boundary_presets():
            self.space_combo.addItem(label, ("preset", w_mm, h_mm))
        for space_file in self._sketcher_engine.list_saved_spaces():
            self.space_combo.addItem(space_file.stem, str(space_file))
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
        if isinstance(raw_data, tuple) and len(raw_data) == 3 and raw_data[0] == "preset":
            self._sketcher_engine.space_underlay_path = None
            self.canvas.set_rectangular_boundary(float(raw_data[1]), float(raw_data[2]))
            return
        path = Path(raw_data) if isinstance(raw_data, str) and raw_data else None
        self._sketcher_engine.space_underlay_path = str(path) if path is not None else None
        self.canvas.set_space_underlay(path)

    def _on_eraser_size_changed(self, value: int) -> None:
        self.canvas.set_eraser_radius(float(value))

    def _on_tolerance_changed(self, tolerance: float) -> None:
        """Update solver tolerance without triggering a calculation."""
        self._sketcher_engine.set_tolerance(tolerance)

    def _on_opacity_changed(self, value: int) -> None:
        self.opacity_label.setText(f"{value}%")
        self.canvas.set_backdrop_opacity(value)

    def _on_calibrate_toggled(self, checked: bool) -> None:
        if checked:
            self.canvas.set_active_tool(TOOL_CALIBRATE)
        elif self.action_eraser.isChecked():
            self.canvas.set_active_tool(TOOL_ERASER)
        elif self.action_freehand.isChecked():
            self.canvas.set_active_tool(TOOL_FREEHAND)
        elif self.action_polyline.isChecked():
            self.canvas.set_active_tool(TOOL_POLYLINE)
        elif self.action_spline.isChecked():
            self.canvas.set_active_tool(TOOL_SPLINE)
        else:
            self.canvas.set_active_tool(TOOL_PEN)

    def _on_calibration_points_ready(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
    ) -> None:
        real_mm, ok = QInputDialog.getDouble(
            self,
            "Calibrate Real-World Dimension",
            "Enter known real-world distance between the two points (mm):",
            156.0,
            10.0,
            50000.0,
            1,
        )
        self.action_calibrate_scale.setChecked(False)
        if ok and real_mm > 0.0:
            self.apply_scale_calibration(p1, p2, real_mm)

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

    def import_image_dialog(self) -> bool:
        """Prompt user to pick a raster diagram file and extract its centerline."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Track Reference Image",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not file_path:
            return False
        return self.import_image(Path(file_path))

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

    def add_obstacle(self) -> None:
        """Add a rectangular keep-out obstacle to the active boundary."""
        self.canvas.add_obstacle()

    def clear_sketch_with_confirmation(self) -> bool:
        """Prompt user confirmation before clearing the sketch stroke and fitted pieces."""
        if not self.canvas.sketch_layer.nodes and not self.canvas.track_layer.pieces:
            return False
        reply = QMessageBox.question(
            self,
            "Clear Sketch",
            "Clear the current sketch stroke and fitted track?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        self.clear_sketch()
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
        has_closed_loop = len(nodes) >= 3 and self.canvas.sketch_layer.is_closed
        self._sketcher_engine.set_dirty(has_nodes)
        self.properties_dock.set_snap_enabled(has_closed_loop)

    def snap_to_modular_track(self) -> SolverResult | None:
        """Explicitly run the Inverse Discretizer on Layer 2 and overlay track on Layer 3."""
        return self.regenerate_track()

    def regenerate_track(self) -> SolverResult | None:
        """Run ``DiscreteTrackSolver`` on Layer 2 spline and update Layer 3 & Inspector Dock."""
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
                "Snap a track loop before exporting TrackSet JSON.",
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

    @override
    def is_dirty(self) -> bool:
        """Return True if the active sketch has unsaved edits."""
        return self._sketcher_engine.is_dirty

    @override
    def get_dock_widget(self) -> QWidget | None:
        """Return the ``SketcherPropertiesDock`` widget."""
        return self.properties_dock
