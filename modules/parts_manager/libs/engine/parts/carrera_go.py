"""Comprehensive 1:43 Carrera GO!!! & Digital 143 Track Catalog (14 parts).

Standards:
  - Scale: 1:43, Thickness: 6.0 mm, Connector: top_latch_clip
  - Track Width: 114.0 mm, Lane Spacing: 57.0 mm (L0 at 28.5 mm, L1 at 85.5 mm)
  - Slot Profile: width 2.0 mm, depth 5.5 mm, rail inset 8.0 mm, rail width 1.0 mm
  - Concentric Curve Nesting (114.0 mm width increments):
      R1: edges 114.0 .. 228.0, slots 142.5 / 199.5 (61609 90 deg, 61610 45 deg, 61612 banked)
      R2: edges 228.0 .. 342.0, slots 256.5 / 313.5 (61617 45 deg)
      R3: edges 342.0 .. 456.0, slots 370.5 / 427.5 (61616 45 deg)
"""

from __future__ import annotations

import math
from typing import List

from slotcar_engine.core.primitives import (
    Arc,
    CompositeGeometry,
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
    SwitchBranch,
    TrackPart,
    TrackSensor,
    TrackSwitch,
)

GO_BRAND = "Carrera GO!!!"
GO_SCALE = "1:43"
GO_WIDTH_MM = 114.0
GO_LANE_SPACING_MM = 57.0
GO_L0_X = 28.5
GO_L1_X = 85.5
GO_THICKNESS_MM = 6.0


def _go_profile() -> SlotProfile:
    return SlotProfile(
        slot_width_mm=2.0,
        slot_depth_mm=5.5,
        rail_inset_mm=8.0,
        rail_width_mm=1.0,
    )


def _go_finish(texture: str = "textured_asphalt") -> SurfaceFinish:
    return SurfaceFinish(
        material="ABS-Polymer",
        color_hex="#1E222A",
        texture=texture,
        grip_coefficient=0.85,
    )


def _make_go_straight(part_number: str, name: str, length_mm: float, description: str, category: str = "Straight") -> TrackPart:
    surface = PartSurface(
        [Point2D(0.0, 0.0), Point2D(GO_WIDTH_MM, 0.0), Point2D(GO_WIDTH_MM, length_mm), Point2D(0.0, length_mm)],
        GO_WIDTH_MM,
        length_mm,
        GO_THICKNESS_MM,
        finish=_go_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(57.0, 0.0), Vector2D(0.0, -1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(GO_L0_X, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(GO_L1_X, 0.0))])
    port_b = ConnectionPort("PORT_B", Point2D(57.0, length_mm), Vector2D(0.0, 1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(GO_L0_X, length_mm)), SlotTerminal("PORT_B_L1", 1, Point2D(GO_L1_X, length_mm))])
    profile = _go_profile()
    slots = [
        SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Line(Point2D(GO_L0_X, 0.0), Point2D(GO_L0_X, length_mm)), profile, True),
        SlotTrack("SLOT_L1", "PORT_A_L1", "PORT_B_L1", Line(Point2D(GO_L1_X, 0.0), Point2D(GO_L1_X, length_mm)), profile, True),
    ]
    return TrackPart(part_number, name, GO_BRAND, GO_SCALE, "Analogue", category, surface, [port_a, port_b], slots, InteractionLayer(), description)


