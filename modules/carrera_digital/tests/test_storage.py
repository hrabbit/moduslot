"""Tests for Carrera Digital SQLite schema migrations and CarreraDeviceRepository CRUD."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.carrera_digital.storage import (
    CarreraDeviceRepository,
    infer_transport_type,
)
from moduslot.core import paths
from moduslot.services.db import DatabaseManager


def test_infer_transport_type() -> None:
    """Transport type inference distinguishes serial, BLE MAC, and virtual paths."""
    assert infer_transport_type("/dev/ttyUSB0") == "serial"
    assert infer_transport_type("COM3") == "serial"
    assert infer_transport_type("C6:34:FA:1D:1D:5D") == "bluetooth"
    assert infer_transport_type("virtual://cu_1") == "virtual"
    assert infer_transport_type("/dev/ttyUSB0", is_virtual=True) == "virtual"


def test_repository_crud_virtual_and_enable_disable(tmp_path: Path) -> None:
    """CarreraDeviceRepository supports migrations, add/virtual/rename/enable/timestamp/remove."""
    paths.set_runtime_root(tmp_path)
    db_mgr = DatabaseManager()
    try:
        repo = CarreraDeviceRepository(db_manager=db_mgr)
        assert repo.get_all_devices() == []

        usb = repo.add_device(name="Main USB CU", device_path="/dev/ttyUSB0")
        assert usb.transport_type == "serial"
        assert usb.enabled is True
        assert usb.is_virtual is False

        ble = repo.add_device(name="AppConnect CU", device_path="C6:34:FA:1D:1D:5D")
        assert ble.transport_type == "bluetooth"

        virt = repo.add_virtual_device()
        assert virt.is_virtual is True
        assert virt.transport_type == "virtual"
        assert "Virtual Carrera CU" in virt.name

        assert len(repo.get_all_devices()) == 3
        assert len(repo.get_enabled_devices()) == 3

        assert repo.set_device_enabled(ble.id, False) is True
        assert len(repo.get_enabled_devices()) == 2
        reloaded_ble = repo.get_device(ble.id)
        assert reloaded_ble is not None and reloaded_ble.enabled is False

        assert repo.update_device_name(usb.id, "Track 1 CU") is True
        assert repo.update_device_name(usb.id, "   ") is False
        reloaded_usb = repo.get_device(usb.id)
        assert reloaded_usb is not None and reloaded_usb.name == "Track 1 CU"

        assert repo.update_connection_timestamp(usb.id, firmware_version="5331") is True
        reloaded_usb = repo.get_device(usb.id)
        assert reloaded_usb is not None
        assert reloaded_usb.firmware_version == "5331"
        assert reloaded_usb.last_connected_at is not None

        assert repo.remove_device(ble.id) is True
        assert repo.get_device(ble.id) is None
        assert len(repo.get_all_devices()) == 2

        with pytest.raises(ValueError, match="device_path"):
            repo.add_device(name="Bad", device_path="   ")
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
