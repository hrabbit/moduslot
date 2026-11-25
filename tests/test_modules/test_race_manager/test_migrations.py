"""SQLite migration tests for the Race Manager module."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from modules.race_manager.migrations import get_migrations
from slotforge.services.db import DatabaseManager


def test_migrations_create_tables_indexes_and_foreign_keys(
    isolated_runtime_root: Path,
) -> None:
    db_manager = DatabaseManager()
    try:
        migrations = get_migrations()
        assert len(migrations) == 1

        db_manager.run_migrations("race_manager", migrations)
        # Re-running migrations must be idempotent
        db_manager.run_migrations("race_manager", migrations)

        conn = db_manager.get_connection("race_manager")
        conn.execute("PRAGMA foreign_keys = ON;")

        # Verify WAL mode and isolated db location
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"
        assert (isolated_runtime_root / "data" / "race_manager.db").is_file()

        # Verify tables exist
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }
        assert "race_manager_drivers" in tables
        assert "race_manager_heats" in tables
        assert "race_manager_laps" in tables

        # Verify indexes exist
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index';"
            ).fetchall()
        }
        assert "idx_race_manager_laps_heat_lane" in indexes
        assert "idx_race_manager_laps_heat_time" in indexes

        # Verify foreign key constraint on race_manager_laps -> race_manager_heats
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO race_manager_laps (
                    lap_id, heat_id, lane_id, driver_id, lap_number,
                    lap_time_ms, is_best, timestamp
                )
                VALUES ('lap_bad', 'missing_heat', 1, 'drv_1', 1, 5000, 1, 1000.0);
                """
            )

        # Insert valid heat then valid lap
        conn.execute(
            """
            INSERT INTO race_manager_heats (
                heat_id, name, status, start_time, end_time, settings_json
            )
            VALUES ('heat_ok', 'Test Heat', 'running', 1000.0, NULL, '{}');
            """
        )
        conn.execute(
            """
            INSERT INTO race_manager_laps (
                lap_id, heat_id, lane_id, driver_id, lap_number,
                lap_time_ms, is_best, timestamp
            )
            VALUES ('lap_ok', 'heat_ok', 1, 'drv_1', 1, 5000, 1, 1005.0);
            """
        )
        row = conn.execute(
            "SELECT lap_time_ms FROM race_manager_laps WHERE lap_id = 'lap_ok';"
        ).fetchone()
        assert row is not None
        assert int(row["lap_time_ms"]) == 5000
    finally:
        db_manager.close_all()
