"""UI tests for CarreraPreferencesWidget, CarreraScanDialog, and CarreraStatusBarWidget."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.carrera_digital.module import CarreraDigitalModule
from modules.carrera_digital.preferences_widget import CarreraPreferencesWidget
from modules.carrera_digital.scan_dialog import CarreraScanDialog
from modules.carrera_digital.service import CarreraDigitalEngine
from modules.carrera_digital.status_bar_widget import CarreraStatusBarWidget
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


class _StubMqtt(QObject):
    message_received = Signal(object)

    def __init__(self, *, connected: bool = True) -> None:
        super().__init__()
        self.is_connected = connected

    def subscribe(self, _topic: str, _callback: Any = None) -> bool:
        return True

    def unsubscribe(self, _topic: str, _callback: Any = None) -> bool:
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        del topic, payload, qos, retain
        return self.is_connected


def test_preferences_live_service_toggle_gating_and_virtual_add(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Preferences gates Add Control Unit on service running, while Add Virtual CU stays enabled."""
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()
    cfg.set("carrera_digital", "autostart", False)
    mqtt: Any = _StubMqtt(connected=True)

    engine = CarreraDigitalEngine(db_manager=db_mgr, mqtt_service=mqtt, config_manager=cfg)
    engine.bind_mqtt_lifecycle(bus)
    try:
        prefs = CarreraPreferencesWidget(engine=engine)
        qtbot.addWidget(prefs)
        prefs.show()
        qtbot.waitExposed(prefs)

        # Service stopped -> Add Control Unit disabled, Add Virtual CU enabled
        assert engine.is_service_running is False
        assert prefs.service_active_checkbox.isChecked() is False
        assert "Stopped" in prefs.service_status_label.text()
        assert prefs.btn_add_control_unit.isEnabled() is False
        assert prefs.btn_add_virtual_cu.isEnabled() is True

        # Clicking Add Virtual CU adds a virtual device immediately
        prefs.btn_add_virtual_cu.click()
        assert prefs.device_list.count() == 1
        assert "[Virtual]" in prefs.device_list.item(0).text()

        # Toggling live CU Service Active checkbox starts service and enables Add Control Unit
        prefs.service_active_checkbox.setChecked(True)
        assert engine.is_service_running is True
        assert "Running" in prefs.service_status_label.text()
        assert prefs.btn_add_control_unit.isEnabled() is True

        # Autostart checkbox persists via save_settings()
        prefs.autostart_checkbox.setChecked(True)
        prefs.save_settings()
        assert engine.get_autostart() is True

        # Toggle device enabled checkbox and rename via mocked QInputDialog
        from unittest.mock import patch

        from PySide6.QtCore import Qt

        item = prefs.device_list.item(0)
        assert item is not None
        item.setCheckState(Qt.CheckState.Unchecked)
        assert len(engine.repository.get_enabled_devices()) == 0
        item = prefs.device_list.item(0)
        assert item is not None
        item.setCheckState(Qt.CheckState.Checked)
        assert len(engine.repository.get_enabled_devices()) == 1

        prefs.device_list.setCurrentRow(0)
        with patch(
            "modules.carrera_digital.preferences_widget.QInputDialog.getText",
            return_value=("Pit Lane CU", True),
        ):
            prefs.btn_rename.click()
        assert "Pit Lane CU" in prefs.device_list.item(0).text()

        # Add Control Unit via mocked scan dialog
        with patch.object(
            CarreraScanDialog,
            "exec",
            lambda self: (
                setattr(self, "selected_device_path", "/dev/ttyUSB2"),
                setattr(self, "selected_device_name", "USB CU 2"),
                setattr(self, "selected_transport", "serial"),
                setattr(self, "selected_virtual", False),
                self.DialogCode.Accepted,
            )[-1],
        ):
            prefs.btn_add_control_unit.click()
        assert prefs.device_list.count() == 2

        # Stop service via live toggle
        prefs.service_active_checkbox.setChecked(False)
        assert engine.is_service_running is False

        # Remove selected device
        prefs.device_list.setCurrentRow(0)
        prefs.btn_remove.click()
        assert prefs.device_list.count() == 1
    finally:
        engine.shutdown()
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_scan_dialog_filters_existing_paths_and_supports_manual_and_virtual(qtbot: QtBot) -> None:
    """CarreraScanDialog excludes already-configured paths and supports selection & manual add."""
    dlg = CarreraScanDialog(
        existing_paths={"/dev/ttyUSB0"},
        scan_fn=lambda: [
            ("/dev/ttyUSB0", "serial"),
            ("/dev/ttyUSB1", "serial"),
            ("C6:34:FA:1D:1D:5D", "bluetooth"),
        ],
    )
    qtbot.addWidget(dlg)
    dlg.start_scan()
    qtbot.waitUntil(lambda: dlg.device_list.count() == 2, timeout=3000)

    texts = [dlg.device_list.item(i).text() for i in range(dlg.device_list.count())]
    assert any("[USB] /dev/ttyUSB1" in t for t in texts)
    assert any("[BLE] C6:34:FA:1D:1D:5D" in t for t in texts)
    assert not any("/dev/ttyUSB0" in t for t in texts)

    dlg.device_list.setCurrentRow(0)
    assert dlg.btn_add_selected.isEnabled() is True
    dlg._on_add_selected()
    assert dlg.selected_device_path == "/dev/ttyUSB1"
    assert dlg.selected_virtual is False

    # Manual fallback + virtual button in scan dialog
    manual_dlg = CarreraScanDialog(scan_fn=list)
    qtbot.addWidget(manual_dlg)
    manual_dlg.start_scan()
    qtbot.waitUntil(lambda: manual_dlg.btn_scan.isEnabled(), timeout=3000)
    manual_dlg.manual_path_edit.setText("C6:34:FA:1D:1D:5D")
    manual_dlg._on_add_manual()
    assert manual_dlg.selected_device_path == "C6:34:FA:1D:1D:5D"
    assert manual_dlg.selected_transport == "bluetooth"

    virt_dlg = CarreraScanDialog(scan_fn=list)
    qtbot.addWidget(virt_dlg)
    virt_dlg._on_add_virtual()
    assert virt_dlg.selected_virtual is True
    assert virt_dlg.selected_transport == "virtual"


