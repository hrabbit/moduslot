"""Tests for SpacesModule File menu injection, standard shortcuts, and switch cleanup."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import QFileDialog
from pytestqt.qtbot import QtBot

from modules.spaces.module import SpacesModule
from modules.spaces.view import SpacesView
from slotforge.core import paths
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def _build_shell_with_modules(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    module_ids: tuple[str, ...],
) -> tuple[MainWindow, ModuleManager]:
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    for mod_id in module_ids:
        assert mod_mgr.load_module(mod_id) is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)
    return window, mod_mgr


def test_spaces_menu_actions_shortcuts_and_layout(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Mounting SpacesModule injects standard File shortcuts above Exit with a separator."""
    window, mod_mgr = _build_shell_with_modules(
        qtbot,
        isolated_runtime_root,
        ("dashboard", "spaces"),
    )
    try:
        assert window.switch_to_module("spaces") is True
        view = mod_mgr.get_view("spaces")
        assert isinstance(view, SpacesView)

        file_actions = window.file_menu.actions()
        non_sep = [a for a in file_actions if not a.isSeparator()]
        labels = [a.text() for a in non_sep]
        assert labels == [
            "New Space",
            "Open Space...",
            "Open Recent",
            "Open Spaces Folder",
            "Save Space",
            "Save Space As...",
            "Export as PDF...",
            "Exit",
        ]
        # Verify separator placement: after Open Spaces Folder, Save Space As..., and before Exit
        structured = ["---" if a.isSeparator() else a.text() for a in file_actions]
        assert structured == [
            "New Space",
            "Open Space...",
            "Open Recent",
            "Open Spaces Folder",
            "---",
            "Save Space",
            "Save Space As...",
            "---",
            "Export as PDF...",
            "---",
            "Exit",
        ]
        assert file_actions[-2].isSeparator() is True
        assert file_actions[-1] is window.exit_action

        by_label = {a.text(): a for a in non_sep}
        assert by_label["New Space"].shortcut() == QKeySequence("Ctrl+N")
        assert by_label["Open Space..."].shortcut() == QKeySequence("Ctrl+O")
        assert (
            by_label["Open Spaces Folder"].statusTip()
            == "Open the default spaces document directory in your system file manager"
        )
        assert by_label["Save Space"].shortcut() == QKeySequence("Ctrl+S")
        assert by_label["Save Space As..."].shortcut() == QKeySequence("Ctrl+Shift+S")
        assert by_label["Export as PDF..."].shortcut() == QKeySequence("Ctrl+Shift+P")
        assert by_label["Exit"].shortcut() == QKeySequence("Ctrl+Q")
    finally:
        window.close()


