"""Headless microkernel module entry point for Scalextric ARC PRO."""

from __future__ import annotations

import contextlib
from typing import Any

import shiboken6
from PySide6.QtWidgets import QWidget

from modules.scalextric_arc_pro.engine import DEFAULT_ARC_PRO_CONFIG, ArcProEngine
from modules.scalextric_arc_pro.io_bridge import (
    ARC_PRO_COMMAND_PREFIX,
    ARC_PRO_COMMAND_WILDCARD,
    ARC_PRO_MODULE_ID,
    build_arc_pro_manifest,
    parse_track_power_command,
)
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.scalextric_arc_pro.status_bar_widget import ArcProStatusBarWidget
from moduslot.core.io_discovery import IoDiscoveryRegistry
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager, get_db_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

_logger = get_logger("modules.scalextric_arc_pro")


class ScalextricArcProModule(BaseModule):
    """Headless BLE hardware bridge module for Scalextric ARC PRO powerbases."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)
        self.status_bar_widget: ArcProStatusBarWidget | None = None
        self._enabled: bool = False
        self._mqtt_connected_signal_bound: bool = False
        self._mqtt_command_signal_bound: bool = False
        self._devices_changed_bound: bool = False
        self._published_io_device_ids: set[str] = set()
        self._mqtt_service_override: MqttService | None = None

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
        """Initialize the headless engine, MQTT lifecycle hook, and status bar widget."""
        super().initialize(event_bus=event_bus, db_manager=db_manager)
        self._enabled = True
        if not self._mqtt_connected_signal_bound:
            event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
            self._mqtt_connected_signal_bound = True
        if self.status_bar_widget is None or not shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget = ArcProStatusBarWidget(module=self, event_bus=event_bus)
        else:
            self.status_bar_widget._event_bus = event_bus
        if isinstance(self._engine, ArcProEngine):
            self._engine.summary_changed.connect(self.status_bar_widget.update_status)
            self.status_bar_widget.update_status(self._engine.get_status_summary())
            if not self._devices_changed_bound:
                self._engine.devices_changed.connect(self.sync_io_discovery_manifests)
                self._devices_changed_bound = True
            mqtt_service = self._get_mqtt_service()
            if not self._mqtt_command_signal_bound and hasattr(mqtt_service, "message_received"):
                mqtt_service.message_received.connect(self._on_io_command_message)
                self._mqtt_command_signal_bound = True
            if self._is_mqtt_connected():
                self._subscribe_io_commands()
                self.sync_io_discovery_manifests()
            if (
                self._is_mqtt_connected()
                and self._should_autostart()
                and not self.is_service_running()
            ):
                self.start_service()

    def _get_mqtt_service(self) -> MqttService:
        """Return the active ``MqttService`` used for lifecycle readiness checks."""
        if self._mqtt_service_override is not None:
            return self._mqtt_service_override
        if isinstance(self._engine, ArcProEngine):
            return self._engine.mqtt_service
        return get_mqtt_service()

    def _is_mqtt_connected(self) -> bool:
        """Return True when the bound ``MqttService`` is currently connected."""
        return bool(getattr(self._get_mqtt_service(), "is_connected", False))

    def _should_autostart(self) -> bool:
        """Return True if autostart is enabled and a Bluetooth adapter is available."""
        if not isinstance(self._engine, ArcProEngine):
            return False
        if not self._engine.is_autostart_enabled():
            return False
        available, _err = self._engine.adapter_checker.check_adapter()
        return available

    def _on_mqtt_status_changed(self, state: str) -> None:
        """React to runtime MQTT service transitions."""
        if not self._enabled:
            return
        if state == "connected":
            self._subscribe_io_commands()
            self.sync_io_discovery_manifests()
            if self._should_autostart() and not self.is_service_running():
                self.start_service()
        elif state in ("disconnected", "error") and self.is_service_running():
            self.stop_service()

    def _subscribe_io_commands(self) -> None:
        """Subscribe to inbound MQTT I/O commands for ``scalextric_arc_pro``."""
        mqtt_service = self._get_mqtt_service()
        if not self._is_mqtt_connected():
            return
        subscribe_fn = getattr(mqtt_service, "subscribe", None)
        if callable(subscribe_fn):
            subscribe_fn(ARC_PRO_COMMAND_WILDCARD)

    def sync_io_discovery_manifests(self) -> None:
        """Publish retained manifests for configured ARC PRO devices and clear removed ones."""
        if not self._enabled or not self._is_mqtt_connected():
            return
        if not isinstance(self._engine, ArcProEngine):
            return
        mqtt_service = self._get_mqtt_service()
        devices = self._engine.repository.get_enabled_devices()
        current_ids: set[str] = set()
        for device in devices:
            dev_id = str(device["id"]).strip()
            if not dev_id:
                continue
            current_ids.add(dev_id)
            manifest = build_arc_pro_manifest(device, online=True)
            if IoDiscoveryRegistry.publish_device_manifest(mqtt_service, manifest):
                self._published_io_device_ids.add(dev_id)

        removed_ids = self._published_io_device_ids - current_ids
        for stale_id in list(removed_ids):
            IoDiscoveryRegistry.clear_device_manifest(mqtt_service, ARC_PRO_MODULE_ID, stale_id)
            self._published_io_device_ids.discard(stale_id)

    def clear_io_discovery_manifests(self) -> None:
        """Clear all retained discovery manifests previously published by this module."""
        if not self._published_io_device_ids:
            return
        if self._is_mqtt_connected():
            mqtt_service = self._get_mqtt_service()
            for dev_id in list(self._published_io_device_ids):
                IoDiscoveryRegistry.clear_device_manifest(mqtt_service, ARC_PRO_MODULE_ID, dev_id)
        self._published_io_device_ids.clear()

    def _on_io_command_message(self, message: MqttMessage) -> None:
        """Handle inbound ``moduslot/io/command/scalextric_arc_pro/<device_id>/track_power``."""
        if not self._enabled or not isinstance(self._engine, ArcProEngine):
            return
        topic = message.topic.strip()
        if not topic.startswith(ARC_PRO_COMMAND_PREFIX):
            return
        parts = topic[len(ARC_PRO_COMMAND_PREFIX) :].split("/")
        if len(parts) != 2:
            return
        device_id, endpoint_id = parts
        if endpoint_id != "track_power":
            return
        enabled = parse_track_power_command(message.payload)
        if enabled is None:
            return
        try:
            self._engine.set_track_power(device_id, enabled)
        except Exception as exc:
            _logger.info(
                "Could not apply track_power=%s to ARC PRO %r: %s",
                enabled,
                device_id,
                exc,
            )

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

    def start_service(self, *, manual: bool = False) -> None:
        """Start the background BLE worker thread when MQTT is connected."""
        if not isinstance(self._engine, ArcProEngine):
            self.init()
        if not self._is_mqtt_connected():
            _logger.info("Cannot start ARC PRO: Message service is offline.")
            if manual and self._event_bus is not None:
                self._event_bus.toast_requested.emit(
                    "Scalextric ARC PRO",
                    "Cannot start ARC PRO: Message service is offline.",
                    "warning",
                )
            return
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
        self.start_service(manual=True)
        return self.is_service_running()

    def create_preferences_widget(self, parent: QWidget | None = None) -> QWidget:
        """Instantiate a fresh ``ArcProPreferencesWidget`` for Preferences -> Module Settings."""
        if not isinstance(self._engine, ArcProEngine):
            self.init()
        assert isinstance(self._engine, ArcProEngine)
        return ArcProPreferencesWidget(
            engine=self._engine,
            module=self,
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
        """Gracefully shut down all background BLE services and unsubscribe from MQTT."""
        self.clear_io_discovery_manifests()
        self._enabled = False
        if self._mqtt_connected_signal_bound and self._event_bus is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._event_bus.mqtt_status_changed.disconnect(self._on_mqtt_status_changed)
            self._mqtt_connected_signal_bound = False
        if self._mqtt_command_signal_bound:
            mqtt_service = self._get_mqtt_service()
            if hasattr(mqtt_service, "message_received"):
                with contextlib.suppress(RuntimeError, TypeError):
                    mqtt_service.message_received.disconnect(self._on_io_command_message)
            self._mqtt_command_signal_bound = False
        if self._devices_changed_bound and isinstance(self._engine, ArcProEngine):
            with contextlib.suppress(RuntimeError, TypeError):
                self._engine.devices_changed.disconnect(self.sync_io_discovery_manifests)
            self._devices_changed_bound = False
        if hasattr(self, "_service") and self._service is not None:
            stop_fn = getattr(self._service, "stop", None) or getattr(
                self._service, "stop_service", None
            )
            if callable(stop_fn):
                stop_fn()
        if self.is_service_running():
            self.stop_service()
        if self.status_bar_widget is not None and shiboken6.isValid(self.status_bar_widget):
            self.status_bar_widget.set_offline()
            self.status_bar_widget.hide()
        super().teardown()


ArcProModule = ScalextricArcProModule
