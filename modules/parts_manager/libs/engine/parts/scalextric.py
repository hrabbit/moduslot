"""Comprehensive 1:32 Scalextric Sport Track Catalog (28 procedural components).

All Scalextric Sport components adhere to:
  - Scale: 1:32, Thickness: 8.0 mm
  - Track Width: 156.0 mm (dual-lane) or 78.0 mm (single-lane)
  - Lane Spacing: 78.0 mm
  - Slot Profile: width 2.5 mm, depth 7.0 mm, rail inset 10.0 mm, rail width 1.2 mm
  - Concentric Curve Radii (R1-R4 incrementing by 156.0 mm):
      R1: inner=175.0, outer=253.0 (edges 136.0 .. 292.0)
      R2: inner=331.0, outer=409.0 (edges 292.0 .. 448.0)
      R3: inner=487.0, outer=565.0 (edges 448.0 .. 604.0)
      R4: inner=643.0, outer=721.0 (edges 604.0 .. 760.0)
"""

from __future__ import annotations

import math
from typing import List, Optional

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
from slotcar_engine.parts.special import (
    create_scalextric_c8210,
    create_scalextric_c8246_g,
    create_scalextric_c8246_h,
)

SCALEXTRIC_BRAND = "Scalextric"
SCALEXTRIC_SCALE = "1:32"
SCALEXTRIC_WIDTH_MM = 156.0
SCALEXTRIC_SINGLE_WIDTH_MM = 78.0
SCALEXTRIC_LANE_SPACING_MM = 78.0
SCALEXTRIC_THICKNESS_MM = 8.0


def _scalextric_profile() -> SlotProfile:
    return SlotProfile(
        slot_width_mm=2.5,
        slot_depth_mm=7.0,
        rail_inset_mm=10.0,
        rail_width_mm=1.2,
    )


def _scalextric_finish(texture: str = "textured_asphalt") -> SurfaceFinish:
    return SurfaceFinish(
        material="ABS-Polymer",
        color_hex="#1E222A",
        texture=texture,
        grip_coefficient=0.88,
    )