def test_status_bar_widget_toggle_and_context_menu(qtbot: QtBot, tmp_path: Path) -> None:
    """CarreraStatusBarWidget toggles service on left-click and emits preferences on menu click."""
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()
    cfg.set("carrera_digital", "autostart", False)
    mqtt: Any = _StubMqtt(connected=True)

    meta = ModuleMetadata(
        id="carrera_digital",
        name="Carrera Digital",
        version="1.0.0",
        description="Carrera Digital",
        author="ModuSlot Team",
        icon="cpu",
        entry_point="modules.carrera_digital.module:CarreraDigitalModule",
        has_view=False,
    )
    mod = CarreraDigitalModule(meta, mqtt_service=mqtt, config_manager=cfg)
    try:
        mod.initialize(event_bus=bus, db_manager=db_mgr)
        pill = mod.status_bar_widget
        assert isinstance(pill, CarreraStatusBarWidget)
        qtbot.addWidget(pill)

        assert pill.led_state == "offline"
        assert pill.sizeHint().width() >= 104
        assert pill.minimumSizeHint() == pill.sizeHint()
        assert pill.led_color.startswith("#")
        pill.click()
        assert mod.is_service_running() is True
        assert pill.led_state == "warning"  # running with 0 enabled devices

        pill.update_status({"service_running": True, "enabled_devices": 1, "total_devices": 1})
        assert pill.led_state == "connected"

        prefs_requests: list[str] = []
        bus.preferences_requested.connect(prefs_requests.append)
        menu = pill.build_context_menu()
        config_actions = [a for a in menu.actions() if "Configure" in a.text()]
        assert len(config_actions) == 1
        config_actions[0].trigger()
        assert prefs_requests == ["carrera_digital"]

        # Right-click triggers build_context_menu().exec(...)
        from unittest.mock import MagicMock, patch

        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        right_evt = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(4.0, 4.0),
            QPointF(4.0, 4.0),
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )
        fake_menu = MagicMock()
        with patch.object(pill, "build_context_menu", return_value=fake_menu):
            pill.mousePressEvent(right_evt)
        assert fake_menu.exec.called

        # Toggle service off via module API
        assert mod.toggle_service() is False
        assert mod.is_service_running() is False

        # Uninitialized module methods fail safely
        mod_uninit = CarreraDigitalModule(meta, mqtt_service=mqtt, config_manager=cfg)
        assert mod_uninit.is_service_running() is False
        assert mod_uninit.toggle_service() is False
        assert mod_uninit.get_view() is None
        prefs_uninit = mod_uninit.get_preferences_widget()
        assert isinstance(prefs_uninit, CarreraPreferencesWidget)
        qtbot.addWidget(prefs_uninit)
        mod_uninit.teardown()
    finally:
        mod.teardown()
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_multi_device_bleak_discovery_filtering_and_exclusion(
    qtbot: QtBot, monkeypatch: Any
) -> None:
    """CarreraScanDialog discovers all unconfigured AppConnect BLE devices alongside serial."""
    import sys
    from types import SimpleNamespace

    from PySide6.QtCore import Qt

    from modules.carrera_digital.scan_dialog import (
        APPCONNECT_SERVICE_UUID,
        discover_carrera_devices,
    )

    ble_devices = [
        SimpleNamespace(name="Control_Unit", address="C6:34:FA:1D:1D:5D", metadata={"uuids": []}),
        SimpleNamespace(
            name="AppConnect_Track2",
            address="AA:BB:CC:DD:EE:02",
            metadata={"uuids": [APPCONNECT_SERVICE_UUID.upper()]},
        ),
        SimpleNamespace(name="Control_Unit", address="11:22:33:44:55:66", metadata={"uuids": []}),
        SimpleNamespace(name="SomeOtherBLE", address="99:88:77:66:55:44", metadata={"uuids": []}),
        SimpleNamespace(name="Control_Unit", address="", metadata={"uuids": []}),
    ]

    class _FakeBleakScanner:
        @staticmethod
        async def discover(timeout: float = 5.0) -> list[Any]:
            assert timeout > 0
            return ble_devices

    monkeypatch.setitem(sys.modules, "bleak", SimpleNamespace(BleakScanner=_FakeBleakScanner))
    # carreralib returns a USB serial port plus a duplicate BLE MAC (which is filtered out)
    monkeypatch.setattr(
        "modules.carrera_digital.scan_dialog.scan_carrera_devices",
        lambda: [("/dev/ttyUSB0", "serial"), ("C6:34:FA:1D:1D:5D", "bluetooth")],
    )

    combined = discover_carrera_devices(ble_timeout=1.0)
    assert combined == [
        ("/dev/ttyUSB0", "serial"),
        ("C6:34:FA:1D:1D:5D", "bluetooth"),
        ("AA:BB:CC:DD:EE:02", "bluetooth"),
        ("11:22:33:44:55:66", "bluetooth"),
    ]

    # Dialog excludes already-configured MAC (case-insensitively) and tags BLE/USB entries
    dlg = CarreraScanDialog(existing_paths={"11:22:33:44:55:66".lower()})
    qtbot.addWidget(dlg)
    assert "Bluetooth LE" in dlg.pairing_hint_label.text()
    assert "pair" in dlg.pairing_hint_label.text().lower()

    dlg.start_scan()
    qtbot.waitUntil(lambda: dlg.btn_scan.isEnabled(), timeout=3000)

    items = [dlg.device_list.item(i) for i in range(dlg.device_list.count())]
    texts = [item.text() for item in items if item is not None]
    roles = [item.data(Qt.ItemDataRole.UserRole) for item in items if item is not None]

    assert texts == [
        "[USB] /dev/ttyUSB0",
        "[BLE] C6:34:FA:1D:1D:5D",
        "[BLE] AA:BB:CC:DD:EE:02",
    ]
    assert roles == [
        ("/dev/ttyUSB0", "serial"),
        ("C6:34:FA:1D:1D:5D", "bluetooth"),
        ("AA:BB:CC:DD:EE:02", "bluetooth"),
    ]
    assert all("99:88:77:66:55:44" not in t for t in texts)
    assert all("11:22:33:44:55:66" not in t for t in texts)


