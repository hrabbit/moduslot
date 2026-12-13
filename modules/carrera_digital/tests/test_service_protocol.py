"""Tests for CarreraDigitalService protocol polling, pit transitions, and output commands."""

from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path
from typing import Any

from modules.carrera_digital.io_bridge import dispatch_carrera_output_command
from modules.carrera_digital.service import (
    FUEL_MODE,
    PIT_LANE_MODE,
    CarreraDigitalService,
)
from modules.carrera_digital.storage import CarreraDeviceRepository
from moduslot.core import paths
from moduslot.core.io_discovery import event_topic
from moduslot.services.db import DatabaseManager

_FakeTimer = namedtuple("Timer", ["address", "timestamp", "sector"])
_FakeStatus = namedtuple("Status", ["fuel", "start", "mode", "pit", "display"])


class _StubMqtt:
    def __init__(self, *, connected: bool = True) -> None:
        self.is_connected = connected
        self.published: list[tuple[str, str, int, bool]] = []

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        if not self.is_connected:
            return False
        self.published.append((topic, payload, qos, retain))
        return True


class _FakeControlUnit:
    def __init__(self, device_path: str, queue: list[Any]) -> None:
        self.device_path = device_path
        self._queue = list(queue)
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False

    def version(self) -> bytes:
        return b"5331"

    def poll(self) -> Any:
        return self._queue.pop(0) if self._queue else None

    def start(self) -> None:
        self.calls.append(("start", ()))

    def reset(self) -> None:
        self.calls.append(("reset", ()))

    def press(self, button_id: int) -> None:
        self.calls.append(("press", (button_id,)))

    def setspeed(self, address: int, value: int) -> None:
        self.calls.append(("setspeed", (address, value)))

    def setbrake(self, address: int, value: int) -> None:
        self.calls.append(("setbrake", (address, value)))

    def setfuel(self, address: int, value: int) -> None:
        self.calls.append(("setfuel", (address, value)))

    def setpos(self, address: int, position: int) -> None:
        self.calls.append(("setpos", (address, position)))

    def setlap(self, lap: int) -> None:
        self.calls.append(("setlap", (lap,)))

    def clrpos(self) -> None:
        self.calls.append(("clrpos", ()))

    def close(self) -> None:
        self.closed = True


