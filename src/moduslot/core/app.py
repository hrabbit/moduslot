"""Global QApplication lifecycle wrapper, crash handler, and safe shutdown hooks."""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from types import TracebackType
from typing import Any

from PySide6.QtWidgets import QApplication

from moduslot import MODUSLOT_VERSION, __version__
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.help import HelpRegistry, get_help_registry
from moduslot.core.io_discovery import IoDiscoveryRegistry, get_io_registry
from moduslot.core.logger import ROOT_LOGGER_NAME, get_logger
from moduslot.core.theme import (
    DEFAULT_COLOR_MODE,
    DEFAULT_STYLE,
    ThemeManager,
    get_theme_manager,
)
from moduslot.modules.loader import ModuleManager, get_module_manager
from moduslot.services.db import DatabaseManager, get_db_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttService, get_mqtt_service

_logger = get_logger("core.app")

APP_NAME = "ModuSlot"
APP_VERSION = MODUSLOT_VERSION
ORG_NAME = "ModuSlot"


def configure_application_metadata(app: QApplication) -> None:
    """Apply canonical ModuSlot application metadata to a ``QApplication`` instance."""
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(ORG_NAME)


def apply_configured_theme(
    app: QApplication,
    *,
    config_manager: ConfigManager | None = None,
    theme_manager: ThemeManager | None = None,
    theme_override: str | None = None,
) -> bool:
    """Apply persisted ``appearance.style`` / ``appearance.color_mode`` (or CLI override)."""
    cfg = config_manager if config_manager is not None else get_config_manager()
    tm = theme_manager if theme_manager is not None else get_theme_manager()

    if theme_override:
        if tm.apply_theme(theme_override, app=app):
            return True
        return tm.apply_theme(DEFAULT_STYLE, DEFAULT_COLOR_MODE, app=app)

    style = str(cfg.get("appearance", "style", DEFAULT_STYLE))
    color_mode = str(cfg.get("appearance", "color_mode", DEFAULT_COLOR_MODE))
    if tm.apply_theme(style, color_mode, app=app):
        return True
    return tm.apply_theme(DEFAULT_STYLE, DEFAULT_COLOR_MODE, app=app)


def flush_log_handlers() -> None:
    """Flush all active handlers attached to the ModuSlot root logger."""
    root_logger = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(root_logger.handlers):
        handler.flush()


def perform_safe_shutdown(
    *,
    module_manager: ModuleManager | None = None,
    mqtt_service: MqttService | None = None,
    db_manager: DatabaseManager | None = None,
) -> None:
    """Execute orderly runtime teardown of engines, MQTT, SQLite WAL files, and logs."""
    active_modules = module_manager if module_manager is not None else get_module_manager()
    active_mqtt = mqtt_service if mqtt_service is not None else get_mqtt_service()
    active_db = db_manager if db_manager is not None else get_db_manager()

    _logger.info("Starting ModuSlot safe shutdown sequence.")
    try:
        try:
            active_modules.teardown_all()
        except Exception:
            _logger.exception("Error tearing down modules during safe shutdown.")
        try:
            active_mqtt.stop()
        except Exception:
            _logger.exception("Error stopping MQTT service during safe shutdown.")
        try:
            active_db.close_all()
        except Exception:
            _logger.exception("Error closing SQLite databases during safe shutdown.")
    finally:
        flush_log_handlers()


