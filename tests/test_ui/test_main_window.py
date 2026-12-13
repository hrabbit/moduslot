"""Unit and UI tests for moduslot.ui.main_window."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDockWidget, QMessageBox
from pytestqt.qtbot import QtBot

from moduslot.core.theme import ThemeManager
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.main_window import MainWindow

_MODULE_SOURCE_TEMPLATE = """
from pathlib import Path
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class ModEngine(BaseEngine):
    pass


class ModView(BaseView):
    def __init__(self, engine):
        super().__init__(engine=engine)
        self.dirty = False
        self.saved_paths = []
        self._action = QAction("{action_label}", self)
        self._dock = QLabel("{dock_label}") if {has_dock} else None

    def get_ribbon_actions(self):
        return [self._action]

    def get_dock_widget(self):
        return self._dock

    def is_dirty(self) -> bool:
        return self.dirty

    def save_document(self, path: Path) -> bool:
        path.write_text("saved", encoding="utf-8")
        self.saved_paths.append(path)
        self.dirty = False
        return True


class ModClass(BaseModule):
    def create_engine(self) -> BaseEngine:
        return ModEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return ModView(engine=engine)
"""


def _create_test_module(
    modules_dir: Path,
    mod_id: str,
    name: str,
    *,
    has_dock: bool,
) -> None:
    mod_dir = modules_dir / mod_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": mod_id,
        "name": name,
        "version": "1.0.0",
        "entry_point": "plugin:ModClass",
        "dependencies": [],
    }
    (mod_dir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    source = _MODULE_SOURCE_TEMPLATE.format(
        action_label=f"{name} Action",
        dock_label=f"{name} Props",
        has_dock=str(has_dock),
    )
    (mod_dir / "plugin.py").write_text(source, encoding="utf-8")


def test_main_window_six_zones_module_switching_and_actions(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow assembles 6 zones, switches modules non-destructively, and toggles UI state."""
    modules_dir = isolated_runtime_root / "modules"
    _create_test_module(modules_dir, "alpha", "Alpha", has_dock=True)
    _create_test_module(modules_dir, "beta", "Beta", has_dock=False)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    theme_mgr = ThemeManager()
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[modules_dir],
    )
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("alpha") is True
    assert mod_mgr.load_module("beta") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        theme_manager=theme_mgr,
    )
    qtbot.addWidget(window)
    window.show()
    window.resize(1100, 720)

    active_events: list[str] = []
    bus.active_module_changed.connect(active_events.append)

    window.register_loaded_modules()
    assert window.active_module_id == "alpha"
    assert window.ribbon.action_count == 1
    assert window.properties_dock.isVisible()
    assert active_events == ["alpha"]

    alpha_view = mod_mgr.get_view("alpha")
    beta_view = mod_mgr.get_view("beta")
    assert alpha_view is not None and beta_view is not None
    assert alpha_view.is_active is True

    # Switching to beta deactivates alpha non-destructively and hides dock (beta has no dock)
    assert window.switch_to_module("beta") is True
    assert alpha_view.is_active is False
    assert beta_view.is_active is True
    assert not window.properties_dock.isVisible()
    assert active_events == ["alpha", "beta"]

    # Unknown module returns False
    assert window.switch_to_module("nonexistent") is False

    # Menu actions: View menu excludes Toggle Theme & Message Inspector; Tools has Message Inspector
    assert not hasattr(window, "toggle_theme_action")
    view_menus = [
        action.menu()
        for action in window.menuBar().actions()
        if action.text() == "View" and action.menu() is not None
    ]
    assert len(view_menus) == 1
    view_action_texts = [a.text() for a in view_menus[0].actions()]
    assert "Toggle Theme" not in view_action_texts
    assert "Message Inspector" not in view_action_texts

    tools_action_texts = [a.text() for a in window.tools_menu.actions() if not a.isSeparator()]
    assert tools_action_texts[:2] == ["Reload Modules", "Message Inspector"]

    bus.mqtt_status_changed.emit("connected")
    window.toggle_inspector_action.trigger()
    assert window.inspector_window.is_open is True
    assert window.inspector_window.isWindow() is True
    assert window.inspector_window.isVisible() is True
    window.toggle_inspector_action.trigger()
    assert window.inspector_window.is_open is False
    assert window.inspector_window.isVisible() is False

    from moduslot.ui.about_dialog import AboutDialog

    with patch.object(
        AboutDialog, "exec", return_value=AboutDialog.DialogCode.Accepted
    ) as mock_about:
        window.about_action.trigger()
        mock_about.assert_called_once()

    # Clean close tears down modules, MQTT, and DB
    window.close()
    assert mod_mgr.get_all_modules() == {}


