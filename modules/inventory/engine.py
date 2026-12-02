"""Decoupled background engine for the Physical Inventory Management module."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.inventory.db import InventoryDatabase
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine
from moduslot.services.event_bus import EventBus

_logger = get_logger("modules.inventory.engine")

STANDARD_SCALES: tuple[str, ...] = ("1:24", "1:32", "1:43", "1:64")

_CATEGORY_ALIASES: dict[str, set[str]] = {
    "straights": {"straight", "straights"},
    "straight": {"straight", "straights"},
    "curves": {"curve", "curves", "hairpin", "banking"},
    "curve": {"curve", "curves", "hairpin", "banking"},
    "chicanes": {"chicane", "chicanes"},
    "chicane": {"chicane", "chicanes"},
    "crossovers": {"crossover", "crossovers", "crossing"},
    "crossover": {"crossover", "crossovers", "crossing"},
    "lane changers": {"lane changer", "lane changers", "lane_changer", "pit lane"},
    "lane changer": {"lane changer", "lane changers", "lane_changer", "pit lane"},
    "accessories": {
        "accessory",
        "accessories",
        "border",
        "borders",
        "powerbase",
        "powerbases",
        "digital",
        "digital accessory",
        "barrier",
        "barriers",
        "pit lane",
        "start/finish",
    },
    "accessory": {
        "accessory",
        "accessories",
        "border",
        "borders",
        "powerbase",
        "powerbases",
        "digital",
        "digital accessory",
    },
}


def _normalize_scales(part: dict[str, Any]) -> list[str]:
    """Return normalized scale strings for a catalog or inventory record."""
    raw_scales = part.get("scales")
    if isinstance(raw_scales, list) and raw_scales:
        cleaned = [str(s).strip() for s in raw_scales if str(s).strip()]
        if cleaned:
            return cleaned
    single = str(part.get("scale") or "").strip()
    return [single] if single else ["1:32"]


def _matches_category(item_category: str, selected_category: str) -> bool:
    """Return True if ``item_category`` matches ``selected_category`` (singular/plural aware)."""
    target = selected_category.strip().lower()
    if not target or target in {"all", "all categories", "*"}:
        return True
    actual = item_category.strip().lower()
    if actual == target:
        return True
    aliases = _CATEGORY_ALIASES.get(target)
    if aliases is not None and actual in aliases:
        return True
    return target.rstrip("s") == actual.rstrip("s")


def merge_catalog_and_inventory(
    catalog_parts: list[dict[str, Any]],
    db_records: dict[str, dict[str, Any]],
    brand_names: dict[str, str] | None = None,
    system_names: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Merge canonical catalog parts with persisted SQLite inventory records.

    Returns a sorted list of enriched item dictionaries containing both catalog
    metadata (including raw ``part_def`` for 2D thumbnail rendering) and live
    inventory fields (``quantity_owned``, ``location``, ``notes``, ``updated_at``).
    """
    brands_lookup = brand_names or {}
    systems_lookup = system_names or {}
    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for part in catalog_parts:
        part_id = str(part.get("id") or part.get("part_number") or "").strip()
        if not part_id:
            continue
        seen_ids.add(part_id)

        record = db_records.get(part_id)
        scales = _normalize_scales(part)
        primary_scale = scales[0]

        brand_id = str(part.get("brand_id") or "").strip()
        brand_name = str(part.get("brand") or "").strip()
        if not brand_id and brand_name:
            brand_id = brand_name.lower().replace(" ", "_")
        if not brand_name:
            brand_name = brands_lookup.get(brand_id.lower(), brand_id or "Unknown")

        system_id = str(part.get("system_id") or "").strip()
        resolved_sys = part.get("resolved_system")
        if isinstance(resolved_sys, dict) and resolved_sys.get("name"):
            system_name = str(resolved_sys["name"])
        else:
            system_name = systems_lookup.get(system_id, system_id)

        merged.append(
            {
                "part_id": part_id,
                "part_number": str(part.get("part_number") or part_id),
                "brand_id": brand_id,
                "brand": brand_name,
                "system_id": system_id,
                "system": system_name,
                "scale": primary_scale,
                "scales": scales,
                "name": str(part.get("name") or part_id),
                "category": str(part.get("category") or "Uncategorized"),
                "quantity_owned": int(record["quantity_owned"]) if record is not None else 0,
                "location": str(record["location"]) if record is not None else "",
                "notes": str(record["notes"]) if record is not None else "",
                "updated_at": str(record["updated_at"]) if record is not None else "",
                "part_def": part,
            }
        )

    # Preserve any owned database records whose catalog definition is not currently loaded.
    for part_id, record in db_records.items():
        if part_id in seen_ids:
            continue
        brand_id = str(record.get("brand_id") or "unknown")
        system_id = str(record.get("system_id") or "")
        scale = str(record.get("scale") or "1:32")
        merged.append(
            {
                "part_id": part_id,
                "part_number": str(record.get("part_number") or part_id),
                "brand_id": brand_id,
                "brand": brands_lookup.get(brand_id.lower(), brand_id),
                "system_id": system_id,
                "system": systems_lookup.get(system_id, system_id),
                "scale": scale,
                "scales": [scale],
                "name": str(record.get("name") or part_id),
                "category": str(record.get("category") or "Uncategorized"),
                "quantity_owned": int(record.get("quantity_owned") or 0),
                "location": str(record.get("location") or ""),
                "notes": str(record.get("notes") or ""),
                "updated_at": str(record.get("updated_at") or ""),
                "part_def": {},
            }
        )

    merged.sort(
        key=lambda item: (
            str(item["brand"]).lower(),
            str(item["scale"]).lower(),
            str(item["category"]).lower(),
            str(item["part_number"]).lower(),
        )
    )
    return merged


