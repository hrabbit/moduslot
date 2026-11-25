"""SQLite schema migrations for the Race Manager & Telemetry module."""

from __future__ import annotations

MIGRATION_001_INITIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS race_manager_drivers (
    driver_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT,
    car_model TEXT,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS race_manager_heats (
    heat_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    start_time REAL,
    end_time REAL,
    settings_json TEXT
);

CREATE TABLE IF NOT EXISTS race_manager_laps (
    lap_id TEXT PRIMARY KEY,
    heat_id TEXT NOT NULL,
    lane_id INTEGER NOT NULL,
    driver_id TEXT NOT NULL,
    lap_number INTEGER NOT NULL,
    lap_time_ms INTEGER NOT NULL,
    is_best INTEGER NOT NULL DEFAULT 0,
    timestamp REAL NOT NULL,
    FOREIGN KEY(heat_id) REFERENCES race_manager_heats(heat_id)
);

CREATE INDEX IF NOT EXISTS idx_race_manager_laps_heat_lane
    ON race_manager_laps (heat_id, lane_id);

CREATE INDEX IF NOT EXISTS idx_race_manager_laps_heat_time
    ON race_manager_laps (heat_id, lap_time_ms);
"""

MIGRATIONS: tuple[str, ...] = (MIGRATION_001_INITIAL_SCHEMA,)


def get_migrations() -> list[str]:
    """Return the ordered list of SQL schema migration scripts for ``race_manager``."""
    return list(MIGRATIONS)