def test_ctrl_s_executes_save_space_without_ambiguous_shortcut_warning(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Pressing Ctrl+S in Spaces triggers save_space() with zero ambiguous shortcut warnings."""
    qt_warnings: list[str] = []

    def _capture_qt_messages(_msg_type, _context, message: str) -> None:
        qt_warnings.append(message)

    previous_handler = qInstallMessageHandler(_capture_qt_messages)
    window, mod_mgr = _build_shell_with_modules(
        qtbot,
        isolated_runtime_root,
        ("dashboard", "spaces"),
    )
    try:
        assert window.switch_to_module("spaces") is True
        view = mod_mgr.get_view("spaces")
        assert isinstance(view, SpacesView)

        window.activateWindow()
        view.canvas.setFocus()
        qtbot.wait(20)

        with patch.object(view, "save_space") as mock_save:
            qtbot.keyClick(view.canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
            qtbot.wait(20)
            mock_save.assert_called_once()

        with patch.object(view, "new_space") as mock_new:
            view.action_new_space.trigger()
            mock_new.assert_called_once()

        with patch.object(view, "open_space") as mock_open:
            view.action_open_space.trigger()
            mock_open.assert_called_once()

        with patch.object(view, "save_space_as") as mock_save_as:
            view.action_save_space_as.trigger()
            mock_save_as.assert_called_once()

        target_pdf = isolated_runtime_root / "documents" / "spaces" / "shortcut_export.pdf"
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(target_pdf), "PDF")),
            patch.object(view, "export_pdf", return_value=True) as mock_export,
        ):
            view.action_export_pdf.trigger()
            mock_export.assert_called_once_with(target_pdf)

        ambiguous_warnings = [w for w in qt_warnings if "Ambiguous shortcut overload" in w]
        assert ambiguous_warnings == []
    finally:
        qInstallMessageHandler(previous_handler)
        window.close()


def test_switching_away_from_spaces_cleans_file_menu_and_shortcuts(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Switching from spaces -> parts_manager -> dashboard removes residual File actions."""
    window, mod_mgr = _build_shell_with_modules(
        qtbot,
        isolated_runtime_root,
        ("dashboard", "parts_manager", "spaces"),
    )
    try:
        assert window.switch_to_module("spaces") is True
        spaces_view = mod_mgr.get_view("spaces")
        assert isinstance(spaces_view, SpacesView)
        assert any(a.text() == "Save Space" for a in window.file_menu.actions())

        # Switch to parts_manager: spaces actions removed, parts_manager actions injected
        assert window.switch_to_module("parts_manager") is True
        pm_labels = [a.text() for a in window.file_menu.actions() if not a.isSeparator()]
        assert "Save Space" not in pm_labels
        assert "New Space" not in pm_labels
        assert "Reload Catalog" in pm_labels
        assert pm_labels[-1] == "Exit"

        # Switch to dashboard: File menu has ONLY Exit and no residual Ctrl+S/N/O shortcuts
        assert window.switch_to_module("dashboard") is True
        dash_actions = window.file_menu.actions()
        assert len(dash_actions) == 1
        assert dash_actions[0] is window.exit_action

        forbidden = {
            QKeySequence("Ctrl+N"),
            QKeySequence("Ctrl+O"),
            QKeySequence("Ctrl+S"),
        }
        for action in [*window.actions(), *dash_actions]:
            assert action.shortcut() not in forbidden

        # Pressing Ctrl+S on dashboard must NOT invoke SpacesView.save_space()
        window.activateWindow()
        window.setFocus()
        qtbot.wait(20)
        with patch.object(spaces_view, "save_space") as mock_save:
            qtbot.keyClick(window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
            qtbot.wait(20)
            mock_save.assert_not_called()
    finally:
        window.close()


def test_open_spaces_folder_action_success_and_failure_paths(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Open Spaces Folder invokes QDesktopServices.openUrl and emits appropriate toasts."""
    window, mod_mgr = _build_shell_with_modules(
        qtbot,
        isolated_runtime_root,
        ("dashboard", "spaces"),
    )
    try:
        assert window.switch_to_module("spaces") is True
        module = mod_mgr.get_module("spaces")
        assert isinstance(module, SpacesModule)

        menu_actions = module.get_menu_actions()
        file_actions = menu_actions["File"]
        open_folder_action = next(
            (a for a in file_actions if not a.isSeparator() and a.text() == "Open Spaces Folder"),
            None,
        )
        assert open_folder_action is not None

        toasts: list[tuple[str, str, str]] = []
        window._event_bus.toast_requested.connect(
            lambda title, message, level: toasts.append((title, message, level))
        )

        expected_dir = isolated_runtime_root / "documents" / "spaces"
        expected_url = QUrl.fromLocalFile(str(expected_dir.resolve()))

        # Success path
        with patch.object(QDesktopServices, "openUrl", return_value=True) as mock_open_url:
            open_folder_action.trigger()
            mock_open_url.assert_called_once_with(expected_url)

        assert paths.get_spaces_dir() == expected_dir
        assert expected_dir.is_dir()
        assert len(toasts) == 1
        assert toasts[0][0] == "Spaces"
        assert str(expected_dir) in toasts[0][1]
        assert toasts[0][2] == "info"

        # Failure path
        toasts.clear()
        with patch.object(QDesktopServices, "openUrl", return_value=False) as mock_open_url:
            open_folder_action.trigger()
            mock_open_url.assert_called_once_with(expected_url)

        assert len(toasts) == 1
        assert toasts[0] == (
            "File System Error",
            f"Failed to open folder: {expected_dir}",
            "error",
        )
    finally:
        window.close()
