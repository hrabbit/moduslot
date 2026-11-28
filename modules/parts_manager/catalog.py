"""Layered two-tier catalog path resolution, auto-initialization, and JSON scanner.

Manages the bundled catalog (``modules/parts_manager/catalog/``) and the user
catalog overlay (``~/.slotforge/catalog/``) across all five Universal Slot Car
Track Part Specification v2.5 tiers: ``brands``, ``systems``, ``parts``,
``assemblies``, and ``sets``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from slotforge.core import paths

USER_CATALOG_TIERS: tuple[str, ...] = (
    "brands",
    "systems",
    "parts",
    "assemblies",
    "sets",
)


@dataclass(frozen=True)
class CatalogEntry:
    """Single parsed JSON document discovered inside a catalog tier directory."""

    tier: str
    path: Path
    payload: dict[str, Any]
    origin: str


@dataclass
class CatalogScanBundle:
    """Grouped Specification v2.5 catalog documents discovered under one root."""

    brands: list[CatalogEntry] = field(default_factory=list)
    systems: list[CatalogEntry] = field(default_factory=list)
    parts: list[CatalogEntry] = field(default_factory=list)
    assemblies: list[CatalogEntry] = field(default_factory=list)
    sets: list[CatalogEntry] = field(default_factory=list)
    errors: list[tuple[Path, str]] = field(default_factory=list)


def get_bundled_catalog_root() -> Path:
    """Return the bundled Parts Manager catalog directory."""
    return paths.get_bundled_modules_dir() / "parts_manager" / "catalog"


def get_user_catalog_root() -> Path:
    """Return the user catalog overlay root directory (``~/.slotforge/catalog/``)."""
    return paths.get_catalog_dir()


def ensure_user_catalog_directories(catalog_root: Path | None = None) -> Path:
    """Ensure ``~/.slotforge/catalog/{brands,systems,parts,assemblies,sets}`` exist."""
    root = catalog_root if catalog_root is not None else get_user_catalog_root()
    root.mkdir(parents=True, exist_ok=True)
    for tier in USER_CATALOG_TIERS:
        (root / tier).mkdir(parents=True, exist_ok=True)
    return root


def scan_catalog_root(root_dir: Path, *, origin: str) -> CatalogScanBundle:
    """Scan a tiered catalog root directory and return parsed JSON documents."""
    bundle = CatalogScanBundle()
    if not root_dir.is_dir():
        return bundle

    tier_buckets: tuple[tuple[str, list[CatalogEntry]], ...] = (
        ("brands", bundle.brands),
        ("systems", bundle.systems),
        ("parts", bundle.parts),
        ("assemblies", bundle.assemblies),
        ("sets", bundle.sets),
    )

    for tier_name, bucket in tier_buckets:
        tier_dir = root_dir / tier_name
        if not tier_dir.is_dir():
            continue
        for json_path in sorted(tier_dir.rglob("*.json")):
            if not json_path.is_file():
                continue
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                bundle.errors.append((json_path, str(exc)))
                continue
            if not isinstance(raw, dict):
                bundle.errors.append((json_path, "Expected top-level JSON object."))
                continue
            bucket.append(
                CatalogEntry(
                    tier=tier_name,
                    path=json_path,
                    payload=raw,
                    origin=origin,
                )
            )
    return bundle


__all__ = [
    "USER_CATALOG_TIERS",
    "CatalogEntry",
    "CatalogScanBundle",
    "ensure_user_catalog_directories",
    "get_bundled_catalog_root",
    "get_user_catalog_root",
    "scan_catalog_root",
]
