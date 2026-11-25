"""Isolated per-module SQLite connection pool and migration runner."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from pathlib import Path

from slotforge.core import paths
from slotforge.core.logger import get_logger

_logger = get_logger("services.db")

DEFAULT_BUSY_TIMEOUT_MS = 5000

_MIGRATIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS _schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _validate_module_id(module_id: str) -> str:
    """Validate and normalize a module identifier for SQLite storage."""
    cleaned = module_id.strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or cleaned in {".", ".."}:
        msg = f"Invalid module_id for database: {module_id!r}"
        raise ValueError(msg)
    return cleaned


def _split_sql_statements(script: str) -> list[str]:
    """Split a SQL migration script into individual complete statements."""
    statements: list[str] = []
    buffer = ""
    for chunk in script.split(";"):
        buffer = f"{buffer}{chunk};"
        if sqlite3.complete_statement(buffer):
            stmt = buffer.strip()
            if stmt != ";":
                statements.append(stmt)
            buffer = ""
    return statements


class DatabaseManager:
    """Manages isolated WAL-mode SQLite connections and atomic migrations per module."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._connections: dict[str, sqlite3.Connection] = {}

    def _resolve_db_path(self, module_id: str) -> Path:
        data_dir = paths.get_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / f"{module_id}.db"

    def get_connection(self, module_id: str) -> sqlite3.Connection:
        """Return a pooled WAL-mode SQLite connection for ``module_id``."""
        cleaned = _validate_module_id(module_id)
        with self._lock:
            existing = self._connections.get(cleaned)
            if existing is not None:
                return existing

            db_path = self._resolve_db_path(cleaned)
            conn = sqlite3.connect(
                db_path,
                check_same_thread=False,
                isolation_level=None,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS};")
            self._connections[cleaned] = conn
            _logger.debug("Opened SQLite connection for module %r at %s", cleaned, db_path)
            return conn

    def run_migrations(self, module_id: str, migrations: list[str]) -> None:
        """Apply sequential SQL migrations atomically for ``module_id``."""
        cleaned = _validate_module_id(module_id)
        with self._lock:
            conn = self.get_connection(cleaned)
            conn.execute(_MIGRATIONS_TABLE_SQL)
            applied_rows = conn.execute("SELECT version FROM _schema_migrations;").fetchall()
            applied_versions = {int(row[0]) for row in applied_rows}

            for version, script in enumerate(migrations, start=1):
                if version in applied_versions:
                    continue

                statements = _split_sql_statements(script)
                conn.execute("BEGIN;")
                try:
                    for statement in statements:
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO _schema_migrations (version) VALUES (?);",
                        (version,),
                    )
                    conn.execute("COMMIT;")
                except Exception:
                    conn.execute("ROLLBACK;")
                    _logger.error(
                        "Migration v%d failed for module %r; transaction rolled back.",
                        version,
                        cleaned,
                    )
                    raise

    def close_all(self) -> None:
        """Checkpoint WAL files and close all open SQLite connections managed by this pool."""
        with self._lock:
            for module_id, conn in list(self._connections.items()):
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.close()
                _logger.debug("Closed SQLite connection for module %r", module_id)
            self._connections.clear()


_db_lock = threading.Lock()
_db_manager_instance: DatabaseManager | None = None


def get_db_manager() -> DatabaseManager:
    """Return the process-wide ``DatabaseManager`` singleton."""
    global _db_manager_instance
    with _db_lock:
        if _db_manager_instance is None:
            _db_manager_instance = DatabaseManager()
        return _db_manager_instance


def reset_db_manager() -> None:
    """Close open connections and reset the global ``DatabaseManager`` singleton."""
    global _db_manager_instance
    with _db_lock:
        if _db_manager_instance is not None:
            _db_manager_instance.close_all()
            _db_manager_instance = None
