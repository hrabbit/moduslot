"""Unit and integration tests for moduslot.modules.base."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QThread
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from pytestqt.qtbot import QtBot

from moduslot.core import paths
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


class _SampleEngine(BaseEngine):
    """Concrete test engine verifying background QThread execution and signals."""

    def __init__(self) -> None:
        super().__init__()
        self.run_thread: QThread | None = None
        self.counter = 0

    def start(self) -> None:
        self.run_thread = QThread.currentThread()
        self.counter += 1
        super().start()
        self.status_updated.emit({"state": "running", "count": self.counter})


class _SampleView(BaseView):
    """Concrete test view verifying ribbon actions, dock widget, and dirty state."""

    def __init__(self, engine: BaseEngine | None = None) -> None:
        super().__init__(engine=engine)
        self._dirty = False
        self._action = QAction("Run", self)
        self._dock = QLabel("Properties")

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        return [self._action]

    def get_dock_widget(self) -> QWidget | None:
        return self._dock

    def mark_dirty(self, dirty: bool) -> None:
        self._dirty = dirty

    def is_dirty(self) -> bool:
        return self._dirty

    def save_document(self, path: Path) -> bool:
        path.write_text("saved-doc", encoding="utf-8")
        self._dirty = False
        return True

    def load_document(self, path: Path) -> bool:
        if not path.is_file():
            return False
        _ = path.read_text(encoding="utf-8")
        self._dirty = False
        return True


class _SampleModule(BaseModule):
    """Concrete BaseModule implementation for lifecycle testing."""

    def create_engine(self) -> BaseEngine:
        return _SampleEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return _SampleView(engine=engine)


def test_module_metadata_instantiation_and_validation() -> None:
    """ModuleMetadata stores fields and rejects empty required identifiers."""
    meta = ModuleMetadata(
        id="dashboard",
        name="Dashboard",
        version="1.0.0",
        description="Overview telemetry",
        author="ModuSlot",
        icon="dashboard.svg",
        entry_point="dashboard.module:DashboardModule",
        dependencies=["telemetry>=1.0.0"],
    )
    assert meta.id == "dashboard"
    assert meta.name == "Dashboard"
    assert meta.version == "1.0.0"
    assert meta.api_version == "1.0.0"
    assert meta.dependencies == {"telemetry": ">=1.0.0"}
    assert meta.soft_dependencies == {}

    with pytest.raises(ValueError, match="ModuleMetadata.id"):
        ModuleMetadata(id="   ", name="Name", version="1.0.0")
    with pytest.raises(ValueError, match="ModuleMetadata.name"):
        ModuleMetadata(id="mod", name="", version="1.0.0")
    with pytest.raises(ValueError, match="ModuleMetadata.version"):
        ModuleMetadata(id="mod", name="Name", version="  ")
    with pytest.raises(ValueError, match="ModuleMetadata.api_version"):
        ModuleMetadata(id="mod", name="Name", version="1.0.0", api_version="  ")


def test_module_state_enum_values() -> None:
    """ModuleState defines all required microkernel lifecycle states."""
    assert [s.name for s in ModuleState] == [
        "UNLOADED",
        "LOADED",
        "ENABLED",
        "DISABLED",
        "ERROR",
    ]


def test_base_engine_runs_in_worker_qthread_and_completes_lifecycle(
    qapp: QApplication,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """BaseEngine runs in a dedicated worker QThread and emits lifecycle signals."""
    assert qapp is not None
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    db_conn = db_manager.get_connection("worker_mod")
    bus = EventBus()

    engine = _SampleEngine()
    engine.initialize(db_conn=db_conn, event_bus=bus)
    assert engine.db_conn is db_conn
    assert engine.event_bus is bus

    worker_thread = QThread()
    engine.moveToThread(worker_thread)

    status_updates: list[dict[str, object]] = []
    errors: list[str] = []
    engine.status_updated.connect(status_updates.append)
    engine.error_occurred.connect(errors.append)

    worker_thread.started.connect(engine.start)
    with qtbot.waitSignal(engine.started, timeout=2000):
        worker_thread.start()

    assert engine.is_running is True
    assert engine.run_thread is worker_thread
    assert engine.run_thread is not QApplication.instance().thread()

    with qtbot.waitSignal(engine.error_occurred, timeout=1000):
        engine.error_occurred.emit("sensor timeout")
    assert errors == ["sensor timeout"]
    assert status_updates == [{"state": "running", "count": 1}]

    with qtbot.waitSignal(engine.stopped, timeout=1000):
        engine.stop()
    assert engine.is_running is False

    worker_thread.quit()
    worker_thread.wait(2000)

    engine.teardown()
    assert engine.db_conn is None
    assert engine.event_bus is None
    db_manager.close_all()


def test_base_view_defaults_and_non_destructive_tab_switching(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """BaseView defaults work cleanly and tab switches never stop or destroy engine state."""
    assert qapp is not None
    base_view = BaseView()
    assert base_view.engine is None
    assert base_view.get_ribbon_actions() == []
    assert base_view.get_dock_widget() is None
    assert base_view.is_dirty() is False
    assert base_view.save_document(tmp_path / "doc.json") is False
    assert base_view.load_document(tmp_path / "doc.json") is False

    engine = _SampleEngine()
    engine.start()
    base_view.engine = engine
    assert base_view.engine is engine

    sample_view = _SampleView(engine=engine)
    assert len(sample_view.get_ribbon_actions()) == 1
    assert isinstance(sample_view.get_dock_widget(), QLabel)

    sample_view.mark_dirty(True)
    assert sample_view.is_dirty() is True

    # Tab switching must be non-destructive even when dirty
    sample_view.on_activated()
    assert sample_view.is_active is True
    sample_view.on_deactivated()
    assert sample_view.is_active is False
    assert engine.is_running is True
    assert engine.counter == 1
    assert sample_view.is_dirty() is True

    doc_path = tmp_path / "workspace.sf"
    assert sample_view.load_document(doc_path) is False
    assert sample_view.save_document(doc_path) is True
    assert sample_view.is_dirty() is False
    assert sample_view.load_document(doc_path) is True

    engine.teardown()


def test_base_module_lifecycle_wiring_and_teardown(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """BaseModule wires DB + EventBus into engine/view and cleans up on teardown."""
    assert qapp is not None
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")

    meta = ModuleMetadata(id="sample_mod", name="Sample", version="0.1.0")
    module = _SampleModule(meta)
    assert module.state is ModuleState.UNLOADED
    assert module.engine is None
    assert module.view is None

    # Teardown while unloaded is a safe no-op
    module.teardown()
    assert module.state is ModuleState.UNLOADED

    bus = EventBus()
    db_manager = DatabaseManager()
    module.initialize(event_bus=bus, db_manager=db_manager)

    assert module.state is ModuleState.LOADED
    assert module.engine is not None
    assert module.view is not None
    assert module.view.engine is module.engine
    assert module.engine.event_bus is bus
    assert module.engine.db_conn is db_manager.get_connection("sample_mod")

    module.engine.start()
    module.state = ModuleState.ENABLED
    assert module.engine.is_running is True

    module.teardown()
    assert module.state is ModuleState.UNLOADED
    assert module.engine is None
    assert module.view is None
    db_manager.close_all()


def test_base_module_get_dock_panel_defaults_and_legacy_fallback(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """BaseModule.get_dock_panel supports default empty, legacy get_properties_pane, and view."""
    assert qapp is not None
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")

    class _NoDockModule(BaseModule):
        def create_engine(self) -> BaseEngine:
            return BaseEngine()

        def create_view(self, engine: BaseEngine) -> BaseView:
            return BaseView(engine=engine)

    class _LegacyPaneModule(BaseModule):
        def __init__(self, metadata: ModuleMetadata) -> None:
            super().__init__(metadata)
            self._legacy_widget = QLabel("Legacy Pane")

        def create_engine(self) -> BaseEngine:
            return BaseEngine()

        def create_view(self, engine: BaseEngine) -> BaseView:
            return BaseView(engine=engine)

        def get_properties_pane(self) -> QWidget:
            return self._legacy_widget

    bus = EventBus()
    db_manager = DatabaseManager()
    try:
        # Uninitialized module returns ("", None)
        no_dock = _NoDockModule(ModuleMetadata(id="no_dock", name="NoDock", version="1.0.0"))
        assert no_dock.get_dock_panel() == ("", None)
        assert no_dock.get_dashboard_widget() is None
        no_dock.initialize(event_bus=bus, db_manager=db_manager)
        assert no_dock.get_dock_panel() == ("", None)
        assert no_dock.get_dashboard_widget() is None

        # Legacy get_properties_pane() returns ("Properties", widget)
        legacy = _LegacyPaneModule(ModuleMetadata(id="legacy", name="Legacy", version="1.0.0"))
        title, widget = legacy.get_dock_panel()
        assert title == "Properties"
        assert widget is legacy._legacy_widget

        # Legacy BaseView.get_dock_widget() falls back to ("Properties", view_widget)
        sample = _SampleModule(ModuleMetadata(id="sample", name="Sample", version="1.0.0"))
        sample.initialize(event_bus=bus, db_manager=db_manager)
        s_title, s_widget = sample.get_dock_panel()
        assert s_title == "Properties"
        assert isinstance(s_widget, QLabel)
    finally:
        db_manager.close_all()
