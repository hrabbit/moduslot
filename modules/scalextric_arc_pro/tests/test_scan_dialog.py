"""Tests for ArcProScanDialog BLE discovery filtering, exclusion, and device addition."""

from __future__ import annotations

import json
import sys
import tomllib
import types
from pathlib import Path

import pytest

from modules.scalextric_arc_pro import scan_dialog as sd
from modules.scalextric_arc_pro.scan_dialog import (
    BLEAK_REQUIREMENT,
    BLUETOOTH_UNAVAILABLE_MESSAGE,
    ArcProScanDialog,
    DiscoveredPeripheral,
    check_bleak_available,
    filter_discovered_peripherals,
    is_arc_pro_peripheral,
)
from modules.scalextric_arc_pro.service import ARC_PRO_SERVICE_UUID
from modules.scalextric_arc_pro.storage import DeviceRepository
from moduslot.core import paths
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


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


def test_scan_dialog_driver_detected_when_bleak_installed(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setitem(sys.modules, "bleak", types.ModuleType("bleak"))
    assert check_bleak_available() is True

    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)

    dialog = ArcProScanDialog(repository=repo, auto_scan=False)
    qtbot.addWidget(dialog)

    assert dialog.has_bleak_driver is True
    assert not hasattr(dialog, "driver_warning_banner")
    assert not hasattr(dialog, "install_driver_btn")
    assert dialog.rescan_btn.isEnabled() is True
    assert dialog.add_btn.isEnabled() is False
    assert dialog.cancel_btn.isEnabled() is True

    dialog.close()
    db_manager.close_all()


def test_scan_dialog_missing_bleak_shows_clean_unavailable_message(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setitem(sys.modules, "bleak", None)
    assert check_bleak_available() is False

    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)

    dialog = ArcProScanDialog(repository=repo, auto_scan=True)
    qtbot.addWidget(dialog)

    assert dialog.has_bleak_driver is False
    assert not hasattr(dialog, "driver_warning_banner")
    assert not hasattr(dialog, "install_driver_btn")
    assert dialog.status_label.text() == BLUETOOTH_UNAVAILABLE_MESSAGE
    assert dialog.device_table.rowCount() == 1
    assert dialog.device_table.item(0, 0).text() == BLUETOOTH_UNAVAILABLE_MESSAGE
    assert "pip" not in dialog.status_label.text().lower()
    assert dialog.add_btn.isEnabled() is False
    assert dialog.rescan_btn.isEnabled() is False
    assert dialog.cancel_btn.isEnabled() is True

    # Explicitly calling start_scan while missing bleak does not crash
    dialog.start_scan()
    assert dialog.status_label.text() == BLUETOOTH_UNAVAILABLE_MESSAGE
    assert dialog.add_btn.isEnabled() is False

    # Runtime scan failure with missing bleak falls back cleanly
    dialog._driver_available = True
    dialog._on_scan_failed("No module named 'bleak'")
    assert dialog.has_bleak_driver is False
    assert dialog.status_label.text() == BLUETOOTH_UNAVAILABLE_MESSAGE

    dialog.close()
    db_manager.close_all()


def test_pyproject_and_module_manifest_declare_bleak_dependency() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    pyproject_path = repo_root / "pyproject.toml"
    manifest_path = repo_root / "modules" / "scalextric_arc_pro" / "module.json"

    with pyproject_path.open("rb") as fh:
        pyproject_data = tomllib.load(fh)
    dependencies = pyproject_data["project"]["dependencies"]
    assert any(dep.startswith("bleak") for dep in dependencies)
    assert BLEAK_REQUIREMENT in dependencies

    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    python_deps = manifest_data.get("python_dependencies", [])
    assert BLEAK_REQUIREMENT in python_deps
    assert manifest_data.get("has_view") is False
    assert manifest_data.get("category") == "hardware"


def test_worker_run_methods_and_invalid_mac_filtering() -> None:
    filtered = filter_discovered_peripherals(
        [DiscoveredPeripheral(name="Scalextric ARC PRO", mac_address="   ", rssi=-55)],
        set(),
    )
    assert filtered == []

    scan_results: list[list[DiscoveredPeripheral]] = []
    scan_errors: list[str] = []
    scan_ok = sd._BleScanWorker(
        lambda _t: [DiscoveredPeripheral(name="ARC PRO", mac_address="AA:BB:CC:DD:EE:01")]
    )
    scan_ok.scan_finished.connect(scan_results.append)
    scan_ok.run()
    assert len(scan_results) == 1

    scan_fail = sd._BleScanWorker(lambda _t: (_ for _ in ()).throw(RuntimeError("radio off")))
    scan_fail.scan_failed.connect(scan_errors.append)
    scan_fail.run()
    assert scan_errors == ["radio off"]

    fw_results: list[str] = []
    fw_errors: list[str] = []
    hs_ok = sd._BleHandshakeWorker(lambda _m: "4.2.0", "AA:BB:CC:DD:EE:01")
    hs_ok.handshake_finished.connect(fw_results.append)
    hs_ok.run()
    assert fw_results == ["4.2.0"]

    hs_fail = sd._BleHandshakeWorker(
        lambda _m: (_ for _ in ()).throw(TimeoutError("timeout")), "AA:BB:CC:DD:EE:01"
    )
    hs_fail.handshake_failed.connect(fw_errors.append)
    hs_fail.run()
    assert fw_errors == ["timeout"]


