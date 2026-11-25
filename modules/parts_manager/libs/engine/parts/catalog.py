"""Part catalog registry, JSON serialization utility, and deterministic directory loader."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Iterable, List, Optional, Tuple

from slotcar_engine.core.schema import TrackPart, TrackSet
from slotcar_engine.core.validator import SchemaError, TrackPartValidator, TrackSetValidator
from slotcar_engine.parts.carrera import get_carrera_parts
from slotcar_engine.parts.carrera_go import get_carrera_go_parts
from slotcar_engine.parts.scalextric import get_scalextric_parts
from slotcar_engine.parts.sets import get_benchmark_sets
from slotcar_engine.parts.tomy_afx import get_tomy_afx_parts


def part_sort_key(part: TrackPart) -> Tuple[str, str, str]:
    """Deterministic ordering key: Brand -> Scale -> Part Number."""
    return (part.brand.lower(), part.scale.lower(), part.part_number.lower())


def set_sort_key(track_set: TrackSet) -> Tuple[str, str, str]:
    """Deterministic ordering key for sets: Brand -> Scale -> Set Number."""
    return (track_set.brand.lower(), track_set.scale.lower(), track_set.set_number.lower())


def sort_parts_deterministic(parts: Iterable[TrackPart]) -> List[TrackPart]:
    """Return a deterministically sorted list of TrackParts."""
    return sorted(parts, key=part_sort_key)


def sort_sets_deterministic(sets: Iterable[TrackSet]) -> List[TrackSet]:
    """Return a deterministically sorted list of TrackSets."""
    return sorted(sets, key=set_sort_key)


def get_benchmark_parts() -> List[TrackPart]:
    """Instantiate all benchmark archetype parts across 1:24, 1:32, 1:43, and 1:64 scales."""
    parts = [
        *get_carrera_parts(),
        *get_carrera_go_parts(),
        *get_scalextric_parts(),
        *get_tomy_afx_parts(),
    ]
    return sort_parts_deterministic(parts)


def _part_filename(part: TrackPart) -> str:
    """Canonical filename for a part JSON file."""
    if part.part_number.upper() in ("30365-A", "30365-B"):
        return f"{part.part_number.upper()}.json"
    if part.part_number.upper() in ("30373-A", "30373-B", "30373-C"):
        return f"carrera_{part.part_number.lower().replace('-', '_')}.json"
    if part.part_number.upper().startswith("AFX-"):
        return f"{part.part_number.lower().replace('-', '_')}.json"
    if part.catalog_sku and part.subvariant_code:
        sku_slug = re.sub(r"[^a-z0-9]+", "_", part.catalog_sku.lower()).strip("_")
        var_slug = re.sub(r"[^a-z0-9]+", "_", part.subvariant_code.lower()).strip("_")
        return f"{sku_slug}_{var_slug}.json"
    if part.brand.lower() == "scalextric":
        num_slug = re.sub(r"[^a-z0-9]+", "_", part.part_number.lower()).strip("_")
        return f"{num_slug}.json"
    brand_slug = re.sub(r"[^a-z0-9]+", "_", part.brand.lower()).strip("_")
    num_slug = re.sub(r"[^a-z0-9]+", "_", part.part_number.lower()).strip("_")
    return f"{brand_slug}_{num_slug}.json"


def export_parts_to_directory(
    parts: Iterable[TrackPart],
    output_dir: str | Path,
    validate: bool = True,
) -> List[Path]:
    """Validate and serialize TrackParts into individual schema-compliant JSON files."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    validator = TrackPartValidator()
    written: List[Path] = []
    for part in sort_parts_deterministic(parts):
        if validate:
            validator.validate_all(part, raise_on_error=True)
        file_path = out_path / _part_filename(part)
        file_path.write_text(part.to_json(indent=2) + "\n", encoding="utf-8")
        written.append(file_path)
    return written


