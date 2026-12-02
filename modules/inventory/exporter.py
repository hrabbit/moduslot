"""CSV and JSON export service for the Physical Inventory Management module."""

from __future__ import annotations

import csv
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from moduslot.core import paths

CSV_HEADERS: tuple[str, ...] = (
    "Part Number",
    "Name",
    "Brand",
    "System",
    "Scale",
    "Category",
    "Quantity Owned",
    "Location",
    "Notes",
    "Last Updated",
)

_FILENAME_SAFE_RE = re.compile(r"[^a-z0-9]+")


def _slugify_filename(value: str) -> str:
    cleaned = _FILENAME_SAFE_RE.sub("_", value.strip().lower()).strip("_")
    return cleaned or "all"


class InventoryExporter:
    """Filters and exports physical inventory collections to CSV (Excel UTF-8 BOM) or JSON."""

    @staticmethod
    def filter_items(
        items: list[dict[str, Any]],
        *,
        brand_id: str | None = None,
        scale: str | None = None,
        in_stock_only: bool = True,
    ) -> list[dict[str, Any]]:
        """Filter ``items`` by ``brand_id``, ``scale``, and ``in_stock_only``."""
        brand_target = (brand_id or "").strip().lower()
        if brand_target in {"all", "all brands", "*"}:
            brand_target = ""

        scale_target = (scale or "").strip().lower()
        if scale_target in {"all", "all scales", "*"}:
            scale_target = ""

        filtered: list[dict[str, Any]] = []
        for item in items:
            if in_stock_only and int(item.get("quantity_owned", 0)) <= 0:
                continue

            if brand_target:
                item_brand_id = str(item.get("brand_id") or "").strip().lower()
                item_brand_name = str(item.get("brand") or "").strip().lower()
                if brand_target not in {item_brand_id, item_brand_name}:
                    continue

            if scale_target:
                raw_scales = item.get("scales")
                if isinstance(raw_scales, list) and raw_scales:
                    scale_list = [str(s).strip().lower() for s in raw_scales]
                else:
                    scale_list = [str(item.get("scale") or "").strip().lower()]
                if scale_target not in scale_list:
                    continue

            filtered.append(item)

        return filtered

    @staticmethod
    def default_export_path(
        brand_id: str | None = None,
        fmt: str = "csv",
        *,
        timestamp: str | None = None,
    ) -> Path:
        """Build default path ``~/.moduslot/exports/inventory_{brand}_{timestamp}.{ext}``."""
        brand_slug = _slugify_filename(brand_id or "all")
        ts = timestamp or datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
        ext = "json" if fmt.strip().lower() == "json" else "csv"
        return paths.get_exports_dir() / f"inventory_{brand_slug}_{ts}.{ext}"

    @staticmethod
    def export_csv(file_path: Path, items: list[dict[str, Any]]) -> Path:
        """Write ``items`` to a UTF-8 with BOM (``utf-8-sig``) CSV file for Excel compatibility."""
        dest = Path(file_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

        with dest.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(CSV_HEADERS)
            for item in items:
                writer.writerow(
                    [
                        str(item.get("part_number") or item.get("part_id") or ""),
                        str(item.get("name") or ""),
                        str(item.get("brand") or item.get("brand_id") or ""),
                        str(item.get("system") or item.get("system_id") or ""),
                        str(item.get("scale") or ""),
                        str(item.get("category") or ""),
                        int(item.get("quantity_owned", 0)),
                        str(item.get("location") or ""),
                        str(item.get("notes") or ""),
                        str(item.get("updated_at") or ""),
                    ]
                )
        return dest

    @staticmethod
    def export_json(
        file_path: Path,
        items: list[dict[str, Any]],
        *,
        filter_criteria: dict[str, Any] | None = None,
    ) -> Path:
        """Write ``items`` to a structured JSON document with export metadata."""
        dest = Path(file_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

        serializable_items = [
            {
                "part_id": str(item.get("part_id") or item.get("part_number") or ""),
                "part_number": str(item.get("part_number") or item.get("part_id") or ""),
                "name": str(item.get("name") or ""),
                "brand_id": str(item.get("brand_id") or ""),
                "brand": str(item.get("brand") or item.get("brand_id") or ""),
                "system_id": str(item.get("system_id") or ""),
                "system": str(item.get("system") or item.get("system_id") or ""),
                "scale": str(item.get("scale") or ""),
                "category": str(item.get("category") or ""),
                "quantity_owned": int(item.get("quantity_owned", 0)),
                "location": str(item.get("location") or ""),
                "notes": str(item.get("notes") or ""),
                "updated_at": str(item.get("updated_at") or ""),
            }
            for item in items
        ]

        payload = {
            "app": "ModuSlot",
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "filter_criteria": dict(filter_criteria) if filter_criteria else {},
            "item_count": len(serializable_items),
            "total_pieces": sum(entry["quantity_owned"] for entry in serializable_items),
            "items": serializable_items,
        }
        dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return dest
