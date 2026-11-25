"""End-to-end integration tests for SlotForge boot, navigation, dirty exit, and cleanup."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from modules.dashboard.view import DashboardView
from modules.race_manager.view import RaceManagerView
from modules.track_designer.view import TrackDesignerView
from slotforge.__main__ import bootstrap_application
from slotforge.modules.loader import get_module_manager
from slotforge.services.db import get_db_manager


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
        assert {"dashboard", "track_designer", "race_manager"}.issubset(loaded_ids)

        assert app.applicationName() == "SlotForge"
        assert app.applicationVersion() == "1.2.0"

        # Dashboard is anchored first and selected as the initial active view
        assert window.nav_sidebar.module_ids[0] == "dashboard"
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
            assert window.properties_dock.widget() is track_view.get_dock_widget()
            assert window.ribbon.action_count == len(track_view.get_ribbon_actions())

            # Click Race Manager tile
            race_btn = window.nav_sidebar._buttons["race_manager"]
            qtbot.mouseClick(race_btn, Qt.MouseButton.LeftButton)

            assert window.active_module_id == "race_manager"
            assert window.workspace_stack.currentWidget() is race_view
            assert window.properties_dock.widget() is race_view.get_dock_widget()
            assert window.ribbon.action_count == len(race_view.get_ribbon_actions())

            # Click Dashboard tile again — same view instances, never re-instantiated
            dash_btn = window.nav_sidebar._buttons["dashboard"]
            qtbot.mouseClick(dash_btn, Qt.MouseButton.LeftButton)

            assert window.active_module_id == "dashboard"
            assert window.workspace_stack.currentWidget() is dashboard_view
            assert window.properties_dock.widget() is dashboard_view.get_dock_widget()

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

    # Rotating log file exists and contains flushed shutdown marker
    log_file = isolated_runtime_root / "logs" / "slotforge.log"
    assert log_file.is_file()
    log_contents = log_file.read_text(encoding="utf-8")
    assert "Starting SlotForge safe shutdown sequence." in log_contents
