"""Tests for ArcProScanDialog BLE discovery filtering, exclusion, and device addition."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.scalextric_arc_pro.scan_dialog import (
    ArcProScanDialog,
    DiscoveredPeripheral,
    filter_discovered_peripherals,
    is_arc_pro_peripheral,
)
from modules.scalextric_arc_pro.service import ARC_PRO_SERVICE_UUID
from modules.scalextric_arc_pro.storage import DeviceRepository
from slotforge.core import paths
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def test_peripheral_filtering_and_mac_exclusion() -> None:
    peripherals = [
        DiscoveredPeripheral(name="Scalextric ARC PRO", mac_address="aa:bb:cc:dd:ee:01", rssi=-52),
        DiscoveredPeripheral(
            name="Unknown BLE",
            mac_address="11:22:33:44:55:66",
            rssi=-60,
            service_uuids=(ARC_PRO_SERVICE_UUID,),
        ),
        DiscoveredPeripheral(name="Apple TV", mac_address="99:88:77:66:55:44", rssi=-45),
        DiscoveredPeripheral(name="ARC Powerbase", mac_address="AA:BB:CC:DD:EE:01", rssi=-50),
    ]
    assert is_arc_pro_peripheral(peripherals[0]) is True
    assert is_arc_pro_peripheral(peripherals[1]) is True
    assert is_arc_pro_peripheral(peripherals[2]) is False

    # Exclude already-configured MAC AA:BB:CC:DD:EE:01
    filtered = filter_discovered_peripherals(peripherals, {"AA:BB:CC:DD:EE:01"})
    assert len(filtered) == 1
    assert filtered[0].mac_address == "11:22:33:44:55:66"


def test_scan_dialog_excludes_configured_and_saves_selected_device(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)
    event_bus = EventBus()

    # Pre-configure one powerbase
    repo.add_device("existing-1", "Existing Base", "AA:BB:CC:DD:EE:01", "1.0")

    mock_scan_results = [
        DiscoveredPeripheral(name="Scalextric ARC PRO", mac_address="aa:bb:cc:dd:ee:01", rssi=-55),
        DiscoveredPeripheral(name="Scalextric ARC PRO", mac_address="11:22:33:44:ab:cd", rssi=-48),
        DiscoveredPeripheral(name="Random Headphones", mac_address="de:ad:be:ef:00:01", rssi=-70),
    ]

    toasts: list[tuple[str, str, str]] = []
    event_bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    dialog = ArcProScanDialog(
        repository=repo,
        event_bus=event_bus,
        scanner_fn=lambda _timeout: mock_scan_results,
        handshake_fn=lambda _mac: "2.3.4",
        auto_scan=False,
    )
    qtbot.addWidget(dialog)

    added_records: list[dict] = []
    dialog.device_added.connect(added_records.append)

    dialog.start_scan()
    qtbot.waitUntil(lambda: dialog.rescan_btn.isEnabled(), timeout=3000)

    # Only the non-configured ARC PRO device should be listed
    assert dialog.device_table.rowCount() == 1
    assert dialog.device_table.item(0, 1).text() == "11:22:33:44:AB:CD"
    assert dialog.device_table.item(0, 2).text() == "-48 dBm"
    assert dialog.add_btn.isEnabled() is False

    # Select row 0 and click Add Device
    dialog.device_table.selectRow(0)
    assert dialog.add_btn.isEnabled() is True

    dialog.add_btn.click()
    qtbot.waitUntil(lambda: dialog.added_device is not None, timeout=3000)

    saved = dialog.added_device
    assert saved is not None
    assert saved["name"] == "ARC PRO - ABCD"
    assert saved["mac_address"] == "11:22:33:44:AB:CD"
    assert saved["firmware_version"] == "2.3.4"
    assert len(added_records) == 1
    assert repo.get_device_by_mac("11:22:33:44:AB:CD") is not None
    assert any(
        "Scalextric ARC PRO 'ARC PRO - ABCD' added successfully" in msg for _, msg, _ in toasts
    )

    dialog.close()
    db_manager.close_all()


def test_scan_dialog_handles_scan_and_handshake_errors(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)

    def _failing_scan(_timeout: float) -> list[DiscoveredPeripheral]:
        raise RuntimeError("BLE radio busy")

    dialog = ArcProScanDialog(
        repository=repo,
        scanner_fn=_failing_scan,
        handshake_fn=lambda _mac: "1.0",
        auto_scan=False,
    )
    qtbot.addWidget(dialog)
    dialog.start_scan()
    qtbot.waitUntil(lambda: dialog.rescan_btn.isEnabled(), timeout=3000)
    assert "BLE radio busy" in dialog.status_label.text()

    # Now succeed scan but fail handshake
    dialog._scanner_fn = lambda _t: [
        DiscoveredPeripheral(name="ARC PRO", mac_address="AA:11:22:33:44:55", rssi=-60)
    ]

    def _failing_handshake(_mac: str) -> str:
        raise TimeoutError("GATT timeout")

    dialog._handshake_fn = _failing_handshake
    dialog.start_scan()
    qtbot.waitUntil(lambda: dialog.device_table.rowCount() == 1, timeout=3000)
    dialog.device_table.selectRow(0)
    dialog.add_btn.click()
    qtbot.waitUntil(lambda: "GATT timeout" in dialog.status_label.text(), timeout=3000)
    assert dialog.added_device is None

    dialog.close()
    db_manager.close_all()


def test_default_ble_scan_and_handshake_with_mock_bleak(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    from modules.scalextric_arc_pro import scan_dialog as sd

    class _FakeDevice:
        name = "Scalextric ARC PRO"
        address = "aa:bb:cc:dd:ee:77"

    class _FakeAdv:
        local_name = "Scalextric ARC PRO"
        rssi = -49
        service_uuids = [ARC_PRO_SERVICE_UUID]

    class _FakeScanner:
        @staticmethod
        async def discover(*, timeout: float, return_adv: bool) -> dict[str, tuple[object, object]]:
            assert timeout > 0 and return_adv is True
            return {"aa:bb:cc:dd:ee:77": (_FakeDevice(), _FakeAdv())}

    class _FakeClient:
        should_fail = False

        def __init__(self, _mac: str) -> None:
            pass

        async def __aenter__(self) -> _FakeClient:
            if self.should_fail:
                raise ConnectionError("failed")
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def read_gatt_char(self, _uuid: str) -> bytes:
            return b"3.1.0"

    fake_bleak = types.SimpleNamespace(BleakScanner=_FakeScanner, BleakClient=_FakeClient)
    monkeypatch.setattr(sd.importlib, "import_module", lambda _name: fake_bleak)

    found = sd.default_ble_scan(timeout_s=1.0)
    assert len(found) == 1
    assert found[0].mac_address == "aa:bb:cc:dd:ee:77"
    assert found[0].rssi == -49

    assert sd.default_ble_handshake("AA:BB:CC:DD:EE:77") == "3.1.0"
    _FakeClient.should_fail = True
    assert sd.default_ble_handshake("AA:BB:CC:DD:EE:77") == "Unknown"
