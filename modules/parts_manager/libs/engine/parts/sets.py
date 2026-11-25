"""Tier 3: Commercial Boxed Track Set Catalog (Scalextric C1374, Carrera 30018)."""

from __future__ import annotations

from typing import List

from slotcar_engine.core.schema import (
    CircuitConnection,
    CircuitLayout,
    PackagingMetadata,
    SetInventoryItem,
    TrackSet,
)


def create_scalextric_c1374() -> TrackSet:
    """Scalextric ARC PRO Platinum GT Set (C1374) — 1:32 Digital GT Circuit."""
    # Canonical closed-loop connection graph utilizing all 25 track pieces in the BOM:
    # Half 1 straights: C8435 (350) + C7036 (525) + 2x C8205 (700) = 1575 mm
    # Half 1 S-bend:    C8206 CCW (+45), C8206 CW (-45), C8203 CW (-22.5), C8203 CCW (+22.5)
    # Right hairpin:    4x C8206 CCW (+180)
    # Half 2 straights: C7036 (525) + 2x C8205 (700) + 2x C8207 (350) = 1575 mm
    # Half 2 S-bend:    C8206 CCW (+45), C8206 CW (-45), C8203 CW (-22.5), C8203 CCW (+22.5)
    # Left hairpin:     4x C8206 CCW (+180)
    c1374_connections = [
        CircuitConnection("C8435", "PORT_A", "PORT_B", "PB_01"),
        CircuitConnection("C7036", "PORT_ENTRY", "PORT_EXIT", "DLC_01"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "CH_01"),
        CircuitConnection("C8206 (C)", "PORT_B", "PORT_A", "CH_02"),
        CircuitConnection("C8203 (E)", "PORT_B", "PORT_A", "CH_03"),
        CircuitConnection("C8203 (E)", "PORT_A", "PORT_B", "CH_04"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_03"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_04"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_01"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_03"),
        CircuitConnection("C7036", "PORT_ENTRY", "PORT_EXIT", "DLC_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "CH_05"),
        CircuitConnection("C8206 (C)", "PORT_B", "PORT_A", "CH_06"),
        CircuitConnection("C8203 (E)", "PORT_B", "PORT_A", "CH_07"),
        CircuitConnection("C8203 (E)", "PORT_A", "PORT_B", "CH_08"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_04"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_03"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_04"),
    ]

    return TrackSet(
        set_number="C1374",
        name="ARC PRO Platinum GT Set",
        brand="Scalextric",
        scale="1:32",
        system_type="Digital",
        description=(
            "Scalextric 1:32 Digital ARC PRO Platinum GT boxed set featuring wireless app-based "
            "race management, twin double lane changers, and a 9.18 m flowing GT circuit."
        ),
        packaging=PackagingMetadata(
            box_length_mm=710.0,
            box_width_mm=460.0,
            box_height_mm=160.0,
            weight_g=8800.0,
            ean="5010963413743",
        ),
        inventory=[
            SetInventoryItem("C8435", 1, "ARC PRO Digital Powerbase Straight (350.0 mm)"),
            SetInventoryItem("C7036", 2, "Digital Double Lane Changers (525.0 mm)"),
            SetInventoryItem("C8205", 4, "Standard Straights (350.0 mm)"),
            SetInventoryItem("C8207", 2, "Half Straights (175.0 mm)"),
            SetInventoryItem("C8206 (C)", 12, "Radius 2 Curves 45°"),
            SetInventoryItem("C8203 (E)", 4, "Radius 2 Half Curves 22.5°"),
            SetInventoryItem("C8228 (BD)", 12, "Outer Curve Track Borders R2 45°"),
        ],
        layouts=[
            CircuitLayout(
                name="ARC PRO Platinum GT Road Circuit",
                footprint_length_mm=4000.0,
                footprint_width_mm=1520.0,
                running_length_mm=9180.0,
                description="Extended flowing digital GT circuit (13' 1\" x 5' 0\") with twin overtaking zones.",
                connections=c1374_connections,
            )
        ],
        accessories=[
            "4x 2.4GHz Wireless Hand Controllers",
            "4x Digital GT Race Cars",
            "2x 15V Power Transformers",
            "Crash Barriers & Track Supports",
        ],
    )


def create_carrera_30018() -> TrackSet:
    """Carrera Digital 132 DTM Bull and Horses Set (30018) — 1:24 Track Scale."""
    # Canonical closed-loop connection graph utilizing all 23 track pieces in the BOM:
    # Half 1 straights: 30352 (345) + 30347 (690) + 4x 20509 (1380) = 2415 mm
    # Half 1 S-bend:    20571 CCW (+60), 20571 CW (-60)
    # Right hairpin:    3x 20571 CCW (+180)
    # Half 2 straights: 7x 20509 (2415 mm)
    # Half 2 S-bend:    20571 CCW (+60), 20571 CW (-60)
    # Left hairpin:     3x 20571 CCW (+180)
    dtm_connections = [
        CircuitConnection("30352", "PORT_A", "PORT_B", "CU_01"),
        CircuitConnection("30347", "PORT_ENTRY", "PORT_EXIT", "DLC_01"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_01"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_02"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "CH_01"),
        CircuitConnection("20571", "PORT_B", "PORT_A", "CH_02"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_03"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_04"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T1_01"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T1_02"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T1_03"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_05"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_06"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_07"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_08"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "CH_03"),
        CircuitConnection("20571", "PORT_B", "PORT_A", "CH_04"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_09"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_10"),
        CircuitConnection("20509", "PORT_A", "PORT_B", "ST_11"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T2_01"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T2_02"),
        CircuitConnection("20571", "PORT_A", "PORT_B", "T2_03"),
    ]

    return TrackSet(
        set_number="30018",
        name="Digital 132 DTM Bull and Horses Set",
        brand="Carrera",
        scale="1:24",
        system_type="Digital",
        description=(
            "Carrera Digital 132 DTM boxed race set built on 1:24 wide-track (198.0 mm) geometry "
            "with Control Unit powerbase and 690.0 mm double lane changer."
        ),
        packaging=PackagingMetadata(
            box_length_mm=740.0,
            box_width_mm=480.0,
            box_height_mm=130.0,
            weight_g=9200.0,
            ean="4007486300186",
        ),
        inventory=[
            SetInventoryItem("20509", 11, "Standard Straights (345.0 mm)"),
            SetInventoryItem("20571", 10, "Curve 1/60° Sections"),
            SetInventoryItem("30352", 1, "Control Unit Powerbase Straight (345.0 mm)"),
            SetInventoryItem("30347", 1, "Double Lane Changer (690.0 mm)"),
        ],
        layouts=[
            CircuitLayout(
                name="DTM Bull and Horses Circuit",
                footprint_length_mm=3050.0,
                footprint_width_mm=1900.0,
                running_length_mm=7600.0,
                description="7.6 m high-speed DTM circuit featuring a 690 mm double lane change overtaking straight.",
                connections=dtm_connections,
            )
        ],
        accessories=[
            "2x Digital Wireless+ Hand Controllers",
            "2x DTM 1:32 Digital Race Cars",
            "14.8V Digital Power Transformer",
        ],
    )


def create_scalextric_c1388() -> TrackSet:
    """Scalextric ARC PRO Sunset Speedway Race Set (C1388) — 1:32 Digital Set with Pit Lane."""
    # Canonical closed-loop mainline connection graph utilizing all 23 dual-lane track pieces:
    # Half 1 straights: C8435 (350) + C7036 (525) + C8205 (350) + C8207 (175) = 1400 mm
    # Half 1 chicane:   C8201 (J) CCW (+90) + C8201 (J) CW (-90)
    # Right hairpin:    4x C8206 (C) CCW (+180)
    # Half 2 straights: C8205 (350) + 6x C8207 (1050) = 1400 mm
    # Half 2 chicane:   C8201 (J) CCW (+90) + C8201 (J) CW (-90)
    # Left hairpin:     4x C8206 (C) CCW (+180)
    c1388_connections = [
        CircuitConnection("C8435", "PORT_A", "PORT_B", "PB_01"),
        CircuitConnection("C7036", "PORT_ENTRY", "PORT_EXIT", "DLC_01"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_01"),
        CircuitConnection("C8201 (J)", "PORT_A", "PORT_B", "CH_01"),
        CircuitConnection("C8201 (J)", "PORT_B", "PORT_A", "CH_02"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_03"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T1_04"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_02"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_03"),
        CircuitConnection("C8205", "PORT_A", "PORT_B", "ST_02"),
        CircuitConnection("C8201 (J)", "PORT_A", "PORT_B", "CH_03"),
        CircuitConnection("C8201 (J)", "PORT_B", "PORT_A", "CH_04"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_04"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_05"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_06"),
        CircuitConnection("C8207", "PORT_A", "PORT_B", "HS_07"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_01"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_02"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_03"),
        CircuitConnection("C8206 (C)", "PORT_A", "PORT_B", "T2_04"),
    ]

    return TrackSet(
        set_number="C1388",
        name="ARC PRO Sunset Speedway Race Set",
        brand="Scalextric",
        scale="1:32",
        system_type="Digital",
        description=(
            "Scalextric 1:32 Digital ARC PRO Sunset Speedway boxed set featuring 3 wireless "
            "controllers, 3 digital supercars, digital pit lane diverge/merge units, and a "
            "6.81 m extended road course."
        ),
        packaging=PackagingMetadata(
            box_length_mm=838.2,
            box_width_mm=482.6,
            box_height_mm=152.4,
            weight_g=6700.0,
            ean="5055286650208",
        ),
        inventory=[
            SetInventoryItem("C8435", 1, "ARC PRO Powerbase Straight (powerbase_digital)"),
            SetInventoryItem("C7036", 1, "Digital Straight Double Lane Changer (lane_change_double)"),
            SetInventoryItem("C7014 (CA)", 1, "Digital Pit Lane Diverge Left (pit_entry_diverge)"),
            SetInventoryItem("C7015 (CA)", 1, "Digital Pit Lane Merge Left (pit_exit_merge)"),
            SetInventoryItem("C8205", 2, "Standard Straight 350.0 mm (mainline_straight)"),
            SetInventoryItem("C8207", 7, "Half Straight 175.0 mm (half_straight)"),
            SetInventoryItem("C7016 (CC)", 3, "Single-Lane Pit Half Straight 175.0 mm (pit_lane_lane)"),
            SetInventoryItem("C8206 (C)", 8, "Standard Curve R2 45° (curve_r2_45)"),
            SetInventoryItem("C8201 (J)", 4, "Standard Curve R1 90° (curve_r1_90)"),
        ],
        layouts=[
            CircuitLayout(
                name="Sunset Speedway Extended Road Course with Pit Lane",
                footprint_length_mm=2950.0,
                footprint_width_mm=1500.0,
                running_length_mm=6810.0,
                description=(
                    "2.95 m x 1.50 m extended road course (6.81 m lane length) with digital "
                    "double lane changer and single-lane pit lane."
                ),
                connections=c1388_connections,
            )
        ],
        accessories=[
            "3x ARC AIR/PRO Wireless Hand Controllers (C8438)",
            "3x Digital 1:32 Supercars (Lamborghini Centenario White, Jaguar C-X75 Metallic Yellow, McLaren 720S Mauvine Blue)",
            "1x 15V 4A Multi-Voltage DC Transformer (P9400)",
            "1x Smart Device Cradle",
            "8x Large Support Feet & 2x Bridge Track Supports",
        ],
    )


def get_benchmark_sets() -> List[TrackSet]:
    """Return all commercial boxed TrackSet definitions."""
    return [
        create_carrera_30018(),
        create_scalextric_c1374(),
        create_scalextric_c1388(),
    ]
