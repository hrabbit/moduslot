"""Universal Track Part Specification v2.3 model, normalization, and schema validator."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from modules.parts_manager.geometry import Point2D, Vector2D, geometry_from_dict

SPEC_VERSION = "2.3"
VALID_SCALES: tuple[str, ...] = ("1:24", "1:32", "1:43", "1:64", "1:87", "custom")
VALID_SYSTEM_TYPES: tuple[str, ...] = ("analogue", "digital")

_SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "track_part.schema.json"


def get_schema_path() -> Path:
    """Return the path to the bundled v2.3 track part JSON schema."""
    return _SCHEMA_PATH


def load_schema() -> dict[str, Any]:
    """Load and return the v2.3 track part JSON schema dictionary."""
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def normalize_part_metadata(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy scalar ``scale`` / ``system_type`` into v2.3 array fields.

    Returns a deep-copied dictionary guaranteed to contain ``scales`` and ``system_types``
    as non-empty lists of strings when defaults or legacy values are available.
    """
    normalized = copy.deepcopy(data)

    if "scales" not in normalized and "scale" in normalized:
        raw_scale = str(normalized["scale"]).strip()
        normalized["scales"] = [raw_scale] if raw_scale else ["1:32"]
    elif "scales" not in normalized:
        normalized["scales"] = ["1:32"]
    elif isinstance(normalized["scales"], list):
        cleaned_scales = [str(item).strip() for item in normalized["scales"] if str(item).strip()]
        normalized["scales"] = _dedupe_strings(cleaned_scales)

    if "system_types" not in normalized and "system_type" in normalized:
        raw_sys = str(normalized["system_type"]).strip().lower()
        normalized["system_types"] = [raw_sys] if raw_sys else ["analogue", "digital"]
    elif "system_types" not in normalized:
        normalized["system_types"] = ["analogue", "digital"]
    elif isinstance(normalized["system_types"], list):
        cleaned_systems = [
            str(item).strip().lower() for item in normalized["system_types"] if str(item).strip()
        ]
        normalized["system_types"] = _dedupe_strings(cleaned_systems)

    return normalized


def format_scales(part: dict[str, Any]) -> str:
    """Format a part's ``scales`` list as a comma-delimited display string."""
    raw = part.get("scales")
    if isinstance(raw, list) and raw:
        return ", ".join(str(item).strip() for item in raw if str(item).strip()) or "—"
    legacy = str(part.get("scale", "")).strip()
    return legacy or "—"


def format_system_types(part: dict[str, Any]) -> str:
    """Format a part's ``system_types`` list as a comma-delimited display string."""
    raw = part.get("system_types")
    if isinstance(raw, list) and raw:
        return ", ".join(str(item).strip() for item in raw if str(item).strip()) or "—"
    legacy = str(part.get("system_type", "")).strip().lower()
    return legacy or "—"


