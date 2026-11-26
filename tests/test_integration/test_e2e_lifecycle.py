"""End-to-end integration tests for SlotForge boot, navigation, dirty exit, and cleanup."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import paho.mqtt.client as mqtt
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from modules.dashboard.view import DashboardView
from modules.race_manager.view import RaceManagerView
from modules.track_designer.view import TrackDesignerView
from slotforge.__main__ import bootstrap_application
from slotforge.core.config import get_config_manager
from slotforge.modules.loader import get_module_manager
from slotforge.services.db import get_db_manager
from slotforge.services.event_bus import get_event_bus
from slotforge.services.mqtt_service import get_mqtt_service


def test_e2e_boot_and_mount_all_reference_modules(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Full bootstrap discovers and mounts dashboard, track_designer, and race_manager."""
    assert isolated_runtime_root.name == ".slotforge"

    app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    try:
        module_manager = get_module_manager()
        loaded_ids = set(module_manager.get_all_modules().keys())
        assert {"dashboard", "parts_manager", "race_manager", "track_designer"}.issubset(loaded_ids)

        assert app.applicationName() == "SlotForge"
        assert app.applicationVersion() == "1.2.0"

        # Dashboard is anchored first and selected as the initial active view
        assert window.nav_sidebar.module_ids[0] == "dashboard"
        assert {"dashboard", "parts_manager", "race_manager", "track_designer"}.issubset(
            set(window.nav_sidebar.module_ids)
        )
        assert window.active_module_id == "dashboard"
        assert isinstance(window.active_view, DashboardView)
        assert window.workspace_stack.currentWidget() is window.active_view
    finally:
        window.close()


