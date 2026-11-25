"""Procedural generators for standard dual-lane straight track components."""

from __future__ import annotations

from slotcar_engine.core.primitives import Line, Point2D, Vector2D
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


def create_dual_lane_straight(
    part_number: str,
    name: str,
    brand: str,
    scale: str,
    length_mm: float,
    width_mm: float,
    lane_spacing_mm: float,
    thickness_mm: float = 8.0,
    system_type: str = "Analogue",
    description: str = "",
) -> TrackPart:
    """Create a parametric dual-lane straight track piece centered on X=0, Y in [0, length_mm]."""
    half_w = width_mm / 2.0
    half_lane = lane_spacing_mm / 2.0

    # Layer 1: Surface & Boundary
    surface = PartSurface(
        boundary_polygon=[
            Point2D(-half_w, 0.0),
            Point2D(half_w, 0.0),
            Point2D(half_w, length_mm),
            Point2D(-half_w, length_mm),
        ],
        width_mm=width_mm,
        length_mm=length_mm,
        thickness_mm=thickness_mm,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#1E222A",
            texture="textured_asphalt",
            grip_coefficient=0.88,
        ),
    )

    # Layer 2: Connection Ports
    port_a = ConnectionPort(
        port_id="PORT_A",
        position=Point2D(0.0, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal(
                terminal_id="PORT_A_L0",
                lane_index=0,
                position=Point2D(-half_lane, 0.0),
                polarity="standard",
            ),
            SlotTerminal(
                terminal_id="PORT_A_L1",
                lane_index=1,
                position=Point2D(half_lane, 0.0),
                polarity="standard",
            ),
        ],
    )
    port_b = ConnectionPort(
        port_id="PORT_B",
        position=Point2D(0.0, length_mm),
        normal=Vector2D(0.0, 1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal(
                terminal_id="PORT_B_L0",
                lane_index=0,
                position=Point2D(-half_lane, length_mm),
                polarity="standard",
            ),
            SlotTerminal(
                terminal_id="PORT_B_L1",
                lane_index=1,
                position=Point2D(half_lane, length_mm),
                polarity="standard",
            ),
        ],
    )

    # Layer 3: Procedural Slots
    profile = SlotProfile(slot_width_mm=3.2, slot_depth_mm=7.0, rail_inset_mm=6.0, rail_width_mm=1.2)
    slots = [
        SlotTrack(
            slot_id="SLOT_L0",
            start_terminal_id="PORT_A_L0",
            end_terminal_id="PORT_B_L0",
            geometry=Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, length_mm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_L1",
            start_terminal_id="PORT_A_L1",
            end_terminal_id="PORT_B_L1",
            geometry=Line(Point2D(half_lane, 0.0), Point2D(half_lane, length_mm)),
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
        category="Straight",
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_scalextric_c8205() -> TrackPart:
    """Scalextric Sport C8205 Standard Dual-Lane Straight (350 mm x 156 mm, 78 mm lane spacing)."""
    return create_dual_lane_straight(
        part_number="C8205",
        name="Standard Straight 350mm",
        brand="Scalextric",
        scale="1:32",
        length_mm=350.0,
        width_mm=156.0,
        lane_spacing_mm=78.0,
        thickness_mm=8.0,
        system_type="Analogue",
        description="Scalextric Sport 1:32 standard dual-lane straight section (350 mm length, 78 mm lane pitch).",
    )


def create_carrera_20509() -> TrackPart:
    """Carrera Evolution/Digital 20509 Standard Straight (345 mm x 198 mm, 99 mm lane spacing)."""
    return create_dual_lane_straight(
        part_number="20509",
        name="Standard Straight 345mm",
        brand="Carrera",
        scale="1:24",
        length_mm=345.0,
        width_mm=198.0,
        lane_spacing_mm=99.0,
        thickness_mm=8.0,
        system_type="Analogue",
        description="Carrera 1:24 / 1:32 wide-track dual-lane straight section (345 mm length, 99 mm lane pitch).",
    )