@dataclass
class TrackPart:
    """Specification v2.3 TrackPart model with multi-scale and multi-system arrays."""

    part_number: str
    name: str
    brand: str
    category: str = "Uncategorized"
    scales: list[str] = field(default_factory=lambda: ["1:32"])
    system_types: list[str] = field(default_factory=lambda: ["analogue", "digital"])
    schema_version: str = SPEC_VERSION
    description: str = ""
    catalog_sku: str | None = None
    qualified_id: str | None = None
    surface: dict[str, Any] = field(default_factory=dict)
    ports: list[dict[str, Any]] = field(default_factory=list)
    slots: list[dict[str, Any]] = field(default_factory=list)
    interaction: dict[str, Any] = field(default_factory=lambda: {"sensors": [], "switches": []})

    @property
    def sku(self) -> str:
        """Return ``catalog_sku`` if set, otherwise ``part_number``."""
        return self.catalog_sku or self.part_number

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrackPart:
        """Deserialize a TrackPart from a v2.3 or legacy scalar dictionary."""
        norm = normalize_part_metadata(data)
        scales = norm.get("scales")
        if not isinstance(scales, list) or not scales:
            scales = ["1:32"]
        system_types = norm.get("system_types")
        if not isinstance(system_types, list) or not system_types:
            system_types = ["analogue", "digital"]

        part_number = str(norm.get("part_number") or norm.get("id") or "UNKNOWN").strip()
        return cls(
            part_number=part_number,
            name=str(norm.get("name", part_number)),
            brand=str(norm.get("brand", "Unknown")),
            category=str(norm.get("category", "Uncategorized")),
            scales=[str(s) for s in scales],
            system_types=[str(s).lower() for s in system_types],
            schema_version=str(norm.get("schema_version", SPEC_VERSION)),
            description=str(norm.get("description", "")),
            catalog_sku=(str(norm["catalog_sku"]) if norm.get("catalog_sku") is not None else None),
            qualified_id=(
                str(norm["qualified_id"]) if norm.get("qualified_id") is not None else None
            ),
            surface=copy.deepcopy(norm.get("surface", {}))
            if isinstance(norm.get("surface"), dict)
            else {},
            ports=copy.deepcopy(norm.get("ports", []))
            if isinstance(norm.get("ports"), list)
            else [],
            slots=copy.deepcopy(norm.get("slots", []))
            if isinstance(norm.get("slots"), list)
            else [],
            interaction=copy.deepcopy(norm.get("interaction", {"sensors": [], "switches": []}))
            if isinstance(norm.get("interaction"), dict)
            else {"sensors": [], "switches": []},
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this TrackPart into a v2.3 dictionary."""
        payload: dict[str, Any] = {
            "schema_version": self.schema_version,
            "part_number": self.part_number,
            "name": self.name,
            "brand": self.brand,
            "scales": list(self.scales),
            "system_types": list(self.system_types),
            "category": self.category,
            "description": self.description,
            "surface": copy.deepcopy(self.surface),
            "ports": copy.deepcopy(self.ports),
            "slots": copy.deepcopy(self.slots),
            "interaction": copy.deepcopy(self.interaction),
        }
        if self.catalog_sku is not None:
            payload["catalog_sku"] = self.catalog_sku
        if self.qualified_id is not None:
            payload["qualified_id"] = self.qualified_id
        return payload


def validate_v23_metadata(data: dict[str, Any], *, allow_legacy: bool = False) -> list[str]:
    """Validate v2.3 ``scales`` and ``system_types`` array metadata."""
    target = normalize_part_metadata(data) if allow_legacy else data
    errors: list[str] = []

    scales = target.get("scales")
    if not isinstance(scales, list) or len(scales) < 1:
        errors.append("Schema v2.3: 'scales' must be a non-empty array of strings.")
    else:
        seen_scales: set[str] = set()
        for idx, scale in enumerate(scales):
            if not isinstance(scale, str) or not scale.strip():
                errors.append(f"Schema v2.3: scales[{idx}] must be a non-empty string.")
                continue
            if scale not in VALID_SCALES:
                errors.append(
                    f"Schema v2.3: invalid scale {scale!r}; expected one of {VALID_SCALES}."
                )
            if scale in seen_scales:
                errors.append(f"Schema v2.3: duplicate scale {scale!r} in 'scales'.")
            seen_scales.add(scale)

    system_types = target.get("system_types")
    if not isinstance(system_types, list) or len(system_types) < 1:
        errors.append("Schema v2.3: 'system_types' must be a non-empty array of strings.")
    else:
        seen_systems: set[str] = set()
        for idx, sys_type in enumerate(system_types):
            if not isinstance(sys_type, str) or not sys_type.strip():
                errors.append(f"Schema v2.3: system_types[{idx}] must be a non-empty string.")
                continue
            normalized_sys = sys_type.strip().lower()
            if normalized_sys not in VALID_SYSTEM_TYPES:
                errors.append(
                    f"Schema v2.3: invalid system_type {sys_type!r}; "
                    f"expected one of {VALID_SYSTEM_TYPES}."
                )
            if normalized_sys in seen_systems:
                errors.append(f"Schema v2.3: duplicate system_type {sys_type!r} in 'system_types'.")
            seen_systems.add(normalized_sys)

    return errors


def validate_layer_1(data: dict[str, Any]) -> list[str]:
    """Validate Layer 1 roadbed boundary polygon and dimensional properties."""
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


def validate_layer_2(data: dict[str, Any]) -> tuple[list[str], set[str]]:
    """Validate Layer 2 connection ports, unit normals, and terminal positions."""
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
                errors.append(f"Layer 2: terminal {term_id!r} invalid position coordinates: {exc}")

    return errors, terminal_ids


def validate_layer_3(
    data: dict[str, Any],
    terminal_ids: set[str],
) -> tuple[list[str], set[str]]:
    """Validate Layer 3 procedural guide slots and terminal referential integrity."""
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


def validate_layer_4(data: dict[str, Any], slot_ids: set[str]) -> list[str]:
    """Validate Layer 4 sensors and switches against declared Layer 3 slots."""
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
                f"Layer 4: sensor {sensor_id!r} references unknown monitored_slot_id {monitored!r}."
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


def validate_track_part(data: dict[str, Any], *, allow_legacy: bool = True) -> list[str]:
    """Validate a track part dictionary against v2.3 metadata and Layers 1–4."""
    if not isinstance(data, dict):
        return ["Part definition must be a JSON object."]

    errors: list[str] = []
    errors.extend(validate_v23_metadata(data, allow_legacy=allow_legacy))
    errors.extend(validate_layer_1(data))
    layer2_errors, terminal_ids = validate_layer_2(data)
    errors.extend(layer2_errors)
    layer3_errors, slot_ids = validate_layer_3(data, terminal_ids)
    errors.extend(layer3_errors)
    errors.extend(validate_layer_4(data, slot_ids))
    return errors
