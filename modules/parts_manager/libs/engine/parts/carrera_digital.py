"""Backwards-compatible re-exports for Carrera Digital 124/132 components."""

from slotcar_engine.parts.carrera import (
    create_carrera_20509,
    create_carrera_20571,
    create_carrera_30341,
    create_carrera_30356_in,
    create_carrera_30356_out,
    get_carrera_parts as get_carrera_digital_parts,
)

__all__ = [
    "create_carrera_20509",
    "create_carrera_20571",
    "create_carrera_30341",
    "create_carrera_30356_in",
    "create_carrera_30356_out",
    "get_carrera_digital_parts",
]
