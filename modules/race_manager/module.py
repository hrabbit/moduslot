"""Microkernel entry point for the Race Manager & Telemetry reference module."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from modules.race_manager.engine import RaceManagerEngine
from modules.race_manager.migrations import get_migrations
from modules.race_manager.view import RaceManagerView
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.button_bar import make_toolbar_separator


class RaceManagerSummaryCard(QWidget):
    """Dashboard summary card contributed by the Race Manager module."""

    def __init__(
        self,
        heat_state_label: str = "Pending",
        recorded_laps: int = 0,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("RaceManagerSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Race Manager", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        self.lap_counter_status_label = QLabel(
            f"Lap Counter: {heat_state_label}",
            self,
        )
        self.lap_counter_status_label.setObjectName("lbl_lap_counter_status")
        self.lap_counter_status_label.setProperty("role", "metric_value")
        layout.addWidget(self.lap_counter_status_label)

        lap_word = "lap" if recorded_laps == 1 else "laps"
        self.laps_summary_label = QLabel(f"Session Telemetry: {recorded_laps} {lap_word}", self)
        self.laps_summary_label.setObjectName("lbl_race_laps_summary")
        self.laps_summary_label.setProperty("role", "muted")
        layout.addWidget(self.laps_summary_label)

        layout.addStretch(1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)

        self.quick_race_button = QPushButton("Quick Race Launch", self)
        self.quick_race_button.setObjectName("btn_quick_race_launch")
        self.quick_race_button.setProperty("role", "quick_launch")
        self.quick_race_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_race_button.clicked.connect(self._on_open_race_manager)

        self.race_setup_button = QPushButton("Race Setup", self)
        self.race_setup_button.setObjectName("btn_race_setup")
        self.race_setup_button.setProperty("role", "secondary_action")
        self.race_setup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.race_setup_button.clicked.connect(self._on_open_race_manager)

        actions_row.addWidget(self.quick_race_button)
        actions_row.addWidget(self.race_setup_button)
        layout.addLayout(actions_row)

    def _on_open_race_manager(self) -> None:
        self._event_bus.active_module_changed.emit("race_manager")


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

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card with lap counter status and quick race launch controls."""
        heat_state_label = "Ready"
        recorded_laps = 0
        if isinstance(self._engine, RaceManagerEngine):
            heat_state_label = self._engine.heat_state.value.capitalize()
            recorded_laps = sum(
                status.current_lap for status in self._engine.lane_statuses.values()
            )
        return RaceManagerSummaryCard(
            heat_state_label=heat_state_label,
            recorded_laps=recorded_laps,
            event_bus=self._event_bus,
        )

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
