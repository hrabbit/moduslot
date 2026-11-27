"""Decoupled background catalog, indexing, and four-layer validation engine."""

from __future__ import annotations

import copy
import json
import re
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.parts_manager.geometry import (
    geometry_from_dict,
)
from modules.parts_manager.validator import (
    normalize_part_metadata,
    validate_track_part,
)
from slotforge.core import paths
from slotforge.core.logger import get_logger
from slotforge.modules.base import BaseEngine

_logger = get_logger("modules.parts_manager.engine")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str) -> str:
    """Convert an arbitrary label into a lowercase underscore-delimited slug."""
    cleaned = _SLUG_RE.sub("_", value.strip().lower()).strip("_")
    return cleaned or "unknown"


def _is_track_set(data: dict[str, Any]) -> bool:
    """Return True if ``data`` represents a boxed track set rather than an individual part."""
    return str(data.get("entity_type", "")).lower() == "track_set" or (
        "set_number" in data and "surface" not in data
    )


def _compute_slot_lengths(part: dict[str, Any]) -> None:
    """Annotate each Layer 3 slot dictionary with its evaluated ``arc_length_mm``."""
    slots = part.get("slots")
    if not isinstance(slots, list):
        return
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        geom_raw = slot.get("geometry")
        if not isinstance(geom_raw, dict):
            continue
        try:
            evaluator = geometry_from_dict(geom_raw)
            slot["arc_length_mm"] = round(float(evaluator.length_mm()), 2)
        except (KeyError, TypeError, ValueError):
            slot["arc_length_mm"] = 0.0


def _item_scales(item: dict[str, Any]) -> list[str]:
    """Return normalized scale strings declared on ``item``."""
    raw = item.get("scales")
    if isinstance(raw, list) and raw:
        return [str(s).strip() for s in raw if str(s).strip()]
    legacy = str(item.get("scale", "")).strip()
    return [legacy] if legacy else ["1:32"]


def _item_systems(item: dict[str, Any]) -> list[str]:
    """Return normalized lowercase system_type strings declared on ``item``."""
    raw = item.get("system_types")
    if isinstance(raw, list) and raw:
        return [str(s).strip().lower() for s in raw if str(s).strip()]
    legacy = str(item.get("system_type", item.get("system", ""))).strip().lower()
    return [legacy] if legacy else ["analogue", "digital"]


def _build_qualified_id(data: dict[str, Any], base_id: str) -> str:
    brand = _slugify(str(data.get("brand", "generic")))
    scales = _item_scales(data)
    scale = _slugify(scales[0] if scales else "universal")
    return f"{brand}/{scale}/{base_id}"


def _matches_filter(item: dict[str, Any], criteria: dict[str, Any]) -> bool:
    """Return True if ``item`` satisfies all non-empty keys in ``criteria``."""
    for key, expected in criteria.items():
        if expected is None:
            continue
        expected_str = str(expected).strip().lower()
        if not expected_str or expected_str in {"all", "*"}:
            continue

        if key == "search":
            parts = [
                str(item.get(field, ""))
                for field in ("id", "part_number", "set_number", "name", "brand", "category")
            ]
            parts.extend(_item_scales(item))
            parts.extend(_item_systems(item))
            haystack = " ".join(parts).lower()
            if expected_str not in haystack:
                return False
            continue

        if key in {"scale", "scales"}:
            scales_lower = [s.lower() for s in _item_scales(item)]
            if expected_str not in scales_lower:
                return False
            continue

        if key in {"system", "system_type", "system_types"}:
            systems_lower = _item_systems(item)
            if expected_str not in systems_lower:
                return False
            continue

        actual_val = str(item.get(key, "")).strip().lower()
        if actual_val != expected_str:
            return False

    return True


