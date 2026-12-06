"""Headless CLI utilities and scaffolding commands for ModuSlot."""

from __future__ import annotations

from moduslot.cli.scaffold import (
    ScaffoldResult,
    derive_class_prefix,
    derive_display_name,
    scaffold_module,
    validate_module_id,
)

__all__ = [
    "ScaffoldResult",
    "derive_class_prefix",
    "derive_display_name",
    "scaffold_module",
    "validate_module_id",
]
