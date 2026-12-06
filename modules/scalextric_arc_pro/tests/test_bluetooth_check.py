"""Tests for BluetoothAdapterChecker and ArcProPreferencesWidget UI degradation."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from modules.scalextric_arc_pro.bluetooth_manager import (
    MISSING_ADAPTER_WARNING,
    BluetoothAdapterChecker,
)
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


def test_bluetooth_checker_emits_present_absent_and_exception(qapp) -> None:
    assert qapp is not None
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    emissions: list[tuple[bool, str]] = []
    checker.adapter_status_changed.connect(lambda ok, msg: emissions.append((ok, msg)))

    assert checker.check_adapter() == (True, "")
    assert checker.is_available is True
    assert checker.error_message == ""

    checker.set_probe_fn(lambda: (False, "Radio powered off"))
    assert checker.check_adapter() == (False, "Radio powered off")
    assert checker.is_available is False
    assert checker.error_message == "Radio powered off"

    def _boom() -> tuple[bool, str]:
        raise RuntimeError("HCI bus error")

    checker.set_probe_fn(_boom)
    assert checker.check_adapter() == (False, "HCI bus error")
    assert checker.is_available is False
    assert len(emissions) == 3
    assert emissions[0] == (True, "")
    assert emissions[1] == (False, "Radio powered off")
    assert emissions[2] == (False, "HCI bus error")


def test_preferences_widget_degrades_when_bluetooth_absent(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    event_bus = EventBus()
    checker = BluetoothAdapterChecker(probe_fn=lambda: (False, "No Bluetooth adapter"))
    from moduslot.services.mqtt_service import MqttService

    mqtt_service = MqttService()
    mqtt_service._set_status("connected")
    engine = ArcProEngine(
        db_manager=db_manager,
        config_manager=config_manager,
        mqtt_service=mqtt_service,
        adapter_checker=checker,
    )
    engine.repository.add_device("d1", "Garage Track", "AA:BB:CC:DD:EE:01", "2.1.0")
    checker.check_adapter()

    widget = ArcProPreferencesWidget(engine=engine, event_bus=event_bus)
    qtbot.addWidget(widget)
    widget.show()

    # Absent adapter: warning banner visible, Add Powerbase disabled, Add Virtual enabled
    assert widget.warning_banner.isVisible() is True
    assert widget.warning_label.text() == MISSING_ADAPTER_WARNING
    assert widget.device_list.isEnabled() is True
    assert widget.add_powerbase_btn.isEnabled() is False
    assert widget.add_virtual_btn.isEnabled() is True
    assert widget.autostart_checkbox.isEnabled() is False
    assert widget.rename_btn.isEnabled() is True
    assert widget.remove_btn.isEnabled() is True

    # Present adapter: warning hides, BLE toggle enables (Add Powerbase gated on running)
    checker.set_probe_fn(lambda: (True, ""))
    checker.check_adapter()
    assert widget.warning_banner.isVisible() is False
    assert widget.device_list.isEnabled() is True
    assert widget.service_active_checkbox.isEnabled() is True
    assert widget.add_powerbase_btn.isEnabled() is False
    assert widget.add_virtual_btn.isEnabled() is True
    assert widget.autostart_checkbox.isEnabled() is True
    assert widget.rename_btn.isEnabled() is True
    assert widget.remove_btn.isEnabled() is True

    # Autostart persistence
    widget.autostart_checkbox.setChecked(True)
    saved = widget.save_settings()
    assert saved == {"autostart": True}
    assert engine.is_autostart_enabled() is True

    # Rename device
    widget.name_edit.setText("Main Pit Lane")
    widget.rename_btn.click()
    assert engine.repository.get_device("d1")["name"] == "Main Pit Lane"
    assert "Main Pit Lane" in widget.device_list.item(0).text()

    # Remove device (cancel first, then confirm)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.No)
    widget.remove_btn.click()
    assert engine.repository.get_device("d1") is not None

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)
    widget.remove_btn.click()
    assert engine.repository.get_device("d1") is None
    assert widget.device_list.count() == 0

    engine.teardown()
    db_manager.close_all()


def test_default_adapter_probe_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import types

    from modules.scalextric_arc_pro import bluetooth_manager as bm

    # 1. QtBluetooth probe available + powered on / powered off / empty
    fake_host_mode = types.SimpleNamespace(HostPoweredOff=0, HostConnectable=1)
    state: dict[str, object] = {"devices": [], "mode": fake_host_mode.HostConnectable}

    def _make_qt_device(_addr: object) -> object:
        return types.SimpleNamespace(
            isValid=lambda: True,
            hostMode=lambda: state["mode"],
        )

    class _FakeQtFactory:
        HostMode = fake_host_mode

        def __new__(cls, addr: object) -> object:
            return _make_qt_device(addr)

    _FakeQtFactory.allDevices = staticmethod(lambda: list(state["devices"]))

    fake_info = types.SimpleNamespace(address=lambda: "AA:BB:CC:DD:EE:FF")
    fake_qt_bt = types.SimpleNamespace(QBluetoothLocalDevice=_FakeQtFactory)

    def _import_qt_only(name: str) -> object:
        if name == "PySide6.QtBluetooth":
            return fake_qt_bt
        raise ImportError(name)

    monkeypatch.setattr(bm.importlib, "import_module", _import_qt_only)

    state["devices"] = []
    assert bm._probe_qt_bluetooth() == (False, "No Bluetooth adapter found.")

    state["devices"] = [fake_info]
    state["mode"] = fake_host_mode.HostPoweredOff
    assert bm._probe_qt_bluetooth() == (False, "Bluetooth adapter is present but powered off.")

    state["mode"] = fake_host_mode.HostConnectable
    assert bm._probe_qt_bluetooth() == (True, "")
    assert bm.default_adapter_probe() == (True, "")

    # 2. Bleak probe path when QtBluetooth is absent
    class _FakeScanner:
        should_fail = False

        async def start(self) -> None:
            if self.should_fail:
                raise OSError("No HCI")

        async def stop(self) -> None:
            pass

    fake_bleak = types.SimpleNamespace(BleakScanner=_FakeScanner)

    def _import_bleak(name: str) -> object:
        if name == "bleak":
            return fake_bleak
        raise ImportError(name)

    monkeypatch.setattr(bm.importlib, "import_module", _import_bleak)
    assert bm._probe_bleak_adapter() == (True, "")
    _FakeScanner.should_fail = True
    ok, msg = bm._probe_bleak_adapter() or (True, "")
    assert ok is False
    assert "No HCI" in msg

    # 3. Fallback when neither QtBluetooth nor bleak is importable
    monkeypatch.setattr(
        bm.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    monkeypatch.setattr(bm.sys, "platform", "darwin")
    assert bm._probe_linux_sysfs_bluetooth() is None
    ok, msg = bm.default_adapter_probe()
    assert ok is False
    assert "bleak" in msg

    # Linux sysfs fallback
    monkeypatch.setattr(bm.sys, "platform", "linux")
    bt_dir = tmp_path / "bt"
    monkeypatch.setattr(bm, "Path", lambda _p: bt_dir)
    assert bm._probe_linux_sysfs_bluetooth()[0] is False
    bt_dir.mkdir()
    assert bm._probe_linux_sysfs_bluetooth()[0] is False
    (bt_dir / "hci0").mkdir()
    assert bm._probe_linux_sysfs_bluetooth() == (True, "")


def test_engine_autostart_and_driver_apis(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    from moduslot.services.mqtt_service import MqttService

    mqtt_service = MqttService()
    mqtt_service._set_status("connected")
    engine = ArcProEngine(
        db_manager=db_manager,
        config_manager=config_manager,
        mqtt_service=mqtt_service,
        adapter_checker=checker,
    )
    engine.repository.add_device("pb-1", "Main Base", "AA:BB:CC:DD:EE:01", "1.0")
    engine.set_autostart_enabled(True)

    assert engine.check_bluetooth_adapter() == (True, "")
    engine.set_track_power("pb-1", True)
    engine.set_lane_power_limit("pb-1", 1, 80)
    engine._on_device_connection_changed("pb-1", "connected")
    assert engine.repository.get_device("pb-1")["last_connected_at"] is not None

    engine.start()
    qtbot.waitUntil(lambda: engine.ble_service.isRunning(), timeout=2000)
    engine.stop()
    assert engine.ble_service.isRunning() is False
    engine.teardown()
    db_manager.close_all()