def test_main_window_close_event_dirty_prompts(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """closeEvent prompts on dirty views: Cancel blocks close, Save persists, Discard closes."""
    modules_dir = isolated_runtime_root / "modules"
    _create_test_module(modules_dir, "editor", "Editor", has_dock=True)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[modules_dir],
    )
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("editor") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()

    editor_view = mod_mgr.get_view("editor")
    assert editor_view is not None
    editor_view.dirty = True

    # Cancel prevents window close and keeps module loaded
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
        assert window.close() is False
    assert window.isVisible()
    assert "editor" in mod_mgr.get_all_modules()

    # Save invokes save_document and completes graceful shutdown
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save):
        assert window.close() is True

    saved_file = isolated_runtime_root / "documents" / "editor.moduslot"
    assert saved_file.is_file()
    assert mod_mgr.get_all_modules() == {}


def test_main_window_dynamic_sidebar_fallback_to_dashboard_and_theme_tokens(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Disabling active module hides it and falls back to dashboard; shell QSS styles bars."""
    modules_dir = isolated_runtime_root / "modules"
    _create_test_module(modules_dir, "dashboard", "Dashboard", has_dock=False)
    _create_test_module(modules_dir, "alpha", "Alpha", has_dock=False)
    _create_test_module(modules_dir, "beta", "Beta", has_dock=False)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    theme_mgr = ThemeManager()
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[modules_dir],
    )
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True
    assert mod_mgr.load_module("alpha") is True
    assert mod_mgr.load_module("beta") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        theme_manager=theme_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()

    # Switch to alpha, then disable alpha in config and emit preferences_updated
    assert window.set_active_module("alpha") is True
    assert window.active_module_id == "alpha"

    cfg = window._config_manager.load_config()
    cfg["modules"] = {"enabled_order": ["beta"], "disabled": ["alpha"]}
    assert window._config_manager.save_config(cfg) is True
    bus.preferences_updated.emit(cfg)

    assert window.nav_sidebar.is_module_visible("alpha") is False
    assert window.nav_sidebar.visible_module_ids == ["dashboard", "beta"]
    assert window.active_module_id == "dashboard"

    # Re-enable alpha in desired order -> restored in NavSidebar
    cfg["modules"] = {"enabled_order": ["beta", "alpha"], "disabled": []}
    assert window._config_manager.save_config(cfg) is True
    bus.preferences_updated.emit(cfg)

    assert window.nav_sidebar.is_module_visible("alpha") is True
    assert window.nav_sidebar.visible_module_ids == ["dashboard", "beta", "alpha"]

    # Verify Dark theme QSS explicitly styles QMenuBar, QStatusBar, QToolBar, and buttons
    dark_qss = theme_mgr.compile_qss("Modern", "Dark")
    assert "QMenuBar {" in dark_qss
    assert "QMenuBar::item {" in dark_qss
    assert "QToolBar, QToolBar#SFButtonBar {" in dark_qss
    assert "QPushButton, QToolButton {" in dark_qss
    assert "QStatusBar, QStatusBar#AppStatusBar {" in dark_qss
    assert "QStatusBar QPushButton, QStatusBar QLabel {" in dark_qss
    # No hardcoded white background overrides on Dark shell components
    assert "background-color: #FFFFFF" not in dark_qss
    assert window.app_status_bar.styleSheet() == ""
    assert window.button_bar.styleSheet() == ""
    assert window.nav_sidebar.styleSheet() == ""

    window.close()


def test_main_window_switch_without_sidebar_entry(qtbot: QtBot) -> None:
    """switch_to_module works cleanly even if module is not yet registered in NavSidebar."""

    class _DummyModule(BaseModule):
        def create_engine(self) -> BaseEngine:
            return BaseEngine()

        def create_view(self, engine: BaseEngine) -> BaseView:
            return BaseView(engine=engine)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    meta = ModuleMetadata(id="direct", name="Direct", version="1.0.0")
    mod = _DummyModule(meta)
    view = BaseView()

    with patch.object(mod_mgr, "get_view", return_value=view):
        window = MainWindow(event_bus=bus, db_manager=db_mgr, module_manager=mod_mgr)
        qtbot.addWidget(window)
        assert window.switch_to_module(mod.metadata.id) is True
        window.close()


def test_main_window_pins_dashboard_at_top_and_handles_event_bus_switches(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow pins dashboard at top of NavSidebar and handles EventBus module switches."""
    modules_dir = isolated_runtime_root / "modules"
    _create_test_module(modules_dir, "alpha", "Alpha", has_dock=False)
    _create_test_module(modules_dir, "dashboard", "Dashboard", has_dock=False)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[modules_dir],
    )
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("alpha") is True
    assert mod_mgr.load_module("dashboard") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()

    # Dashboard is pinned at index 0 and selected as the initial active workspace
    assert window.nav_sidebar.module_ids == ["dashboard", "alpha"]
    assert window.nav_sidebar.pinned_module_ids == ["dashboard"]
    assert window.active_module_id == "dashboard"

    # External EventBus.active_module_changed switches active workspace cleanly
    bus.active_module_changed.emit("alpha")
    assert window.active_module_id == "alpha"
    window.close()


