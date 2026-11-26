"""Microkernel entry point for the Track Designer reference module."""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from slotforge.modules.loader import ModuleManager, get_module_manager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.button_bar import make_toolbar_separator


class TrackDesignerModule(BaseModule):
    """Reference SlotForge module demonstrating Engine/View decoupling."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)
        self._parts_engine: BaseEngine | None = None
        self._dock_toggle_action: QAction | None = None

    @property
    def parts_engine(self) -> BaseEngine | None:
        """Return the resolved ``parts_manager`` engine wired during initialization."""
        return self._parts_engine

    def _resolve_parts_engine(self) -> BaseEngine | None:
        """Query the active ``ModuleManager`` for the ``parts_manager`` dependency engine."""
        manager = (
            self._module_manager
            if isinstance(self._module_manager, ModuleManager)
            else get_module_manager()
        )
        parts_module = manager.get_module("parts_manager")
        if parts_module is None:
            return None
        return parts_module.get_engine()

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Resolve ``parts_manager`` before initializing engine and view."""
        self._parts_engine = self._resolve_parts_engine()
        super().initialize(event_bus=event_bus, db_manager=db_manager)

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``TrackDesignerEngine`` wired to ``parts_manager``."""
        return TrackDesignerEngine(parts_engine=self._parts_engine)

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate the 2D ``TrackDesignerView`` wired to ``engine``."""
        if not isinstance(engine, TrackDesignerEngine):
            msg = f"Expected TrackDesignerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return TrackDesignerView(engine=engine)

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the Track Properties panel for the shell side dock."""
        if isinstance(self._view, TrackDesignerView):
            return ("Track Properties", self._view.properties_panel)
        return ("", None)

    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Register the Track Properties dock toggle action under the ``View`` menu."""
        if not isinstance(self._view, TrackDesignerView):
            return {}
        if self._dock_toggle_action is None:
            self._dock_toggle_action = QAction("Track Properties", self._view)
            self._dock_toggle_action.setCheckable(True)
            self._dock_toggle_action.setProperty("slotforge_dock_toggle", True)
        return {"View": [self._dock_toggle_action]}

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return drafting, zoom, and clear actions for the top button bar."""
        if not isinstance(self._view, TrackDesignerView):
            return []
        return [
            self._view.select_tool_action,
            self._view.draw_track_action,
            self._view.snap_pieces_action,
            make_toolbar_separator(self._view),
            self._view.zoom_in_action,
            self._view.zoom_out_action,
            self._view.fit_view_action,
            make_toolbar_separator(self._view),
            self._view.clear_action,
        ]
