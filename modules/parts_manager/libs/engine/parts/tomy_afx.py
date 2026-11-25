"""Procedural generators for the 1:64 HO Scale Tomy AFX Modular Track Suite.

All Tomy AFX components adhere to the 3.0-inch (76.2 mm) modulo standard:
  - Track Width: 76.2 mm (3.00")
  - Lane Centerline Spacing: 38.1 mm (1.50") -> L0 at 19.05 mm, L1 at 57.15 mm
  - Track Thickness: 4.0 mm
  - Slot Profile: width 1.6 mm, depth 4.0 mm, rail inset 6.35 mm, rail width 0.8 mm
"""

from __future__ import annotations

import math
from typing import List

from slotcar_engine.core.primitives import (
    Arc,
    CompositeCurve,
    CubicBezier,
    Line,
    Point2D,
    Vector2D,
)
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

AFX_BRAND = "Tomy AFX"
AFX_SCALE = "1:64"
AFX_WIDTH_MM = 76.2
AFX_LANE_SPACING_MM = 38.1
AFX_L0_X = 19.05
AFX_L1_X = 57.15
AFX_THICKNESS_MM = 5.0


def _afx_profile() -> SlotProfile:
    return SlotProfile(
        slot_width_mm=1.6,
        slot_depth_mm=4.0,
        rail_inset_mm=6.35,
        rail_width_mm=0.8,
    )


def _afx_finish(texture: str = "textured_ho_asphalt") -> SurfaceFinish:
    return SurfaceFinish(
        material="ABS-Polymer",
        color_hex="#1E222A",
        texture=texture,
        grip_coefficient=0.86,
    )