def test_main_window_single_dynamic_dock_below_ribbon_with_bundled_modules(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """module_dock sits strictly below ribbon, is uniquely instantiated, and updates dynamically."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    for mod_id in ("dashboard", "parts_manager"):
        assert mod_mgr.load_module(mod_id) is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.resize(1280, 800)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        # Initial module is dashboard -> side dock must be hidden
        assert window.active_module_id == "dashboard"
        assert window.module_dock.isVisible() is False
        assert window.module_dock.widget() is None

        # Exactly 1 QDockWidget exists in the entire MainWindow hierarchy
        assert window.findChildren(QDockWidget) == [window.module_dock]

        # Switch to parts_manager -> titled "Technical Specifications" and visible
        assert window.set_active_module("parts_manager") is True
        assert window.module_dock.isVisible() is True
        assert window.module_dock.windowTitle() == "Technical Specifications"
        assert window.module_dock.widget() is not None
        assert not isinstance(window.module_dock.widget(), QDockWidget)
        assert len(window.findChildren(QDockWidget)) == 1

        # Verify module_dock top edge begins strictly below the bottom boundary of button_bar
        toolbar_top_left = window.button_bar.mapTo(window, QPoint(0, 0))
        toolbar_bottom_y = toolbar_top_left.y() + window.button_bar.height()
        dock_top_left = window.module_dock.mapTo(window, QPoint(0, 0))
        assert dock_top_left.y() >= toolbar_bottom_y
        # Button bar spans full horizontal width across workspace and dock
        assert window.button_bar.width() >= dock_top_left.x() + window.module_dock.width()
        assert window.button_bar.action_count == 1

        # Switch to dashboard -> hidden
        assert window.set_active_module("dashboard") is True
        assert window.module_dock.isVisible() is False
        assert window.module_dock.widget() is None
        assert window.button_bar.action_count == 3

        # Switching back to parts_manager cleanly re-mounts its panel
        assert window.set_active_module("parts_manager") is True
        assert window.module_dock.isVisible() is True
        assert window.module_dock.windowTitle() == "Technical Specifications"
        assert len(window.findChildren(QDockWidget)) == 1
    finally:
        window.close()


def test_main_window_view_menu_toggles_and_config_persistence(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """View menu toggles Toolbar & dynamic Module Dock, syncs checkmarks, and persists state."""
    from moduslot.core.config import ConfigManager

    config_path = isolated_runtime_root / "config.json"
    cfg_mgr = ConfigManager(config_path=config_path)

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    for mod_id in ("dashboard", "parts_manager"):
        assert mod_mgr.load_module(mod_id) is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(window)
    window.resize(1280, 800)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        # Host does not hardcode a static module dock toggle action
        assert not hasattr(window, "toggle_module_dock_action")

        # On dashboard (no dock): Toolbar & Status Bar checked, no dock action in View menu
        assert window.toggle_toolbar_action.isCheckable() is True
        assert window.toggle_toolbar_action.isChecked() is True
        assert window.button_bar.isVisible() is True
        assert window.toggle_statusbar_action.isCheckable() is True
        assert window.toggle_statusbar_action.isChecked() is True
        assert window.app_status_bar.isVisible() is True

        dashboard_view_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert "Toolbar" in dashboard_view_texts
        assert "Status Bar" in dashboard_view_texts
        assert "Message Inspector" not in dashboard_view_texts
        assert "Technical Specifications" not in dashboard_view_texts
        assert "Module Panel" not in dashboard_view_texts

        # Toggle Status Bar off and back on via View -> Status Bar
        window.toggle_statusbar_action.trigger()
        assert window.app_status_bar.isVisible() is False
        window.toggle_statusbar_action.trigger()
        assert window.app_status_bar.isVisible() is True

        # Toggle Toolbar off via View -> Toolbar
        window.toggle_toolbar_action.trigger()
        assert window.button_bar.isVisible() is False
        assert window.toggle_toolbar_action.isChecked() is False
        assert cfg_mgr.get("ui", "toolbar_visible") is False

        # Re-show toolbar programmatically -> checkmark syncs via visibilityChanged
        window.button_bar.show()
        assert window.toggle_toolbar_action.isChecked() is True
        assert cfg_mgr.get("ui", "toolbar_visible") is True

        # Switch to parts_manager -> "Technical Specifications" dynamically injected into View menu
        assert window.set_active_module("parts_manager") is True
        parts_view_actions = {
            a.text(): a for a in window.view_menu.actions() if not a.isSeparator()
        }
        assert "Technical Specifications" in parts_view_actions
        dock_action = parts_view_actions["Technical Specifications"]
        assert dock_action.isCheckable() is True
        assert dock_action.isChecked() is True
        assert window.module_dock.isVisible() is True

        # Simulate closing dock via title-bar 'X' -> menu checkmark unchecks
        window.module_dock.close()
        assert window.module_dock.isVisible() is False
        assert dock_action.isChecked() is False
        assert cfg_mgr.get("ui", "dock_visible") is False

        # Re-open dock via View -> Technical Specifications
        dock_action.trigger()
        assert window.module_dock.isVisible() is True
        assert dock_action.isChecked() is True
        assert cfg_mgr.get("ui", "dock_visible") is True

        # Switch from parts_manager to dashboard -> "Technical Specifications" disappears
        assert window.set_active_module("dashboard") is True
        back_to_dash_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert "Technical Specifications" not in back_to_dash_texts

        # Switch back to parts_manager -> "Technical Specifications" reappears
        assert window.set_active_module("parts_manager") is True
        parts_view_actions = {
            a.text(): a for a in window.view_menu.actions() if not a.isSeparator()
        }
        assert "Technical Specifications" in parts_view_actions
        dock_action = parts_view_actions["Technical Specifications"]

        # Hide both toolbar and dock before closing to test persistence across restart
        window.toggle_toolbar_action.trigger()
        dock_action.trigger()
        assert window.button_bar.isVisible() is False
        assert window.module_dock.isVisible() is False
    finally:
        window.close()

    # Verify config.json persisted both states
    reloaded_cfg = ConfigManager(config_path=config_path)
    assert reloaded_cfg.get("ui", "toolbar_visible") is False
    assert reloaded_cfg.get("ui", "dock_visible") is False

    # Re-create MainWindow (simulating restart) and verify states are restored
    bus2 = EventBus()
    db_mgr2 = DatabaseManager()
    mqtt_svc2 = MqttService(event_bus=bus2)
    mod_mgr2 = ModuleManager(event_bus=bus2, db_manager=db_mgr2)
    mod_mgr2.discover_modules()
    assert mod_mgr2.load_module("parts_manager") is True

    window2 = MainWindow(
        event_bus=bus2,
        db_manager=db_mgr2,
        mqtt_service=mqtt_svc2,
        module_manager=mod_mgr2,
        config_manager=reloaded_cfg,
    )
    qtbot.addWidget(window2)
    window2.register_loaded_modules()
    window2.show()
    qtbot.waitExposed(window2)
    try:
        assert window2.button_bar.isVisible() is False
        assert window2.toggle_toolbar_action.isChecked() is False
        assert window2.active_module_id == "parts_manager"
        assert window2.module_dock.isVisible() is False
        reloaded_view_actions = {
            a.text(): a for a in window2.view_menu.actions() if not a.isSeparator()
        }
        assert "Technical Specifications" in reloaded_view_actions
        assert reloaded_view_actions["Technical Specifications"].isChecked() is False
    finally:
        window2.close()


def test_main_window_file_menu_contains_only_exit_without_document_module(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Host File menu contains only Exit and claims no Ctrl+N/Ctrl+O/Ctrl+S shortcuts."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True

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

    try:
        assert not hasattr(window, "new_action")
        assert not hasattr(window, "open_action")
        assert not hasattr(window, "save_action")

        file_actions = window.file_menu.actions()
        assert len(file_actions) == 1
        assert file_actions[0] is window.exit_action
        assert file_actions[0].text() == "Exit"

        forbidden = {
            QKeySequence("Ctrl+N"),
            QKeySequence("Ctrl+O"),
            QKeySequence("Ctrl+S"),
        }
        for action in [*window.actions(), *file_actions]:
            assert action.shortcut() not in forbidden
    finally:
        window.close()


def test_main_window_dynamic_title_and_document_dirty_state(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow updates window title, native [*] modified flag, and module status widgets."""
    modules_dir = isolated_runtime_root / "modules"
    _create_test_module(modules_dir, "dashboard", "Dashboard", has_dock=False)

    doc_dir = modules_dir / "doc_mod"
    doc_dir.mkdir(parents=True, exist_ok=True)
    (doc_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "doc_mod",
                "name": "Document Editor",
                "version": "1.0.0",
                "entry_point": "plugin:DocModule",
                "dependencies": [],
            }
        ),
        encoding="utf-8",
    )
    (doc_dir / "plugin.py").write_text(
        """
from PySide6.QtWidgets import QLabel
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class DocEngine(BaseEngine):
    pass


class DocView(BaseView):
    def __init__(self, engine):
        super().__init__(engine=engine)
        self.dirty = False

    def is_dirty(self) -> bool:
        return self.dirty


class DocModule(BaseModule):
    def __init__(self, metadata):
        super().__init__(metadata)
        self.doc_name = "TestSpace.json"
        self.status_chip = QLabel("Area: 12.00 m²")

    def create_engine(self) -> BaseEngine:
        return DocEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return DocView(engine=engine)

    def get_document_name(self):
        return self.doc_name

    def get_status_bar_widgets(self):
        return [self.status_chip]
""",
        encoding="utf-8",
    )

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        search_dirs=[modules_dir],
    )
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True
    assert mod_mgr.load_module("doc_mod") is True

    doc_mod = mod_mgr.get_module("doc_mod")
    assert doc_mod is not None

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)

    # Before any module is active, update_window_title sets clean base title
    window.update_window_title()
    assert window.windowTitle() == "ModuSlot — Modular Desktop Slot Car Suite"
    assert window.isWindowModified() is False

    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        # Non-document module (Dashboard)
        assert window.active_module_id == "dashboard"
        assert window.windowTitle() == "ModuSlot — Dashboard"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == []

        # Switch to document module with active clean document
        assert window.switch_to_module("doc_mod") is True
        assert window.windowTitle() == "ModuSlot — Document Editor — TestSpace.json[*]"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == [doc_mod.status_chip]
        assert doc_mod.status_chip.isVisible() is True

        # Mutating dirty state and emitting document_state_changed toggles native modified flag
        doc_view = doc_mod.view
        assert doc_view is not None
        doc_view.dirty = True
        bus.document_state_changed.emit()
        assert window.windowTitle() == "ModuSlot — Document Editor — TestSpace.json[*]"
        assert window.isWindowModified() is True

        # Saving/clearing dirty state resets windowModified
        doc_view.dirty = False
        bus.document_state_changed.emit()
        assert window.isWindowModified() is False

        # Switching back to dashboard removes document suffix and hides module status widget
        assert window.switch_to_module("dashboard") is True
        assert window.windowTitle() == "ModuSlot — Dashboard"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == []
        assert doc_mod.status_chip.isVisible() is False
    finally:
        window.close()


