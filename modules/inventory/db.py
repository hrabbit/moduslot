"""Dedicated SQLite persistence layer for the Physical Inventory module."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from pathlib import Path
from typing import Any

from moduslot.core import paths
from moduslot.core.logger import get_logger

_logger = get_logger("modules.inventory.db")

DEFAULT_BUSY_TIMEOUT_MS = 5000

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS inventory_items (
    part_id TEXT PRIMARY KEY,
    part_number TEXT NOT NULL,
    brand_id TEXT NOT NULL,
    system_id TEXT NOT NULL,
    scale TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    quantity_owned INTEGER NOT NULL DEFAULT 0,
    location TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_inventory_brand ON inventory_items(brand_id);
CREATE INDEX IF NOT EXISTS idx_inventory_scale ON inventory_items(scale);
CREATE INDEX IF NOT EXISTS idx_inventory_qty ON inventory_items(quantity_owned);
"""


def _extract_meta_fields(
    part_id: str, part_meta: dict[str, Any]
) -> tuple[str, str, str, str, str, str]:
    """Normalize metadata fields from a catalog part dictionary for SQLite storage."""
    part_number = str(part_meta.get("part_number") or part_id).strip() or part_id
    brand_id = str(part_meta.get("brand_id") or part_meta.get("brand") or "unknown").strip()
    system_id = str(part_meta.get("system_id") or "").strip()

    raw_scale = part_meta.get("scale")
    if not raw_scale:
        scales = part_meta.get("scales")
        if isinstance(scales, list) and scales:
            raw_scale = scales[0]
    scale = str(raw_scale or "1:32").strip() or "1:32"

    name = str(part_meta.get("name") or part_number).strip() or part_number
    category = str(part_meta.get("category") or "Uncategorized").strip() or "Uncategorized"
    return part_number, brand_id, system_id, scale, name, category