def filter_inventory_items(
    items: list[dict[str, Any]],
    *,
    in_stock_only: bool = False,
    brand_id: str | None = None,
    system_id: str | None = None,
    scale: str | None = None,
    category: str | None = None,
    search_query: str | None = None,
) -> list[dict[str, Any]]:
    """Filter merged inventory items across all supported search facets."""
    brand_filter = (brand_id or "").strip().lower()
    if brand_filter in {"all", "all brands", "*"}:
        brand_filter = ""

    system_filter = (system_id or "").strip().lower()
    if system_filter in {"all", "all systems", "*"}:
        system_filter = ""

    scale_filter = (scale or "").strip().lower()
    if scale_filter in {"all", "all scales", "*"}:
        scale_filter = ""

    category_filter = (category or "").strip()
    query = (search_query or "").strip().lower()

    results: list[dict[str, Any]] = []
    for item in items:
        if in_stock_only and int(item.get("quantity_owned", 0)) <= 0:
            continue

        if brand_filter:
            item_brand_id = str(item.get("brand_id") or "").strip().lower()
            item_brand_name = str(item.get("brand") or "").strip().lower()
            if brand_filter not in {item_brand_id, item_brand_name}:
                continue

        if system_filter:
            item_sys_id = str(item.get("system_id") or "").strip().lower()
            item_sys_name = str(item.get("system") or "").strip().lower()
            if system_filter not in {item_sys_id, item_sys_name}:
                continue

        if scale_filter:
            item_scales = [s.lower() for s in _normalize_scales(item)]
            if scale_filter not in item_scales:
                continue

        if category_filter and not _matches_category(
            str(item.get("category") or ""), category_filter
        ):
            continue

        if query:
            haystack = " ".join(
                (
                    str(item.get("part_number") or ""),
                    str(item.get("name") or ""),
                    str(item.get("location") or ""),
                    str(item.get("notes") or ""),
                    str(item.get("brand") or ""),
                    str(item.get("system") or ""),
                    str(item.get("category") or ""),
                )
            ).lower()
            if query not in haystack:
                continue

        results.append(item)

    return results


