"""SQLite persistence repository for configured ESP32 Relay controllers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from moduslot.services.db import DatabaseManager, get_db_manager

MODULE_ID = "esp32_relay"
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


@dataclass(frozen=True, slots=True)
class Esp32DeviceRecord:
    """Persisted configuration record for a real or virtual ESP32 controller."""

    device_id: str
    name: str
    topic_prefix: str
    enabled: bool = True
    is_virtual: bool = False
    created_at: str = ""


class Esp32DeviceRepository:
    """CRUD repository backed by ``~/.moduslot/data/esp32_relay.db``."""

    def __init__(self, db_manager: DatabaseManager | None = None) -> None:
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        scripts = [p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS_DIR.glob("*.sql"))]
        self._db_manager.run_migrations(MODULE_ID, scripts)

    def _conn(self):
        return self._db_manager.get_connection(MODULE_ID)

    def get_all_devices(self) -> list[Esp32DeviceRecord]:
        """Return all configured ESP32 devices ordered deterministically."""
        conn = self._conn()
        rows = conn.execute(
            "SELECT id, name, topic_prefix, enabled, is_virtual, created_at "
            "FROM configured_esp32_devices "
            "ORDER BY created_at ASC, id ASC"
        ).fetchall()
        return [
            Esp32DeviceRecord(
                device_id=str(row["id"]),
                name=str(row["name"]),
                topic_prefix=str(row["topic_prefix"]),
                enabled=bool(row["enabled"]),
                is_virtual=bool(row["is_virtual"]),
                created_at=str(row["created_at"] or ""),
            )
            for row in rows
        ]

    def get_enabled_devices(self) -> list[Esp32DeviceRecord]:
        """Return only currently enabled ESP32 devices."""
        return [d for d in self.get_all_devices() if d.enabled]

    def get_device(self, device_id: str) -> Esp32DeviceRecord | None:
        """Return a single configured device by ``device_id``, or ``None``."""
        cleaned = device_id.strip()
        if not cleaned:
            return None
        conn = self._conn()
        row = conn.execute(
            "SELECT id, name, topic_prefix, enabled, is_virtual, created_at "
            "FROM configured_esp32_devices WHERE id = ?",
            (cleaned,),
        ).fetchone()
        if row is None:
            return None
        return Esp32DeviceRecord(
            device_id=str(row["id"]),
            name=str(row["name"]),
            topic_prefix=str(row["topic_prefix"]),
            enabled=bool(row["enabled"]),
            is_virtual=bool(row["is_virtual"]),
            created_at=str(row["created_at"] or ""),
        )

    def add_device(
        self,
        name: str,
        topic_prefix: str,
        *,
        device_id: str | None = None,
        enabled: bool = True,
        is_virtual: bool = False,
    ) -> Esp32DeviceRecord:
        """Insert a new real or virtual ESP32 controller record."""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("Device name cannot be empty.")
        cleaned_prefix = topic_prefix.strip() or ("virtual" if is_virtual else "esp32/track")
        resolved_id = (
            device_id.strip()
            if isinstance(device_id, str) and device_id.strip()
            else f"esp32_{uuid.uuid4().hex[:8]}"
        )
        conn = self._conn()
        with conn:
            conn.execute(
                "INSERT INTO configured_esp32_devices "
                "(id, name, topic_prefix, enabled, is_virtual) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    resolved_id,
                    cleaned_name,
                    cleaned_prefix,
                    1 if enabled else 0,
                    1 if is_virtual else 0,
                ),
            )
        record = self.get_device(resolved_id)
        if record is None:
            raise RuntimeError(f"Failed to persist ESP32 device {resolved_id!r}")
        return record

    def add_virtual_device(self, name: str | None = None) -> Esp32DeviceRecord:
        """Create and persist a virtual ESP32 controller alongside any existing units."""
        existing_virtuals = [d for d in self.get_all_devices() if d.is_virtual]
        default_name = f"Virtual ESP32 {len(existing_virtuals) + 1}"
        resolved_name = name.strip() if isinstance(name, str) and name.strip() else default_name
        device_id = f"esp32_virtual_{uuid.uuid4().hex[:6]}"
        return self.add_device(
            resolved_name,
            "virtual",
            device_id=device_id,
            enabled=True,
            is_virtual=True,
        )

    def update_device_name(self, device_id: str, new_name: str) -> bool:
        """Rename a configured ESP32 device."""
        cleaned_id = device_id.strip()
        cleaned_name = new_name.strip()
        if not cleaned_id or not cleaned_name:
            return False
        conn = self._conn()
        with conn:
            cursor = conn.execute(
                "UPDATE configured_esp32_devices SET name = ? WHERE id = ?",
                (cleaned_name, cleaned_id),
            )
        return cursor.rowcount > 0

    def set_device_enabled(self, device_id: str, enabled: bool) -> bool:
        """Enable or disable a configured ESP32 device."""
        cleaned_id = device_id.strip()
        if not cleaned_id:
            return False
        conn = self._conn()
        with conn:
            cursor = conn.execute(
                "UPDATE configured_esp32_devices SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, cleaned_id),
            )
        return cursor.rowcount > 0

    def remove_device(self, device_id: str) -> bool:
        """Delete a configured ESP32 device by ``device_id``."""
        cleaned_id = device_id.strip()
        if not cleaned_id:
            return False
        conn = self._conn()
        with conn:
            cursor = conn.execute(
                "DELETE FROM configured_esp32_devices WHERE id = ?",
                (cleaned_id,),
            )
        return cursor.rowcount > 0
