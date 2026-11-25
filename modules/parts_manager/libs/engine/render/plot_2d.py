"""Headless Matplotlib 2D technical blueprint renderer (Layer 1-4 top-down CAD schematic)."""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path
from typing import List, Tuple

import matplotlib

if os.environ.get("SLOTCAR_INTERACTIVE_DEBUG") != "1" and matplotlib.get_backend().lower() == "agg":
    pass
elif os.environ.get("SLOTCAR_INTERACTIVE_DEBUG") != "1":
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPolygon
import numpy as np

from slotcar_engine.core.primitives import Point2D
from slotcar_engine.core.schema import TrackPart

# Blueprint visual theme constants (per ANTIGRAVITY_RULES.md)
BG_NAVY = "#0B132B"
GRID_CYAN = "#1B2A4A"
ROADBED_FILL = "#1E222A"
ROADBED_STROKE = "#00B4D8"
SLOT_PRIMARY = "#FFFFFF"
SLOT_SECONDARY = "#90E0EF"
RAIL_SILVER = "#D8E2DC"
PORT_AMBER = "#F77F00"
SENSOR_GREEN = "#2EC4B6"
SWITCH_RED = "#E63946"
TEXT_LIGHT = "#E0FBFC"
TEXT_MUTED = "#98C1D9"


def _polygon_x_span_at_y(poly: List[Point2D], target_y: float) -> Tuple[float, float]:
    """Compute the [x_min, x_max] intersection of a closed polygon with horizontal line y = target_y."""
    xs_hit: List[float] = []
    n = len(poly)
    for i in range(n):
        p0 = poly[i]
        p1 = poly[(i + 1) % n]
        if abs(p1.y - p0.y) < 1e-9:
            if abs(p0.y - target_y) < 1e-6:
                xs_hit.extend([p0.x, p1.x])
            continue
        if (p0.y <= target_y <= p1.y) or (p1.y <= target_y <= p0.y):
            t = (target_y - p0.y) / (p1.y - p0.y)
            xs_hit.append(p0.x + t * (p1.x - p0.x))
    if not xs_hit:
        all_x = [p.x for p in poly]
        return min(all_x), max(all_x)
    return min(xs_hit), max(xs_hit)


