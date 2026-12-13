"""Tests for per-module Dashboard Widget visibility preferences and live Dashboard refresh."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QWidget
from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from modules.inventory.module import InventoryModule
from modules.parts_manager.module import PartsManagerModule
from modules.sketcher.module import SketcherModule
from modules.spaces.module import SpacesModule
from modules.track_designer.module import TrackDesignerModule
from moduslot.core import paths
from moduslot.core.config import ConfigManager, get_config_manager, reset_config_manager
from moduslot.modules.base import (
    BaseEngine,
    BaseModule,
    BaseView,
    ModuleMetadata,
    set_dashboard_widget_visible,
)
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class _ToggleableEngine(BaseEngine):
    pass


class _ToggleableView(BaseView):
    pass


class _ToggleableModule(BaseModule):
    def __init__(self, mod_id: str, config_manager: ConfigManager) -> None:
        super().__init__(ModuleMetadata(id=mod_id, name=mod_id.title(), version="1.0.0"))
        self._config_manager = config_manager

    def create_engine(self) -> BaseEngine:
        return _ToggleableEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return _ToggleableView(engine=engine)

    def get_dashboard_widget(self) -> QWidget | None:
        if not self.is_dashboard_widget_visible():
            return None
        return QLabel(f"{self.get_id()} card")


def test_base_module_is_dashboard_widget_visible_defaults_and_keys(tmp_path: Path) -> None:
    """is_dashboard_widget_visible defaults to True and honors both section and dotted keys."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()
    mod = _ToggleableModule("demo_mod", cfg)

    assert mod.is_dashboard_widget_visible() is True

    # Dotted modules.<id>.show_dashboard_widget key
    cfg.set("modules", "demo_mod.show_dashboard_widget", False)
    assert mod.is_dashboard_widget_visible() is False
    cfg.set("modules", "demo_mod.show_dashboard_widget", True)
    assert mod.is_dashboard_widget_visible() is True

    # Canonical module_settings.<id>.show_dashboard_widget via helper
    assert set_dashboard_widget_visible("demo_mod", False, config_manager=cfg) is True
    assert mod.is_dashboard_widget_visible() is False
    assert set_dashboard_widget_visible("demo_mod", True, config_manager=cfg) is True
    assert mod.is_dashboard_widget_visible() is True


def test_dashboard_live_refresh_on_dashboard_changed_signal(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DashboardView hides/restores module cards immediately when dashboard_changed emits."""
    assert isolated_runtime_root.name == ".moduslot"
    reset_config_manager()
    cfg = get_config_manager()
    cfg.load_config()

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)

    toggle_mod = _ToggleableModule("toggle_mod", cfg)
    toggle_mod.initialize(event_bus=bus, db_manager=db_mgr)
    monkeypatch.setattr(mod_mgr, "get_all_modules", lambda: {"toggle_mod": toggle_mod})

    dash_engine = DashboardEngine()
    dash_view = DashboardView(
        engine=dash_engine,
        event_bus=bus,
        module_manager=mod_mgr,
        mqtt_service=mqtt,
        config_manager=cfg,
    )
    qtbot.addWidget(dash_view)

    assert "toggle_mod" in dash_view.get_mounted_module_ids()

    set_dashboard_widget_visible("toggle_mod", False, config_manager=cfg)
    bus.dashboard_changed.emit()
    assert "toggle_mod" not in dash_view.get_mounted_module_ids()

    set_dashboard_widget_visible("toggle_mod", True, config_manager=cfg)
    bus.dashboard_changed.emit()
    assert "toggle_mod" in dash_view.get_mounted_module_ids()

    db_mgr.close_all()


@pytest.mark.parametrize(
    ("module_id", "module_cls"),
    [
        ("parts_manager", PartsManagerModule),
        ("inventory", InventoryModule),
        ("spaces", SpacesModule),
        ("track_designer", TrackDesignerModule),
        ("sketcher", SketcherModule),
    ],
)
def test_builtin_module_dashboard_widget_preference_toggle(
    qtbot: QtBot,
    tmp_path: Path,
    module_id: str,
    module_cls: type[BaseModule],
) -> None:
    """Each module with a dashboard card exposes Show widget on Dashboard and toggles live."""
    paths.set_runtime_root(tmp_path)
    reset_config_manager()
    cfg = get_config_manager()
    cfg.load_config()

    bus = EventBus()
    db_mgr = DatabaseManager()
    refreshed: list[bool] = []
    bus.dashboard_changed.connect(lambda: refreshed.append(True))

    meta = ModuleMetadata(id=module_id, name=module_id.replace("_", " ").title(), version="1.0.0")
    mod = module_cls(meta)
    try:
        mod.initialize(event_bus=bus, db_manager=db_mgr)

        # Default: dashboard widget is visible
        initial_card = mod.get_dashboard_widget()
        assert isinstance(initial_card, QWidget)
        qtbot.addWidget(initial_card)

        prefs_fn = getattr(mod, "get_preferences_widget", None)
        assert callable(prefs_fn)
        prefs = prefs_fn()
        assert isinstance(prefs, QWidget)
        qtbot.addWidget(prefs)

        checkbox = getattr(prefs, "show_dashboard_checkbox", None)
        assert checkbox is not None
        assert checkbox.text() == "Show widget on Dashboard"
        assert checkbox.isChecked() is True

        # Uncheck -> save_settings persists False, emits dashboard_changed, hides card
        checkbox.setChecked(False)
        prefs.save_settings()
        assert len(refreshed) >= 1
        assert mod.is_dashboard_widget_visible() is False
        assert mod.get_dashboard_widget() is None

        # Re-check -> save_settings persists True, emits dashboard_changed, restores card
        count_before = len(refreshed)
        checkbox.setChecked(True)
        prefs.save_settings()
        assert len(refreshed) > count_before
        assert mod.is_dashboard_widget_visible() is True
        restored_card = mod.get_dashboard_widget()
        assert isinstance(restored_card, QWidget)
        qtbot.addWidget(restored_card)
    finally:
        mod.teardown()
        db_mgr.close_all()
        reset_config_manager()
        paths.set_runtime_root(None)
