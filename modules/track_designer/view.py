"""Primary Track Designer view hosting the left Parts Palette, center Canvas & right Properties."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QShowEvent, QUndoStack
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.canvas import CIRCUIT_ANALYSIS_DEBOUNCE_MS, TrackCanvas
from modules.track_designer.commands import (
    AddIoNodeCommand,
    ChangeLayerCommand,
    DeleteIoNodeCommand,
    DeletePartsCommand,
    FlipPartCommand,
    PlacePartCommand,
    RotatePartsCommand,
    SetTrackModeCommand,
    SwapFlowDirectionCommand,
    UpdateIoNodeCommand,
)
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import DEFAULT_GRID_SPACING_MM, TrackDesignerEngine
from modules.track_designer.io_marker import format_slot_label
from modules.track_designer.palette import PartsPaletteWidget
from modules.track_designer.power import (
    POWER_OVERLAY_AVAILABLE_TOOLTIP,
    POWER_OVERLAY_UNAVAILABLE_TOOLTIP,
)
from modules.track_designer.recent_tracks import add_recent_track, remove_recent_track
from modules.track_designer.ruler_tool import ToolMode
from modules.track_designer.space_selector import SpaceUnderlaySelector
from moduslot.core import paths
from moduslot.core.config import get_config_manager
from moduslot.core.i18n import get_i18n
from moduslot.core.io_discovery import TrackIoBinding, get_io_registry
from moduslot.modules.base import BaseView
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.button_bar import BUTTON_BAR_ICON_SIZE
from moduslot.ui.icons import IconManager, get_icon_manager

PALETTE_MIN_WIDTH_PX = 260
PALETTE_DEFAULT_WIDTH_PX = 280


def _paths_match(path_a: Path, path_b: Path) -> bool:
    """Return True when ``path_a`` and ``path_b`` refer to the same file on disk."""
    try:
        return os.path.samefile(path_a, path_b)
    except OSError:
        return os.path.normcase(os.path.abspath(str(path_a))) == os.path.normcase(
            os.path.abspath(str(path_b))
        )


def _file_content_digest(path: Path) -> bytes | None:
    """Return SHA-256 digest of ``path`` bytes, or ``None`` if unreadable."""
    try:
        return hashlib.sha256(path.read_bytes()).digest()
    except OSError:
        return None


def _read_grid_spacing_preference() -> float:
    """Read grid spacing in mm from user preferences, defaulting to 50 mm."""
    cfg = get_config_manager()
    section = cfg.get_section(
        "track_designer",
        defaults={"grid_spacing_mm": DEFAULT_GRID_SPACING_MM},
    )
    try:
        return max(5.0, float(section.get("grid_spacing_mm", DEFAULT_GRID_SPACING_MM)))
    except (TypeError, ValueError):
        return DEFAULT_GRID_SPACING_MM


class TrackDesignerView(BaseView):
    """Central visual workspace for the Track Designer module.

    Manages a horizontal ``QSplitter`` with the ``PartsPaletteWidget`` on the left
    and the ``TrackCanvas`` expanding on the right/center, while instantiating
    ``TrackPropertiesDock`` for mounting in the shell's right-hand Properties dock.
    """

    def __init__(
        self,
        engine: TrackDesignerEngine,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("TrackDesignerView")
        self._td_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        # Re-entrancy guard breaking signal ping-pong cascades between the canvas,
        # properties dock and toolbar actions (Task 84).
        self._is_updating: bool = False

        # Trailing 150 ms debounce for heavy view-level circuit analysis (power
        # availability simulation) so bursts of edits never run it per change.
        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(CIRCUIT_ANALYSIS_DEBOUNCE_MS)
        self._analysis_timer.timeout.connect(self._run_deferred_circuit_analysis)

        # Application-level Undo/Redo Stack
        self.undo_stack = QUndoStack(self)

        # Horizontal Splitter: Left = Parts Palette, Right/Center = Track Canvas
        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.workspace_splitter.setObjectName("TrackDesignerWorkspaceSplitter")

        self.palette_widget = PartsPaletteWidget(engine=engine, parent=self.workspace_splitter)
        self.palette_widget.setMinimumWidth(PALETTE_MIN_WIDTH_PX)
        self.palette = self.palette_widget

        self.canvas = TrackCanvas(
            engine=engine,
            undo_stack=self.undo_stack,
            grid_spacing_mm=_read_grid_spacing_preference(),
            parent=self.workspace_splitter,
        )

        self.workspace_splitter.addWidget(self.palette_widget)
        self.workspace_splitter.addWidget(self.canvas)
        self.workspace_splitter.setStretchFactor(0, 0)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes([PALETTE_DEFAULT_WIDTH_PX, 900])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.workspace_splitter, 1)

        # Right-hand Track Properties Dock widget (mounted via module.get_dock_panel())
        self.properties_widget = TrackPropertiesDock(engine=engine, event_bus=self._event_bus)
        self.properties_panel = self.properties_widget
        self.properties_dock = self.properties_widget

        # Space boundary underlay toolbar selector & real-time live sync
        self._icon_manager: IconManager = get_icon_manager()
        self.active_underlay_path: Path | None = None
        self._underlay_loaded_mtime: float | None = None
        self._underlay_loaded_digest: bytes | None = None
        self._space_file_watcher = QFileSystemWatcher(self)
        self._space_file_watcher.fileChanged.connect(self._on_space_file_changed)
        self._event_bus.space_saved.connect(self._on_space_saved_event)
        self._event_bus.active_module_changed.connect(self._on_active_module_changed)
        self.space_selector = SpaceUnderlaySelector()
        self.space_selector.space_selected.connect(self._on_space_selected)

        # Wire Palette <-> Engine / UndoStack interactions
        self.palette_widget.part_clicked.connect(self._on_palette_part_clicked)
        self.palette_widget.part_hovered.connect(self._td_engine.set_ghost_candidate)
        self.palette_widget.part_unhovered.connect(self._td_engine.clear_ghost_candidate)
        self.palette_widget.flip_requested.connect(self._on_flip_requested)
        self.palette_widget.toggle_head_requested.connect(self._td_engine.toggle_track_head)
        self.palette_widget.visibility_changed.connect(self._on_palette_visibility_changed)
        self.palette_widget.search_escape_pressed.connect(self.canvas.setFocus)

        # Wire Properties Dock <-> Canvas ghost & UndoStack commands
        self.properties_widget.rotation_preview_changed.connect(
            self.canvas.set_rotation_preview_delta
        )
        self.properties_widget.rotation_preview_cleared.connect(self.canvas.clear_rotation_preview)
        self.properties_widget.rotation_apply_requested.connect(self.apply_rotation_delta)
        self.properties_widget.layer_change_requested.connect(self.apply_layer_change)
        self.properties_widget.flip_requested.connect(self._on_flip_requested)
        self.properties_widget.delete_requested.connect(self._on_delete_requested)
        self.properties_widget.locate_gap_requested.connect(self.canvas.locate_gap)
        self.properties_widget.swap_flow_direction_requested.connect(
            self._on_swap_flow_direction_requested
        )
        self.properties_widget.select_flow_conflict_requested.connect(
            self._on_select_flow_conflict_requested
        )
        self.properties_widget.track_mode_change_requested.connect(
            self._on_track_mode_change_requested
        )
        self.properties_widget.select_mode_conflict_requested.connect(
            self._on_select_mode_conflict_requested
        )
        self.properties_widget.io_node_updated.connect(self._on_io_node_updated)
        self.properties_widget.io_node_delete_requested.connect(self._on_io_node_delete_requested)
        self.properties_widget.io_node_add_requested.connect(self._on_io_node_add_requested)
        self.properties_widget.io_node_edit_requested.connect(self._on_io_node_edit_requested)

        # Create Toolbar & Menu Actions
        self._create_actions()
        self._refresh_action_icons()
        self._icon_manager.icons_updated.connect(self._refresh_action_icons)
        self._td_engine.circuit_changed.connect(self._schedule_deferred_circuit_analysis)
        self._td_engine.circuit_changed.connect(self.sync_active_track_bindings)
        self._update_power_overlay_availability()
        self.sync_active_track_bindings()

        # Sync dirty state with shell window title via EventBus
        self._td_engine.dirty_changed.connect(self._emit_document_state)
        self.canvas.grid_toggled.connect(self.action_grid.setChecked)
        self.canvas.tool_mode_changed.connect(self._on_canvas_tool_mode_changed)
        self.canvas.measurement_status_changed.connect(self._on_measurement_status_changed)
        self._event_bus.units_changed.connect(self._on_units_changed)

    def _create_actions(self) -> None:
        i18n = get_i18n()

        # Undo / Redo actions (dynamic text & automatic enable/disable)
        self.action_undo = self.undo_stack.createUndoAction(
            self,
            i18n.tr("track_designer.menu.undo", default="Undo"),
        )
        self.action_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.action_undo.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_undo.setProperty("sf_icon_name", "undo")
        self.addAction(self.action_undo)

        self.action_redo = self.undo_stack.createRedoAction(
            self,
            i18n.tr("track_designer.menu.redo", default="Redo"),
        )
        self.action_redo.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")])
        self.action_redo.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_redo.setProperty("sf_icon_name", "redo")
        self.addAction(self.action_redo)

        # Copy / Paste actions
        self.action_copy = QAction(
            i18n.tr("track_designer.menu.copy", default="Copy"),
            self,
        )
        self.action_copy.setShortcut(QKeySequence("Ctrl+C"))
        self.action_copy.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_copy.triggered.connect(self.canvas.copy_selected_parts)
        self.addAction(self.action_copy)

        self.action_paste = QAction(
            i18n.tr("track_designer.menu.paste", default="Paste"),
            self,
        )
        self.action_paste.setShortcut(QKeySequence("Ctrl+V"))
        self.action_paste.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_paste.triggered.connect(lambda: self.canvas.paste_parts())
        self.addAction(self.action_paste)

        # View group actions
        self.action_grid = QAction(
            i18n.tr("track_designer.toolbar.grid", default="Grid"),
            self,
        )
        self.action_grid.setCheckable(True)
        self.action_grid.setChecked(self.canvas.show_grid)
        self.action_grid.setToolTip(
            i18n.tr(
                "track_designer.toolbar.grid_tooltip",
                default="Toggle background coordinate grid",
            )
        )
        self.action_grid.setProperty("sf_icon_name", "view_2d")
        self.action_grid.toggled.connect(self.canvas.set_show_grid)

        self.action_snap = QAction(
            i18n.tr("track_designer.toolbar.snap", default="Snap"),
            self,
        )
        self.action_snap.setCheckable(True)
        self.action_snap.setChecked(self._td_engine.snap_enabled)
        self.action_snap.setToolTip(
            i18n.tr(
                "track_designer.toolbar.snap_tooltip",
                default="Toggle Port Snapping",
            )
        )
        self.action_snap.setProperty("sf_icon_name", "tool_snap")
        self.action_snap.toggled.connect(self._td_engine.set_snap_enabled)

        self.action_power_overlay = QAction(
            i18n.tr("track_designer.toolbar.power_overlay", default="⚡ Power Overlay"),
            self,
        )
        self.action_power_overlay.setObjectName("action_power_overlay")
        self.action_power_overlay.setCheckable(True)
        self.action_power_overlay.setChecked(False)
        self.action_power_overlay.setEnabled(False)
        self.action_power_overlay.setToolTip(POWER_OVERLAY_UNAVAILABLE_TOOLTIP)
        self.action_power_overlay.setProperty("sf_icon_name", "power_overlay")
        self.action_power_overlay.toggled.connect(self._on_power_overlay_toggled)
        self.addAction(self.action_power_overlay)

        # Mutually exclusive canvas tool mode actions (Select / Measure)
        self.tool_action_group = QActionGroup(self)
        self.tool_action_group.setExclusive(True)

        self.action_select_tool = QAction(
            i18n.tr("track_designer.toolbar.select", default="Select"),
            self,
        )
        self.action_select_tool.setObjectName("action_select_tool")
        self.action_select_tool.setCheckable(True)
        self.action_select_tool.setChecked(True)
        self.action_select_tool.setToolTip(
            i18n.tr(
                "track_designer.toolbar.select_tooltip",
                default="Select, drag, and rotate track pieces (Esc)",
            )
        )
        self.action_select_tool.setProperty("sf_icon_name", "tool_select")
        self.action_select_tool.triggered.connect(
            lambda _checked=False: self.canvas.set_tool_mode(ToolMode.SELECT)
        )
        self.tool_action_group.addAction(self.action_select_tool)
        self.addAction(self.action_select_tool)

        self.action_measure_tool = QAction(
            i18n.tr("track_designer.toolbar.measure", default="Measure (M)"),
            self,
        )
        self.action_measure_tool.setObjectName("action_measure_tool")
        self.action_measure_tool.setCheckable(True)
        self.action_measure_tool.setChecked(False)
        self.action_measure_tool.setShortcut(QKeySequence(Qt.Key.Key_M))
        self.action_measure_tool.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_measure_tool.setToolTip(
            i18n.tr(
                "track_designer.toolbar.measure_tooltip",
                default=(
                    "Measure Distance & Clearance (M) — Snap to ports, pieces, walls, "
                    "or grid. Hold Shift for angle constraint."
                ),
            )
        )
        self.action_measure_tool.setProperty("sf_icon_name", "tool_ruler")
        self.action_measure_tool.toggled.connect(self._on_measure_action_toggled)
        self.tool_action_group.addAction(self.action_measure_tool)
        self.addAction(self.action_measure_tool)

        self.action_center = QAction(
            i18n.tr("track_designer.toolbar.center", default="Center on Track"),
            self,
        )
        self.action_center.setToolTip(
            i18n.tr(
                "track_designer.toolbar.center_tooltip",
                default="Center canvas on active track layout or origin (0, 0)",
            )
        )
        self.action_center.setProperty("sf_icon_name", "search")
        self.action_center.triggered.connect(self.center_on_track)

        self.action_zoom_fit = QAction(
            i18n.tr("track_designer.toolbar.zoom_fit", default="Zoom to Fit"),
            self,
        )
        self.action_zoom_fit.setShortcut(QKeySequence("Ctrl+0"))
        self.action_zoom_fit.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_zoom_fit.setToolTip(
            i18n.tr(
                "track_designer.toolbar.zoom_fit_tooltip",
                default="Zoom to fit all placed track parts (Ctrl+0)",
            )
        )
        self.action_zoom_fit.setProperty("sf_icon_name", "zoom_fit")
        self.action_zoom_fit.triggered.connect(self.zoom_to_fit)
        self.addAction(self.action_zoom_fit)

        # Edit group actions
        self.action_flip = QAction(
            i18n.tr("track_designer.toolbar.flip", default="Flip (F)"),
            self,
        )
        self.action_flip.setToolTip(
            i18n.tr(
                "track_designer.toolbar.flip_tooltip",
                default="Flip Part (F) — Invert curve/lateral direction around entry anchor",
            )
        )
        self.action_flip.setProperty("sf_icon_name", "flip_horizontal")
        self.action_flip.triggered.connect(self._on_flip_requested)

        self.action_toggle_head = QAction(
            i18n.tr("track_designer.toolbar.toggle_head", default="Toggle Head (H)"),
            self,
        )
        self.action_toggle_head.setToolTip(
            i18n.tr(
                "track_designer.toolbar.toggle_head_tooltip",
                default="Toggle Track Head (H) — Switch building direction to opposite open port",
            )
        )
        self.action_toggle_head.setProperty("sf_icon_name", "track_head")
        self.action_toggle_head.triggered.connect(self._td_engine.toggle_track_head)

        self.action_delete = QAction(
            i18n.tr("track_designer.toolbar.delete", default="Delete"),
            self,
        )
        self.action_delete.setToolTip(
            i18n.tr(
                "track_designer.toolbar.delete_tooltip",
                default="Delete selected track piece (Del)",
            )
        )
        self.action_delete.setProperty("sf_icon_name", "delete")
        self.action_delete.triggered.connect(self._on_delete_requested)

        # Palette & Properties View menu toggle actions
        self.action_toggle_palette = QAction(
            i18n.tr("track_designer.menu.parts_palette", default="Parts Palette"),
            self,
        )
        self.action_toggle_palette.setCheckable(True)
        self.action_toggle_palette.setChecked(True)
        self.action_toggle_palette.setShortcut(QKeySequence("Ctrl+Alt+P"))
        self.action_toggle_palette.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_toggle_palette.setToolTip(
            i18n.tr(
                "track_designer.toolbar.toggle_palette_tooltip",
                default="Show or hide the left Parts Palette pane",
            )
        )
        self.action_toggle_palette.setProperty("sf_icon_name", "parts_manager")
        self.action_toggle_palette.toggled.connect(self.toggle_palette)
        self.addAction(self.action_toggle_palette)

        self.action_search_palette = QAction(
            i18n.tr("track_designer.menu.search_parts", default="Search Parts"),
            self,
        )
        self.action_search_palette.setShortcut(QKeySequence.StandardKey.Find)
        self.action_search_palette.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_search_palette.triggered.connect(self.focus_palette_search)
        self.addAction(self.action_search_palette)

        self.action_toggle_properties = QAction(
            i18n.tr("track_designer.menu.track_properties", default="Track Properties"),
            self,
        )
        self.action_toggle_properties.setCheckable(True)
        self.action_toggle_properties.setChecked(True)
        self.action_toggle_properties.setShortcut(QKeySequence("Ctrl+Alt+T"))
        self.action_toggle_properties.setShortcutContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self.action_toggle_properties.setToolTip(
            i18n.tr(
                "track_designer.toolbar.toggle_properties_tooltip",
                default="Show or hide the right Track Properties dock",
            )
        )
        self.action_toggle_properties.setProperty("sf_icon_name", "view_split")
        self.action_toggle_properties.setProperty("moduslot_dock_toggle", True)

        # File menu actions
        self.action_new_track = QAction(
            i18n.tr("track_designer.menu.new_track", default="New Track"),
            self,
        )
        self.action_new_track.setShortcut(QKeySequence.StandardKey.New)
        self.action_new_track.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_new_track.setProperty("sf_icon_name", "file_new")
        self.action_new_track.triggered.connect(self.new_track)
        self.addAction(self.action_new_track)

        self.action_open_track = QAction(
            i18n.tr("track_designer.menu.open_track", default="Open Track..."),
            self,
        )
        self.action_open_track.setShortcut(QKeySequence.StandardKey.Open)
        self.action_open_track.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_open_track.setProperty("sf_icon_name", "file_open")
        self.action_open_track.triggered.connect(self.open_track_dialog)
        self.addAction(self.action_open_track)

        self.action_save_track = QAction(
            i18n.tr("track_designer.menu.save_track", default="Save Track"),
            self,
        )
        self.action_save_track.setShortcut(QKeySequence.StandardKey.Save)
        self.action_save_track.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_save_track.setProperty("sf_icon_name", "file_save")
        self.action_save_track.triggered.connect(self.save_track_dialog)
        self.addAction(self.action_save_track)

        self.action_save_track_as = QAction(
            i18n.tr("track_designer.menu.save_track_as", default="Save Track As..."),
            self,
        )
        self.action_save_track_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.action_save_track_as.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.action_save_track_as.setProperty("sf_icon_name", "file_save")
        self.action_save_track_as.triggered.connect(self.save_track_as_dialog)
        self.addAction(self.action_save_track_as)

    def _on_io_node_updated(self, node_id: str, updates: dict[str, Any]) -> None:
        self.undo_stack.push(UpdateIoNodeCommand(self._td_engine, node_id, updates))
        self.sync_active_track_bindings()

    def _on_io_node_delete_requested(self, node_id: str) -> None:
        node = self._td_engine.get_io_node(node_id)
        parent_id = node.instance_id if node is not None else None
        self.undo_stack.push(DeleteIoNodeCommand(self._td_engine, node_id))
        if parent_id and self._td_engine.graph.get_piece(parent_id) is not None:
            self._td_engine.select_piece(parent_id)
            self.properties_widget.selection_tabs.setCurrentIndex(
                self.properties_widget.SENSORS_TAB_INDEX
            )
        self.sync_active_track_bindings()

    def _on_io_node_add_requested(self, instance_id: str, role: str) -> None:
        before_ids = set(self._td_engine.graph.io_nodes.keys())
        target_instance = instance_id.strip() or None
        self.undo_stack.push(AddIoNodeCommand(self._td_engine, target_instance, role=role))
        after_ids = set(self._td_engine.graph.io_nodes.keys())
        new_ids = list(after_ids - before_ids)
        if target_instance is not None:
            self._td_engine.select_piece(target_instance)
            self.canvas._sync_io_markers()
            self.properties_widget.refresh_from_selection()
            if new_ids:
                self.properties_widget.select_sensor_in_tab(new_ids[0])
        else:
            self.properties_widget.refresh_from_selection()
            if new_ids:
                self.properties_widget.select_global_sensor_in_tab(new_ids[0])
        self.sync_active_track_bindings()

    def _on_io_node_edit_requested(self, node_id: str) -> None:
        self._td_engine.select_io_node(node_id)

    def sync_active_track_bindings(self) -> None:
        """Publish active-track I/O bindings to ``IoDiscoveryRegistry`` (zero-knowledge)."""
        registry = get_io_registry()
        bindings: list[TrackIoBinding] = []
        for node in self._td_engine.list_io_nodes():
            if not node.bound_endpoint.strip():
                continue
            if node.is_global or not node.instance_id:
                bindings.append(
                    TrackIoBinding(
                        bound_endpoint=node.bound_endpoint.strip(),
                        marker_label=node.label,
                        role=node.role,
                        part_number="GLOBAL",
                        part_name="Track (Global)",
                        instance_id="",
                        slot_label="Global",
                        offset_mm=0.0,
                    )
                )
                continue
            piece = self._td_engine.graph.get_piece(node.instance_id)
            if piece is None:
                continue
            part_def = self._td_engine.get_part_definition(piece.part_number)
            part_name = (
                str(part_def.get("name") or piece.part_number)
                if isinstance(part_def, dict)
                else piece.part_number
            )
            bindings.append(
                TrackIoBinding(
                    bound_endpoint=node.bound_endpoint.strip(),
                    marker_label=node.label,
                    role=node.role,
                    part_number=piece.part_number,
                    part_name=part_name,
                    instance_id=piece.instance_id,
                    slot_label=format_slot_label(node.lane or "all", part_def),
                    offset_mm=float(node.offset_mm if node.offset_mm is not None else 0.0),
                )
            )
        track_name = self.get_document_name()
        if not bindings and not self._td_engine.graph.pieces:
            registry.clear_active_track_bindings()
        else:
            registry.update_active_track_bindings(track_name, bindings)

    def _refresh_action_icons(self) -> None:
        """Apply or re-tint toolbar action icons from ``IconManager``."""
        if not shiboken6.isValid(self):
            return
        icon_size = QSize(BUTTON_BAR_ICON_SIZE)
        for action in (
            self.action_select_tool,
            self.action_measure_tool,
            self.action_grid,
            self.action_snap,
            self.action_power_overlay,
            self.action_zoom_fit,
            self.action_center,
            self.action_flip,
            self.action_toggle_head,
            self.action_delete,
        ):
            if not shiboken6.isValid(action):
                continue
            icon_name = action.property("sf_icon_name")
            if isinstance(icon_name, str) and icon_name.strip():
                action.setIcon(
                    self._icon_manager.get_icon(
                        icon_name.strip(),
                        color_token="text-primary",
                        size=icon_size,
                    )
                )

    def ensure_space_selector(self) -> SpaceUnderlaySelector:
        """Return a valid, connected ``SpaceUnderlaySelector`` widget for the toolbar."""
        if not shiboken6.isValid(self.space_selector):
            self.space_selector = SpaceUnderlaySelector(icon_manager=self._icon_manager)
            self.space_selector.space_selected.connect(self._on_space_selected)
            underlay_path = self._td_engine.space_underlay_path
            if underlay_path:
                self.space_selector.select_space_path(Path(underlay_path), emit=False)
        return self.space_selector

    def center_on_track(self) -> None:
        """Center viewport on the active track layout bounding center or origin ``(0, 0)``."""
        bounds = self.canvas.compute_circuit_bounds()
        if bounds is None or bounds.isEmpty():
            self.canvas.center_view()
        else:
            center = bounds.center()
            self.canvas.centerOn(center)
            self.canvas.viewport().update()

    def zoom_to_fit(self) -> None:
        """Zoom the canvas viewport to fit all placed track parts."""
        self.canvas.zoom_to_fit()

    def _on_measure_action_toggled(self, checked: bool) -> None:
        """Toggle canvas between ``ToolMode.MEASURE`` and ``ToolMode.SELECT``."""
        target_mode = ToolMode.MEASURE if checked else ToolMode.SELECT
        if self.canvas.tool_mode != target_mode:
            self.canvas.set_tool_mode(target_mode)

    def _on_power_overlay_toggled(self, checked: bool) -> None:
        """Toggle Layer 3 voltage drop heatmap and dock electrical telemetry card."""
        if not shiboken6.isValid(self) or self._is_updating:
            return
        self._is_updating = True
        try:
            self.canvas.set_power_overlay_enabled(checked)
            self.properties_widget.set_power_overlay_active(checked)
        finally:
            self._is_updating = False

    def _schedule_deferred_circuit_analysis(self, *_args: object) -> None:
        """Restart the trailing debounce timer after any circuit topology change."""
        if shiboken6.isValid(self._analysis_timer):
            self._analysis_timer.start()

    def _run_deferred_circuit_analysis(self) -> None:
        """Run debounced view-level circuit analysis once edits have settled."""
        self._update_power_overlay_availability()

    @property
    def circuit_analysis_pending(self) -> bool:
        """Return True while canvas or view debounced circuit analysis is queued."""
        return self._analysis_timer.isActive() or self.canvas.circuit_analysis_pending

    def flush_circuit_analysis(self) -> bool:
        """Immediately run all pending debounced canvas and view circuit analysis."""
        ran_canvas = self.canvas.flush_circuit_analysis()
        ran_view = False
        if self._analysis_timer.isActive():
            self._analysis_timer.stop()
            self._run_deferred_circuit_analysis()
            ran_view = True
        return ran_canvas or ran_view

    def _update_power_overlay_availability(self, *_args: object) -> None:
        """Enable Power Overlay only when active system has electrical_baseline & powerbase."""
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.action_power_overlay):
            return
        sim = self._td_engine.evaluate_power_distribution()
        if sim.available:
            self.action_power_overlay.setEnabled(True)
            self.action_power_overlay.setToolTip(POWER_OVERLAY_AVAILABLE_TOOLTIP)
        else:
            if self.action_power_overlay.isChecked():
                self.action_power_overlay.setChecked(False)
            self.action_power_overlay.setEnabled(False)
            self.action_power_overlay.setToolTip(
                sim.unavailable_reason or POWER_OVERLAY_UNAVAILABLE_TOOLTIP
            )

    def _on_canvas_tool_mode_changed(self, mode: object) -> None:
        """Keep toolbar tool-group checked state synchronized with ``TrackCanvas.tool_mode``."""
        if not shiboken6.isValid(self):
            return
        is_measure = mode == ToolMode.MEASURE
        self.action_measure_tool.blockSignals(True)
        self.action_select_tool.blockSignals(True)
        self.action_measure_tool.setChecked(is_measure)
        self.action_select_tool.setChecked(not is_measure)
        self.action_measure_tool.blockSignals(False)
        self.action_select_tool.blockSignals(False)

    def _on_measurement_status_changed(self, text: str) -> None:
        """Stream live ruler measurement telemetry to the main status bar."""
        if not shiboken6.isValid(self):
            return
        if text:
            self._event_bus.status_badge_updated.emit("Status", text)
        else:
            self._event_bus.status_badge_updated.emit("", "Ready")

    def _on_swap_flow_direction_requested(self) -> None:
        """Push a reversible ``SwapFlowDirectionCommand`` when flow is not locked."""
        state = self._td_engine.evaluate_flow_direction()
        if state.is_locked:
            return
        self.undo_stack.push(SwapFlowDirectionCommand(self._td_engine))

    def _on_select_flow_conflict_requested(self) -> None:
        """Select all conflicting directional pieces on the canvas and center on them."""
        state = self._td_engine.evaluate_flow_direction()
        if not state.conflicting_instance_ids:
            return
        self._td_engine.select_pieces(sorted(state.conflicting_instance_ids))
        bounds = self.canvas.compute_selection_bounds()
        if bounds is not None and not bounds.isEmpty():
            self.canvas.centerOn(bounds.center())

    def _on_track_mode_change_requested(self, mode: str) -> None:
        """Push a reversible ``SetTrackModeCommand`` when track mode is not locked."""
        state = self._td_engine.evaluate_track_mode()
        if state.is_locked or state.mode == mode:
            return
        self.undo_stack.push(SetTrackModeCommand(self._td_engine, mode))

    def _on_select_mode_conflict_requested(self) -> None:
        """Select all conflicting analog/digital pieces on the canvas and center on them."""
        state = self._td_engine.evaluate_track_mode()
        if not state.conflicting_instance_ids:
            return
        self._td_engine.select_pieces(sorted(state.conflicting_instance_ids))
        bounds = self.canvas.compute_selection_bounds()
        if bounds is not None and not bounds.isEmpty():
            self.canvas.centerOn(bounds.center())

    def _on_units_changed(self, _unit_system: str) -> None:
        """Refresh active ruler overlay and status telemetry when unit preference changes."""
        if not shiboken6.isValid(self):
            return
        if self.canvas.ruler_overlay is not None:
            self.canvas.ruler_overlay.update()
            status_text = self.canvas.ruler_tool.status_text()
            if status_text:
                self._event_bus.status_badge_updated.emit("Status", status_text)
            self.canvas.viewport().update()

    def _set_watched_underlay(self, space_path: Path | None) -> None:
        """Update the active underlay path, mtime snapshot, and ``QFileSystemWatcher``."""
        watched_files = self._space_file_watcher.files()
        if watched_files:
            self._space_file_watcher.removePaths(watched_files)

        if space_path is None:
            self.active_underlay_path = None
            self._underlay_loaded_mtime = None
            self._underlay_loaded_digest = None
            return

        resolved = Path(os.path.abspath(str(space_path)))
        self.active_underlay_path = resolved
        if resolved.is_file():
            self._space_file_watcher.addPath(str(resolved))
            self._underlay_loaded_mtime = os.path.getmtime(resolved)
            self._underlay_loaded_digest = _file_content_digest(resolved)
        else:
            self._underlay_loaded_mtime = None
            self._underlay_loaded_digest = None

    def _on_space_selected(self, space_path: Path | None) -> None:
        """Apply selected Space boundary underlay to canvas and persist on the track graph."""
        loaded = self.canvas.set_space_underlay(space_path)
        if space_path is not None and loaded:
            self._td_engine.set_space_underlay_path(space_path)
            self._set_watched_underlay(space_path)
        else:
            self._td_engine.set_space_underlay_path(None)
            self._set_watched_underlay(None)

    def reload_active_underlay(self) -> bool:
        """Reload the active Space underlay geometry, collision checks, and notify via toast."""
        if self.active_underlay_path is None or not self.active_underlay_path.is_file():
            return False

        loaded = self.canvas.set_space_underlay(self.active_underlay_path)
        if not loaded:
            return False

        self._underlay_loaded_mtime = os.path.getmtime(self.active_underlay_path)
        self._underlay_loaded_digest = _file_content_digest(self.active_underlay_path)
        abs_path = str(self.active_underlay_path)
        if abs_path not in self._space_file_watcher.files():
            self._space_file_watcher.addPath(abs_path)

        if shiboken6.isValid(self.space_selector):
            self.space_selector.refresh_spaces()

        space_name = (
            self.canvas.space_underlay.name
            if self.canvas.space_underlay is not None
            else self.active_underlay_path.stem
        )
        i18n = get_i18n()
        title = i18n.tr("track_designer.space_sync.updated_title", default="Space Updated")
        message = i18n.tr(
            "track_designer.space_sync.updated_message",
            default="Space underlay '{name}' reloaded.",
        ).format(name=space_name)
        self._event_bus.toast_requested.emit(title, message, "info")
        return True

    def _on_space_saved_event(self, file_path: str) -> None:
        """React immediately to ``EventBus.space_saved`` when it matches the active underlay."""
        if not shiboken6.isValid(self) or not file_path:
            return
        if self.active_underlay_path is None:
            return
        if _paths_match(self.active_underlay_path, Path(file_path)):
            self.reload_active_underlay()

    def _on_space_file_changed(self, file_path: str) -> None:
        """React to external on-disk modifications reported by ``QFileSystemWatcher``."""
        if not shiboken6.isValid(self) or self.active_underlay_path is None:
            return
        if not _paths_match(self.active_underlay_path, Path(file_path)):
            return

        abs_path = str(self.active_underlay_path)
        if self.active_underlay_path.is_file() and abs_path not in self._space_file_watcher.files():
            self._space_file_watcher.addPath(abs_path)

        if not self.active_underlay_path.is_file():
            return

        current_digest = _file_content_digest(self.active_underlay_path)
        if (
            self._underlay_loaded_digest is not None
            and current_digest is not None
            and current_digest == self._underlay_loaded_digest
        ):
            return
        self.reload_active_underlay()

    def _check_underlay_freshness(self) -> bool:
        """Reload the active Space underlay if its disk mtime changed while inactive."""
        if self.active_underlay_path is None or not self.active_underlay_path.is_file():
            return False
        current_mtime = os.path.getmtime(self.active_underlay_path)
        if self._underlay_loaded_mtime is None or current_mtime > self._underlay_loaded_mtime:
            return self.reload_active_underlay()
        return False

    def _on_active_module_changed(self, module_id: str) -> None:
        """Verify underlay freshness when switching back into the Track Designer module."""
        if not shiboken6.isValid(self):
            return
        if module_id == "track_designer":
            self._check_underlay_freshness()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._check_underlay_freshness()

    # ------------------------------------------------------------------
    # Palette, Properties & Command Slots
    # ------------------------------------------------------------------
    def toggle_palette(self, visible: bool | None = None) -> bool:
        """Show, hide, or toggle the left-hand Parts Palette pane."""
        if not shiboken6.isValid(self.palette_widget):
            return False
        target = self.palette_widget.isHidden() if visible is None else bool(visible)
        self.palette_widget.setVisible(target)
        if shiboken6.isValid(self.action_toggle_palette):
            self.action_toggle_palette.blockSignals(True)
            self.action_toggle_palette.setChecked(target)
            self.action_toggle_palette.blockSignals(False)
        return target

    def focus_palette_search(self) -> None:
        """Ensure the Parts Palette is visible, focus its search bar, and select all text."""
        if not shiboken6.isValid(self.palette_widget):
            return
        if self.palette_widget.isHidden():
            self.toggle_palette(True)
        self.palette_widget.focus_search()

    def _on_palette_visibility_changed(self, visible: bool) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.action_toggle_palette):
            return
        self.action_toggle_palette.blockSignals(True)
        self.action_toggle_palette.setChecked(bool(visible))
        self.action_toggle_palette.blockSignals(False)

    @override
    def on_activated(self) -> None:
        super().on_activated()
        if shiboken6.isValid(self.space_selector):
            self.space_selector.refresh_spaces()
        self._check_underlay_freshness()

    def _on_palette_part_clicked(self, part_number: str) -> None:
        self.undo_stack.push(PlacePartCommand(self._td_engine, part_number))

    def _on_flip_requested(self) -> None:
        if self._td_engine.ghost_preview is not None or self._td_engine.selected_piece_id is None:
            self._td_engine.flip_active()
            return
        self.undo_stack.push(FlipPartCommand(self._td_engine, self._td_engine.selected_piece_id))

    def _on_delete_requested(self) -> None:
        ids = list(self._td_engine.selected_piece_ids)
        if not ids:
            return
        self.undo_stack.push(DeletePartsCommand(self._td_engine, ids))

    def apply_rotation_delta(self, delta_deg: float) -> None:
        """Commit a rotation delta for the current selection onto ``undo_stack``."""
        ids = list(self._td_engine.selected_piece_ids)
        if not ids or abs(delta_deg) < 1e-6:
            return
        self.undo_stack.push(RotatePartsCommand(self._td_engine, ids, delta_deg))

    def apply_layer_change(self, action: str) -> None:
        """Commit a Z-Index layer elevation change for the current selection onto ``undo_stack``."""
        ids = list(self._td_engine.selected_piece_ids)
        if not ids:
            return
        self.undo_stack.push(ChangeLayerCommand(self._td_engine, ids, action))

    def _emit_document_state(self, _dirty: bool | None = None) -> None:
        self._event_bus.document_state_changed.emit()

    def get_document_name(self) -> str | None:
        """Return active filename, ``Untitled.json`` when non-empty/dirty, or ``None``."""
        if self._td_engine.current_file_path is not None:
            return self._td_engine.current_file_path.name
        if self._td_engine.is_dirty or len(self._td_engine.graph) > 0:
            return "Untitled.json"
        return None

    def new_track(self) -> bool:
        """Start a fresh empty circuit after checking unsaved changes."""
        if self.is_dirty() and not self.prompt_save_dialog():
            return False
        self.undo_stack.clear()
        self._td_engine.new_track()
        self.canvas.set_space_underlay(None)
        self._set_watched_underlay(None)
        if shiboken6.isValid(self.space_selector):
            self.space_selector.select_space_path(None, emit=False)
        self.canvas.center_view()
        self._emit_document_state()
        return True

    def open_track_dialog(self) -> bool:
        """Prompt user for a saved track layout JSON and load it."""
        if self.is_dirty() and not self.prompt_save_dialog():
            return False
        tracks_dir = paths.get_tracks_dir()
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Open Track Layout",
            str(tracks_dir),
            "ModuSlot Track Files (*.moduslot *.mslot);;All Files (*)",
        )
        if not selected:
            return False
        return self.load_document(Path(selected))

    def save_track_dialog(self) -> bool:
        """Save to current path or prompt for a destination filename."""
        target = self._td_engine.current_file_path
        if target is None:
            return self.save_track_as_dialog()
        return self.save_document(target)

    def save_track_as_dialog(self) -> bool:
        """Always prompt for a destination filename and save the active track layout."""
        tracks_dir = paths.get_tracks_dir()
        suggested = (
            self._td_engine.current_file_path
            if self._td_engine.current_file_path is not None
            else tracks_dir / "track_layout.moduslot"
        )
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save Track Layout",
            str(suggested),
            "ModuSlot Track Files (*.moduslot *.mslot);;All Files (*)",
        )
        if not selected:
            return False
        return self.save_document(Path(selected))

    def open_recent_track(self, file_path: Path | str) -> bool:
        """Safely open a track from the recent tracks list with dirty-state protection."""
        target = Path(file_path)
        if not self.prompt_save_dialog():
            return False
        if not target.is_file():
            self._event_bus.toast_requested.emit(
                "File Not Found",
                f"Track file no longer exists: {target.name}",
                "warning",
            )
            remove_recent_track(target)
            return False
        return self.load_document(target)

    def prompt_save_dialog(self) -> bool:
        """Prompt user to save, discard, or cancel unsaved changes.

        Returns ``True`` if safe to proceed (saved or discarded), ``False`` if cancelled.
        """
        if not self.is_dirty():
            return True
        choice = QMessageBox.question(
            self,
            "Unsaved Track Changes",
            "The current track layout has unsaved changes. Save before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if choice == QMessageBox.StandardButton.Cancel:
            return False
        if choice == QMessageBox.StandardButton.Save:
            return self.save_track_dialog()
        return True

    @override
    def is_dirty(self) -> bool:
        """Return True if the active track layout has unsaved changes."""
        return self._td_engine.is_dirty

    @override
    def save_document(self, path: Path) -> bool:
        """Serialize the active track layout to ``path``."""
        ok = self._td_engine.save_track(path)
        if ok:
            self.undo_stack.setClean()
            add_recent_track(path)
            self._emit_document_state()
            self._event_bus.track_saved.emit(str(path.resolve()))
        return ok

    @override
    def load_document(self, path: Path) -> bool:
        """Deserialize a track layout from ``path`` and restore its Space underlay if present."""
        ok = self._td_engine.load_track(path)
        if ok:
            self.undo_stack.clear()
            self.undo_stack.setClean()
            underlay_raw = self._td_engine.space_underlay_path
            underlay_path = Path(underlay_raw) if underlay_raw else None
            if underlay_path is not None and underlay_path.is_file():
                loaded_underlay = self.canvas.set_space_underlay(underlay_path)
                self._set_watched_underlay(underlay_path if loaded_underlay else None)
                if shiboken6.isValid(self.space_selector):
                    self.space_selector.select_space_path(underlay_path, emit=False)
            else:
                self.canvas.set_space_underlay(None)
                self._set_watched_underlay(None)
                if shiboken6.isValid(self.space_selector):
                    self.space_selector.select_space_path(None, emit=False)
            self.canvas.zoom_to_fit()
            add_recent_track(path)
            self._emit_document_state()
        return ok
