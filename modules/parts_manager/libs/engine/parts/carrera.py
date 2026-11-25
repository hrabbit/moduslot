"""Comprehensive 1:24 Carrera Digital 124 / 132 / Evolution Track Catalog (26 parts).

Standards:
  - Scale: 1:24 (accommodates 1:24 and 1:32 cars), Thickness: 8.0 mm
  - Track Width: 198.0 mm (99.0 mm single-lane), Lane Spacing: 99.0 mm
  - Slot Profile: width 3.0 mm, depth 8.0 mm, rail inset 12.0 mm, rail width 1.4 mm
  - Concentric Curve Nesting (198.0 mm width increments):
      C1: edges 200.0 .. 398.0, slots 250.0 / 349.0 (20571 60 deg, 20577 30 deg, 20574 banked)
      C2: edges 398.0 .. 596.0, slots 448.0 / 547.0 (20572 30 deg, 20575 banked)
      C3: edges 596.0 .. 794.0, slots 646.0 / 745.0 (20573 30 deg, 20576 banked)
      C4: edges 794.0 .. 992.0, slots 844.0 / 943.0 (20578 15 deg, 20579 banked)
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
    AssemblyComponent,
    AssemblyInfo,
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

CARRERA_BRAND = "Carrera"
CARRERA_SCALE = "1:24"
CARRERA_WIDTH_MM = 198.0
CARRERA_PIT_WIDTH_MM = 99.0
CARRERA_TOTAL_PIT_WIDTH_MM = 297.0
CARRERA_LENGTH_MM = 345.0
CARRERA_THICKNESS_MM = 8.0
CARRERA_L0_X = 49.5
CARRERA_L1_X = 148.5
CARRERA_PIT_X = 247.5


def _carrera_profile() -> SlotProfile:
    return SlotProfile(
        slot_width_mm=3.0,
        slot_depth_mm=8.0,
        rail_inset_mm=12.0,
        rail_width_mm=1.4,
    )


def _carrera_finish(texture: str = "textured_asphalt") -> SurfaceFinish:
    return SurfaceFinish(
        material="ABS-Polymer",
        color_hex="#1E222A",
        texture=texture,
        grip_coefficient=0.86,
    )


def _make_straight(part_number: str, name: str, length_mm: float, description: str) -> TrackPart:
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(CARRERA_WIDTH_MM, 0.0),
            Point2D(CARRERA_WIDTH_MM, length_mm),
            Point2D(0.0, length_mm),
        ],
        width_mm=CARRERA_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_a = ConnectionPort(
        "PORT_A",
        Point2D(CARRERA_WIDTH_MM / 2.0, 0.0),
        Vector2D(0.0, -1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(CARRERA_L0_X, 0.0)),
            SlotTerminal("PORT_A_L1", 1, Point2D(CARRERA_L1_X, 0.0)),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(CARRERA_WIDTH_MM / 2.0, length_mm),
        Vector2D(0.0, 1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(CARRERA_L0_X, length_mm)),
            SlotTerminal("PORT_B_L1", 1, Point2D(CARRERA_L1_X, length_mm)),
        ],
    )
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, length_mm)), profile, True),
        SlotTrack("SLOT_L1", "PORT_A_L1", "PORT_B_L1", Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, length_mm)), profile, True),
    ]
    return TrackPart(
        part_number=part_number,
        name=name,
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type="Analogue",
        category="Straight",
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def _make_curve(
    part_number: str,
    name: str,
    r_in_edge: float,
    r_out_edge: float,
    inner_slot_r: float,
    outer_slot_r: float,
    sweep_deg: float,
    description: str,
    category: str = "Curve",
    system_type: str = "Analogue",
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
    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=r_out_edge - r_in_edge,
        length_mm=round(mean_r * end_rad, 3),
        thickness_mm=CARRERA_THICKNESS_MM,
        sweep_angle_deg=sweep_deg,
        finish=_carrera_finish(),
    )
    port_a = ConnectionPort(
        "PORT_A",
        Point2D(mean_r, 0.0),
        Vector2D(0.0, -1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(inner_slot_r, 0.0)),
            SlotTerminal("PORT_A_L1", 1, Point2D(outer_slot_r, 0.0)),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(mean_r * cos_e, mean_r * sin_e),
        Vector2D(-sin_e, cos_e).normalized(),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(inner_slot_r * cos_e, inner_slot_r * sin_e)),
            SlotTerminal("PORT_B_L1", 1, Point2D(outer_slot_r * cos_e, outer_slot_r * sin_e)),
        ],
    )
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_INNER", "PORT_A_L0", "PORT_B_L0", Arc(center, inner_slot_r, 0.0, sweep_deg), profile, True),
        SlotTrack("SLOT_OUTER", "PORT_A_L1", "PORT_B_L1", Arc(center, outer_slot_r, 0.0, sweep_deg), profile, True),
    ]
    return TrackPart(
        part_number=part_number,
        name=name,
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type=system_type,
        category=category,
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


# ---------------------------------------------------------------------------
# Straights (4)
# ---------------------------------------------------------------------------

def create_carrera_20509() -> TrackPart:
    return _make_straight("20509", "Standard Straight 345mm", 345.0, "Carrera 1:24 / 1:32 standard dual-lane straight (345.0 mm x 198.0 mm).")

def create_carrera_20611() -> TrackPart:
    return _make_straight("20611", "1/3 Straight 115mm", 115.0, "Carrera 1:24 / 1:32 one-third straight (115.0 mm x 198.0 mm).")

def create_carrera_20612() -> TrackPart:
    return _make_straight("20612", "1/4 Straight 86mm", 86.0, "Carrera 1:24 / 1:32 quarter straight (86.0 mm x 198.0 mm).")

def create_carrera_30352() -> TrackPart:
    """Carrera 30352 Digital 132/124 Control Unit Powerbase Straight (345.0 mm x 198.0 mm)."""
    part = _make_straight(
        "30352",
        "Digital Control Unit Powerbase 345mm",
        CARRERA_LENGTH_MM,
        "Carrera Digital 124/132 Control Unit powerbase straight (345.0 mm x 198.0 mm) with dual IR start/finish sensors.",
    )
    part.system_type = "Digital"
    part.category = "Powerbase"
    part.interaction = InteractionLayer(
        sensors=[
            TrackSensor("SENS_CU_L0", "ir_optical", Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM * 0.5), "SLOT_L0"),
            TrackSensor("SENS_CU_L1", "ir_optical", Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM * 0.5), "SLOT_L1"),
        ],
        switches=[],
    )
    return part

def create_carrera_30341() -> TrackPart:
    """Carrera 30341 Single-Lane Pit Straight (99.0 mm x 345.0 mm, centered at x=49.5)."""
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(CARRERA_PIT_WIDTH_MM, 0.0),
            Point2D(CARRERA_PIT_WIDTH_MM, CARRERA_LENGTH_MM),
            Point2D(0.0, CARRERA_LENGTH_MM),
        ],
        width_mm=CARRERA_PIT_WIDTH_MM,
        length_mm=CARRERA_LENGTH_MM,
        thickness_mm=CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_entry = ConnectionPort("PORT_ENTRY", Point2D(CARRERA_L0_X, 0.0), Vector2D(0.0, -1.0), CARRERA_PIT_WIDTH_MM, "both", [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(CARRERA_L0_X, 0.0))])
    port_exit = ConnectionPort("PORT_EXIT", Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM), Vector2D(0.0, 1.0), CARRERA_PIT_WIDTH_MM, "both", [SlotTerminal("PORT_EXIT_L0", 0, Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM))])
    slots = [SlotTrack("SLOT_PIT_L0", "PORT_ENTRY_L0", "PORT_EXIT_L0", Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM)), _carrera_profile(), True)]
    return TrackPart(
        part_number="30341",
        name="Single-Lane Pit Straight 345mm",
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type="Digital",
        category="Digital Pit",
        description="Carrera Digital 124/132 single-lane pit straight extension (99.0 mm x 345.0 mm).",
        surface=surface,
        ports=[port_entry, port_exit],
        slots=slots,
        interaction=InteractionLayer(),
    )


# ---------------------------------------------------------------------------
# Concentric Flat Curves C1-C4 (5) & High-Banked Curves (4)
# ---------------------------------------------------------------------------

def create_carrera_20571() -> TrackPart:
    return _make_curve("20571", "Curve 1/60°", 200.0, 398.0, 250.0, 349.0, 60.0, "Carrera Curve 1 60-degree turn (R_in=250, R_out=349 mm; edges 200..398 mm).")

def create_carrera_20577() -> TrackPart:
    return _make_curve("20577", "Curve 1/30°", 200.0, 398.0, 250.0, 349.0, 30.0, "Carrera Curve 1 30-degree half-turn (R_in=250, R_out=349 mm; edges 200..398 mm).")

def create_carrera_20572() -> TrackPart:
    return _make_curve("20572", "Curve 2/30°", 398.0, 596.0, 448.0, 547.0, 30.0, "Carrera Curve 2 30-degree turn (R_in=448, R_out=547 mm; edges 398..596 mm).")

def create_carrera_20573() -> TrackPart:
    return _make_curve("20573", "Curve 3/30°", 596.0, 794.0, 646.0, 745.0, 30.0, "Carrera Curve 3 30-degree turn (R_in=646, R_out=745 mm; edges 596..794 mm).")

def create_carrera_20578() -> TrackPart:
    return _make_curve("20578", "Curve 4/15°", 794.0, 992.0, 844.0, 943.0, 15.0, "Carrera Curve 4 15-degree turn (R_in=844, R_out=943 mm; edges 794..992 mm).")

def create_carrera_20574() -> TrackPart:
    return _make_curve("20574", "High-Banked Curve 1/30°", 200.0, 398.0, 250.0, 349.0, 30.0, "Carrera High-Banked Curve 1 30-degree turn.", category="Banked Curve")

def create_carrera_20575() -> TrackPart:
    return _make_curve("20575", "High-Banked Curve 2/30°", 398.0, 596.0, 448.0, 547.0, 30.0, "Carrera High-Banked Curve 2 30-degree turn.", category="Banked Curve")

def create_carrera_20576() -> TrackPart:
    return _make_curve("20576", "High-Banked Curve 3/30°", 596.0, 794.0, 646.0, 745.0, 30.0, "Carrera High-Banked Curve 3 30-degree turn.", category="Banked Curve")

def create_carrera_20579() -> TrackPart:
    return _make_curve("20579", "High-Banked Curve 4/15°", 794.0, 992.0, 844.0, 943.0, 15.0, "Carrera High-Banked Curve 4 15-degree turn.", category="Banked Curve")


# ---------------------------------------------------------------------------
# Specialty Analogue Units (4): 20517, 20587, 20516, 20613
# ---------------------------------------------------------------------------

def create_carrera_20517() -> TrackPart:
    """Carrera 20517 Lane Change X Crossover (345.0 mm x 198.0 mm, non-digital)."""
    length = CARRERA_LENGTH_MM
    surface = PartSurface(
        [Point2D(0.0, 0.0), Point2D(CARRERA_WIDTH_MM, 0.0), Point2D(CARRERA_WIDTH_MM, length), Point2D(0.0, length)],
        CARRERA_WIDTH_MM,
        length,
        CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(99.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(CARRERA_L0_X, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(CARRERA_L1_X, 0.0))])
    port_b = ConnectionPort("PORT_B", Point2D(99.0, length), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(CARRERA_L0_X, length)), SlotTerminal("PORT_B_L1", 1, Point2D(CARRERA_L1_X, length))])
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_CROSS_0_TO_1", "PORT_A_L0", "PORT_B_L1", CubicBezier(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, 140.0), Point2D(CARRERA_L1_X, length - 140.0), Point2D(CARRERA_L1_X, length)), profile, True),
        SlotTrack("SLOT_CROSS_1_TO_0", "PORT_A_L1", "PORT_B_L0", CubicBezier(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, 140.0), Point2D(CARRERA_L0_X, length - 140.0), Point2D(CARRERA_L0_X, length)), profile, True),
    ]
    return TrackPart("20517", "Lane Change X Crossover 345mm", CARRERA_BRAND, CARRERA_SCALE, "Analogue", "Crossover", surface, [port_a, port_b], slots, InteractionLayer(), "Carrera 1:24 analogue X-crossover inverting Lane 0 and Lane 1.")


def create_carrera_20587() -> TrackPart:
    """Carrera 20587 90-degree Crossing (345.0 mm x 345.0 mm 4-port cross)."""
    half_len = CARRERA_LENGTH_MM / 2.0  # 172.5 mm
    half_w = CARRERA_WIDTH_MM / 2.0  # 99.0 mm
    half_lane = 49.5
    poly = [
        Point2D(-half_w, -half_len), Point2D(half_w, -half_len), Point2D(half_w, -half_w),
        Point2D(half_len, -half_w), Point2D(half_len, half_w), Point2D(half_w, half_w),
        Point2D(half_w, half_len), Point2D(-half_w, half_len), Point2D(-half_w, half_w),
        Point2D(-half_len, half_w), Point2D(-half_len, -half_w), Point2D(-half_w, -half_w),
    ]
    surface = PartSurface(poly, CARRERA_LENGTH_MM, CARRERA_LENGTH_MM, CARRERA_THICKNESS_MM, finish=_carrera_finish())
    p_s = ConnectionPort("PORT_SOUTH", Point2D(0.0, -half_len), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_SOUTH_L0", 0, Point2D(-half_lane, -half_len)), SlotTerminal("PORT_SOUTH_L1", 1, Point2D(half_lane, -half_len))])
    p_n = ConnectionPort("PORT_NORTH", Point2D(0.0, half_len), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_NORTH_L0", 0, Point2D(-half_lane, half_len)), SlotTerminal("PORT_NORTH_L1", 1, Point2D(half_lane, half_len))])
    p_w = ConnectionPort("PORT_WEST", Point2D(-half_len, 0.0), Vector2D(-1.0, 0.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_WEST_L0", 0, Point2D(-half_len, -half_lane)), SlotTerminal("PORT_WEST_L1", 1, Point2D(-half_len, half_lane))])
    p_e = ConnectionPort("PORT_EAST", Point2D(half_len, 0.0), Vector2D(1.0, 0.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_EAST_L0", 0, Point2D(half_len, -half_lane)), SlotTerminal("PORT_EAST_L1", 1, Point2D(half_len, half_lane))])
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_NS_L0", "PORT_SOUTH_L0", "PORT_NORTH_L0", Line(Point2D(-half_lane, -half_len), Point2D(-half_lane, half_len)), profile, True),
        SlotTrack("SLOT_NS_L1", "PORT_SOUTH_L1", "PORT_NORTH_L1", Line(Point2D(half_lane, -half_len), Point2D(half_lane, half_len)), profile, True),
        SlotTrack("SLOT_EW_L0", "PORT_WEST_L0", "PORT_EAST_L0", Line(Point2D(-half_len, -half_lane), Point2D(half_len, -half_lane)), profile, True),
        SlotTrack("SLOT_EW_L1", "PORT_WEST_L1", "PORT_EAST_L1", Line(Point2D(-half_len, half_lane), Point2D(half_len, half_lane)), profile, True),
    ]
    return TrackPart("20587", "Crossing / Elevated Bridge 345mm", CARRERA_BRAND, CARRERA_SCALE, "Analogue", "Crossover", surface, [p_n, p_s, p_e, p_w], slots, InteractionLayer(), "Carrera 1:24 4-port 90-degree crossing section (345.0 mm x 345.0 mm).")


def create_carrera_20516() -> TrackPart:
    """Carrera 20516 Narrow Section Chicane (345.0 mm x 198.0 mm, narrows 99 -> 40 mm at midpoint)."""
    length = CARRERA_LENGTH_MM
    mid_y = length / 2.0
    q1, q3 = length * 0.25, length * 0.75
    pinch_l0 = 99.0 - 20.0  # 79.0 mm
    pinch_l1 = 99.0 + 20.0  # 119.0 mm
    surface = PartSurface(
        [Point2D(0.0, 0.0), Point2D(CARRERA_WIDTH_MM, 0.0), Point2D(CARRERA_WIDTH_MM, length), Point2D(0.0, length)],
        CARRERA_WIDTH_MM,
        length,
        CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(99.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(CARRERA_L0_X, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(CARRERA_L1_X, 0.0))])
    port_b = ConnectionPort("PORT_B", Point2D(99.0, length), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(CARRERA_L0_X, length)), SlotTerminal("PORT_B_L1", 1, Point2D(CARRERA_L1_X, length))])
    profile = _carrera_profile()
    s0 = CompositeGeometry((
        CubicBezier(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, q1), Point2D(pinch_l0, q1), Point2D(pinch_l0, mid_y)),
        CubicBezier(Point2D(pinch_l0, mid_y), Point2D(pinch_l0, q3), Point2D(CARRERA_L0_X, q3), Point2D(CARRERA_L0_X, length)),
    ))
    s1 = CompositeGeometry((
        CubicBezier(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, q1), Point2D(pinch_l1, q1), Point2D(pinch_l1, mid_y)),
        CubicBezier(Point2D(pinch_l1, mid_y), Point2D(pinch_l1, q3), Point2D(CARRERA_L1_X, q3), Point2D(CARRERA_L1_X, length)),
    ))
    slots = [
        SlotTrack("SLOT_CHICANE_L0", "PORT_A_L0", "PORT_B_L0", s0, profile, True),
        SlotTrack("SLOT_CHICANE_L1", "PORT_A_L1", "PORT_B_L1", s1, profile, True),
    ]
    return TrackPart("20516", "Narrow Section Chicane 345mm", CARRERA_BRAND, CARRERA_SCALE, "Analogue", "Chicane", surface, [port_a, port_b], slots, InteractionLayer(), "Carrera 1:24 narrow chicane section (345.0 mm; pair forms 690.0 mm squeeze).")


def create_carrera_20613() -> TrackPart:
    return _make_curve("20613", "Hairpin Curve 180° (C1)", 200.0, 398.0, 250.0, 349.0, 180.0, "Carrera 1:24 180-degree Curve 1 hairpin turn section.", category="Hairpin", boundary_segments=48)


# ---------------------------------------------------------------------------
# Digital Lane Changers & Pit Lane Units (9): 30343, 30345, 30347, 30362-30365, 30356-IN/OUT
# ---------------------------------------------------------------------------

def _make_digital_lane_changer(part_number: str, name: str, mode: str) -> TrackPart:
    """Create Carrera 30343 (left), 30345 (right), or 30347 (double) 690.0 mm digital lane changer."""
    length = 690.0
    sensor_y = 100.0
    flipper_y = 180.0
    mid_y = 0.5 * (flipper_y + length)  # 435.0 mm
    surface = PartSurface(
        [Point2D(0.0, 0.0), Point2D(CARRERA_WIDTH_MM, 0.0), Point2D(CARRERA_WIDTH_MM, length), Point2D(0.0, length)],
        CARRERA_WIDTH_MM,
        length,
        CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_a = ConnectionPort("PORT_ENTRY", Point2D(99.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(CARRERA_L0_X, 0.0)), SlotTerminal("PORT_ENTRY_L1", 1, Point2D(CARRERA_L1_X, 0.0))], direction="entry")
    port_b = ConnectionPort("PORT_EXIT", Point2D(99.0, length), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_EXIT_L0", 0, Point2D(CARRERA_L0_X, length)), SlotTerminal("PORT_EXIT_L1", 1, Point2D(CARRERA_L1_X, length))], direction="exit")
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_ENTRY_L0", "PORT_EXIT_L0", Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, length)), profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_ENTRY_L1", "PORT_EXIT_L1", Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, length)), profile, False),
    ]
    sensors: List[TrackSensor] = []
    switches: List[TrackSwitch] = []

    if mode in ("right", "double"):
        slots.append(
            SlotTrack(
                "SLOT_CHANGE_0_TO_1",
                "PORT_ENTRY_L0",
                "PORT_EXIT_L1",
                CompositeGeometry((
                    Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, flipper_y)),
                    CubicBezier(Point2D(CARRERA_L0_X, flipper_y), Point2D(CARRERA_L0_X, mid_y), Point2D(CARRERA_L1_X, mid_y), Point2D(CARRERA_L1_X, length)),
                )),
                profile,
                False,
            )
        )
        sensors.append(TrackSensor("SENS_IR_L0", "ir_optical", Point2D(CARRERA_L0_X, sensor_y), "SLOT_MAIN_L0"))
        switches.append(TrackSwitch("SW_FLIPPER_L0", Point2D(CARRERA_L0_X, flipper_y), "SLOT_MAIN_L0", [SwitchBranch("straight", "SLOT_MAIN_L0"), SwitchBranch("change_right", "SLOT_CHANGE_0_TO_1")], "SENS_IR_L0", "solenoid"))

    if mode in ("left", "double"):
        slots.append(
            SlotTrack(
                "SLOT_CHANGE_1_TO_0",
                "PORT_ENTRY_L1",
                "PORT_EXIT_L0",
                CompositeGeometry((
                    Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, flipper_y)),
                    CubicBezier(Point2D(CARRERA_L1_X, flipper_y), Point2D(CARRERA_L1_X, mid_y), Point2D(CARRERA_L0_X, mid_y), Point2D(CARRERA_L0_X, length)),
                )),
                profile,
                False,
            )
        )
        sensors.append(TrackSensor("SENS_IR_L1", "ir_optical", Point2D(CARRERA_L1_X, sensor_y), "SLOT_MAIN_L1"))
        switches.append(TrackSwitch("SW_FLIPPER_L1", Point2D(CARRERA_L1_X, flipper_y), "SLOT_MAIN_L1", [SwitchBranch("straight", "SLOT_MAIN_L1"), SwitchBranch("change_left", "SLOT_CHANGE_1_TO_0")], "SENS_IR_L1", "solenoid"))

    return TrackPart(
        part_number=part_number,
        name=name,
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type="Digital",
        category="Digital Lane Changer",
        description=f"Carrera Digital 124/132 {name} (690.0 mm) with IR sensor(s) at y=100 mm and solenoid flipper(s) at y=180 mm.",
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(sensors=sensors, switches=switches),
    )


def create_carrera_30343() -> TrackPart:
    return _make_digital_lane_changer("30343", "Digital Lane Changer Left 690mm", "left")

def create_carrera_30345() -> TrackPart:
    return _make_digital_lane_changer("30345", "Digital Lane Changer Right 690mm", "right")

def create_carrera_30347() -> TrackPart:
    return _make_digital_lane_changer("30347", "Digital Double Lane Changer 690mm", "double")


def _make_curved_lane_changer_assembly(
    part_number: str,
    name: str,
    turn_direction: str,
    in_to_out: bool,
    boundary_segments: int = 24,
) -> TrackPart:
    """Create unified 2-piece compound Carrera Digital Curved Lane Changer (30362-30365).

    Section A (<SKU>-A): 345.0 mm standard straight entry with IR sensor (y=80) and flipper (y=140).
    Section B (<SKU>-B): Curve 1 30-degree exit section (R_inner=250.0, R_outer=349.0 mm).
    Seam line at y = 345.0 mm.
    """
    straight_len = CARRERA_LENGTH_MM  # 345.0 mm
    half_w = CARRERA_WIDTH_MM / 2.0  # 99.0 mm
    half_lane = 49.5
    inner_r = 250.0
    outer_r = 349.0
    center_r = 299.5  # 299.5 - 250.0 = 49.5; 299.5 - 349.0 = -49.5
    r_in_edge = center_r - half_w  # 200.5 mm
    r_out_edge = center_r + half_w  # 398.5 mm
    sensor_y = 80.0
    flipper_y = 140.0
    sweep_deg = 60.0
    is_right = turn_direction == "right"

    if is_right:
        # Right turn (CW): center at (+299.5, 345.0), angle 180 -> 120 deg
        center = Point2D(center_r, straight_len)
        start_ang = 180.0
        sweep_signed = -sweep_deg
        end_ang = 120.0
        end_rad = math.radians(end_ang)
        cos_e, sin_e = math.cos(end_rad), math.sin(end_rad)
        exit_normal = Vector2D(math.sin(end_rad), -math.cos(end_rad)).normalized()

        # Left/outer arc (180 -> 120 deg) and Right/inner arc (120 -> 180 deg)
        outer_arc_pts = [
            Point2D(
                center.x + r_out_edge * math.cos(math.radians(start_ang + sweep_signed * i / boundary_segments)),
                center.y + r_out_edge * math.sin(math.radians(start_ang + sweep_signed * i / boundary_segments)),
            )
            for i in range(boundary_segments + 1)
        ]
        inner_arc_pts = [
            Point2D(
                center.x + r_in_edge * math.cos(math.radians(end_ang - sweep_signed * i / boundary_segments)),
                center.y + r_in_edge * math.sin(math.radians(end_ang - sweep_signed * i / boundary_segments)),
            )
            for i in range(boundary_segments + 1)
        ]
        poly = [Point2D(-half_w, 0.0), Point2D(half_w, 0.0), *reversed(inner_arc_pts), *reversed(outer_arc_pts)]

        # L0 = left (outer, R=349), L1 = right (inner, R=250)
        exit_l0 = Point2D(center.x + outer_r * cos_e, center.y + outer_r * sin_e)
        exit_l1 = Point2D(center.x + inner_r * cos_e, center.y + inner_r * sin_e)
        exit_center = Point2D(center.x + center_r * cos_e, center.y + center_r * sin_e)

        slot_l0_geom = CompositeGeometry((
            Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, straight_len)),
            Arc(center, outer_r, start_ang, sweep_signed),
        ))
        slot_l1_geom = CompositeGeometry((
            Line(Point2D(half_lane, 0.0), Point2D(half_lane, straight_len)),
            Arc(center, inner_r, start_ang, sweep_signed),
        ))
        # For right turn: inner lane is L1 (+49.5), outer lane is L0 (-49.5)
        if in_to_out:
            # Inner (L1) -> Outer (L0)
            start_x, start_term, end_term, end_pt, mon_slot = half_lane, "PORT_ENTRY_L1", "PORT_EXIT_L0", exit_l0, "SLOT_MAIN_L1"
        else:
            # Outer (L0) -> Inner (L1)
            start_x, start_term, end_term, end_pt, mon_slot = -half_lane, "PORT_ENTRY_L0", "PORT_EXIT_L1", exit_l1, "SLOT_MAIN_L0"
    else:
        # Left turn (CCW): center at (-299.5, 345.0), angle 0 -> +60 deg
        center = Point2D(-center_r, straight_len)
        start_ang = 0.0
        sweep_signed = sweep_deg
        end_ang = 60.0
        end_rad = math.radians(end_ang)
        cos_e, sin_e = math.cos(end_rad), math.sin(end_rad)
        exit_normal = Vector2D(-math.sin(end_rad), math.cos(end_rad)).normalized()

        outer_arc_pts = [
            Point2D(
                center.x + r_out_edge * math.cos(math.radians(start_ang + sweep_signed * i / boundary_segments)),
                center.y + r_out_edge * math.sin(math.radians(start_ang + sweep_signed * i / boundary_segments)),
            )
            for i in range(boundary_segments + 1)
        ]
        inner_arc_pts = [
            Point2D(
                center.x + r_in_edge * math.cos(math.radians(end_ang - sweep_signed * i / boundary_segments)),
                center.y + r_in_edge * math.sin(math.radians(end_ang - sweep_signed * i / boundary_segments)),
            )
            for i in range(boundary_segments + 1)
        ]
        poly = [Point2D(-half_w, 0.0), Point2D(half_w, 0.0), *outer_arc_pts, *inner_arc_pts]

        # L0 = left (inner, R=250), L1 = right (outer, R=349)
        exit_l0 = Point2D(center.x + inner_r * cos_e, center.y + inner_r * sin_e)
        exit_l1 = Point2D(center.x + outer_r * cos_e, center.y + outer_r * sin_e)
        exit_center = Point2D(center.x + center_r * cos_e, center.y + center_r * sin_e)

        slot_l0_geom = CompositeGeometry((
            Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, straight_len)),
            Arc(center, inner_r, start_ang, sweep_signed),
        ))
        slot_l1_geom = CompositeGeometry((
            Line(Point2D(half_lane, 0.0), Point2D(half_lane, straight_len)),
            Arc(center, outer_r, start_ang, sweep_signed),
        ))
        # For left turn: inner lane is L0 (-49.5), outer lane is L1 (+49.5)
        if in_to_out:
            # Inner (L0) -> Outer (L1)
            start_x, start_term, end_term, end_pt, mon_slot = -half_lane, "PORT_ENTRY_L0", "PORT_EXIT_L1", exit_l1, "SLOT_MAIN_L0"
        else:
            # Outer (L1) -> Inner (L0)
            start_x, start_term, end_term, end_pt, mon_slot = half_lane, "PORT_ENTRY_L1", "PORT_EXIT_L0", exit_l0, "SLOT_MAIN_L1"

    # Crossover lane: collinear lead-in (y=0 -> 140) + smooth CubicBezier sweeping across y=345 seam into 60 deg curve
    p0 = Point2D(start_x, flipper_y)
    p1 = Point2D(start_x, flipper_y + 215.0)
    p2 = Point2D(end_pt.x - exit_normal.dx * 195.0, end_pt.y - exit_normal.dy * 195.0)
    crossover_geom = CompositeGeometry((
        Line(Point2D(start_x, 0.0), p0),
        CubicBezier(p0=p0, p1=p1, p2=p2, p3=end_pt),
    ))

    total_nominal_len = round(straight_len + center_r * math.radians(sweep_deg), 3)
    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=CARRERA_WIDTH_MM,
        length_mm=total_nominal_len,
        thickness_mm=CARRERA_THICKNESS_MM,
        sweep_angle_deg=sweep_deg,
        finish=_carrera_finish(),
    )
    port_entry = ConnectionPort(
        "PORT_ENTRY",
        Point2D(0.0, 0.0),
        Vector2D(0.0, -1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_ENTRY_L0", 0, Point2D(-half_lane, 0.0)),
            SlotTerminal("PORT_ENTRY_L1", 1, Point2D(half_lane, 0.0)),
        ],
        direction="entry",
    )
    port_exit = ConnectionPort(
        "PORT_EXIT",
        exit_center,
        exit_normal,
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_EXIT_L0", 0, exit_l0),
            SlotTerminal("PORT_EXIT_L1", 1, exit_l1),
        ],
        direction="exit",
    )
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_ENTRY_L0", "PORT_EXIT_L0", slot_l0_geom, profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_ENTRY_L1", "PORT_EXIT_L1", slot_l1_geom, profile, False),
        SlotTrack("SLOT_CURVE_CHANGE", start_term, end_term, crossover_geom, profile, False),
    ]
    interaction = InteractionLayer(
        sensors=[TrackSensor("SENS_IR_CURVE", "ir_optical", Point2D(start_x, sensor_y), mon_slot)],
        switches=[
            TrackSwitch(
                "SW_CURVE_FLIPPER",
                Point2D(start_x, flipper_y),
                mon_slot,
                [SwitchBranch("straight", mon_slot), SwitchBranch("change", "SLOT_CURVE_CHANGE")],
                "SENS_IR_CURVE",
                "solenoid",
            )
        ],
    )
    assembly = AssemblyInfo(
        is_assembly=True,
        sub_components=[
            AssemblyComponent(
                part_number=f"{part_number}-A",
                name="Straight Entry with Sensor & Flipper",
                role="entry_straight",
                dimensions="345.0 mm x 198.0 mm",
            ),
            AssemblyComponent(
                part_number=f"{part_number}-B",
                name="Curve 1/60° Crossover Exit",
                role="exit_curve",
                dimensions="Curve 1 60° (R=250/349 mm)",
            ),
        ],
        joint_offsets_y=[straight_len],
    )
    return TrackPart(
        part_number=part_number,
        name=name,
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type="Digital",
        category="Digital Curved Lane Changer",
        surface=surface,
        ports=[port_entry, port_exit],
        slots=slots,
        interaction=interaction,
        assembly_info=assembly,
        description=(
            f"Carrera Digital 124/132 2-piece compound {name}: "
            f"{part_number}-A (345.0 mm straight with IR sensor at y=80 mm & flipper at y=140 mm) + "
            f"{part_number}-B (Curve 1 60-degree crossover exit) joined at y=345.0 mm."
        ),
    )


def create_carrera_30362() -> TrackPart:
    return _make_curved_lane_changer_assembly("30362", "Curved Lane Changer C1/60° Out-to-In Left", "left", False)

def create_carrera_30363() -> TrackPart:
    return _make_curved_lane_changer_assembly("30363", "Curved Lane Changer C1/60° In-to-Out Left", "left", True)

def create_carrera_30364() -> TrackPart:
    return _make_curved_lane_changer_assembly("30364", "Curved Lane Changer C1/60° In-to-Out Right", "right", True)

def create_carrera_30365() -> TrackPart:
    return _make_curved_lane_changer_assembly("30365", "Curved Lane Changer C1/60° Out-to-In Right", "right", False)


def create_carrera_30365_a() -> TrackPart:
    """Modular sub-component 30365-A: 345.0 mm Straight Entry with IR sensor (y=80) & flipper (y=140)."""
    base = _make_straight(
        "30365-A",
        "Curved Lane Changer Entry Straight (30365-A)",
        CARRERA_LENGTH_MM,
        "Modular Section A of Carrera 30365: 345.0 mm straight with IR sensor at y=80 mm and flipper pivot at y=140 mm.",
    )
    base.system_type = "Digital"
    base.category = "Assembly Sub-Component"
    base.catalog_sku = "30365"
    base.subvariant_code = "A"
    base.interaction = InteractionLayer(
        sensors=[TrackSensor("SENS_IR_30365_A", "ir_optical", Point2D(CARRERA_L0_X, 80.0), "SLOT_L0")],
        switches=[],
    )
    return base


def create_carrera_30365_b() -> TrackPart:
    """Modular sub-component 30365-B: Curve 1/60° Exit Section."""
    part = _make_curve(
        "30365-B",
        "Curved Lane Changer Exit Curve 1/60° (30365-B)",
        200.0,
        398.0,
        250.0,
        349.0,
        60.0,
        "Modular Section B of Carrera 30365: Curve 1 60-degree crossover exit section.",
        category="Assembly Sub-Component",
        system_type="Digital",
    )
    part.catalog_sku = "30365"
    part.subvariant_code = "B"
    return part


def create_carrera_30356_in() -> TrackPart:
    """Carrera 30356-IN Digital Pit Entry Diverger (198.0 -> 297.0 mm, mechanical causality enforced)."""
    sensor_y = 80.0
    flipper_y = 140.0
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(CARRERA_WIDTH_MM, 0.0),
            Point2D(CARRERA_WIDTH_MM, flipper_y),
            Point2D(CARRERA_TOTAL_PIT_WIDTH_MM, 240.0),
            Point2D(CARRERA_TOTAL_PIT_WIDTH_MM, CARRERA_LENGTH_MM),
            Point2D(0.0, CARRERA_LENGTH_MM),
        ],
        width_mm=CARRERA_TOTAL_PIT_WIDTH_MM,
        length_mm=CARRERA_LENGTH_MM,
        thickness_mm=CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_entry = ConnectionPort("PORT_ENTRY", Point2D(99.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(CARRERA_L0_X, 0.0)), SlotTerminal("PORT_ENTRY_L1", 1, Point2D(CARRERA_L1_X, 0.0))], direction="entry")
    port_main_exit = ConnectionPort("PORT_MAIN_EXIT", Point2D(99.0, CARRERA_LENGTH_MM), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_MAIN_EXIT_L0", 0, Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM)), SlotTerminal("PORT_MAIN_EXIT_L1", 1, Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM))], direction="exit")
    port_pit_exit = ConnectionPort("PORT_PIT_EXIT", Point2D(CARRERA_PIT_X, CARRERA_LENGTH_MM), Vector2D(0.0, 1.0), CARRERA_PIT_WIDTH_MM, "both", [SlotTerminal("PORT_PIT_EXIT_L0", 0, Point2D(CARRERA_PIT_X, CARRERA_LENGTH_MM))], direction="exit")

    profile = _carrera_profile()
    mid_branch_y = 0.5 * (flipper_y + CARRERA_LENGTH_MM)
    pit_divert_geom = CompositeGeometry((
        Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, flipper_y)),
        CubicBezier(Point2D(CARRERA_L1_X, flipper_y), Point2D(CARRERA_L1_X, mid_branch_y), Point2D(CARRERA_PIT_X, mid_branch_y), Point2D(CARRERA_PIT_X, CARRERA_LENGTH_MM)),
    ))
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_ENTRY_L0", "PORT_MAIN_EXIT_L0", Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM)), profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_ENTRY_L1", "PORT_MAIN_EXIT_L1", Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM)), profile, False),
        SlotTrack("SLOT_PIT_DIVERT", "PORT_ENTRY_L1", "PORT_PIT_EXIT_L0", pit_divert_geom, profile, False),
    ]
    interaction = InteractionLayer(
        sensors=[TrackSensor("SENS_IR_PIT_IN", "ir_optical", Point2D(CARRERA_L1_X, sensor_y), "SLOT_MAIN_L1")],
        switches=[TrackSwitch("SW_PIT_FLIPPER", Point2D(CARRERA_L1_X, flipper_y), "SLOT_MAIN_L1", [SwitchBranch("straight", "SLOT_MAIN_L1"), SwitchBranch("divert", "SLOT_PIT_DIVERT")], "SENS_IR_PIT_IN", "solenoid")],
    )
    return TrackPart("30356-IN", "Digital Pit Entry Diverger (1:2 Split)", CARRERA_BRAND, CARRERA_SCALE, "Digital", "Digital Pit", surface, [port_entry, port_main_exit, port_pit_exit], slots, interaction, "Carrera Digital 124/132 pit entry diverger (345.0 mm, 198->297 mm) enforcing y_sensor (80) < y_flipper (140) <= y_diverge (140).")


def create_carrera_30356_out() -> TrackPart:
    """Carrera 30356-OUT Digital Pit Exit Merger (297.0 -> 198.0 mm, passive trailing flipper)."""
    merge_y = 205.0
    surface = PartSurface(
        boundary_polygon=[
            Point2D(0.0, 0.0),
            Point2D(CARRERA_TOTAL_PIT_WIDTH_MM, 0.0),
            Point2D(CARRERA_TOTAL_PIT_WIDTH_MM, 105.0),
            Point2D(CARRERA_WIDTH_MM, merge_y),
            Point2D(CARRERA_WIDTH_MM, CARRERA_LENGTH_MM),
            Point2D(0.0, CARRERA_LENGTH_MM),
        ],
        width_mm=CARRERA_TOTAL_PIT_WIDTH_MM,
        length_mm=CARRERA_LENGTH_MM,
        thickness_mm=CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_main_entry = ConnectionPort("PORT_MAIN_ENTRY", Point2D(99.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_MAIN_ENTRY_L0", 0, Point2D(CARRERA_L0_X, 0.0)), SlotTerminal("PORT_MAIN_ENTRY_L1", 1, Point2D(CARRERA_L1_X, 0.0))], direction="entry")
    port_pit_entry = ConnectionPort("PORT_PIT_ENTRY", Point2D(CARRERA_PIT_X, 0.0), Vector2D(0.0, -1.0), CARRERA_PIT_WIDTH_MM, "both", [SlotTerminal("PORT_PIT_ENTRY_L0", 0, Point2D(CARRERA_PIT_X, 0.0))], direction="entry")
    port_exit = ConnectionPort("PORT_EXIT", Point2D(99.0, CARRERA_LENGTH_MM), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_EXIT_L0", 0, Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM)), SlotTerminal("PORT_EXIT_L1", 1, Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM))], direction="exit")
    profile = _carrera_profile()
    mid_merge_y = 0.5 * merge_y
    pit_merge_geom = CompositeGeometry((
        CubicBezier(Point2D(CARRERA_PIT_X, 0.0), Point2D(CARRERA_PIT_X, mid_merge_y), Point2D(CARRERA_L1_X, mid_merge_y), Point2D(CARRERA_L1_X, merge_y)),
        Line(Point2D(CARRERA_L1_X, merge_y), Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM)),
    ))
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_MAIN_ENTRY_L0", "PORT_EXIT_L0", Line(Point2D(CARRERA_L0_X, 0.0), Point2D(CARRERA_L0_X, CARRERA_LENGTH_MM)), profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_MAIN_ENTRY_L1", "PORT_EXIT_L1", Line(Point2D(CARRERA_L1_X, 0.0), Point2D(CARRERA_L1_X, CARRERA_LENGTH_MM)), profile, False),
        SlotTrack("SLOT_PIT_MERGE", "PORT_PIT_ENTRY_L0", "PORT_EXIT_L1", pit_merge_geom, profile, False),
    ]
    interaction = InteractionLayer(
        sensors=[],
        switches=[TrackSwitch("SW_PIT_MERGE_FLIPPER", Point2D(CARRERA_L1_X, merge_y), "SLOT_MAIN_L1", [SwitchBranch("main", "SLOT_MAIN_L1"), SwitchBranch("merge", "SLOT_PIT_MERGE")], None, "spring")],
    )
    return TrackPart("30356-OUT", "Digital Pit Exit Merger (2:1 Merge)", CARRERA_BRAND, CARRERA_SCALE, "Digital", "Digital Pit", surface, [port_main_entry, port_pit_entry, port_exit], slots, interaction, "Carrera Digital 124/132 pit exit merger (345.0 mm, 297->198 mm) with passive trailing flipper at y=205 mm.")


def create_carrera_30373() -> TrackPart:
    """Carrera Digital 30373 Chicane Set (3-Piece Compound Assembly, 1035.0 mm).

    - Piece A (30373-A, y=0->345): L0 straight at x=49.5; L1 squeezes 148.5->94.5 (45 mm gap).
    - Piece B (30373-B, y=345->690): Straight narrow bottleneck (45 mm lane gap, 144 mm roadbed).
    - Piece C (30373-C, y=690->1035): L0 straight at x=49.5; L1 expands 94.5->148.5 (99 mm gap).
    """
    seg_len = CARRERA_LENGTH_MM  # 345.0 mm
    total_len = seg_len * 3.0  # 1035.0 mm
    l0_x = CARRERA_L0_X  # 49.5 mm
    l1_std_x = CARRERA_L1_X  # 148.5 mm
    l1_pinch_x = l0_x + 45.0  # 94.5 mm (exact 45.0 mm squeeze gap)
    shoulder = 49.5  # yields 198.0 mm standard width and 144.0 mm bottleneck width

    bez_in = CubicBezier(
        p0=Point2D(l1_std_x, 0.0),
        p1=Point2D(l1_std_x, seg_len * 0.5),
        p2=Point2D(l1_pinch_x, seg_len * 0.5),
        p3=Point2D(l1_pinch_x, seg_len),
    )
    mid_line = Line(Point2D(l1_pinch_x, seg_len), Point2D(l1_pinch_x, seg_len * 2.0))
    bez_out = CubicBezier(
        p0=Point2D(l1_pinch_x, seg_len * 2.0),
        p1=Point2D(l1_pinch_x, seg_len * 2.5),
        p2=Point2D(l1_std_x, seg_len * 2.5),
        p3=Point2D(l1_std_x, total_len),
    )

    # Smoothly contoured outer right roadbed edge following +/-49.5 mm normal offset
    n_samples = 12
    right_in_pts = [
        bez_in.point_at(i / n_samples) + (-bez_in.normal_at(i / n_samples)).scale(shoulder)
        for i in range(n_samples + 1)
    ]
    right_out_pts = [
        bez_out.point_at(i / n_samples) + (-bez_out.normal_at(i / n_samples)).scale(shoulder)
        for i in range(n_samples + 1)
    ]
    poly = [
        Point2D(0.0, 0.0),
        *right_in_pts,
        *right_out_pts,
        Point2D(0.0, total_len),
    ]

    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=CARRERA_WIDTH_MM,
        length_mm=total_len,
        thickness_mm=CARRERA_THICKNESS_MM,
        finish=_carrera_finish(),
    )
    port_entry = ConnectionPort(
        "PORT_ENTRY",
        Point2D(CARRERA_WIDTH_MM / 2.0, 0.0),
        Vector2D(0.0, -1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_ENTRY_L0", 0, Point2D(l0_x, 0.0)),
            SlotTerminal("PORT_ENTRY_L1", 1, Point2D(l1_std_x, 0.0)),
        ],
    )
    port_exit = ConnectionPort(
        "PORT_EXIT",
        Point2D(CARRERA_WIDTH_MM / 2.0, total_len),
        Vector2D(0.0, 1.0),
        CARRERA_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_EXIT_L0", 0, Point2D(l0_x, total_len)),
            SlotTerminal("PORT_EXIT_L1", 1, Point2D(l1_std_x, total_len)),
        ],
    )
    profile = _carrera_profile()
    slots = [
        SlotTrack(
            "SLOT_STRAIGHT_L0",
            "PORT_ENTRY_L0",
            "PORT_EXIT_L0",
            Line(Point2D(l0_x, 0.0), Point2D(l0_x, total_len)),
            profile,
            True,
        ),
        SlotTrack(
            "SLOT_CHICANE_L1",
            "PORT_ENTRY_L1",
            "PORT_EXIT_L1",
            CompositeGeometry((bez_in, mid_line, bez_out)),
            profile,
            True,
        ),
    ]
    assembly = AssemblyInfo(
        is_assembly=True,
        sub_components=[
            AssemblyComponent(
                part_number="30373-A",
                name="Entry Squeeze",
                role="entry_squeeze_in",
                dimensions="345.0 mm x 198->144 mm",
            ),
            AssemblyComponent(
                part_number="30373-B",
                name="Mid Bottleneck",
                role="mid_squeeze_straight",
                dimensions="345.0 mm x 144 mm (45 mm gap)",
            ),
            AssemblyComponent(
                part_number="30373-C",
                name="Exit Expansion",
                role="exit_squeeze_out",
                dimensions="345.0 mm x 144->198 mm",
            ),
        ],
        joint_offsets_y=[seg_len, seg_len * 2.0],
    )
    return TrackPart(
        part_number="30373",
        name="Chicane Set (3-Piece Assembly, 1035mm)",
        brand=CARRERA_BRAND,
        scale=CARRERA_SCALE,
        system_type="Digital",
        category="Chicane",
        surface=surface,
        ports=[port_entry, port_exit],
        slots=slots,
        interaction=InteractionLayer(),
        assembly_info=assembly,
        description=(
            "Carrera Digital 124/132 3-piece compound chicane assembly (1035.0 mm total): "
            "30373-A entry squeeze (99->45 mm gap), 30373-B mid bottleneck (45 mm gap), "
            "and 30373-C exit expansion (45->99 mm gap)."
        ),
    )


def create_carrera_30373_a() -> TrackPart:
    """Modular sub-component 30373-A: Entry Squeeze (345.0 mm, 198 -> 144 mm)."""
    seg_len = CARRERA_LENGTH_MM
    l0_x, l1_std_x, l1_pinch_x, shoulder = CARRERA_L0_X, CARRERA_L1_X, 94.5, 49.5
    narrow_w = l1_pinch_x + shoulder  # 144.0 mm
    bez = CubicBezier(Point2D(l1_std_x, 0.0), Point2D(l1_std_x, seg_len * 0.5), Point2D(l1_pinch_x, seg_len * 0.5), Point2D(l1_pinch_x, seg_len))
    right_pts = [bez.point_at(i / 12) + (-bez.normal_at(i / 12)).scale(shoulder) for i in range(13)]
    surface = PartSurface([Point2D(0.0, 0.0), *right_pts, Point2D(0.0, seg_len)], CARRERA_WIDTH_MM, seg_len, CARRERA_THICKNESS_MM, finish=_carrera_finish())
    p_in = ConnectionPort("PORT_ENTRY", Point2D(CARRERA_WIDTH_MM / 2.0, 0.0), Vector2D(0.0, -1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(l0_x, 0.0)), SlotTerminal("PORT_ENTRY_L1", 1, Point2D(l1_std_x, 0.0))])
    p_mid = ConnectionPort("PORT_MID_AB", Point2D(narrow_w / 2.0, seg_len), Vector2D(0.0, 1.0), narrow_w, "both", [SlotTerminal("PORT_MID_AB_L0", 0, Point2D(l0_x, seg_len)), SlotTerminal("PORT_MID_AB_L1", 1, Point2D(l1_pinch_x, seg_len))])
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_STRAIGHT_L0", "PORT_ENTRY_L0", "PORT_MID_AB_L0", Line(Point2D(l0_x, 0.0), Point2D(l0_x, seg_len)), profile, True),
        SlotTrack("SLOT_SQUEEZE_IN_L1", "PORT_ENTRY_L1", "PORT_MID_AB_L1", bez, profile, True),
    ]
    return TrackPart("30373-A", "Chicane Entry Squeeze (30373-A)", CARRERA_BRAND, CARRERA_SCALE, "Digital", "Assembly Sub-Component", surface, [p_in, p_mid], slots, InteractionLayer(), "Section A of Carrera 30373 chicane set (345.0 mm, 99->45 mm lane squeeze).", catalog_sku="30373", subvariant_code="A")


def create_carrera_30373_b() -> TrackPart:
    """Modular sub-component 30373-B: Mid Bottleneck Straight (345.0 mm x 144.0 mm, 45 mm gap)."""
    seg_len = CARRERA_LENGTH_MM
    l0_x, l1_pinch_x, narrow_w = CARRERA_L0_X, 94.5, 144.0
    surface = PartSurface([Point2D(0.0, 0.0), Point2D(narrow_w, 0.0), Point2D(narrow_w, seg_len), Point2D(0.0, seg_len)], narrow_w, seg_len, CARRERA_THICKNESS_MM, finish=_carrera_finish())
    p_in = ConnectionPort("PORT_MID_AB", Point2D(narrow_w / 2.0, 0.0), Vector2D(0.0, -1.0), narrow_w, "both", [SlotTerminal("PORT_MID_AB_L0", 0, Point2D(l0_x, 0.0)), SlotTerminal("PORT_MID_AB_L1", 1, Point2D(l1_pinch_x, 0.0))])
    p_out = ConnectionPort("PORT_MID_BC", Point2D(narrow_w / 2.0, seg_len), Vector2D(0.0, 1.0), narrow_w, "both", [SlotTerminal("PORT_MID_BC_L0", 0, Point2D(l0_x, seg_len)), SlotTerminal("PORT_MID_BC_L1", 1, Point2D(l1_pinch_x, seg_len))])
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_MID_L0", "PORT_MID_AB_L0", "PORT_MID_BC_L0", Line(Point2D(l0_x, 0.0), Point2D(l0_x, seg_len)), profile, True),
        SlotTrack("SLOT_MID_L1", "PORT_MID_AB_L1", "PORT_MID_BC_L1", Line(Point2D(l1_pinch_x, 0.0), Point2D(l1_pinch_x, seg_len)), profile, True),
    ]
    return TrackPart("30373-B", "Chicane Mid Bottleneck (30373-B)", CARRERA_BRAND, CARRERA_SCALE, "Digital", "Assembly Sub-Component", surface, [p_in, p_out], slots, InteractionLayer(), "Section B of Carrera 30373 chicane set (345.0 mm straight bottleneck, 45 mm gap).", catalog_sku="30373", subvariant_code="B")


def create_carrera_30373_c() -> TrackPart:
    """Modular sub-component 30373-C: Exit Expansion (345.0 mm, 144 -> 198 mm)."""
    seg_len = CARRERA_LENGTH_MM
    l0_x, l1_std_x, l1_pinch_x, shoulder = CARRERA_L0_X, CARRERA_L1_X, 94.5, 49.5
    narrow_w = l1_pinch_x + shoulder  # 144.0 mm
    bez = CubicBezier(Point2D(l1_pinch_x, 0.0), Point2D(l1_pinch_x, seg_len * 0.5), Point2D(l1_std_x, seg_len * 0.5), Point2D(l1_std_x, seg_len))
    right_pts = [bez.point_at(i / 12) + (-bez.normal_at(i / 12)).scale(shoulder) for i in range(13)]
    surface = PartSurface([Point2D(0.0, 0.0), *right_pts, Point2D(0.0, seg_len)], CARRERA_WIDTH_MM, seg_len, CARRERA_THICKNESS_MM, finish=_carrera_finish())
    p_mid = ConnectionPort("PORT_MID_BC", Point2D(narrow_w / 2.0, 0.0), Vector2D(0.0, -1.0), narrow_w, "both", [SlotTerminal("PORT_MID_BC_L0", 0, Point2D(l0_x, 0.0)), SlotTerminal("PORT_MID_BC_L1", 1, Point2D(l1_pinch_x, 0.0))])
    p_out = ConnectionPort("PORT_EXIT", Point2D(CARRERA_WIDTH_MM / 2.0, seg_len), Vector2D(0.0, 1.0), CARRERA_WIDTH_MM, "both", [SlotTerminal("PORT_EXIT_L0", 0, Point2D(l0_x, seg_len)), SlotTerminal("PORT_EXIT_L1", 1, Point2D(l1_std_x, seg_len))])
    profile = _carrera_profile()
    slots = [
        SlotTrack("SLOT_STRAIGHT_L0", "PORT_MID_BC_L0", "PORT_EXIT_L0", Line(Point2D(l0_x, 0.0), Point2D(l0_x, seg_len)), profile, True),
        SlotTrack("SLOT_EXPAND_OUT_L1", "PORT_MID_BC_L1", "PORT_EXIT_L1", bez, profile, True),
    ]
    return TrackPart("30373-C", "Chicane Exit Expansion (30373-C)", CARRERA_BRAND, CARRERA_SCALE, "Digital", "Assembly Sub-Component", surface, [p_mid, p_out], slots, InteractionLayer(), "Section C of Carrera 30373 chicane set (345.0 mm, 45->99 mm lane expansion).", catalog_sku="30373", subvariant_code="C")


def get_carrera_parts() -> List[TrackPart]:
    """Return the complete 26-part 1:24 Carrera Digital 124/132/Evolution catalog."""
    return [
        # Straights (4)
        create_carrera_20509(),
        create_carrera_20611(),
        create_carrera_20612(),
        create_carrera_30352(),
        create_carrera_30341(),
        # Concentric Curves C1-C4 (5)
        create_carrera_20571(),
        create_carrera_20577(),
        create_carrera_20572(),
        create_carrera_20573(),
        create_carrera_20578(),
        # High-Banked Curves (4)
        create_carrera_20574(),
        create_carrera_20575(),
        create_carrera_20576(),
        create_carrera_20579(),
        # Specialty (4)
        create_carrera_20517(),
        create_carrera_20587(),
        create_carrera_20516(),
        create_carrera_20613(),
        # Digital Lane Changers & Pit Lane (9)
        create_carrera_30343(),
        create_carrera_30345(),
        create_carrera_30347(),
        create_carrera_30362(),
        create_carrera_30363(),
        create_carrera_30364(),
        create_carrera_30365(),
        create_carrera_30365_a(),
        create_carrera_30365_b(),
        create_carrera_30373(),
        create_carrera_30373_a(),
        create_carrera_30373_b(),
        create_carrera_30373_c(),
        create_carrera_30356_in(),
        create_carrera_30356_out(),
    ]
