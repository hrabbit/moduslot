"""Recursive hierarchical JSON catalog loader (ICatalogLoader).

Scans nested brand/category directories via Path.rglob('*.json'), validates all
TrackParts and TrackSets, and indexes them by both qualified IDs
('<brand>/<category>/<sku>') and local SKUs.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import json
from pathlib import Path
from typing import Dict, Optional

from slotcar_engine.core.schema import TrackPart, TrackSet
from slotcar_engine.core.validator import SchemaError, TrackPartValidator, TrackSetValidator
from slotcar_engine.parts.registry import CatalogRegistry


class ICatalogLoader(ABC):
    """Loads hierarchical part and set JSON catalogs into dual-indexed maps."""

    @abstractmethod
    def load_parts(self, parts_dir: Path) -> Dict[str, TrackPart]:
        """Recursively scan sub-folders, indexing by both local SKU and namespaced qualified ID."""
        pass

    @abstractmethod
    def load_sets(self, sets_dir: Path) -> Dict[str, TrackSet]:
        """Recursively scan sets sub-folders, indexing by set_number and qualified ID."""
        pass


def _qualified_id_from_path(root: Path, json_file: Path, fallback_prefix: str, item_id: str) -> str:
    """Derive canonical qualified ID '<brand>/<category>/<stem>' from relative folder structure."""
    rel = json_file.relative_to(root).with_suffix("")
    parts = [p.lower().replace(" ", "_") for p in rel.parts[:-1]]
    stem = rel.parts[-1]
    if parts:
        return "/".join([*parts, stem])
    return f"{fallback_prefix}/{item_id}"


class RecursiveCatalogLoader(ICatalogLoader):
    """Default Path.rglob('*.json') implementation of ICatalogLoader."""

    def __init__(
        self,
        part_validator: Optional[TrackPartValidator] = None,
        set_validator: Optional[TrackSetValidator] = None,
    ) -> None:
        self.part_validator = part_validator or TrackPartValidator()
        self.set_validator = set_validator or TrackSetValidator()

    def load_registry(
        self,
        parts_dir: str | Path,
        sets_dir: Optional[str | Path] = None,
        validate: bool = True,
    ) -> CatalogRegistry:
        """Load parts (and optionally sets) recursively into a validated CatalogRegistry."""
        p_root = Path(parts_dir)
        if not p_root.is_dir():
            raise FileNotFoundError(f"Parts directory not found: {p_root}")

        registry = CatalogRegistry()

        for json_file in sorted(p_root.rglob("*.json")):
            raw = json_file.read_text(encoding="utf-8")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise SchemaError(
                    f"Malformed JSON in '{json_file}' at line {exc.lineno}, column {exc.colno}: {exc.msg}"
                ) from exc

            if isinstance(data, dict) and data.get("entity_type") == "track_set":
                try:
                    tset = TrackSet.from_dict(data)
                except (ValueError, KeyError, TypeError) as exc:
                    raise SchemaError(f"TrackSet schema violation in '{json_file}': {exc}") from exc
                qid = _qualified_id_from_path(p_root, json_file, tset.brand.lower(), tset.set_number)
                registry.register_set(qid, tset)
            else:
                try:
                    part = TrackPart.from_dict(data)
                except (ValueError, KeyError, TypeError) as exc:
                    raise SchemaError(f"Schema violation in '{json_file}': {exc}") from exc
                if validate:
                    self.part_validator.validate_all(part, raise_on_error=True)
                qid = _qualified_id_from_path(p_root, json_file, part.brand.lower(), part.part_number)
                registry.register_part(qid, part)

        if sets_dir is not None:
            s_root = Path(sets_dir)
            if s_root.is_dir():
                for json_file in sorted(s_root.rglob("*.json")):
                    raw = json_file.read_text(encoding="utf-8")
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise SchemaError(
                            f"Malformed JSON in '{json_file}' at line {exc.lineno}, column {exc.colno}: {exc.msg}"
                        ) from exc
                    try:
                        tset = TrackSet.from_dict(data)
                    except (ValueError, KeyError, TypeError) as exc:
                        raise SchemaError(f"TrackSet schema violation in '{json_file}': {exc}") from exc
                    qid = _qualified_id_from_path(s_root, json_file, tset.brand.lower(), tset.set_number)
                    registry.register_set(qid, tset)

        if validate:
            all_parts = registry.all_parts()
            for tset in registry.all_sets():
                self.set_validator.validate_set(tset, all_parts, raise_on_error=True)

        return registry

    def load_parts(self, parts_dir: Path) -> Dict[str, TrackPart]:
        reg = self.load_registry(parts_dir=parts_dir, sets_dir=None, validate=True)
        return reg.as_part_lookup_dict()

    def load_sets(self, sets_dir: Path) -> Dict[str, TrackSet]:
        s_root = Path(sets_dir)
        if not s_root.is_dir():
            raise FileNotFoundError(f"Sets directory not found: {s_root}")
        reg = CatalogRegistry()
        for json_file in sorted(s_root.rglob("*.json")):
            data = json.loads(json_file.read_text(encoding="utf-8"))
            tset = TrackSet.from_dict(data)
            qid = _qualified_id_from_path(s_root, json_file, tset.brand.lower(), tset.set_number)
            reg.register_set(qid, tset)
        return reg.as_set_lookup_dict()


def load_catalog(data_dir: str | Path, validate: bool = True) -> CatalogRegistry:
    """Convenience helper loading data/parts and data/sets (or a flat directory) into a CatalogRegistry."""
    root = Path(data_dir)
    parts_sub = root / "parts"
    sets_sub = root / "sets"
    loader = RecursiveCatalogLoader()
    if parts_sub.is_dir():
        return loader.load_registry(parts_sub, sets_sub if sets_sub.is_dir() else None, validate=validate)
    return loader.load_registry(root, None, validate=validate)
