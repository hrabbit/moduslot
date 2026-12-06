"""Tests for live BLE service toggle and Add Powerbase gating in ArcProPreferencesWidget."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


class _SpyArcProModule:
    def __init__(self, engine: ArcProEngine) -> None:
        self._engine = engine
        self.start_calls = 0
        self.stop_calls = 0
        self._running = False

    def is_service_running(self) -> bool:
        return self._running

    def start_service(self, *, manual: bool = False) -> None:
        del manual
        self.start_calls += 1
        self._running = True
        self._engine.service_state_changed.emit(True)

    def stop_service(self) -> None:
        self.stop_calls += 1
        self._running = False
        self._engine.service_state_changed.emit(False)


def test_live_ble_toggle_and_add_powerbase_gate(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Live BLE checkbox tracks running state separately from autostart and gates Add Powerbase."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_mgr = DatabaseManager()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.set_section("scalextric_arc_pro", {"autostart": True})
    cfg.save_config(cfg.get_all())

    bus = EventBus()
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    checker.check_adapter()
    engine = ArcProEngine(db_manager=db_mgr, config_manager=cfg, adapter_checker=checker)
    spy_mod = _SpyArcProModule(engine)

    try:
        prefs = ArcProPreferencesWidget(engine=engine, module=spy_mod, event_bus=bus)
        qtbot.addWidget(prefs)
        prefs.show()

        # Running=False while autostart=True -> Stopped, live toggle unchecked, autostart checked
        assert prefs.service_group.title() == "BLE Service"
        assert "Stopped" in prefs.service_status_label.text()
        assert prefs.service_active_checkbox.isChecked() is False
        assert prefs.autostart_checkbox.isChecked() is True
        assert prefs.add_powerbase_btn.isEnabled() is False
        assert prefs.add_virtual_btn.isEnabled() is True
        assert spy_mod.start_calls == 0

        # Checking live toggle starts service and enables Add Powerbase
        prefs.service_active_checkbox.setChecked(True)
        assert spy_mod.start_calls == 1
        assert prefs.add_powerbase_btn.isEnabled() is True

        # Unchecking live toggle stops service and disables Add Powerbase
        prefs.service_active_checkbox.setChecked(False)
        assert spy_mod.stop_calls == 1
        assert prefs.add_powerbase_btn.isEnabled() is False
        assert "Stopped" in prefs.service_status_label.text()

        # External service_state_changed syncs checkbox & button without re-calling start/stop
        spy_mod._running = True
        engine.service_state_changed.emit(True)
        assert prefs.service_active_checkbox.isChecked() is True
        assert prefs.add_powerbase_btn.isEnabled() is True
        assert spy_mod.start_calls == 1
        assert spy_mod.stop_calls == 1
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_add_virtual_device_always_enabled_when_bluetooth_unavailable(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Add Virtual Device stays enabled even when Bluetooth adapter is missing."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_mgr = DatabaseManager()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    bus = EventBus()
    checker = BluetoothAdapterChecker(probe_fn=lambda: (False, "No adapter"))
    checker.check_adapter()
    engine = ArcProEngine(db_manager=db_mgr, config_manager=cfg, adapter_checker=checker)

    try:
        prefs = ArcProPreferencesWidget(engine=engine, event_bus=bus)
        qtbot.addWidget(prefs)
        prefs.show()

        assert "Bluetooth Adapter Unavailable" in prefs.service_status_label.text()
        assert prefs.service_active_checkbox.isEnabled() is False
        assert prefs.add_powerbase_btn.isEnabled() is False
        assert prefs.add_virtual_btn.isEnabled() is True
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