class InventoryEngine(BaseEngine):
    """Decoupled engine managing ``InventoryDatabase`` and ``parts_manager`` catalog merging.

    Executes cleanly without referencing any PySide6 widgets.
    """

    inventory_changed = Signal()
    catalog_refreshed = Signal(int)
    summary_updated = Signal(dict)

    def __init__(
        self,
        db_path: Path | None = None,
        parts_engine: Any | None = None,
        event_bus: EventBus | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._db_path = db_path
        self._db: InventoryDatabase | None = None
        self._parts_engine = parts_engine
        self._event_bus = event_bus
        self._lock = threading.RLock()
        self._catalog_cache: list[dict[str, Any]] = []
        self._brands_cache: list[dict[str, Any]] = []
        self._systems_cache: list[dict[str, Any]] = []

    @property
    def db(self) -> InventoryDatabase:
        """Return the lazily initialized ``InventoryDatabase`` instance."""
        with self._lock:
            if self._db is None:
                self._db = InventoryDatabase(db_path=self._db_path)
            return self._db

    def set_parts_engine(self, parts_engine: Any | None) -> None:
        """Bind or update the upstream ``parts_manager`` engine provider."""
        with self._lock:
            self._parts_engine = parts_engine
        self.refresh_catalog()

    def refresh_catalog(self) -> int:
        """Reload canonical brands, systems, and track parts from ``parts_manager``."""
        with self._lock:
            if self._parts_engine is None:
                self._catalog_cache = []
                self._brands_cache = []
                self._systems_cache = []
                count = 0
            else:
                self._catalog_cache = list(self._parts_engine.get_catalog())
                self._brands_cache = list(self._parts_engine.get_brands())
                self._systems_cache = list(self._parts_engine.get_systems())
                count = len(self._catalog_cache)

        _logger.debug("InventoryEngine refreshed %d catalog parts", count)
        self.catalog_refreshed.emit(count)
        self.summary_updated.emit(self.get_summary_stats())
        return count

    def get_brands(self) -> list[dict[str, Any]]:
        """Return registered brands from ``parts_manager`` (falling back to catalog/DB brands)."""
        with self._lock:
            if self._brands_cache:
                return list(self._brands_cache)
            catalog_snapshot = list(self._catalog_cache)

        # Fallback if parts_manager has no explicit Tier -1 brand definitions
        seen: dict[str, str] = {}
        for part in catalog_snapshot:
            bid = str(part.get("brand_id") or part.get("brand") or "").strip()
            bname = str(part.get("brand") or bid).strip()
            if bid and bid.lower() not in seen:
                seen[bid.lower()] = bname
        for record in self.db.get_all_records().values():
            bid = str(record.get("brand_id") or "").strip()
            if bid and bid.lower() not in seen:
                seen[bid.lower()] = bid
        return [
            {"brand_id": bid, "name": name}
            for bid, name in sorted(seen.items(), key=lambda pair: pair[1].lower())
        ]

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Return registered track systems, optionally filtered by ``brand_id``."""
        with self._lock:
            systems = list(self._systems_cache)
        if brand_id and brand_id.strip().lower() not in {"all", "all brands", "*"}:
            target = brand_id.strip().lower()
            systems = [s for s in systems if str(s.get("brand_id") or "").strip().lower() == target]
        return sorted(systems, key=lambda s: str(s.get("name") or s.get("system_id") or "").lower())

    def get_brand_name_map(self) -> dict[str, str]:
        """Return a lowercase ``brand_id -> Display Name`` lookup table."""
        return {
            str(b.get("brand_id") or "").strip().lower(): str(
                b.get("name") or b.get("brand_id") or ""
            )
            for b in self.get_brands()
            if str(b.get("brand_id") or "").strip()
        }

    def get_system_name_map(self) -> dict[str, str]:
        """Return a ``system_id -> Display Name`` lookup table."""
        with self._lock:
            systems = list(self._systems_cache)
        return {
            str(s.get("system_id") or "").strip(): str(s.get("name") or s.get("system_id") or "")
            for s in systems
            if str(s.get("system_id") or "").strip()
        }

    def get_merged_items(
        self,
        *,
        in_stock_only: bool = False,
        brand_id: str | None = None,
        system_id: str | None = None,
        scale: str | None = None,
        category: str | None = None,
        search_query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return catalog parts merged with live inventory records and filtered by criteria."""
        with self._lock:
            catalog_snapshot = list(self._catalog_cache)
        db_records = self.db.get_all_records()
        merged = merge_catalog_and_inventory(
            catalog_snapshot,
            db_records,
            brand_names=self.get_brand_name_map(),
            system_names=self.get_system_name_map(),
        )
        return filter_inventory_items(
            merged,
            in_stock_only=in_stock_only,
            brand_id=brand_id,
            system_id=system_id,
            scale=scale,
            category=category,
            search_query=search_query,
        )

    def set_quantity(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        quantity: int,
        location: str | None = None,
        notes: str | None = None,
    ) -> int:
        """Persist a new quantity for ``part_id`` and broadcast summary/change signals."""
        clamped = max(0, int(quantity))
        self.db.set_quantity(
            part_id,
            part_meta,
            clamped,
            location=location,
            notes=notes,
        )
        self._emit_change()
        return clamped

    def adjust_quantity(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        delta: int,
    ) -> int:
        """Atomically adjust quantity by ``delta`` (clamped at 0) and emit change signals."""
        new_qty = self.db.adjust_quantity(part_id, part_meta, delta)
        self._emit_change()
        return new_qty

    def update_metadata(
        self,
        part_id: str,
        part_meta: dict[str, Any],
        *,
        location: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Update stored ``location`` and/or ``notes`` for ``part_id``."""
        updated = self.db.update_metadata(part_id, part_meta, location=location, notes=notes)
        self._emit_change()
        return updated

    def get_summary_stats(self) -> dict[str, Any]:
        """Return aggregate inventory statistics enriched with ``top_brand`` display name."""
        stats = self.db.get_summary_stats()
        by_brand: dict[str, int] = stats.get("by_brand", {})
        brand_names = self.get_brand_name_map()
        if by_brand:
            top_id, top_qty = next(iter(by_brand.items()))
            top_display = brand_names.get(top_id.lower(), top_id)
            stats["top_brand"] = top_display
            stats["top_brand_count"] = top_qty
        else:
            stats["top_brand"] = "—"
            stats["top_brand_count"] = 0
        return stats

    def _emit_change(self) -> None:
        stats = self.get_summary_stats()
        self.inventory_changed.emit()
        self.summary_updated.emit(stats)
        self.status_updated.emit(stats)

    def teardown(self) -> None:
        """Close the dedicated ``InventoryDatabase`` cleanly on shutdown."""
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
        super().teardown()