class PartsManagerEngine(BaseEngine):
    """Background catalog storage, indexing, and 4-layer geometry validation engine.

    Executes inside an isolated worker ``QThread`` and never references PySide6 widgets.
    """

    catalog_reindexed = Signal(int)
    part_selected = Signal(dict)

    def __init__(
        self,
        bundled_parts_dir: Path | None = None,
        user_parts_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bundled_parts_dir = bundled_parts_dir
        self._user_parts_dir = user_parts_dir
        self._lock = threading.RLock()

        self._parts: dict[str, dict[str, Any]] = {}
        self._sets: dict[str, dict[str, Any]] = {}
        self._selected_part_id: str | None = None

        self._by_brand: dict[str, list[str]] = {}
        self._by_scale: dict[str, list[str]] = {}
        self._by_system: dict[str, list[str]] = {}
        self._by_category: dict[str, list[str]] = {}

    def get_bundled_parts_dir(self) -> Path:
        """Return the bundled factory parts directory."""
        if self._bundled_parts_dir is not None:
            return self._bundled_parts_dir
        return paths.get_bundled_modules_dir() / "parts_manager" / "parts"

    def get_user_parts_dir(self) -> Path:
        """Return the user-extension parts directory."""
        if self._user_parts_dir is not None:
            return self._user_parts_dir
        return paths.get_user_dir() / "modules" / "parts_manager" / "parts"

    def ensure_user_parts_directories(self) -> Path:
        """Ensure user ``parts/track`` and ``parts/sets`` directories exist."""
        user_root = self.get_user_parts_dir()
        (user_root / "track").mkdir(parents=True, exist_ok=True)
        (user_root / "sets").mkdir(parents=True, exist_ok=True)
        return user_root

    def start(self) -> None:
        """Index the two-tier catalog if empty and transition the engine to running state."""
        if not self._parts:
            self.reload_catalog()
        super().start()

    def reload_catalog(self) -> int:
        """Scan bundled and user directories, rebuild indexes, and emit ``catalog_reindexed``."""
        bundled_root = self.get_bundled_parts_dir()
        user_root = self.ensure_user_parts_directories()

        with self._lock:
            self._parts.clear()
            self._sets.clear()
            self._by_brand.clear()
            self._by_scale.clear()
            self._by_system.clear()
            self._by_category.clear()

            self._scan_tier(bundled_root, origin="bundled")
            self._scan_tier(user_root, origin="user")
            self._rebuild_indexes()

            total_count = len(self._parts)
            set_count = len(self._sets)
            brand_count = len(self._by_brand)

        self.catalog_reindexed.emit(total_count)
        self.status_updated.emit(
            {
                "part_count": total_count,
                "set_count": set_count,
                "brands": brand_count,
            }
        )
        return total_count

    def _scan_tier(self, root_dir: Path, *, origin: str) -> None:
        if not root_dir.is_dir():
            return

        # Scan explicit track/ and sets/ subdirectories first, plus any nested JSON files.
        json_files = sorted(root_dir.rglob("*.json"))
        for json_path in json_files:
            if not json_path.is_file():
                continue
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                _logger.warning("Skipping unreadable part JSON %s: %s", json_path, exc)
                continue

            if not isinstance(raw, dict):
                _logger.warning("Skipping non-object JSON file %s", json_path)
                continue

            if _is_track_set(raw):
                self._register_set(raw, json_path=json_path, origin=origin)
            else:
                self._register_part(raw, json_path=json_path, origin=origin)

    def _register_part(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        part = normalize_part_metadata(raw)
        raw_id = str(part.get("id") or part.get("part_number") or json_path.stem).strip()
        if not raw_id:
            raw_id = json_path.stem

        part_id = raw_id
        if part_id in self._parts:
            if origin == "user":
                candidate = f"user:{raw_id}"
                suffix = 2
                while candidate in self._parts:
                    candidate = f"user:{raw_id}_{suffix}"
                    suffix += 1
                part_id = candidate
            else:
                brand_slug = _slugify(str(part.get("brand", "bundled")))
                candidate = f"{brand_slug}:{raw_id}"
                if candidate in self._parts:
                    return
                part_id = candidate

        part["id"] = part_id
        part.setdefault("part_number", raw_id)
        part.setdefault("name", part_id)
        part.setdefault("brand", "Unknown")
        part.setdefault("category", "Uncategorized")
        part["origin"] = origin
        part["source_path"] = str(json_path)
        part["qualified_id"] = _build_qualified_id(part, part_id)
        _compute_slot_lengths(part)

        self._parts[part_id] = part

    def _register_set(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        track_set = normalize_part_metadata(raw)
        raw_id = str(track_set.get("id") or track_set.get("set_number") or json_path.stem).strip()
        if not raw_id:
            raw_id = json_path.stem

        set_id = raw_id
        if set_id in self._sets:
            if origin == "user":
                set_id = f"user:{raw_id}"
            else:
                # Deduplicate identical bundled set JSONs present in both track/ and sets/.
                return

        track_set["id"] = set_id
        track_set.setdefault("set_number", raw_id)
        track_set["origin"] = origin
        track_set["source_path"] = str(json_path)
        self._sets[set_id] = track_set

    def _rebuild_indexes(self) -> None:
        for part_id, part in self._parts.items():
            brand = str(part.get("brand", "Unknown")).strip()
            category = str(part.get("category", "Uncategorized")).strip()

            self._by_brand.setdefault(brand, []).append(part_id)
            self._by_category.setdefault(category, []).append(part_id)
            for scale in _item_scales(part):
                self._by_scale.setdefault(scale, []).append(part_id)
            for system in _item_systems(part):
                self._by_system.setdefault(system, []).append(part_id)

    def get_index_facets(self) -> dict[str, list[str]]:
        """Return sorted unique values for Brand, Scale, System, and Category."""
        with self._lock:
            return {
                "brands": sorted(self._by_brand.keys()),
                "scales": sorted(self._by_scale.keys()),
                "systems": sorted(self._by_system.keys()),
                "categories": sorted(self._by_category.keys()),
            }

    def get_catalog(self, filter_criteria: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Return parts matching ``filter_criteria`` (or all parts if omitted)."""
        with self._lock:
            parts = list(self._parts.values())
            if filter_criteria:
                parts = [part for part in parts if _matches_filter(part, filter_criteria)]
            parts.sort(
                key=lambda p: (
                    str(p.get("brand", "")).lower(),
                    ",".join(_item_scales(p)).lower(),
                    str(p.get("category", "")).lower(),
                    str(p.get("part_number", p.get("id", ""))).lower(),
                )
            )
            return [copy.deepcopy(part) for part in parts]

    def get_part(self, part_id: str) -> dict[str, Any] | None:
        """Return a deep copy of the part definition for ``part_id``, or ``None``."""
        with self._lock:
            if part_id in self._parts:
                return copy.deepcopy(self._parts[part_id])
            for part in self._parts.values():
                if part.get("part_number") == part_id or part.get("qualified_id") == part_id:
                    return copy.deepcopy(part)
            return None

    def get_connection_ports(self, part_id: str) -> list[dict[str, Any]]:
        """Return the Layer 2 connection ports list for ``part_id``."""
        part = self.get_part(part_id)
        if part is None:
            return []
        ports = part.get("ports", [])
        return copy.deepcopy(ports) if isinstance(ports, list) else []

    def get_sets(self, filter_criteria: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Return boxed track sets matching ``filter_criteria`` (or all sets if omitted)."""
        with self._lock:
            sets = list(self._sets.values())
            if filter_criteria:
                sets = [item for item in sets if _matches_filter(item, filter_criteria)]
            sets.sort(
                key=lambda s: (
                    str(s.get("brand", "")).lower(),
                    str(s.get("set_number", s.get("id", ""))).lower(),
                )
            )
            return [copy.deepcopy(item) for item in sets]

    def select_part(self, part_id: str) -> dict[str, Any] | None:
        """Select a part by ID and emit ``part_selected`` if found."""
        part = self.get_part(part_id)
        if part is None:
            return None
        self._selected_part_id = str(part["id"])
        self.part_selected.emit(part)
        return part

    @property
    def selected_part_id(self) -> str | None:
        """Return the currently selected part ID, if any."""
        return self._selected_part_id

    def validate_part(self, data: dict[str, Any]) -> list[str]:
        """Validate a part JSON dictionary against Specification v2.3 and Layers 1–4.

        Returns an empty list when compliant, or a list of descriptive error strings.
        """
        return validate_track_part(data, allow_legacy=True)
