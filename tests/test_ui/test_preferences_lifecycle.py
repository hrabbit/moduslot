"""Lifecycle and Shiboken C++ ownership tests for PreferencesDialog."""

from __future__ import annotations

from pathlib import Path

import shiboken6
from PySide6.QtWidgets import QLabel, QWidget
from pytestqt.qtbot import QtBot

from modules.scalextric_arc_pro.module import ScalextricArcProModule
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from slotforge.core import paths
from slotforge.core.config import ConfigManager
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from slotforge.modules.loader import ModuleManager, _LoadedEntry
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.preferences.dialog import PreferencesDialog


class _FactoryPrefWidget(QLabel):
    """Freshly instantiated preference widget tracking save calls."""

    def __init__(self, text: str, save_log: list[str], parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._save_log = save_log

    def save_settings(self) -> None:
        self._save_log.append(self.text())


class _FactoryModule(BaseModule):
    """Module implementing the preferred ``create_preferences_widget(parent=...)`` factory."""

    def __init__(self, metadata: ModuleMetadata, save_log: list[str]) -> None:
        super().__init__(metadata)
        self._save_log = save_log
        self.created_count = 0

    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)

    def create_preferences_widget(self, parent: QWidget | None = None) -> QWidget:
        self.created_count += 1
        return _FactoryPrefWidget(
            f"factory-{self.created_count}",
            self._save_log,
            parent=parent,
        )


class _StaleWidgetModule(BaseModule):
    """Legacy misbehaving module that returns a deleted C++ widget."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)
        self._widget: QLabel | None = None

    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)

    def get_preferences_widget(self) -> QWidget:
        if self._widget is None:
            self._widget = QLabel("stale")
            shiboken6.delete(self._widget)
        return self._widget


def _register_loaded(manager: ModuleManager, module: BaseModule) -> None:
    from PySide6.QtCore import QThread

    assert module.engine is not None
    manager._loaded[module.metadata.id] = _LoadedEntry(
        module=module,
        engine=module.engine,
        view=module.view,
        thread=QThread(),
    )


def test_reopening_preferences_dialog_after_destruction_avoids_shiboken_crash(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Opening, accepting, destroying, and reopening PreferencesDialog succeeds without crash."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    event_bus = EventBus()
    db_manager = DatabaseManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    module_manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[],
    )

    save_log: list[str] = []
    factory_meta = ModuleMetadata(id="factory_mod", name="Factory Mod", version="1.0.0")
    factory_mod = _FactoryModule(factory_meta, save_log)
    factory_mod.initialize(event_bus=event_bus, db_manager=db_manager)
    _register_loaded(module_manager, factory_mod)

    arc_meta = ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        has_view=False,
    )
    arc_mod = ScalextricArcProModule(arc_meta)
    arc_mod.initialize(event_bus=event_bus, db_manager=db_manager)
    _register_loaded(module_manager, arc_mod)

    # First dialog lifecycle
    dialog1 = PreferencesDialog(
        config_manager=config_manager,
        event_bus=event_bus,
        module_manager=module_manager,
    )
    assert "factory_mod" in dialog1.active_module_ids
    assert "scalextric_arc_pro" in dialog1.active_module_ids
    assert dialog1.select_module_page("scalextric_arc_pro") is True
    first_arc_widget = dialog1.stacked_widget.currentWidget()
    assert isinstance(first_arc_widget, ArcProPreferencesWidget)
    first_arc_widget.autostart_checkbox.setChecked(True)

    # Accept dialog directly -> save_settings() must be invoked on active module tabs
    dialog1.accept()
    assert save_log == ["factory-1"]
    assert arc_mod.engine is not None
    assert arc_mod.engine.is_autostart_enabled() is True

    # Simulate Qt destroying the closed modal dialog and its child QStackedWidget pages
    shiboken6.delete(dialog1)
    assert shiboken6.isValid(first_arc_widget) is False

    # Second dialog lifecycle: must instantiate fresh widgets without Shiboken RuntimeError
    dialog2 = PreferencesDialog(
        config_manager=config_manager,
        event_bus=event_bus,
        module_manager=module_manager,
    )
    qtbot.addWidget(dialog2)
    assert "factory_mod" in dialog2.active_module_ids
    assert "scalextric_arc_pro" in dialog2.active_module_ids
    assert factory_mod.created_count == 2

    assert dialog2.select_module_page("scalextric_arc_pro") is True
    second_arc_widget = dialog2.stacked_widget.currentWidget()
    assert isinstance(second_arc_widget, ArcProPreferencesWidget)
    assert shiboken6.isValid(second_arc_widget) is True
    assert second_arc_widget.autostart_checkbox.isChecked() is True

    # Clicking OK should call save_settings() exactly once (not twice via apply + accept)
    dialog2.ok_button.click()
    assert save_log == ["factory-1", "factory-2"]

    arc_mod.teardown()
    factory_mod.teardown()
    db_manager.close_all()


def test_preferences_dialog_skips_deleted_legacy_widget_and_handles_reject(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """PreferencesDialog safely skips modules returning deleted C++ widgets."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    event_bus = EventBus()
    db_manager = DatabaseManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    module_manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[],
    )

    stale_meta = ModuleMetadata(id="stale_mod", name="Stale Mod", version="1.0.0")
    stale_mod = _StaleWidgetModule(stale_meta)
    stale_mod.initialize(event_bus=event_bus, db_manager=db_manager)
    _register_loaded(module_manager, stale_mod)

    dialog = PreferencesDialog(
        config_manager=config_manager,
        event_bus=event_bus,
        module_manager=module_manager,
    )
    qtbot.addWidget(dialog)
    assert "stale_mod" not in dialog.active_module_ids

    dialog.reject()
    assert dialog.active_module_ids == []

    stale_mod.teardown()
    db_manager.close_all()