def test_cancel_during_active_scan_no_crash(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling ArcProScanDialog mid-scan cooperatively stops and joins the QThread (bug050)."""
    import threading
    import time

    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)
    scan_started = threading.Event()

    def slow_cancellable_scan(
        _timeout_s: float,
        cancel_event: threading.Event | None = None,
    ) -> list[DiscoveredPeripheral]:
        scan_started.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                return []
            time.sleep(0.02)
        return []

    dialog = ArcProScanDialog(
        repository=repo,
        scanner_fn=slow_cancellable_scan,
        driver_available=True,
        auto_scan=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()

    assert scan_started.wait(timeout=2.0)
    worker = dialog._scan_worker
    assert worker is not None
    assert worker.isRunning() is True

    start_ts = time.monotonic()
    dialog.reject()
    elapsed = time.monotonic() - start_ts

    assert elapsed < 1.5
    assert worker.isRunning() is False
    assert dialog._scan_worker is None
    dialog.deleteLater()
    qtbot.wait(50)
    db_manager.close_all()


def test_close_event_during_active_scan_stops_worker(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing ArcProScanDialog via window closeEvent stops and joins active workers."""
    import threading
    import time

    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)
    scan_started = threading.Event()

    def slow_scan(
        _timeout_s: float,
        cancel_event: threading.Event | None = None,
    ) -> list[DiscoveredPeripheral]:
        scan_started.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                return []
            time.sleep(0.02)
        return []

    dialog = ArcProScanDialog(
        repository=repo,
        scanner_fn=slow_scan,
        driver_available=True,
        auto_scan=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()

    assert scan_started.wait(timeout=2.0)
    worker = dialog._scan_worker
    assert worker is not None
    assert worker.isRunning() is True

    dialog.close()
    assert worker.isRunning() is False
    assert dialog._scan_worker is None
    db_manager.close_all()


def test_rescan_while_stopping_or_running_is_safe(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Triggering start_scan() while a scan is active does not spawn duplicate workers."""
    import threading
    import time

    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)
    scan_started = threading.Event()
    call_count = 0

    def slow_scan(
        _timeout_s: float,
        cancel_event: threading.Event | None = None,
    ) -> list[DiscoveredPeripheral]:
        nonlocal call_count
        call_count += 1
        scan_started.set()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                return []
            time.sleep(0.02)
        return []

    dialog = ArcProScanDialog(
        repository=repo,
        scanner_fn=slow_scan,
        driver_available=True,
        auto_scan=True,
    )
    qtbot.addWidget(dialog)
    assert scan_started.wait(timeout=2.0)
    first_worker = dialog._scan_worker
    assert first_worker is not None

    # Re-invoking start_scan while running is a safe no-op
    dialog.start_scan()
    assert dialog._scan_worker is first_worker
    assert call_count == 1

    dialog.reject()
    assert first_worker.isRunning() is False
    db_manager.close_all()


def test_default_ble_scan_async_context_manager_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """default_ble_scan uses BleakScanner async context manager and exits early on cancel."""
    import threading
    import types

    cancel_event = threading.Event()

    class _FakeAsyncScanner:
        def __init__(self, detection_callback=None) -> None:
            self._cb = detection_callback

        async def __aenter__(self) -> _FakeAsyncScanner:
            if self._cb is not None:
                dev = types.SimpleNamespace(name="Scalextric ARC PRO", address="AA:BB:CC:DD:EE:99")
                adv = types.SimpleNamespace(
                    local_name="Scalextric ARC PRO",
                    rssi=-48,
                    service_uuids=[],
                )
                self._cb(dev, adv)
            cancel_event.set()
            return self

        async def __aexit__(self, _exc_type, _exc, _tb) -> None:
            return None

    fake_bleak = types.SimpleNamespace(BleakScanner=_FakeAsyncScanner)
    monkeypatch.setattr(sd.importlib, "import_module", lambda _name: fake_bleak)

    found = sd.default_ble_scan(timeout_s=5.0, cancel_event=cancel_event)
    assert len(found) == 1
    assert found[0].mac_address == "AA:BB:CC:DD:EE:99"

    # Worker cancel/stop helpers suppress post-cancel emissions
    worker = sd._BleScanWorker(lambda _t: [])
    assert worker.is_cancelled is False
    worker.stop()
    assert worker.is_cancelled is True
    assert worker.cancel_event.is_set() is True

    hs = sd._BleHandshakeWorker(lambda _m: "1.0", "AA:BB:CC:DD:EE:99")
    assert hs.is_cancelled is False
    hs.stop()
    assert hs.is_cancelled is True
