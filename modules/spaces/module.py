"""Microkernel entry point for the Spaces & Room Boundary Designer module."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QDockWidget, QLabel, QPushButton, QVBoxLayout, QWidget

from modules.spaces.canvas import TOOL_DRAW, TOOL_SELECT
from modules.spaces.engine import DEFAULT_SPACES_CONFIG, SpacesEngine
from modules.spaces.preferences_widget import SpacesPreferencesWidget
from modules.spaces.properties_dock import SpacePropertiesDock
from modules.spaces.view import SpacesView
from moduslot.core import paths
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.button_bar import SFSegmentedButtonGroup, make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class SpacesSummaryCard(QWidget):
    """Dashboard summary card contributed by the Spaces & Boundaries module."""

    def __init__(
        self,
        saved_count: int,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SpacesSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Spaces & Boundaries", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        noun = "space" if saved_count == 1 else "spaces"
        self.count_label = QLabel(f"{saved_count} saved {noun}", self)
        self.count_label.setObjectName("lbl_spaces_saved_count")
        self.count_label.setProperty("role", "metric_value")
        layout.addWidget(self.count_label)

        self.subtitle_label = QLabel("Room perimeters, tables & obstacle cutouts", self)
        self.subtitle_label.setProperty("role", "muted")
        layout.addWidget(self.subtitle_label)

        layout.addStretch(1)

        self.launch_button = QPushButton("Open Spaces Designer", self)
        self.launch_button.setObjectName("btn_open_spaces_designer")
        self.launch_button.setProperty("role", "quick_launch")
        self.launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_button.clicked.connect(
            lambda: self._event_bus.active_module_changed.emit("spaces")
        )
        layout.addWidget(self.launch_button)


class SpacesModule(BaseModule):
    """Room footprint, table perimeter, pillar, and physical boundary designer module."""

    def __init__(self, metadata) -> None:
        super().__init__(metadata)
        self._dock: SpacePropertiesDock | None = None
        self._tool_mode_group: SFSegmentedButtonGroup | None = None
        self._action_open_spaces_folder: QAction | None = None
        self._sep_after_open: QAction | None = None
        self._sep_after_save: QAction | None = None

    @property
    def dock(self) -> SpacePropertiesDock | None:
        """Return the ``SpacePropertiesDock`` instance once initialized."""
        return self._dock

    @property
    def tool_mode_group(self) -> SFSegmentedButtonGroup | None:
        """Return the segmented toolbar button group for Select/Draw mode switching."""
        return self._tool_mode_group

    @property
    def area_status_widget(self) -> QWidget | None:
        """Return the real-time area status bar widget once initialized."""
        if isinstance(self._view, SpacesView) and shiboken6.isValid(self._view.area_status_widget):
            return self._view.area_status_widget
        return None

    @override
    def get_document_name(self) -> str | None:
        """Return active saved filename, ``Untitled.json`` when modified/non-empty, or ``None``."""
        if not isinstance(self._view, SpacesView):
            return None
        if self._view.current_file_path is not None:
            return self._view.current_file_path.name
        if self._view.is_dirty() or self._view.document.segments or self._view.document.handles:
            return "Untitled.json"
        return None

    @override
    def is_dirty(self) -> bool:
        """Return True when the active Spaces document has unsaved modifications."""
        if isinstance(self._view, SpacesView):
            return self._view.is_dirty()
        return False

    @override
    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return the real-time area status pill for mounting in ``AppStatusBar``."""
        widget = self.area_status_widget
        return [widget] if widget is not None else []

    @override
    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``SpacesEngine``."""
        return SpacesEngine()

    @override
    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``SpacesView`` and its ``SpacePropertiesDock``."""
        if not isinstance(engine, SpacesEngine):
            msg = f"Expected SpacesEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        self._dock = SpacePropertiesDock()
        return SpacesView(
            engine=engine,
            dock=self._dock,
            event_bus=self._event_bus,
        )

    @override
    def get_dock_widget(self) -> tuple[str, QDockWidget, Qt.DockWidgetArea] | None:
        """Return the Segment Properties ``QDockWidget`` for dynamic shell mounting."""
        if self._dock is None or not shiboken6.isValid(self._dock):
            return None
        return ("Segment Properties", self._dock, Qt.DockWidgetArea.RightDockWidgetArea)

    def _ensure_tool_mode_group(self, view: SpacesView) -> SFSegmentedButtonGroup:
        if self._tool_mode_group is not None and shiboken6.isValid(self._tool_mode_group):
            self._tool_mode_group.set_current_key(view.canvas.tool_mode)
            return self._tool_mode_group

        group = SFSegmentedButtonGroup()
        group.add_segment(
            TOOL_SELECT,
            "Select",
            icon_name="tool_select",
            tooltip="Select / Pan (Esc or Right-click)",
            checked=view.canvas.tool_mode == TOOL_SELECT,
        )
        group.add_segment(
            TOOL_DRAW,
            "Draw",
            icon_name="tool_draw",
            tooltip="Draw boundary segments (Pen)",
            checked=view.canvas.tool_mode == TOOL_DRAW,
        )
        group.selection_changed.connect(view.canvas.set_tool_mode)
        view.canvas.tool_mode_changed.connect(group.set_current_key)
        self._tool_mode_group = group
        return group

    @override
    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return Mode Group, Grid/Snap toggles, and View navigation toolbar controls."""
        if not isinstance(self._view, SpacesView):
            return []
        mode_group = self._ensure_tool_mode_group(self._view)
        return [
            mode_group,
            make_toolbar_separator(self._view),
            self._view.action_grid,
            self._view.action_snap,
            make_toolbar_separator(self._view),
            self._view.action_zoom_fit,
            self._view.action_center,
        ]

    def open_spaces_folder(self) -> None:
        """Reveal the default spaces document directory in the OS file manager."""
        spaces_dir = paths.get_spaces_dir()
        url = QUrl.fromLocalFile(str(spaces_dir.resolve()))
        event_bus = self._event_bus if self._event_bus is not None else get_event_bus()
        success = QDesktopServices.openUrl(url)
        if success:
            event_bus.toast_requested.emit(
                "Spaces",
                f"Opened spaces folder: {spaces_dir}",
                "info",
            )
        else:
            event_bus.toast_requested.emit(
                "File System Error",
                f"Failed to open folder: {spaces_dir}",
                "error",
            )

    def _ensure_file_menu_extras(self, view: SpacesView) -> tuple[QAction, QAction, QAction]:
        i18n = get_i18n()
        label = i18n.tr("menu.open_spaces_folder", default="Open Spaces Folder")
        tip = i18n.tr(
            "menu.open_spaces_folder_tip",
            default="Open the default spaces document directory in your system file manager",
        )
        if self._action_open_spaces_folder is None or not shiboken6.isValid(
            self._action_open_spaces_folder
        ):
            action = QAction(label, view)
            action.setStatusTip(tip)
            action.setToolTip(tip)
            action.setProperty("sf_icon_name", "file_open")
            action.triggered.connect(self.open_spaces_folder)
            self._action_open_spaces_folder = action
        else:
            self._action_open_spaces_folder.setText(label)
            self._action_open_spaces_folder.setStatusTip(tip)
            self._action_open_spaces_folder.setToolTip(tip)

        if self._sep_after_open is None or not shiboken6.isValid(self._sep_after_open):
            sep_open = QAction(view)
            sep_open.setSeparator(True)
            self._sep_after_open = sep_open

        if self._sep_after_save is None or not shiboken6.isValid(self._sep_after_save):
            sep_save = QAction(view)
            sep_save.setSeparator(True)
            self._sep_after_save = sep_save

        return self._action_open_spaces_folder, self._sep_after_open, self._sep_after_save

    @override
    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Contribute ``File`` and ``Edit`` menu actions to the host shell."""
        if not isinstance(self._view, SpacesView):
            return {}
        open_folder_action, sep_after_open, sep_after_save = self._ensure_file_menu_extras(
            self._view
        )
        return {
            "File": [
                self._view.action_new_space,
                self._view.action_open_space,
                self._view.action_open_recent,
                open_folder_action,
                sep_after_open,
                self._view.action_save_space,
                self._view.action_save_space_as,
                sep_after_save,
                self._view.action_export_pdf,
            ],
            "Edit": [
                self._view.action_undo,
                self._view.action_redo,
                self._view.action_delete,
            ],
        }

    def create_preferences_widget(self, parent: QWidget | None = None) -> QWidget | None:
        """Instantiate a fresh Spaces Preferences page for the vertical Preferences sidebar."""
        if not isinstance(self._engine, SpacesEngine):
            return None
        return SpacesPreferencesWidget(
            engine=self._engine,
            event_bus=self._event_bus,
            parent=parent,
        )

    @override
    def get_preference_widget(self) -> QWidget | None:
        """Return a fresh Spaces Preferences page for the vertical Preferences sidebar."""
        return self.create_preferences_widget()

    def get_preferences_widget(self, parent: QWidget | None = None) -> QWidget | None:
        """Alias for ``create_preferences_widget()`` matching PreferencesDialog lookup."""
        return self.create_preferences_widget(parent=parent)

    @override
    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card displaying saved spaces count and quick launch."""
        if not self.is_dashboard_widget_visible():
            return None
        saved_count = 0
        if isinstance(self._engine, SpacesEngine):
            saved_count = len(self._engine.list_saved_spaces())
        return SpacesSummaryCard(saved_count=saved_count, event_bus=self._event_bus)

    @override
    def get_default_config(self) -> dict[str, Any]:
        """Return default configuration values for the ``spaces`` namespace."""
        return dict(DEFAULT_SPACES_CONFIG)

    @override
    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register module i18n catalog and initialize engine and view."""
        i18n = get_i18n()
        if _I18N_DIR.is_dir():
            for lang_file in sorted(_I18N_DIR.glob("*.json")):
                if lang_file.is_file():
                    i18n.register_module_dictionary(
                        self.metadata.id,
                        lang_file.stem,
                        lang_file,
                    )
        super().initialize(event_bus=event_bus, db_manager=db_manager)

    @override
    def teardown(self) -> None:
        """Cleanly release toolbar widget group, dock, and base module resources."""
        if isinstance(self._view, SpacesView) and self._tool_mode_group is not None:
            try:
                self._tool_mode_group.selection_changed.disconnect(self._view.canvas.set_tool_mode)
                self._view.canvas.tool_mode_changed.disconnect(
                    self._tool_mode_group.set_current_key
                )
            except (RuntimeError, TypeError):
                pass
            if shiboken6.isValid(self._tool_mode_group) and self._tool_mode_group.parent() is None:
                self._tool_mode_group.deleteLater()
        self._tool_mode_group = None
        if (
            isinstance(self._view, SpacesView)
            and shiboken6.isValid(self._view.area_status_widget)
            and self._view.area_status_widget.parent() is None
        ):
            self._view.area_status_widget.deleteLater()
        if self._dock is not None and shiboken6.isValid(self._dock) and self._dock.parent() is None:
            self._dock.deleteLater()
        self._dock = None
        self._action_open_spaces_folder = None
        self._sep_after_open = None
        self._sep_after_save = None
        super().teardown()
