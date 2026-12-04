"""Lifecycle, teardown, and re-enable tests for ScalextricArcProModule."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.module import ArcProModule, ScalextricArcProModule
from modules.scalextric_arc_pro.service import ArcProService
from modules.scalextric_arc_pro.status_bar_widget import LED_COLOR_GRAY, ArcProStatusBarWidget
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata, ModuleState
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService

_MODULE_DIR = Path(__file__).resolve().parents[1]


class _FakeBleakClient:
    """Async mock BleakClient tracking connect/disconnect transitions."""

    def __init__(self, mac_address: str) -> None:
        self.mac_address = mac_address
        self.connected = False
        self.disconnect_calls = 0

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False
        self.disconnect_calls += 1

    async def start_notify(self, _char_uuid: str, _callback: Any) -> None:
        return None


def _build_metadata() -> ModuleMetadata:
    return ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        entry_point="modules.scalextric_arc_pro.module:ScalextricArcProModule",
        has_view=False,
    )


def test_teardown_stops_ble_service_disconnects_devices_and_hides_status_widget(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Calling module.teardown() disconnects active BLE clients, joins threads, and hides pill."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    checker.check_adapter()

    created_clients: list[_FakeBleakClient] = []

    def _make_engine() -> ArcProEngine:
        def _client_factory(mac: str) -> _FakeBleakClient:
            client = _FakeBleakClient(mac)
            created_clients.append(client)
            return client

        mqtt_service = MqttService(event_bus=event_bus)
        mqtt_service._set_status("connected")
        ble_service = ArcProService(client_factory=_client_factory)
        return ArcProEngine(
            db_manager=db_manager,
            config_manager=config_manager,
            mqtt_service=mqtt_service,
            adapter_checker=checker,
            ble_service=ble_service,
        )

    module = ArcProModule(_build_metadata())
    monkeypatch.setattr(module, "create_engine", _make_engine)
    module.init(event_bus=event_bus, db_manager=db_manager)

    try:
        assert isinstance(module.engine, ArcProEngine)
        module.engine.repository.add_device("pb-1", "Main Powerbase", "AA:BB:CC:DD:EE:01", "2.0.0")
        module.engine.notify_devices_changed()

        status_widget = module.get_status_bar_widgets()[0]
        assert isinstance(status_widget, ArcProStatusBarWidget)
        qtbot.addWidget(status_widget)
        status_widget.show()
        assert status_widget.isVisible() is True

        module.start_service()
        qtbot.waitUntil(
            lambda: module.is_service_running() and status_widget.led_state == "connected",
            timeout=3000,
        )
        assert len(created_clients) == 1
        assert created_clients[0].connected is True
        ble_thread = module.engine.ble_service
        assert ble_thread.isRunning() is True

        # Teardown must stop BLE service, disconnect active device, join thread, and hide pill
        module.teardown()

        assert ble_thread.isRunning() is False
        assert created_clients[0].connected is False
        assert created_clients[0].disconnect_calls == 1
        assert module.is_service_running() is False
        assert module.state == ModuleState.UNLOADED
        assert status_widget.isVisible() is False
        assert status_widget.led_state == "offline"
        assert status_widget.led_color == LED_COLOR_GRAY
    finally:
        if module.is_service_running():
            module.teardown()
        db_manager.close_all()


def test_deactivate_and_reinitialize_clean_restart(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """deactivate() tears down cleanly and subsequent initialize() restarts BLE operations."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    checker.check_adapter()

    created_clients: list[_FakeBleakClient] = []

    def _make_engine() -> ArcProEngine:
        def _client_factory(mac: str) -> _FakeBleakClient:
            client = _FakeBleakClient(mac)
            created_clients.append(client)
            return client

        mqtt_service = MqttService(event_bus=event_bus)
        mqtt_service._set_status("connected")
        return ArcProEngine(
            db_manager=db_manager,
            config_manager=config_manager,
            mqtt_service=mqtt_service,
            adapter_checker=checker,
            ble_service=ArcProService(client_factory=_client_factory),
        )

    module = ScalextricArcProModule(_build_metadata())
    monkeypatch.setattr(module, "create_engine", _make_engine)
    module.initialize(event_bus=event_bus, db_manager=db_manager)

    try:
        assert isinstance(module.engine, ArcProEngine)
        module.engine.repository.add_device("pb-1", "Track 1", "AA:BB:CC:DD:EE:02", "2.1.0")
        module.engine.notify_devices_changed()

        status_widget = module.get_status_bar_widgets()[0]
        assert isinstance(status_widget, ArcProStatusBarWidget)
        qtbot.addWidget(status_widget)
        status_widget.show()

        module.start_service()
        qtbot.waitUntil(
            lambda: module.is_service_running() and status_widget.led_state == "connected",
            timeout=3000,
        )
        assert len(created_clients) == 1
        assert created_clients[0].connected is True

        # Deactivate triggers immediate teardown
        module.deactivate()
        assert module.is_service_running() is False
        assert created_clients[0].connected is False
        assert status_widget.isVisible() is False
        assert status_widget.led_state == "offline"

        # Re-initialize reuses the valid status bar widget and can reconnect cleanly
        module.initialize(event_bus=event_bus, db_manager=db_manager)
        assert module.state == ModuleState.LOADED
        assert module.get_status_bar_widgets()[0] is status_widget
        status_widget.show()

        module.start_service()
        qtbot.waitUntil(
            lambda: module.is_service_running() and status_widget.led_state == "connected",
            timeout=3000,
        )
        assert len(created_clients) == 2
        assert created_clients[1].connected is True
        assert status_widget.isVisible() is True
    finally:
        module.teardown()
        db_manager.close_all()


