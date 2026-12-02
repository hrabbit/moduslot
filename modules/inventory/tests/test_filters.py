"""Unit tests for catalog merging and multi-facet filtering in ``modules.inventory.engine``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.inventory.engine import (
    InventoryEngine,
    filter_inventory_items,
    merge_catalog_and_inventory,
)


class _StubPartsEngine:
    """Minimal in-memory parts_manager engine stub for isolated filter tests."""

    def get_brands(self) -> list[dict[str, Any]]:
        return [
            {"brand_id": "carrera", "name": "Carrera"},
            {"brand_id": "scalextric", "name": "Scalextric"},
        ]

    def get_systems(self) -> list[dict[str, Any]]:
        return [
            {
                "system_id": "scalextric_sport_132",
                "brand_id": "scalextric",
                "name": "Scalextric Sport",
            },
            {
                "system_id": "carrera_go",
                "brand_id": "carrera",
                "name": "Carrera GO!!!",
            },
        ]

    def get_catalog(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "c8205",
                "part_number": "C8205",
                "brand_id": "scalextric",
                "brand": "Scalextric",
                "system_id": "scalextric_sport_132",
                "scales": ["1:32"],
                "name": "Standard Straight 350mm",
                "category": "Straight",
            },
            {
                "id": "c8206",
                "part_number": "C8206",
                "brand_id": "scalextric",
                "brand": "Scalextric",
                "system_id": "scalextric_sport_132",
                "scales": ["1:32"],
                "name": "R2 Curve 45°",
                "category": "Curve",
            },
            {
                "id": "61602",
                "part_number": "61602",
                "brand_id": "carrera",
                "brand": "Carrera",
                "system_id": "carrera_go",
                "scales": ["1:43"],
                "name": "GO!!! Straight 342mm",
                "category": "Straight",
            },
            {
                "id": "c8228",
                "part_number": "C8228",
                "brand_id": "scalextric",
                "brand": "Scalextric",
                "system_id": "scalextric_sport_132",
                "scales": ["1:32"],
                "name": "Outer Border R2 45°",
                "category": "Border",
            },
        ]


def test_merge_catalog_and_inventory_preserves_unowned_and_orphaned_records() -> None:
    """Catalog parts merge with DB counts, and orphaned DB records remain visible."""
    stub = _StubPartsEngine()
    db_records = {
        "c8205": {
            "part_id": "c8205",
            "part_number": "C8205",
            "brand_id": "scalextric",
            "system_id": "scalextric_sport_132",
            "scale": "1:32",
            "name": "Standard Straight 350mm",
            "category": "Straight",
            "quantity_owned": 5,
            "location": "Shelf 1",
            "notes": "Good",
            "updated_at": "2026-12-01",
        },
        "custom_legacy": {
            "part_id": "custom_legacy",
            "part_number": "LEG-01",
            "brand_id": "ninco",
            "system_id": "ninco_classic",
            "scale": "1:32",
            "name": "Legacy Ninco Straight",
            "category": "Straight",
            "quantity_owned": 2,
            "location": "Box Z",
            "notes": "Vintage",
            "updated_at": "2026-12-01",
        },
    }

    merged = merge_catalog_and_inventory(stub.get_catalog(), db_records)
    by_id = {item["part_id"]: item for item in merged}

    assert len(merged) == 5
    assert by_id["c8205"]["quantity_owned"] == 5
    assert by_id["c8205"]["location"] == "Shelf 1"
    assert by_id["c8206"]["quantity_owned"] == 0
    assert by_id["custom_legacy"]["quantity_owned"] == 2


def test_multi_facet_filtering_brand_scale_system_category_and_text(tmp_path: Path) -> None:
    """InventoryEngine filters accurately across all facets and live search queries."""
    engine = InventoryEngine(
        db_path=tmp_path / "inventory.db",
        parts_engine=_StubPartsEngine(),
    )
    try:
        engine.refresh_catalog()
        all_items = engine.get_merged_items(in_stock_only=False)
        assert len(all_items) == 4

        by_id = {item["part_id"]: item for item in all_items}
        engine.set_quantity("c8205", by_id["c8205"], 6, location="Bin Alpha", notes="Clean rails")
        engine.set_quantity("61602", by_id["61602"], 2, location="Bin Beta", notes="GO set")

        # In-stock only
        owned = engine.get_merged_items(in_stock_only=True)
        assert {i["part_id"] for i in owned} == {"c8205", "61602"}

        # Brand + Scale
        scal_132 = engine.get_merged_items(in_stock_only=False, brand_id="scalextric", scale="1:32")
        assert {i["part_id"] for i in scal_132} == {"c8205", "c8206", "c8228"}

        # System filter
        go_items = engine.get_merged_items(in_stock_only=False, system_id="carrera_go")
        assert [i["part_id"] for i in go_items] == ["61602"]

        # Category plural alias matching ("Straights" -> "Straight", "Accessories" -> "Border")
        straights = engine.get_merged_items(in_stock_only=False, category="Straights")
        assert {i["part_id"] for i in straights} == {"c8205", "61602"}

        accessories = engine.get_merged_items(in_stock_only=False, category="Accessories")
        assert [i["part_id"] for i in accessories] == ["c8228"]

        # Text query across part_number, name, location, notes
        assert [
            i["part_id"] for i in engine.get_merged_items(in_stock_only=False, search_query="alpha")
        ] == ["c8205"]
        assert [
            i["part_id"]
            for i in engine.get_merged_items(in_stock_only=False, search_query="clean rails")
        ] == ["c8205"]
        assert [
            i["part_id"] for i in engine.get_merged_items(in_stock_only=False, search_query="C8206")
        ] == ["c8206"]

        # Summary stats include top_brand display name
        stats = engine.get_summary_stats()
        assert stats["total_pieces"] == 8
        assert stats["unique_skus"] == 2
        assert stats["top_brand"] == "Scalextric"

        # Systems filtered by brand
        assert len(engine.get_systems(brand_id="scalextric")) == 1
        assert len(engine.get_systems()) == 2
    finally:
        engine.teardown()


def test_filter_inventory_items_handles_all_wildcards() -> None:
    """Wildcard values ('All', 'All Brands', '*') disable their respective filter facets."""
    items = _StubPartsEngine().get_catalog()
    merged = merge_catalog_and_inventory(items, {})
    result = filter_inventory_items(
        merged,
        in_stock_only=False,
        brand_id="All Brands",
        system_id="All Systems",
        scale="All Scales",
        category="All Categories",
        search_query="   ",
    )
    assert len(result) == 4
