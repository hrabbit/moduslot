"""Integration tests for dynamic modular widget discovery in DashboardView."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget
from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from modules.parts_manager.module import PartsCatalogSummaryCard, PartsManagerModule
from slotforge.core.config import ConfigManager
from slotforge.core.i18n import I18nManager
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from slotforge.modules.loader import ModuleManager, _LoadedEntry
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService


class _CustomWidgetModule(BaseModule):
    def __init__(self, metadata: ModuleMetadata, label_text: str) -> None:
        super().__init__(metadata)
        self._label_text = label_text

    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)

    def get_dashboard_widget(self) -> QWidget | None:
        return QLabel(self._label_text)


class _NoWidgetModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)


class _BrokenWidgetModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)

    def get_dashboard_widget(self) -> QWidget | None:
        msg = "boom"
        raise RuntimeError(msg)


def _register_fake_loaded(manager: ModuleManager, module: BaseModule) -> None:
    """Insert an initialized module directly into ModuleManager._loaded for fast UI tests."""
    from PySide6.QtCore import QThread

    module.state = ModuleState.ENABLED
    assert module.engine is not None
    assert module.view is not None
    manager._loaded[module.metadata.id] = _LoadedEntry(
        module=module,
        engine=module.engine,
        view=module.view,
        thread=QThread(),
    )


def test_dashboard_discovers_and_mounts_bundled_module_widgets(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView dynamically mounts cards from active bundled modules (parts_manager)."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    i18n = I18nManager()

    parts_mod = PartsManagerModule(
        ModuleMetadata(id="parts_manager", name="Parts Manager", version="1.0.0")
    )
    parts_mod.set_module_manager(mod_mgr)
    parts_mod.initialize(event_bus=bus, db_manager=db_mgr)
    _register_fake_loaded(mod_mgr, parts_mod)

    dash_engine = DashboardEngine(mqtt_service=mqtt_svc)
    dash_engine.initialize(db_conn=None, event_bus=bus)
    view = DashboardView(
        engine=dash_engine,
        event_bus=bus,
        i18n=i18n,
        module_manager=mod_mgr,
        mqtt_service=mqtt_svc,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(view)

    assert view.get_mounted_module_ids() == ["parts_manager"]

    parts_card = view.get_mounted_widget("parts_manager")
    assert isinstance(parts_card, PartsCatalogSummaryCard)

    # Quick-launch button emits active_module_changed
    switches: list[str] = []
    bus.active_module_changed.connect(switches.append)
    qtbot.mouseClick(parts_card.browse_button, Qt.MouseButton.LeftButton)
    assert switches == ["parts_manager"]

    # Cleanup
    view.cleanup()
    dash_engine.teardown()
    parts_mod.teardown()
    db_mgr.close_all()


def test_dashboard_excludes_disabled_unloaded_none_and_broken_modules(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Disabling a module in Preferences removes its card; None/broken/self are handled safely."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    i18n = I18nManager()

    alpha = _CustomWidgetModule(
        ModuleMetadata(id="alpha", name="Alpha", version="1.0.0"),
        "Alpha Telemetry",
    )
    beta = _CustomWidgetModule(
        ModuleMetadata(id="beta", name="Beta", version="1.0.0"),
        "Beta Telemetry",
    )
    silent = _NoWidgetModule(ModuleMetadata(id="silent", name="Silent", version="1.0.0"))
    broken = _BrokenWidgetModule(ModuleMetadata(id="broken", name="Broken", version="1.0.0"))
    self_dash = _CustomWidgetModule(
        ModuleMetadata(id="dashboard", name="Dashboard", version="1.0.0"),
        "Should Not Recurse",
    )

    for mod in (alpha, beta, silent, broken, self_dash):
        mod.initialize(event_bus=bus, db_manager=db_mgr)
        _register_fake_loaded(mod_mgr, mod)

    dash_engine = DashboardEngine(mqtt_service=mqtt_svc)
    dash_engine.initialize(db_conn=None, event_bus=bus)
    view = DashboardView(
        engine=dash_engine,
        event_bus=bus,
        i18n=i18n,
        module_manager=mod_mgr,
        mqtt_service=mqtt_svc,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(view)

    # Only alpha and beta mount; dashboard (self), silent (None), and broken (raises) are skipped
    assert view.get_mounted_module_ids() == ["alpha", "beta"]
    assert "dashboard" not in view.module_cards

    # Disable beta via ConfigManager + EventBus.preferences_updated -> beta card disappears
    cfg = cfg_mgr.load_config()
    cfg["modules"] = {"enabled_order": ["alpha"], "disabled": ["beta"]}
    cfg_mgr.save_config(cfg)
    bus.preferences_updated.emit(cfg)

    assert view.get_mounted_module_ids() == ["alpha"]
    assert view.get_mounted_widget("beta") is None

    # Re-enable beta and reorder -> beta appears before alpha
    cfg["modules"] = {"enabled_order": ["beta", "alpha"], "disabled": []}
    cfg_mgr.save_config(cfg)
    bus.module_order_changed.emit(["beta", "alpha"])
    assert view.get_mounted_module_ids() == ["beta", "alpha"]

    # Module unloaded signal removes card
    mod_mgr._loaded.pop("alpha")
    mod_mgr.module_unloaded.emit("alpha")
    assert view.get_mounted_module_ids() == ["beta"]

    view.cleanup()
    dash_engine.teardown()
    for mod in (alpha, beta, silent, broken, self_dash):
        mod.teardown()
    db_mgr.close_all()
