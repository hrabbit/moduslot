"""Procedural generators for concentric radial curved track components (R1-R4)."""

from __future__ import annotations

import math
from typing import List

from slotcar_engine.core.primitives import Arc, Point2D, Vector2D
from slotcar_engine.core.schema import (
    ConnectionPort,
    InteractionLayer,
    PartSurface,
    SlotProfile,
    SlotTerminal,
    SlotTrack,
    SurfaceFinish,
    TrackPart,
)


def create_radial_curve(
    part_number: str,
    name: str,
    brand: str,
    scale: str,
    inner_lane_radius_mm: float,
    outer_lane_radius_mm: float,
    sweep_angle_deg: float,
    width_mm: float,
    thickness_mm: float = 8.0,
    system_type: str = "Analogue",
    description: str = "",
    boundary_segments: int = 32,
) -> TrackPart:
    """Create a concentric dual-lane radial curve centered at (0, 0), sweeping CCW from 0 deg."""
    center = Point2D(0.0, 0.0)
    centerline_radius = 0.5 * (inner_lane_radius_mm + outer_lane_radius_mm)
    r_inner_edge = centerline_radius - width_mm / 2.0
    r_outer_edge = centerline_radius + width_mm / 2.0

    # Layer 1: Annular sector boundary polygon
    polygon: List[Point2D] = []
    for i in range(boundary_segments + 1):
        theta = math.radians(sweep_angle_deg * i / boundary_segments)
        polygon.append(Point2D(r_outer_edge * math.cos(theta), r_outer_edge * math.sin(theta)))
    for i in range(boundary_segments, -1, -1):
        theta = math.radians(sweep_angle_deg * i / boundary_segments)
        polygon.append(Point2D(r_inner_edge * math.cos(theta), r_inner_edge * math.sin(theta)))

    arc_length_center = centerline_radius * abs(math.radians(sweep_angle_deg))
    surface = PartSurface(
        boundary_polygon=polygon,
        width_mm=width_mm,
        length_mm=round(arc_length_center, 3),
        thickness_mm=thickness_mm,
        sweep_angle_deg=sweep_angle_deg,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#1E222A",
            texture="textured_asphalt",
            grip_coefficient=0.88,
        ),
    )

    # Layer 2: Connection Ports at 0 deg and sweep_angle_deg
    end_rad = math.radians(sweep_angle_deg)
    cos_e = math.cos(end_rad)
    sin_e = math.sin(end_rad)

    port_a = ConnectionPort(
        port_id="PORT_A",
        position=Point2D(centerline_radius, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal(
                terminal_id="PORT_A_L0",
                lane_index=0,
                position=Point2D(inner_lane_radius_mm, 0.0),
                polarity="standard",
            ),
            SlotTerminal(
                terminal_id="PORT_A_L1",
                lane_index=1,
                position=Point2D(outer_lane_radius_mm, 0.0),
                polarity="standard",
            ),
        ],
    )
    port_b = ConnectionPort(
        port_id="PORT_B",
        position=Point2D(centerline_radius * cos_e, centerline_radius * sin_e),
        normal=Vector2D(-sin_e, cos_e).normalized(),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal(
                terminal_id="PORT_B_L0",
                lane_index=0,
                position=Point2D(inner_lane_radius_mm * cos_e, inner_lane_radius_mm * sin_e),
                polarity="standard",
            ),
            SlotTerminal(
                terminal_id="PORT_B_L1",
                lane_index=1,
                position=Point2D(outer_lane_radius_mm * cos_e, outer_lane_radius_mm * sin_e),
                polarity="standard",
            ),
        ],
    )

    # Layer 3: Concentric Arc Slots
    profile = SlotProfile(slot_width_mm=3.2, slot_depth_mm=7.0, rail_inset_mm=6.0, rail_width_mm=1.2)
    slots = [
        SlotTrack(
            slot_id="SLOT_INNER",
            start_terminal_id="PORT_A_L0",
            end_terminal_id="PORT_B_L0",
            geometry=Arc(
                center=center,
                radius=inner_lane_radius_mm,
                start_angle_deg=0.0,
                sweep_angle_deg=sweep_angle_deg,
            ),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_OUTER",
            start_terminal_id="PORT_A_L1",
            end_terminal_id="PORT_B_L1",
            geometry=Arc(
                center=center,
                radius=outer_lane_radius_mm,
                start_angle_deg=0.0,
                sweep_angle_deg=sweep_angle_deg,
            ),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number=part_number,
        name=name,
        brand=brand,
        scale=scale,
        system_type=system_type,
        category="Curve",
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_scalextric_c8206() -> TrackPart:
    """Scalextric Sport C8206 Standard Curve R2 45 deg (inner R=331 mm, outer R=409 mm)."""
    return create_radial_curve(
        part_number="C8206",
        name="Radius 2 Curve 45°",
        brand="Scalextric",
        scale="1:32",
        inner_lane_radius_mm=331.0,
        outer_lane_radius_mm=409.0,
        sweep_angle_deg=45.0,
        width_mm=156.0,
        thickness_mm=8.0,
        system_type="Analogue",
        description="Scalextric Sport 1:32 standard R2 45-degree curve (R_in=331.0, R_out=409.0 mm).",
    )
