"""Procedural generators for special track components:
- Scalextric C8210 Asymmetric 90-degree Crossover Intersection
- Scalextric C8246 (G) Side-Swipe Squeeze In / Convergence (175 mm, straight Lane 0)
- Scalextric C8246 (H) Side-Swipe Squeeze Out / Divergence (175 mm, straight Lane 0)
"""

from __future__ import annotations

from slotcar_engine.core.primitives import CubicBezier, Line, Point2D, Vector2D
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


def create_scalextric_c8210() -> TrackPart:
    """Scalextric Sport C8210 Asymmetric 90-degree Crossover Intersection.

    Physical layout from crossing center (0, 0):
      - South Arm (Long): 253.0 mm (PORT_SOUTH at y = -253.0 mm)
      - North Arm (Short): 156.0 mm (PORT_NORTH at y = +156.0 mm)
      - West Arm: 204.5 mm (PORT_WEST at x = -204.5 mm)
      - East Arm: 204.5 mm (PORT_EAST at x = +204.5 mm)
      - Total N-S Length: 409.0 mm; Total E-W Length: 409.0 mm; Track Width: 156.0 mm
    """
    south_arm = 253.0
    north_arm = 156.0
    west_arm = 204.5
    east_arm = 204.5
    total_ns = south_arm + north_arm  # 409.0 mm
    total_ew = west_arm + east_arm  # 409.0 mm
    track_width_mm = 156.0
    half_w = track_width_mm / 2.0  # 78.0 mm
    half_lane = 39.0  # 78.0 mm lane spacing

    # Layer 1: 12-vertex asymmetric cross boundary polygon centered on crossing (0, 0)
    surface = PartSurface(
        boundary_polygon=[
            Point2D(-half_w, -south_arm),
            Point2D(half_w, -south_arm),
            Point2D(half_w, -half_w),
            Point2D(east_arm, -half_w),
            Point2D(east_arm, half_w),
            Point2D(half_w, half_w),
            Point2D(half_w, north_arm),
            Point2D(-half_w, north_arm),
            Point2D(-half_w, half_w),
            Point2D(-west_arm, half_w),
            Point2D(-west_arm, -half_w),
            Point2D(-half_w, -half_w),
        ],
        width_mm=total_ew,
        length_mm=total_ns,
        thickness_mm=8.0,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#1E222A",
            texture="textured_asphalt",
            grip_coefficient=0.87,
        ),
    )

    # Layer 2: 4 Cardinal Ports (PORT_NORTH, PORT_SOUTH, PORT_EAST, PORT_WEST)
    port_south = ConnectionPort(
        port_id="PORT_SOUTH",
        position=Point2D(0.0, -south_arm),
        normal=Vector2D(0.0, -1.0),
        width_mm=track_width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_SOUTH_L0", 0, Point2D(-half_lane, -south_arm), "standard"),
            SlotTerminal("PORT_SOUTH_L1", 1, Point2D(half_lane, -south_arm), "standard"),
        ],
    )
    port_north = ConnectionPort(
        port_id="PORT_NORTH",
        position=Point2D(0.0, north_arm),
        normal=Vector2D(0.0, 1.0),
        width_mm=track_width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_NORTH_L0", 0, Point2D(-half_lane, north_arm), "standard"),
            SlotTerminal("PORT_NORTH_L1", 1, Point2D(half_lane, north_arm), "standard"),
        ],
    )
    port_west = ConnectionPort(
        port_id="PORT_WEST",
        position=Point2D(-west_arm, 0.0),
        normal=Vector2D(-1.0, 0.0),
        width_mm=track_width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_WEST_L0", 0, Point2D(-west_arm, -half_lane), "standard"),
            SlotTerminal("PORT_WEST_L1", 1, Point2D(-west_arm, half_lane), "standard"),
        ],
    )
    port_east = ConnectionPort(
        port_id="PORT_EAST",
        position=Point2D(east_arm, 0.0),
        normal=Vector2D(1.0, 0.0),
        width_mm=track_width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_EAST_L0", 0, Point2D(east_arm, -half_lane), "standard"),
            SlotTerminal("PORT_EAST_L1", 1, Point2D(east_arm, half_lane), "standard"),
        ],
    )

    # Layer 3: 4 isolated linear slots intersecting at 4 planar crossing nodes (+/-39, +/-39)
    profile = SlotProfile(slot_width_mm=3.2, slot_depth_mm=7.0, rail_inset_mm=6.0, rail_width_mm=1.2)
    slots = [
        SlotTrack(
            slot_id="SLOT_NS_L0",
            start_terminal_id="PORT_SOUTH_L0",
            end_terminal_id="PORT_NORTH_L0",
            geometry=Line(Point2D(-half_lane, -south_arm), Point2D(-half_lane, north_arm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_NS_L1",
            start_terminal_id="PORT_SOUTH_L1",
            end_terminal_id="PORT_NORTH_L1",
            geometry=Line(Point2D(half_lane, -south_arm), Point2D(half_lane, north_arm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_EW_L0",
            start_terminal_id="PORT_WEST_L0",
            end_terminal_id="PORT_EAST_L0",
            geometry=Line(Point2D(-west_arm, -half_lane), Point2D(east_arm, -half_lane)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_EW_L1",
            start_terminal_id="PORT_WEST_L1",
            end_terminal_id="PORT_EAST_L1",
            geometry=Line(Point2D(-west_arm, half_lane), Point2D(east_arm, half_lane)),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number="C8210",
        catalog_sku="C8210",
        name="90° Crossover Intersection (Asymmetric)",
        brand="Scalextric",
        scale="1:32",
        system_type="Analogue",
        category="Crossover",
        description=(
            "Scalextric Sport 1:32 asymmetric 90-degree crossover (409 mm x 409 mm: "
            "South arm 253.0 mm, North arm 156.0 mm, West/East arms 204.5 mm) with "
            "4 isolated planar crossing nodes."
        ),
        surface=surface,
        ports=[port_north, port_south, port_east, port_west],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_scalextric_c8246_g() -> TrackPart:
    """Scalextric Sport C8246 (G) Side-Swipe Squeeze In / Convergence (350 mm full straight).

    Grounded in C8246_G.jpg:
      - Full standard straight length: 350.0 mm; Width: 156.0 mm.
      - Lane 0 is straight-through at x = 39.0 mm (350.0 mm Line).
      - Lane 1 enters at x = 117.0 mm (78.0 mm spacing) and pinches inward by 50.0 mm
        via Cubic Bezier (P0=(117,0), P1=(117,120), P2=(67,230), P3=(67,350))
        to exit at x = 67.0 mm (28.0 mm bottleneck gap).
      - Right-side hazard chevron striping.
    """
    length_mm = 350.0
    width_mm = 156.0

    # Layer 1: Surface & Boundary (x in [0, 156], y in [0, 350])
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(width_mm, 0.0),
            Point2D(width_mm, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=width_mm,
        length_mm=length_mm,
        thickness_mm=8.0,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#1E222A",
            texture="asphalt_hazard_chevron_right",
            grip_coefficient=0.88,
        ),
    )

    # Layer 2: Connection Ports
    port_entry = ConnectionPort(
        port_id="PORT_ENTRY",
        position=Point2D(width_mm / 2.0, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_ENTRY_L0", 0, Point2D(39.0, 0.0), "standard"),
            SlotTerminal("PORT_ENTRY_L1", 1, Point2D(117.0, 0.0), "standard"),
        ],
    )
    port_exit = ConnectionPort(
        port_id="PORT_EXIT_PINCH",
        position=Point2D(width_mm / 2.0, length_mm),
        normal=Vector2D(0.0, 1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_EXIT_PINCH_L0", 0, Point2D(39.0, length_mm), "standard"),
            SlotTerminal("PORT_EXIT_PINCH_L1", 1, Point2D(67.0, length_mm), "standard"),
        ],
    )

    # Layer 3: Straight Lane 0 + Cubic Bezier converging Lane 1
    profile = SlotProfile(slot_width_mm=3.2, slot_depth_mm=7.0, rail_inset_mm=6.0, rail_width_mm=1.2)
    slots = [
        SlotTrack(
            slot_id="SLOT_STRAIGHT_L0",
            start_terminal_id="PORT_ENTRY_L0",
            end_terminal_id="PORT_EXIT_PINCH_L0",
            geometry=Line(Point2D(39.0, 0.0), Point2D(39.0, length_mm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_SQUEEZE_L1",
            start_terminal_id="PORT_ENTRY_L1",
            end_terminal_id="PORT_EXIT_PINCH_L1",
            geometry=CubicBezier(
                p0=Point2D(117.0, 0.0),
                p1=Point2D(117.0, 120.0),
                p2=Point2D(67.0, 230.0),
                p3=Point2D(67.0, length_mm),
            ),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number="C8246 (G)",
        catalog_sku="C8246",
        subvariant_code="G",
        name="Side-Swipe Squeeze In (Convergence)",
        brand="Scalextric",
        scale="1:32",
        system_type="Analogue",
        category="Chicane",
        description=(
            "Scalextric Sport 1:32 full-length chicane entry straight (350.0 mm x 156.0 mm). "
            "Lane 0 runs straight at x=39.0 mm while Lane 1 converges from x=117.0 mm to x=67.0 mm "
            "(28.0 mm bottleneck) with right-side hazard chevron striping."
        ),
        surface=surface,
        ports=[port_entry, port_exit],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_scalextric_c8246_h() -> TrackPart:
    """Scalextric Sport C8246 (H) Side-Swipe Squeeze Out / Divergence (350 mm full straight).

    Grounded in C8246_H.jpg:
      - Full standard straight length: 350.0 mm; Width: 156.0 mm.
      - Lane 0 continues straight-through at x = 39.0 mm (350.0 mm Line).
      - Lane 1 enters pinched at x = 67.0 mm (28.0 mm bottleneck) and expands outward by 50.0 mm
        via Cubic Bezier (P0=(67,0), P1=(67,120), P2=(117,230), P3=(117,350))
        to exit at x = 117.0 mm (78.0 mm standard gap).
      - Left-side hazard chevron striping.
    """
    length_mm = 350.0
    width_mm = 156.0

    # Layer 1: Surface & Boundary (x in [0, 156], y in [0, 350])
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(width_mm, 0.0),
            Point2D(width_mm, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=width_mm,
        length_mm=length_mm,
        thickness_mm=8.0,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#1E222A",
            texture="asphalt_hazard_chevron_left",
            grip_coefficient=0.88,
        ),
    )

    # Layer 2: Connection Ports
    port_entry = ConnectionPort(
        port_id="PORT_ENTRY_PINCH",
        position=Point2D(width_mm / 2.0, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_ENTRY_PINCH_L0", 0, Point2D(39.0, 0.0), "standard"),
            SlotTerminal("PORT_ENTRY_PINCH_L1", 1, Point2D(67.0, 0.0), "standard"),
        ],
    )
    port_exit = ConnectionPort(
        port_id="PORT_EXIT",
        position=Point2D(width_mm / 2.0, length_mm),
        normal=Vector2D(0.0, 1.0),
        width_mm=width_mm,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_EXIT_L0", 0, Point2D(39.0, length_mm), "standard"),
            SlotTerminal("PORT_EXIT_L1", 1, Point2D(117.0, length_mm), "standard"),
        ],
    )

    # Layer 3: Straight Lane 0 + Cubic Bezier diverging Lane 1
    profile = SlotProfile(slot_width_mm=3.2, slot_depth_mm=7.0, rail_inset_mm=6.0, rail_width_mm=1.2)
    slots = [
        SlotTrack(
            slot_id="SLOT_STRAIGHT_L0",
            start_terminal_id="PORT_ENTRY_PINCH_L0",
            end_terminal_id="PORT_EXIT_L0",
            geometry=Line(Point2D(39.0, 0.0), Point2D(39.0, length_mm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_EXPAND_L1",
            start_terminal_id="PORT_ENTRY_PINCH_L1",
            end_terminal_id="PORT_EXIT_L1",
            geometry=CubicBezier(
                p0=Point2D(67.0, 0.0),
                p1=Point2D(67.0, 120.0),
                p2=Point2D(117.0, 230.0),
                p3=Point2D(117.0, length_mm),
            ),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number="C8246 (H)",
        catalog_sku="C8246",
        subvariant_code="H",
        name="Side-Swipe Squeeze Out (Divergence)",
        brand="Scalextric",
        scale="1:32",
        system_type="Analogue",
        category="Chicane",
        description=(
            "Scalextric Sport 1:32 full-length chicane exit straight (350.0 mm x 156.0 mm). "
            "Lane 0 runs straight at x=39.0 mm while Lane 1 expands from x=67.0 mm back out to "
            "x=117.0 mm (78.0 mm standard gap) with left-side hazard chevron striping."
        ),
        surface=surface,
        ports=[port_entry, port_exit],
        slots=slots,
        interaction=InteractionLayer(),
    )
