"""Universal Track Part Specification v2.5 normalization and Tier 1–5 schema validator."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from modules.parts_manager.geometry import Point2D, Vector2D, geometry_from_dict
from modules.parts_manager.models import (
    SPEC_VERSION,
    Assembly,
    Brand,
    ElectricalLayer,
    TrackPart,
    TrackSet,
    TrackSystem,
    _dedupe_strings,
)

__all__ = [
    "SPEC_VERSION",
    "VALID_FEED_TYPES",
    "VALID_SCALES",
    "VALID_SET_ENTITY_TYPES",
    "VALID_SYSTEM_TYPES",
    "Assembly",
    "Brand",
    "ElectricalLayer",
    "TrackPart",
    "TrackSet",
    "TrackSystem",
    "format_scales",
    "format_system_types",
    "get_assembly_schema_path",
    "get_brand_schema_path",
    "get_schema_path",
    "get_trackset_schema_path",
    "get_tracksystem_schema_path",
    "load_assembly_schema",
    "load_brand_schema",
    "load_schema",
    "load_trackset_schema",
    "load_tracksystem_schema",
    "normalize_part_metadata",
    "validate_assembly",
    "validate_brand",
    "validate_electrical_layer",
    "validate_layer_1",
    "validate_layer_2",
    "validate_layer_3",
    "validate_layer_4",
    "validate_track_part",
    "validate_track_set",
    "validate_track_system",
    "validate_v23_metadata",
]

VALID_SCALES: tuple[str, ...] = ("1:24", "1:32", "1:43", "1:64", "1:87", "custom")
VALID_SYSTEM_TYPES: tuple[str, ...] = ("analogue", "digital")
VALID_FEED_TYPES: tuple[str, ...] = ("analogue_dc", "digital_pwm", "isolated")
VALID_SET_ENTITY_TYPES: tuple[str, ...] = ("set", "track_set")

_SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"
_SCHEMA_PATH = _SCHEMAS_DIR / "track_part.schema.json"
_BRAND_SCHEMA_PATH = _SCHEMAS_DIR / "brand.schema.json"
_TRACKSYSTEM_SCHEMA_PATH = _SCHEMAS_DIR / "tracksystem.schema.json"
_ASSEMBLY_SCHEMA_PATH = _SCHEMAS_DIR / "assembly.schema.json"
_TRACKSET_SCHEMA_PATH = _SCHEMAS_DIR / "track_set.schema.json"

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def get_schema_path() -> Path:
    """Return the path to the bundled v2.5 Tier 3 TrackPart JSON schema."""
    return _SCHEMA_PATH


def load_schema() -> dict[str, Any]:
    """Load and return the v2.5 Tier 3 TrackPart JSON schema dictionary."""
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


def get_brand_schema_path() -> Path:
    """Return the path to the bundled v2.5 Tier 1 Brand JSON schema."""
    return _BRAND_SCHEMA_PATH


def load_brand_schema() -> dict[str, Any]:
    """Load and return the v2.5 Tier 1 Brand JSON schema dictionary."""
    return json.loads(_BRAND_SCHEMA_PATH.read_text(encoding="utf-8"))


def get_tracksystem_schema_path() -> Path:
    """Return the path to the bundled v2.5 Tier 2 TrackSystem JSON schema."""
    return _TRACKSYSTEM_SCHEMA_PATH


def load_tracksystem_schema() -> dict[str, Any]:
    """Load and return the v2.5 Tier 2 TrackSystem JSON schema dictionary."""
    return json.loads(_TRACKSYSTEM_SCHEMA_PATH.read_text(encoding="utf-8"))


def get_assembly_schema_path() -> Path:
    """Return the path to the bundled v2.5 Tier 4 Assembly JSON schema."""
    return _ASSEMBLY_SCHEMA_PATH


def load_assembly_schema() -> dict[str, Any]:
    """Load and return the v2.5 Tier 4 Assembly JSON schema dictionary."""
    return json.loads(_ASSEMBLY_SCHEMA_PATH.read_text(encoding="utf-8"))


def get_trackset_schema_path() -> Path:
    """Return the path to the bundled v2.5 Tier 5 TrackSet JSON schema."""
    return _TRACKSET_SCHEMA_PATH


def load_trackset_schema() -> dict[str, Any]:
    """Load and return the v2.5 Tier 5 TrackSet JSON schema dictionary."""
    return json.loads(_TRACKSET_SCHEMA_PATH.read_text(encoding="utf-8"))


def normalize_part_metadata(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy scalar ``scale`` / ``system_type`` into v2.3+ array fields.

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


def validate_brand(data: dict[str, Any]) -> list[str]:
    """Validate a Tier 1 Brand dictionary against Specification v2.5."""
    if not isinstance(data, dict):
        return ["Brand definition must be a JSON object."]

    errors: list[str] = []
    for req in ("schema_version", "brand_id", "name"):
        val = data.get(req)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Brand: missing or empty required field '{req}'.")

    ui_pres = data.get("ui_presentation")
    if ui_pres is not None:
        if not isinstance(ui_pres, dict):
            errors.append("Brand: 'ui_presentation' must be an object.")
        else:
            for color_key in ("brand_color_primary", "brand_color_secondary"):
                color_val = ui_pres.get(color_key)
                if color_val is not None and (
                    not isinstance(color_val, str) or not _HEX_COLOR_RE.match(color_val)
                ):
                    errors.append(
                        f"Brand: ui_presentation.{color_key} must be a 6-digit hex color "
                        f"(got {color_val!r})."
                    )
    return errors


def validate_track_system(data: dict[str, Any]) -> list[str]:
    """Validate a Tier 2 TrackSystem dictionary against Specification v2.5."""
    if not isinstance(data, dict):
        return ["TrackSystem definition must be a JSON object."]

    errors: list[str] = []
    for req in ("schema_version", "system_id", "brand_id", "name"):
        val = data.get(req)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"TrackSystem: missing or empty required field '{req}'.")

    errors.extend(validate_v23_metadata(data, allow_legacy=False))

    geom = data.get("geometry_defaults")
    if not isinstance(geom, dict):
        errors.append("TrackSystem: missing or invalid 'geometry_defaults' object.")
    else:
        for dim in ("track_width_mm", "lane_spacing_mm", "track_thickness_mm"):
            raw = geom.get(dim)
            if raw is None or isinstance(raw, bool):
                errors.append(f"TrackSystem: geometry_defaults missing '{dim}'.")
            else:
                try:
                    if float(raw) <= 0.0:
                        errors.append(f"TrackSystem: geometry_defaults.{dim} must be > 0.")
                except (TypeError, ValueError):
                    errors.append(f"TrackSystem: geometry_defaults.{dim} must be numeric.")

    elec = data.get("electrical_baseline")
    if not isinstance(elec, dict):
        errors.append("TrackSystem: missing or invalid 'electrical_baseline' object.")
    else:
        for non_neg in ("linear_rail_resistance_ohms_per_m", "joint_contact_resistance_ohms"):
            raw = elec.get(non_neg)
            if raw is None or isinstance(raw, bool):
                errors.append(f"TrackSystem: electrical_baseline missing '{non_neg}'.")
            else:
                try:
                    if float(raw) < 0.0:
                        errors.append(f"TrackSystem: electrical_baseline.{non_neg} must be >= 0.")
                except (TypeError, ValueError):
                    errors.append(f"TrackSystem: electrical_baseline.{non_neg} must be numeric.")

        for pos_field in ("max_permissible_voltage_drop_v", "max_recommended_current_a"):
            raw = elec.get(pos_field)
            if raw is None or isinstance(raw, bool):
                errors.append(f"TrackSystem: electrical_baseline missing '{pos_field}'.")
            else:
                try:
                    if float(raw) <= 0.0:
                        errors.append(f"TrackSystem: electrical_baseline.{pos_field} must be > 0.")
                except (TypeError, ValueError):
                    errors.append(f"TrackSystem: electrical_baseline.{pos_field} must be numeric.")

        nom_v = elec.get("nominal_supply_voltage_v")
        if nom_v is None or isinstance(nom_v, bool):
            errors.append("TrackSystem: electrical_baseline missing 'nominal_supply_voltage_v'.")
        elif isinstance(nom_v, dict):
            if not nom_v:
                errors.append("TrackSystem: nominal_supply_voltage_v map must be non-empty.")
            for k, v in nom_v.items():
                try:
                    if isinstance(v, bool) or float(v) <= 0.0:
                        errors.append(f"TrackSystem: nominal_supply_voltage_v[{k!r}] must be > 0.")
                except (TypeError, ValueError):
                    errors.append(f"TrackSystem: nominal_supply_voltage_v[{k!r}] must be numeric.")
        else:
            try:
                if float(nom_v) <= 0.0:
                    errors.append("TrackSystem: nominal_supply_voltage_v must be > 0.")
            except (TypeError, ValueError):
                errors.append("TrackSystem: nominal_supply_voltage_v must be numeric or map.")

    return errors


def validate_v23_metadata(data: dict[str, Any], *, allow_legacy: bool = False) -> list[str]:
    """Validate v2.3+ ``scales`` and ``system_types`` array metadata."""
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


def validate_electrical_layer(data: dict[str, Any]) -> list[str]:
    """Validate optional Layer 4 ``electrical`` powerbase block."""
    electrical = data.get("electrical")
    if electrical is None:
        return []
    if not isinstance(electrical, dict):
        return ["Layer 4: 'electrical' must be an object."]

    errors: list[str] = []
    is_feed = electrical.get("is_power_feed", False)
    if not isinstance(is_feed, bool):
        errors.append("Layer 4: electrical.is_power_feed must be a boolean.")

    feed_type = electrical.get("feed_type")
    if feed_type is not None:
        if not isinstance(feed_type, str) or feed_type not in VALID_FEED_TYPES:
            errors.append(
                f"Layer 4: electrical.feed_type {feed_type!r} must be one of {VALID_FEED_TYPES}."
            )
    elif is_feed:
        errors.append("Layer 4: electrical.feed_type is required when is_power_feed is true.")

    for pos_field in ("supply_voltage_v", "max_current_a"):
        raw = electrical.get(pos_field)
        if raw is not None:
            if isinstance(raw, bool):
                errors.append(f"Layer 4: electrical.{pos_field} must be numeric.")
            else:
                try:
                    if float(raw) <= 0.0:
                        errors.append(f"Layer 4: electrical.{pos_field} must be > 0.")
                except (TypeError, ValueError):
                    errors.append(f"Layer 4: electrical.{pos_field} must be numeric.")

    internal_r = electrical.get("internal_resistance_ohms")
    if internal_r is not None:
        if isinstance(internal_r, bool):
            errors.append("Layer 4: electrical.internal_resistance_ohms must be numeric.")
        else:
            try:
                if float(internal_r) < 0.0:
                    errors.append("Layer 4: electrical.internal_resistance_ohms must be >= 0.")
            except (TypeError, ValueError):
                errors.append("Layer 4: electrical.internal_resistance_ohms must be numeric.")

    telemetry = electrical.get("telemetry_support")
    if telemetry is not None and (
        not isinstance(telemetry, list)
        or any(not isinstance(item, str) or not item.strip() for item in telemetry)
    ):
        errors.append("Layer 4: electrical.telemetry_support must be a list of non-empty strings.")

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
    """Validate Layer 4 sensors, switches, and optional electrical block."""
    errors: list[str] = []
    errors.extend(validate_electrical_layer(data))

    interaction = data.get("interaction")
    if interaction is None:
        return errors
    if not isinstance(interaction, dict):
        errors.append("Layer 4: 'interaction' must be an object.")
        return errors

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
    """Validate a Tier 3 TrackPart dictionary against v2.5 metadata and Layers 1–4."""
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


def validate_assembly(data: dict[str, Any], *, allow_legacy: bool = True) -> list[str]:
    """Validate a Tier 4 compound Assembly dictionary against Specification v2.5."""
    if not isinstance(data, dict):
        return ["Assembly definition must be a JSON object."]

    errors: list[str] = []
    if data.get("is_assembly") is not True:
        errors.append("Assembly: 'is_assembly' must be true.")

    sys_id = data.get("system_id")
    if not isinstance(sys_id, str) or not sys_id.strip():
        errors.append("Assembly: missing or empty required field 'system_id'.")

    info = data.get("assembly_info")
    if not isinstance(info, dict):
        errors.append("Assembly: missing or invalid 'assembly_info' object.")
    else:
        comp_parts = info.get("component_parts")
        if not isinstance(comp_parts, list) or len(comp_parts) < 2:
            errors.append("Assembly: assembly_info.component_parts must list at least 2 parts.")
        joint_offsets = info.get("joint_offsets_y")
        if joint_offsets is not None:
            if not isinstance(joint_offsets, list):
                errors.append("Assembly: assembly_info.joint_offsets_y must be a list of numbers.")
            else:
                for idx, val in enumerate(joint_offsets):
                    if isinstance(val, bool):
                        errors.append(f"Assembly: joint_offsets_y[{idx}] must be numeric.")
                    else:
                        try:
                            float(val)
                        except (TypeError, ValueError):
                            errors.append(f"Assembly: joint_offsets_y[{idx}] must be numeric.")

    errors.extend(validate_track_part(data, allow_legacy=allow_legacy))
    return errors


def validate_track_set(data: dict[str, Any]) -> list[str]:
    """Validate a Tier 5 commercial boxed TrackSet dictionary against Specification v2.5."""
    if not isinstance(data, dict):
        return ["TrackSet definition must be a JSON object."]

    errors: list[str] = []
    entity_type = str(data.get("entity_type", "")).strip().lower()
    if entity_type not in VALID_SET_ENTITY_TYPES:
        errors.append(
            f"TrackSet: 'entity_type' must be one of {VALID_SET_ENTITY_TYPES} "
            f"(got {entity_type!r})."
        )

    for req in ("set_number", "name"):
        val = data.get(req)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"TrackSet: missing or empty required field '{req}'.")

    if not data.get("brand") and not data.get("brand_id"):
        errors.append("TrackSet: must declare 'brand' or 'brand_id'.")

    inventory = data.get("inventory")
    if not isinstance(inventory, list) or not inventory:
        errors.append("TrackSet: 'inventory' must be a non-empty BOM array.")
    else:
        for idx, entry in enumerate(inventory):
            if not isinstance(entry, dict):
                errors.append(f"TrackSet: inventory[{idx}] must be an object.")
                continue
            pnum = entry.get("part_number")
            if not isinstance(pnum, str) or not pnum.strip():
                errors.append(f"TrackSet: inventory[{idx}] missing 'part_number'.")
            qty = entry.get("quantity")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                errors.append(f"TrackSet: inventory[{idx}].quantity must be an integer >= 1.")

    packaging = data.get("packaging")
    if packaging is not None:
        if not isinstance(packaging, dict):
            errors.append("TrackSet: 'packaging' must be an object.")
        else:
            for dim in ("box_length_mm", "box_width_mm", "box_height_mm", "weight_g"):
                raw = packaging.get(dim)
                if raw is not None:
                    if isinstance(raw, bool):
                        errors.append(f"TrackSet: packaging.{dim} must be numeric.")
                    else:
                        try:
                            if float(raw) <= 0.0:
                                errors.append(f"TrackSet: packaging.{dim} must be > 0.")
                        except (TypeError, ValueError):
                            errors.append(f"TrackSet: packaging.{dim} must be numeric.")

    return errors
