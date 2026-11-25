"""Unit tests for slotforge.services.db."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from slotforge.core import paths
from slotforge.services.db import (
    DEFAULT_BUSY_TIMEOUT_MS,
    DatabaseManager,
    get_db_manager,
    reset_db_manager,
)


def test_connection_creation_pragmas_and_pooling(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_connection creates isolated WAL-mode DBs and reuses pooled connections."""
    data_dir = tmp_path / "data"
    monkeypatch.setattr(paths, "get_data_dir", lambda: data_dir)

    manager = DatabaseManager()
    conn1 = manager.get_connection("telemetry")
    conn2 = manager.get_connection("telemetry")

    assert conn1 is conn2
    assert (data_dir / "telemetry.db").is_file()

    journal_mode = conn1.execute("PRAGMA journal_mode;").fetchone()[0]
    busy_timeout = conn1.execute("PRAGMA busy_timeout;").fetchone()[0]
    synchronous = conn1.execute("PRAGMA synchronous;").fetchone()[0]

    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) == DEFAULT_BUSY_TIMEOUT_MS
    assert int(synchronous) == 1  # NORMAL

    manager.close_all()


def test_migrations_tracking_idempotency_and_multi_statement(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """run_migrations tracks versions, runs idempotently, and handles multi-statement SQL."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    manager = DatabaseManager()

    migrations = [
        """
        CREATE TABLE laps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver TEXT NOT NULL,
            note TEXT NOT NULL
        );
        INSERT INTO laps (driver, note) VALUES ('Alice', 'sector1;sector2');
        """,
        "ALTER TABLE laps ADD COLUMN lap_ms INTEGER NOT NULL DEFAULT 0;",
    ]

    manager.run_migrations("race_control", migrations)
    # Re-running the same migrations is idempotent and does not duplicate rows or fail.
    manager.run_migrations("race_control", migrations)

    conn = manager.get_connection("race_control")
    version_rows = conn.execute(
        "SELECT version FROM _schema_migrations ORDER BY version;"
    ).fetchall()
    versions = [row["version"] for row in version_rows]
    assert versions == [1, 2]

    rows = conn.execute("SELECT driver, note, lap_ms FROM laps;").fetchall()
    assert len(rows) == 1
    assert rows[0]["driver"] == "Alice"
    assert rows[0]["note"] == "sector1;sector2"
    assert rows[0]["lap_ms"] == 0

    manager.close_all()


def test_migration_rolls_back_atomically_on_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A failing migration rolls back all statements in that migration and leaves history intact."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    manager = DatabaseManager()

    v1 = "CREATE TABLE events (id INTEGER PRIMARY KEY, label TEXT NOT NULL);"
    failing_v2 = """
        INSERT INTO events (id, label) VALUES (1, 'should_rollback');
        INSERT INTO nonexistent_table (id) VALUES (1);
    """

    manager.run_migrations("timing", [v1])
    with pytest.raises(sqlite3.OperationalError):
        manager.run_migrations("timing", [v1, failing_v2])

    conn = manager.get_connection("timing")
    version_rows = conn.execute(
        "SELECT version FROM _schema_migrations ORDER BY version;"
    ).fetchall()
    versions = [row["version"] for row in version_rows]
    assert versions == [1]
    count = conn.execute("SELECT COUNT(*) FROM events;").fetchone()[0]
    assert count == 0

    manager.close_all()


def test_multi_module_isolation_and_close_all(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Different module IDs write to separate SQLite files and close_all releases handles."""
    data_dir = tmp_path / "data"
    monkeypatch.setattr(paths, "get_data_dir", lambda: data_dir)

    manager = DatabaseManager()
    manager.run_migrations("mod_a", ["CREATE TABLE a_only (id INTEGER PRIMARY KEY);"])
    manager.run_migrations("mod_b", ["CREATE TABLE b_only (id INTEGER PRIMARY KEY);"])

    assert (data_dir / "mod_a.db").is_file()
    assert (data_dir / "mod_b.db").is_file()

    conn_a = manager.get_connection("mod_a")
    conn_b = manager.get_connection("mod_b")
    assert conn_a is not conn_b

    tables_query = "SELECT name FROM sqlite_master WHERE type='table';"
    tables_a = {row[0] for row in conn_a.execute(tables_query).fetchall()}
    tables_b = {row[0] for row in conn_b.execute(tables_query).fetchall()}
    assert "a_only" in tables_a and "b_only" not in tables_a
    assert "b_only" in tables_b and "a_only" not in tables_b

    manager.close_all()
    with pytest.raises(sqlite3.ProgrammingError):
        conn_a.execute("SELECT 1;")


@pytest.mark.parametrize("bad_id", ["", "   ", ".", "..", "../escape", "a/b", "a\\b"])
def test_invalid_module_id_rejected(bad_id: str) -> None:
    """Invalid module identifiers raise ValueError."""
    manager = DatabaseManager()
    with pytest.raises(ValueError, match="Invalid module_id"):
        manager.get_connection(bad_id)


def test_db_manager_singleton_and_reset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_db_manager returns a singleton and reset_db_manager closes connections and resets it."""
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    first = get_db_manager()
    second = get_db_manager()
    assert first is second

    conn = first.get_connection("singleton_mod")
    reset_db_manager()

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1;")

    third = get_db_manager()
    assert third is not first
