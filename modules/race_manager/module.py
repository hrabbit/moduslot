"""Microkernel entry point for the Race Manager & Telemetry reference module."""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from modules.race_manager.engine import RaceManagerEngine
from modules.race_manager.migrations import get_migrations
from modules.race_manager.view import RaceManagerView
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.button_bar import make_toolbar_separator


class RaceManagerModule(BaseModule):
    """Reference SlotForge module demonstrating MQTT telemetry and SQLite persistence."""

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``RaceManagerEngine``."""
        return RaceManagerEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate the multi-lane ``RaceManagerView`` wired to ``engine``."""
        if not isinstance(engine, RaceManagerEngine):
            msg = f"Expected RaceManagerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return RaceManagerView(engine=engine)

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Hide the shell side dock when Race Manager is active."""
        return ("", None)

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return race execution controls and sensor calibration actions for the button bar."""
        if not isinstance(self._view, RaceManagerView):
            return []
        return [
            self._view.start_action,
            self._view.pause_action,
            self._view.stop_action,
            make_toolbar_separator(self._view),
            self._view.reset_action,
            self._view.calibrate_sensors_action,
        ]

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Run isolated SQLite schema migrations before wiring engine and view."""
        db_manager.run_migrations(self.metadata.id, get_migrations())
        super().initialize(event_bus=event_bus, db_manager=db_manager)
