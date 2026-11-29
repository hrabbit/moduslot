"""Headless microkernel module entry point for Scalextric ARC PRO."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtWidgets import QWidget

from modules.scalextric_arc_pro.engine import DEFAULT_ARC_PRO_CONFIG, ArcProEngine
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.scalextric_arc_pro.status_bar_widget import ArcProStatusBarWidget
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from slotforge.services.db import DatabaseManager, get_db_manager
from slotforge.services.event_bus import EventBus, get_event_bus


class ScalextricArcProModule(BaseModule):
    """Headless BLE hardware bridge module for Scalextric ARC PRO powerbases."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)
        self.status_bar_widget: ArcProStatusBarWidget | None = None

    def create_engine(self) -> ArcProEngine:
        """Instantiate the decoupled ``ArcProEngine``."""
        return ArcProEngine(db_manager=self._db_manager)

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Headless module: returns ``None`` so no canvas or sidebar tab is created."""
        del engine
        return None

    def get_view(self) -> BaseView | None:
        """Return ``None`` (headless module; no primary workspace view)."""
        return None

    def get_default_config(self) -> dict[str, Any]:
        """Return default configuration values for ``scalextric_arc_pro``."""
        return dict(DEFAULT_ARC_PRO_CONFIG)

    def init(
        self,
        event_bus: EventBus | None = None,
        db_manager: DatabaseManager | None = None,
    ) -> None:
        """Lifecycle initialization hook delegating to ``initialize()``."""
        self.initialize(
            event_bus=event_bus if event_bus is not None else get_event_bus(),
            db_manager=db_manager if db_manager is not None else get_db_manager(),
        )

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Initialize the headless engine and global status bar telemetry widget."""
        super().initialize(event_bus=event_bus, db_manager=db_manager)
        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = ArcProStatusBarWidget(module=self, event_bus=event_bus)
        else:
            self.status_bar_widget._event_bus = event_bus
        if isinstance(self._engine, ArcProEngine):
            self._engine.summary_changed.connect(self.status_bar_widget.update_status)
            self.status_bar_widget.update_status(self._engine.get_status_summary())

    @property
    def service_state_changed(self) -> Any:
        """Return the engine's ``service_state_changed(bool)`` signal if initialized."""
        if isinstance(self._engine, ArcProEngine):
            return self._engine.service_state_changed
        return None

    def is_service_running(self) -> bool:
        """Return True if the BLE driver service/worker thread is active."""
        if isinstance(self._engine, ArcProEngine):
            return self._engine.is_ble_service_running()
        return False

    def start_service(self) -> None:
        """Start the background BLE worker thread and connect to configured powerbases."""
        if not isinstance(self._engine, ArcProEngine):
            self.init()
        if isinstance(self._engine, ArcProEngine):
            self._engine.start_ble_service(auto_connect=True)

    def stop_service(self) -> None:
        """Disconnect all active BLE connections and terminate the worker thread."""
        if isinstance(self._engine, ArcProEngine):
            self._engine.stop_ble_service()

    def toggle_service(self) -> bool:
        """Toggle running state and return new state (True = running, False = stopped)."""
        if self.is_service_running():
            self.stop_service()
            return False
        self.start_service()
        return True

    def create_preferences_widget(self, parent: QWidget | None = None) -> QWidget:
        """Instantiate a fresh ``ArcProPreferencesWidget`` for Preferences -> Module Settings."""
        if not isinstance(self._engine, ArcProEngine):
            self.init()
        assert isinstance(self._engine, ArcProEngine)
        return ArcProPreferencesWidget(
            engine=self._engine,
            event_bus=self._event_bus,
            parent=parent,
        )

    def get_preferences_widget(self, parent: QWidget | None = None) -> QWidget:
        """Return a fresh ``ArcProPreferencesWidget`` for Preferences -> Module Settings."""
        return self.create_preferences_widget(parent=parent)

    def get_preference_widget(self) -> QWidget | None:
        """Standard ``BaseModule`` hook returning a fresh ``ArcProPreferencesWidget``."""
        return self.create_preferences_widget()

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return the global status bar indicator widget for this hardware service."""
        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = ArcProStatusBarWidget(module=self, event_bus=self._event_bus)
            if isinstance(self._engine, ArcProEngine):
                self._engine.summary_changed.connect(self.status_bar_widget.update_status)
                self.status_bar_widget.update_status(self._engine.get_status_summary())
        return [self.status_bar_widget]

    def deactivate(self) -> None:
        """Immediately tear down background BLE services when the module is deactivated."""
        self.teardown()

    def teardown(self) -> None:
        """Gracefully shut down all background BLE services and release hardware resources."""
        if hasattr(self, "_service") and self._service is not None:
            stop_fn = getattr(self._service, "stop", None) or getattr(
                self._service, "stop_service", None
            )
            if callable(stop_fn):
                stop_fn()
        self.stop_service()
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget.set_offline()
            self.status_bar_widget.hide()
        super().teardown()


ArcProModule = ScalextricArcProModule
