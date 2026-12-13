"""Headless ModuSlot module entrypoint for Carrera Digital."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtWidgets import QWidget

from modules.carrera_digital.preferences_widget import CarreraPreferencesWidget
from modules.carrera_digital.service import CarreraDigitalEngine
from modules.carrera_digital.status_bar_widget import CarreraStatusBarWidget
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class CarreraDigitalModule(BaseModule):
    """Headless Carrera DIGITAL 124/132 Control Unit bridge module."""

    def __init__(
        self,
        metadata: ModuleMetadata,
        *,
        mqtt_service: MqttService | None = None,
        config_manager: ConfigManager | None = None,
        control_unit_factory: Callable[[str], Any] | None = None,
    ) -> None:
        super().__init__(metadata)
        self._mqtt_service_override = mqtt_service
        self._config_manager_override = config_manager
        self._cu_factory_override = control_unit_factory
        self._db_manager_ref: DatabaseManager | None = None
        self.status_bar_widget: CarreraStatusBarWidget | None = None

    def create_engine(self) -> CarreraDigitalEngine:
        """Instantiate the decoupled ``CarreraDigitalEngine``."""
        return CarreraDigitalEngine(
            db_manager=self._db_manager_ref,
            mqtt_service=self._mqtt_service_override,
            config_manager=self._config_manager_override,
            control_unit_factory=self._cu_factory_override,
        )

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Headless module: returns ``None`` so no sidebar tab is mounted."""
        del engine
        return None

    def get_view(self) -> BaseView | None:
        """Return ``None`` (headless hardware bridge module)."""
        return None

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Initialize the Carrera Digital engine, status bar pill, and reactive MQTT hooks."""
        self._db_manager_ref = db_manager
        super().initialize(event_bus=event_bus, db_manager=db_manager)

        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = CarreraStatusBarWidget(
                module=self,
                event_bus=event_bus,
            )

        if isinstance(self._engine, CarreraDigitalEngine):
            self._engine.status_changed.connect(self.status_bar_widget.update_status)
            self._engine.bind_mqtt_lifecycle(event_bus)

        if self.status_bar_widget.parent() is not None:
            self.status_bar_widget.show()

    def is_service_running(self) -> bool:
        """Return True if the CU polling service is currently active."""
        return isinstance(self._engine, CarreraDigitalEngine) and self._engine.is_service_running

    def start_service(self) -> bool:
        """Start the Carrera Digital CU service."""
        if not isinstance(self._engine, CarreraDigitalEngine):
            return False
        return self._engine.start_service()

    def stop_service(self) -> None:
        """Stop the Carrera Digital CU service."""
        if isinstance(self._engine, CarreraDigitalEngine):
            self._engine.stop_service()

    def toggle_service(self) -> bool:
        """Start or stop the CU service, emitting a warning toast if MQTT is offline."""
        if not isinstance(self._engine, CarreraDigitalEngine):
            return False
        if not self._engine.is_service_running and not self._engine.is_mqtt_connected:
            if self._event_bus is not None:
                i18n = get_i18n()
                self._event_bus.toast_requested.emit(
                    i18n.t("carrera_digital.title", default="Carrera Digital"),
                    i18n.t(
                        "carrera_digital.toast.mqtt_offline",
                        default=(
                            "Cannot start Carrera Digital CU Service: Message service is offline."
                        ),
                    ),
                    "warning",
                )
            return False
        return self._engine.toggle_service()

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return the unified ``Carrera Digital`` status bar pill."""
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            return [self.status_bar_widget]
        return []

    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget | None:
        """Return a fresh ``CarreraPreferencesWidget`` for ``Preferences -> Carrera Digital``."""
        del config_manager
        engine = self._engine if isinstance(self._engine, CarreraDigitalEngine) else None
        return CarreraPreferencesWidget(engine=engine, parent=parent)

    def deactivate(self) -> None:
        """Hide the status bar button and stop the Carrera Digital bridge."""
        self.teardown()

    def teardown(self) -> None:
        """Clear retained manifests, hide status pill, and stop engine."""
        if isinstance(self._engine, CarreraDigitalEngine):
            self._engine.shutdown()
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget.hide()
        super().teardown()
