"""Decoupled background catalog, 5-tier relational indexing, and 4-layer validation engine."""

from __future__ import annotations

import copy
import json
import re
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.parts_manager.catalog import (
    ensure_user_catalog_directories,
    get_bundled_catalog_root,
    get_user_catalog_root,
    scan_catalog_root,
)
from modules.parts_manager.geometry import (
    geometry_from_dict,
)
from modules.parts_manager.models import Brand, TrackSystem, apply_system_defaults
from modules.parts_manager.validator import (
    normalize_part_metadata,
    validate_assembly,
    validate_brand,
    validate_track_part,
    validate_track_set,
    validate_track_system,
)
from moduslot.core import paths
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine
from moduslot.services.event_bus import EventBus, get_event_bus

_logger = get_logger("modules.parts_manager.engine")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str) -> str:
    """Convert an arbitrary label into a lowercase underscore-delimited slug."""
    cleaned = _SLUG_RE.sub("_", value.strip().lower()).strip("_")
    return cleaned or "unknown"


def _is_track_set(data: dict[str, Any]) -> bool:
    """Return True if ``data`` represents a Tier 5 boxed track set."""
    entity_type = str(data.get("entity_type", "")).strip().lower()
    return entity_type in {"set", "track_set"} or ("set_number" in data and "surface" not in data)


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


