"""Generic catalog loading, serialization, and registry utilities."""

from slotcar_engine.parts.catalog import (
    export_catalog_to_directory,
    export_parts_to_directory,
    load_catalog_from_directory,
    load_part_from_file,
    load_parts_from_directory,
    part_sort_key,
    set_sort_key,
    sort_parts_deterministic,
    sort_sets_deterministic,
)
from slotcar_engine.parts.loader import (
    ICatalogLoader,
    RecursiveCatalogLoader,
    load_catalog,
)
from slotcar_engine.parts.registry import CatalogRegistry

__all__ = [
    "CatalogRegistry",
    "ICatalogLoader",
    "RecursiveCatalogLoader",
    "export_catalog_to_directory",
    "export_parts_to_directory",
    "load_catalog",
    "load_catalog_from_directory",
    "load_part_from_file",
    "load_parts_from_directory",
    "part_sort_key",
    "set_sort_key",
    "sort_parts_deterministic",
    "sort_sets_deterministic",
]
