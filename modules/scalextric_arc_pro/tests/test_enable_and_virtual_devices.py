"""Unit and UI tests for ARC PRO per-device enable/disable and virtual powerbases."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot

from modules.scalextric_arc_pro.bluetooth_manager import BluetoothAdapterChecker
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.io_bridge import ARC_PRO_MODULE_ID
from modules.scalextric_arc_pro.module import ScalextricArcProModule
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.scalextric_arc_pro.scan_dialog import ArcProScanDialog
from modules.scalextric_arc_pro.storage import DeviceRepository
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.core.io_discovery import command_topic, discovery_topic
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqttService(QObject):
    message_received = Signal(object)

    def __init__(self, *, connected: bool = True) -> None:
        super().__init__()
        self._connected = connected
        self.subscribed: list[str] = []
        self.published: list[tuple[str, str, int, bool]] = []

    @property
    def is_connected(self) -> bool:
        return self._connected

    def subscribe(self, topic: str, qos: int = 0) -> bool:
        del qos
        self.subscribed.append(topic)
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True


def test_migration_002_and_repository_virtual_and_enabled_persistence(tmp_path: Path) -> None:
    """Migration 002 preserves existing rows and supports virtual & enabled persistence."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_manager = DatabaseManager()
    try:
        # Simulate an older DB with only migration 001 applied
        mig_001 = (
            Path(__file__).resolve().parents[1] / "migrations" / "001_initial_schema.sql"
        ).read_text(encoding="utf-8")
        db_manager.run_migrations("scalextric_arc_pro", [mig_001])
        conn = db_manager.get_connection("scalextric_arc_pro")
        conn.execute(
            "INSERT INTO configured_devices (id, name, mac_address, firmware_version) "
            "VALUES ('legacy_1', 'Legacy PB', 'AA:BB:CC:DD:EE:10', '1.0');"
        )

        # Initializing DeviceRepository applies migration 002 cleanly
        repo = DeviceRepository(db_manager=db_manager)
        legacy = repo.get_device("legacy_1")
        assert legacy is not None
        assert legacy["enabled"] is True
        assert legacy["is_virtual"] is False

        # Multiple virtual devices coexist with unique IDs and synthetic MACs
        v1 = repo.add_virtual_device()
        v2 = repo.add_virtual_device(name="Bench Virtual PB")
        assert v1["is_virtual"] is True
        assert v2["is_virtual"] is True
        assert v1["id"] != v2["id"]
        assert v1["mac_address"] != v2["mac_address"]
        assert v1["name"] == "Virtual ARC PRO 1"
        assert v2["name"] == "Bench Virtual PB"

        # Toggle enabled and verify persistence across a fresh repository instance
        updated = repo.set_device_enabled(v1["id"], False)
        assert updated["enabled"] is False
        reloaded_repo = DeviceRepository(db_manager=db_manager)
        reloaded_v1 = reloaded_repo.get_device(v1["id"])
        assert reloaded_v1 is not None
        assert reloaded_v1["enabled"] is False
        enabled_ids = {d["id"] for d in reloaded_repo.get_enabled_devices()}
        assert enabled_ids == {"legacy_1", v2["id"]}
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)


