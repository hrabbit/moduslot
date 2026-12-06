"""Headless ModuSlot module entrypoint for ESP32 Relay."""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QWidget

from modules.esp32_relay.preferences_widget import Esp32RelayPreferencesWidget
from modules.esp32_relay.service import Esp32RelayEngine
from modules.esp32_relay.status_bar_widget import Esp32RelayStatusBarWidget
from moduslot.core.config import ConfigManager
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class Esp32RelayModule(BaseModule):
    """Headless ESP32 Relay controller bridge module."""

    def __init__(
        self,
        metadata: ModuleMetadata,
        *,
        mqtt_service: MqttService | None = None,
    ) -> None:
        super().__init__(metadata)
        self._mqtt_service_override = mqtt_service
        self._db_manager_ref: DatabaseManager | None = None
        self.status_bar_widget: Esp32RelayStatusBarWidget | None = None

    def create_engine(self) -> Esp32RelayEngine:
        """Instantiate the decoupled ``Esp32RelayEngine``."""
        return Esp32RelayEngine(
            db_manager=self._db_manager_ref,
            mqtt_service=self._mqtt_service_override,
        )

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Headless module: returns ``None`` so no sidebar tab is mounted."""
        del engine
        return None

    def get_view(self) -> BaseView | None:
        """Return ``None`` (headless hardware bridge module)."""
        return None

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Initialize the ESP32 Relay engine, status bar pill, and reactive MQTT hooks."""
        self._db_manager_ref = db_manager
        super().initialize(event_bus=event_bus, db_manager=db_manager)

        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = Esp32RelayStatusBarWidget(
                module=self,
                event_bus=event_bus,
            )

        if isinstance(self._engine, Esp32RelayEngine):
            self._engine.status_changed.connect(self.status_bar_widget.update_status)
            self._engine.bind_mqtt_lifecycle(event_bus)

        if self.status_bar_widget.parent() is not None:
            self.status_bar_widget.show()

    def toggle_service(self) -> bool:
        """Start or stop the ESP32 Relay service, emitting a toast if Message service is offline."""
        if not isinstance(self._engine, Esp32RelayEngine):
            return False
        if not self._engine.is_service_running and not self._engine.is_mqtt_connected:
            if self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "ESP32 Relay",
                    "Cannot start ESP32 Relay: Message service is offline.",
                    "warning",
                )
            return False
        return self._engine.toggle_service()

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return the unified ``ESP32 Relay`` status bar button."""
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            return [self.status_bar_widget]
        return []

    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget | None:
        """Return the ``Esp32RelayPreferencesWidget`` for ``Preferences -> ESP32 Relay``."""
        del config_manager
        engine = self._engine if isinstance(self._engine, Esp32RelayEngine) else None
        return Esp32RelayPreferencesWidget(engine=engine, parent=parent)

    def deactivate(self) -> None:
        """Hide the status bar button and stop the ESP32 Relay bridge."""
        self.teardown()

    def teardown(self) -> None:
        """Cleanly clear retained manifests, hide status pill, and stop engine."""
        if isinstance(self._engine, Esp32RelayEngine):
            self._engine.shutdown()
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget.hide()
        super().teardown()
