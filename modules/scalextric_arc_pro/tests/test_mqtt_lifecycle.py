"""Unit tests for reactive MQTT lifecycle dependency in ScalextricArcProModule."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.module import ScalextricArcProModule
from modules.scalextric_arc_pro.service import ArcProService
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService

_MODULE_JSON = Path(__file__).resolve().parents[1] / "module.json"


class _FakeBleakClient:
    """Async mock BleakClient for deterministic BLE lifecycle testing."""

    def __init__(self, mac_address: str) -> None:
        self.mac_address = mac_address
        self.connected = False

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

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


def _setup_module(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mqtt_connected: bool = False,
    autostart: bool = True,
) -> tuple[ScalextricArcProModule, MqttService, EventBus, DatabaseManager]:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    config_manager.set_section("scalextric_arc_pro", {"autostart": autostart})
    config_manager.save_config(config_manager.get_all())

    mqtt_service = MqttService(event_bus=event_bus)
    if mqtt_connected:
        mqtt_service._set_status("connected")

    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    checker.check_adapter()

    def _make_engine() -> ArcProEngine:
        ble_service = ArcProService(
            mqtt_service=mqtt_service,
            client_factory=lambda mac: _FakeBleakClient(mac),
        )
        return ArcProEngine(
            db_manager=db_manager,
            config_manager=config_manager,
            mqtt_service=mqtt_service,
            adapter_checker=checker,
            ble_service=ble_service,
        )

    module = ScalextricArcProModule(_build_metadata())
    monkeypatch.setattr(module, "create_engine", _make_engine)
    module.initialize(event_bus=event_bus, db_manager=db_manager)
    return module, mqtt_service, event_bus, db_manager


def test_module_manifest_declares_mqtt_service_dependency() -> None:
    """module.json declares 'service_dependencies': ['mqtt'] without breaking module deps."""
    manifest = json.loads(_MODULE_JSON.read_text(encoding="utf-8"))
    assert manifest["dependencies"] == {}
    assert manifest["service_dependencies"] == ["mqtt"]


def test_deferred_startup_while_mqtt_disconnected_emits_zero_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Initializing while MQTT is disconnected does not start BLE or log publish warnings."""
    caplog.set_level(logging.WARNING)
    module, mqtt_service, event_bus, db_manager = _setup_module(
        tmp_path, monkeypatch, mqtt_connected=False, autostart=True
    )
    try:
        assert mqtt_service.is_connected is False
        assert mqtt_service.get_status() == "disconnected"
        assert module.is_service_running() is False

        # Manual start while MQTT is offline emits toast and does not start BLE
        toasts: list[tuple[str, str, str]] = []
        event_bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
        assert module.toggle_service() is False
        assert module.is_service_running() is False
        assert any("Message service is offline" in msg for _t, msg, _lvl in toasts)

        # Zero MQTT publish warnings logged
        publish_warnings = [
            rec.getMessage()
            for rec in caplog.records
            if "Cannot publish" in rec.getMessage() or "not connected" in rec.getMessage()
        ]
        assert publish_warnings == []
    finally:
        module.teardown()
        db_manager.close_all()


def test_reactive_startup_and_shutdown_on_mqtt_status_transitions(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MQTT 'connected' starts ARC PRO; 'disconnected'/'error' stops it cleanly."""
    module, mqtt_service, _event_bus, db_manager = _setup_module(
        tmp_path, monkeypatch, mqtt_connected=False, autostart=True
    )
    try:
        assert module.is_service_running() is False

        # Transition MQTT to connected -> module starts automatically
        mqtt_service._set_status("connected")
        qtbot.waitUntil(module.is_service_running, timeout=2000)
        assert module.is_service_running() is True

        # Transition MQTT to disconnected -> module stops cleanly
        mqtt_service._set_status("disconnected")
        qtbot.waitUntil(lambda: not module.is_service_running(), timeout=2000)
        assert module.is_service_running() is False

        # Transition back to connected, then error -> stops cleanly on error too
        mqtt_service._set_status("connected")
        qtbot.waitUntil(module.is_service_running, timeout=2000)
        mqtt_service._set_status("error")
        qtbot.waitUntil(lambda: not module.is_service_running(), timeout=2000)
        assert module.is_service_running() is False
    finally:
        module.teardown()
        db_manager.close_all()


def test_disabled_module_isolation_after_teardown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After teardown(), emitting mqtt_status_changed('connected') does not restart ARC PRO."""
    module, mqtt_service, event_bus, db_manager = _setup_module(
        tmp_path, monkeypatch, mqtt_connected=False, autostart=True
    )
    try:
        module.teardown()
        mqtt_service._set_status("connected")
        event_bus.mqtt_status_changed.emit("connected")
        assert module.is_service_running() is False
    finally:
        db_manager.close_all()


def test_already_connected_boot_starts_immediately(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Initializing when MQTT is already connected and autostart=True starts BLE immediately."""
    module, mqtt_service, _event_bus, db_manager = _setup_module(
        tmp_path, monkeypatch, mqtt_connected=True, autostart=True
    )
    try:
        assert mqtt_service.is_connected is True
        qtbot.waitUntil(module.is_service_running, timeout=2000)
        assert module.is_service_running() is True
    finally:
        module.teardown()
        db_manager.close_all()


def test_service_skips_mqtt_publish_when_disconnected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ArcProService._publish_mqtt skips publishing when MqttService.is_connected is False."""
    caplog.set_level(logging.WARNING)
    mqtt_service = MqttService()
    assert mqtt_service.is_connected is False

    service = ArcProService(mqtt_service=mqtt_service)
    service._publish_mqtt("moduslot/hardware/arcpro/test_pb/status", {"state": "offline"})

    publish_warnings = [
        rec.getMessage() for rec in caplog.records if "Cannot publish" in rec.getMessage()
    ]
    assert publish_warnings == []