def test_main_window_refresh_status_bar_modules_and_preferences_toggle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Toggling scalextric_arc_pro hides/shows its status bar pill and stops BLE service."""
    from PySide6.QtCore import Qt

    from modules.scalextric_arc_pro.engine import ArcProEngine
    from modules.scalextric_arc_pro.module import ScalextricArcProModule
    from modules.scalextric_arc_pro.status_bar_widget import ArcProStatusBarWidget
    from moduslot.core.config import ConfigManager
    from moduslot.modules.base import ModuleState
    from moduslot.ui.preferences.dialog import PreferencesDialog

    config_mgr = ConfigManager(config_path=isolated_runtime_root / "config.json")
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True
    assert mod_mgr.load_module("scalextric_arc_pro") is True

    arc_mod = mod_mgr.get_module("scalextric_arc_pro")
    assert isinstance(arc_mod, ScalextricArcProModule)

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=config_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        assert window.module_manager is mod_mgr
        widgets = arc_mod.get_status_bar_widgets()
        assert len(widgets) == 1
        pill = widgets[0]
        assert isinstance(pill, ArcProStatusBarWidget)

        # Initially enabled -> status bar pill is visible
        assert pill.isVisible() is True

        # Direct refresh_status_bar_modules() hides when removed from enabled_ids
        window.refresh_status_bar_modules({"dashboard"})
        assert pill.isVisible() is False

        # Direct refresh_status_bar_modules() shows when restored to enabled_ids
        window.refresh_status_bar_modules({"dashboard", "scalextric_arc_pro"})
        assert pill.isVisible() is True

        # Start BLE service, then disable scalextric_arc_pro via PreferencesDialog (ModulesTab)
        assert isinstance(arc_mod.engine, ArcProEngine)
        arc_mod.engine.ble_service.start()
        arc_mod.engine.ble_service.wait_until_ready(timeout=1.0)
        assert arc_mod.is_service_running() is True

        dialog = PreferencesDialog(
            config_manager=config_mgr,
            event_bus=bus,
            module_manager=mod_mgr,
            nav_sidebar=window.nav_sidebar,
            parent=window,
        )
        qtbot.addWidget(dialog)

        arc_item = None
        for row in range(dialog.modules_tab.module_list.count()):
            item = dialog.modules_tab.module_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == "scalextric_arc_pro":
                arc_item = item
                break
        assert arc_item is not None
        assert arc_item.checkState() == Qt.CheckState.Checked

        # Uncheck and apply -> module tears down, BLE service stops, status bar pill hides
        arc_item.setCheckState(Qt.CheckState.Unchecked)
        assert dialog.apply_changes() is True
        assert arc_mod.state == ModuleState.DISABLED
        assert arc_mod.is_service_running() is False
        assert pill.isVisible() is False

        # Re-check and apply -> module re-initializes and status bar pill reappears
        arc_item.setCheckState(Qt.CheckState.Checked)
        assert dialog.apply_changes() is True
        assert arc_mod.state == ModuleState.ENABLED
        assert pill.isVisible() is True

        # Default refresh_status_bar_modules(None) uses module_manager.get_enabled_module_ids()
        window.refresh_status_bar_modules()
        assert pill.isVisible() is True
    finally:
        window.close()


def test_main_window_hides_status_bar_widget_when_module_starts_disabled(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Status bar widgets for modules persisted in config.modules.disabled start hidden."""
    from modules.scalextric_arc_pro.module import ScalextricArcProModule
    from moduslot.core.config import ConfigManager
    from moduslot.modules.base import ModuleState

    config_mgr = ConfigManager(config_path=isolated_runtime_root / "config.json")
    cfg = config_mgr.load_config()
    cfg["modules"] = {"enabled_order": [], "disabled": ["scalextric_arc_pro"]}
    assert config_mgr.save_config(cfg) is True

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True
    assert mod_mgr.load_module("scalextric_arc_pro") is True

    arc_mod = mod_mgr.get_module("scalextric_arc_pro")
    assert isinstance(arc_mod, ScalextricArcProModule)

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=config_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        pill = arc_mod.get_status_bar_widgets()[0]
        assert arc_mod.state == ModuleState.DISABLED
        assert pill.isVisible() is False
    finally:
        window.close()


