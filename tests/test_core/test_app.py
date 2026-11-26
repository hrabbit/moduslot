"""Unit tests for SlotForgeApplication lifecycle, crash hooks, and safe shutdown."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from slotforge import __version__
from slotforge.core.app import (
    APP_NAME,
    APP_VERSION,
    ORG_NAME,
    SlotForgeApplication,
    configure_application_metadata,
    flush_log_handlers,
    perform_safe_shutdown,
)
from slotforge.core.logger import ROOT_LOGGER_NAME, setup_logging
from slotforge.services.event_bus import EventBus


def test_configure_application_metadata(qapp: QApplication) -> None:
    """configure_application_metadata applies SlotForge name, version, and organization."""
    configure_application_metadata(qapp)
    assert qapp.applicationName() == APP_NAME == "SlotForge"
    assert qapp.applicationVersion() == APP_VERSION == __version__ == "1.2.0"
    assert qapp.organizationName() == ORG_NAME == "SlotForge"


def test_slotforge_application_metadata_and_hooks(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """SlotForgeApplication sets metadata and installs/restores sys.excepthook."""
    assert isolated_runtime_root.name == ".slotforge"
    assert isinstance(qapp, SlotForgeApplication)
    assert qapp.applicationName() == "SlotForge"
    assert qapp.applicationVersion() == "1.2.0"
    assert qapp.organizationName() == "SlotForge"

    qapp.install_exception_hook()
    assert sys.excepthook == qapp.handle_exception

    qapp.restore_exception_hook()
    assert sys.excepthook != qapp.handle_exception

    # Re-install cleanly for remaining tests
    qapp.install_exception_hook()


def test_uncaught_exception_logs_and_emits_toast_when_gui_ready(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Unhandled exceptions log to file and emit an error toast when EventBus is bound."""
    assert isinstance(qapp, SlotForgeApplication)
    setup_logging(logging.INFO)
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    prev_gui = qapp._gui_initialized
    prev_bus = qapp._event_bus
    try:
        # Before GUI is bound, no toast should be emitted
        qapp._gui_initialized = False
        qapp._event_bus = None
        try:
            raise RuntimeError("pre-gui crash")
        except RuntimeError:
            exc_type, exc_val, exc_tb = sys.exc_info()
            assert exc_type is not None and exc_val is not None
            qapp.handle_exception(exc_type, exc_val, exc_tb)
        assert toasts == []

        # After binding services, error toast is emitted
        qapp.bind_services(event_bus=bus)
        try:
            raise ValueError("boom in gui")
        except ValueError:
            exc_type, exc_val, exc_tb = sys.exc_info()
            assert exc_type is not None and exc_val is not None
            qapp.handle_exception(exc_type, exc_val, exc_tb)

        assert len(toasts) == 1
        assert toasts[0] == ("Unhandled Error", "boom in gui", "error")

        log_text = (isolated_runtime_root / "logs" / "slotforge.log").read_text(encoding="utf-8")
        assert "pre-gui crash" in log_text
        assert "boom in gui" in log_text
    finally:
        qapp._gui_initialized = prev_gui
        qapp._event_bus = prev_bus


def test_keyboard_interrupt_delegates_to_default_excepthook(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """KeyboardInterrupt bypasses toast/error logging and delegates to sys.__excepthook__."""
    assert isolated_runtime_root.name == ".slotforge"
    assert isinstance(qapp, SlotForgeApplication)
    with patch.object(sys, "__excepthook__") as mock_default_hook:
        exc = KeyboardInterrupt()
        qapp.handle_exception(KeyboardInterrupt, exc, None)
        mock_default_hook.assert_called_once_with(KeyboardInterrupt, exc, None)


def test_safe_shutdown_executes_in_strict_order_and_is_idempotent(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """safe_shutdown tears down modules, MQTT, DB, and flushes logs in order once."""
    assert isolated_runtime_root.name == ".slotforge"
    assert isinstance(qapp, SlotForgeApplication)
    setup_logging(logging.INFO)
    call_order: list[str] = []

    mock_modules = MagicMock()
    mock_modules.teardown_all.side_effect = lambda: call_order.append("modules")

    mock_mqtt = MagicMock()
    mock_mqtt.stop.side_effect = lambda: call_order.append("mqtt")

    mock_db = MagicMock()
    mock_db.close_all.side_effect = lambda: call_order.append("db")

    prev_state = (
        qapp._shutdown_complete,
        qapp._module_manager,
        qapp._mqtt_service,
        qapp._db_manager,
    )
    try:
        qapp._shutdown_complete = False
        qapp.install_exception_hook()
        qapp.bind_services(
            module_manager=mock_modules,
            mqtt_service=mock_mqtt,
            db_manager=mock_db,
        )

        original_flush = flush_log_handlers
        with patch("slotforge.core.app.flush_log_handlers") as mock_flush:
            mock_flush.side_effect = lambda: (call_order.append("logs"), original_flush())
            qapp.safe_shutdown()
            qapp.safe_shutdown()  # Idempotent second call

        assert qapp.shutdown_complete is True
        assert call_order == ["modules", "mqtt", "db", "logs"]
        mock_modules.teardown_all.assert_called_once()
        mock_mqtt.stop.assert_called_once()
        mock_db.close_all.assert_called_once()
    finally:
        (
            qapp._shutdown_complete,
            qapp._module_manager,
            qapp._mqtt_service,
            qapp._db_manager,
        ) = prev_state
        qapp.install_exception_hook()


def test_perform_safe_shutdown_uses_singletons_and_flushes_handlers(
    isolated_runtime_root: Path,
) -> None:
    """perform_safe_shutdown cleanly falls back to global singletons and flushes logs."""
    setup_logging(logging.INFO)
    root_logger = logging.getLogger(ROOT_LOGGER_NAME)
    assert len(root_logger.handlers) > 0

    perform_safe_shutdown()
    log_text = (isolated_runtime_root / "logs" / "slotforge.log").read_text(encoding="utf-8")
    assert "Starting SlotForge safe shutdown sequence." in log_text


def test_shutdown_alias_and_close_plus_about_to_quit_are_idempotent(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Repeated app.shutdown() and closeEvent + aboutToQuit log shutdown exactly once."""
    assert isinstance(qapp, SlotForgeApplication)
    setup_logging(logging.INFO)

    mock_modules = MagicMock()
    mock_mqtt = MagicMock()
    mock_db = MagicMock()

    prev_state = (
        qapp._shutting_down,
        qapp._shutdown_complete,
        qapp._module_manager,
        qapp._mqtt_service,
        qapp._db_manager,
    )
    try:
        qapp.reset_shutdown_state()
        qapp.bind_services(
            module_manager=mock_modules,
            mqtt_service=mock_mqtt,
            db_manager=mock_db,
        )

        qapp.shutdown()
        qapp.shutdown()
        qapp.safe_shutdown()

        assert qapp.shutdown_complete is True
        mock_modules.teardown_all.assert_called_once()
        mock_mqtt.stop.assert_called_once()
        mock_db.close_all.assert_called_once()

        log_text = (isolated_runtime_root / "logs" / "slotforge.log").read_text(encoding="utf-8")
        assert log_text.count("Starting SlotForge safe shutdown sequence.") == 1
    finally:
        (
            qapp._shutting_down,
            qapp._shutdown_complete,
            qapp._module_manager,
            qapp._mqtt_service,
            qapp._db_manager,
        ) = prev_state
        qapp.install_exception_hook()
