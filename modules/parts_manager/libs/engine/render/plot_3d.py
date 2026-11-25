"""Headless Matplotlib 3D isometric extrusion renderer and IPartRenderer implementation.

Follows the Visible Slot & Rail Architecture in ANTIGRAVITY_RULES.md:
  - Elevation 32 deg, Azimuth -60 deg
  - Translucent top roadbed face (#1C2541, alpha=0.82, #48CAE4 perimeter)
  - Surface slot groove at Z = Z_top + 0.10 mm (#050811, lw=3.0, zorder=11)
  - Flanking conductor rails at Z = Z_top + 0.15 mm (#D8E2DC, lw=1.8, zorder=10)
  - Recessed channel depth floor at Z = Z_top - d_slot (#00F5D4, dashed, lw=1.4, zorder=12)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import base64
import io
import os
from pathlib import Path
from typing import List, Tuple

import matplotlib

if os.environ.get("SLOTCAR_INTERACTIVE_DEBUG") != "1":
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from slotcar_engine.core.schema import TrackPart
from slotcar_engine.render.plot_2d import (
    BG_NAVY,
    GRID_CYAN,
    PORT_AMBER,
    RAIL_SILVER,
    SENSOR_GREEN,
    SWITCH_RED,
    TEXT_LIGHT,
    TEXT_MUTED,
    _polygon_x_span_at_y,
    render_2d_to_file,
)

TOP_SURFACE_FILL = "#1C2541"
TOP_SURFACE_STROKE = "#48CAE4"
SURFACE_GROOVE_DARK = "#050811"
RECESSED_FLOOR_CYAN = "#00F5D4"


class IPartRenderer(ABC):
    """Renders track parts into various visual targets."""

    @abstractmethod
    def render_2d(self, part: TrackPart, output_path: str, style: str = "blueprint") -> str:
        """Generate 2D technical drawing (PNG/SVG)."""
        pass

    @abstractmethod
    def render_3d(self, part: TrackPart, output_path: str, style: str = "blueprint") -> str:
        """Generate 3D isometric visualization (PNG)."""
        pass


def _build_3d_figure(part: TrackPart, style: str = "blueprint", figsize: Tuple[float, float] = (8.0, 6.4)):
    """Create the Matplotlib 3D isometric extrusion figure with visible slot channels."""
    fig = plt.figure(figsize=figsize, facecolor=BG_NAVY)
    ax = fig.add_subplot(111, projection="3d", facecolor=BG_NAVY)

    # Enforce explicit zorder layering to prevent Matplotlib painter's algorithm occlusion
    ax.computed_zorder = False

    # Standard engineering isometric perspective per ANTIGRAVITY_RULES.md
    ax.view_init(elev=32, azim=-60)

    # Completely remove outer 3D planes, wireframe grid, ticks, and bounding cage
    ax.set_axis_off()

    poly = part.surface.boundary_polygon
    z_bottom = 0.0
    z_top = part.surface.thickness_mm

    # Top and bottom faces of roadbed prism
    top_verts = [(p.x, p.y, z_top) for p in poly]
    bot_verts = [(p.x, p.y, z_bottom) for p in poly]

    # Side walls around perimeter
    side_faces: List[List[Tuple[float, float, float]]] = []
    n = len(poly)
    for i in range(n):
        p0 = poly[i]
        p1 = poly[(i + 1) % n]
        side_faces.append(
            [
                (p0.x, p0.y, z_bottom),
                (p1.x, p1.y, z_bottom),
                (p1.x, p1.y, z_top),
                (p0.x, p0.y, z_top),
            ]
        )

    bottom_collection = Poly3DCollection(
        [bot_verts],
        facecolors="#0E1528",
        edgecolors=GRID_CYAN,
        linewidths=0.6,
        alpha=0.80,
        zorder=1,
    )
    side_collection = Poly3DCollection(
        side_faces,
        facecolors="#141F3A",
        edgecolors=TOP_SURFACE_STROKE,
        linewidths=0.7,
        alpha=0.85,
        zorder=2,
    )
    top_collection = Poly3DCollection(
        [top_verts],
        facecolors=TOP_SURFACE_FILL,
        edgecolors=TOP_SURFACE_STROKE,
        linewidths=1.5,
        alpha=0.82,
        zorder=3,
    )
    ax.add_collection3d(bottom_collection)
    ax.add_collection3d(side_collection)
    ax.add_collection3d(top_collection)

    # Layer 3: Visible Surface Slot Mouth, Flanking Metallic Rails, and Recessed Channel Depth Floor
    num_samples = 72
    ts = np.linspace(0.0, 1.0, num_samples)
    for slot in part.slots:
        z_floor = max(0.5, z_top - slot.profile.slot_depth_mm)
        half_inset = 0.5 * slot.profile.rail_inset_mm

        cx = np.empty(num_samples)
        cy = np.empty(num_samples)
        lx = np.empty(num_samples)
        ly = np.empty(num_samples)
        rx = np.empty(num_samples)
        ry = np.empty(num_samples)

        for idx, t in enumerate(ts):
            pt = slot.geometry.point_at(float(t))
            nrm = slot.geometry.normal_at(float(t))
            cx[idx], cy[idx] = pt.x, pt.y
            lx[idx], ly[idx] = pt.x + nrm.dx * half_inset, pt.y + nrm.dy * half_inset
            rx[idx], ry[idx] = pt.x - nrm.dx * half_inset, pt.y - nrm.dy * half_inset

        # 1. Flanking metallic conductor rails at Z = Z_top + 0.15 mm (zorder=10)
        z_rail = np.full(num_samples, z_top + 0.15)
        ax.plot(lx, ly, z_rail, color=RAIL_SILVER, linewidth=1.8, zorder=10)
        ax.plot(rx, ry, z_rail, color=RAIL_SILVER, linewidth=1.8, zorder=10)

        # 2. Central surface slot mouth groove at Z = Z_top + 0.10 mm (zorder=11)
        z_mouth = np.full(num_samples, z_top + 0.10)
        ax.plot(cx, cy, z_mouth, color=SURFACE_GROOVE_DARK, linewidth=3.0, zorder=11)

        # 3. Recessed channel depth floor at Z = Z_top - d_slot (zorder=12, visible through translucent top)
        z_bottom_line = np.full(num_samples, z_floor)
        ax.plot(
            cx,
            cy,
            z_bottom_line,
            color=RECESSED_FLOOR_CYAN,
            linestyle="--",
            linewidth=1.4,
            zorder=12,
        )

    # Optional Assembly seam line(s) across top roadbed surface
    if part.assembly_info and part.assembly_info.is_assembly:
        for jy in part.assembly_info.joint_offsets_y:
            x_lo, x_hi = _polygon_x_span_at_y(poly, jy)
            ax.plot(
                [x_lo, x_hi],
                [jy, jy],
                [z_top + 0.14, z_top + 0.14],
                color=TOP_SURFACE_STROKE,
                linestyle="--",
                linewidth=1.5,
                alpha=0.85,
                zorder=13,
            )

    # Layer 2: Port normal vectors at Z = z_top + 0.25
    xs = [p.x for p in poly]
    ys = [p.y for p in poly]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 100.0)
    arrow_len = span * 0.09

    for port in part.ports:
        nrm = port.normal.normalized()
        ax.quiver(
            port.position.x,
            port.position.y,
            z_top + 0.25,
            nrm.dx * arrow_len,
            nrm.dy * arrow_len,
            0.0,
            color=PORT_AMBER,
            linewidth=1.8,
            arrow_length_ratio=0.35,
            zorder=14,
        )

    # Layer 4: Sensors & Switch pivots
    for sensor in part.interaction.sensors:
        ax.scatter(
            [sensor.position.x],
            [sensor.position.y],
            [z_top + 0.45],
            color=SENSOR_GREEN,
            s=55,
            depthshade=False,
            zorder=15,
        )
    for sw in part.interaction.switches:
        ax.scatter(
            [sw.pivot_position.x],
            [sw.pivot_position.y],
            [z_top + 0.45],
            color=SWITCH_RED,
            marker="D",
            s=60,
            depthshade=False,
            zorder=15,
        )

    # Tight 3D bounding limits and calibrated flat slab aspect ratio
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 80.0)
    span_y = max(max_y - min_y, 80.0)
    z_visual = max(max(span_x, span_y) * 0.035, 14.0)

    ax.set_xlim(min_x - 10.0, max_x + 10.0)
    ax.set_ylim(min_y - 15.0, max_y + 15.0)
    ax.set_zlim(-2.0, z_top + 10.0)
    ax.set_box_aspect((span_x, span_y, z_visual), zoom=1.22)

    ax.set_title(
        f"3D ISOMETRIC EXTRUSION — {part.brand.upper()} {part.part_number} (H={z_top:.1f} mm)",
        color=TEXT_LIGHT,
        fontsize=10.0,
        fontweight="bold",
        pad=6,
    )

    fig.subplots_adjust(left=0.0, right=1.0, bottom=0.0, top=0.92)
    return fig


def render_3d_to_file(
    part: TrackPart,
    output_path: str | Path,
    style: str = "blueprint",
    dpi: int = 150,
) -> str:
    """Render 3D isometric projection to a PNG file with strict memory cleanup."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig = _build_3d_figure(part, style=style)
    try:
        fig.savefig(str(out), dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
    finally:
        plt.close(fig)
        del fig
    return str(out)


def render_3d_bytes(
    part: TrackPart,
    style: str = "blueprint",
    dpi: int = 140,
    fmt: str = "png",
) -> bytes:
    """Render 3D isometric projection to raw PNG bytes with strict memory cleanup."""
    fig = _build_3d_figure(part, style=style)
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
        return buf.getvalue()
    finally:
        buf.close()
        plt.close(fig)
        del fig


def render_3d_base64(
    part: TrackPart,
    style: str = "blueprint",
    dpi: int = 140,
) -> str:
    """Render 3D isometric projection to a Base64-encoded PNG string with strict memory cleanup."""
    return base64.b64encode(render_3d_bytes(part, style=style, dpi=dpi, fmt="png")).decode("ascii")


class BlueprintPartRenderer(IPartRenderer):
    """Default headless Matplotlib implementation of IPartRenderer."""

    def __init__(self, dpi: int = 150) -> None:
        self.dpi = dpi

    def render_2d(self, part: TrackPart, output_path: str, style: str = "blueprint") -> str:
        return render_2d_to_file(part, output_path=output_path, style=style, dpi=self.dpi)

    def render_3d(self, part: TrackPart, output_path: str, style: str = "blueprint") -> str:
        return render_3d_to_file(part, output_path=output_path, style=style, dpi=self.dpi)
