"""Tests for interactive ArcProStatusBarWidget, service state machine, and prefs sync."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.module import ArcProModule, ScalextricArcProModule
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.scalextric_arc_pro.service import ArcProService
from modules.scalextric_arc_pro.status_bar_widget import (
    LED_COLOR_GRAY,
    LED_COLOR_GREEN,
    LED_COLOR_ORANGE,
    LED_COLOR_RED,
    TOAST_STARTED_MESSAGE,
    TOAST_STOPPED_MESSAGE,
    TOAST_TITLE,
    ArcProStatusBarWidget,
)
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class _StubArcProModule:
    """Lightweight stub implementing the ArcProModule runtime service control API."""

    def __init__(self, *, initially_running: bool = False) -> None:
        self._running = initially_running
        self.start_calls = 0
        self.stop_calls = 0

    def is_service_running(self) -> bool:
        return self._running

    def start_service(self) -> None:
        self.start_calls += 1
        self._running = True

    def stop_service(self) -> None:
        self.stop_calls += 1
        self._running = False

    def toggle_service(self) -> bool:
        if self.is_service_running():
            self.stop_service()
            return False
        self.start_service()
        return True


class _FakeBleakClient:
    """Async mock BleakClient for real ArcProModule/ArcProService lifecycle testing."""

    def __init__(self, mac_address: str) -> None:
        self.mac_address = mac_address
        self.connected = False

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def start_notify(self, _char_uuid: str, _callback: Any) -> None:
        return None


def test_left_click_toggles_service(qtbot) -> None:
    event_bus = EventBus()
    stub_module = _StubArcProModule(initially_running=True)
    widget = ArcProStatusBarWidget(module=stub_module, event_bus=event_bus)
    qtbot.addWidget(widget)
    widget.show()

    toggled_states: list[bool] = []
    widget.service_toggled.connect(toggled_states.append)

    # First click: running -> stopped
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert stub_module.is_service_running() is False
    assert stub_module.stop_calls == 1
    assert stub_module.start_calls == 0

    # Second click: stopped -> running
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert stub_module.is_service_running() is True
    assert stub_module.start_calls == 1
    assert toggled_states == [False, True]


def test_right_click_context_menu(qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    event_bus = EventBus()
    stub_module = _StubArcProModule(initially_running=False)
    widget = ArcProStatusBarWidget(module=stub_module, event_bus=event_bus)
    qtbot.addWidget(widget)
    widget.show()

    requested_prefs: list[str] = []
    event_bus.preferences_requested.connect(requested_prefs.append)
    toasts: list[tuple[str, str, str]] = []
    event_bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    captured_menus: list[QMenu] = []

    def _fake_exec(menu: QMenu, _pos: Any) -> None:
        captured_menus.append(menu)

    monkeypatch.setattr(widget, "_exec_context_menu", _fake_exec)

    # Right-click while offline: first action should be "Start Service"
    qtbot.mouseClick(widget, Qt.MouseButton.RightButton)
    assert len(captured_menus) == 1
    menu = captured_menus[0]
    actions = menu.actions()
    assert len(actions) == 3
    assert actions[0].text() == "Start Service"
    assert actions[1].isSeparator() is True
    assert actions[2].text() == "Configure ARC PRO..."

    # Trigger Action 1 -> starts service and posts toast
    actions[0].trigger()
    assert stub_module.is_service_running() is True
    assert toasts[-1] == (TOAST_TITLE, TOAST_STARTED_MESSAGE, "info")

    # Right-click while online: first action should be "Stop Service"
    qtbot.mouseClick(widget, Qt.MouseButton.RightButton)
    assert len(captured_menus) == 2
    online_actions = captured_menus[1].actions()
    assert online_actions[0].text() == "Stop Service"

    # Trigger Action 2 -> requests Preferences for scalextric_arc_pro
    online_actions[2].trigger()
    assert requested_prefs == ["scalextric_arc_pro"]

    # Trigger Action 1 -> stops service
    online_actions[0].trigger()
    assert stub_module.is_service_running() is False
    assert toasts[-1] == (TOAST_TITLE, TOAST_STOPPED_MESSAGE, "info")


def test_tooltip_and_led_state(qtbot) -> None:
    event_bus = EventBus()
    widget = ArcProStatusBarWidget(event_bus=event_bus)
    qtbot.addWidget(widget)

    # 1. Offline (Gray LED)
    widget.update_status(
        {
            "adapter_available": True,
            "service_running": False,
            "total_devices": 2,
            "connected_devices": 0,
            "connecting_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "offline"
    assert widget.led_color == LED_COLOR_GRAY
    assert widget.toolTip() == "ARC PRO: Offline • Click to connect"

    # 2. Connecting / Scanning (Orange LED)
    widget.update_status(
        {
            "adapter_available": True,
            "service_running": True,
            "total_devices": 2,
            "connected_devices": 1,
            "connecting_devices": 1,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "connecting"
    assert widget.led_color == LED_COLOR_ORANGE
    assert widget.toolTip() == "ARC PRO: Connecting... • Click to cancel"

    # 3. Online (Green LED)
    widget.update_status(
        {
            "adapter_available": True,
            "service_running": True,
            "total_devices": 2,
            "connected_devices": 2,
            "connecting_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "connected"
    assert widget.led_color == LED_COLOR_GREEN
    assert widget.toolTip() == "ARC PRO: Online (Connected: 2/2) • Click to disconnect"

    # 4. Adapter Missing (Red / Alert LED)
    widget.update_status(
        {
            "adapter_available": False,
            "service_running": False,
            "total_devices": 2,
            "connected_devices": 0,
            "connecting_devices": 0,
            "failed_devices": 0,
        }
    )
    assert widget.led_state == "error"
    assert widget.led_color == LED_COLOR_RED
    assert widget.toolTip() == "ARC PRO: Bluetooth Adapter Missing • Click to inspect"

    # Left-clicking while adapter missing opens Preferences to inspect
    requested: list[str] = []
    event_bus.preferences_requested.connect(requested.append)
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert requested == ["scalextric_arc_pro"]


def test_toast_emission(qtbot) -> None:
    event_bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    event_bus.toast_requested.connect(lambda title, msg, lvl: toasts.append((title, msg, lvl)))

    stub_module = _StubArcProModule(initially_running=False)
    widget = ArcProStatusBarWidget(module=stub_module, event_bus=event_bus)
    qtbot.addWidget(widget)
    widget.show()

    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)

    assert toasts == [
        (TOAST_TITLE, TOAST_STARTED_MESSAGE, "info"),
        (TOAST_TITLE, TOAST_STOPPED_MESSAGE, "info"),
    ]


def test_module_service_state_machine_and_preferences_sync(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_config_path", lambda: tmp_path / "config.json")

    db_manager = DatabaseManager()
    event_bus = EventBus()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    checker = BluetoothAdapterChecker(probe_fn=lambda: (True, ""))
    checker.check_adapter()

    created_clients: list[_FakeBleakClient] = []

    def _client_factory(mac: str) -> _FakeBleakClient:
        client = _FakeBleakClient(mac)
        created_clients.append(client)
        return client

    ble_service = ArcProService(client_factory=_client_factory)

    metadata = ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        entry_point="modules.scalextric_arc_pro.module:ScalextricArcProModule",
        has_view=False,
    )
    assert ArcProModule is ScalextricArcProModule
    module = ScalextricArcProModule(metadata)
    # Inject deterministic engine with mock BLE client factory
    mqtt_service = MqttService(event_bus=event_bus)
    mqtt_service._set_status("connected")
    custom_engine = ArcProEngine(
        db_manager=db_manager,
        config_manager=config_manager,
        mqtt_service=mqtt_service,
        adapter_checker=checker,
        ble_service=ble_service,
    )
    monkeypatch.setattr(module, "create_engine", lambda: custom_engine)
    module.init(event_bus=event_bus, db_manager=db_manager)

    custom_engine.repository.add_device("pb-1", "Main Powerbase", "AA:BB:CC:DD:EE:01", "2.0.0")
    custom_engine.notify_devices_changed()

    status_widget = module.get_status_bar_widgets()[0]
    assert isinstance(status_widget, ArcProStatusBarWidget)
    qtbot.addWidget(status_widget)
    status_widget.show()

    prefs_widget = module.create_preferences_widget()
    assert isinstance(prefs_widget, ArcProPreferencesWidget)
    qtbot.addWidget(prefs_widget)
    prefs_widget.show()

    state_events: list[bool] = []
    assert module.service_state_changed is not None
    module.service_state_changed.connect(state_events.append)

    # Initially offline
    assert module.is_service_running() is False
    assert status_widget.led_state == "offline"
    assert "Offline" in prefs_widget.service_status_label.text()
    assert "[Offline]" in prefs_widget.device_list.item(0).text()

    # Left-click status bar widget -> starts BLE service and connects pb-1
    qtbot.mouseClick(status_widget, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(
        lambda: (
            module.is_service_running()
            and status_widget.led_state == "connected"
            and "[Online]" in prefs_widget.device_list.item(0).text()
        ),
        timeout=3000,
    )
    assert len(created_clients) == 1
    assert created_clients[0].connected is True
    assert "Online (Connected: 1/1)" in status_widget.toolTip()
    assert "Running (1/1 connected)" in prefs_widget.service_status_label.text()
    assert "[Online]" in prefs_widget.device_list.item(0).text()

    # Left-click status bar widget again -> disconnects GATT handles, halts thread, emits False
    qtbot.mouseClick(status_widget, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(
        lambda: (
            not module.is_service_running()
            and status_widget.led_state == "offline"
            and "[Offline]" in prefs_widget.device_list.item(0).text()
        ),
        timeout=3000,
    )
    assert created_clients[0].connected is False
    assert False in state_events
    assert "Offline" in prefs_widget.service_status_label.text()
    assert "[Offline]" in prefs_widget.device_list.item(0).text()

    module.teardown()
    db_manager.close_all()


def test_arc_pro_status_bar_widget_is_unified_single_button(qtbot: Any) -> None:
    """ArcProStatusBarWidget renders icon, LED, and label inside a single clickable QPushButton."""
    from PySide6.QtWidgets import QPushButton

    bus = EventBus()
    stub = _StubArcProModule()
    widget = ArcProStatusBarWidget(module=stub, event_bus=bus)
    qtbot.addWidget(widget)
    widget.show()

    assert isinstance(widget, QPushButton)
    assert widget.property("statusPill") is True
    assert widget._icon_label.parent() is widget
    assert widget._led_dot.parent() is widget
    assert widget._text_label.parent() is widget
    assert widget._text_label.text() == "ARC PRO"
    assert widget._icon_label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert widget._led_dot.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert widget._text_label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert stub.start_calls == 1
    assert stub.is_service_running() is True