def test_bleak_error_fallback_keeps_serial_and_virtual_working(
    qtbot: QtBot, monkeypatch: Any
) -> None:
    """BleakError / missing Bluetooth falls back cleanly to serial ports and Add Virtual CU."""
    import sys
    from types import SimpleNamespace

    class _FakeBleakError(RuntimeError):
        pass

    class _FailingBleakScanner:
        @staticmethod
        async def discover(timeout: float = 5.0) -> list[Any]:
            raise _FakeBleakError(f"Bluetooth adapter unavailable (timeout={timeout})")

    monkeypatch.setitem(sys.modules, "bleak", SimpleNamespace(BleakScanner=_FailingBleakScanner))
    # Simulate carreralib returning nothing and serial.tools.list_ports finding COM4
    monkeypatch.setattr("modules.carrera_digital.scan_dialog.scan_carrera_devices", list)
    fake_list_ports = SimpleNamespace(
        comports=lambda: [
            SimpleNamespace(device="COM4", hwid="USB VID:PID=0403:6001"),
            SimpleNamespace(device="/dev/ttyS0", hwid="n/a"),
        ]
    )
    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(tools=SimpleNamespace()))
    monkeypatch.setitem(sys.modules, "serial.tools", SimpleNamespace(list_ports=fake_list_ports))
    monkeypatch.setitem(sys.modules, "serial.tools.list_ports", fake_list_ports)

    from modules.carrera_digital.scan_dialog import discover_carrera_devices

    assert discover_carrera_devices(ble_timeout=1.0) == [("COM4", "serial")]

    dlg = CarreraScanDialog()
    qtbot.addWidget(dlg)
    dlg.start_scan()
    qtbot.waitUntil(lambda: dlg.btn_scan.isEnabled(), timeout=3000)

    assert dlg.device_list.count() == 1
    item = dlg.device_list.item(0)
    assert item is not None
    assert item.text() == "[USB] COM4"

    # + Add Virtual CU remains usable even when BLE fails
    dlg.btn_add_virtual.click()
    assert dlg.selected_virtual is True
    assert dlg.selected_transport == "virtual"


