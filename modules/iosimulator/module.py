"""Headless ModuSlot utility module implementing the ESP32 MQTT IO Simulator."""

from __future__ import annotations

import shiboken6
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from modules.iosimulator.service import IoSimulatorEngine
from modules.iosimulator.simulator_window import IoSimulatorWindow
from modules.iosimulator.status_bar_widget import IoSimulatorStatusBarWidget
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class IoSimulatorModule(BaseModule):
    """Headless ESP32 MQTT track controller simulator with modeless pop-out window."""

    def __init__(
        self,
        metadata: ModuleMetadata,
        *,
        mqtt_service: MqttService | None = None,
    ) -> None:
        super().__init__(metadata)
        self._mqtt_service_override = mqtt_service
        self.status_bar_widget: IoSimulatorStatusBarWidget | None = None
        self.simulator_window: IoSimulatorWindow | None = None
        self._open_window_action: QAction | None = None

    def create_engine(self) -> IoSimulatorEngine:
        """Instantiate the decoupled ``IoSimulatorEngine``."""
        return IoSimulatorEngine(mqtt_service=self._mqtt_service_override)

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Headless module: returns ``None`` so no sidebar tab is mounted."""
        del engine
        return None

    def get_view(self) -> BaseView | None:
        """Return ``None`` (headless utility module)."""
        return None

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Initialize the simulator engine, bind reactive MQTT lifecycle, and create pill."""
        super().initialize(event_bus=event_bus, db_manager=db_manager)
        if isinstance(self._engine, IoSimulatorEngine):
            self._engine.bind_mqtt_lifecycle(event_bus)

        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = IoSimulatorStatusBarWidget(
                on_open_requested=self.open_simulator_window
            )
        if self.status_bar_widget.parent() is not None:
            self.status_bar_widget.show()

        if self._open_window_action is None or not shiboken6.isValid(self._open_window_action):
            self._open_window_action = QAction("Open IO Simulator...")
            self._open_window_action.triggered.connect(lambda: self.open_simulator_window())

    def open_simulator_window(self) -> IoSimulatorWindow | None:
        """Show and raise the modeless ``IoSimulatorWindow``."""
        if not isinstance(self._engine, IoSimulatorEngine):
            return None
        if self.simulator_window is None or not shiboken6.isValid(self.simulator_window):
            self.simulator_window = IoSimulatorWindow(engine=self._engine)
        self.simulator_window.show()
        self.simulator_window.raise_()
        self.simulator_window.activateWindow()
        return self.simulator_window

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return the clickable ``[ ESP32 Sim ]`` status bar pill."""
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            return [self.status_bar_widget]
        return []

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Expose ``Tools -> Open ESP32 IO Simulator...``."""
        if self._open_window_action is not None and shiboken6.isValid(self._open_window_action):
            return {"Tools": [self._open_window_action]}
        return {}

    def deactivate(self) -> None:
        """Close the pop-out window, hide the status bar pill, and clear discovery."""
        self.teardown()

    def teardown(self) -> None:
        """Cleanly close simulator UI, clear retained MQTT discovery, and stop engine."""
        if self.simulator_window is not None and shiboken6.isValid(self.simulator_window):
            self.simulator_window.stop_auto_lap()
            self.simulator_window.close()
            self.simulator_window.deleteLater()
        self.simulator_window = None
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget.hide()
        super().teardown()