def _make_go_curve(
    part_number: str,
    name: str,
    r_in_edge: float,
    r_out_edge: float,
    inner_slot_r: float,
    outer_slot_r: float,
    sweep_deg: float,
    description: str,
    category: str = "Curve",
    boundary_segments: int = 32,
) -> TrackPart:
    center = Point2D(0.0, 0.0)
    mean_r = 0.5 * (r_in_edge + r_out_edge)
    poly: List[Point2D] = []
    for i in range(boundary_segments + 1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_out_edge * math.cos(th), r_out_edge * math.sin(th)))
    for i in range(boundary_segments, -1, -1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_in_edge * math.cos(th), r_in_edge * math.sin(th)))

    end_rad = math.radians(sweep_deg)
    cos_e, sin_e = math.cos(end_rad), math.sin(end_rad)
    surface = PartSurface(poly, GO_WIDTH_MM, round(mean_r * end_rad, 3), GO_THICKNESS_MM, sweep_angle_deg=sweep_deg, finish=_go_finish())
    port_a = ConnectionPort("PORT_A", Point2D(mean_r, 0.0), Vector2D(0.0, -1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(inner_slot_r, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(outer_slot_r, 0.0))])
    port_b = ConnectionPort("PORT_B", Point2D(mean_r * cos_e, mean_r * sin_e), Vector2D(-sin_e, cos_e).normalized(), GO_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(inner_slot_r * cos_e, inner_slot_r * sin_e)), SlotTerminal("PORT_B_L1", 1, Point2D(outer_slot_r * cos_e, outer_slot_r * sin_e))])
    profile = _go_profile()
    slots = [
        SlotTrack("SLOT_INNER", "PORT_A_L0", "PORT_B_L0", Arc(center, inner_slot_r, 0.0, sweep_deg), profile, True),
        SlotTrack("SLOT_OUTER", "PORT_A_L1", "PORT_B_L1", Arc(center, outer_slot_r, 0.0, sweep_deg), profile, True),
    ]
    return TrackPart(part_number, name, GO_BRAND, GO_SCALE, "Analogue", category, surface, [port_a, port_b], slots, InteractionLayer(), description)


# ---------------------------------------------------------------------------
# Straights (3)
# ---------------------------------------------------------------------------

def create_go_61602() -> TrackPart:
    return _make_go_straight("61602", "Standard Straight 342mm", 342.0, "Carrera GO!!! 1:43 standard dual-lane straight (342.0 mm x 114.0 mm).")

def create_go_61603() -> TrackPart:
    return _make_go_straight("61603", "1/3 Straight 114mm", 114.0, "Carrera GO!!! 1:43 one-third straight (114.0 mm x 114.0 mm).")

def create_go_61658() -> TrackPart:
    return _make_go_straight("61658", "Short Straight 100mm", 100.0, "Carrera GO!!! 1:43 short straight (100.0 mm x 114.0 mm).")


# ---------------------------------------------------------------------------
# Concentric Curves R1-R3 (5)
# ---------------------------------------------------------------------------

def create_go_61609() -> TrackPart:
    return _make_go_curve("61609", "Curve R1 90°", 114.0, 228.0, 142.5, 199.5, 90.0, "Carrera GO!!! 1:43 R1 90-degree curve (R_in=142.5, R_out=199.5 mm).")

def create_go_61610() -> TrackPart:
    return _make_go_curve("61610", "Curve R1 45°", 114.0, 228.0, 142.5, 199.5, 45.0, "Carrera GO!!! 1:43 R1 45-degree curve (R_in=142.5, R_out=199.5 mm).")

def create_go_61617() -> TrackPart:
    return _make_go_curve("61617", "Curve R2 45°", 228.0, 342.0, 256.5, 313.5, 45.0, "Carrera GO!!! 1:43 R2 45-degree curve (R_in=256.5, R_out=313.5 mm).")

def create_go_61616() -> TrackPart:
    return _make_go_curve("61616", "Curve R3 45°", 342.0, 456.0, 370.5, 427.5, 45.0, "Carrera GO!!! 1:43 R3 45-degree curve (R_in=370.5, R_out=427.5 mm).")

def create_go_61612() -> TrackPart:
    return _make_go_curve("61612", "Banked Curve R1 45°", 114.0, 228.0, 142.5, 199.5, 45.0, "Carrera GO!!! 1:43 R1 45-degree high-banked curve.", category="Banked Curve")


# ---------------------------------------------------------------------------
# Specialty & Digital 143 (6): 61613, 61618, 61614, 61615, 42003, 42004
# ---------------------------------------------------------------------------

