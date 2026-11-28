"""Tests for PartsManagerModule dynamic File/Tools/View menu actions and MainWindow hooks."""

from __future__ import annotations

import json
from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.parts_manager.module import PartsManagerModule
from slotforge.modules.base import ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def _load_manifest_metadata() -> ModuleMetadata:
    manifest_path = Path(__file__).resolve().parents[1] / "module.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    return ModuleMetadata(**raw)


def test_parts_manager_get_menu_actions_structure(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """get_menu_actions() contributes expected File, Tools, and View actions."""
    assert isolated_runtime_root.name == ".slotforge"
    module = PartsManagerModule(_load_manifest_metadata())
    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        module.initialize(event_bus=bus, db_manager=db_mgr)
        assert module.view is not None
        qtbot.addWidget(module.view)

        menu_actions = module.get_menu_actions()
        assert set(menu_actions.keys()) == {"File", "Tools", "View"}

        file_labels = [a.text() for a in menu_actions["File"]]
        assert file_labels == [
            "Reload Catalog",
            "Open User Catalog Folder",
            "Export as SlotForge part...",
            "Export as PDF...",
        ]

        tools_labels = [a.text() for a in menu_actions["Tools"]]
        assert tools_labels == ["Validate Schema"]

        view_labels = [a.text() for a in menu_actions["View"]]
        assert view_labels == ["Technical Specifications"]
    finally:
        module.teardown()
        db_mgr.close_all()


def test_main_window_injects_and_cleans_up_parts_manager_menus(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """MainWindow injects File/Tools actions for parts_manager and removes them on switch."""
    assert isolated_runtime_root.name == ".slotforge"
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
    window.register_loaded_modules()
    window.show()

    try:
        file_menu = window._menus["File"]
        tools_menu = window._menus["Tools"]

        # On dashboard: base File and Tools menus only
        base_file_texts = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        base_tools_texts = [a.text() for a in tools_menu.actions() if not a.isSeparator()]
        assert "Reload Catalog" not in base_file_texts
        assert "Export as SlotForge part..." not in base_file_texts
        assert "Export as PDF..." not in base_file_texts
        assert "Validate Schema" not in base_tools_texts

        # Switch to parts_manager -> File and Tools actions injected
        assert window.switch_to_module("parts_manager") is True
        pm_file_texts = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        pm_tools_texts = [a.text() for a in tools_menu.actions() if not a.isSeparator()]

        assert "Reload Catalog" in pm_file_texts
        assert "Open User Catalog Folder" in pm_file_texts
        assert "Export as SlotForge part..." in pm_file_texts
        assert "Export as PDF..." in pm_file_texts
        # Exit stays at the very bottom of File menu
        assert pm_file_texts[-1] == "Exit"
        assert "Validate Schema" in pm_tools_texts

        # Switch back to dashboard -> File and Tools return to base shell state
        assert window.switch_to_module("dashboard") is True
        after_file_texts = [a.text() for a in file_menu.actions() if not a.isSeparator()]
        after_tools_texts = [a.text() for a in tools_menu.actions() if not a.isSeparator()]
        assert after_file_texts == base_file_texts
        assert after_tools_texts == base_tools_texts
    finally:
        window.close()
