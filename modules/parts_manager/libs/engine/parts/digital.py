"""Backwards-compatible re-exports for Carrera Digital switching components."""

from slotcar_engine.parts.carrera_digital import (
    create_carrera_30341,
    create_carrera_30356_in,
    create_carrera_30356_out,
)

# Backwards-compatible alias
create_carrera_30356 = create_carrera_30356_in

__all__ = [
    "create_carrera_30341",
    "create_carrera_30356",
    "create_carrera_30356_in",
    "create_carrera_30356_out",
]
