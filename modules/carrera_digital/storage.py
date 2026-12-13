"""SQLite persistence and repository for configured Carrera DIGITAL Control Units."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from moduslot.services.db import DatabaseManager, get_db_manager

MODULE_ID = "carrera_digital"
_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


@dataclass(slots=True)
class CarreraDeviceRecord:
    """Persisted record representing a physical or virtual Carrera DIGITAL Control Unit."""

    id: str
    name: str
    device_path: str
    transport_type: str = "serial"
    firmware_version: str | None = None
    enabled: bool = True
    is_virtual: bool = False
    last_connected_at: str | None = None
    created_at: str | None = None


def infer_transport_type(device_path: str, *, is_virtual: bool = False) -> str:
    """Infer ``'virtual'``, ``'bluetooth'``, or ``'serial'`` from ``device_path``."""
    if is_virtual:
        return "virtual"
    cleaned = device_path.strip()
    if cleaned.lower().startswith("virtual://"):
        return "virtual"
    # Bluetooth MAC address format XX:XX:XX:XX:XX:XX or XX-XX-XX-XX-XX-XX
    parts = cleaned.replace("-", ":").split(":")
    if len(parts) == 6 and all(len(p) == 2 for p in parts):
        return "bluetooth"
    return "serial"


class CarreraDeviceRepository:
    """SQLite CRUD repository for ``configured_carrera_devices`` in ``carrera_digital.db``."""

    def __init__(self, db_manager: DatabaseManager | None = None) -> None:
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._run_migrations()

    def _run_migrations(self) -> None:
        if not _MIGRATIONS_DIR.is_dir():
            return
        scripts = [
            sql_file.read_text(encoding="utf-8")
            for sql_file in sorted(_MIGRATIONS_DIR.glob("*.sql"))
            if sql_file.is_file()
        ]
        if scripts:
            self._db_manager.run_migrations(MODULE_ID, scripts)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> CarreraDeviceRecord:
        return CarreraDeviceRecord(
            id=str(row[0]),
            name=str(row[1]),
            device_path=str(row[2]),
            transport_type=str(row[3] or "serial"),
            firmware_version=str(row[4]) if row[4] is not None else None,
            enabled=bool(row[5]),
            is_virtual=bool(row[6]),
            last_connected_at=str(row[7]) if row[7] is not None else None,
            created_at=str(row[8]) if row[8] is not None else None,
        )

    def get_all_devices(self) -> list[CarreraDeviceRecord]:
        """Return all configured Carrera Control Units ordered by creation time."""
        conn = self._db_manager.get_connection(MODULE_ID)
        rows = conn.execute(
            "SELECT id, name, device_path, transport_type, firmware_version, "
            "enabled, is_virtual, last_connected_at, created_at "
            "FROM configured_carrera_devices ORDER BY created_at ASC, name ASC;"
        ).fetchall()
        return [self._row_to_record(tuple(r)) for r in rows]

    def get_enabled_devices(self) -> list[CarreraDeviceRecord]:
        """Return only currently enabled Carrera Control Units."""
        return [dev for dev in self.get_all_devices() if dev.enabled]

    def get_device(self, device_id: str) -> CarreraDeviceRecord | None:
        """Look up a configured device by primary key ``id``."""
        conn = self._db_manager.get_connection(MODULE_ID)
        row = conn.execute(
            "SELECT id, name, device_path, transport_type, firmware_version, "
            "enabled, is_virtual, last_connected_at, created_at "
            "FROM configured_carrera_devices WHERE id = ?;",
            (device_id,),
        ).fetchone()
        return self._row_to_record(tuple(row)) if row is not None else None

    def add_device(
        self,
        *,
        name: str,
        device_path: str,
        transport_type: str | None = None,
        firmware_version: str | None = None,
        enabled: bool = True,
        is_virtual: bool = False,
        device_id: str | None = None,
    ) -> CarreraDeviceRecord:
        """Insert a new physical or virtual Carrera Control Unit."""
        cleaned_path = device_path.strip()
        if not cleaned_path:
            msg = "device_path must be a non-empty string."
            raise ValueError(msg)
        resolved_transport = (
            transport_type.strip().lower()
            if transport_type
            else infer_transport_type(cleaned_path, is_virtual=is_virtual)
        )
        resolved_id = (device_id or f"carrera_{uuid.uuid4().hex[:8]}").strip()
        resolved_name = name.strip() or f"Carrera CU ({cleaned_path})"
        conn = self._db_manager.get_connection(MODULE_ID)
        conn.execute(
            "INSERT INTO configured_carrera_devices "
            "(id, name, device_path, transport_type, firmware_version, enabled, is_virtual) "
            "VALUES (?, ?, ?, ?, ?, ?, ?);",
            (
                resolved_id,
                resolved_name,
                cleaned_path,
                resolved_transport,
                firmware_version,
                1 if enabled else 0,
                1 if is_virtual else 0,
            ),
        )
        conn.commit()
        record = self.get_device(resolved_id)
        assert record is not None
        return record

    def add_virtual_device(self, name: str | None = None) -> CarreraDeviceRecord:
        """Create and persist a new Virtual Carrera Control Unit."""
        existing = self.get_all_devices()
        virtual_count = sum(1 for d in existing if d.is_virtual) + 1
        token = uuid.uuid4().hex[:6]
        resolved_name = (name or "").strip() or f"Virtual Carrera CU {virtual_count}"
        return self.add_device(
            name=resolved_name,
            device_path=f"virtual://carrera_cu_{token}",
            transport_type="virtual",
            firmware_version="virtual-1.0",
            enabled=True,
            is_virtual=True,
            device_id=f"carrera_virtual_{token}",
        )

    def update_device_name(self, device_id: str, new_name: str) -> bool:
        """Rename a configured Control Unit."""
        cleaned = new_name.strip()
        if not cleaned:
            return False
        conn = self._db_manager.get_connection(MODULE_ID)
        cur = conn.execute(
            "UPDATE configured_carrera_devices SET name = ? WHERE id = ?;",
            (cleaned, device_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def set_device_enabled(self, device_id: str, enabled: bool) -> bool:
        """Enable or disable a configured Control Unit."""
        conn = self._db_manager.get_connection(MODULE_ID)
        cur = conn.execute(
            "UPDATE configured_carrera_devices SET enabled = ? WHERE id = ?;",
            (1 if enabled else 0, device_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def update_connection_timestamp(
        self,
        device_id: str,
        *,
        firmware_version: str | None = None,
    ) -> bool:
        """Record the latest connection timestamp and optional firmware version."""
        now_iso = datetime.now(UTC).isoformat()
        conn = self._db_manager.get_connection(MODULE_ID)
        if firmware_version is not None:
            cur = conn.execute(
                "UPDATE configured_carrera_devices "
                "SET last_connected_at = ?, firmware_version = ? WHERE id = ?;",
                (now_iso, firmware_version, device_id),
            )
        else:
            cur = conn.execute(
                "UPDATE configured_carrera_devices SET last_connected_at = ? WHERE id = ?;",
                (now_iso, device_id),
            )
        conn.commit()
        return cur.rowcount > 0

    def remove_device(self, device_id: str) -> bool:
        """Delete a configured Control Unit by ``device_id``."""
        conn = self._db_manager.get_connection(MODULE_ID)
        cur = conn.execute(
            "DELETE FROM configured_carrera_devices WHERE id = ?;",
            (device_id,),
        )
        conn.commit()
        return cur.rowcount > 0
