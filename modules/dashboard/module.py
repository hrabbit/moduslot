"""Microkernel entry point for the default Dashboard module."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class DashboardModule(BaseModule):
    """Core default Dashboard module providing system overview and quick launch."""

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``DashboardEngine``."""
        return DashboardEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate the modular ``DashboardView`` wired to ``engine``."""
        if not isinstance(engine, DashboardEngine):
            msg = f"Expected DashboardEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        manager = self._module_manager if isinstance(self._module_manager, ModuleManager) else None
        return DashboardView(
            engine=engine,
            event_bus=self._event_bus,
            module_manager=manager,
        )

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Hide the shell side dock when Dashboard is active."""
        return ("", None)

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return ordered toolbar actions with separator between refresh and docs."""
        if not isinstance(self._view, DashboardView):
            return []
        return [
            self._view.refresh_action,
            make_toolbar_separator(self._view),
            self._view.docs_action,
            self._view.diagnostics_action,
        ]

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register dashboard i18n dictionaries, wire engine and view, and seed summary."""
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
        if isinstance(self._engine, DashboardEngine):
            self._engine.refresh_summary()
