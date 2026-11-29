"""Geometric, concentric nesting, and oval loop closure tests for Scalextric C8278 (V)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import Point2D, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.track_designer.models import (
    PlacedPiece,
    compute_mated_transform,
)
from modules.track_designer.placement import get_port_spec, verify_terminal_alignment


def _load_part(tmp_path: Path, part_number: str) -> dict[str, Any]:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    part = engine.get_part(part_number)
    assert part is not None, f"{part_number!r} not found in bundled catalog"
    return part


def _polygon_radii(part: dict[str, Any]) -> tuple[float, float]:
    """Return (min_radius, max_radius) from the origin for all boundary polygon vertices."""
    polygon = part["surface"]["boundary_polygon"]
    radii = [math.hypot(float(pt["x"]), float(pt["y"])) for pt in polygon]
    return min(radii), max(radii)


def test_c8278_metadata_radii_and_lane_pitch(tmp_path: Path) -> None:
    """C8278 (V) conforms to R_c=222.0 mm, R_in=144.0 mm, R_out=300.0 mm, and 78.0 mm pitch."""
    part = _load_part(tmp_path, "C8278 (V)")
    assert validate_track_part(part, allow_legacy=False) == []

    assert part["part_number"] == "C8278 (V)"
    assert part["name"] == "Radius 1 Curve 22.5°"
    assert part["system_id"] == "scalextric_sport_132"
    assert part["scales"] == ["1:32"]
    assert part["category"] == "Curve"

    surface = part["surface"]
    assert surface["width_mm"] == pytest.approx(156.0)
    assert surface["length_mm"] == pytest.approx(87.18)
    assert surface["thickness_mm"] == pytest.approx(8.0)
    assert surface["sweep_angle_deg"] == pytest.approx(22.5)

    # Layer 1: Boundary spans R in [144.0, 300.0] and theta in [0°, 22.5°]
    min_r, max_r = _polygon_radii(part)
    assert min_r == pytest.approx(144.0, abs=1e-6)
    assert max_r == pytest.approx(300.0, abs=1e-6)
    assert (max_r - min_r) == pytest.approx(156.0, abs=1e-6)
    for pt in surface["boundary_polygon"]:
        angle_deg = math.degrees(math.atan2(float(pt["y"]), float(pt["x"])))
        assert -1e-6 <= angle_deg <= 22.5 + 1e-6

    # Layer 2: Ports & Terminals
    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_A", "PORT_B"}

    sweep_rad = math.radians(22.5)

    port_a = ports_by_id["PORT_A"]
    assert port_a["position"]["x"] == pytest.approx(222.0, abs=1e-6)
    assert port_a["position"]["y"] == pytest.approx(0.0, abs=1e-6)
    assert port_a["normal"]["dx"] == pytest.approx(0.0, abs=1e-6)
    assert port_a["normal"]["dy"] == pytest.approx(-1.0, abs=1e-6)
    terms_a = {t["terminal_id"]: Point2D.from_dict(t["position"]) for t in port_a["terminals"]}
    assert terms_a["PORT_A_L0"].x == pytest.approx(183.0, abs=1e-6)
    assert terms_a["PORT_A_L0"].y == pytest.approx(0.0, abs=1e-6)
    assert terms_a["PORT_A_L1"].x == pytest.approx(261.0, abs=1e-6)
    assert terms_a["PORT_A_L1"].y == pytest.approx(0.0, abs=1e-6)
    assert terms_a["PORT_A_L0"].distance_to(terms_a["PORT_A_L1"]) == pytest.approx(78.0, abs=1e-6)

    port_b = ports_by_id["PORT_B"]
    assert port_b["position"]["x"] == pytest.approx(222.0 * math.cos(sweep_rad), abs=1e-6)
    assert port_b["position"]["y"] == pytest.approx(222.0 * math.sin(sweep_rad), abs=1e-6)
    assert math.hypot(port_b["position"]["x"], port_b["position"]["y"]) == pytest.approx(
        222.0, abs=1e-6
    )
    assert port_b["normal"]["dx"] == pytest.approx(-math.sin(sweep_rad), abs=1e-6)
    assert port_b["normal"]["dy"] == pytest.approx(math.cos(sweep_rad), abs=1e-6)
    terms_b = {t["terminal_id"]: Point2D.from_dict(t["position"]) for t in port_b["terminals"]}
    assert terms_b["PORT_B_L0"].x == pytest.approx(183.0 * math.cos(sweep_rad), abs=1e-6)
    assert terms_b["PORT_B_L0"].y == pytest.approx(183.0 * math.sin(sweep_rad), abs=1e-6)
    assert terms_b["PORT_B_L1"].x == pytest.approx(261.0 * math.cos(sweep_rad), abs=1e-6)
    assert terms_b["PORT_B_L1"].y == pytest.approx(261.0 * math.sin(sweep_rad), abs=1e-6)
    assert terms_b["PORT_B_L0"].distance_to(terms_b["PORT_B_L1"]) == pytest.approx(78.0, abs=1e-6)

    # Layer 3: Guide Slots
    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    assert set(slots_by_id) == {"SLOT_INNER", "SLOT_OUTER"}

    inner_slot = slots_by_id["SLOT_INNER"]
    assert inner_slot["geometry"]["type"] == "arc"
    assert inner_slot["geometry"]["radius"] == pytest.approx(183.0, abs=1e-6)
    assert inner_slot["geometry"]["start_angle_deg"] == pytest.approx(0.0, abs=1e-6)
    assert inner_slot["geometry"]["sweep_angle_deg"] == pytest.approx(22.5, abs=1e-6)
    inner_geom = geometry_from_dict(inner_slot["geometry"])
    assert inner_geom.length_mm() == pytest.approx(71.86, abs=0.01)

    outer_slot = slots_by_id["SLOT_OUTER"]
    assert outer_slot["geometry"]["type"] == "arc"
    assert outer_slot["geometry"]["radius"] == pytest.approx(261.0, abs=1e-6)
    assert outer_slot["geometry"]["start_angle_deg"] == pytest.approx(0.0, abs=1e-6)
    assert outer_slot["geometry"]["sweep_angle_deg"] == pytest.approx(22.5, abs=1e-6)
    outer_geom = geometry_from_dict(outer_slot["geometry"])
    assert outer_geom.length_mm() == pytest.approx(102.49, abs=0.01)


def test_c8278_concentric_nesting_with_radius_2_curves(tmp_path: Path) -> None:
    """C8278 (V) outer boundary (300.0 mm) mates concentric Radius 2 inner boundary (300.0 mm)."""
    c8278 = _load_part(tmp_path, "C8278 (V)")
    c8206 = _load_part(tmp_path, "C8206 (C)")
    c8203 = _load_part(tmp_path, "C8203 (E)")

    r1_in, r1_out = _polygon_radii(c8278)
    r2_45_in, _ = _polygon_radii(c8206)
    r2_90_in, _ = _polygon_radii(c8203)

    assert r1_in == pytest.approx(144.0, abs=1e-6)
    assert r1_out == pytest.approx(300.0, abs=1e-6)
    assert r1_out == pytest.approx(r2_45_in, abs=1e-6)
    assert r1_out == pytest.approx(r2_90_in, abs=1e-6)


def test_c8278_oval_loop_closure_with_c8201(tmp_path: Path) -> None:
    """An oval with 2x C8201 (J) bottom, 2x C8205 straights, and 8x C8278 (V) top closes cleanly."""
    c8201 = _load_part(tmp_path, "C8201 (J)")
    c8205 = _load_part(tmp_path, "C8205")
    c8278 = _load_part(tmp_path, "C8278 (V)")

    # Ordered loop: 2x C8201 (180° bottom) -> C8205 -> 8x C8278 (180° top) -> C8205
    chain: list[tuple[dict[str, Any], str, str, bool]] = [
        (c8201, "PORT_ENTRY", "PORT_EXIT", False),
        (c8201, "PORT_ENTRY", "PORT_EXIT", False),
        (c8205, "PORT_A", "PORT_B", False),
        *[(c8278, "PORT_A", "PORT_B", True) for _ in range(8)],
        (c8205, "PORT_A", "PORT_B", True),
    ]

    # Place first piece at world origin with 0° rotation
    first_part, first_entry_id, first_exit_id, _ = chain[0]
    first_entry = get_port_spec(first_part, first_entry_id)
    first_exit = get_port_spec(first_part, first_exit_id)
    assert first_entry is not None
    assert first_exit is not None

    first_piece = PlacedPiece(
        instance_id="p0",
        part_number=first_part["part_number"],
        position=(0.0, 0.0),
        rotation_deg=0.0,
        is_flipped=False,
    )
    start_pos = first_piece.world_point(*first_entry.position)
    start_normal = first_piece.world_normal(*first_entry.normal)

    prev_piece = first_piece
    prev_part = first_part
    prev_exit_id = first_exit_id
    prev_exit_spec = first_exit

    for idx, (part_def, entry_id, exit_id, check_terminals) in enumerate(chain[1:], start=1):
        entry_spec = get_port_spec(part_def, entry_id)
        exit_spec = get_port_spec(part_def, exit_id)
        assert entry_spec is not None
        assert exit_spec is not None

        anchor_pos = prev_piece.world_point(*prev_exit_spec.position)
        anchor_normal = prev_piece.world_normal(*prev_exit_spec.normal)

        pos, rot = compute_mated_transform(
            local_port_pos=entry_spec.position,
            local_port_normal=entry_spec.normal,
            target_world_pos=anchor_pos,
            target_world_normal=anchor_normal,
            is_flipped=False,
        )
        curr_piece = PlacedPiece(
            instance_id=f"p{idx}",
            part_number=part_def["part_number"],
            position=pos,
            rotation_deg=rot,
            is_flipped=False,
        )

        if check_terminals:
            assert verify_terminal_alignment(
                prev_piece,
                prev_part,
                prev_exit_id,
                curr_piece,
                part_def,
                entry_id,
                tolerance_mm=0.1,
            )

        prev_piece = curr_piece
        prev_part = part_def
        prev_exit_id = exit_id
        prev_exit_spec = exit_spec

    # Final open exit port must coincide with the initial entry port with anti-parallel normal
    end_pos = prev_piece.world_point(*prev_exit_spec.position)
    end_normal = prev_piece.world_normal(*prev_exit_spec.normal)

    closure_gap_mm = math.hypot(end_pos[0] - start_pos[0], end_pos[1] - start_pos[1])
    assert closure_gap_mm <= 0.1

    # Outward normals of two mating ports must be anti-parallel (dot == -1.0 -> 0° deflection)
    dot = max(-1.0, min(1.0, end_normal[0] * start_normal[0] + end_normal[1] * start_normal[1]))
    deflection_deg = abs(180.0 - math.degrees(math.acos(dot)))
    assert deflection_deg == pytest.approx(0.0, abs=1e-4)
