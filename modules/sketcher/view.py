"""Primary visual view for the Track Sketcher module."""

from __future__ import annotations

from pathlib import Path
from typing import override

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from modules.sketcher.canvas import (
    TOOL_CALIBRATE,
    TOOL_FREEHAND,
    TOOL_POLYLINE,
    TOOL_SPLINE,
    SketcherCanvas,
)
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver import SolverResult
from slotforge.modules.base import BaseView
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.icons import get_icon_manager


class SketcherView(BaseView):
    """Interactive Track Sketcher workspace hosting the 4-layer canvas and toolbar controls."""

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
        """Enable or disable the Space Underlay dropdown based on soft dependency check."""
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

        # Track System Group widgets
        self.brand_combo = QComboBox(self)
        self.brand_combo.setObjectName("combo_sketcher_brand")
        self.brand_combo.setToolTip("Select Track Brand")
        self.brand_combo.setMinimumWidth(110)

        self.system_combo = QComboBox(self)
        self.system_combo.setObjectName("combo_sketcher_system")
        self.system_combo.setToolTip("Select Track System")
        self.system_combo.setMinimumWidth(170)

        self.space_combo = QComboBox(self)
        self.space_combo.setObjectName("combo_sketcher_space")
        self.space_combo.setToolTip("Select Space Boundary Underlay")
        self.space_combo.setMinimumWidth(140)

        # Drafting Tools Group actions
        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)

        self.action_freehand = QAction(icons.get_icon("tool_draw"), "Freehand", self)
        self.action_freehand.setCheckable(True)
        self.action_freehand.setToolTip("Freehand Pencil (smoothed spline)")
        self._tool_group.addAction(self.action_freehand)

        self.action_spline = QAction(icons.get_icon("vector-polygon"), "Spline", self)
        self.action_spline.setCheckable(True)
        self.action_spline.setChecked(True)
        self.action_spline.setToolTip("Click to place smooth spline anchor nodes")
        self._tool_group.addAction(self.action_spline)

        self.action_polyline = QAction(icons.get_icon("tool_select"), "Polyline", self)
        self.action_polyline.setCheckable(True)
        self.action_polyline.setToolTip("Click to place straight polyline vertices")
        self._tool_group.addAction(self.action_polyline)

        self.action_clear_sketch = QAction(icons.get_icon("delete"), "Clear Sketch", self)
        self.action_clear_sketch.setToolTip("Clear sketch strokes and fitted track")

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

        # Solve & Export Group actions & widgets
        self.action_regenerate = QAction(icons.get_icon("refresh"), "Regenerate Track", self)
        self.action_regenerate.setShortcut(QKeySequence("Ctrl+R"))
        self.action_regenerate.setToolTip("Re-solve discrete catalog track pieces (Ctrl+R)")

        self.auto_regenerate_checkbox = QCheckBox("Auto-regenerate", self)
        self.auto_regenerate_checkbox.setObjectName("chk_sketcher_auto_regen")
        self.auto_regenerate_checkbox.setChecked(True)
        self.auto_regenerate_checkbox.setToolTip("Auto-regenerate track on node release")

        self.action_open_in_designer = QAction(
            icons.get_icon("track_designer"),
            "Open in Track Designer",
            self,
        )
        self.action_open_in_designer.setShortcut(QKeySequence("Ctrl+Return"))
        self.action_open_in_designer.setToolTip("Export layout to Track Designer (Ctrl+Return)")

    def _connect_signals(self) -> None:
        self.brand_combo.currentIndexChanged.connect(self._on_brand_changed)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.space_combo.currentIndexChanged.connect(self._on_space_changed)

        self.action_freehand.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_FREEHAND))
        self.action_spline.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_SPLINE))
        self.action_polyline.triggered.connect(lambda: self.canvas.set_active_tool(TOOL_POLYLINE))
        self.action_clear_sketch.triggered.connect(self.clear_sketch)

        self.action_import_image.triggered.connect(self.import_image_dialog)
        self.action_onion_skin.toggled.connect(self.canvas.set_onion_skin)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self.action_calibrate_scale.toggled.connect(self._on_calibrate_toggled)

        self.action_regenerate.triggered.connect(self.regenerate_track)
        self.action_open_in_designer.triggered.connect(self.open_in_designer_requested.emit)

        self.canvas.sketch_modified.connect(self._on_sketch_modified)
        self.canvas.node_released.connect(self._on_node_released)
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
        """Populate Space Underlay dropdown from saved spaces when available."""
        if not self._spaces_enabled:
            return
        self.space_combo.blockSignals(True)
        current_path = self.space_combo.currentData()
        self.space_combo.clear()
        self.space_combo.addItem("None", None)
        for space_file in self._sketcher_engine.list_saved_spaces():
            self.space_combo.addItem(space_file.stem, str(space_file))
        if current_path is not None:
            idx = self.space_combo.findData(current_path)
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
        if self.canvas.sketch_layer.nodes:
            self.regenerate_track()

    def _on_space_changed(self, _index: int) -> None:
        raw_path = self.space_combo.currentData()
        path = Path(raw_path) if isinstance(raw_path, str) and raw_path else None
        self._sketcher_engine.space_underlay_path = str(path) if path is not None else None
        self.canvas.set_space_underlay(path)

    def _on_opacity_changed(self, value: int) -> None:
        self.opacity_label.setText(f"{value}%")
        self.canvas.set_backdrop_opacity(value)

    def _on_calibrate_toggled(self, checked: bool) -> None:
        if checked:
            self.canvas.set_active_tool(TOOL_CALIBRATE)
        elif self.action_freehand.isChecked():
            self.canvas.set_active_tool(TOOL_FREEHAND)
        elif self.action_polyline.isChecked():
            self.canvas.set_active_tool(TOOL_POLYLINE)
        else:
            self.canvas.set_active_tool(TOOL_SPLINE)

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
        """Load image into Layer 1, extract editable spline into Layer 2, and solve Layer 3."""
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
            self.regenerate_track()
        self.canvas.zoom_to_fit()
        return True

    def clear_sketch(self) -> None:
        """Clear Layer 2 sketch strokes and Layer 3 fitted track pieces."""
        self.canvas.clear_sketch()
        self.properties_dock.clear_metrics()
        self._sketcher_engine.set_dirty(False)

    def _on_sketch_modified(self) -> None:
        self._sketcher_engine.set_dirty(bool(self.canvas.sketch_layer.nodes))

    def _on_node_released(self) -> None:
        if self.auto_regenerate_checkbox.isChecked() and len(self.canvas.sketch_layer.nodes) >= 3:
            self.regenerate_track()

    def regenerate_track(self) -> SolverResult | None:
        """Run ``DiscreteTrackSolver`` on Layer 2 spline and update Layer 3 & Properties Dock."""
        curve_pts = self.canvas.sketch_layer.get_evaluated_curve(samples_per_segment=12)
        if len(curve_pts) < 3:
            self.canvas.set_fitted_pieces([])
            self.properties_dock.clear_metrics()
            return None

        result = self._sketcher_engine.solve_spline(
            spline_points=curve_pts,
            closed=self.canvas.sketch_layer.is_closed,
        )
        self.canvas.set_fitted_pieces(result.pieces)
        self.properties_dock.update_metrics(result)
        return result

    @override
    def is_dirty(self) -> bool:
        """Return True if the active sketch has unsaved edits."""
        return self._sketcher_engine.is_dirty

    @override
    def get_dock_widget(self) -> QWidget | None:
        """Return the ``SketcherPropertiesDock`` widget."""
        return self.properties_dock
