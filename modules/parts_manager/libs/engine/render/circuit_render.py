"""Procedural 2D & 3D assembled circuit layout renderer (ICircuitRenderer).

Traverses a CircuitLayout's ordered connection sequence, snaps mating ports via
exact rigid 2D SE(2) transforms (tx, ty, theta), and renders complete assembled
top-down 2D CAD schematics and floating 3D isometric track loops.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import base64
from dataclasses import dataclass
import io
import math
import os
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib

if os.environ.get("SLOTCAR_INTERACTIVE_DEBUG") != "1":
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPolygon
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from slotcar_engine.core.primitives import Point2D, Vector2D
from slotcar_engine.core.schema import CircuitLayout, ConnectionPort, TrackPart
from slotcar_engine.render.plot_2d import (
    BG_NAVY,
    GRID_CYAN,
    PORT_AMBER,
    RAIL_SILVER,
    ROADBED_FILL,
    ROADBED_STROKE,
    SENSOR_GREEN,
    SLOT_PRIMARY,
    SLOT_SECONDARY,
    TEXT_LIGHT,
    TEXT_MUTED,
)
from slotcar_engine.render.plot_3d import (
    SURFACE_GROOVE_DARK,
    TOP_SURFACE_FILL,
    TOP_SURFACE_STROKE,
)


class ICircuitRenderer(ABC):
    """Renders an assembled CircuitLayout from its port-to-port connection graph."""

    @abstractmethod
    def render_circuit_2d(
        self,
        layout: CircuitLayout,
        part_registry: Dict[str, TrackPart],
        output_path: str,
    ) -> str:
        """Render top-down 2D CAD schematic of the complete assembled circuit."""
        pass

    @abstractmethod
    def render_circuit_3d(
        self,
        layout: CircuitLayout,
        part_registry: Dict[str, TrackPart],
        output_path: str,
    ) -> str:
        """Render floating 3D isometric view of the complete assembled circuit."""
        pass


@dataclass(frozen=True)
class RigidTransform2D:
    """Rigid 2D SE(2) transformation: rotation by theta (rad) followed by translation (tx, ty)."""

    tx: float
    ty: float
    theta: float

    def apply_point(self, pt: Point2D) -> Point2D:
        c = math.cos(self.theta)
        s = math.sin(self.theta)
        return Point2D(
            self.tx + c * pt.x - s * pt.y,
            self.ty + s * pt.x + c * pt.y,
        )

    def apply_vector(self, vec: Vector2D) -> Vector2D:
        c = math.cos(self.theta)
        s = math.sin(self.theta)
        return Vector2D(
            c * vec.dx - s * vec.dy,
            s * vec.dx + c * vec.dy,
        )

    def apply_xy(self, xs: np.ndarray, ys: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        c = math.cos(self.theta)
        s = math.sin(self.theta)
        wx = self.tx + c * xs - s * ys
        wy = self.ty + s * xs + c * ys
        return wx, wy


@dataclass
class PlacedComponent:
    """A single TrackPart placed in world coordinates within an assembled circuit."""

    index: int
    part: TrackPart
    instance_id: str
    entry_port: ConnectionPort
    exit_port: ConnectionPort
    transform: RigidTransform2D


def _get_port(part: TrackPart, port_id: str) -> ConnectionPort:
    for port in part.ports:
        if port.port_id == port_id:
            return port
    raise KeyError(f"Part '{part.part_number}' does not define port '{port_id}'.")


def assemble_circuit_placements(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
) -> List[PlacedComponent]:
    """Traverse layout.connections sequentially and compute rigid 2D transforms for each part."""
    placements: List[PlacedComponent] = []
    if not layout.connections:
        return placements

    prev_exit_pos: Point2D | None = None
    prev_exit_nrm: Vector2D | None = None

    for idx, conn in enumerate(layout.connections):
        if conn.part_number not in part_registry:
            raise KeyError(
                f"CircuitLayout '{layout.name}' step {idx} references unknown part '{conn.part_number}'."
            )
        part = part_registry[conn.part_number]
        entry_port = _get_port(part, conn.entry_port_id)
        exit_port = _get_port(part, conn.exit_port_id)

        en = entry_port.normal.normalized()
        local_entry_angle = math.atan2(en.dy, en.dx)

        if idx == 0:
            # Orient first part so travel (-entry_normal) proceeds along +X from origin
            target_entry_angle = math.pi
            theta = target_entry_angle - local_entry_angle
            c, s = math.cos(theta), math.sin(theta)
            tx = -(c * entry_port.position.x - s * entry_port.position.y)
            ty = -(s * entry_port.position.x + c * entry_port.position.y)
        else:
            assert prev_exit_pos is not None and prev_exit_nrm is not None
            # Mating constraint: world(entry_normal) == -prev_exit_normal
            target_entry_angle = math.atan2(-prev_exit_nrm.dy, -prev_exit_nrm.dx)
            theta = target_entry_angle - local_entry_angle
            c, s = math.cos(theta), math.sin(theta)
            tx = prev_exit_pos.x - (c * entry_port.position.x - s * entry_port.position.y)
            ty = prev_exit_pos.y - (s * entry_port.position.x + c * entry_port.position.y)

        xform = RigidTransform2D(tx=tx, ty=ty, theta=theta)
        placements.append(
            PlacedComponent(
                index=idx,
                part=part,
                instance_id=conn.instance_id or f"P{idx + 1:02d}",
                entry_port=entry_port,
                exit_port=exit_port,
                transform=xform,
            )
        )
        prev_exit_pos = xform.apply_point(exit_port.position)
        prev_exit_nrm = xform.apply_vector(exit_port.normal.normalized()).normalized()

    return placements


def _sample_slot_world(
    placed: PlacedComponent,
    slot,
    num_samples: int = 36,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sample a slot centerline and flanking conductor rails transformed into world space."""
    ts = np.linspace(0.0, 1.0, num_samples)
    half_inset = 0.5 * slot.profile.rail_inset_mm
    cx = np.empty(num_samples)
    cy = np.empty(num_samples)
    lx = np.empty(num_samples)
    ly = np.empty(num_samples)
    rx = np.empty(num_samples)
    ry = np.empty(num_samples)

    for i, t in enumerate(ts):
        pt = slot.geometry.point_at(float(t))
        nrm = slot.geometry.normal_at(float(t))
        cx[i], cy[i] = pt.x, pt.y
        lx[i], ly[i] = pt.x + nrm.dx * half_inset, pt.y + nrm.dy * half_inset
        rx[i], ry[i] = pt.x - nrm.dx * half_inset, pt.y - nrm.dy * half_inset

    wcx, wcy = placed.transform.apply_xy(cx, cy)
    wlx, wly = placed.transform.apply_xy(lx, ly)
    wrx, wry = placed.transform.apply_xy(rx, ry)
    return wcx, wcy, wlx, wly, wrx, wry