def test_cancel_during_active_scan_no_crash(qtbot: QtBot, monkeypatch: Any) -> None:
    """Cancelling CarreraScanDialog mid-scan interrupts async BleakScanner and joins QThread."""
    import sys
    import threading
    import time
    from types import SimpleNamespace

    from modules.carrera_digital.scan_dialog import (
        _CarreraScanWorker,
        _invoke_scan_fn,
        discover_ble_control_units,
        discover_carrera_devices,
    )

    entered = threading.Event()

    class _SlowContextBleakScanner:
        def __init__(self, detection_callback: Any = None) -> None:
            self._cb = detection_callback

        async def __aenter__(self) -> _SlowContextBleakScanner:
            entered.set()
            if self._cb is not None:
                dev = SimpleNamespace(
                    name="Control_Unit",
                    address="C6:34:FA:1D:1D:5D",
                    metadata={"uuids": []},
                )
                self._cb(dev, SimpleNamespace(service_uuids=[]))
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

    monkeypatch.setitem(
        sys.modules, "bleak", SimpleNamespace(BleakScanner=_SlowContextBleakScanner)
    )
    monkeypatch.setattr("modules.carrera_digital.scan_dialog.scan_carrera_devices", list)

    # Verify async context manager path on main thread (covers detection_callback & cancel break)
    pre_cancel = threading.Event()
    assert discover_ble_control_units(timeout=0.12, cancel_event=pre_cancel) == [
        ("C6:34:FA:1D:1D:5D", "bluetooth")
    ]
    pre_cancel.set()
    assert discover_ble_control_units(timeout=5.0, cancel_event=pre_cancel) == []
    assert discover_carrera_devices(ble_timeout=5.0, cancel_event=pre_cancel) == []
    assert _invoke_scan_fn(lambda: [("/dev/ttyUSB0", "serial")], threading.Event()) == [
        ("/dev/ttyUSB0", "serial")
    ]
    assert (
        _invoke_scan_fn(
            lambda cancel_event=None: (
                [] if cancel_event and cancel_event.is_set() else [("x", "serial")]
            ),
            pre_cancel,
        )
        == []
    )
    direct_worker = _CarreraScanWorker(lambda: [("/dev/ttyUSB0", "serial")])
    emitted: list[list[tuple[str, str]]] = []
    direct_worker.scan_finished.connect(emitted.append)
    direct_worker.run()
    assert emitted == [[("/dev/ttyUSB0", "serial")]]
    direct_worker.cancel()
    direct_worker.run()
    assert len(emitted) == 1

    # Open dialog, start 5s scan, and reject mid-scan
    entered.clear()
    dlg = CarreraScanDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.start_scan()

    worker = dlg._worker
    assert worker is not None
    assert entered.wait(timeout=2.0)
    assert worker.isRunning() is True

    t0 = time.monotonic()
    dlg.reject()
    elapsed = time.monotonic() - t0

    assert elapsed < 2.0
    assert worker.is_cancelled is True
    assert worker.isRunning() is False
    dlg.deleteLater()
    qtbot.wait(50)


