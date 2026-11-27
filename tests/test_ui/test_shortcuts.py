"""Unit and UI tests for global keyboard shortcuts on MainWindow."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QLineEdit, QMessageBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout
from pytestqt.qtbot import QtBot

from slotforge.modules.base import BaseView
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def _build_window(qtbot: QtBot, isolated_runtime_root: Path) -> MainWindow:
    """Create and show a MainWindow backed by isolated core services."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[isolated_runtime_root / "modules"],
    )
    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    return window


def test_global_shell_shortcuts_registered_with_application_context(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """All standard shell actions register with ApplicationShortcut context on MainWindow."""
    window = _build_window(qtbot, isolated_runtime_root)
    try:
        window_actions = window.actions()
        assert window.quit_action is window.exit_action

        assert not hasattr(window, "new_action")
        assert not hasattr(window, "open_action")
        assert not hasattr(window, "save_action")

        expected_actions: list[tuple[QAction, str]] = [
            (window.exit_action, "Ctrl+Q"),
            (window.preferences_action, "Ctrl+,"),
            (window.toggle_toolbar_action, "Ctrl+Alt+T"),
            (window.toggle_fullscreen_action, "F11"),
            (window.help_action, "F1"),
        ]
        for action, expected_seq in expected_actions:
            assert action in window_actions
            assert action.shortcutContext() == Qt.ShortcutContext.ApplicationShortcut
            assert not action.shortcut().isEmpty()
            assert action.shortcut().matches(QKeySequence(expected_seq)) in (
                QKeySequence.SequenceMatch.ExactMatch,
                QKeySequence.SequenceMatch.PartialMatch,
            )

        # Host window must not claim document shortcuts Ctrl+N, Ctrl+O, or Ctrl+S
        forbidden_sequences = {
            QKeySequence("Ctrl+N"),
            QKeySequence("Ctrl+O"),
            QKeySequence("Ctrl+S"),
        }
        host_actions = [*window_actions, *window.file_menu.actions()]
        for action in host_actions:
            assert action.shortcut() not in forbidden_sequences

        # Verify fallback path when QKeySequence(shortcut) is empty
        fallback_action = QAction("Fallback Test", window)
        window._register_global_shortcut(fallback_action, "", fallback="Ctrl+Shift+K")
        assert fallback_action.shortcut() == QKeySequence("Ctrl+Shift+K")
        assert fallback_action.shortcutContext() == Qt.ShortcutContext.ApplicationShortcut
        assert fallback_action in window.actions()
    finally:
        window.close()


def test_ctrl_q_triggers_close_from_main_window(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Pressing Ctrl+Q when MainWindow is focused closes the application window."""
    window = _build_window(qtbot, isolated_runtime_root)
    window.activateWindow()
    window.setFocus()
    qtbot.wait(20)

    qtbot.keyClick(window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    assert not window.isVisible()


def test_ctrl_q_triggers_close_when_child_tree_widget_has_focus(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Pressing Ctrl+Q closes MainWindow even when focus is inside a child QTreeWidget."""
    window = _build_window(qtbot, isolated_runtime_root)
    view = BaseView()
    layout = QVBoxLayout(view)
    tree = QTreeWidget(view)
    tree.setHeaderLabels(["Part"])
    QTreeWidgetItem(tree, ["Standard Straight"])
    layout.addWidget(tree)

    window.workspace_stack.addWidget(view)
    window.workspace_stack.setCurrentWidget(view)
    window.activateWindow()
    tree.setFocus()
    qtbot.wait(20)

    qtbot.keyClick(tree, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    assert not window.isVisible()


def test_ctrl_q_triggers_close_when_child_line_edit_has_focus(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Pressing Ctrl+Q closes MainWindow even when focus is inside a child QLineEdit."""
    window = _build_window(qtbot, isolated_runtime_root)
    view = BaseView()
    layout = QVBoxLayout(view)
    search_input = QLineEdit(view)
    layout.addWidget(search_input)

    window.workspace_stack.addWidget(view)
    window.workspace_stack.setCurrentWidget(view)
    window.activateWindow()
    search_input.setFocus()
    qtbot.wait(20)

    qtbot.keyClick(search_input, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    assert not window.isVisible()


def test_fullscreen_f11_and_help_f1_actions(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """F11 toggles fullscreen state and F1 opens the documentation dialog."""
    window = _build_window(qtbot, isolated_runtime_root)
    try:
        with (
            patch.object(window, "showFullScreen") as mock_full,
            patch.object(window, "showNormal") as mock_normal,
        ):
            window.toggle_fullscreen_action.trigger()
            mock_full.assert_called_once()
            window.toggle_fullscreen_action.trigger()
            mock_normal.assert_called_once()

        with patch.object(QMessageBox, "information") as mock_info:
            window.help_action.trigger()
            mock_info.assert_called_once()
    finally:
        window.close()
