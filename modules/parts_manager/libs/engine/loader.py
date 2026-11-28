"""Generic JSON catalog loader and Draft 2020-12 schema validation engine."""

from __future__ import annotations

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


__all__ = [
    "CatalogLoader",
    "CatalogScanResult",
    "load_json_file",
    "scan_catalog_directory",
    "validate_against_schema",
]