def _make_dual_straight(
    part_number: str,
    name: str,
    length_mm: float,
    category: str = "Straight",
    description: str = "",
    texture: str = "textured_asphalt",
    catalog_sku: Optional[str] = None,
    subvariant_code: Optional[str] = None,
) -> TrackPart:
    half_w = SCALEXTRIC_WIDTH_MM / 2.0  # 78.0 mm
    half_lane = SCALEXTRIC_LANE_SPACING_MM / 2.0  # 39.0 mm
    surface = PartSurface(
        boundary_polygon=[
            Point2D(-half_w, 0.0),
            Point2D(half_w, 0.0),
            Point2D(half_w, length_mm),
            Point2D(-half_w, length_mm),
        ],
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(texture),
    )
    port_a = ConnectionPort(
        "PORT_A",
        Point2D(0.0, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(-half_lane, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(half_lane, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(0.0, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(-half_lane, length_mm), "standard"),
            SlotTerminal("PORT_B_L1", 1, Point2D(half_lane, length_mm), "standard"),
        ],
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, length_mm)), profile, True),
        SlotTrack("SLOT_L1", "PORT_A_L1", "PORT_B_L1", Line(Point2D(half_lane, 0.0), Point2D(half_lane, length_mm)), profile, True),
    ]
    return TrackPart(
        part_number=part_number,
        catalog_sku=catalog_sku,
        subvariant_code=subvariant_code,
        name=name,
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Analogue",
        category=category,
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def _make_single_straight(part_number: str, name: str, length_mm: float, description: str) -> TrackPart:
    w = SCALEXTRIC_SINGLE_WIDTH_MM  # 78.0 mm
    cx = w / 2.0  # 39.0 mm
    surface = PartSurface(
        boundary_polygon=[Point2D(0.0, 0.0), Point2D(w, 0.0), Point2D(w, length_mm), Point2D(0.0, length_mm)],
        width_mm=w,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(cx, 0.0), Vector2D(0.0, -1.0), w, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(cx, 0.0), "standard")])
    port_b = ConnectionPort("PORT_B", Point2D(cx, length_mm), Vector2D(0.0, 1.0), w, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(cx, length_mm), "standard")])
    slots = [SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Line(Point2D(cx, 0.0), Point2D(cx, length_mm)), _scalextric_profile(), True)]
    return TrackPart(
        part_number=part_number,
        name=name,
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Single-Lane Straight",
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def _make_dual_curve(
    part_number: str,
    name: str,
    inner_r: float,
    outer_r: float,
    sweep_deg: float,
    description: str,
    texture: str = "textured_asphalt",
    category: str = "Curve",
    catalog_sku: Optional[str] = None,
    subvariant_code: Optional[str] = None,
    boundary_segments: int = 32,
) -> TrackPart:
    center = Point2D(0.0, 0.0)
    mean_r = 0.5 * (inner_r + outer_r)
    r_in_edge = mean_r - SCALEXTRIC_WIDTH_MM / 2.0
    r_out_edge = mean_r + SCALEXTRIC_WIDTH_MM / 2.0

    poly: List[Point2D] = []
    for i in range(boundary_segments + 1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_out_edge * math.cos(th), r_out_edge * math.sin(th)))
    for i in range(boundary_segments, -1, -1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_in_edge * math.cos(th), r_in_edge * math.sin(th)))

    arc_len = mean_r * abs(math.radians(sweep_deg))
    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=round(arc_len, 3),
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        sweep_angle_deg=sweep_deg,
        finish=_scalextric_finish(texture),
    )

    end_rad = math.radians(sweep_deg)
    cos_e, sin_e = math.cos(end_rad), math.sin(end_rad)
    port_a = ConnectionPort(
        "PORT_A",
        Point2D(mean_r, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_A_L0", 0, Point2D(inner_r, 0.0), "standard"),
            SlotTerminal("PORT_A_L1", 1, Point2D(outer_r, 0.0), "standard"),
        ],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(mean_r * cos_e, mean_r * sin_e),
        Vector2D(-sin_e, cos_e).normalized(),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [
            SlotTerminal("PORT_B_L0", 0, Point2D(inner_r * cos_e, inner_r * sin_e), "standard"),
            SlotTerminal("PORT_B_L1", 1, Point2D(outer_r * cos_e, outer_r * sin_e), "standard"),
        ],
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack("SLOT_INNER", "PORT_A_L0", "PORT_B_L0", Arc(center, inner_r, 0.0, sweep_deg), profile, True),
        SlotTrack("SLOT_OUTER", "PORT_A_L1", "PORT_B_L1", Arc(center, outer_r, 0.0, sweep_deg), profile, True),
    ]
    return TrackPart(
        part_number=part_number,
        catalog_sku=catalog_sku,
        subvariant_code=subvariant_code,
        name=name,
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Analogue",
        category=category,
        description=description,
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


# ---------------------------------------------------------------------------
# 3.1 Scalextric Straights (9 parts)
# ---------------------------------------------------------------------------

def create_scalextric_c8205() -> TrackPart:
    return _make_dual_straight("C8205", "Standard Straight 350mm", 350.0, description="Scalextric Sport 1:32 standard dual-lane straight (350.0 mm).")

def create_scalextric_c8207() -> TrackPart:
    return _make_dual_straight("C8207", "Half Straight 175mm", 175.0, description="Scalextric Sport 1:32 half-module straight (175.0 mm).")

def create_scalextric_c8200() -> TrackPart:
    return _make_dual_straight("C8200", "Quarter Straight 87.5mm", 87.5, description="Scalextric Sport 1:32 quarter-module straight (87.5 mm).")

def create_scalextric_c8236() -> TrackPart:
    return _make_dual_straight(
        "C8236 (T)",
        "Short Straight 78mm",
        78.0,
        catalog_sku="C8236",
        subvariant_code="T",
        description="Scalextric Sport 1:32 short straight (78.0 mm = exact lane pitch, stamped 'T').",
    )

def create_scalextric_c8505() -> TrackPart:
    return _make_dual_straight(
        "C8505 (SA)",
        "Extra Long Straight 584mm",
        584.0,
        catalog_sku="C8505",
        subvariant_code="SA",
        description="Scalextric Sport 1:32 extra-long straight (584.0 mm = C8205 + 3x C8236, stamped 'SA').",
    )

def create_scalextric_c8241() -> TrackPart:
    return _make_dual_straight(
        "C8241",
        "Start / Finish Grid Straight 350mm",
        350.0,
        category="Start/Finish",
        texture="asphalt_start_finish_grid",
        description="Scalextric Sport 1:32 start/finish grid straight (350.0 mm) with chequered grid markings.",
    )

def create_scalextric_c8222() -> TrackPart:
    return _make_dual_straight(
        "C8222",
        "Analogue Powerbase Straight 350mm",
        350.0,
        category="Powerbase",
        description="Scalextric Sport 1:32 analogue powerbase straight (350.0 mm) with twin 3.5mm controller jacks and DC power socket.",
    )

def create_scalextric_c8435() -> TrackPart:
    """C8435 Scalextric ARC PRO Digital Powerbase Straight (350.0 mm) with optical lap sensors."""
    part = _make_dual_straight(
        "C8435",
        "ARC PRO Digital Powerbase Straight 350mm",
        350.0,
        category="Powerbase",
        texture="asphalt_start_finish_grid",
        description="Scalextric Digital 1:32 ARC PRO wireless app-based powerbase straight (350.0 mm) with twin optical start/finish sensors.",
    )
    part.system_type = "Digital"
    part.interaction = InteractionLayer(
        sensors=[
            TrackSensor("SENS_OPT_SF_L0", "ir_optical", Point2D(-39.0, 175.0), "SLOT_L0"),
            TrackSensor("SENS_OPT_SF_L1", "ir_optical", Point2D(39.0, 175.0), "SLOT_L1"),
        ],
        switches=[],
    )
    return part

def create_scalextric_c7016() -> TrackPart:
    w = SCALEXTRIC_SINGLE_WIDTH_MM  # 78.0 mm
    cx = w / 2.0  # 39.0 mm
    length_mm = 175.0
    surface = PartSurface(
        boundary_polygon=[Point2D(0.0, 0.0), Point2D(w, 0.0), Point2D(w, length_mm), Point2D(0.0, length_mm)],
        width_mm=w,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(cx, 0.0), Vector2D(0.0, -1.0), w, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(cx, 0.0), "standard")])
    port_b = ConnectionPort("PORT_B", Point2D(cx, length_mm), Vector2D(0.0, 1.0), w, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(cx, length_mm), "standard")])
    slots = [SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Line(Point2D(cx, 0.0), Point2D(cx, length_mm)), _scalextric_profile(), True)]
    return TrackPart(
        part_number="C7016 (CC)",
        catalog_sku="C7016",
        subvariant_code="CC",
        name="Single-Lane Half Straight 175mm",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Single-Lane Straight",
        description="Scalextric Sport Digital 1:32 single-lane half straight (175.0 mm x 78.0 mm, stamped 'CC').",
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )

def create_scalextric_c7018() -> TrackPart:
    return _make_dual_straight(
        "C7018 (D)",
        "Grid Start Line Half Straight 175mm",
        175.0,
        category="Start/Finish",
        texture="asphalt_start_finish_grid",
        catalog_sku="C7018",
        subvariant_code="D",
        description="Scalextric Sport 1:32 grid start line half straight (175.0 mm x 156.0 mm, stamped 'D').",
    )


# ---------------------------------------------------------------------------
# 3.2 Scalextric Concentric Radial Curves R1-R4 (9 parts)
# ---------------------------------------------------------------------------

def create_scalextric_c8201() -> TrackPart:
    return _make_dual_curve(
        "C8201 (J)",
        "Hairpin Curve 90° (R1)",
        175.0,
        253.0,
        90.0,
        "Scalextric Sport 1:32 hairpin 90-degree R1 curve (R_in=175.0, R_out=253.0 mm, stamped 'J') with rumble strip borders.",
        texture="asphalt_rumble_strip",
        category="Hairpin",
        catalog_sku="C8201",
        subvariant_code="J",
    )

def create_scalextric_c8202() -> TrackPart:
    return _make_dual_curve(
        "C8202 (K)",
        "Radius 1 Curve 45°",
        175.0,
        253.0,
        45.0,
        "Scalextric Sport 1:32 R1 45-degree curve (R_in=175.0, R_out=253.0 mm, stamped 'K').",
        catalog_sku="C8202",
        subvariant_code="K",
    )

def create_scalextric_c8278() -> TrackPart:
    return _make_dual_curve(
        "C8278 (V)",
        "Radius 1 Curve 22.5°",
        175.0,
        253.0,
        22.5,
        "Scalextric Sport 1:32 R1 22.5-degree half-curve (R_in=175.0, R_out=253.0 mm, stamped 'V').",
        catalog_sku="C8278",
        subvariant_code="V",
    )

def create_scalextric_c8206() -> TrackPart:
    return _make_dual_curve(
        "C8206 (C)",
        "Radius 2 Curve 45°",
        331.0,
        409.0,
        45.0,
        "Scalextric Sport 1:32 standard R2 45-degree curve (R_in=331.0, R_out=409.0 mm, stamped 'C').",
        catalog_sku="C8206",
        subvariant_code="C",
    )

def create_scalextric_c8203() -> TrackPart:
    return _make_dual_curve(
        "C8203 (E)",
        "Radius 2 Curve 22.5°",
        331.0,
        409.0,
        22.5,
        "Scalextric Sport 1:32 R2 22.5-degree half-curve (R_in=331.0, R_out=409.0 mm, stamped 'E').",
        catalog_sku="C8203",
        subvariant_code="E",
    )

def create_scalextric_c8234() -> TrackPart:
    return _make_dual_curve(
        "C8234 (U)",
        "Radius 2 Banked Curve 45°",
        331.0,
        409.0,
        45.0,
        "Scalextric Sport 1:32 R2 45-degree banked curve (R_in=331.0, R_out=409.0 mm, stamped 'U').",
        category="Banked Curve",
        catalog_sku="C8234",
        subvariant_code="U",
    )

def create_scalextric_c8204() -> TrackPart:
    return _make_dual_curve(
        "C8204 (N)",
        "Radius 3 Curve 22.5°",
        487.0,
        565.0,
        22.5,
        "Scalextric Sport 1:32 R3 22.5-degree curve (R_in=487.0, R_out=565.0 mm, stamped 'N').",
        catalog_sku="C8204",
        subvariant_code="N",
    )

def create_scalextric_c8235() -> TrackPart:
    return _make_dual_curve(
        "C8235 (S)",
        "Radius 4 Curve 22.5°",
        643.0,
        721.0,
        22.5,
        "Scalextric Sport 1:32 R4 22.5-degree outer curve (R_in=643.0, R_out=721.0 mm, stamped 'S').",
        catalog_sku="C8235",
        subvariant_code="S",
    )