def _build_circuit_2d_figure(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    figsize: Tuple[float, float] = (10.5, 5.8),
):
    """Build Matplotlib 2D top-down CAD schematic for an assembled CircuitLayout."""
    placements = assemble_circuit_placements(layout, part_registry)

    fig, ax = plt.subplots(figsize=figsize, facecolor=BG_NAVY)
    ax.set_facecolor(BG_NAVY)
    ax.grid(True, which="major", color=GRID_CYAN, linestyle="-", linewidth=0.6, alpha=0.4)
    ax.set_axisbelow(True)

    all_x: List[float] = []
    all_y: List[float] = []

    roadbed_labeled = False
    rail_labeled = False
    slot_labeled = False

    for placed in placements:
        world_poly = [placed.transform.apply_point(p) for p in placed.part.surface.boundary_polygon]
        coords = [(p.x, p.y) for p in world_poly]
        all_x.extend(p.x for p in world_poly)
        all_y.extend(p.y for p in world_poly)

        is_start = placed.index == 0
        face_col = "#24304A" if is_start else ROADBED_FILL
        edge_col = PORT_AMBER if is_start else ROADBED_STROKE

        patch = MplPolygon(
            coords,
            closed=True,
            facecolor=face_col,
            edgecolor=edge_col,
            linewidth=1.8 if is_start else 1.2,
            zorder=3 if is_start else 2,
            label="Roadbed Surface" if (not is_start and not roadbed_labeled) else None,
        )
        ax.add_patch(patch)
        if not is_start:
            roadbed_labeled = True

        divert_ids = {
            br.active_slot_id
            for sw in placed.part.interaction.switches
            for br in sw.branches
            if br.active_slot_id != sw.default_slot_id
        }

        for slot in placed.part.slots:
            wcx, wcy, wlx, wly, wrx, wry = _sample_slot_world(placed, slot, num_samples=32)
            ax.plot(
                wlx,
                wly,
                color=RAIL_SILVER,
                linewidth=0.55,
                alpha=0.85,
                zorder=4,
                label="Conductor Rails" if not rail_labeled else None,
            )
            ax.plot(wrx, wry, color=RAIL_SILVER, linewidth=0.55, alpha=0.85, zorder=4)
            rail_labeled = True

            s_col = SLOT_SECONDARY if slot.slot_id in divert_ids else SLOT_PRIMARY
            ax.plot(
                wcx,
                wcy,
                color=s_col,
                linestyle="--" if slot.slot_id in divert_ids else "-",
                linewidth=1.15,
                zorder=5,
                label="Guide Slots" if not slot_labeled else None,
            )
            slot_labeled = True

    # Annotate starting powerbase icon, direction arrow, and lane labels
    if placements:
        start = placements[0]
        p_in = start.transform.apply_point(start.entry_port.position)
        p_out = start.transform.apply_point(start.exit_port.position)
        mid_x = 0.5 * (p_in.x + p_out.x)
        mid_y = 0.5 * (p_in.y + p_out.y)

        ax.scatter(
            [mid_x],
            [mid_y],
            color=PORT_AMBER,
            edgecolor="#FFFFFF",
            marker="s",
            s=95,
            linewidth=1.2,
            zorder=8,
            label=f"Powerbase ({start.part.part_number})",
        )
        ax.annotate(
            f"START / POWERBASE\n{start.part.part_number}",
            xy=(mid_x, mid_y),
            xytext=(0, -34),
            textcoords="offset points",
            color="#FFFFFF",
            fontsize=8,
            fontweight="bold",
            ha="center",
            va="top",
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="#0B132B",
                edgecolor=PORT_AMBER,
                alpha=0.92,
                lw=1.1,
            ),
            arrowprops=dict(arrowstyle="-|>", color=PORT_AMBER, lw=1.2),
            zorder=9,
        )

        # Lane labels at start entry terminals
        for term in start.entry_port.terminals:
            wt = start.transform.apply_point(term.position)
            ax.text(
                wt.x - 18.0,
                wt.y,
                f"L{term.lane_index}",
                color=SENSOR_GREEN,
                fontsize=7.5,
                fontweight="bold",
                ha="right",
                va="center",
                bbox=dict(boxstyle="round,pad=0.18", facecolor="#0B132B", edgecolor=SENSOR_GREEN, alpha=0.85, lw=0.7),
                zorder=9,
            )

    if all_x and all_y:
        min_x, max_x = min(all_x), max(all_x)
        min_y, max_y = min(all_y), max(all_y)
        span_x = max(max_x - min_x, 200.0)
        span_y = max(max_y - min_y, 200.0)
        pad_x = span_x * 0.08
        pad_y = span_y * 0.12
        ax.set_xlim(min_x - pad_x, max_x + pad_x)
        ax.set_ylim(min_y - pad_y, max_y + pad_y)
    ax.set_aspect("equal", adjustable="box")

    ax.set_title(
        f"2D CIRCUIT SCHEMATIC — {layout.name} ({len(placements)} pcs | {layout.running_length_mm / 1000.0:.2f} m)",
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

    legend = ax.legend(
        loc="upper right",
        frameon=True,
        facecolor="#0B132B",
        edgecolor="#1C2541",
        labelcolor=TEXT_LIGHT,
        fontsize=7.5,
        framealpha=0.78,
    )
    legend.set_zorder(10)
    fig.tight_layout()
    return fig


def _build_circuit_3d_figure(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    figsize: Tuple[float, float] = (10.0, 6.2),
):
    """Build floating 3D isometric Matplotlib figure for an assembled CircuitLayout."""
    placements = assemble_circuit_placements(layout, part_registry)

    fig = plt.figure(figsize=figsize, facecolor=BG_NAVY)
    ax = fig.add_subplot(111, projection="3d", facecolor=BG_NAVY)
    ax.computed_zorder = False
    ax.view_init(elev=32, azim=-60)
    ax.set_axis_off()

    all_x: List[float] = []
    all_y: List[float] = []
    max_z = 8.0

    top_faces: List[List[Tuple[float, float, float]]] = []
    side_faces: List[List[Tuple[float, float, float]]] = []

    for placed in placements:
        z_top = placed.part.surface.thickness_mm
        max_z = max(max_z, z_top)
        world_poly = [placed.transform.apply_point(p) for p in placed.part.surface.boundary_polygon]
        all_x.extend(p.x for p in world_poly)
        all_y.extend(p.y for p in world_poly)

        top_faces.append([(p.x, p.y, z_top) for p in world_poly])
        n = len(world_poly)
        for i in range(n):
            p0 = world_poly[i]
            p1 = world_poly[(i + 1) % n]
            side_faces.append(
                [
                    (p0.x, p0.y, 0.0),
                    (p1.x, p1.y, 0.0),
                    (p1.x, p1.y, z_top),
                    (p0.x, p0.y, z_top),
                ]
            )

    if side_faces:
        ax.add_collection3d(
            Poly3DCollection(
                side_faces,
                facecolors="#141F3A",
                edgecolors="#263B63",
                linewidths=0.35,
                alpha=0.88,
                zorder=2,
            )
        )
    if top_faces:
        ax.add_collection3d(
            Poly3DCollection(
                top_faces,
                facecolors=TOP_SURFACE_FILL,
                edgecolors=TOP_SURFACE_STROKE,
                linewidths=0.75,
                alpha=0.86,
                zorder=3,
            )
        )

    # Render surface slot grooves and rails on top of the circuit slab
    for placed in placements:
        z_top = placed.part.surface.thickness_mm
        for slot in placed.part.slots:
            wcx, wcy, wlx, wly, wrx, wry = _sample_slot_world(placed, slot, num_samples=20)
            z_rail = np.full(len(wcx), z_top + 0.15)
            z_slot = np.full(len(wcx), z_top + 0.10)
            ax.plot(wlx, wly, z_rail, color=RAIL_SILVER, linewidth=0.65, zorder=10)
            ax.plot(wrx, wry, z_rail, color=RAIL_SILVER, linewidth=0.65, zorder=10)
            ax.plot(wcx, wcy, z_slot, color=SURFACE_GROOVE_DARK, linewidth=1.6, zorder=11)

    if placements:
        start = placements[0]
        p_in = start.transform.apply_point(start.entry_port.position)
        p_out = start.transform.apply_point(start.exit_port.position)
        ax.scatter(
            [0.5 * (p_in.x + p_out.x)],
            [0.5 * (p_in.y + p_out.y)],
            [start.part.surface.thickness_mm + 1.5],
            color=PORT_AMBER,
            edgecolor="#FFFFFF",
            marker="s",
            s=85,
            depthshade=False,
            zorder=15,
        )

    if all_x and all_y:
        min_x, max_x = min(all_x), max(all_x)
        min_y, max_y = min(all_y), max(all_y)
        span_x = max(max_x - min_x, 200.0)
        span_y = max(max_y - min_y, 200.0)
        z_visual = max(max(span_x, span_y) * 0.035, 14.0)
        ax.set_xlim(min_x - 40.0, max_x + 40.0)
        ax.set_ylim(min_y - 40.0, max_y + 40.0)
        ax.set_zlim(-2.0, max_z + 18.0)
        ax.set_box_aspect((span_x, span_y, z_visual), zoom=1.18)

    ax.set_title(
        f"3D ISOMETRIC CIRCUIT — {layout.name} ({layout.footprint_length_mm:.0f} × {layout.footprint_width_mm:.0f} mm)",
        color=TEXT_LIGHT,
        fontsize=10.0,
        fontweight="bold",
        pad=6,
    )
    fig.subplots_adjust(left=0.0, right=1.0, bottom=0.0, top=0.92)
    return fig


def render_circuit_2d_to_file(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    output_path: str | Path,
    dpi: int = 150,
) -> str:
    """Render 2D assembled circuit schematic to a PNG file with strict memory cleanup."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig = _build_circuit_2d_figure(layout, part_registry)
    try:
        fig.savefig(str(out), dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
    finally:
        plt.close(fig)
        del fig
    return str(out)


def render_circuit_3d_to_file(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    output_path: str | Path,
    dpi: int = 150,
) -> str:
    """Render 3D floating assembled circuit to a PNG file with strict memory cleanup."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig = _build_circuit_3d_figure(layout, part_registry)
    try:
        fig.savefig(str(out), dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
    finally:
        plt.close(fig)
        del fig
    return str(out)


def render_circuit_2d_bytes(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    dpi: int = 140,
    fmt: str = "png",
) -> bytes:
    """Render 2D assembled circuit schematic to raw PNG/SVG bytes with strict memory cleanup."""
    fig = _build_circuit_2d_figure(layout, part_registry)
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
        return buf.getvalue()
    finally:
        buf.close()
        plt.close(fig)
        del fig


def render_circuit_3d_bytes(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    dpi: int = 140,
    fmt: str = "png",
) -> bytes:
    """Render 3D assembled circuit to raw PNG bytes with strict memory cleanup."""
    fig = _build_circuit_3d_figure(layout, part_registry)
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", facecolor=fig.get_facecolor())
        return buf.getvalue()
    finally:
        buf.close()
        plt.close(fig)
        del fig


def render_circuit_2d_base64(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    dpi: int = 140,
) -> str:
    """Render 2D assembled circuit schematic to Base64 PNG with strict memory cleanup."""
    return base64.b64encode(render_circuit_2d_bytes(layout, part_registry, dpi=dpi, fmt="png")).decode("ascii")


def render_circuit_3d_base64(
    layout: CircuitLayout,
    part_registry: Dict[str, TrackPart],
    dpi: int = 140,
) -> str:
    """Render 3D assembled circuit to Base64 PNG with strict memory cleanup."""
    return base64.b64encode(render_circuit_3d_bytes(layout, part_registry, dpi=dpi, fmt="png")).decode("ascii")


class BlueprintCircuitRenderer(ICircuitRenderer):
    """Default headless Matplotlib implementation of ICircuitRenderer."""

    def __init__(self, dpi: int = 150) -> None:
        self.dpi = dpi

    def render_circuit_2d(
        self,
        layout: CircuitLayout,
        part_registry: Dict[str, TrackPart],
        output_path: str,
    ) -> str:
        return render_circuit_2d_to_file(layout, part_registry, output_path, dpi=self.dpi)

    def render_circuit_3d(
        self,
        layout: CircuitLayout,
        part_registry: Dict[str, TrackPart],
        output_path: str,
    ) -> str:
        return render_circuit_3d_to_file(layout, part_registry, output_path, dpi=self.dpi)