def test_close_event_during_active_scan_stops_worker(qtbot: QtBot) -> None:
    """Closing CarreraScanDialog mid-scan via closeEvent cancels and joins the worker."""
    import threading
    import time

    started = threading.Event()

    def _slow_scan(cancel_event: threading.Event | None = None) -> list[tuple[str, str]]:
        started.set()
        for _ in range(50):
            if cancel_event is not None and cancel_event.is_set():
                return []
            time.sleep(0.05)
        return [("/dev/ttyUSB0", "serial")]

    dlg = CarreraScanDialog(scan_fn=_slow_scan)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.start_scan()

    worker = dlg._worker
    assert worker is not None
    assert started.wait(timeout=2.0)
    assert worker.isRunning() is True

    dlg.close()
    assert worker.is_cancelled is True
    assert worker.isRunning() is False
    dlg.deleteLater()
    qtbot.wait(50)


def test_rescan_while_running_is_safe(qtbot: QtBot) -> None:
    """Calling start_scan() while a scan is active cancels the old worker with no duplicates."""
    import threading
    import time

    first_started = threading.Event()
    call_count = 0

    def _scan(cancel_event: threading.Event | None = None) -> list[tuple[str, str]]:
        nonlocal call_count
        call_count += 1
        idx = call_count
        if idx == 1:
            first_started.set()
            for _ in range(50):
                if cancel_event is not None and cancel_event.is_set():
                    return []
                time.sleep(0.05)
            return [("/dev/ttyUSB0", "serial")]
        return [("/dev/ttyUSB1", "serial")]

    dlg = CarreraScanDialog(scan_fn=_scan)
    qtbot.addWidget(dlg)
    dlg.start_scan()
    first_worker = dlg._worker
    assert first_worker is not None
    assert first_started.wait(timeout=2.0)

    # Trigger rescan while first worker is still active
    dlg.start_scan()
    second_worker = dlg._worker
    assert second_worker is not None
    assert second_worker is not first_worker
    assert first_worker.is_cancelled is True
    assert first_worker.isRunning() is False

    qtbot.waitUntil(lambda: dlg.btn_scan.isEnabled(), timeout=3000)
    assert dlg.device_list.count() == 1
    item = dlg.device_list.item(0)
    assert item is not None
    assert item.text() == "[USB] /dev/ttyUSB1"
    dlg.reject()
