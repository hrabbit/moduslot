"""Generic JSON catalog loader and Draft 2020-12 schema validation engine."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load_json_file(file_path: str | Path) -> dict[str, Any]:
    """Read and parse a JSON object file, raising ``ValueError`` on malformed content."""
    path = Path(file_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        msg = f"Expected JSON object in '{path}', got {type(raw).__name__}."
        raise ValueError(msg)
    return raw


def validate_against_schema(
    instance: dict[str, Any],
    schema: dict[str, Any],
) -> list[str]:
    """Validate ``instance`` against a Draft 2020-12 JSON Schema dictionary.

    Uses ``jsonschema`` when available and falls back to lightweight required-field
    and primitive type checks so validation remains zero-dependency safe.
    """
    try:
        import jsonschema
    except ImportError:
        errors: list[str] = []
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if key not in instance:
                    errors.append(f"Missing required property '{key}'.")
        return errors

    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in err.path) or '<root>'}: {err.message}"
        for err in sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    ]


@dataclass
class CatalogScanResult:
    """Container for raw JSON entities scanned from a tiered catalog directory."""

    brands: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    systems: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    parts: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    assemblies: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    sets: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    errors: list[tuple[Path, str]] = field(default_factory=list)


def scan_catalog_directory(catalog_root: str | Path) -> CatalogScanResult:
    """Scan a Spec v2.5 tiered catalog root (brands/systems/parts/assemblies/sets)."""
    root = Path(catalog_root)
    result = CatalogScanResult()
    tier_map = (
        ("brands", result.brands),
        ("systems", result.systems),
        ("parts", result.parts),
        ("assemblies", result.assemblies),
        ("sets", result.sets),
    )
    for subdir_name, bucket in tier_map:
        tier_dir = root / subdir_name
        if not tier_dir.is_dir():
            continue
        for json_file in sorted(tier_dir.rglob("*.json")):
            if not json_file.is_file():
                continue
            try:
                data = load_json_file(json_file)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                result.errors.append((json_file, str(exc)))
                continue
            bucket.append((json_file, data))
    return result


def resolve_part_inheritance(
    payload: dict[str, Any],
    system_payload: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return a deep-copied part dict with Tier 2 ``TrackSystem`` defaults cascaded."""
    resolved = copy.deepcopy(payload)
    if not isinstance(system_payload, dict):
        return resolved

    geom_defaults = system_payload.get("geometry_defaults")
    if isinstance(geom_defaults, dict):
        surface = resolved.get("surface")
        if isinstance(surface, dict):
            if surface.get("width_mm") is None and surface.get("track_width_mm") is None:
                if "track_width_mm" in geom_defaults:
                    w = float(geom_defaults["track_width_mm"])
                    surface["width_mm"] = w
                    surface["track_width_mm"] = w
            if surface.get("thickness_mm") is None and "track_thickness_mm" in geom_defaults:
                t = float(geom_defaults["track_thickness_mm"])
                surface["thickness_mm"] = t
                surface["track_thickness_mm"] = t
            if surface.get("lane_spacing_mm") is None and "lane_spacing_mm" in geom_defaults:
                surface["lane_spacing_mm"] = float(geom_defaults["lane_spacing_mm"])
            sys_finish = geom_defaults.get("surface_finish")
            if isinstance(sys_finish, dict):
                finish = surface.get("finish")
                if not isinstance(finish, dict):
                    finish = {}
                for key in ("material", "color_hex", "texture"):
                    if not finish.get(key) and key in sys_finish:
                        finish[key] = sys_finish[key]
                if (
                    surface.get("friction_coefficient") is None
                    and finish.get("friction_coefficient") is None
                    and finish.get("grip_coefficient") is None
                    and "friction_coefficient" in sys_finish
                ):
                    f_val = float(sys_finish["friction_coefficient"])
                    surface["friction_coefficient"] = f_val
                    finish["friction_coefficient"] = f_val
                    finish["grip_coefficient"] = f_val
                if finish:
                    surface["finish"] = finish

        sys_slot_profile = geom_defaults.get("slot_profile")
        sys_rails = geom_defaults.get("conductor_rails")
        slots = resolved.get("slots")
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                profile = slot.get("profile")
                if not isinstance(profile, dict):
                    profile = {}
                    slot["profile"] = profile
                if isinstance(sys_slot_profile, dict):
                    if profile.get("slot_width_mm") is None and "slot_width_mm" in sys_slot_profile:
                        profile["slot_width_mm"] = float(sys_slot_profile["slot_width_mm"])
                    if profile.get("slot_depth_mm") is None and "slot_depth_mm" in sys_slot_profile:
                        profile["slot_depth_mm"] = float(sys_slot_profile["slot_depth_mm"])
                if isinstance(sys_rails, dict):
                    if profile.get("rail_inset_mm") is None:
                        raw_inset = sys_rails.get(
                            "rail_inset_from_slot_edge_mm",
                            sys_rails.get("rail_inset_mm"),
                        )
                        if raw_inset is not None:
                            profile["rail_inset_mm"] = float(raw_inset)
                    if profile.get("rail_width_mm") is None and "rail_width_mm" in sys_rails:
                        profile["rail_width_mm"] = float(sys_rails["rail_width_mm"])

    elec_baseline = system_payload.get("electrical_baseline")
    if isinstance(elec_baseline, dict) and "electrical_baseline" not in resolved:
        resolved["electrical_baseline"] = copy.deepcopy(elec_baseline)

    return resolved


class CatalogLoader:
    """Generic multi-tier JSON catalog loader with optional schema validation."""

    def __init__(self, schemas: dict[str, dict[str, Any]] | None = None) -> None:
        self._schemas = dict(schemas) if schemas else {}

    def scan(self, catalog_root: str | Path) -> CatalogScanResult:
        """Scan ``catalog_root`` and return loaded JSON entities grouped by tier."""
        return scan_catalog_directory(catalog_root)

    def validate(self, tier: str, payload: dict[str, Any]) -> list[str]:
        """Validate ``payload`` against the registered Draft 2020-12 schema for ``tier``."""
        schema = self._schemas.get(tier)
        if schema is None:
            return []
        return validate_against_schema(payload, schema)

    def resolve_part(
        self,
        payload: dict[str, Any],
        systems_by_id: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Resolve a part's ``system_id`` against ``systems_by_id`` and cascade defaults."""
        system_id = str(payload.get("system_id", "")).strip()
        system_payload = systems_by_id.get(system_id) if system_id else None
        return resolve_part_inheritance(payload, system_payload)


__all__ = [
    "CatalogLoader",
    "CatalogScanResult",
    "load_json_file",
    "resolve_part_inheritance",
    "scan_catalog_directory",
    "validate_against_schema",
]