def test_e2e_non_destructive_sidebar_navigation(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Clicking sidebar tiles switches views non-destructively and updates ribbon and dock."""
    assert isolated_runtime_root.name == ".slotforge"

    _app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    try:
        module_manager = get_module_manager()
        dashboard_view = module_manager.get_view("dashboard")
        track_view = module_manager.get_view("track_designer")
        race_view = module_manager.get_view("race_manager")
        assert isinstance(dashboard_view, DashboardView)
        assert isinstance(track_view, TrackDesignerView)
        assert isinstance(race_view, RaceManagerView)

        # Wait until background engines have started on their worker QThreads
        for mod_id in ("dashboard", "track_designer", "race_manager"):
            engine = module_manager.get_engine(mod_id)
            assert engine is not None
            qtbot.waitUntil(lambda eng=engine: eng.is_running, timeout=2000)

        with patch.object(QMessageBox, "question") as mock_prompt:
            # Click Track Designer tile
            track_btn = window.nav_sidebar._buttons["track_designer"]
            qtbot.mouseClick(track_btn, Qt.MouseButton.LeftButton)

            assert window.active_module_id == "track_designer"
            assert window.workspace_stack.currentWidget() is track_view
            assert window.module_dock.isVisible() is True
            assert window.module_dock.windowTitle() == "Track Properties"
            assert window.module_dock.widget() is track_view.properties_panel
            assert window.button_bar.action_count == 7

            # Click Race Manager tile
            race_btn = window.nav_sidebar._buttons["race_manager"]
            qtbot.mouseClick(race_btn, Qt.MouseButton.LeftButton)

            assert window.active_module_id == "race_manager"
            assert window.workspace_stack.currentWidget() is race_view
            assert window.module_dock.isVisible() is False
            assert window.module_dock.widget() is None
            assert window.button_bar.action_count == 5

            # Click Dashboard tile again — same view instances, never re-instantiated
            dash_btn = window.nav_sidebar._buttons["dashboard"]
            qtbot.mouseClick(dash_btn, Qt.MouseButton.LeftButton)

            assert window.active_module_id == "dashboard"
            assert window.workspace_stack.currentWidget() is dashboard_view
            assert window.module_dock.isVisible() is False
            assert window.module_dock.widget() is None

            # Non-destructive: no dirty prompts during tab switches, all engines stay alive
            mock_prompt.assert_not_called()
            for mod_id in ("dashboard", "track_designer", "race_manager"):
                engine = module_manager.get_engine(mod_id)
                assert engine is not None
                assert engine.is_running is True
    finally:
        window.close()


def test_e2e_dirty_save_cancel_and_accept_exit(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Dirty track_designer triggers confirmation on close; Cancel aborts and Save persists."""
    _app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    module_manager = get_module_manager()
    track_view = module_manager.get_view("track_designer")
    assert isinstance(track_view, TrackDesignerView)

    # Switch to Track Designer and place a piece to mark canvas dirty
    window.switch_to_module("track_designer")
    piece_id = track_view.add_selected_catalog_piece()
    assert piece_id
    qtbot.waitUntil(track_view.is_dirty, timeout=2000)

    # 1. Cancel aborts shutdown and preserves loaded modules
    with patch.object(
        QMessageBox,
        "question",
        return_value=QMessageBox.StandardButton.Cancel,
    ) as mock_cancel_dialog:
        closed = window.close()
        assert closed is False
        mock_cancel_dialog.assert_called_once()
        assert window.isVisible() is True
        assert "track_designer" in module_manager.get_all_modules()

    # 2. Save persists the track document and completes clean shutdown
    with patch.object(
        QMessageBox,
        "question",
        return_value=QMessageBox.StandardButton.Save,
    ) as mock_save_dialog:
        closed = window.close()
        assert closed is True
        mock_save_dialog.assert_called_once()

    saved_file = isolated_runtime_root / "documents" / "track_designer.sf"
    assert saved_file.is_file()
    assert track_view.is_dirty() is False
    assert module_manager.get_all_modules() == {}


def test_e2e_worker_thread_db_and_log_cleanup(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Clean exit stops all worker QThreads, closes SQLite connections, and flushes logs."""
    _app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    module_manager = get_module_manager()
    db_manager = get_db_manager()

    worker_threads = module_manager.get_worker_threads()
    assert set(worker_threads.keys()) >= {"dashboard", "track_designer", "race_manager"}

    for thread in worker_threads.values():
        qtbot.waitUntil(thread.isRunning, timeout=2000)
        assert thread.isRunning() is True

    # Ensure per-module SQLite connections are open prior to shutdown
    assert len(db_manager._connections) >= 3

    closed = window.close()
    assert closed is True

    # All worker QThreads terminated cleanly
    for mod_id, thread in worker_threads.items():
        assert thread.isRunning() is False, f"Worker thread for {mod_id} still running"
        assert thread.isFinished() is True, f"Worker thread for {mod_id} did not finish"

    # All SQLite connections closed and WAL checkpointed
    assert db_manager._connections == {}
    assert module_manager.get_all_modules() == {}

    # Rotating log file exists and contains flushed shutdown marker exactly once
    # even if aboutToQuit triggers safe_shutdown() after MainWindow.closeEvent()
    if hasattr(_app, "safe_shutdown"):
        _app.safe_shutdown()
    log_file = isolated_runtime_root / "logs" / "slotforge.log"
    assert log_file.is_file()
    log_contents = log_file.read_text(encoding="utf-8")
    assert log_contents.count("Starting SlotForge safe shutdown sequence.") == 1


def test_e2e_mqtt_auto_start_enabled_and_status_bar_sync(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Booting with mqtt.auto_start=True launches MQTT and updates AppStatusBar LED."""
    assert isolated_runtime_root.name == ".slotforge"
    mock_client = MagicMock(spec=mqtt.Client)

    def _simulate_connect(*_args: object, **_kwargs: object) -> None:
        mock_client.on_connect(mock_client, None, None, 0, None)

    mock_client.connect.side_effect = _simulate_connect

    with patch("slotforge.services.mqtt_service.mqtt.Client", return_value=mock_client):
        _app, window = bootstrap_application([], no_mqtt=False, search_dirs=[])
        qtbot.addWidget(window)
        try:
            mqtt_service = get_mqtt_service()
            mock_client.connect.assert_called_once_with("127.0.0.1", 1883, 60)
            mock_client.loop_start.assert_called_once()
            assert mqtt_service.status == "connected"
            assert window.app_status_bar.mqtt_state == "connected"
            assert "#10B981" in window.app_status_bar._mqtt_dot.styleSheet()
        finally:
            window.close()


def test_e2e_mqtt_auto_start_failure_emits_warning_toast(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Failed MQTT auto-start sets error status and emits a warning toast."""
    assert isolated_runtime_root.name == ".slotforge"
    mock_client = MagicMock(spec=mqtt.Client)
    mock_client.connect.side_effect = OSError("connection refused")

    bus = get_event_bus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    with patch("slotforge.services.mqtt_service.mqtt.Client", return_value=mock_client):
        _app, window = bootstrap_application([], no_mqtt=False, search_dirs=[])
        qtbot.addWidget(window)
        try:
            assert get_mqtt_service().status == "error"
            assert window.app_status_bar.mqtt_state == "error"
            assert "#EF4444" in window.app_status_bar._mqtt_dot.styleSheet()
            assert (
                "MQTT Warning",
                "Failed to auto-start MQTT service. Check Preferences.",
                "warning",
            ) in toasts
        finally:
            window.close()


def test_e2e_mqtt_connection_refused_sets_offline_amber_led(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """ConnectionRefusedError during MQTT auto-start keeps app alive in offline state."""
    assert isolated_runtime_root.name == ".slotforge"
    mock_client = MagicMock(spec=mqtt.Client)
    mock_client.connect.side_effect = ConnectionRefusedError(111, "Connection refused")

    with (
        patch("slotforge.services.mqtt_service.mqtt.Client", return_value=mock_client),
        patch("slotforge.services.mqtt_service.time.sleep"),
    ):
        _app, window = bootstrap_application([], no_mqtt=False, search_dirs=[])
        qtbot.addWidget(window)
        try:
            assert get_mqtt_service().status == "offline"
            assert window.app_status_bar.mqtt_state == "offline"
            assert "#F59E0B" in window.app_status_bar._mqtt_dot.styleSheet()
        finally:
            window.close()


def test_e2e_mqtt_auto_start_disabled_and_cli_no_mqtt_override(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """auto_start=False and --no-mqtt both skip MQTT startup cleanly."""
    assert isolated_runtime_root.name == ".slotforge"
    cfg_mgr = get_config_manager()
    cfg_data = cfg_mgr.load_config()
    cfg_data["mqtt"]["enabled"] = True
    cfg_data["mqtt"]["auto_start"] = False
    assert cfg_mgr.save_config(cfg_data) is True

    with patch("slotforge.services.mqtt_service.mqtt.Client") as mock_cls:
        _app, window = bootstrap_application([], no_mqtt=False, search_dirs=[])
        qtbot.addWidget(window)
        try:
            mock_cls.assert_not_called()
            assert get_mqtt_service().status == "disconnected"
            assert window.app_status_bar.mqtt_state == "disconnected"
        finally:
            window.close()

    # Re-enable auto_start in config, then verify --no-mqtt overrides it
    cfg_data["mqtt"]["auto_start"] = True
    assert cfg_mgr.save_config(cfg_data) is True

    with patch("slotforge.services.mqtt_service.mqtt.Client") as mock_cls:
        _app2, window2 = bootstrap_application([], no_mqtt=True, search_dirs=[])
        qtbot.addWidget(window2)
        try:
            mock_cls.assert_not_called()
            assert get_mqtt_service().status == "disconnected"
            assert window2.app_status_bar.mqtt_state == "disconnected"
        finally:
            window2.close()