def load_part_from_file(
    file_path: str | Path,
    validator: Optional[TrackPartValidator] = None,
) -> TrackPart:
    """Parse and validate a single JSON TrackPart file with explicit error reporting."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"TrackPart JSON file not found: {path}")

    raw_text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise SchemaError(
            f"Malformed JSON in '{path}' at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc

    try:
        part = TrackPart.from_dict(data)
    except (ValueError, KeyError, TypeError) as exc:
        raise SchemaError(f"Schema violation in '{path}': {exc}") from exc

    active_validator = validator or TrackPartValidator()
    active_validator.validate_all(part, raise_on_error=True)
    return part


def _set_filename(track_set: TrackSet) -> str:
    """Canonical filename for a TrackSet JSON file."""
    brand_slug = re.sub(r"[^a-z0-9]+", "_", track_set.brand.lower()).strip("_")
    num_slug = re.sub(r"[^a-z0-9]+", "_", track_set.set_number.lower()).strip("_")
    return f"set_{brand_slug}_{num_slug}.json"


def export_catalog_to_directory(
    parts: Iterable[TrackPart],
    sets: Iterable[TrackSet],
    output_dir: str | Path,
    validate: bool = True,
) -> Tuple[List[Path], List[Path]]:
    """Validate and serialize both TrackParts and TrackSets into a directory."""
    parts_list = sort_parts_deterministic(parts)
    sets_list = sort_sets_deterministic(sets)
    written_parts = export_parts_to_directory(parts_list, output_dir, validate=validate)
    out_path = Path(output_dir)
    set_validator = TrackSetValidator()
    written_sets: List[Path] = []
    for tset in sets_list:
        if validate:
            set_validator.validate_set(tset, parts_list, raise_on_error=True)
        fpath = out_path / _set_filename(tset)
        fpath.write_text(tset.to_json(indent=2) + "\n", encoding="utf-8")
        written_sets.append(fpath)
    return written_parts, written_sets


def load_catalog_from_directory(
    directory_path: str | Path,
    part_validator: Optional[TrackPartValidator] = None,
    set_validator: Optional[TrackSetValidator] = None,
) -> Tuple[List[TrackPart], List[TrackSet]]:
    """Scan directory for all TrackPart and TrackSet JSON files, parse, cross-validate, and sort."""
    dir_path = Path(directory_path)
    if not dir_path.is_dir():
        raise FileNotFoundError(f"Parts directory not found: {dir_path}")

    p_val = part_validator or TrackPartValidator()
    s_val = set_validator or TrackSetValidator()
    parts: List[TrackPart] = []
    sets: List[TrackSet] = []

    for json_file in sorted(dir_path.glob("*.json")):
        raw_text = json_file.read_text(encoding="utf-8")
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise SchemaError(
                f"Malformed JSON in '{json_file}' at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc

        if isinstance(data, dict) and data.get("entity_type") == "track_set":
            try:
                tset = TrackSet.from_dict(data)
            except (ValueError, KeyError, TypeError) as exc:
                raise SchemaError(f"TrackSet schema violation in '{json_file}': {exc}") from exc
            sets.append(tset)
        else:
            try:
                part = TrackPart.from_dict(data)
            except (ValueError, KeyError, TypeError) as exc:
                raise SchemaError(f"Schema violation in '{json_file}': {exc}") from exc
            p_val.validate_all(part, raise_on_error=True)
            parts.append(part)

    sorted_parts = sort_parts_deterministic(parts)
    sorted_sets = sort_sets_deterministic(sets)
    for tset in sorted_sets:
        s_val.validate_set(tset, sorted_parts, raise_on_error=True)
    return sorted_parts, sorted_sets


def load_parts_from_directory(
    directory_path: str | Path,
    validator: Optional[TrackPartValidator] = None,
) -> List[TrackPart]:
    """Scan a directory for TrackPart .json files (skipping TrackSet files), validate, and sort."""
    parts, _ = load_catalog_from_directory(directory_path, part_validator=validator)
    return parts