def create_go_61613() -> TrackPart:
    """Carrera GO!!! 61613 90-degree Crossing (114.0 mm x 114.0 mm)."""
    half = GO_WIDTH_MM / 2.0  # 57.0 mm
    hl = GO_LANE_SPACING_MM / 2.0  # 28.5 mm
    surface = PartSurface([Point2D(-half, -half), Point2D(half, -half), Point2D(half, half), Point2D(-half, half)], GO_WIDTH_MM, GO_WIDTH_MM, GO_THICKNESS_MM, finish=_go_finish())
    p_s = ConnectionPort("PORT_SOUTH", Point2D(0.0, -half), Vector2D(0.0, -1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_SOUTH_L0", 0, Point2D(-hl, -half)), SlotTerminal("PORT_SOUTH_L1", 1, Point2D(hl, -half))])
    p_n = ConnectionPort("PORT_NORTH", Point2D(0.0, half), Vector2D(0.0, 1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_NORTH_L0", 0, Point2D(-hl, half)), SlotTerminal("PORT_NORTH_L1", 1, Point2D(hl, half))])
    p_w = ConnectionPort("PORT_WEST", Point2D(-half, 0.0), Vector2D(-1.0, 0.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_WEST_L0", 0, Point2D(-half, -hl)), SlotTerminal("PORT_WEST_L1", 1, Point2D(-half, hl))])
    p_e = ConnectionPort("PORT_EAST", Point2D(half, 0.0), Vector2D(1.0, 0.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_EAST_L0", 0, Point2D(half, -hl)), SlotTerminal("PORT_EAST_L1", 1, Point2D(half, hl))])
    profile = _go_profile()
    slots = [
        SlotTrack("SLOT_NS_L0", "PORT_SOUTH_L0", "PORT_NORTH_L0", Line(Point2D(-hl, -half), Point2D(-hl, half)), profile, True),
        SlotTrack("SLOT_NS_L1", "PORT_SOUTH_L1", "PORT_NORTH_L1", Line(Point2D(hl, -half), Point2D(hl, half)), profile, True),
        SlotTrack("SLOT_EW_L0", "PORT_WEST_L0", "PORT_EAST_L0", Line(Point2D(-half, -hl), Point2D(half, -hl)), profile, True),
        SlotTrack("SLOT_EW_L1", "PORT_WEST_L1", "PORT_EAST_L1", Line(Point2D(-half, hl), Point2D(half, hl)), profile, True),
    ]
    return TrackPart("61613", "Crossing 90° (114mm)", GO_BRAND, GO_SCALE, "Analogue", "Crossover", surface, [p_n, p_s, p_e, p_w], slots, InteractionLayer(), "Carrera GO!!! 1:43 90-degree crossroad intersection (114.0 mm x 114.0 mm).")


def create_go_61618() -> TrackPart:
    """Carrera GO!!! 61618 Mechanical Crossover Straight (342.0 mm x 114.0 mm)."""
    length = 342.0
    surface = PartSurface([Point2D(0.0, 0.0), Point2D(GO_WIDTH_MM, 0.0), Point2D(GO_WIDTH_MM, length), Point2D(0.0, length)], GO_WIDTH_MM, length, GO_THICKNESS_MM, finish=_go_finish())
    port_a = ConnectionPort("PORT_A", Point2D(57.0, 0.0), Vector2D(0.0, -1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(GO_L0_X, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(GO_L1_X, 0.0))])
    port_b = ConnectionPort("PORT_B", Point2D(57.0, length), Vector2D(0.0, 1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(GO_L0_X, length)), SlotTerminal("PORT_B_L1", 1, Point2D(GO_L1_X, length))])
    profile = _go_profile()
    slots = [
        SlotTrack("SLOT_CROSS_0_TO_1", "PORT_A_L0", "PORT_B_L1", CubicBezier(Point2D(GO_L0_X, 0.0), Point2D(GO_L0_X, 130.0), Point2D(GO_L1_X, length - 130.0), Point2D(GO_L1_X, length)), profile, True),
        SlotTrack("SLOT_CROSS_1_TO_0", "PORT_A_L1", "PORT_B_L0", CubicBezier(Point2D(GO_L1_X, 0.0), Point2D(GO_L1_X, 130.0), Point2D(GO_L0_X, length - 130.0), Point2D(GO_L0_X, length)), profile, True),
    ]
    return TrackPart("61618", "Mechanical Crossover 342mm", GO_BRAND, GO_SCALE, "Analogue", "Crossover", surface, [port_a, port_b], slots, InteractionLayer(), "Carrera GO!!! 1:43 mechanical crossover straight (342.0 mm) swapping Lane 0 and Lane 1.")


def create_go_61614() -> TrackPart:
    return _make_go_straight("61614", "Fly-Over Section 342mm", 342.0, "Carrera GO!!! 1:43 elevated fly-over stunt section (342.0 mm x 114.0 mm).", category="Stunt")


def create_go_61615() -> TrackPart:
    return _make_go_straight("61615", "Looping Section 342mm", 342.0, "Carrera GO!!! 1:43 vertical looping stunt section (342.0 mm x 114.0 mm).", category="Stunt")


def _make_d143_lane_changer(part_number: str, name: str, direction: str) -> TrackPart:
    """Create Digital 143 42003 (Left: L1->L0) or 42004 (Right: L0->L1) 342.0 mm lane changer."""
    length = 342.0
    sensor_y = 65.0
    flipper_y = 110.0
    mid_y = 0.5 * (flipper_y + length)  # 226.0 mm
    surface = PartSurface([Point2D(0.0, 0.0), Point2D(GO_WIDTH_MM, 0.0), Point2D(GO_WIDTH_MM, length), Point2D(0.0, length)], GO_WIDTH_MM, length, GO_THICKNESS_MM, finish=_go_finish())
    port_a = ConnectionPort("PORT_ENTRY", Point2D(57.0, 0.0), Vector2D(0.0, -1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(GO_L0_X, 0.0)), SlotTerminal("PORT_ENTRY_L1", 1, Point2D(GO_L1_X, 0.0))], direction="entry")
    port_b = ConnectionPort("PORT_EXIT", Point2D(57.0, length), Vector2D(0.0, 1.0), GO_WIDTH_MM, "both", [SlotTerminal("PORT_EXIT_L0", 0, Point2D(GO_L0_X, length)), SlotTerminal("PORT_EXIT_L1", 1, Point2D(GO_L1_X, length))], direction="exit")
    profile = _go_profile()
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_ENTRY_L0", "PORT_EXIT_L0", Line(Point2D(GO_L0_X, 0.0), Point2D(GO_L0_X, length)), profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_ENTRY_L1", "PORT_EXIT_L1", Line(Point2D(GO_L1_X, 0.0), Point2D(GO_L1_X, length)), profile, False),
    ]
    if direction == "left":
        start_x, end_x, start_t, end_t, mon_slot = GO_L1_X, GO_L0_X, "PORT_ENTRY_L1", "PORT_EXIT_L0", "SLOT_MAIN_L1"
    else:
        start_x, end_x, start_t, end_t, mon_slot = GO_L0_X, GO_L1_X, "PORT_ENTRY_L0", "PORT_EXIT_L1", "SLOT_MAIN_L0"

    slots.append(
        SlotTrack(
            "SLOT_CHANGE",
            start_t,
            end_t,
            CompositeGeometry((
                Line(Point2D(start_x, 0.0), Point2D(start_x, flipper_y)),
                CubicBezier(Point2D(start_x, flipper_y), Point2D(start_x, mid_y), Point2D(end_x, mid_y), Point2D(end_x, length)),
            )),
            profile,
            False,
        )
    )
    interaction = InteractionLayer(
        sensors=[TrackSensor("SENS_IR_D143", "ir_optical", Point2D(start_x, sensor_y), mon_slot)],
        switches=[TrackSwitch("SW_FLIPPER_D143", Point2D(start_x, flipper_y), mon_slot, [SwitchBranch("straight", mon_slot), SwitchBranch("change", "SLOT_CHANGE")], "SENS_IR_D143", "solenoid")],
    )
    return TrackPart(part_number, name, GO_BRAND, GO_SCALE, "Digital", "Digital Lane Changer", surface, [port_a, port_b], slots, interaction, f"Carrera Digital 143 1:43 {direction} lane changer (342.0 mm) with IR sensor at y=65 mm and solenoid flipper at y=110 mm.")


def create_go_42003() -> TrackPart:
    return _make_d143_lane_changer("42003", "Digital 143 Lane Changer Left 342mm", "left")

def create_go_42004() -> TrackPart:
    return _make_d143_lane_changer("42004", "Digital 143 Lane Changer Right 342mm", "right")


def get_carrera_go_parts() -> List[TrackPart]:
    """Return the complete 14-part 1:43 Carrera GO!!! / Digital 143 catalog."""
    return [
        create_go_61602(),
        create_go_61603(),
        create_go_61658(),
        create_go_61609(),
        create_go_61610(),
        create_go_61617(),
        create_go_61616(),
        create_go_61612(),
        create_go_61613(),
        create_go_61618(),
        create_go_61614(),
        create_go_61615(),
        create_go_42003(),
        create_go_42004(),
    ]
