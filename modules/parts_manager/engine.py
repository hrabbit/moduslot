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
    Point2D,
    Vector2D,
    geometry_from_dict,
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


def _build_qualified_id(data: dict[str, Any], base_id: str) -> str:
    brand = _slugify(str(data.get("brand", "generic")))
    scale = _slugify(str(data.get("scale", "universal")))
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
            haystack = " ".join(
                str(item.get(field, ""))
                for field in ("id", "part_number", "set_number", "name", "brand", "category")
            ).lower()
            if expected_str not in haystack:
                return False
            continue

        if key in {"system", "system_type"}:
            actual = str(item.get("system_type", item.get("system", ""))).strip().lower()
            if actual != expected_str:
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
        part = copy.deepcopy(raw)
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
        part.setdefault("scale", "Unknown")
        part.setdefault("system_type", "Analogue")
        part.setdefault("category", "Uncategorized")
        part["origin"] = origin
        part["source_path"] = str(json_path)
        part["qualified_id"] = _build_qualified_id(part, part_id)
        _compute_slot_lengths(part)

        self._parts[part_id] = part

    def _register_set(self, raw: dict[str, Any], *, json_path: Path, origin: str) -> None:
        track_set = copy.deepcopy(raw)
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
            scale = str(part.get("scale", "Unknown")).strip()
            system = str(part.get("system_type", "Analogue")).strip()
            category = str(part.get("category", "Uncategorized")).strip()

            self._by_brand.setdefault(brand, []).append(part_id)
            self._by_scale.setdefault(scale, []).append(part_id)
            self._by_system.setdefault(system, []).append(part_id)
            self._by_category.setdefault(category, []).append(part_id)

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
                    str(p.get("scale", "")).lower(),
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
        """Validate a part JSON dictionary across Layers 1–4.

        Returns an empty list when compliant, or a list of descriptive error strings.
        """
        if not isinstance(data, dict):
            return ["Part definition must be a JSON object."]

        errors: list[str] = []
        errors.extend(self._validate_layer_1(data))
        layer2_errors, terminal_ids = self._validate_layer_2(data)
        errors.extend(layer2_errors)
        layer3_errors, slot_ids = self._validate_layer_3(data, terminal_ids)
        errors.extend(layer3_errors)
        errors.extend(self._validate_layer_4(data, slot_ids))
        return errors

    def _validate_layer_1(self, data: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        surface = data.get("surface")
        if not isinstance(surface, dict):
            return ["Layer 1: missing or invalid 'surface' object."]

        polygon = surface.get("boundary_polygon")
        if not isinstance(polygon, list) or len(polygon) < 3:
            count = len(polygon) if isinstance(polygon, list) else 0
            errors.append(f"Layer 1: boundary_polygon must have >= 3 vertices (got {count}).")
        else:
            for idx, vertex in enumerate(polygon):
                try:
                    Point2D.from_dict(vertex)
                except (KeyError, TypeError, ValueError) as exc:
                    errors.append(f"Layer 1: invalid boundary vertex[{idx}]: {exc}")

        width_raw = surface.get("width_mm", surface.get("track_width_mm"))
        if width_raw is None:
            errors.append("Layer 1: missing or non-numeric width_mm / track_width_mm.")
        else:
            try:
                width_mm = float(width_raw)
                if width_mm <= 0.0:
                    errors.append(f"Layer 1: track width must be > 0 mm (got {width_mm}).")
            except (TypeError, ValueError):
                errors.append("Layer 1: missing or non-numeric width_mm / track_width_mm.")

        length_raw = surface.get("length_mm")
        if length_raw is not None:
            try:
                if float(length_raw) <= 0.0:
                    errors.append(f"Layer 1: length_mm must be > 0 mm (got {length_raw}).")
            except (TypeError, ValueError):
                errors.append("Layer 1: length_mm must be numeric.")

        thickness_raw = surface.get("thickness_mm", 8.0)
        try:
            if float(thickness_raw) <= 0.0:
                errors.append(f"Layer 1: thickness_mm must be > 0 mm (got {thickness_raw}).")
        except (TypeError, ValueError):
            errors.append("Layer 1: thickness_mm must be numeric.")

        return errors

    def _validate_layer_2(self, data: dict[str, Any]) -> tuple[list[str], set[str]]:
        errors: list[str] = []
        terminal_ids: set[str] = set()
        ports = data.get("ports")
        if not isinstance(ports, list) or not ports:
            return ["Layer 2: 'ports' must be a non-empty list."], terminal_ids

        seen_ports: set[str] = set()
        for idx, port in enumerate(ports):
            if not isinstance(port, dict):
                errors.append(f"Layer 2: ports[{idx}] must be an object.")
                continue

            port_id = str(port.get("port_id", "")).strip()
            if not port_id:
                errors.append(f"Layer 2: ports[{idx}] missing non-empty port_id.")
            elif port_id in seen_ports:
                errors.append(f"Layer 2: duplicate port_id {port_id!r}.")
            else:
                seen_ports.add(port_id)

            try:
                normal = Vector2D.from_dict(port.get("normal", {}))
                mag = normal.magnitude()
                if abs(mag - 1.0) > 1e-3:
                    errors.append(
                        f"Layer 2: port {port_id!r} normal must be unit length (mag={mag:.4f})."
                    )
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(f"Layer 2: port {port_id!r} invalid outward normal: {exc}")

            terminals = port.get("terminals")
            if not isinstance(terminals, list) or not terminals:
                errors.append(f"Layer 2: port {port_id!r} must declare at least one terminal.")
                continue

            for t_idx, term in enumerate(terminals):
                if not isinstance(term, dict):
                    errors.append(f"Layer 2: port {port_id!r} terminal[{t_idx}] must be an object.")
                    continue
                term_id = str(term.get("terminal_id", "")).strip()
                if not term_id:
                    errors.append(f"Layer 2: port {port_id!r} terminal[{t_idx}] missing ID.")
                elif term_id in terminal_ids:
                    errors.append(f"Layer 2: duplicate terminal_id {term_id!r}.")
                else:
                    terminal_ids.add(term_id)

                try:
                    Point2D.from_dict(term.get("position", {}))
                except (KeyError, TypeError, ValueError) as exc:
                    errors.append(
                        f"Layer 2: terminal {term_id!r} invalid position coordinates: {exc}"
                    )

        return errors, terminal_ids

    def _validate_layer_3(
        self,
        data: dict[str, Any],
        terminal_ids: set[str],
    ) -> tuple[list[str], set[str]]:
        errors: list[str] = []
        slot_ids: set[str] = set()
        slots = data.get("slots")
        if not isinstance(slots, list) or not slots:
            return ["Layer 3: 'slots' must be a non-empty list."], slot_ids

        for idx, slot in enumerate(slots):
            if not isinstance(slot, dict):
                errors.append(f"Layer 3: slots[{idx}] must be an object.")
                continue

            slot_id = str(slot.get("slot_id", "")).strip()
            if not slot_id:
                errors.append(f"Layer 3: slots[{idx}] missing non-empty slot_id.")
            elif slot_id in slot_ids:
                errors.append(f"Layer 3: duplicate slot_id {slot_id!r}.")
            else:
                slot_ids.add(slot_id)

            start_tid = str(slot.get("start_terminal_id", "")).strip()
            end_tid = str(slot.get("end_terminal_id", "")).strip()
            if start_tid not in terminal_ids:
                errors.append(
                    f"Layer 3: slot {slot_id!r} start_terminal_id {start_tid!r} "
                    "does not resolve to a Layer 2 terminal."
                )
            if end_tid not in terminal_ids:
                errors.append(
                    f"Layer 3: slot {slot_id!r} end_terminal_id {end_tid!r} "
                    "does not resolve to a Layer 2 terminal."
                )

            geom_raw = slot.get("geometry")
            try:
                geometry_from_dict(geom_raw if isinstance(geom_raw, dict) else {})
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(f"Layer 3: slot {slot_id!r} invalid geometry: {exc}")

        return errors, slot_ids

    def _validate_layer_4(self, data: dict[str, Any], slot_ids: set[str]) -> list[str]:
        errors: list[str] = []
        interaction = data.get("interaction")
        if interaction is None:
            return errors
        if not isinstance(interaction, dict):
            return ["Layer 4: 'interaction' must be an object."]

        sensors = interaction.get("sensors", [])
        switches = interaction.get("switches", [])
        if not isinstance(sensors, list):
            errors.append("Layer 4: 'interaction.sensors' must be a list.")
            sensors = []
        if not isinstance(switches, list):
            errors.append("Layer 4: 'interaction.switches' must be a list.")
            switches = []

        sensor_ids: set[str] = set()
        for idx, sensor in enumerate(sensors):
            if not isinstance(sensor, dict):
                errors.append(f"Layer 4: sensors[{idx}] must be an object.")
                continue
            sensor_id = str(sensor.get("sensor_id", "")).strip()
            if not sensor_id:
                errors.append(f"Layer 4: sensors[{idx}] missing sensor_id.")
            elif sensor_id in sensor_ids:
                errors.append(f"Layer 4: duplicate sensor_id {sensor_id!r}.")
            else:
                sensor_ids.add(sensor_id)

            monitored = str(sensor.get("monitored_slot_id", "")).strip()
            if monitored not in slot_ids:
                errors.append(
                    f"Layer 4: sensor {sensor_id!r} references unknown monitored_slot_id "
                    f"{monitored!r}."
                )

        switch_ids: set[str] = set()
        for idx, switch in enumerate(switches):
            if not isinstance(switch, dict):
                errors.append(f"Layer 4: switches[{idx}] must be an object.")
                continue
            switch_id = str(switch.get("switch_id", "")).strip()
            if not switch_id:
                errors.append(f"Layer 4: switches[{idx}] missing switch_id.")
            elif switch_id in switch_ids:
                errors.append(f"Layer 4: duplicate switch_id {switch_id!r}.")
            else:
                switch_ids.add(switch_id)

            default_slot = str(switch.get("default_slot_id", "")).strip()
            if not default_slot:
                errors.append(f"Layer 4: switch {switch_id!r} must declare a default_slot_id.")
            elif default_slot not in slot_ids:
                errors.append(
                    f"Layer 4: switch {switch_id!r} default_slot_id {default_slot!r} "
                    "does not resolve to a Layer 3 slot."
                )

            branches = switch.get("branches")
            branch_slot_ids: set[str] = set()
            if not isinstance(branches, list) or not branches:
                errors.append(f"Layer 4: switch {switch_id!r} must declare routing branches.")
            else:
                for b_idx, branch in enumerate(branches):
                    if not isinstance(branch, dict):
                        errors.append(
                            f"Layer 4: switch {switch_id!r} branch[{b_idx}] must be an object."
                        )
                        continue
                    active_slot = str(branch.get("active_slot_id", "")).strip()
                    if active_slot not in slot_ids:
                        errors.append(
                            f"Layer 4: switch {switch_id!r} branch[{b_idx}] references unknown "
                            f"active_slot_id {active_slot!r}."
                        )
                    else:
                        branch_slot_ids.add(active_slot)

                if default_slot and default_slot not in branch_slot_ids:
                    errors.append(
                        f"Layer 4: switch {switch_id!r} default_slot_id {default_slot!r} "
                        "is not listed among its routing branches."
                    )

            trigger_sensor = switch.get("trigger_sensor_id")
            if trigger_sensor is not None and str(trigger_sensor) not in sensor_ids:
                errors.append(
                    f"Layer 4: switch {switch_id!r} references unknown trigger_sensor_id "
                    f"{trigger_sensor!r}."
                )

        return errors