class ModuSlotApplication(QApplication):
    """QApplication subclass managing lifecycle hooks, crash containment, and teardown."""

    def __init__(
        self,
        argv: Sequence[str] | None = None,
        *,
        event_bus: EventBus | None = None,
        module_manager: ModuleManager | None = None,
        mqtt_service: MqttService | None = None,
        db_manager: DatabaseManager | None = None,
        help_registry: HelpRegistry | None = None,
        io_registry: IoDiscoveryRegistry | None = None,
    ) -> None:
        super().__init__(list(argv) if argv is not None else sys.argv)
        self._event_bus: EventBus | None = event_bus
        self._module_manager: ModuleManager | None = module_manager
        self._mqtt_service: MqttService | None = mqtt_service
        self._db_manager: DatabaseManager | None = db_manager
        self._help_registry: HelpRegistry | None = help_registry
        self._io_registry: IoDiscoveryRegistry | None = io_registry
        self._gui_initialized = event_bus is not None
        self._shutting_down = False
        self._shutdown_complete = False
        self._previous_excepthook: Any = sys.excepthook

        configure_application_metadata(self)
        self.install_exception_hook()
        self.aboutToQuit.connect(self.safe_shutdown)

    @property
    def help_registry(self) -> HelpRegistry:
        """Return the active ``HelpRegistry`` instance."""
        if self._help_registry is None:
            self._help_registry = get_help_registry()
        return self._help_registry

    @property
    def io_registry(self) -> IoDiscoveryRegistry:
        """Return the active ``IoDiscoveryRegistry`` instance."""
        if self._io_registry is None:
            self._io_registry = get_io_registry()
        return self._io_registry

    @property
    def shutdown_complete(self) -> bool:
        """Return True once ``safe_shutdown()`` has executed."""
        return self._shutdown_complete

    def reset_shutdown_state(self) -> None:
        """Reset shutdown guards when reusing a ``ModuSlotApplication`` instance in tests."""
        self._shutting_down = False
        self._shutdown_complete = False

    def bind_services(
        self,
        *,
        event_bus: EventBus | None = None,
        module_manager: ModuleManager | None = None,
        mqtt_service: MqttService | None = None,
        db_manager: DatabaseManager | None = None,
        help_registry: HelpRegistry | None = None,
        io_registry: IoDiscoveryRegistry | None = None,
    ) -> None:
        """Attach initialized core services for crash notifications and ordered teardown."""
        if event_bus is not None:
            self._event_bus = event_bus
            self._gui_initialized = True
        if module_manager is not None:
            self._module_manager = module_manager
        if mqtt_service is not None:
            self._mqtt_service = mqtt_service
        if db_manager is not None:
            self._db_manager = db_manager
        if help_registry is not None:
            self._help_registry = help_registry
        if io_registry is not None:
            self._io_registry = io_registry

    def install_exception_hook(self) -> None:
        """Install the global uncaught exception handler on ``sys.excepthook``."""
        if sys.excepthook != self.handle_exception:
            self._previous_excepthook = sys.excepthook
            sys.excepthook = self.handle_exception

    def restore_exception_hook(self) -> None:
        """Restore the ``sys.excepthook`` that was active prior to installation."""
        if sys.excepthook == self.handle_exception:
            sys.excepthook = self._previous_excepthook

    def handle_exception(
        self,
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        """Log uncaught exceptions and surface an error toast when the GUI is active."""
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return

        _logger.error(
            "Uncaught exception in ModuSlot runtime: %s",
            exc_value,
            exc_info=(exc_type, exc_value, exc_tb),
        )
        flush_log_handlers()

        if self._gui_initialized:
            bus = self._event_bus if self._event_bus is not None else get_event_bus()
            message = str(exc_value).strip() or exc_type.__name__
            bus.toast_requested.emit("Unhandled Error", message, "error")

    def safe_shutdown(self) -> None:
        """Coordinate idempotent teardown of modules, MQTT, SQLite WAL files, and logs."""
        if self._shutting_down or self._shutdown_complete:
            return
        self._shutting_down = True
        try:
            perform_safe_shutdown(
                module_manager=self._module_manager,
                mqtt_service=self._mqtt_service,
                db_manager=self._db_manager,
            )
            self._shutdown_complete = True
        finally:
            self.restore_exception_hook()

    def shutdown(self) -> None:
        """Idempotent alias for ``safe_shutdown()``."""
        self.safe_shutdown()


__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "ORG_NAME",
    "ModuSlotApplication",
    "__version__",
    "apply_configured_theme",
    "configure_application_metadata",
    "flush_log_handlers",
    "perform_safe_shutdown",
]