def test_virtual_and_enabled_mqtt_discovery_and_ble_skip(tmp_path: Path) -> None:
    """Only enabled devices publish manifests; virtual devices skip BLE and track power."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_manager = DatabaseManager()
    event_bus = EventBus()
    mqtt = _FakeMqttService(connected=True)
    meta = ModuleMetadata(
        id="scalextric_arc_pro",
        name="Scalextric ARC PRO",
        version="1.0.0",
        api_version="1.0.0",
        has_view=False,
        entry_point="modules.scalextric_arc_pro.module:ScalextricArcProModule",
    )
    mod = ScalextricArcProModule(meta)
    mod._mqtt_service_override = mqtt
    try:
        mod.initialize(event_bus=event_bus, db_manager=db_manager)
        assert mod._engine is not None

        real_dev = mod._engine.repository.add_device(
            "real_1", "Real PB", "AA:BB:CC:DD:EE:11", "2.0", is_virtual=False, enabled=True
        )
        virt_dev = mod._engine.repository.add_virtual_device(name="Virtual PB")
        disabled_dev = mod._engine.repository.add_device(
            "off_1", "Disabled PB", "AA:BB:CC:DD:EE:12", "2.0", is_virtual=False, enabled=False
        )
        mod._engine.notify_devices_changed()

        published_topics = {p[0] for p in mqtt.published if p[1] != "" and p[3] is True}
        assert discovery_topic(ARC_PRO_MODULE_ID, real_dev["id"]) in published_topics
        assert discovery_topic(ARC_PRO_MODULE_ID, virt_dev["id"]) in published_topics
        assert discovery_topic(ARC_PRO_MODULE_ID, disabled_dev["id"]) not in published_topics

        # Virtual devices never trigger bleak BLE connect_device
        with patch.object(mod._engine.ble_service, "connect_device") as mock_connect:
            with (
                patch.object(mod._engine.ble_service, "start"),
                patch.object(mod._engine.ble_service, "wait_until_ready", return_value=True),
            ):
                mod._engine.start_ble_service(auto_connect=True)
            mock_connect.assert_called_once_with(real_dev["id"], real_dev["mac_address"])

        # Virtual devices handle track_power MQTT commands in memory without BLE calls
        mqtt.message_received.emit(
            MqttMessage(
                timestamp="2026-12-06T00:00:00Z",
                direction="rx",
                topic=command_topic(ARC_PRO_MODULE_ID, virt_dev["id"], "track_power"),
                payload=json.dumps({"power": True}),
            )
        )
        assert mod._engine.get_virtual_track_power(virt_dev["id"]) is True

        # Disabling real_1 clears its retained manifest and disconnects BLE; re-enabling republishes
        with patch.object(mod._engine.ble_service, "disconnect_device") as mock_disc:
            mod._engine.set_device_enabled(real_dev["id"], False)
            mock_disc.assert_called_once_with(real_dev["id"])
        assert (discovery_topic(ARC_PRO_MODULE_ID, real_dev["id"]), "", 0, True) in mqtt.published

        mqtt.published.clear()
        mod._engine.set_device_enabled(real_dev["id"], True)
        assert any(
            p[0] == discovery_topic(ARC_PRO_MODULE_ID, real_dev["id"]) and p[1] != ""
            for p in mqtt.published
        )

        # Status summary counts only enabled devices (virtual counts as connected)
        summary = mod._engine.get_status_summary()
        assert summary["total_devices"] == 2
        assert summary["connected_devices"] == 1
        assert summary["failed_devices"] == 0

        mod.teardown()
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)


def test_preferences_and_scan_dialog_virtual_and_toggle_ui(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Without Bluetooth, Add Powerbase and + Add Virtual Device work, and enabled toggle syncs."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    db_manager = DatabaseManager()
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    event_bus = EventBus()
    checker = BluetoothAdapterChecker(probe_fn=lambda: (False, "No BT"))
    checker.check_adapter()
    engine = ArcProEngine(
        db_manager=db_manager,
        config_manager=config_manager,
        adapter_checker=checker,
    )

    toasts: list[tuple[str, str, str]] = []
    event_bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    try:
        # Scan dialog with driver_available=False still allows adding a virtual device
        dialog = ArcProScanDialog(
            repository=engine.repository,
            event_bus=event_bus,
            driver_available=False,
            auto_scan=False,
        )
        qtbot.addWidget(dialog)
        assert dialog.add_virtual_btn.isEnabled() is True
        dialog.virtual_name_edit.setText("Desk Sim PB")
        dialog.add_virtual_btn.click()
        assert dialog.added_device is not None
        assert dialog.added_device["name"] == "Desk Sim PB"
        assert dialog.added_device["is_virtual"] is True
        assert any("Virtual ARC PRO 'Desk Sim PB' added." in msg for _, msg, _ in toasts)

        # Preferences widget disables Add Powerbase when BT missing, keeps + Add Virtual enabled
        prefs = ArcProPreferencesWidget(engine=engine, event_bus=event_bus)
        qtbot.addWidget(prefs)
        prefs.show()
        assert prefs.add_powerbase_btn.isEnabled() is False
        assert prefs.add_virtual_btn.isEnabled() is True
        assert prefs.add_virtual_btn.y() < prefs.device_list.y()
        assert prefs.device_list.isEnabled() is True
        assert prefs.device_list.count() == 1
        assert prefs.enabled_checkbox.isChecked() is True

        # Clicking + Add Virtual Device directly on Preferences creates & selects a virtual unit
        prefs.add_virtual_btn.click()
        assert prefs.device_list.count() == 2
        assert "Virtual" in prefs.name_edit.text()

        # Select first device and verify unchecking enabled_checkbox persists enabled=False
        prefs.device_list.setCurrentRow(0)
        prefs.enabled_checkbox.setChecked(False)
        reloaded = engine.repository.get_device(dialog.added_device["id"])
        assert reloaded is not None
        assert reloaded["enabled"] is False
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)
