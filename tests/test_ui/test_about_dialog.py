"""UI tests for AboutDialog (GPLv3 Appropriate Legal Notices) and Help -> About ModuSlot."""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pytestqt.qtbot import QtBot

from moduslot import __version__
from moduslot.core.theme import get_theme_manager
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.about_dialog import AboutDialog, get_app_version, load_copyright_line
from moduslot.ui.main_window import MainWindow

_HELP_MODULE_SOURCE = """
from PySide6.QtGui import QAction
from moduslot.modules.base import BaseEngine, BaseModule, BaseView

class _Eng(BaseEngine):
    pass

class _View(BaseView):
    pass

class HelpMod(BaseModule):
    def create_engine(self):
        return _Eng()

    def create_view(self, _engine):
        return _View()

    def get_menu_actions(self, parent=None):
        return {{"Help": [QAction("{guide_label}", parent)]}}
"""


def _write_help_module(modules_dir: Path, mod_id: str, name: str) -> None:
    mod_dir = modules_dir / mod_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": mod_id,
        "name": name,
        "version": "1.0.0",
        "entry_point": "plugin:HelpMod",
        "dependencies": {},
    }
    (mod_dir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    (mod_dir / "plugin.py").write_text(
        _HELP_MODULE_SOURCE.format(guide_label=f"{name} Guide"),
        encoding="utf-8",
    )


def test_about_dialog_displays_gplv3_notices_and_license_viewer(
    qtbot: QtBot, monkeypatch: Any
) -> None:
    """AboutDialog renders version, GPLv3 legal notices, expandable license viewer, and closes."""
    monkeypatch.setattr(
        importlib.metadata,
        "version",
        lambda _name: (_ for _ in ()).throw(importlib.metadata.PackageNotFoundError("moduslot")),
    )
    assert get_app_version() == __version__
    assert "Copyright" in load_copyright_line()

    theme_mgr = get_theme_manager()
    dialog = AboutDialog(theme_manager=theme_mgr)
    qtbot.addWidget(dialog)
    dialog.show()

    assert dialog.windowTitle() == "About ModuSlot"
    notice = dialog.legal_notice_label.text()
    assert f"ModuSlot v{__version__}" in notice
    assert "Copyright" in notice
    assert "ABSOLUTELY NO WARRANTY" in notice
    assert "GNU General Public License, version 3" in notice
    assert "https://www.gnu.org/licenses/gpl-3.0.html" in notice

    assert dialog.license_tabs.isVisible() is False
    assert dialog.btn_toggle_license.text() == "Show License Exception"
    assert "_" not in dialog.btn_toggle_license.text()
    assert "&" not in dialog.btn_toggle_license.text()

    dialog.btn_toggle_license.click()
    assert dialog.license_tabs.isVisible() is True
    assert dialog.btn_toggle_license.text() == "Hide License Exception"
    assert "_" not in dialog.btn_toggle_license.text()
    assert "&" not in dialog.btn_toggle_license.text()
    assert "GNU GENERAL PUBLIC LICENSE" in dialog.license_viewer.toPlainText()
    assert "ModuSlot Module Interface Exception" in dialog.exception_viewer.toPlainText()

    dialog.btn_toggle_license.click()
    assert dialog.license_tabs.isVisible() is False
    assert dialog.btn_toggle_license.text() == "Show License Exception"

    theme_mgr.theme_changed.emit("Modern", "Dark")

    dialog.btn_close.click()
    assert dialog.result() == AboutDialog.DialogCode.Accepted


def test_main_window_help_menu_preserves_about_action_across_module_switches(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Help -> About ModuSlot remains intact before and after switching modules."""
    modules_dir = isolated_runtime_root / "modules"
    _write_help_module(modules_dir, "mod_a", "Alpha")
    _write_help_module(modules_dir, "mod_b", "Beta")

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[modules_dir])
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("mod_a") is True
    assert mod_mgr.load_module("mod_b") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()

    help_menu = window._menus["Help"]
    assert window.about_action in help_menu.actions()
    assert window.about_action.text() == "About ModuSlot"

    # Switch between modules that inject custom Help actions and confirm About ModuSlot persists
    window.switch_to_module("mod_a")
    assert window.about_action in help_menu.actions()
    window.switch_to_module("mod_b")
    assert window.about_action in help_menu.actions()

    with patch.object(
        AboutDialog, "exec", return_value=AboutDialog.DialogCode.Accepted
    ) as mock_exec:
        window.about_action.trigger()
        mock_exec.assert_called_once()

    window.close()
