"""Headless Matplotlib 2D/3D part and circuit renderers (pure image bytes / files, zero HTML)."""

from slotcar_engine.render.circuit_render import (
    BlueprintCircuitRenderer,
    ICircuitRenderer,
    PlacedComponent,
    RigidTransform2D,
    assemble_circuit_placements,
    render_circuit_2d_base64,
    render_circuit_2d_bytes,
    render_circuit_2d_to_file,
    render_circuit_3d_base64,
    render_circuit_3d_bytes,
    render_circuit_3d_to_file,
)
from slotcar_engine.render.plot_2d import (
    render_2d_base64,
    render_2d_bytes,
    render_2d_to_file,
)
from slotcar_engine.render.plot_3d import (
    BlueprintPartRenderer,
    IPartRenderer,
    render_3d_base64,
    render_3d_bytes,
    render_3d_to_file,
)

__all__ = [
    "BlueprintCircuitRenderer",
    "BlueprintPartRenderer",
    "ICircuitRenderer",
    "IPartRenderer",
    "PlacedComponent",
    "RigidTransform2D",
    "assemble_circuit_placements",
    "render_2d_base64",
    "render_2d_bytes",
    "render_2d_to_file",
    "render_3d_base64",
    "render_3d_bytes",
    "render_3d_to_file",
    "render_circuit_2d_base64",
    "render_circuit_2d_bytes",
    "render_circuit_2d_to_file",
    "render_circuit_3d_base64",
    "render_circuit_3d_bytes",
    "render_circuit_3d_to_file",
]
