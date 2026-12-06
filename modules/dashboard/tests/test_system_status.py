"""Unit and UI tests for modules.dashboard.widgets.system_status.SystemStatusWidget."""

from __future__ import annotations

import socket
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.dashboard.widgets.system_status import (
    DASHBOARD_TEST_TOAST_PAYLOAD,
    DASHBOARD_TEST_TOAST_TOPIC,
    SystemStatusWidget,
)
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import I18nManager
from moduslot.core.theme import ThemeManager
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from moduslot.modules.loader import ModuleManager, _LoadedEntry
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService


class _DummyModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)


def test_system_status_widget_mqtt_reflection_and_toggle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SystemStatusWidget reflects live MQTT state and toggles MqttService start/stop."""
    del isolated_runtime_root
    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, search_dirs=[])
    i18n = I18nManager()

    widget = SystemStatusWidget(
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=cfg_mgr,
        event_bus=bus,
        i18n=i18n,
    )
    qtbot.addWidget(widget)

    assert widget.mqtt_status_label.text() == "Stopped (Offline)"
    assert widget.mqtt_toggle_button.text() == "Start Service"
    assert widget.send_test_toast_button.isEnabled() is False

    # Mock successful start -> transitions to connected
    def _fake_start(_config=None, **_kwargs) -> bool:
        mqtt_svc._set_status("connected")
        return True

    def _fake_stop() -> None:
        mqtt_svc._set_status("disconnected")

    monkeypatch.setattr(mqtt_svc, "start", _fake_start)
    monkeypatch.setattr(mqtt_svc, "stop", _fake_stop)

    toggled_events: list[bool] = []
    widget.mqtt_toggled.connect(toggled_events.append)
    lifecycle_toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: lifecycle_toasts.append((t, m, lvl)))

    qtbot.mouseClick(widget.mqtt_toggle_button, Qt.MouseButton.LeftButton)
    assert widget.mqtt_state == "connected"
    assert widget.mqtt_status_label.text() == "Running (Port 1883)"
    assert widget.mqtt_toggle_button.text() == "Stop Service"
    assert widget.send_test_toast_button.isEnabled() is True
    assert toggled_events == [True]
    assert ("Message service", "Message service online", "success") in lifecycle_toasts

    # Click again to stop
    qtbot.mouseClick(widget.mqtt_toggle_button, Qt.MouseButton.LeftButton)
    assert widget.mqtt_state == "disconnected"
    assert widget.mqtt_status_label.text() == "Stopped (Offline)"
    assert widget.mqtt_toggle_button.text() == "Start Service"
    assert widget.send_test_toast_button.isEnabled() is False
    assert widget.send_test_toast_button.isEnabled() is False
    assert toggled_events == [True, False]
    assert ("Message service", "Message service stopped", "info") in lifecycle_toasts

    # Failed start emits warning toast
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    monkeypatch.setattr(mqtt_svc, "start", MagicMock(return_value=False))
    qtbot.mouseClick(widget.mqtt_toggle_button, Qt.MouseButton.LeftButton)
    assert len(toasts) == 1
    assert toasts[0][2] == "warning"

    # Start exception emits warning toast
    monkeypatch.setattr(mqtt_svc, "start", MagicMock(side_effect=OSError("network down")))
    qtbot.mouseClick(widget.mqtt_toggle_button, Qt.MouseButton.LeftButton)
    assert len(toasts) == 2

    # Stop exception emits warning toast
    mqtt_svc._set_status("connected")
    monkeypatch.setattr(mqtt_svc, "stop", MagicMock(side_effect=RuntimeError("stop failed")))
    qtbot.mouseClick(widget.mqtt_toggle_button, Qt.MouseButton.LeftButton)
    assert len(toasts) == 3

    widget.cleanup()


def test_system_status_widget_module_counts_storage_and_themes(
    qapp: QApplication,
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SystemStatusWidget reports active/installed modules, WAL storage, and theme tokens."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern", "Dark", app=qapp)

    # Create a real WAL SQLite DB in isolated data dir
    db_mgr.get_connection("sample_a")

    from PySide6.QtCore import QThread

    mod_a = _DummyModule(ModuleMetadata(id="sample_a", name="Sample A", version="1.0.0"))
    mod_b = _DummyModule(ModuleMetadata(id="sample_b", name="Sample B", version="1.0.0"))
    for mod in (mod_a, mod_b):
        mod.initialize(event_bus=bus, db_manager=db_mgr)
        mod.state = ModuleState.ENABLED
        assert mod.engine is not None
        assert mod.view is not None
        mod_mgr._loaded[mod.metadata.id] = _LoadedEntry(
            module=mod,
            engine=mod.engine,
            view=mod.view,
            thread=QThread(),
        )

    widget = SystemStatusWidget(
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=cfg_mgr,
        event_bus=bus,
        theme_manager=theme_mgr,
    )
    qtbot.addWidget(widget)

    assert widget.active_modules_label.text() == "2 / 2 enabled"
    assert str(paths.get_data_dir()) in widget.storage_path_label.text()
    assert "WAL" in widget.db_status_label.text()

    # Disable sample_b in config -> enabled count drops to 1 / 2
    cfg = cfg_mgr.load_config()
    cfg["modules"] = {"enabled_order": ["sample_a"], "disabled": ["sample_b"]}
    cfg_mgr.save_config(cfg)
    widget.refresh()
    assert widget.active_modules_label.text() == "1 / 2 enabled"

    # Theme switching updates QSS without hardcoded dark colors leaking into Light mode
    assert theme_mgr.apply_theme("Modern", "Light", app=qapp) is True
    assert "#FFFFFF" in widget.styleSheet()
    assert "#111827" in widget.styleSheet()

    assert theme_mgr.apply_theme("Modern", "High Contrast", app=qapp) is True
    assert widget.styleSheet()

    widget.cleanup()
    mod_a.teardown()
    mod_b.teardown()
    db_mgr.close_all()


def test_system_status_send_test_toast_roundtrip_and_offline_guard(
    qapp: QApplication,
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clicking Send Test Toast verifies Publisher -> Embedded Broker -> Subscriber -> EventBus."""
    del isolated_runtime_root
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    bus = EventBus()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, search_dirs=[])

    widget = SystemStatusWidget(
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=cfg_mgr,
        event_bus=bus,
    )
    qtbot.addWidget(widget)

    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    # Button disabled while offline
    assert widget.send_test_toast_button.isEnabled() is False

    from moduslot.services.mqtt_service import MqttConfig

    try:
        assert mqtt_svc.start(
            MqttConfig(enabled=True, host="127.0.0.1", port=port, client_id="sf-dash-toast")
        )
        time.sleep(0.05)
        qapp.processEvents()
        assert widget.send_test_toast_button.isEnabled() is True

        qtbot.mouseClick(widget.send_test_toast_button, Qt.MouseButton.LeftButton)

        deadline = time.monotonic() + 2.0
        while (
            "Dashboard Test",
            "MQTT broker & EventBus bridge are active!",
            "info",
        ) not in toasts and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.02)

        assert ("Dashboard Test", "MQTT broker & EventBus bridge are active!", "info") in toasts

        # Verify exact topic and payload published
        outgoing = [m for m in mqtt_svc.get_history() if m.direction == "outgoing"]
        assert any(
            m.topic == DASHBOARD_TEST_TOAST_TOPIC and m.payload == DASHBOARD_TEST_TOAST_PAYLOAD
            for m in outgoing
        )

        # If publish returns False unexpectedly, emit warning toast
        toasts.clear()
        monkeypatch.setattr(mqtt_svc, "publish", MagicMock(return_value=False))
        qtbot.mouseClick(widget.send_test_toast_button, Qt.MouseButton.LeftButton)
        assert toasts == [
            (
                "Message service",
                "Message service is currently offline. Start the service first.",
                "warning",
            )
        ]
    finally:
        widget.cleanup()
        mqtt_svc.stop()