def create_scalextric_c7017() -> TrackPart:
    """C7017 Single-Lane Curve 22.5 deg (width 78.0 mm, centerline radius 565.0 mm matching R3 outer)."""
    center = Point2D(0.0, 0.0)
    r_slot = 565.0
    sweep = 22.5
    r_in = r_slot - SCALEXTRIC_SINGLE_WIDTH_MM / 2.0  # 526.0 mm
    r_out = r_slot + SCALEXTRIC_SINGLE_WIDTH_MM / 2.0  # 604.0 mm
    segs = 24
    poly: List[Point2D] = []
    for i in range(segs + 1):
        th = math.radians(sweep * i / segs)
        poly.append(Point2D(r_out * math.cos(th), r_out * math.sin(th)))
    for i in range(segs, -1, -1):
        th = math.radians(sweep * i / segs)
        poly.append(Point2D(r_in * math.cos(th), r_in * math.sin(th)))
    end_rad = math.radians(sweep)
    cos_e, sin_e = math.cos(end_rad), math.sin(end_rad)
    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=SCALEXTRIC_SINGLE_WIDTH_MM,
        length_mm=round(r_slot * end_rad, 3),
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        sweep_angle_deg=sweep,
        finish=_scalextric_finish(),
    )
    port_a = ConnectionPort("PORT_A", Point2D(r_slot, 0.0), Vector2D(0.0, -1.0), SCALEXTRIC_SINGLE_WIDTH_MM, "both", [SlotTerminal("PORT_A_L0", 0, Point2D(r_slot, 0.0), "standard")])
    port_b = ConnectionPort("PORT_B", Point2D(r_slot * cos_e, r_slot * sin_e), Vector2D(-sin_e, cos_e).normalized(), SCALEXTRIC_SINGLE_WIDTH_MM, "both", [SlotTerminal("PORT_B_L0", 0, Point2D(r_slot * cos_e, r_slot * sin_e), "standard")])
    slots = [SlotTrack("SLOT_L0", "PORT_A_L0", "PORT_B_L0", Arc(center, r_slot, 0.0, sweep), _scalextric_profile(), True)]
    return TrackPart(
        part_number="C7017",
        name="Single-Lane Curve R3 22.5°",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Single-Lane Curve",
        description="Scalextric Sport Digital 1:32 single-lane 22.5-degree curve (R=565.0 mm, width 78.0 mm).",
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


# ---------------------------------------------------------------------------
# 3.3 Specialty, Hairpin & Chicane Sections (C8209, C8201 A/B; C8210 & C8246 G/H imported)
# ---------------------------------------------------------------------------

def create_scalextric_c8209() -> TrackPart:
    """C8209 Analogue Crossover Straight (350.0 mm x 156.0 mm) inverting Lane 0 <-> Lane 1 at (0, 175)."""
    length_mm = 350.0
    half_w = SCALEXTRIC_WIDTH_MM / 2.0
    half_lane = 39.0
    surface = PartSurface(
        boundary_polygon=[Point2D(-half_w, 0.0), Point2D(half_w, 0.0), Point2D(half_w, length_mm), Point2D(-half_w, length_mm)],
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_a = ConnectionPort(
        "PORT_A",
        Point2D(0.0, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_A_L0", 0, Point2D(-half_lane, 0.0)), SlotTerminal("PORT_A_L1", 1, Point2D(half_lane, 0.0))],
    )
    port_b = ConnectionPort(
        "PORT_B",
        Point2D(0.0, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_B_L0", 0, Point2D(-half_lane, length_mm)), SlotTerminal("PORT_B_L1", 1, Point2D(half_lane, length_mm))],
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack(
            "SLOT_CROSS_0_TO_1",
            "PORT_A_L0",
            "PORT_B_L1",
            CubicBezier(Point2D(-half_lane, 0.0), Point2D(-half_lane, 140.0), Point2D(half_lane, 210.0), Point2D(half_lane, length_mm)),
            profile,
            True,
        ),
        SlotTrack(
            "SLOT_CROSS_1_TO_0",
            "PORT_A_L1",
            "PORT_B_L0",
            CubicBezier(Point2D(half_lane, 0.0), Point2D(half_lane, 140.0), Point2D(-half_lane, 210.0), Point2D(-half_lane, length_mm)),
            profile,
            True,
        ),
    ]
    return TrackPart(
        part_number="C8209",
        name="Analogue Crossover Straight 350mm",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Analogue",
        category="Crossover",
        description="Scalextric Sport 1:32 analogue crossover straight (350.0 mm) swapping Lane 0 and Lane 1 at (0, 175.0 mm).",
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=InteractionLayer(),
    )


def create_scalextric_c8201_a() -> TrackPart:
    return _make_dual_curve(
        "C8201 (A)",
        "Hairpin Curve Entry 90° (R1)",
        175.0,
        253.0,
        90.0,
        "Scalextric Sport 1:32 hairpin 90-degree entry section (A) with integrated rumble strip borders.",
        texture="asphalt_rumble_strip",
        category="Hairpin",
        catalog_sku="C8201",
        subvariant_code="A",
    )


def create_scalextric_c8201_b() -> TrackPart:
    return _make_dual_curve(
        "C8201 (B)",
        "Hairpin Curve Exit 90° (R1)",
        175.0,
        253.0,
        90.0,
        "Scalextric Sport 1:32 hairpin 90-degree exit section (B) pairing with C8201 (A) into a 180-degree hairpin.",
        texture="asphalt_rumble_strip",
        category="Hairpin",
        catalog_sku="C8201",
        subvariant_code="B",
    )


# ---------------------------------------------------------------------------
# 3.4 Scalextric Digital Track (6 parts: C7036, C7014 CA/CB, C7015 CA/CB, C7007)
# ---------------------------------------------------------------------------

def create_scalextric_c7036() -> TrackPart:
    """C7036 Digital Double Lane Changer (525.0 mm x 156.0 mm, 2 IR sensors at y=80, 2 flippers at y=150)."""
    length_mm = 525.0
    half_w = SCALEXTRIC_WIDTH_MM / 2.0
    half_lane = 39.0
    sensor_y = 80.0
    flipper_y = 150.0
    mid_y = 0.5 * (flipper_y + length_mm)  # 337.5 mm

    surface = PartSurface(
        boundary_polygon=[Point2D(-half_w, 0.0), Point2D(half_w, 0.0), Point2D(half_w, length_mm), Point2D(-half_w, length_mm)],
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_a = ConnectionPort(
        "PORT_ENTRY",
        Point2D(0.0, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(-half_lane, 0.0)), SlotTerminal("PORT_ENTRY_L1", 1, Point2D(half_lane, 0.0))],
        direction="entry",
    )
    port_b = ConnectionPort(
        "PORT_EXIT",
        Point2D(0.0, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_EXIT_L0", 0, Point2D(-half_lane, length_mm)), SlotTerminal("PORT_EXIT_L1", 1, Point2D(half_lane, length_mm))],
        direction="exit",
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack("SLOT_MAIN_L0", "PORT_ENTRY_L0", "PORT_EXIT_L0", Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, length_mm)), profile, False),
        SlotTrack("SLOT_MAIN_L1", "PORT_ENTRY_L1", "PORT_EXIT_L1", Line(Point2D(half_lane, 0.0), Point2D(half_lane, length_mm)), profile, False),
        SlotTrack(
            "SLOT_CHANGE_0_TO_1",
            "PORT_ENTRY_L0",
            "PORT_EXIT_L1",
            CompositeGeometry(
                segments=(
                    Line(Point2D(-half_lane, 0.0), Point2D(-half_lane, flipper_y)),
                    CubicBezier(Point2D(-half_lane, flipper_y), Point2D(-half_lane, mid_y), Point2D(half_lane, mid_y), Point2D(half_lane, length_mm)),
                )
            ),
            profile,
            False,
        ),
        SlotTrack(
            "SLOT_CHANGE_1_TO_0",
            "PORT_ENTRY_L1",
            "PORT_EXIT_L0",
            CompositeGeometry(
                segments=(
                    Line(Point2D(half_lane, 0.0), Point2D(half_lane, flipper_y)),
                    CubicBezier(Point2D(half_lane, flipper_y), Point2D(half_lane, mid_y), Point2D(-half_lane, mid_y), Point2D(-half_lane, length_mm)),
                )
            ),
            profile,
            False,
        ),
    ]
    interaction = InteractionLayer(
        sensors=[
            TrackSensor("SENS_IR_L0", "ir_optical", Point2D(-half_lane, sensor_y), "SLOT_MAIN_L0"),
            TrackSensor("SENS_IR_L1", "ir_optical", Point2D(half_lane, sensor_y), "SLOT_MAIN_L1"),
        ],
        switches=[
            TrackSwitch(
                "SW_FLIPPER_L0",
                Point2D(-half_lane, flipper_y),
                "SLOT_MAIN_L0",
                [SwitchBranch("straight", "SLOT_MAIN_L0"), SwitchBranch("change_right", "SLOT_CHANGE_0_TO_1")],
                trigger_sensor_id="SENS_IR_L0",
                actuation_type="solenoid",
            ),
            TrackSwitch(
                "SW_FLIPPER_L1",
                Point2D(half_lane, flipper_y),
                "SLOT_MAIN_L1",
                [SwitchBranch("straight", "SLOT_MAIN_L1"), SwitchBranch("change_left", "SLOT_CHANGE_1_TO_0")],
                trigger_sensor_id="SENS_IR_L1",
                actuation_type="solenoid",
            ),
        ],
    )
    return TrackPart(
        part_number="C7036",
        name="Digital Double Lane Changer (X-Changer)",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Digital Lane Changer",
        description="Scalextric Digital 1:32 double lane changer (525.0 mm) with 2 IR sensors (y=80) and 2 bi-stable solenoid flippers (y=150).",
        surface=surface,
        ports=[port_a, port_b],
        slots=slots,
        interaction=interaction,
    )


def _make_scalextric_pit_in(side: str) -> TrackPart:
    """C7014 (CA) Left or C7014 (CB) Right Digital Pit Entry Diverger (725.0 mm, strict 1:2 split).

    Topology:
      - Entry: 1 port (PORT_ENTRY, 78.0 mm) with 1 terminal at (39.0, 0.0)
      - Exit: 2 ports (PORT_MAIN_EXIT at x=39.0, PORT_PIT_EXIT at x=-39.0 or +117.0) -> 2 exit terminals
      - Total Terminals: 3 (1 entry, 2 exit); Total Slots: 2 (SLOT_THROUGH, SLOT_DIVERT)
      - Boundary polygon smoothly contoured along the diverging CubicBezier at +/-39.0 mm normal offset.
    """
    length_mm = 725.0
    sensor_y = 120.0
    flipper_y = 200.0
    mid_y = 0.5 * (flipper_y + length_mm)  # 462.5 mm
    is_left = side == "left"
    code = "CA" if is_left else "CB"
    title_side = "Left" if is_left else "Right"

    through_x = 39.0
    pit_x = -39.0 if is_left else 117.0
    divert_bezier = CubicBezier(
        p0=Point2D(through_x, flipper_y),
        p1=Point2D(through_x, mid_y),
        p2=Point2D(pit_x, mid_y),
        p3=Point2D(pit_x, length_mm),
    )

    # Smoothly contoured roadbed polygon (16 normal-offset samples along the CubicBezier)
    n_samples = 16
    if is_left:
        # Left outer edge follows +normal * 39.0 (left of upward curve) from (0, 200) -> (-78, 725)
        contour_pts = [
            divert_bezier.point_at(i / n_samples) + divert_bezier.normal_at(i / n_samples).scale(39.0)
            for i in range(n_samples + 1)
        ]
        poly = [
            Point2D(0.0, 0.0),
            Point2D(78.0, 0.0),
            Point2D(78.0, length_mm),
            *reversed(contour_pts),
        ]
    else:
        # Right outer edge follows -normal * 39.0 (right of upward curve) from (78, 200) -> (156, 725)
        contour_pts = [
            divert_bezier.point_at(i / n_samples) + (-divert_bezier.normal_at(i / n_samples)).scale(39.0)
            for i in range(n_samples + 1)
        ]
        poly = [
            Point2D(0.0, 0.0),
            Point2D(78.0, 0.0),
            *contour_pts,
            Point2D(0.0, length_mm),
        ]

    surface = PartSurface(
        poly,
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_entry = ConnectionPort(
        "PORT_ENTRY",
        Point2D(through_x, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_ENTRY_L0", 0, Point2D(through_x, 0.0))],
        direction="entry",
    )
    port_main = ConnectionPort(
        "PORT_MAIN_EXIT",
        Point2D(through_x, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_MAIN_EXIT_L0", 0, Point2D(through_x, length_mm))],
        direction="exit",
    )
    port_pit = ConnectionPort(
        "PORT_PIT_EXIT",
        Point2D(pit_x, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_PIT_EXIT_L0", 0, Point2D(pit_x, length_mm))],
        direction="exit",
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack(
            "SLOT_THROUGH",
            "PORT_ENTRY_L0",
            "PORT_MAIN_EXIT_L0",
            Line(Point2D(through_x, 0.0), Point2D(through_x, length_mm)),
            profile,
            False,
        ),
        SlotTrack(
            "SLOT_DIVERT",
            "PORT_ENTRY_L0",
            "PORT_PIT_EXIT_L0",
            CompositeGeometry(
                segments=(
                    Line(Point2D(through_x, 0.0), Point2D(through_x, flipper_y)),
                    divert_bezier,
                )
            ),
            profile,
            False,
        ),
    ]
    interaction = InteractionLayer(
        sensors=[TrackSensor("SENS_IR_PIT_IN", "ir_optical", Point2D(through_x, sensor_y), "SLOT_THROUGH")],
        switches=[
            TrackSwitch(
                "SW_PIT_FLIPPER",
                Point2D(through_x, flipper_y),
                "SLOT_THROUGH",
                [SwitchBranch("straight", "SLOT_THROUGH"), SwitchBranch("divert", "SLOT_DIVERT")],
                trigger_sensor_id="SENS_IR_PIT_IN",
                actuation_type="solenoid",
            )
        ],
    )
    return TrackPart(
        part_number=f"C7014 ({code})",
        catalog_sku="C7014",
        subvariant_code=code,
        name=f"Digital Pit Lane Diverge {title_side} (1:2 Split)",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Digital Pit",
        description=(
            f"Scalextric Digital 1:32 {title_side.lower()}-hand 1:2 pit entry diverger "
            "(725.0 mm, 78->156 mm smoothly contoured roadbed) with IR sensor and solenoid flipper."
        ),
        surface=surface,
        ports=[port_entry, port_main, port_pit],
        slots=slots,
        interaction=interaction,
    )


def _make_scalextric_pit_out(side: str) -> TrackPart:
    """C7015 (CA) Left or C7015 (CB) Right Digital Pit Exit Merger (725.0 mm, strict 2:1 merge).

    Topology:
      - Entry: 2 ports (PORT_MAIN_ENTRY at x=39.0, PORT_PIT_ENTRY at x=-39.0 or +117.0) -> 2 entry terminals
      - Exit: 1 port (PORT_EXIT, 78.0 mm) with 1 terminal at (39.0, 725.0)
      - Total Terminals: 3 (2 entry, 1 exit); Total Slots: 2 (SLOT_THROUGH, SLOT_MERGE)
      - Boundary polygon smoothly contoured along the merging CubicBezier at +/-39.0 mm normal offset.
    """
    length_mm = 725.0
    merge_y = 525.0
    mid_y = 0.5 * merge_y  # 262.5 mm
    is_left = side == "left"
    code = "CA" if is_left else "CB"
    title_side = "Left" if is_left else "Right"

    through_x = 39.0
    pit_x = -39.0 if is_left else 117.0
    merge_bezier = CubicBezier(
        p0=Point2D(pit_x, 0.0),
        p1=Point2D(pit_x, mid_y),
        p2=Point2D(through_x, mid_y),
        p3=Point2D(through_x, merge_y),
    )

    # Smoothly contoured roadbed polygon (16 normal-offset samples along the CubicBezier)
    n_samples = 16
    if is_left:
        # Left outer edge follows +normal * 39.0 from (-78, 0) -> (0, 525), then straight to (0, 725)
        contour_pts = [
            merge_bezier.point_at(i / n_samples) + merge_bezier.normal_at(i / n_samples).scale(39.0)
            for i in range(n_samples + 1)
        ]
        poly = [
            Point2D(78.0, 0.0),
            Point2D(78.0, length_mm),
            Point2D(0.0, length_mm),
            *reversed(contour_pts),
        ]
    else:
        # Right outer edge follows -normal * 39.0 from (156, 0) -> (78, 525), then straight to (78, 725)
        contour_pts = [
            merge_bezier.point_at(i / n_samples) + (-merge_bezier.normal_at(i / n_samples)).scale(39.0)
            for i in range(n_samples + 1)
        ]
        poly = [
            Point2D(0.0, 0.0),
            *contour_pts,
            Point2D(78.0, length_mm),
            Point2D(0.0, length_mm),
        ]

    surface = PartSurface(
        poly,
        width_mm=SCALEXTRIC_WIDTH_MM,
        length_mm=length_mm,
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        finish=_scalextric_finish(),
    )
    port_main = ConnectionPort(
        "PORT_MAIN_ENTRY",
        Point2D(through_x, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_MAIN_ENTRY_L0", 0, Point2D(through_x, 0.0))],
        direction="entry",
    )
    port_pit = ConnectionPort(
        "PORT_PIT_ENTRY",
        Point2D(pit_x, 0.0),
        Vector2D(0.0, -1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_PIT_ENTRY_L0", 0, Point2D(pit_x, 0.0))],
        direction="entry",
    )
    port_exit = ConnectionPort(
        "PORT_EXIT",
        Point2D(through_x, length_mm),
        Vector2D(0.0, 1.0),
        SCALEXTRIC_SINGLE_WIDTH_MM,
        "both",
        [SlotTerminal("PORT_EXIT_L0", 0, Point2D(through_x, length_mm))],
        direction="exit",
    )
    profile = _scalextric_profile()
    slots = [
        SlotTrack(
            "SLOT_THROUGH",
            "PORT_MAIN_ENTRY_L0",
            "PORT_EXIT_L0",
            Line(Point2D(through_x, 0.0), Point2D(through_x, length_mm)),
            profile,
            False,
        ),
        SlotTrack(
            "SLOT_MERGE",
            "PORT_PIT_ENTRY_L0",
            "PORT_EXIT_L0",
            CompositeGeometry(
                segments=(
                    merge_bezier,
                    Line(Point2D(through_x, merge_y), Point2D(through_x, length_mm)),
                )
            ),
            profile,
            False,
        ),
    ]
    interaction = InteractionLayer(
        sensors=[],
        switches=[
            TrackSwitch(
                "SW_PIT_MERGE_FLIPPER",
                Point2D(through_x, merge_y),
                "SLOT_THROUGH",
                [SwitchBranch("main", "SLOT_THROUGH"), SwitchBranch("merge", "SLOT_MERGE")],
                trigger_sensor_id=None,
                actuation_type="spring",
            )
        ],
    )
    return TrackPart(
        part_number=f"C7015 ({code})",
        catalog_sku="C7015",
        subvariant_code=code,
        name=f"Digital Pit Lane Merge {title_side} (2:1 Merge)",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Digital",
        category="Digital Pit",
        description=(
            f"Scalextric Digital 1:32 {title_side.lower()}-hand 2:1 pit exit merger "
            "(725.0 mm, 156->78 mm smoothly contoured roadbed) with passive spring trailing flipper."
        ),
        surface=surface,
        ports=[port_main, port_pit, port_exit],
        slots=slots,
        interaction=interaction,
    )


def create_scalextric_c7014_ca() -> TrackPart:
    return _make_scalextric_pit_in("left")

def create_scalextric_c7014_cb() -> TrackPart:
    return _make_scalextric_pit_in("right")

def create_scalextric_c7015_ca() -> TrackPart:
    return _make_scalextric_pit_out("left")

def create_scalextric_c7015_cb() -> TrackPart:
    return _make_scalextric_pit_out("right")


def create_scalextric_c7007() -> TrackPart:
    """C7007 Digital Curved Lane Changer (R2 90 deg, inner R=331.0, outer R=409.0)."""
    inner_r = 331.0
    outer_r = 409.0
    sweep = 90.0
    base = _make_dual_curve(
        "C7007",
        "Digital Curved Lane Changer (R2 90°)",
        inner_r,
        outer_r,
        sweep,
        "Scalextric Digital 1:32 R2 90-degree curved lane changer bridging inner (R=331) to outer (R=409) lane.",
        category="Digital Lane Changer",
    )
    base.system_type = "Digital"
    base.ports[0].port_id = "PORT_ENTRY"
    base.ports[0].direction = "entry"
    base.ports[1].port_id = "PORT_EXIT"
    base.ports[1].direction = "exit"
    for s in base.slots:
        s.bidirectional = False

    # Curved S-turnout bridging PORT_A_L0 (331, 0) -> PORT_B_L1 (0, 409)
    # Using kappa ~ 0.5522847 for circular-tangent Cubic Bezier matching (0, 1) at 0 deg and (-1, 0) at 90 deg
    kappa = 0.55228475
    turnout = SlotTrack(
        slot_id="SLOT_CURVE_CHANGE_IN_TO_OUT",
        start_terminal_id="PORT_A_L0",
        end_terminal_id="PORT_B_L1",
        geometry=CubicBezier(
            p0=Point2D(inner_r, 0.0),
            p1=Point2D(inner_r, inner_r * kappa),
            p2=Point2D(outer_r * kappa, outer_r),
            p3=Point2D(0.0, outer_r),
        ),
        profile=_scalextric_profile(),
        bidirectional=False,
    )
    base.slots.append(turnout)

    # IR sensor at 10 deg (y = 57.5 mm) < solenoid flipper pivot at 20 deg (y = 113.2 mm)
    th_s = math.radians(10.0)
    th_f = math.radians(20.0)
    base.interaction = InteractionLayer(
        sensors=[
            TrackSensor(
                "SENS_IR_CURVE_IN",
                "ir_optical",
                Point2D(inner_r * math.cos(th_s), inner_r * math.sin(th_s)),
                "SLOT_INNER",
            )
        ],
        switches=[
            TrackSwitch(
                "SW_CURVE_FLIPPER",
                Point2D(inner_r * math.cos(th_f), inner_r * math.sin(th_f)),
                "SLOT_INNER",
                [
                    SwitchBranch("stay_inner", "SLOT_INNER"),
                    SwitchBranch("change_outer", "SLOT_CURVE_CHANGE_IN_TO_OUT"),
                ],
                trigger_sensor_id="SENS_IR_CURVE_IN",
                actuation_type="solenoid",
            )
        ],
    )
    return base


def create_scalextric_c8228() -> TrackPart:
    """Scalextric Sport Outer Curve Track Border R2 45° (C8228, stamped 'BD')."""
    r_in_edge = 448.0   # Matches outer edge of R2 curve (C8206)
    r_out_edge = 493.0  # 45.0 mm drift shoulder border
    sweep_deg = 45.0
    boundary_segments = 24
    poly: List[Point2D] = []
    for i in range(boundary_segments + 1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_out_edge * math.cos(th), r_out_edge * math.sin(th)))
    for i in range(boundary_segments, -1, -1):
        th = math.radians(sweep_deg * i / boundary_segments)
        poly.append(Point2D(r_in_edge * math.cos(th), r_in_edge * math.sin(th)))

    mean_r = 0.5 * (r_in_edge + r_out_edge)
    arc_len = mean_r * math.radians(sweep_deg)
    surface = PartSurface(
        boundary_polygon=poly,
        width_mm=r_out_edge - r_in_edge,
        length_mm=round(arc_len, 3),
        thickness_mm=SCALEXTRIC_THICKNESS_MM,
        sweep_angle_deg=sweep_deg,
        finish=SurfaceFinish(
            material="ABS-Polymer",
            color_hex="#2B303A",
            texture="red_white_rumble_border",
            grip_coefficient=0.75,
        ),
    )
    return TrackPart(
        part_number="C8228 (BD)",
        catalog_sku="C8228",
        subvariant_code="BD",
        name="Outer Curve Border R2 45°",
        brand=SCALEXTRIC_BRAND,
        scale=SCALEXTRIC_SCALE,
        system_type="Analogue",
        category="Border",
        description=(
            "Scalextric Sport 1:32 Radius 2 45-degree outer track drift border "
            "(R_in=448.0, R_out=493.0 mm, 45.0 mm shoulder width, stamped 'BD')."
        ),
        surface=surface,
        ports=[],
        slots=[],
        interaction=InteractionLayer(),
    )


def get_scalextric_parts() -> List[TrackPart]:
    """Return the complete 1:32 Scalextric Sport catalog."""
    return [
        # Straights (10)
        create_scalextric_c8205(),
        create_scalextric_c8207(),
        create_scalextric_c8200(),
        create_scalextric_c8236(),
        create_scalextric_c8505(),
        create_scalextric_c8241(),
        create_scalextric_c8222(),
        create_scalextric_c8435(),
        create_scalextric_c7016(),
        create_scalextric_c7018(),
        # Concentric Curves R1-R4 & Hairpin (9)
        create_scalextric_c8201(),
        create_scalextric_c8202(),
        create_scalextric_c8278(),
        create_scalextric_c8206(),
        create_scalextric_c8203(),
        create_scalextric_c8234(),
        create_scalextric_c8204(),
        create_scalextric_c8235(),
        create_scalextric_c7017(),
        # Specialty & Chicanes (4)
        create_scalextric_c8210(),
        create_scalextric_c8209(),
        create_scalextric_c8246_g(),
        create_scalextric_c8246_h(),
        # Digital & Pit Lane Units (6)
        create_scalextric_c7036(),
        create_scalextric_c7014_ca(),
        create_scalextric_c7014_cb(),
        create_scalextric_c7015_ca(),
        create_scalextric_c7015_cb(),
        create_scalextric_c7007(),
        # Track Borders (1)
        create_scalextric_c8228(),
    ]
