"""Unit tests for Scalextric ARC PRO isolated SQLite storage and DeviceRepository."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from modules.scalextric_arc_pro.storage import (
    DeviceRepository,
    load_migrations,
    normalize_mac_address,
)
from slotforge.core import paths
from slotforge.services.db import DatabaseManager


def _make_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[DeviceRepository, DatabaseManager]:
    data_dir = tmp_path / "data"
    monkeypatch.setattr(paths, "get_data_dir", lambda: data_dir)
    db_manager = DatabaseManager()
    repo = DeviceRepository(db_manager=db_manager)
    return repo, db_manager


def test_migrations_create_wal_db_and_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, db_manager = _make_repo(tmp_path, monkeypatch)
    try:
        db_file = tmp_path / "data" / "scalextric_arc_pro.db"
        assert db_file.is_file()
        assert len(load_migrations()) >= 1

        journal_mode = repo.connection.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"

        # Re-running schema initialization is idempotent
        repo.initialize_schema()
        assert repo.get_all_devices() == []
    finally:
        db_manager.close_all()


def test_crud_operations_and_timestamps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, db_manager = _make_repo(tmp_path, monkeypatch)
    try:
        created = repo.add_device(
            device_id="dev-1",
            name="Main Track",
            mac_address="aa:bb:cc:dd:ee:ff",
            firmware_version="1.4.2",
        )
        assert created["id"] == "dev-1"
        assert created["name"] == "Main Track"
        assert created["mac_address"] == "AA:BB:CC:DD:EE:FF"
        assert created["firmware_version"] == "1.4.2"
        assert created["last_connected_at"] is None
        assert created["created_at"] is not None

        assert repo.get_device("dev-1") is not None
        assert repo.get_device_by_mac("AA:BB:CC:DD:EE:FF") is not None
        assert repo.get_configured_mac_addresses() == {"AA:BB:CC:DD:EE:FF"}
        assert len(repo.get_all_devices()) == 1

        repo.update_connection_timestamp("dev-1")
        updated = repo.get_device("dev-1")
        assert updated is not None
        assert updated["last_connected_at"] is not None

        repo.update_device_name("dev-1", "Basement Circuit")
        renamed = repo.get_device("dev-1")
        assert renamed is not None
        assert renamed["name"] == "Basement Circuit"

        repo.remove_device("dev-1")
        assert repo.get_device("dev-1") is None
        assert repo.get_all_devices() == []
    finally:
        db_manager.close_all()


def test_renaming_uniqueness_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, db_manager = _make_repo(tmp_path, monkeypatch)
    try:
        repo.add_device("dev-1", "Track Alpha", "11:22:33:44:55:66", "1.0")
        repo.add_device("dev-2", "Track Beta", "AA:BB:CC:11:22:33", "1.1")

        # Duplicate MAC raises IntegrityError
        with pytest.raises(sqlite3.IntegrityError):
            repo.add_device("dev-3", "Track Gamma", "11:22:33:44:55:66")

        # Duplicate name on add raises ValueError
        with pytest.raises(ValueError, match="already exists"):
            repo.add_device("dev-3", "track alpha", "99:88:77:66:55:44")

        # Duplicate name on rename raises ValueError (case-insensitive)
        with pytest.raises(ValueError, match="already exists"):
            repo.update_device_name("dev-2", "TRACK ALPHA")

        # Renaming to own name (different casing) is allowed
        repo.update_device_name("dev-1", "Track ALPHA")
        assert repo.get_device("dev-1")["name"] == "Track ALPHA"

        # Empty/invalid inputs raise ValueError or KeyError
        with pytest.raises(ValueError):
            normalize_mac_address("   ")
        with pytest.raises(ValueError):
            repo.add_device("", "Valid", "00:11:22:33:44:55")
        with pytest.raises(ValueError):
            repo.update_device_name("dev-1", "   ")
        with pytest.raises(KeyError):
            repo.update_device_name("missing-id", "New Name")
        with pytest.raises(KeyError):
            repo.update_connection_timestamp("missing-id")
    finally:
        db_manager.close_all()


def test_generate_unique_default_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, db_manager = _make_repo(tmp_path, monkeypatch)
    try:
        first = repo.generate_unique_default_name("00:11:22:33:A1:B2")
        assert first == "ARC PRO - A1B2"
        repo.add_device("dev-1", first, "00:11:22:33:A1:B2")

        second = repo.generate_unique_default_name("FF:EE:DD:CC:A1:B2")
        assert second == "ARC PRO - A1B2 (2)"
    finally:
        db_manager.close_all()
