"""Isolated SQLite storage and device repository for Scalextric ARC PRO."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from slotforge.services.db import DatabaseManager, get_db_manager

MODULE_ID = "scalextric_arc_pro"
_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def load_migrations() -> list[str]:
    """Load ordered SQL migration scripts from ``migrations/``."""
    migration_files = sorted(_MIGRATIONS_DIR.glob("*.sql"))
    return [path.read_text(encoding="utf-8") for path in migration_files]


def normalize_mac_address(mac_address: str) -> str:
    """Normalize a BLE MAC address or platform UUID to stripped uppercase."""
    cleaned = mac_address.strip().upper()
    if not cleaned:
        msg = "MAC address must be a non-empty string."
        raise ValueError(msg)
    return cleaned


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "mac_address": str(row["mac_address"]),
        "firmware_version": row["firmware_version"],
        "last_connected_at": row["last_connected_at"],
        "created_at": row["created_at"],
    }


class DeviceRepository:
    """CRUD repository for configured Scalextric ARC PRO powerbase devices."""

    def __init__(
        self,
        db_manager: DatabaseManager | None = None,
        *,
        module_id: str = MODULE_ID,
    ) -> None:
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._module_id = module_id
        self.initialize_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        """Return the isolated WAL-mode SQLite connection for this module."""
        return self._db_manager.get_connection(self._module_id)

    def initialize_schema(self) -> None:
        """Run all pending SQL migrations atomically."""
        self._db_manager.run_migrations(self._module_id, load_migrations())

    def get_all_devices(self) -> list[dict[str, Any]]:
        """Return all configured ARC PRO devices ordered by creation time and name."""
        rows = self.connection.execute(
            """
            SELECT id, name, mac_address, firmware_version, last_connected_at, created_at
            FROM configured_devices
            ORDER BY created_at ASC, name ASC;
            """
        ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        """Return a single configured device by ``device_id``, or ``None``."""
        row = self.connection.execute(
            """
            SELECT id, name, mac_address, firmware_version, last_connected_at, created_at
            FROM configured_devices
            WHERE id = ?;
            """,
            (device_id,),
        ).fetchone()
        return _row_to_dict(row) if row is not None else None

    def get_device_by_mac(self, mac_address: str) -> dict[str, Any] | None:
        """Return a configured device matching ``mac_address`` (case-insensitive), or ``None``."""
        normalized = normalize_mac_address(mac_address)
        row = self.connection.execute(
            """
            SELECT id, name, mac_address, firmware_version, last_connected_at, created_at
            FROM configured_devices
            WHERE UPPER(mac_address) = ?;
            """,
            (normalized,),
        ).fetchone()
        return _row_to_dict(row) if row is not None else None

    def get_configured_mac_addresses(self) -> set[str]:
        """Return the set of normalized MAC addresses currently registered."""
        rows = self.connection.execute("SELECT mac_address FROM configured_devices;").fetchall()
        return {str(row["mac_address"]).strip().upper() for row in rows}

    def _ensure_unique_name(self, name: str, *, exclude_id: str | None = None) -> str:
        cleaned = name.strip()
        if not cleaned:
            msg = "Device name must be a non-empty string."
            raise ValueError(msg)
        if exclude_id is None:
            row = self.connection.execute(
                "SELECT id FROM configured_devices WHERE LOWER(name) = LOWER(?);",
                (cleaned,),
            ).fetchone()
        else:
            row = self.connection.execute(
                "SELECT id FROM configured_devices WHERE LOWER(name) = LOWER(?) AND id != ?;",
                (cleaned, exclude_id),
            ).fetchone()
        if row is not None:
            msg = f"A configured device named {cleaned!r} already exists."
            raise ValueError(msg)
        return cleaned

    def generate_unique_default_name(self, mac_address: str) -> str:
        """Build a unique default name such as ``'ARC PRO - A1B2'`` from ``mac_address``."""
        alnum = "".join(ch for ch in normalize_mac_address(mac_address) if ch.isalnum())
        suffix = alnum[-4:] if len(alnum) >= 4 else (alnum or "0000")
        base_name = f"ARC PRO - {suffix}"
        existing_lower = {dev["name"].strip().lower() for dev in self.get_all_devices()}
        if base_name.lower() not in existing_lower:
            return base_name
        counter = 2
        while f"{base_name} ({counter})".lower() in existing_lower:
            counter += 1
        return f"{base_name} ({counter})"

    def add_device(
        self,
        device_id: str,
        name: str,
        mac_address: str,
        firmware_version: str | None = None,
    ) -> dict[str, Any]:
        """Insert a new configured ARC PRO device and return the persisted record."""
        cleaned_id = device_id.strip()
        if not cleaned_id:
            msg = "Device ID must be a non-empty string."
            raise ValueError(msg)
        cleaned_name = self._ensure_unique_name(name)
        normalized_mac = normalize_mac_address(mac_address)
        cleaned_fw = firmware_version.strip() if isinstance(firmware_version, str) else None

        self.connection.execute(
            """
            INSERT INTO configured_devices (id, name, mac_address, firmware_version)
            VALUES (?, ?, ?, ?);
            """,
            (cleaned_id, cleaned_name, normalized_mac, cleaned_fw or None),
        )
        created = self.get_device(cleaned_id)
        if created is None:  # pragma: no cover - defensive invariant
            msg = f"Failed to retrieve newly inserted device {cleaned_id!r}."
            raise RuntimeError(msg)
        return created

    def update_device_name(self, device_id: str, new_name: str) -> None:
        """Rename an existing configured device, enforcing non-empty unique names."""
        if self.get_device(device_id) is None:
            msg = f"Configured device {device_id!r} does not exist."
            raise KeyError(msg)
        cleaned_name = self._ensure_unique_name(new_name, exclude_id=device_id)
        self.connection.execute(
            "UPDATE configured_devices SET name = ? WHERE id = ?;",
            (cleaned_name, device_id),
        )

    def update_connection_timestamp(self, device_id: str) -> None:
        """Update ``last_connected_at`` to the current UTC ISO-8601 timestamp."""
        if self.get_device(device_id) is None:
            msg = f"Configured device {device_id!r} does not exist."
            raise KeyError(msg)
        now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        self.connection.execute(
            "UPDATE configured_devices SET last_connected_at = ? WHERE id = ?;",
            (now_iso, device_id),
        )

    def remove_device(self, device_id: str) -> None:
        """Delete a configured device by ``device_id``."""
        self.connection.execute(
            "DELETE FROM configured_devices WHERE id = ?;",
            (device_id,),
        )
