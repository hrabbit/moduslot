"""Unit tests for ``modules.inventory.db.InventoryDatabase``."""

from __future__ import annotations

from pathlib import Path

from modules.inventory.db import InventoryDatabase
from moduslot.core import paths

_SCALEXTRIC_STRAIGHT = {
    "part_number": "C8205",
    "brand_id": "scalextric",
    "system_id": "scalextric_sport_132",
    "scale": "1:32",
    "name": "Standard Straight 350mm",
    "category": "Straight",
}

_CARRERA_CURVE = {
    "part_number": "20571",
    "brand_id": "carrera",
    "system_id": "carrera_standard_124_132",
    "scales": ["1:24", "1:32"],
    "name": "Radius 1 Curve 60°",
    "category": "Curve",
}

_CARRERA_GO_STRAIGHT = {
    "part_number": "61602",
    "brand_id": "carrera",
    "system_id": "carrera_go",
    "scale": "1:43",
    "name": "GO!!! Standard Straight",
    "category": "Straight",
}


def test_default_path_resolves_under_moduslot_data_dir(tmp_path: Path) -> None:
    """Default InventoryDatabase isolates storage to ``<runtime_root>/data/inventory.db``."""
    paths.set_runtime_root(tmp_path)
    try:
        db = InventoryDatabase()
        try:
            assert db.db_path == (tmp_path / "data" / "inventory.db").resolve()
            assert db.db_path.is_file()
            mode = db._conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert str(mode).lower() == "wal"
        finally:
            db.close()
    finally:
        paths.set_runtime_root(None)


def test_set_quantity_and_preserve_location_notes(tmp_path: Path) -> None:
    """Setting quantity preserves existing location/notes and retains zero-quantity rows."""
    db = InventoryDatabase(db_path=tmp_path / "inventory.db")
    try:
        db.set_quantity(
            "c8205",
            _SCALEXTRIC_STRAIGHT,
            6,
            location="Box A",
            notes="Mint condition",
        )
        item = db.get_item("c8205")
        assert item is not None
        assert item["quantity_owned"] == 6
        assert item["location"] == "Box A"
        assert item["notes"] == "Mint condition"

        # Update quantity without passing location/notes -> preserves both
        db.set_quantity("c8205", _SCALEXTRIC_STRAIGHT, 0)
        zeroed = db.get_item("c8205")
        assert zeroed is not None
        assert zeroed["quantity_owned"] == 0
        assert zeroed["location"] == "Box A"
        assert zeroed["notes"] == "Mint condition"

        # Negative quantity clamps to 0; delete_if_zero removes row
        db.set_quantity("c8205", _SCALEXTRIC_STRAIGHT, -5, delete_if_zero=True)
        assert db.get_item("c8205") is None
    finally:
        db.close()


def test_adjust_quantity_atomic_and_zero_clamping(tmp_path: Path) -> None:
    """adjust_quantity atomically increments/decrements and clamps cleanly at 0."""
    db = InventoryDatabase(db_path=tmp_path / "inventory.db")
    try:
        assert db.adjust_quantity("c8205", _SCALEXTRIC_STRAIGHT, 4) == 4
        assert db.adjust_quantity("c8205", _SCALEXTRIC_STRAIGHT, 2) == 6
        assert db.adjust_quantity("c8205", _SCALEXTRIC_STRAIGHT, -10) == 0
        assert db.adjust_quantity("c8205", _SCALEXTRIC_STRAIGHT, -1) == 0

        item = db.get_item("c8205")
        assert item is not None
        assert item["quantity_owned"] == 0
    finally:
        db.close()


def test_update_metadata_and_get_inventory_filters(tmp_path: Path) -> None:
    """update_metadata and get_inventory filter across brand, scale, system, category, and text."""
    db = InventoryDatabase(db_path=tmp_path / "inventory.db")
    try:
        db.set_quantity("c8205", _SCALEXTRIC_STRAIGHT, 8, location="Garage Shelf 1")
        db.set_quantity("20571", _CARRERA_CURVE, 4, location="Closet Bin", notes="Wide radius")
        db.set_quantity("61602", _CARRERA_GO_STRAIGHT, 0, location="Attic")

        updated = db.update_metadata("c8205", _SCALEXTRIC_STRAIGHT, notes="Needs cleaning")
        assert updated["location"] == "Garage Shelf 1"
        assert updated["notes"] == "Needs cleaning"
        assert updated["quantity_owned"] == 8

        in_stock = db.get_inventory(in_stock_only=True)
        assert [r["part_id"] for r in in_stock] == ["20571", "c8205"]

        all_items = db.get_inventory(in_stock_only=False)
        assert len(all_items) == 3

        carrera_143 = db.get_inventory(in_stock_only=False, brand_id="carrera", scale="1:43")
        assert [r["part_id"] for r in carrera_143] == ["61602"]

        by_system = db.get_inventory(in_stock_only=True, system_id="scalextric_sport_132")
        assert [r["part_id"] for r in by_system] == ["c8205"]

        by_category = db.get_inventory(in_stock_only=True, category="Curve")
        assert [r["part_id"] for r in by_category] == ["20571"]

        by_note = db.get_inventory(in_stock_only=True, search_query="cleaning")
        assert [r["part_id"] for r in by_note] == ["c8205"]

        by_location = db.get_inventory(in_stock_only=True, search_query="closet")
        assert [r["part_id"] for r in by_location] == ["20571"]
    finally:
        db.close()


def test_get_summary_stats(tmp_path: Path) -> None:
    """get_summary_stats computes total_pieces, unique_skus, and sorted by_brand totals."""
    db = InventoryDatabase(db_path=tmp_path / "inventory.db")
    try:
        empty_stats = db.get_summary_stats()
        assert empty_stats == {"total_pieces": 0, "unique_skus": 0, "by_brand": {}}

        db.set_quantity("c8205", _SCALEXTRIC_STRAIGHT, 10)
        db.set_quantity("20571", _CARRERA_CURVE, 4)
        db.set_quantity("61602", _CARRERA_GO_STRAIGHT, 0)

        stats = db.get_summary_stats()
        assert stats["total_pieces"] == 14
        assert stats["unique_skus"] == 2
        assert stats["by_brand"] == {"scalextric": 10, "carrera": 4}
    finally:
        db.close()