def _sample_slot_and_rails(
    part_slot,
    num_samples: int = 96,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sample slot centerline and left/right conductor rail coordinates."""
    ts = np.linspace(0.0, 1.0, num_samples)
    half_inset = 0.5 * part_slot.profile.rail_inset_mm

    cx = np.empty(num_samples)
    cy = np.empty(num_samples)
    lx = np.empty(num_samples)
    ly = np.empty(num_samples)
    rx = np.empty(num_samples)
    ry = np.empty(num_samples)

    for idx, t in enumerate(ts):
        pt = part_slot.geometry.point_at(float(t))
        nrm = part_slot.geometry.normal_at(float(t))
        cx[idx], cy[idx] = pt.x, pt.y
        lx[idx] = pt.x + nrm.dx * half_inset
        ly[idx] = pt.y + nrm.dy * half_inset
        rx[idx] = pt.x - nrm.dx * half_inset
        ry[idx] = pt.y - nrm.dy * half_inset

    return cx, cy, lx, ly, rx, ry


def _build_2d_figure(part: TrackPart, style: str = "blueprint", figsize: Tuple[float, float] | None = None):
    """Create the Matplotlib Figure for a 2D technical blueprint schematic."""
    xs = [p.x for p in part.surface.boundary_polygon]
    ys = [p.y for p in part.surface.boundary_polygon]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 30.0)
    span_y = max(max_y - min_y, 30.0)

    if figsize is None:
        fig_w = max(5.0, min(8.5, (span_x / span_y) * 10.0))
        fig_h = max(5.2, min(9.0, fig_w * (span_y / span_x) * 1.05))
        figsize = (fig_w, fig_h)

    fig, ax = plt.subplots(figsize=figsize, facecolor=BG_NAVY)
    ax.set_facecolor(BG_NAVY)

    # Subtle engineering grid
    ax.grid(True, which="major", color=GRID_CYAN, linestyle="-", linewidth=0.7, alpha=0.45)
    ax.set_axisbelow(True)

    # Layer 1: Roadbed surface polygon
    poly_coords = [(p.x, p.y) for p in part.surface.boundary_polygon]
    roadbed = MplPolygon(
        poly_coords,
        closed=True,
        facecolor=ROADBED_FILL,
        edgecolor=ROADBED_STROKE,
        linewidth=2.0,
        zorder=2,
        label="Roadbed Surface (L1)",
    )
    ax.add_patch(roadbed)

    # Optional Layer 1 visual feature: hazard chevron striping on squeeze chicanes
    texture = part.surface.finish.texture
    if texture in ("asphalt_hazard_chevron_right", "asphalt_hazard_chevron_left"):
        xs_p = [p.x for p in part.surface.boundary_polygon]
        ys_p = [p.y for p in part.surface.boundary_polygon]
        y_min, y_max = min(ys_p), max(ys_p)
        strip_w = 12.0
        x0 = (max(xs_p) - strip_w - 2.0) if texture.endswith("right") else (min(xs_p) + 2.0)
        x1 = x0 + strip_w
        n_stripes = 7
        dy = (y_max - y_min) / n_stripes
        for i in range(n_stripes):
            sy0 = y_min + i * dy + 2.0
            sy1 = min(y_max - 2.0, sy0 + dy * 0.48)
            chevron = MplPolygon(
                [(x0, sy0), (x1, sy0 + 4.0), (x1, sy1 + 4.0), (x0, sy1)],
                closed=True,
                facecolor=PORT_AMBER,
                edgecolor="none",
                alpha=0.55,
                zorder=2.5,
            )
            ax.add_patch(chevron)

    # Layer 3: Conductor rails and dashed slot centerlines
    divert_slot_ids = set()
    for sw in part.interaction.switches:
        for br in sw.branches:
            if br.active_slot_id != sw.default_slot_id:
                divert_slot_ids.add(br.active_slot_id)

    rail_labeled = False
    slot_labeled = False
    for slot in part.slots:
        cx, cy, lx, ly, rx, ry = _sample_slot_and_rails(slot)
        ax.plot(
            lx,
            ly,
            color=RAIL_SILVER,
            linewidth=0.8,
            zorder=3,
            label="Conductor Rails (L3)" if not rail_labeled else None,
        )
        ax.plot(rx, ry, color=RAIL_SILVER, linewidth=0.8, zorder=3)
        rail_labeled = True

        slot_color = SLOT_SECONDARY if slot.slot_id in divert_slot_ids else SLOT_PRIMARY
        ax.plot(
            cx,
            cy,
            color=slot_color,
            linestyle="--",
            linewidth=1.8,
            zorder=4,
            label="Guide Slots (L3)" if not slot_labeled else None,
        )
        slot_labeled = True

    # Compute drawing scale for proportional arrows and labels
    arrow_len = max(min(span_x, span_y) * 0.14, 14.0)
    badge_bbox = dict(
        boxstyle="round,pad=0.25",
        facecolor="#0B132B",
        edgecolor="#48CAE4",
        alpha=0.85,
        lw=0.8,
    )

    # Layer 2: Connection Ports, mating edge lines, normals, and terminals
    port_labeled = False
    for port in part.ports:
        nrm = port.normal.normalized()
        tangent = nrm.perpendicular_ccw()
        half_w = port.width_mm / 2.0
        p_left = Point2D(
            port.position.x - tangent.dx * half_w,
            port.position.y - tangent.dy * half_w,
        )
        p_right = Point2D(
            port.position.x + tangent.dx * half_w,
            port.position.y + tangent.dy * half_w,
        )
        ax.plot(
            [p_left.x, p_right.x],
            [p_left.y, p_right.y],
            color=PORT_AMBER,
            linewidth=2.4,
            zorder=5,
            label="Ports & Normals (L2)" if not port_labeled else None,
        )
        port_labeled = True

        # Outward normal arrow
        ax.annotate(
            "",
            xy=(port.position.x + nrm.dx * arrow_len, port.position.y + nrm.dy * arrow_len),
            xytext=(port.position.x, port.position.y),
            arrowprops=dict(arrowstyle="-|>", color=PORT_AMBER, lw=1.8, mutation_scale=13),
            zorder=6,
        )
        label_x = port.position.x + nrm.dx * (arrow_len * 1.45)
        label_y = port.position.y + nrm.dy * (arrow_len * 1.45)
        # Prevent adjacent parallel exit/entry port badges from colliding
        mid_x_geom = 0.5 * (min_x + max_x)
        ha_align = "center"
        if abs(nrm.dy) > 0.5 and abs(port.position.x - mid_x_geom) > 10.0:
            ha_align = "right" if port.position.x < mid_x_geom else "left"
            label_x += -4.0 if ha_align == "right" else 4.0
        ax.text(
            label_x,
            label_y,
            port.port_id,
            color="#E0E1DD",
            fontsize=8.5,
            fontweight="bold",
            ha=ha_align,
            va="center",
            bbox=badge_bbox,
            zorder=7,
        )

        # Terminal anchor dots
        for term in port.terminals:
            ax.scatter(
                [term.position.x],
                [term.position.y],
                color=PORT_AMBER,
                edgecolor=BG_NAVY,
                s=24,
                zorder=6,
            )

    # Optional Layer 1/Assembly seam lines and N-piece sub-component callout badges
    if part.assembly_info and part.assembly_info.is_assembly:
        seam_labeled = False
        sorted_joints = sorted(part.assembly_info.joint_offsets_y)
        for jy in sorted_joints:
            x_lo, x_hi = _polygon_x_span_at_y(part.surface.boundary_polygon, jy)
            ax.plot(
                [x_lo, x_hi],
                [jy, jy],
                color="#48CAE4",
                linestyle="--",
                linewidth=1.4,
                alpha=0.75,
                zorder=4.5,
                label="Assembly Seam" if not seam_labeled else None,
            )
            seam_labeled = True

        # Place subtle callout badges for every sub-component along its Y interval
        comps = part.assembly_info.sub_components
        bounds_y = [min_y, *sorted_joints, max_y]
        for idx, comp in enumerate(comps):
            y_mid = (
                0.5 * (bounds_y[idx] + bounds_y[idx + 1])
                if idx + 1 < len(bounds_y)
                else min_y + (idx + 0.5) * span_y / max(len(comps), 1)
            )
            x_left_at_mid, _ = _polygon_x_span_at_y(part.surface.boundary_polygon, y_mid)
            short_label = comp.name
            if comp.role == "entry_straight":
                short_label = "Straight Entry"
            elif comp.role == "exit_curve":
                short_label = "Curve 1/60° Exit"
            ax.text(
                x_left_at_mid - 8.0,
                y_mid,
                f"{comp.part_number}: {short_label}",
                color="#90E0EF",
                fontsize=8,
                fontweight="bold",
                ha="right",
                va="center",
                bbox=dict(boxstyle="round,pad=0.25", facecolor="#0B132B", edgecolor="#48CAE4", alpha=0.84, lw=0.8),
                zorder=9,
            )

    # Layer 4: Sensors & Switches
    sensor_labeled = False
    for sensor in part.interaction.sensors:
        ax.scatter(
            [sensor.position.x],
            [sensor.position.y],
            color=SENSOR_GREEN,
            edgecolor="#FFFFFF",
            marker="o",
            s=75,
            linewidth=1.1,
            zorder=8,
            label="Optical Sensor (L4)" if not sensor_labeled else None,
        )
        sensor_labeled = True
        ax.annotate(
            sensor.sensor_id,
            xy=(sensor.position.x, sensor.position.y),
            xytext=(12, -12),
            textcoords="offset points",
            color="#E0E1DD",
            fontsize=9,
            fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#0B132B", edgecolor=SENSOR_GREEN, alpha=0.88, lw=0.8),
            zorder=9,
        )

    switch_labeled = False
    for sw in part.interaction.switches:
        ax.scatter(
            [sw.pivot_position.x],
            [sw.pivot_position.y],
            color=SWITCH_RED,
            edgecolor="#FFFFFF",
            marker="D",
            s=80,
            linewidth=1.1,
            zorder=8,
            label="Switch Flipper (L4)" if not switch_labeled else None,
        )
        switch_labeled = True
        ax.annotate(
            sw.switch_id,
            xy=(sw.pivot_position.x, sw.pivot_position.y),
            xytext=(12, 10),
            textcoords="offset points",
            color="#E0E1DD",
            fontsize=9,
            fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#0B132B", edgecolor=SWITCH_RED, alpha=0.88, lw=0.8),
            zorder=9,
        )

    # Tight bounding limits directly around actual geometry (no empty horizontal margins)
    pad_x = max(span_x * 0.14, arrow_len * 1.9, 22.0)
    pad_y = max(span_y * 0.06, arrow_len * 1.9, 22.0)
    ax.set_xlim(min_x - pad_x, max_x + pad_x)
    ax.set_ylim(min_y - pad_y, max_y + pad_y)
    ax.set_aspect("equal", adjustable="box")

    ax.set_title(
        f"{part.brand.upper()} {part.part_number} — {part.name}  [{part.scale} | {part.system_type}]",
        color=TEXT_LIGHT,
        fontsize=10.5,
        fontweight="bold",
        pad=10,
    )
    ax.set_xlabel("X (mm)", color=TEXT_MUTED, fontsize=8.5)
    ax.set_ylabel("Y (mm)", color=TEXT_MUTED, fontsize=8.5)
    ax.tick_params(colors=TEXT_MUTED, labelsize=8)
    for spine in ax.spines.values():
        spine.set_color(GRID_CYAN)
        spine.set_linewidth(1.0)

    # Compact semi-transparent legend inside the plot area (avoiding left-side assembly callouts)
    legend_loc = "upper right" if (part.assembly_info and part.assembly_info.is_assembly) else "center left"
    legend = ax.legend(
        loc=legend_loc,
        frameon=True,
        facecolor="#0B132B",
        edgecolor="#1C2541",
        labelcolor=TEXT_LIGHT,
        fontsize=7,
        framealpha=0.72,
    )
    legend.set_zorder(10)

    fig.tight_layout()
    return fig


def render_2d_to_file(
    part: TrackPart,
    output_path: str | Path,
    style: str = "blueprint",
    dpi: int = 150,
) -> str:
    """Render 2D CAD schematic directly to a PNG/SVG file with strict memory cleanup."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig = _build_2d_figure(part, style=style)
    try:
        fig.savefig(str(out), dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
    finally:
        plt.close(fig)
        del fig
    return str(out)


def render_2d_bytes(
    part: TrackPart,
    style: str = "blueprint",
    dpi: int = 140,
    fmt: str = "png",
) -> bytes:
    """Render 2D CAD schematic to raw PNG/SVG bytes with strict memory cleanup."""
    fig = _build_2d_figure(part, style=style)
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
        return buf.getvalue()
    finally:
        buf.close()
        plt.close(fig)
        del fig


def render_2d_base64(
    part: TrackPart,
    style: str = "blueprint",
    dpi: int = 140,
) -> str:
    """Render 2D CAD schematic to a Base64-encoded PNG data string with strict memory cleanup."""
    return base64.b64encode(render_2d_bytes(part, style=style, dpi=dpi, fmt="png")).decode("ascii")