class InventoryDatabase:
    """Thread-safe SQLite database container isolated at ``~/.moduslot/data/inventory.db``."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        if db_path is None:
            resolved = paths.get_data_dir() / "inventory.db"
        else:
            resolved = Path(db_path).expanduser().resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = resolved
        self._conn = self._open_connection(resolved)
        self._ensure_schema()

    @property
    def db_path(self) -> Path:
        """Return the resolved filesystem path of ``inventory.db``."""
        return self._db_path

    @staticmethod
    def _open_connection(db_path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(
            db_path,
            check_same_thread=False,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS};")
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA_SQL)

    def get_item(self, part_id: str) -> dict[str, Any] | None:
        """Return a single inventory record by ``part_id``, or ``None`` if absent."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM inventory_items WHERE part_id = ?;",
                (part_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def set_quantity(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        quantity: int,
        location: str | None = None,
        notes: str | None = None,
        *,
        delete_if_zero: bool = False,
    ) -> None:
        """Insert or update an inventory record with ``quantity`` clamped at ``>= 0``.

        When ``quantity == 0`` and ``delete_if_zero`` is ``False`` (default), the row is
        preserved with ``quantity_owned = 0`` so user ``location`` and ``notes`` are retained.
        When ``location`` or ``notes`` is ``None``, existing stored values are preserved.
        """
        clamped = max(0, int(quantity))
        part_number, brand_id, system_id, scale, name, category = _extract_meta_fields(
            part_id, part_meta
        )

        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                if clamped == 0 and delete_if_zero:
                    self._conn.execute(
                        "DELETE FROM inventory_items WHERE part_id = ?;",
                        (part_id,),
                    )
                    self._conn.execute("COMMIT;")
                    return

                existing = self._conn.execute(
                    "SELECT location, notes FROM inventory_items WHERE part_id = ?;",
                    (part_id,),
                ).fetchone()

                resolved_location = (
                    location
                    if location is not None
                    else (str(existing["location"]) if existing is not None else "")
                )
                resolved_notes = (
                    notes
                    if notes is not None
                    else (str(existing["notes"]) if existing is not None else "")
                )

                self._conn.execute(
                    """
                    INSERT INTO inventory_items (
                        part_id, part_number, brand_id, system_id, scale,
                        name, category, quantity_owned, location, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(part_id) DO UPDATE SET
                        part_number = excluded.part_number,
                        brand_id = excluded.brand_id,
                        system_id = excluded.system_id,
                        scale = excluded.scale,
                        name = excluded.name,
                        category = excluded.category,
                        quantity_owned = excluded.quantity_owned,
                        location = excluded.location,
                        notes = excluded.notes,
                        updated_at = CURRENT_TIMESTAMP;
                    """,
                    (
                        part_id,
                        part_number,
                        brand_id,
                        system_id,
                        scale,
                        name,
                        category,
                        clamped,
                        resolved_location,
                        resolved_notes,
                    ),
                )
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def adjust_quantity(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        delta: int,
    ) -> int:
        """Atomically increment or decrement ``quantity_owned`` clamped at ``0``.

        Returns the resulting ``quantity_owned``.
        """
        part_number, brand_id, system_id, scale, name, category = _extract_meta_fields(
            part_id, part_meta
        )
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                row = self._conn.execute(
                    "SELECT quantity_owned, location, notes "
                    "FROM inventory_items WHERE part_id = ?;",
                    (part_id,),
                ).fetchone()

                current_qty = int(row["quantity_owned"]) if row is not None else 0
                new_qty = max(0, current_qty + int(delta))
                location = str(row["location"]) if row is not None else ""
                notes = str(row["notes"]) if row is not None else ""

                self._conn.execute(
                    """
                    INSERT INTO inventory_items (
                        part_id, part_number, brand_id, system_id, scale,
                        name, category, quantity_owned, location, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(part_id) DO UPDATE SET
                        part_number = excluded.part_number,
                        brand_id = excluded.brand_id,
                        system_id = excluded.system_id,
                        scale = excluded.scale,
                        name = excluded.name,
                        category = excluded.category,
                        quantity_owned = excluded.quantity_owned,
                        updated_at = CURRENT_TIMESTAMP;
                    """,
                    (
                        part_id,
                        part_number,
                        brand_id,
                        system_id,
                        scale,
                        name,
                        category,
                        new_qty,
                        location,
                        notes,
                    ),
                )
                self._conn.execute("COMMIT;")
                return new_qty
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def update_metadata(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        *,
        location: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Update inline ``location`` and/or ``notes`` for ``part_id`` without altering quantity."""
        with self._lock:
            existing = self.get_item(part_id)
            qty = int(existing["quantity_owned"]) if existing is not None else 0
            self.set_quantity(
                part_id,
                part_meta,
                qty,
                location=location,
                notes=notes,
            )
            updated = self.get_item(part_id)
            return updated if updated is not None else {}

    def get_inventory(
        self,
        in_stock_only: bool = True,
        brand_id: str | None = None,
        scale: str | None = None,
        system_id: str | None = None,
        category: str | None = None,
        search_query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query stored inventory records with optional multi-facet filtering."""
        clauses: list[str] = []
        params: list[Any] = []

        if in_stock_only:
            clauses.append("quantity_owned > 0")
        if brand_id and brand_id.strip().lower() not in {"all", "*"}:
            clauses.append("LOWER(brand_id) = LOWER(?)")
            params.append(brand_id.strip())
        if scale and scale.strip().lower() not in {"all", "*"}:
            clauses.append("LOWER(scale) = LOWER(?)")
            params.append(scale.strip())
        if system_id and system_id.strip().lower() not in {"all", "*"}:
            clauses.append("LOWER(system_id) = LOWER(?)")
            params.append(system_id.strip())
        if category and category.strip().lower() not in {"all", "*"}:
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category.strip())
        if search_query and search_query.strip():
            like_pattern = f"%{search_query.strip().lower()}%"
            clauses.append(
                "("
                "LOWER(part_number) LIKE ? OR "
                "LOWER(name) LIKE ? OR "
                "LOWER(location) LIKE ? OR "
                "LOWER(notes) LIKE ?"
                ")"
            )
            params.extend([like_pattern, like_pattern, like_pattern, like_pattern])

        sql = "SELECT * FROM inventory_items"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY LOWER(brand_id), LOWER(scale), LOWER(category), LOWER(part_number);"

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def get_all_records(self) -> dict[str, dict[str, Any]]:
        """Return all stored inventory records keyed by ``part_id``."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM inventory_items;").fetchall()
            return {str(row["part_id"]): dict(row) for row in rows}

    def get_summary_stats(self) -> dict[str, Any]:
        """Return aggregate counts: ``total_pieces``, ``unique_skus``, and ``by_brand``."""
        with self._lock:
            agg = self._conn.execute(
                """
                SELECT
                    COALESCE(SUM(quantity_owned), 0) AS total_pieces,
                    COUNT(CASE WHEN quantity_owned > 0 THEN 1 END) AS unique_skus
                FROM inventory_items;
                """
            ).fetchone()
            brand_rows = self._conn.execute(
                """
                SELECT brand_id, SUM(quantity_owned) AS qty
                FROM inventory_items
                WHERE quantity_owned > 0
                GROUP BY brand_id
                ORDER BY qty DESC, LOWER(brand_id) ASC;
                """
            ).fetchall()

            return {
                "total_pieces": int(agg["total_pieces"]) if agg is not None else 0,
                "unique_skus": int(agg["unique_skus"]) if agg is not None else 0,
                "by_brand": {str(r["brand_id"]): int(r["qty"]) for r in brand_rows},
            }

    def close(self) -> None:
        """Checkpoint WAL and close the underlying SQLite connection."""
        with self._lock:
            with contextlib.suppress(sqlite3.Error):
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            with contextlib.suppress(sqlite3.Error):
                self._conn.close()
            _logger.debug("Closed inventory database at %s", self._db_path)
