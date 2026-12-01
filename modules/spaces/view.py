"""Primary workspace view for the Spaces & Room Boundary Designer module."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, override

from PySide6.QtGui import QAction, QKeySequence, QUndoStack
from PySide6.QtWidgets import QFileDialog, QMenu, QVBoxLayout, QWidget

from modules.spaces.canvas import SpacesCanvas
from modules.spaces.commands import AdjustSegmentPropertiesCommand
from modules.spaces.engine import DEFAULT_SPACES_CONFIG, SpacesEngine
from modules.spaces.exporters.pdf_exporter import SpaceBlueprintPdfExporter
from modules.spaces.models import SpaceDocument
from modules.spaces.properties_dock import SpacePropertiesDock
from modules.spaces.widgets.status_area_badge import SpacesAreaStatusWidget
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus


class SpacesView(BaseView):
    """Central view hosting ``SpacesCanvas``, ``QUndoStack``, and file/export actions."""

    def __init__(
        self,
        engine: SpacesEngine,
        dock: SpacePropertiesDock | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("SpacesView")
        self._spaces_engine = engine
        self._dock = dock
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._current_file_path: Path | None = None
        self._exporter = SpaceBlueprintPdfExporter()

        self.undo_stack = QUndoStack(self)
        self.document = SpaceDocument(name="Untitled Space")
        self.canvas = SpacesCanvas(
            document=self.document,
            undo_stack=self.undo_stack,
            parent=self,
        )
        self.area_status_widget = SpacesAreaStatusWidget(
            config_manager=engine.config_manager,
            event_bus=self._event_bus,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.canvas)

        self._create_actions()
        self._apply_engine_settings(engine.get_settings())
        self._wire_signals()
        self.refresh_recent_files_menu()
        self.update_area_status()

    @property
    def current_file_path(self) -> Path | None:
        """Return the active saved JSON file path, or ``None`` for unsaved documents."""
        return self._current_file_path

    def _create_actions(self) -> None:
        # Toolbar actions
        self.action_grid = QAction("Grid", self)
        self.action_grid.setCheckable(True)
        self.action_grid.setChecked(True)
        self.action_grid.setProperty("sf_icon_name", "view_2d")
        self.action_grid.setToolTip("Toggle background reference grid")
        self.action_grid.toggled.connect(self._on_grid_toggled)

        self.action_snap = QAction("Snap", self)
        self.action_snap.setCheckable(True)
        self.action_snap.setChecked(True)
        self.action_snap.setProperty("sf_icon_name", "tool_snap")
        self.action_snap.setToolTip("Toggle snap-to-grid alignment")
        self.action_snap.toggled.connect(self._on_snap_toggled)

        self.action_zoom_fit = QAction("Zoom to Fit", self)
        self.action_zoom_fit.setProperty("sf_icon_name", "zoom_fit")
        self.action_zoom_fit.setToolTip("Fit entire space boundary in viewport")
        self.action_zoom_fit.triggered.connect(self.canvas.zoom_to_fit)

        self.action_center = QAction("Center on Space", self)
        self.action_center.setProperty("sf_icon_name", "search")
        self.action_center.setToolTip("Center viewport on the space bounding box")
        self.action_center.triggered.connect(self.canvas.center_on_space)

        # File menu actions
        self.action_new_space = QAction("New Space", self)
        self.action_new_space.setShortcut(QKeySequence(QKeySequence.StandardKey.New))
        self.action_new_space.setProperty("sf_icon_name", "file_new")
        self.action_new_space.triggered.connect(self._on_new_space)

        self.action_open_space = QAction("Open Space...", self)
        self.action_open_space.setShortcut(QKeySequence(QKeySequence.StandardKey.Open))
        self.action_open_space.setProperty("sf_icon_name", "file_open")
        self.action_open_space.triggered.connect(self._on_open_space_dialog)

        self.recent_menu = QMenu("Open Recent", self)
        self.action_open_recent = self.recent_menu.menuAction()
        self.action_open_recent.setText("Open Recent")

        self.action_save_space = QAction("Save Space", self)
        self.action_save_space.setShortcut(QKeySequence(QKeySequence.StandardKey.Save))
        self.action_save_space.setProperty("sf_icon_name", "file_save")
        self.action_save_space.triggered.connect(self._on_save_space)

        self.action_save_space_as = QAction("Save Space As...", self)
        save_as_seq = QKeySequence(QKeySequence.StandardKey.SaveAs)
        if save_as_seq.isEmpty():
            save_as_seq = QKeySequence("Ctrl+Shift+S")
        self.action_save_space_as.setShortcut(save_as_seq)
        self.action_save_space_as.setProperty("sf_icon_name", "file_save")
        self.action_save_space_as.triggered.connect(self._on_save_space_as_dialog)

        self.action_export_pdf = QAction("Export as PDF...", self)
        self.action_export_pdf.setShortcut(QKeySequence("Ctrl+Shift+P"))
        self.action_export_pdf.setProperty("sf_icon_name", "file_export")
        self.action_export_pdf.triggered.connect(self._on_export_pdf_dialog)

        # Edit menu actions
        self.action_undo = self.undo_stack.createUndoAction(self, "Undo")
        self.action_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.action_undo.setProperty("sf_icon_name", "undo")

        self.action_redo = self.undo_stack.createRedoAction(self, "Redo")
        self.action_redo.setShortcut(QKeySequence("Ctrl+Y"))
        self.action_redo.setProperty("sf_icon_name", "redo")

        self.action_delete = QAction("Delete", self)
        self.action_delete.setShortcut(QKeySequence("Delete"))
        self.action_delete.setProperty("sf_icon_name", "delete")
        self.action_delete.triggered.connect(lambda: self.canvas.delete_selected(hard=False))

    def _wire_signals(self) -> None:
        self.canvas.document_changed.connect(self._on_document_changed)
        self.canvas.segment_selected.connect(self._on_segment_selected)
        self.canvas.handle_selected.connect(self._on_handle_selected)
        self.canvas.selection_cleared.connect(self._on_selection_cleared)
        self.undo_stack.cleanChanged.connect(self._on_clean_changed)
        self.undo_stack.indexChanged.connect(self._on_undo_index_changed)
        self._spaces_engine.settings_changed.connect(self._apply_engine_settings)
        self._spaces_engine.recent_files_changed.connect(self.refresh_recent_files_menu)

        if self._dock is not None:
            self._dock.anchor_changed.connect(self.canvas.set_selected_anchor)
            self._dock.apply_requested.connect(self._on_dock_apply_requested)

    def _apply_engine_settings(self, settings: dict[str, Any]) -> None:
        spacing = float(settings.get("grid_spacing_mm", DEFAULT_SPACES_CONFIG["grid_spacing_mm"]))
        show_grid = bool(settings.get("show_grid", DEFAULT_SPACES_CONFIG["show_grid"]))
        snap = bool(settings.get("snap_to_grid", DEFAULT_SPACES_CONFIG["snap_to_grid"]))
        fill_hex = str(settings.get("fill_color", DEFAULT_SPACES_CONFIG["fill_color"]))
        stroke_hex = str(settings.get("stroke_color", DEFAULT_SPACES_CONFIG["stroke_color"]))

        self.canvas.set_grid_spacing_mm(spacing)
        self.canvas.set_show_grid(show_grid)
        self.canvas.set_snap_to_grid(snap)
        self.canvas.set_colors(fill_hex, stroke_hex)

        self.action_grid.blockSignals(True)
        self.action_grid.setChecked(show_grid)
        self.action_grid.blockSignals(False)

        self.action_snap.blockSignals(True)
        self.action_snap.setChecked(snap)
        self.action_snap.blockSignals(False)

    def _on_grid_toggled(self, checked: bool) -> None:
        self.canvas.set_show_grid(checked)
        self._spaces_engine.update_settings({"show_grid": checked})

    def _on_snap_toggled(self, checked: bool) -> None:
        self.canvas.set_snap_to_grid(checked)
        self._spaces_engine.update_settings({"snap_to_grid": checked})

    def update_area_status(self) -> None:
        """Recalculate space validity and net area and refresh ``area_status_widget``."""
        loops = self.document.loops
        if not loops:
            self.area_status_widget.update_status(
                is_valid=False,
                net_area_mm2=0.0,
                error_reason="incomplete",
            )
            return

        if any(lp.is_self_intersecting for lp in loops):
            self.area_status_widget.update_status(
                is_valid=False,
                net_area_mm2=0.0,
                error_reason="invalid_boundary",
            )
            return

        if any(not lp.is_closed or not lp.is_valid for lp in loops):
            self.area_status_widget.update_status(
                is_valid=False,
                net_area_mm2=0.0,
                error_reason="incomplete",
            )
            return

        net_area_mm2 = self.document.calculate_net_area()
        self.area_status_widget.update_status(
            is_valid=True,
            net_area_mm2=net_area_mm2,
        )

    def _on_clean_changed(self, _is_clean: bool) -> None:
        self._event_bus.document_state_changed.emit()

    def _on_undo_index_changed(self, _index: int) -> None:
        self.update_area_status()
        self._event_bus.document_state_changed.emit()

    def _on_document_changed(self) -> None:
        self._spaces_engine.compute_summary(self.document)
        self.update_area_status()
        self._event_bus.document_state_changed.emit()
        if (
            self._dock is not None
            and self.canvas.selected_segment_id in self.document.segments
            and self.canvas.selected_segment_id is not None
        ):
            self._dock.load_segment(
                self.document,
                self.canvas.selected_segment_id,
                self.canvas.selected_anchor_id,
            )

    def _on_segment_selected(self, segment_id: str, anchor_handle_id: str) -> None:
        if self._dock is not None:
            self._dock.load_segment(self.document, segment_id, anchor_handle_id)

    def _on_handle_selected(self, _handle_id: str) -> None:
        if self._dock is not None:
            self._dock.clear_selection()

    def _on_selection_cleared(self) -> None:
        if self._dock is not None:
            self._dock.clear_selection()

    def _on_dock_apply_requested(
        self,
        segment_id: str,
        anchor_handle_id: str,
        length: float,
        angle: float,
        bow_offset: float,
    ) -> None:
        if segment_id not in self.document.segments:
            return
        self.undo_stack.push(
            AdjustSegmentPropertiesCommand(
                self.document,
                segment_id,
                anchor_handle_id,
                length=length,
                angle_degrees=angle,
                bow_offset=bow_offset,
                on_changed=self._on_canvas_refresh,
            )
        )

    def _on_canvas_refresh(self) -> None:
        self.canvas.viewport().update()
        self._on_document_changed()

    def refresh_recent_files_menu(self, _files: list[str] | None = None) -> None:
        """Rebuild the ``File -> Open Recent`` submenu from persisted MRU paths."""
        self.recent_menu.clear()
        recent = self._spaces_engine.get_recent_files()
        if not recent:
            empty_act = self.recent_menu.addAction("(No Recent Spaces)")
            empty_act.setEnabled(False)
            return

        for raw_path in recent:
            path = Path(raw_path)
            act = self.recent_menu.addAction(path.name)
            act.setToolTip(str(path))
            act.triggered.connect(lambda _checked=False, p=path: self.load_document(p))

    # ------------------------------------------------------------------
    # Document persistence & PDF export
    # ------------------------------------------------------------------
    def new_space(self, name: str = "Untitled Space") -> None:
        """Reset workspace to a blank ``SpaceDocument``."""
        self.document = SpaceDocument(name=name)
        self._current_file_path = None
        self.undo_stack.clear()
        self.canvas.set_document(self.document)
        self.canvas.zoom_to_fit()
        self._spaces_engine.compute_summary(self.document)
        self.update_area_status()
        self._event_bus.document_state_changed.emit()

    def open_space(self) -> None:
        """Open an existing space document via file dialog."""
        start_dir = str(self._spaces_engine.get_spaces_dir())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Space",
            start_dir,
            "ModuSlot Spaces (*.msspace *.json *.sfspace);;All Files (*)",
        )
        if file_path:
            self.load_document(Path(file_path))

    def save_space(self) -> None:
        """Save the active space document, prompting for a path if unsaved."""
        if self._current_file_path is not None:
            self.save_document(self._current_file_path)
        else:
            self.save_space_as()

    def save_space_as(self) -> None:
        """Prompt for a destination path and save the active space document."""
        start_dir = str(self._spaces_engine.get_spaces_dir() / f"{self.document.name}.msspace")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Space As",
            start_dir,
            "ModuSlot Spaces (*.msspace *.json);;All Files (*)",
        )
        if file_path:
            target = Path(file_path)
            if target.suffix.lower() not in {".msspace", ".json"}:
                target = target.with_suffix(".msspace")
            self.save_document(target)

    def _on_new_space(self) -> None:
        self.new_space()

    def _on_open_space_dialog(self) -> None:
        self.open_space()

    def _on_save_space(self) -> None:
        self.save_space()

    def _on_save_space_as_dialog(self) -> None:
        self.save_space_as()

    def _on_export_pdf_dialog(self) -> None:
        start_dir = str(self._spaces_engine.get_spaces_dir() / f"{self.document.name}.pdf")
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Space Blueprint as PDF",
            start_dir,
            "PDF Blueprint (*.pdf)",
        )
        if file_path:
            target = Path(file_path)
            if target.suffix.lower() != ".pdf":
                target = target.with_suffix(".pdf")
            self.export_pdf(target)

    def export_pdf(self, path: Path) -> bool:
        """Export the active space document to a single-page technical PDF blueprint."""
        settings = self._spaces_engine.get_settings()
        ok = self._exporter.export(
            self.document,
            path,
            source_file_path=self._current_file_path,
            fill_color=str(settings.get("fill_color", "#0284C7")),
            stroke_color="#0F172A",
        )
        if ok:
            self._event_bus.toast_requested.emit(
                "Spaces",
                f"Exported blueprint PDF: {path.name}",
                "success",
            )
        else:
            self._event_bus.toast_requested.emit(
                "Spaces",
                "Failed to export blueprint PDF.",
                "error",
            )
        return ok

    @override
    def is_dirty(self) -> bool:
        """Return True when the active space document has unsaved edits."""
        return not self.undo_stack.isClean()

    @override
    def save_document(self, path: Path) -> bool:
        """Normalize coordinates to bbox center, save JSON to ``path``, and update MRU."""
        try:
            if self.document.name == "Untitled Space" and path.stem:
                self.document.name = path.stem
            self.document.save_to_file(path, normalize=True)
            self._current_file_path = path
            self.undo_stack.setClean()
            self._spaces_engine.record_recent_file(path)
            self.canvas.viewport().update()
            self._spaces_engine.compute_summary(self.document)
            self.update_area_status()
            self._event_bus.document_state_changed.emit()
            self._event_bus.space_saved.emit(os.path.abspath(str(path)))
            self._event_bus.toast_requested.emit(
                "Spaces",
                f"Saved space: {path.name}",
                "success",
            )
            return True
        except (OSError, ValueError):
            self._event_bus.toast_requested.emit(
                "Spaces",
                f"Failed to save space: {path.name}",
                "error",
            )
            return False

    @override
    def load_document(self, path: Path) -> bool:
        """Load a saved ``SpaceDocument`` from ``path`` into the canvas."""
        try:
            loaded = SpaceDocument.load_from_file(path)
        except (OSError, ValueError):
            self._event_bus.toast_requested.emit(
                "Spaces",
                f"Failed to open space: {path.name}",
                "error",
            )
            return False

        self.document = loaded
        self._current_file_path = path
        self.undo_stack.clear()
        self.canvas.set_document(loaded)
        self.canvas.zoom_to_fit()
        self._spaces_engine.record_recent_file(path)
        self._spaces_engine.compute_summary(loaded)
        self.update_area_status()
        self._event_bus.document_state_changed.emit()
        return True
