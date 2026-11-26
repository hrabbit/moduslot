"""Zero-knowledge microkernel architecture and isolation compliance tests."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from pytestqt.qtbot import QtBot

from slotforge.__main__ import bootstrap_application
from slotforge.core.config import ConfigManager
from slotforge.core.i18n import I18nManager
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow
from slotforge.ui.preferences.dialog import PreferencesDialog

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE_SRC_DIR = REPO_ROOT / "src" / "slotforge"
DASHBOARD_DIR = REPO_ROOT / "modules" / "dashboard"

FORBIDDEN_NON_CORE_MODULE_IDS: tuple[str, ...] = (
    "parts_manager",
    "track_designer",
    "race_manager",
)

FORBIDDEN_CORE_I18N_PREFIXES: tuple[str, ...] = (
    "parts_manager.",
    "track_designer.",
    "race_manager.",
    "layers.",
    "surface_boundary.",
    "laps.",
)


def _scan_python_tree_for_forbidden_refs(
    root_dir: Path,
    forbidden_terms: tuple[str, ...],
) -> list[str]:
    """Inspect AST imports and string literals across ``root_dir`` for forbidden terms."""
    violations: list[str] = []
    for py_file in sorted(root_dir.rglob("*.py")):
        if "tests" in py_file.relative_to(root_dir).parts:
            continue
        rel_path = py_file.relative_to(REPO_ROOT)
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(rel_path))

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for term in forbidden_terms:
                        if term in alias.name:
                            violations.append(f"{rel_path}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module_name = node.module or ""
                for term in forbidden_terms:
                    if term in module_name:
                        violations.append(f"{rel_path}:{node.lineno} from {module_name}")
                    for alias in node.names:
                        if term in alias.name:
                            violations.append(
                                f"{rel_path}:{node.lineno} from {module_name} import {alias.name}"
                            )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for term in forbidden_terms:
                    if term in node.value:
                        violations.append(
                            f"{rel_path}:{node.lineno} string literal contains {term!r}"
                        )
    return violations


def test_core_shell_has_zero_non_core_module_references() -> None:
    """``src/slotforge/`` must contain zero imports or string literals for non-core modules."""
    violations = _scan_python_tree_for_forbidden_refs(
        CORE_SRC_DIR,
        FORBIDDEN_NON_CORE_MODULE_IDS,
    )
    assert violations == [], "Zero-knowledge violations in src/slotforge/:\n" + "\n".join(
        violations
    )


def test_dashboard_module_has_zero_external_module_references() -> None:
    """``modules/dashboard/`` must not import or reference non-core modules directly."""
    violations = _scan_python_tree_for_forbidden_refs(
        DASHBOARD_DIR,
        FORBIDDEN_NON_CORE_MODULE_IDS,
    )
    assert violations == [], "Coupling violations in modules/dashboard/:\n" + "\n".join(violations)


def test_core_i18n_catalogs_contain_only_shell_keys() -> None:
    """Core ``src/slotforge/assets/i18n/*.json`` files must exclude domain module keys."""
    i18n_dir = CORE_SRC_DIR / "assets" / "i18n"
    assert i18n_dir.is_dir()
    json_files = sorted(i18n_dir.glob("*.json"))
    assert json_files

    bad_keys: list[str] = []
    for json_file in json_files:
        catalog = json.loads(json_file.read_text(encoding="utf-8"))
        for key in catalog:
            for prefix in FORBIDDEN_CORE_I18N_PREFIXES:
                if key.startswith(prefix):
                    bad_keys.append(f"{json_file.name}: {key}")
    assert bad_keys == []


def test_headless_boot_with_empty_module_directory(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Shell boots, renders View menu and toolbar, and opens Preferences with zero modules."""
    del isolated_runtime_root
    empty_modules_dir = tmp_path / "empty_modules"
    empty_modules_dir.mkdir()

    _app, window = bootstrap_application(
        argv=["slotforge"],
        no_mqtt=True,
        search_dirs=[empty_modules_dir],
    )
    qtbot.addWidget(window)
    window.show()

    try:
        assert window.active_module_id is None
        assert window.nav_sidebar.module_ids == []
        assert window.button_bar.action_count == 0
        view_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert view_texts == ["Toolbar", "Status Bar", "Fullscreen", "Message Inspector"]

        dialog = PreferencesDialog(
            config_manager=window._config_manager,
            theme_manager=window._theme_manager,
            i18n=window._i18n,
            event_bus=window._event_bus,
            module_manager=window._module_manager,
            nav_sidebar=window.nav_sidebar,
            parent=window,
        )
        qtbot.addWidget(dialog)
        dialog.show()
        assert dialog.modules_tab.module_list.count() == 0
        dialog.close()
    finally:
        window.close()


def test_headless_boot_with_dashboard_only(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Shell boots cleanly when only the core ``dashboard`` anchor module is present."""
    del isolated_runtime_root
    dashboard_only_dir = tmp_path / "dashboard_only"
    dashboard_only_dir.mkdir()
    (dashboard_only_dir / "dashboard").symlink_to(DASHBOARD_DIR, target_is_directory=True)

    _app, window = bootstrap_application(
        argv=["slotforge"],
        no_mqtt=True,
        search_dirs=[dashboard_only_dir],
    )
    qtbot.addWidget(window)
    window.show()

    try:
        assert window.active_module_id == "dashboard"
        assert window.nav_sidebar.module_ids == ["dashboard"]
        assert window.button_bar.action_count > 0
        assert window.module_dock.isHidden()

        view_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert view_texts == ["Toolbar", "Status Bar", "Fullscreen", "Message Inspector"]

        dialog = PreferencesDialog(
            config_manager=window._config_manager,
            theme_manager=window._theme_manager,
            i18n=window._i18n,
            event_bus=window._event_bus,
            module_manager=window._module_manager,
            nav_sidebar=window.nav_sidebar,
            parent=window,
        )
        qtbot.addWidget(dialog)
        dialog.show()
        assert dialog.modules_tab.module_list.count() == 0
        dialog.close()
    finally:
        window.close()


def test_dynamic_dock_widget_and_i18n_module_contracts(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Custom ``get_dock_widget()``, ``get_translations()``, and ``assets/i18n/`` work cleanly."""
    del isolated_runtime_root

    mod_dir = tmp_path / "plugins" / "alpha_plugin"
    assets_i18n = mod_dir / "assets" / "i18n"
    assets_i18n.mkdir(parents=True)
    (assets_i18n / "en.json").write_text(
        json.dumps({"alpha_plugin.title": "Alpha From Assets"}),
        encoding="utf-8",
    )
    (mod_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "alpha_plugin",
                "name": "Alpha Plugin",
                "version": "1.0.0",
                "entry_point": "module.py:AlphaPluginModule",
            }
        ),
        encoding="utf-8",
    )
    (mod_dir / "module.py").write_text(
        """
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QLabel

from slotforge.modules.base import BaseEngine, BaseModule, BaseView


class AlphaEngine(BaseEngine):
    pass


class AlphaView(BaseView):
    def __init__(self, engine: BaseEngine) -> None:
        super().__init__(engine=engine)
        self.sample_action = QAction("Alpha Action", self)


class AlphaPluginModule(BaseModule):
    def __init__(self, metadata) -> None:
        super().__init__(metadata)
        self._custom_dock: QDockWidget | None = None

    def create_engine(self) -> BaseEngine:
        return AlphaEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        self._custom_dock = QDockWidget("Alpha Inspector")
        self._custom_dock.setWidget(QLabel("Alpha Details", self._custom_dock))
        return AlphaView(engine)

    def get_dock_widget(self) -> tuple[str, QDockWidget, Qt.DockWidgetArea] | None:
        if self._custom_dock is None:
            return None
        return ("Alpha Inspector", self._custom_dock, Qt.DockWidgetArea.RightDockWidgetArea)

    def get_toolbar_actions(self):
        assert isinstance(self._view, AlphaView)
        return [self._view.sample_action]

    def get_translations(self, locale: str) -> dict[str, str]:
        if locale == "en":
            return {"alpha_plugin.dynamic": "Dynamic Alpha Label"}
        return {}

    def get_default_config(self) -> dict[str, object]:
        return {"enabled_feature": True}
""".lstrip(),
        encoding="utf-8",
    )

    beta_dir = tmp_path / "plugins" / "beta_plugin"
    beta_dir.mkdir(parents=True)
    (beta_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "beta_plugin",
                "name": "Beta Plugin",
                "version": "1.0.0",
                "entry_point": "module.py:BetaPluginModule",
            }
        ),
        encoding="utf-8",
    )
    (beta_dir / "module.py").write_text(
        """
from __future__ import annotations

from slotforge.modules.base import BaseEngine, BaseModule, BaseView


class BetaEngine(BaseEngine):
    pass


class BetaView(BaseView):
    pass


class BetaPluginModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return BetaEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BetaView(engine)
""".lstrip(),
        encoding="utf-8",
    )

    event_bus = EventBus()
    db_manager = DatabaseManager()
    mqtt_service = MqttService(event_bus=event_bus)
    i18n = I18nManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    module_manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        i18n=i18n,
        search_dirs=[tmp_path / "plugins"],
    )
    module_manager.discover_modules()
    loaded = module_manager.load_all()
    assert set(loaded) == {"alpha_plugin", "beta_plugin"}

    # Verify assets/i18n/ and get_translations() were both registered
    assert i18n.tr("alpha_plugin.title") == "Alpha From Assets"
    assert i18n.tr("alpha_plugin.dynamic") == "Dynamic Alpha Label"

    alpha_mod = module_manager.get_module("alpha_plugin")
    assert alpha_mod is not None
    assert alpha_mod.get_default_config() == {"enabled_feature": True}

    beta_mod = module_manager.get_module("beta_plugin")
    assert beta_mod is not None
    assert beta_mod.get_dock_widget() is None
    assert beta_mod.get_translations("en") == {}
    assert beta_mod.get_default_config() == {}

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        mqtt_service=mqtt_service,
        module_manager=module_manager,
        config_manager=config_manager,
        i18n=i18n,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()

    try:
        assert window.switch_to_module("alpha_plugin") is True
        view_texts = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert "Alpha Inspector" in view_texts
        assert window._active_custom_dock is not None
        assert not window._active_custom_dock.isHidden()

        # Toggle off via dynamic View -> Alpha Inspector action
        dock_action = next(a for a in window.view_menu.actions() if a.text() == "Alpha Inspector")
        dock_action.trigger()
        assert window._active_custom_dock.isHidden()
        dock_action.trigger()
        assert not window._active_custom_dock.isHidden()

        # Switching away unmounts custom dock and removes View -> Alpha Inspector
        assert window.switch_to_module("beta_plugin") is True
        view_texts_after = [a.text() for a in window.view_menu.actions() if not a.isSeparator()]
        assert "Alpha Inspector" not in view_texts_after
        assert window._active_custom_dock is None
        assert window.button_bar.action_count == 0
    finally:
        window.close()
        module_manager.teardown_all()
        assert i18n.tr("alpha_plugin.title") == "alpha_plugin.title"