def test_message_inspector_popout_tools_menu_and_offline_lifecycle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Message Inspector pops out, lives under Tools below Reload Modules, and tracks offline."""
    del isolated_runtime_root
    from PySide6.QtWidgets import QDockWidget

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)

    try:
        # 1. View menu cleanup: no Message Inspector in View
        view_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert "Message Inspector" not in view_texts

        # 2. Tools menu placement: immediately after Reload Modules
        tools_texts = [a.text() for a in window.tools_menu.actions() if not a.isSeparator()]
        reload_idx = tools_texts.index("Reload Modules")
        assert tools_texts[reload_idx + 1] == "Message Inspector"
        assert window.toggle_inspector_action.isCheckable() is True

        # 3. Offline disables both Tools -> Message Inspector and status bar Inspector button
        bus.mqtt_status_changed.emit("disconnected")
        assert window.toggle_inspector_action.isEnabled() is False
        assert window.app_status_bar._inspector_btn.isEnabled() is False

        # Connected re-enables both
        bus.mqtt_status_changed.emit("connected")
        assert window.toggle_inspector_action.isEnabled() is True
        assert window.app_status_bar._inspector_btn.isEnabled() is True

        # 4. Triggering Tools -> Message Inspector opens standalone top-level window
        window.toggle_inspector_action.trigger()
        inspector = window.inspector_window
        assert inspector.isWindow() is True
        assert inspector.isVisible() is True
        assert not isinstance(inspector, QDockWidget)
        assert inspector.parent() is None
        assert window.toggle_inspector_action.isChecked() is True
        assert window.app_status_bar._inspector_btn.isChecked() is True

        # 5. Closing pop-out window via OS close unchecks both menu action and status bar button
        inspector.close()
        assert inspector.isVisible() is False
        assert window.toggle_inspector_action.isChecked() is False
        assert window.app_status_bar._inspector_btn.isChecked() is False

        # 6. Opening via status bar button, then unchecking Tools -> Message Inspector hides it
        window.app_status_bar._inspector_btn.click()
        assert inspector.isVisible() is True
        assert window.toggle_inspector_action.isChecked() is True

        window.toggle_inspector_action.trigger()
        assert inspector.isVisible() is False
        assert window.toggle_inspector_action.isChecked() is False
        assert window.app_status_bar._inspector_btn.isChecked() is False

        # 7. Disconnecting while open keeps pop-out window open with offline banner visible
        window.toggle_inspector_action.trigger()
        assert inspector.isVisible() is True
        bus.mqtt_status_changed.emit("disconnected")
        assert inspector.isVisible() is True
        assert inspector.offline_banner.isVisible() is True
        assert window.toggle_inspector_action.isEnabled() is False
        assert window.app_status_bar._inspector_btn.isEnabled() is False

        # 8. Closing MainWindow closes the open pop-out window cleanly
        window.close()
        assert inspector.isVisible() is False
    finally:
        if window.inspector_window.isVisible():
            window.inspector_window.close()
        if window.isVisible():
            window.close()
