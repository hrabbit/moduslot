"""Microkernel entry point for the Track Designer module."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import DEFAULT_GRID_SPACING_MM, TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class TrackDesignerSummaryCard(QWidget):
    """Dashboard summary card contributed by the Track Designer module."""

    def __init__(
        self,
        piece_count: int,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackDesignerSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Track Designer", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        noun = "piece" if piece_count == 1 else "pieces"
        self.count_label = QLabel(f"{piece_count} placed {noun}", self)
        self.count_label.setObjectName("lbl_track_designer_piece_count")
        self.count_label.setProperty("role", "metric_value")
        layout.addWidget(self.count_label)

        self.subtitle_label = QLabel("2D CAD slot car circuit layout planner", self)
        self.subtitle_label.setProperty("role", "muted")
        layout.addWidget(self.subtitle_label)

        layout.addStretch(1)

        self.launch_button = QPushButton("Open Track Designer", self)
        self.launch_button.setObjectName("btn_open_track_designer")
        self.launch_button.setProperty("role", "quick_launch")
        self.launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_button.clicked.connect(
            lambda: self._event_bus.active_module_changed.emit("track_designer")
        )
        layout.addWidget(self.launch_button)


class TrackDesignerModule(BaseModule):
    """Interactive 2D CAD slot car circuit layout planner module."""

    def __init__(self, metadata) -> None:
        super().__init__(metadata)

    @property
    def properties_widget(self) -> TrackPropertiesDock | None:
        """Return the ``TrackPropertiesDock`` panel once initialized."""
        if isinstance(self._view, TrackDesignerView) and shiboken6.isValid(
            self._view.properties_widget
        ):
            return self._view.properties_widget
        return None

    @override
    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``TrackDesignerEngine``."""
        return TrackDesignerEngine()

    @override
    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``TrackDesignerView`` bound to ``engine``."""
        if not isinstance(engine, TrackDesignerEngine):
            msg = f"Expected TrackDesignerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return TrackDesignerView(engine=engine, event_bus=self._event_bus)

    def _resolve_parts_engine(self) -> Any:
        """Dynamically look up the ``parts_manager`` engine via ``ModuleManager``."""
        if self._module_manager is None:
            return None
        getter = getattr(self._module_manager, "get_module", None)
        if not callable(getter):
            return None
        parts_mod = getter("parts_manager")
        if parts_mod is None or not hasattr(parts_mod, "get_engine"):
            return None
        return parts_mod.get_engine()

    @override
    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register i18n strings, initialize engine/view, and bind ``parts_manager``."""
        i18n = get_i18n()
        if _I18N_DIR.is_dir():
            for lang_file in sorted(_I18N_DIR.glob("*.json")):
                if lang_file.is_file():
                    i18n.register_module_dictionary(
                        self.metadata.id,
                        lang_file.stem,
                        lang_file,
                    )

        super().initialize(event_bus, db_manager)

        parts_engine = self._resolve_parts_engine()
        if parts_engine is not None and isinstance(self._engine, TrackDesignerEngine):
            self._engine.set_parts_engine(parts_engine)
            if isinstance(self._view, TrackDesignerView):
                if hasattr(parts_engine, "catalog_reindexed"):
                    parts_engine.catalog_reindexed.connect(
                        self._view.palette_widget.refresh_catalog
                    )
                self._view.palette_widget.refresh_catalog()

    @override
    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the ``TrackPropertiesDock`` for the shell's right-hand Properties dock."""
        panel = self.properties_widget
        if panel is None:
            return ("", None)
        return ("Track Properties", panel)

    def get_ribbon_groups(self) -> list[dict[str, object]]:
        """Return structured View and Edit ribbon action groups."""
        if not isinstance(self._view, TrackDesignerView):
            return []
        return [
            {
                "title": "Tools",
                "actions": [
                    self._view.action_select_tool,
                    self._view.action_measure_tool,
                ],
            },
            {
                "title": "View",
                "actions": [
                    self._view.action_grid,
                    self._view.action_snap,
                    self._view.action_center,
                    self._view.action_zoom_fit,
                ],
            },
            {
                "title": "Edit",
                "actions": [
                    self._view.action_flip,
                    self._view.action_toggle_head,
                    self._view.action_delete,
                ],
            },
        ]

    @override
    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return ordered toolbar actions with Spaces-parity icons and Space selector."""
        if not isinstance(self._view, TrackDesignerView):
            return []
        selector = self._view.ensure_space_selector()
        selector.refresh_spaces()
        return [
            self._view.action_select_tool,
            self._view.action_measure_tool,
            make_toolbar_separator(self._view),
            self._view.action_grid,
            self._view.action_snap,
            make_toolbar_separator(self._view),
            self._view.action_zoom_fit,
            self._view.action_center,
            make_toolbar_separator(self._view),
            self._view.action_flip,
            self._view.action_toggle_head,
            self._view.action_delete,
            make_toolbar_separator(self._view),
            selector,
        ]

    @override
    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Return File, Edit, and View menu actions contributed when Track Designer is active."""
        if not isinstance(self._view, TrackDesignerView):
            return {}
        return {
            "File": [
                self._view.action_new_track,
                self._view.action_open_track,
                self._view.action_save_track,
            ],
            "Edit": [
                self._view.action_undo,
                self._view.action_redo,
                self._view.action_copy,
                self._view.action_paste,
                self._view.action_flip,
                self._view.action_delete,
            ],
            "View": [
                self._view.action_grid,
                self._view.action_snap,
                self._view.action_zoom_fit,
                self._view.action_toggle_palette,
                self._view.action_toggle_properties,
            ],
        }

    @override
    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Delegate to ``get_menu_items()`` for shell menu injection."""
        return self.get_menu_items()

    @override
    def get_document_name(self) -> str | None:
        """Return the active track document filename for the shell window title."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.get_document_name()
        return None

    @override
    def is_dirty(self) -> bool:
        """Return True when the active track circuit has unsaved changes."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.is_dirty()
        return False

    def prompt_save_dialog(self) -> bool:
        """Prompt user to save/discard/cancel unsaved track changes."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.prompt_save_dialog()
        return True

    @override
    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card showing active piece count and quick launch."""
        count = len(self._engine.graph) if isinstance(self._engine, TrackDesignerEngine) else 0
        return TrackDesignerSummaryCard(piece_count=count, event_bus=self._event_bus)

    @override
    def get_default_config(self) -> dict[str, Any]:
        """Return default configuration values for ``track_designer``."""
        return {
            "grid_spacing_mm": DEFAULT_GRID_SPACING_MM,
            "snap_enabled": True,
        }