def create_afx_straight(
    part_number: str,
    name: str,
    length_mm: float,
    category: str = "Straight",
    description: str = "",
) -> TrackPart:
    """Create a Tomy AFX 1:64 straight section (x in [0, 76.2], y in [0, length_mm])."""
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(AFX_WIDTH_MM, 0.0),
            Point2D(AFX_WIDTH_MM, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=AFX_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=AFX_THICKNESS_MM,
        finish=_afx_finish(),
    )

    port_a = ConnectionPort(
        port_id="PORT_A",
        position=Point2D(AFX_WIDTH_MM / 2.0, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=AFX_WIDTH_MM,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_A_L0", 0, Point2D(AFX_L0_X, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(AFX_L1_X, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        port_id="PORT_B",
        position=Point2D(AFX_WIDTH_MM / 2.0, length_mm),
        normal=Vector2D(0.0, 1.0),
        width_mm=AFX_WIDTH_MM,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_B_L0", 0, Point2D(AFX_L0_X, length_mm), "standard"),
            SlotTerminal("PORT_B_L1", 1, Point2D(AFX_L1_X, length_mm), "standard"),
        ],
    )

    profile = _afx_profile()
    slots = [
        SlotTrack(
            slot_id="SLOT_L0",
            start_terminal_id="PORT_A_L0",
            end_terminal_id="PORT_B_L0",
            geometry=Line(Point2D(AFX_L0_X, 0.0), Point2D(AFX_L0_X, length_mm)),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_L1",
            start_terminal_id="PORT_A_L1",
            end_terminal_id="PORT_B_L1",
            geometry=Line(Point2D(AFX_L1_X, 0.0), Point2D(AFX_L1_X, length_mm)),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number=part_number,
        name=name,
        brand=AFX_BRAND,
        scale=AFX_SCALE,
        system_type="Analogue",
        category=category,
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_afx_curve(
    part_number: str,
    name: str,
    inner_lane_radius_mm: float,
    outer_lane_radius_mm: float,
    sweep_angle_deg: float,
    description: str = "",
    boundary_segments: int = 32,
) -> TrackPart:
    """Create a concentric Tomy AFX 1:64 radial turn centered at (0, 0)."""
    center = Point2D(0.0, 0.0)
    centerline_r = 0.5 * (inner_lane_radius_mm + outer_lane_radius_mm)
    r_inner_edge = centerline_r - AFX_WIDTH_MM / 2.0
    r_outer_edge = centerline_r + AFX_WIDTH_MM / 2.0

    polygon: List[Point2D] = []
    for i in range(boundary_segments + 1):
        theta = math.radians(sweep_angle_deg * i / boundary_segments)
        polygon.append(Point2D(r_outer_edge * math.cos(theta), r_outer_edge * math.sin(theta)))
    for i in range(boundary_segments, -1, -1):
        theta = math.radians(sweep_angle_deg * i / boundary_segments)
        polygon.append(Point2D(r_inner_edge * math.cos(theta), r_inner_edge * math.sin(theta)))

    arc_len = centerline_r * abs(math.radians(sweep_angle_deg))
    surface = PartSurface(
        boundary_polygon=polygon,
        width_mm=AFX_WIDTH_MM,
        length_mm=round(arc_len, 3),
        thickness_mm=AFX_THICKNESS_MM,
        sweep_angle_deg=sweep_angle_deg,
        finish=_afx_finish(),
    )

    end_rad = math.radians(sweep_angle_deg)
    cos_e = math.cos(end_rad)
    sin_e = math.sin(end_rad)

    port_a = ConnectionPort(
        port_id="PORT_A",
        position=Point2D(centerline_r, 0.0),
        normal=Vector2D(0.0, -1.0),
        width_mm=AFX_WIDTH_MM,
        latch_type="both",
        terminals=[
            SlotTerminal("PORT_A_L0", 0, Point2D(inner_lane_radius_mm, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(outer_lane_radius_mm, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        port_id="PORT_B",
        position=Point2D(centerline_r * cos_e, centerline_r * sin_e),
        normal=Vector2D(-sin_e, cos_e).normalized(),
        width_mm=AFX_WIDTH_MM,
        latch_type="both",
        terminals=[
            SlotTerminal(
                "PORT_B_L0",
                0,
                Point2D(inner_lane_radius_mm * cos_e, inner_lane_radius_mm * sin_e),
                "standard",
            ),
            SlotTerminal(
                "PORT_B_L1",
                1,
                Point2D(outer_lane_radius_mm * cos_e, outer_lane_radius_mm * sin_e),
                "standard",
            ),
        ],
    )

    profile = _afx_profile()
    slots = [
        SlotTrack(
            slot_id="SLOT_INNER",
            start_terminal_id="PORT_A_L0",
            end_terminal_id="PORT_B_L0",
            geometry=Arc(center, inner_lane_radius_mm, 0.0, sweep_angle_deg),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_OUTER",
            start_terminal_id="PORT_A_L1",
            end_terminal_id="PORT_B_L1",
            geometry=Arc(center, outer_lane_radius_mm, 0.0, sweep_angle_deg),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number=part_number,
        name=name,
        brand=AFX_BRAND,
        scale=AFX_SCALE,
        system_type="Analogue",
        category="Curve",
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


# ---------------------------------------------------------------------------
# Concrete Tomy AFX Catalog Parts (AFX-70600 .. AFX-70613)
# ---------------------------------------------------------------------------


def create_afx_70600() -> TrackPart:
    return create_afx_straight(
        "AFX-70600",
        '15" Straight (381.0 mm)',
        381.0,
        description='Tomy AFX 1:64 HO standard 15" (381.0 mm) dual-lane straight.',
    )


def create_afx_70601() -> TrackPart:
    return create_afx_straight(
        "AFX-70601",
        '9" Straight (228.6 mm)',
        228.6,
        description='Tomy AFX 1:64 HO 9" (228.6 mm) dual-lane straight.',
    )


def create_afx_70602() -> TrackPart:
    return create_afx_straight(
        "AFX-70602",
        '6" Straight (152.4 mm)',
        152.4,
        description='Tomy AFX 1:64 HO 6" (152.4 mm) dual-lane straight.',
    )


def create_afx_70604() -> TrackPart:
    return create_afx_straight(
        "AFX-70604",
        '3" Straight (76.2 mm)',
        76.2,
        description='Tomy AFX 1:64 HO 3" (76.2 mm) filler straight.',
    )


def create_afx_70605() -> TrackPart:
    return create_afx_straight(
        "AFX-70605",
        '15" Power Terminal Track (381.0 mm)',
        381.0,
        category="Terminal Track",
        description='Tomy AFX 1:64 HO 15" (381.0 mm) power terminal track with dual power taps and controller jacks.',
    )


def create_afx_70606() -> TrackPart:
    return create_afx_curve(
        "AFX-70606",
        '6" Radius Turn 45° (1/8 Circle)',
        inner_lane_radius_mm=114.3,
        outer_lane_radius_mm=152.4,
        sweep_angle_deg=45.0,
        description='Tomy AFX 1:64 HO 6" radius 45° turn (R_in=114.3 mm, R_out=152.4 mm).',
    )


def create_afx_70603() -> TrackPart:
    return create_afx_curve(
        "AFX-70603",
        '9" Radius Turn 45° (1/8 Circle)',
        inner_lane_radius_mm=190.5,
        outer_lane_radius_mm=228.6,
        sweep_angle_deg=45.0,
        description='Tomy AFX 1:64 HO 9" radius 45° turn (R_in=190.5 mm, R_out=228.6 mm).',
    )


def create_afx_70607() -> TrackPart:
    return create_afx_curve(
        "AFX-70607",
        '9" Radius Turn 90° (1/4 Circle)',
        inner_lane_radius_mm=190.5,
        outer_lane_radius_mm=228.6,
        sweep_angle_deg=90.0,
        description='Tomy AFX 1:64 HO 9" radius 90° quarter-circle turn (R_in=190.5 mm, R_out=228.6 mm).',
    )


def create_afx_70608() -> TrackPart:
    return create_afx_curve(
        "AFX-70608",
        '12" Radius Turn 45° (1/8 Circle)',
        inner_lane_radius_mm=266.7,
        outer_lane_radius_mm=304.8,
        sweep_angle_deg=45.0,
        description='Tomy AFX 1:64 HO 12" radius 45° turn (R_in=266.7 mm, R_out=304.8 mm).',
    )


def create_afx_70609() -> TrackPart:
    return create_afx_curve(
        "AFX-70609",
        '15" Radius Turn 45° (1/8 Circle)',
        inner_lane_radius_mm=342.9,
        outer_lane_radius_mm=381.0,
        sweep_angle_deg=45.0,
        description='Tomy AFX 1:64 HO 15" radius 45° turn (R_in=342.9 mm, R_out=381.0 mm).',
    )


def create_afx_70610() -> TrackPart:
    return create_afx_curve(
        "AFX-70610",
        '18" Radius Turn 45° (1/8 Circle)',
        inner_lane_radius_mm=419.1,
        outer_lane_radius_mm=457.2,
        sweep_angle_deg=45.0,
        description='Tomy AFX 1:64 HO 18" radius 45° turn (R_in=419.1 mm, R_out=457.2 mm).',
    )


def create_afx_70611() -> TrackPart:
    """AFX-70611 9" 90-degree Intersection (228.6 mm x 228.6 mm cross)."""
    footprint = 228.6
    half_len = footprint / 2.0  # 114.3 mm
    half_w = AFX_WIDTH_MM / 2.0  # 38.1 mm
    half_lane = AFX_LANE_SPACING_MM / 2.0  # 19.05 mm

    surface = PartSurface(
        boundary_polygon=[
            Point2D(-half_w, -half_len),
            Point2D(half_w, -half_len),
            Point2D(half_w, -half_w),
            Point2D(half_len, -half_w),
            Point2D(half_len, half_w),
            Point2D(half_w, half_w),
            Point2D(half_w, half_len),
            Point2D(-half_w, half_len),
            Point2D(-half_w, half_w),
            Point2D(-half_len, half_w),
            Point2D(-half_len, -half_w),
            Point2D(-half_w, -half_w),
        ],
        width_mm=footprint,
        length_mm=footprint,
        thickness_mm=AFX_THICKNESS_MM,
        finish=_afx_finish(),
    )

    port_south = ConnectionPort(
        "PORT_SOUTH",
        Point2D(0.0, -half_len),
        Vector2D(0.0, -1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_SOUTH_L0", 0, Point2D(-half_lane, -half_len), "standard"),
            SlotTerminal("PORT_SOUTH_L1", 1, Point2D(half_lane, -half_len), "standard"),
        ],
    )
    port_north = ConnectionPort(
        "PORT_NORTH",
        Point2D(0.0, half_len),
        Vector2D(0.0, 1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_NORTH_L0", 0, Point2D(-half_lane, half_len), "standard"),
            SlotTerminal("PORT_NORTH_L1", 1, Point2D(half_lane, half_len), "standard"),
        ],
    )
    port_west = ConnectionPort(
        "PORT_WEST",
        Point2D(-half_len, 0.0),
        Vector2D(-1.0, 0.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_WEST_L0", 0, Point2D(-half_len, -half_lane), "standard"),
            SlotTerminal("PORT_WEST_L1", 1, Point2D(-half_len, half_lane), "standard"),
        ],
    )
    port_east = ConnectionPort(
        "PORT_EAST",
        Point2D(half_len, 0.0),
        Vector2D(1.0, 0.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_EAST_L0", 0, Point2D(half_len, -half_lane), "standard"),
            SlotTerminal("PORT_EAST_L1", 1, Point2D(half_len, half_lane), "standard"),
        ],
    )

    profile = _afx_profile()
    slots = [
        SlotTrack(
            "SLOT_NS_L0",
            "PORT_SOUTH_L0",
            "PORT_NORTH_L0",
            Line(Point2D(-half_lane, -half_len), Point2D(-half_lane, half_len)),
            profile,
            True,
        ),
        SlotTrack(
            "SLOT_NS_L1",
            "PORT_SOUTH_L1",
            "PORT_NORTH_L1",
            Line(Point2D(half_lane, -half_len), Point2D(half_lane, half_len)),
            profile,
            True,
        ),
        SlotTrack(
            "SLOT_EW_L0",
            "PORT_WEST_L0",
            "PORT_EAST_L0",
            Line(Point2D(-half_len, -half_lane), Point2D(half_len, -half_lane)),
            profile,
            True,
        ),
        SlotTrack(
            "SLOT_EW_L1",
            "PORT_WEST_L1",
            "PORT_EAST_L1",
            Line(Point2D(-half_len, half_lane), Point2D(half_len, half_lane)),
            profile,
            True,
        ),
    ]

    return TrackPart(
        part_number="AFX-70611",
        name='9" 90° Intersection (228.6 mm)',
        brand=AFX_BRAND,
        scale=AFX_SCALE,
        system_type="Analogue",
        category="Crossover",
        description='Tomy AFX 1:64 HO 9" x 9" (228.6 mm x 228.6 mm) 4-port 90-degree intersection.',
        surface=surface,
        ports=[port_north, port_south, port_east, port_west],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_afx_70612() -> TrackPart:
    """AFX-70612 9" Crossover Pair (228.6 mm) — swaps Lane 0 and Lane 1 at track center."""
    length_mm = 228.6
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(AFX_WIDTH_MM, 0.0),
            Point2D(AFX_WIDTH_MM, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=AFX_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=AFX_THICKNESS_MM,
        finish=_afx_finish(),
    )

    port_a = ConnectionPort(
        "PORT_A",
        Point2D(AFX_WIDTH_MM / 2.0, 0.0),
        Vector2D(0.0, -1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(AFX_L0_X, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(AFX_L1_X, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(AFX_WIDTH_MM / 2.0, length_mm),
        Vector2D(0.0, 1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(AFX_L0_X, length_mm), "standard"),
            SlotTerminal("PORT_B_L1", 1, Point2D(AFX_L1_X, length_mm), "standard"),
        ],
    )

    profile = _afx_profile()
    slots = [
        SlotTrack(
            slot_id="SLOT_CROSS_0_TO_1",
            start_terminal_id="PORT_A_L0",
            end_terminal_id="PORT_B_L1",
            geometry=CubicBezier(
                p0=Point2D(AFX_L0_X, 0.0),
                p1=Point2D(AFX_L0_X, 95.0),
                p2=Point2D(AFX_L1_X, length_mm - 95.0),
                p3=Point2D(AFX_L1_X, length_mm),
            ),
            profile=profile,
            bidirectional=True,
        ),
        SlotTrack(
            slot_id="SLOT_CROSS_1_TO_0",
            start_terminal_id="PORT_A_L1",
            end_terminal_id="PORT_B_L0",
            geometry=CubicBezier(
                p0=Point2D(AFX_L1_X, 0.0),
                p1=Point2D(AFX_L1_X, 95.0),
                p2=Point2D(AFX_L0_X, length_mm - 95.0),
                p3=Point2D(AFX_L0_X, length_mm),
            ),
            profile=profile,
            bidirectional=True,
        ),
    ]

    return TrackPart(
        part_number="AFX-70612",
        name='9" Crossover Pair (Lane Swap)',
        brand=AFX_BRAND,
        scale=AFX_SCALE,
        system_type="Analogue",
        category="Crossover",
        description='Tomy AFX 1:64 HO 9" (228.6 mm) diagonal lane-swap crossover crossing at track center.',
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_afx_70613() -> TrackPart:
    """AFX-70613 9" Squeeze Chicane Pair (228.6 mm) — narrows from 38.1 mm to 19.05 mm at center."""
    length_mm = 228.6
    mid_y = length_mm / 2.0  # 114.3 mm
    q1_y = length_mm * 0.25  # 57.15 mm
    q3_y = length_mm * 0.75  # 171.45 mm
    center_x = AFX_WIDTH_MM / 2.0  # 38.1 mm
    pinch_l0_x = center_x - 19.05 / 2.0  # 28.575 mm
    pinch_l1_x = center_x + 19.05 / 2.0  # 47.625 mm

    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(AFX_WIDTH_MM, 0.0),
            Point2D(AFX_WIDTH_MM, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=AFX_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=AFX_THICKNESS_MM,
        finish=_afx_finish(),
    )

    port_a = ConnectionPort(
        "PORT_A",
        Point2D(center_x, 0.0),
        Vector2D(0.0, -1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(AFX_L0_X, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(AFX_L1_X, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(center_x, length_mm),
        Vector2D(0.0, 1.0),
        AFX_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(AFX_L0_X, length_mm), "standard"),
            SlotTerminal("PORT_B_L1", 1, Point2D(AFX_L1_X, length_mm), "standard"),
        ],
    )

    profile = _afx_profile()
    slot_l0_curve = CompositeCurve(
        segments=(
            CubicBezier(
                Point2D(AFX_L0_X, 0.0),
                Point2D(AFX_L0_X, q1_y),
                Point2D(pinch_l0_x, q1_y),
                Point2D(pinch_l0_x, mid_y),
            ),
            CubicBezier(
                Point2D(pinch_l0_x, mid_y),
                Point2D(pinch_l0_x, q3_y),
                Point2D(AFX_L0_X, q3_y),
                Point2D(AFX_L0_X, length_mm),
            ),
        )
    )
    slot_l1_curve = CompositeCurve(
        segments=(
            CubicBezier(
                Point2D(AFX_L1_X, 0.0),
                Point2D(AFX_L1_X, q1_y),
                Point2D(pinch_l1_x, q1_y),
                Point2D(pinch_l1_x, mid_y),
            ),
            CubicBezier(
                Point2D(pinch_l1_x, mid_y),
                Point2D(pinch_l1_x, q3_y),
                Point2D(AFX_L1_X, q3_y),
                Point2D(AFX_L1_X, length_mm),
            ),
        )
    )

    slots = [
        SlotTrack("SLOT_SQUEEZE_L0", "PORT_A_L0", "PORT_B_L0", slot_l0_curve, profile, True),
        SlotTrack("SLOT_SQUEEZE_L1", "PORT_A_L1", "PORT_B_L1", slot_l1_curve, profile, True),
    ]

    return TrackPart(
        part_number="AFX-70613",
        name='9" Squeeze Chicane Pair (228.6 mm)',
        brand=AFX_BRAND,
        scale=AFX_SCALE,
        system_type="Analogue",
        category="Chicane",
        description=(
            'Tomy AFX 1:64 HO 9" (228.6 mm) squeeze chicane narrowing lane spacing '
            "from 38.1 mm to 19.05 mm at center."
        ),
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def get_tomy_afx_parts() -> List[TrackPart]:
    """Return the complete 14-part 1:64 Tomy AFX modular track suite."""
    return [
        create_afx_70600(),
        create_afx_70601(),
        create_afx_70602(),
        create_afx_70603(),
        create_afx_70604(),
        create_afx_70605(),
        create_afx_70606(),
        create_afx_70607(),
        create_afx_70608(),
        create_afx_70609(),
        create_afx_70610(),
        create_afx_70611(),
        create_afx_70612(),
        create_afx_70613(),
    ]