def test_module_manager_set_module_enabled_transitions_and_signals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ModuleManager.set_module_enabled() handles enable/disable teardown, init, and signals."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[_MODULE_DIR.parent],
    )
    manager.discover_modules()
    assert manager.load_module("scalextric_arc_pro") is True

    state_events: list[tuple[str, ModuleState]] = []
    manager.module_state_changed.connect(lambda mod_id, state: state_events.append((mod_id, state)))

    try:
        loaded_mod = manager.get_module("scalextric_arc_pro")
        assert isinstance(loaded_mod, ScalextricArcProModule)
        assert loaded_mod.state == ModuleState.ENABLED
        assert "scalextric_arc_pro" in manager.get_enabled_module_ids()

        # Unknown module returns False
        assert manager.set_module_enabled("nonexistent_module", False) is False
        # Redundant enable on already-enabled module returns False
        assert manager.set_module_enabled("scalextric_arc_pro", True) is False

        # Start BLE service (via stop() alias check as well) before disabling
        assert isinstance(loaded_mod.engine, ArcProEngine)
        loaded_mod.engine.ble_service.start()
        loaded_mod.engine.ble_service.wait_until_ready(timeout=1.0)
        assert loaded_mod.is_service_running() is True

        # Disable module -> stops BLE service, tears down, transitions to DISABLED, emits signal
        assert manager.set_module_enabled("scalextric_arc_pro", False) is True
        assert loaded_mod.state == ModuleState.DISABLED
        assert loaded_mod.is_service_running() is False
        assert "scalextric_arc_pro" not in manager.get_enabled_module_ids()
        assert state_events[-1] == ("scalextric_arc_pro", ModuleState.DISABLED)

        # Redundant disable returns False
        assert manager.set_module_enabled("scalextric_arc_pro", False) is False

        # Re-enable module -> re-initializes engine, restarts worker QThread, transitions to ENABLED
        assert manager.set_module_enabled("scalextric_arc_pro", True) is True
        assert loaded_mod.state == ModuleState.ENABLED
        assert loaded_mod.engine is not None
        assert "scalextric_arc_pro" in manager.get_enabled_module_ids()
        assert state_events[-1] == ("scalextric_arc_pro", ModuleState.ENABLED)

        # Direct ArcProService.stop() alias works cleanly
        assert isinstance(loaded_mod.engine, ArcProEngine)
        loaded_mod.engine.ble_service.start()
        loaded_mod.engine.ble_service.wait_until_ready(timeout=1.0)
        assert loaded_mod.engine.ble_service.isRunning() is True
        loaded_mod.engine.ble_service.stop()
        assert loaded_mod.engine.ble_service.isRunning() is False
    finally:
        manager.teardown_all()
        db_manager.close_all()
