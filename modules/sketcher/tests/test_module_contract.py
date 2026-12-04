"""Regression tests for the Sketcher shell dock contract and MainWindow unpack guards."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.module import SketcherModule
from moduslot.__main__ import bootstrap_application
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


def _make_sketcher_metadata() -> ModuleMetadata:
    return ModuleMetadata(
        id="sketcher",
        name="Sketcher",
        version="1.0.0",
        description="Sketcher",
        author="ModuSlot Team",
        icon="edit-3",
        entry_point="modules.sketcher.module:SketcherModule",
        dependencies=["parts_manager", "spaces"],
    )


def test_sketcher_get_dock_panel_contract_initialized_and_uninitialized(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """get_dock_panel() returns ('', None) before init and ('Track Generator', QWidget) after."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    mod = SketcherModule(_make_sketcher_metadata())

    # Uninitialized safety
    assert mod.get_dock_widget() is None
    uninit_spec = mod.get_dock_panel()
    assert isinstance(uninit_spec, tuple)
    assert uninit_spec == ("", None)

    # Initialized contract
    bus = EventBus()
    db_mgr = DatabaseManager()
    pm = PartsManagerEngine()
    pm.reload_catalog()
    mod.initialize(event_bus=bus, db_manager=db_mgr, parts_engine=pm)

    dock_spec = mod.get_dock_panel()
    assert isinstance(dock_spec, tuple)
    assert len(dock_spec) == 2
    title, widget = dock_spec
    assert isinstance(title, str)
    assert title == "Track Generator"
    assert isinstance(widget, QWidget)
    assert isinstance(widget, SketcherPropertiesDock)

    view = mod.get_view()
    if view is not None:
        qtbot.addWidget(view)
    mod.teardown()


def test_mainwindow_activates_sketcher_without_unpack_error(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Switching to Sketcher in MainWindow mounts Track Generator dock with zero TypeError."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    _app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    try:
        switched = window.set_active_module("sketcher")
        assert switched is True
        assert window.active_module_id == "sketcher"
        assert window.module_dock.windowTitle() == "Track Generator"
        assert isinstance(window.module_dock.widget(), SketcherPropertiesDock)
    finally:
        window.close()


def test_mainwindow_defensive_dock_unpack_guard_handles_bare_widget(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """MainWindow gracefully mounts a module returning a bare QWidget instead of crashing."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    _app, window = bootstrap_application([], no_mqtt=True)
    qtbot.addWidget(window)
    window.show()

    class _BareDockModule(BaseModule):
        def __init__(self, metadata: ModuleMetadata) -> None:
            super().__init__(metadata)
            self._panel = QWidget()
            self._panel.setWindowTitle("Bare Panel")

        @override
        def create_engine(self) -> BaseEngine:
            return BaseEngine()

        @override
        def create_view(self, engine: BaseEngine) -> BaseView:
            return BaseView(engine=engine)

        def get_dock_panel(self) -> Any:
            return self._panel

    try:
        meta = ModuleMetadata(
            id="bare_dock_mod",
            name="Bare Dock",
            version="1.0.0",
            description="Test",
            author="Test",
            icon="dashboard",
            entry_point="test:Bare",
        )
        mod = _BareDockModule(meta)
        mod.initialize(event_bus=window._event_bus, db_manager=DatabaseManager())
        orig_get_module = window._module_manager.get_module
        monkeypatch.setattr(
            window._module_manager,
            "get_module",
            lambda mid: mod if mid == "bare_dock_mod" else orig_get_module(mid),
        )
        view = mod.get_view()
        assert view is not None
        window._update_module_dock("bare_dock_mod", view)
        assert window.module_dock.windowTitle() == "Bare Panel"
        assert window.module_dock.widget() is mod._panel
        mod.teardown()
    finally:
        window.close()