def _infer_legacy_system_id(brand: str, scales: list[str]) -> str | None:
    """Infer a v2.5 ``system_id`` for legacy parts lacking an explicit link."""
    brand_lower = brand.strip().lower()
    scale_set = {s.strip() for s in scales}
    if brand_lower in {"carrera go", "carrera go!!!"} or (
        brand_lower == "carrera" and bool(scale_set & {"1:43", "1:64"})
    ):
        return "carrera_go"
    if brand_lower == "carrera" and bool(scale_set & {"1:24", "1:32"}):
        return "carrera_standard_124_132"
    if brand_lower == "scalextric" and "1:32" in scale_set:
        return "scalextric_sport_132"
    return None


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
                for field in (
                    "id",
                    "part_number",
                    "set_number",
                    "name",
                    "brand",
                    "category",
                    "system_id",
                )
            ]
            resolved_sys = item.get("resolved_system")
            if isinstance(resolved_sys, dict):
                parts.append(str(resolved_sys.get("name", "")))
            raw_aliases = item.get("aliases")
            if isinstance(raw_aliases, list):
                parts.extend(str(alias) for alias in raw_aliases if alias is not None)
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
    """Background catalog storage, 5-tier relational indexing, and 4-layer validation engine.

    Executes inside an isolated worker ``QThread`` and never references PySide6 widgets.
    """

    catalog_reindexed = Signal(int)
    part_selected = Signal(dict)

    def __init__(
        self,
        bundled_parts_dir: Path | None = None,
        user_parts_dir: Path | None = None,
        bundled_catalog_dir: Path | None = None,
        user_catalog_dir: Path | None = None,
        event_bus: EventBus | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._bundled_parts_dir = bundled_parts_dir
        self._user_parts_dir = user_parts_dir
        self._bundled_catalog_dir = bundled_catalog_dir
        self._user_catalog_dir = user_catalog_dir
        self._event_bus = event_bus
        self._lock = threading.RLock()

        self._brands: dict[str, Brand] = {}
        self._systems: dict[str, TrackSystem] = {}
        self._parts: dict[str, dict[str, Any]] = {}
        self._sets: dict[str, dict[str, Any]] = {}
        self._selected_part_id: str | None = None

        self._by_brand: dict[str, list[str]] = {}
        self._by_scale: dict[str, list[str]] = {}
        self._by_system: dict[str, list[str]] = {}
        self._by_system_id: dict[str, list[str]] = {}
        self._by_category: dict[str, list[str]] = {}

    def _emit_log(self, level: str, message: str) -> None:
        """Log ``message`` and relay it over ``EventBus.log_emitted`` without crashing."""
        if level == "error":
            _logger.error(message)
        else:
            _logger.warning(message)
        bus = self._event_bus if self._event_bus is not None else get_event_bus()
        bus.log_emitted.emit(level, message)

    def get_bundled_catalog_dir(self) -> Path:
        """Return the bundled Spec v2.5 catalog root directory."""
        if self._bundled_catalog_dir is not None:
            return self._bundled_catalog_dir
        return get_bundled_catalog_root()

    def get_user_catalog_dir(self) -> Path:
        """Return the user catalog overlay root directory (``~/.moduslot/catalog/``)."""
        if self._user_catalog_dir is not None:
            return self._user_catalog_dir
        return get_user_catalog_root()

    def get_bundled_parts_dir(self) -> Path:
        """Return the bundled factory parts directory."""
        if self._bundled_parts_dir is not None:
            return self._bundled_parts_dir
        return paths.get_bundled_modules_dir() / "parts_manager" / "parts"

    def get_user_parts_dir(self) -> Path:
        """Return the legacy user-extension parts directory."""
        if self._user_parts_dir is not None:
            return self._user_parts_dir
        return paths.get_user_dir() / "modules" / "parts_manager" / "parts"

    def ensure_user_catalog_directories(self) -> Path:
        """Ensure ``~/.moduslot/catalog/{brands,systems,parts,assemblies,sets}`` exist."""
        return ensure_user_catalog_directories(self.get_user_catalog_dir())

    def ensure_user_parts_directories(self) -> Path:
        """Ensure user catalog overlay tiers and legacy ``parts/`` subdirectories exist."""
        user_catalog = self.ensure_user_catalog_directories()
        (user_catalog / "parts" / "track").mkdir(parents=True, exist_ok=True)
        (user_catalog / "parts" / "sets").mkdir(parents=True, exist_ok=True)

        user_root = self.get_user_parts_dir()
        (user_root / "track").mkdir(parents=True, exist_ok=True)
        (user_root / "sets").mkdir(parents=True, exist_ok=True)
        return user_root

    def start(self) -> None:
        """Ensure user catalog directories exist, index catalog if empty, and start engine."""
        self.ensure_user_catalog_directories()
        if not self._parts:
            self.reload_catalog()
        super().start()

    def reload_catalog(self) -> int:
        """Scan bundled and user catalogs, validate foreign keys, and emit ``catalog_reindexed``."""
        bundled_catalog = self.get_bundled_catalog_dir()
        bundled_parts = self.get_bundled_parts_dir()
        user_catalog = self.ensure_user_catalog_directories()
        user_parts = self.ensure_user_parts_directories()

        bundled_scan = scan_catalog_root(bundled_catalog, origin="bundled")
        user_scan = scan_catalog_root(user_catalog, origin="user")

        with self._lock:
            self._brands.clear()
            self._systems.clear()
            self._parts.clear()
            self._sets.clear()
            self._by_brand.clear()
            self._by_scale.clear()
            self._by_system.clear()
            self._by_system_id.clear()
            self._by_category.clear()

            for scan_bundle in (bundled_scan, user_scan):
                for bad_path, err_msg in scan_bundle.errors:
                    self._emit_log(
                        "warning",
                        f"Skipping unreadable catalog JSON {bad_path}: {err_msg}",
                    )

            # Tier 1: Brands (bundled then user overrides)
            self._ingest_brands(bundled_scan.brands)
            self._ingest_brands(user_scan.brands)

            # Tier 2: TrackSystems (bundled then user overrides)
            self._ingest_systems(bundled_scan.systems)
            self._ingest_systems(user_scan.systems)

            # Tier 3–5: Bundled Parts, Assemblies, and Sets
            for entry in (*bundled_scan.parts, *bundled_scan.assemblies, *bundled_scan.sets):
                self._ingest_entity(entry.payload, json_path=entry.path, origin="bundled")
            self._scan_tier(bundled_parts, origin="bundled")

            # Tier 3–5: User Parts, Assemblies, and Sets (override bundled IDs cleanly)
            for entry in (*user_scan.parts, *user_scan.assemblies, *user_scan.sets):
                self._ingest_entity(entry.payload, json_path=entry.path, origin="user")
            self._scan_tier(user_parts, origin="user")

            self._rebuild_indexes()

            total_count = len(self._parts)
            set_count = len(self._sets)
            brand_count = len(self._by_brand)
            system_count = len(self._systems)

        self.catalog_reindexed.emit(total_count)
        self.status_updated.emit(
            {
                "part_count": total_count,
                "set_count": set_count,
                "brands": brand_count,
                "systems": system_count,
            }
        )
        return total_count

    def _ingest_brands(self, entries: list[Any]) -> None:
        for entry in entries:
            errs = validate_brand(entry.payload)
            if errs:
                self._emit_log("warning", f"Skipping invalid brand JSON {entry.path}: {errs[0]}")
                continue
            brand = Brand.from_dict(entry.payload, origin=entry.origin)
            self._brands[brand.brand_id] = brand

    def _ingest_systems(self, entries: list[Any]) -> None:
        for entry in entries:
            errs = validate_track_system(entry.payload)
            if errs:
                self._emit_log(
                    "warning", f"Skipping invalid TrackSystem JSON {entry.path}: {errs[0]}"
                )
                continue
            system = TrackSystem.from_dict(entry.payload, origin=entry.origin)
            if system.brand_id not in self._brands:
                self._emit_log(
                    "error",
                    f"TrackSystem '{system.system_id}' ({entry.path.name}) references "
                    f"unknown brand_id '{system.brand_id}'.",
                )
            self._systems[system.system_id] = system

    def _ingest_entity(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        if _is_track_set(raw):
            self._register_set(raw, json_path=json_path, origin=origin)
        else:
            self._register_part(raw, json_path=json_path, origin=origin)

    def _scan_tier(self, root_dir: Path, *, origin: str) -> None:
        if not root_dir.is_dir():
            return

        json_files = sorted(root_dir.rglob("*.json"))
        for json_path in json_files:
            if not json_path.is_file():
                continue
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                self._emit_log("warning", f"Skipping unreadable part JSON {json_path}: {exc}")
                continue

            if not isinstance(raw, dict):
                self._emit_log("warning", f"Skipping non-object JSON file {json_path}")
                continue

            self._ingest_entity(raw, json_path=json_path, origin=origin)

    def _resolve_brand_for_part(
        self,
        part: dict[str, Any],
        system: TrackSystem | None,
    ) -> Brand | None:
        if system is not None and system.brand_id in self._brands:
            return self._brands[system.brand_id]
        raw_brand_id = part.get("brand_id")
        if isinstance(raw_brand_id, str) and raw_brand_id.strip():
            bid = raw_brand_id.strip().lower()
            if bid in self._brands:
                return self._brands[bid]
        brand_name = str(part.get("brand", "")).strip().lower()
        brand_slug = _slugify(brand_name) if brand_name else ""
        if brand_slug in self._brands:
            return self._brands[brand_slug]
        for brand in self._brands.values():
            if brand.name.strip().lower() == brand_name:
                return brand
        return None

    def _apply_cascading_inheritance(self, raw: dict[str, Any], part: dict[str, Any]) -> None:
        """Resolve upward ``system_id`` -> ``TrackSystem`` -> ``Brand`` and cascade defaults."""
        had_explicit_scales = "scales" in raw or "scale" in raw
        had_explicit_systems = "system_types" in raw or "system_type" in raw

        system_id_raw = part.get("system_id")
        system_id: str | None = (
            str(system_id_raw).strip()
            if isinstance(system_id_raw, str) and system_id_raw.strip()
            else None
        )

        if system_id is None:
            inferred = _infer_legacy_system_id(str(part.get("brand", "")), _item_scales(part))
            if inferred is not None:
                system_id = inferred
                part["system_id"] = inferred

        system = self._systems.get(system_id) if system_id else None
        if system_id and system is None:
            entity_id = str(
                part.get("id") or part.get("part_number") or part.get("set_number") or "unknown"
            )
            self._emit_log(
                "error",
                f"Catalog entity '{entity_id}' references unknown system_id '{system_id}'.",
            )
        brand = self._resolve_brand_for_part(part, system)

        inherited_fields: list[str] = []

        if system is not None:
            if not had_explicit_scales and system.scales:
                part["scales"] = list(system.scales)
                inherited_fields.append("scales")
            if not had_explicit_systems and system.system_types:
                part["system_types"] = list(system.system_types)
                inherited_fields.append("system_types")

            inherited_fields.extend(apply_system_defaults(part, system, scales=_item_scales(part)))
            part["resolved_system"] = system.to_dict()

        if brand is not None:
            part["brand_id"] = brand.brand_id
            part["brand"] = brand.name
            part["resolved_brand"] = brand.to_dict()

        part["inherited_fields"] = inherited_fields

    def _register_part(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        part = normalize_part_metadata(raw)
        raw_id = str(part.get("id") or part.get("part_number") or json_path.stem).strip()
        if not raw_id:
            raw_id = json_path.stem

        part_id = raw_id
        if part_id in self._parts and origin != "user":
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

        self._apply_cascading_inheritance(raw, part)

        part["qualified_id"] = _build_qualified_id(part, part_id)
        _compute_slot_lengths(part)

        self._parts[part_id] = part

    def _register_set(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        track_set = normalize_part_metadata(raw)
        raw_id = str(track_set.get("id") or track_set.get("set_number") or json_path.stem).strip()
        if not raw_id:
            raw_id = json_path.stem

        set_id = raw_id
        if set_id in self._sets and origin != "user":
            # Deduplicate identical bundled set JSONs present in both track/ and sets/.
            return

        track_set["id"] = set_id
        track_set.setdefault("set_number", raw_id)
        track_set["origin"] = origin
        track_set["source_path"] = str(json_path)
        self._apply_cascading_inheritance(raw, track_set)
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
            sys_id = part.get("system_id")
            if isinstance(sys_id, str) and sys_id.strip():
                self._by_system_id.setdefault(sys_id.strip(), []).append(part_id)

    def get_brands(self) -> list[dict[str, Any]]:
        """Return all registered Tier -1 Brand entities sorted by name."""
        with self._lock:
            return [
                brand.to_dict()
                for brand in sorted(self._brands.values(), key=lambda b: b.name.lower())
            ]

    def get_brand(self, brand_id: str) -> dict[str, Any] | None:
        """Return a Tier -1 Brand dictionary by ``brand_id`` or name, or ``None``."""
        key = brand_id.strip().lower()
        with self._lock:
            if key in self._brands:
                return self._brands[key].to_dict()
            for brand in self._brands.values():
                if brand.name.strip().lower() == key:
                    return brand.to_dict()
            return None

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Return registered Tier 0 TrackSystem standards, optionally filtered by ``brand_id``."""
        with self._lock:
            systems = list(self._systems.values())
            if brand_id is not None:
                target = brand_id.strip().lower()
                systems = [s for s in systems if s.brand_id.lower() == target]
            systems.sort(key=lambda s: s.name.lower())
            return [s.to_dict() for s in systems]

    def get_system(self, system_id: str) -> dict[str, Any] | None:
        """Return a Tier 0 TrackSystem dictionary by ``system_id``, or ``None``."""
        with self._lock:
            system = self._systems.get(system_id.strip())
            return system.to_dict() if system is not None else None

    def get_system_min_curve_radius(self, system_id: str) -> float | None:
        """Return the minimum 2-lane centerline curve radius (mm) for ``system_id``."""
        parts = self.get_catalog({"system_id": system_id.strip()})
        radii: list[float] = []
        for part in parts:
            cat = str(part.get("category", "")).strip().lower()
            if cat not in {"curve", "curves"}:
                continue
            slots = part.get("slots", [])
            if not isinstance(slots, list) or len(slots) != 2:
                continue
            arc_radii = [
                float(s["geometry"]["radius"])
                for s in slots
                if isinstance(s, dict)
                and isinstance(s.get("geometry"), dict)
                and s["geometry"].get("type") == "arc"
                and float(s["geometry"].get("radius") or 0.0) > 1.0
            ]
            if arc_radii:
                radii.append(sum(arc_radii) / len(arc_radii))
        return min(radii) if radii else None

    def get_system_roadbed_width(self, system_id: str) -> float | None:
        """Return the standard 2-lane roadbed width (mm) for ``system_id``."""
        parts = self.get_catalog({"system_id": system_id.strip()})
        widths: list[float] = []
        for part in parts:
            cat = str(part.get("category", "")).strip().lower()
            if cat not in {"straight", "straights", "curve", "curves"}:
                continue
            slots = part.get("slots", [])
            if isinstance(slots, list) and len(slots) != 2:
                continue
            surface = part.get("surface", {})
            if isinstance(surface, dict):
                w = float(surface.get("width_mm") or 0.0)
                if w > 1.0:
                    widths.append(w)
        if not widths:
            return None
        widths.sort()
        return widths[len(widths) // 2]

    def get_index_facets(self) -> dict[str, list[str]]:
        """Return sorted unique values for Brand, Scale, System, System IDs, and Category."""
        with self._lock:
            return {
                "brands": sorted(self._by_brand.keys()),
                "scales": sorted(self._by_scale.keys()),
                "systems": sorted(self._by_system.keys()),
                "system_ids": sorted(self._by_system_id.keys()),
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
        """Return a deep copy of the part definition for ``part_id`` or alias, or ``None``."""
        with self._lock:
            if part_id in self._parts:
                return copy.deepcopy(self._parts[part_id])
            for part in self._parts.values():
                if part.get("part_number") == part_id or part.get("qualified_id") == part_id:
                    return copy.deepcopy(part)
                aliases = part.get("aliases")
                if isinstance(aliases, list) and part_id in aliases:
                    return copy.deepcopy(part)
            return None

    def get_connection_ports(self, part_id: str) -> list[dict[str, Any]]:
        """Return the Layer 2 connection ports list for ``part_id``."""
        part = self.get_part(part_id)
        if part is None:
            return []
        ports = part.get("ports", [])
        return copy.deepcopy(ports) if isinstance(ports, list) else []

    def get_assemblies(
        self,
        filter_criteria: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return Tier 4 compound assemblies matching ``filter_criteria``."""
        parts = self.get_catalog(filter_criteria)
        return [part for part in parts if bool(part.get("is_assembly"))]

    def get_sets(self, filter_criteria: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Return Tier 5 boxed track sets matching ``filter_criteria`` (or all sets if omitted)."""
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

    def get_set(self, set_id: str) -> dict[str, Any] | None:
        """Return a deep copy of the Tier 5 boxed set for ``set_id``, or ``None``."""
        with self._lock:
            if set_id in self._sets:
                return copy.deepcopy(self._sets[set_id])
            for track_set in self._sets.values():
                if track_set.get("set_number") == set_id:
                    return copy.deepcopy(track_set)
            return None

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
        """Validate a Tier 3/4 part JSON dictionary against Specification v2.5 and Layers 1–4.

        Returns an empty list when compliant, or a list of descriptive error strings.
        """
        if isinstance(data, dict) and data.get("is_assembly") is True:
            return validate_assembly(data, allow_legacy=True)
        return validate_track_part(data, allow_legacy=True)

    def validate_set(self, data: dict[str, Any]) -> list[str]:
        """Validate a Tier 5 boxed set JSON dictionary against Specification v2.5."""
        return validate_track_set(data)
