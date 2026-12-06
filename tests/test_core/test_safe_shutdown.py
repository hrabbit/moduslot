"""Regression tests for safe shutdown with iosimulator and faulty module teardown (Task 130)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import QThread

from modules.iosimulator.module import IoSimulatorModule
from modules.iosimulator.service import IO_COMMAND_WILDCARD
from moduslot.core import paths
from moduslot.core.app import perform_safe_shutdown
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.modules.loader import ModuleManager, _LoadedEntry
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class _FaultyEngine(BaseEngine):
    def teardown(self) -> None:
        raise RuntimeError("boom during teardown")


class _HealthyEngine(BaseEngine):
    def __init__(self) -> None:
        super().__init__()
        self.torndown = False

    def teardown(self) -> None:
        self.torndown = True


class _DummyModule(BaseModule):
    def __init__(self, module_id: str, engine: BaseEngine) -> None:
        super().__init__(
            ModuleMetadata(
                id=module_id,
                name=module_id,
                version="1.0.0",
                api_version="1.0.0",
                has_view=False,
            )
        )
        self._custom_engine = engine

    def create_engine(self) -> BaseEngine:
        return self._custom_engine

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        del engine
        return None


def test_safe_shutdown_with_iosimulator_unsubscribes_and_stops_mqtt(tmp_path: Path) -> None:
    """perform_safe_shutdown() with iosimulator active unsubscribes cleanly and stops MQTT."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    fake_client = MagicMock()
    mqtt._client = fake_client
    mqtt._set_status("connected")

    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    meta = ModuleMetadata(
        id="iosimulator",
        name="IO Simulator",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
    )
    sim_mod = IoSimulatorModule(meta, mqtt_service=mqtt)
    sim_mod.initialize(bus, db_mgr)
    assert sim_mod.engine is not None

    thread = QThread()
    mod_mgr._loaded["iosimulator"] = _LoadedEntry(
        module=sim_mod,
        engine=sim_mod.engine,
        view=None,
        thread=thread,
    )

    try:
        perform_safe_shutdown(
            module_manager=mod_mgr,
            mqtt_service=mqtt,
            db_manager=db_mgr,
        )
        fake_client.unsubscribe.assert_called_with(IO_COMMAND_WILDCARD)
        assert mqtt.status == "disconnected"
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_safe_shutdown_isolates_faulty_module_teardown(tmp_path: Path) -> None:
    """If one module raises in teardown(), remaining modules and MqttService still shut down."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MagicMock(spec=MqttService)

    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    healthy_engine = _HealthyEngine()
    faulty_engine = _FaultyEngine()

    mod_mgr._loaded["healthy"] = _LoadedEntry(
        module=_DummyModule("healthy", healthy_engine),
        engine=healthy_engine,
        view=None,
        thread=QThread(),
    )
    mod_mgr._loaded["faulty"] = _LoadedEntry(
        module=_DummyModule("faulty", faulty_engine),
        engine=faulty_engine,
        view=None,
        thread=QThread(),
    )

    try:
        perform_safe_shutdown(
            module_manager=mod_mgr,
            mqtt_service=mqtt,
            db_manager=db_mgr,
        )
        assert healthy_engine.torndown is True
        mqtt.stop.assert_called_once()
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