def test_timer_and_status_pit_transitions_publish_standardized_events(tmp_path: Path) -> None:
    """ControlUnit.Timer and Status.pit transitions publish standardized IO & telemetry events."""
    paths.set_runtime_root(tmp_path)
    db_mgr = DatabaseManager()
    try:
        repo = CarreraDeviceRepository(db_manager=db_mgr)
        dev = repo.add_device(name="USB CU", device_path="/dev/ttyUSB0", device_id="cu_1")
        mqtt: Any = _StubMqtt(connected=True)

        fake_cu = _FakeControlUnit(
            "/dev/ttyUSB0",
            queue=[
                _FakeTimer(address=0, timestamp=1000, sector=1),
                _FakeTimer(address=1, timestamp=1200, sector=2),
                _FakeTimer(address=2, timestamp=1400, sector=3),
                _FakeStatus(
                    fuel=(15, 14, 15, 15, 15, 15, 15, 15),
                    start=0,
                    mode=FUEL_MODE | PIT_LANE_MODE,
                    pit=(False, True, False, False, False, False, False, False),
                    display=6,
                ),
                _FakeStatus(
                    fuel=(15, 15, 15, 15, 15, 15, 15, 15),
                    start=0,
                    mode=FUEL_MODE | PIT_LANE_MODE,
                    pit=(False, False, False, False, False, False, False, False),
                    display=6,
                ),
            ],
        )

        svc = CarreraDigitalService(
            repository=repo,
            mqtt_service=mqtt,
            control_unit_factory=lambda _p: fake_cu,
        )
        timers: list[tuple[str, int, int, int]] = []
        statuses: list[tuple[str, dict[str, Any]]] = []
        svc.timer_triggered.connect(lambda d, a, t, s: timers.append((d, a, t, s)))
        svc.status_updated.connect(lambda d, st: statuses.append((d, st)))

        for _ in range(5):
            svc.poll_once()

        # Firmware version captured on connect
        reloaded = repo.get_device(dev.id)
        assert reloaded is not None and reloaded.firmware_version == "5331"

        # 3 timers mapped to sf_gate, check_lane_1, check_lane_2
        assert timers == [("cu_1", 0, 1000, 1), ("cu_1", 1, 1200, 2), ("cu_1", 2, 1400, 3)]
        published_topics = [t for t, _p, _q, _r in mqtt.published]
        assert event_topic("carrera_digital", "cu_1", "sf_gate") in published_topics
        assert event_topic("carrera_digital", "cu_1", "check_lane_1") in published_topics
        assert event_topic("carrera_digital", "cu_1", "check_lane_2") in published_topics
        assert event_topic("carrera_digital", "cu_1", "pit_entry") in published_topics
        assert event_topic("carrera_digital", "cu_1", "pit_exit") in published_topics
        assert "moduslot/hardware/carrera/cu_1/status" in published_topics

        # Verify pit_entry payload carries car address=1
        pit_entry_payload = next(
            json.loads(p)
            for t, p, _q, _r in mqtt.published
            if t == event_topic("carrera_digital", "cu_1", "pit_entry")
        )
        assert pit_entry_payload["address"] == 1
        assert statuses[-1][1]["flags"]["FUEL_MODE"] is True
        assert statuses[-1][1]["flags"]["PIT_LANE_MODE"] is True

        # Dispatch every standardized output command to physical ControlUnit
        assert dispatch_carrera_output_command(svc, "cu_1", "start_lights", {"command": "start"})
        assert dispatch_carrera_output_command(svc, "cu_1", "start_lights", {"command": "reset"})
        assert dispatch_carrera_output_command(svc, "cu_1", "race_control", {"command": "pause"})
        assert dispatch_carrera_output_command(
            svc, "cu_1", "car_control", {"command": "set_speed", "address": 0, "value": 12}
        )
        assert dispatch_carrera_output_command(
            svc, "cu_1", "car_control", {"command": "set_brake", "address": 0, "value": 8}
        )
        assert dispatch_carrera_output_command(
            svc, "cu_1", "car_control", {"command": "set_fuel", "address": 0, "value": 10}
        )
        assert dispatch_carrera_output_command(
            svc, "cu_1", "position_tower", {"command": "set_pos", "address": 0, "position": 1}
        )
        assert dispatch_carrera_output_command(
            svc, "cu_1", "position_tower", {"command": "set_lap", "value": 5}
        )
        assert dispatch_carrera_output_command(svc, "cu_1", "position_tower", {"command": "clear"})

        assert ("start", ()) in fake_cu.calls
        assert ("reset", ()) in fake_cu.calls
        assert ("press", (svc.PACE_CAR_ESC_BUTTON_ID,)) in fake_cu.calls
        assert ("setspeed", (0, 12)) in fake_cu.calls
        assert ("setbrake", (0, 8)) in fake_cu.calls
        assert ("setfuel", (0, 10)) in fake_cu.calls
        assert ("setpos", (0, 1)) in fake_cu.calls
        assert ("setlap", (5,)) in fake_cu.calls
        assert ("clrpos", ()) in fake_cu.calls

        svc.stop_service()
        assert fake_cu.closed is True
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_virtual_cu_commands_error_recovery_and_dispatch_edge_cases(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Virtual CU commands, poll error recovery, dispatch guards, and scan wrapper work cleanly."""
    import sys
    from types import SimpleNamespace

    from modules.carrera_digital.service import _normalize_pit_tuple, scan_carrera_devices

    assert _normalize_pit_tuple(0b00000101) == (
        True,
        False,
        True,
        False,
        False,
        False,
        False,
        False,
    )
    assert _normalize_pit_tuple([True]) == (True, False, False, False, False, False, False, False)
    assert _normalize_pit_tuple("bad") == (False,) * 8

    # scan_carrera_devices with mocked carreralib.connection.scan
    fake_conn = SimpleNamespace(scan=lambda: ["/dev/ttyUSB0", "C6:34:FA:1D:1D:5D", ""])
    fake_pkg = SimpleNamespace(connection=fake_conn)
    monkeypatch.setitem(sys.modules, "carreralib", fake_pkg)
    assert scan_carrera_devices() == [
        ("/dev/ttyUSB0", "serial"),
        ("C6:34:FA:1D:1D:5D", "bluetooth"),
    ]

    paths.set_runtime_root(tmp_path)
    db_mgr = DatabaseManager()
    try:
        repo = CarreraDeviceRepository(db_manager=db_mgr)
        vdev = repo.add_virtual_device("Virt CU")
        pdev = repo.add_device(name="Flaky CU", device_path="/dev/ttyUSB9", device_id="flaky_1")
        mqtt: Any = _StubMqtt(connected=True)

        class _FlakyCu:
            def version(self) -> str:
                return "5331"

            def poll(self) -> Any:
                raise TimeoutError("serial timeout")

            def start(self) -> None:
                raise ConnectionError("lost link")

            def close(self) -> None:
                pass

        svc = CarreraDigitalService(
            repository=repo,
            mqtt_service=mqtt,
            control_unit_factory=lambda _p: _FlakyCu(),
        )
        # Poll error drops handle gracefully without raising
        svc.poll_once()
        assert svc.start_sequence(pdev.id) is False

        # Virtual CU handles every output command in memory
        assert dispatch_carrera_output_command(svc, vdev.id, "start_lights", {"command": "start"})
        assert dispatch_carrera_output_command(svc, vdev.id, "start_lights", {"command": "reset"})
        assert dispatch_carrera_output_command(svc, vdev.id, "race_control", {"command": "start"})
        assert dispatch_carrera_output_command(svc, vdev.id, "race_control", {"command": "pause"})
        assert dispatch_carrera_output_command(svc, vdev.id, "race_control", {"command": "reset"})
        assert dispatch_carrera_output_command(
            svc, vdev.id, "car_control", {"command": "set_speed", "address": 1, "value": 14}
        )
        assert dispatch_carrera_output_command(
            svc, vdev.id, "car_control", {"command": "set_brake", "address": 1, "value": 9}
        )
        assert dispatch_carrera_output_command(
            svc, vdev.id, "car_control", {"command": "set_fuel", "address": 1, "value": 7}
        )
        assert dispatch_carrera_output_command(
            svc, vdev.id, "position_tower", {"command": "set_pos", "address": 1, "position": 2}
        )
        assert dispatch_carrera_output_command(
            svc, vdev.id, "position_tower", {"command": "set_lap", "value": 3}
        )
        assert dispatch_carrera_output_command(svc, vdev.id, "position_tower", {"command": "clear"})

        # Invalid/unknown dispatch commands return False cleanly
        assert not dispatch_carrera_output_command(svc, vdev.id, "start_lights", {"command": "x"})
        assert not dispatch_carrera_output_command(svc, vdev.id, "race_control", {"command": "x"})
        assert not dispatch_carrera_output_command(svc, vdev.id, "car_control", {"command": "x"})
        assert not dispatch_carrera_output_command(
            svc, vdev.id, "car_control", {"command": "set_speed", "address": 0}
        )
        assert not dispatch_carrera_output_command(
            svc, vdev.id, "position_tower", {"command": "set_pos", "address": 0}
        )
        assert not dispatch_carrera_output_command(
            svc, vdev.id, "position_tower", {"command": "set_lap"}
        )
        assert not dispatch_carrera_output_command(
            svc, vdev.id, "position_tower", {"command": "unknown"}
        )
        assert not dispatch_carrera_output_command(svc, vdev.id, "unknown_ep", {"command": "start"})

        # connect_device for virtual device initializes virtual_state; connection errors return None
        assert svc.connect_device(vdev) is None
        assert vdev.id in svc.virtual_state

        def _failing_factory(_path: str) -> Any:
            raise ConnectionError("cannot open")

        svc_fail = CarreraDigitalService(
            repository=repo,
            mqtt_service=mqtt,
            control_unit_factory=_failing_factory,
        )
        assert svc_fail.connect_device(pdev) is None
        svc_fail.poll_once()

        # Disabling an active physical device closes and removes its stale handle on next poll_once
        closed_ids: list[str] = []

        class _ClosableCu:
            def version(self) -> str:
                return "5331"

            def poll(self) -> Any:
                return None

            def close(self) -> None:
                closed_ids.append("closed")

        svc_close = CarreraDigitalService(
            repository=repo,
            mqtt_service=mqtt,
            control_unit_factory=lambda _p: _ClosableCu(),
        )
        svc_close.poll_once()
        repo.set_device_enabled(pdev.id, False)
        svc_close.poll_once()
        assert closed_ids == ["closed"]
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
