"""Comprehensive concentric radius & mating regression tests for Scalextric Sport curves."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import Arc, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.track_designer.models import PlacedPiece, compute_mated_transform
from modules.track_designer.placement import get_port_spec, verify_terminal_alignment


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def _load_part(engine: PartsManagerEngine, part_number: str) -> dict[str, Any]:
    part = engine.get_part(part_number)
    assert part is not None, f"Part {part_number!r} not found in bundled catalog"
    return part


def _polygon_radii(part: dict[str, Any]) -> tuple[float, float]:
    """Return (min_radius, max_radius) from the origin across all Layer 1 boundary vertices."""
    polygon = part["surface"]["boundary_polygon"]
    radii = [math.hypot(float(pt["x"]), float(pt["y"])) for pt in polygon]
    return min(radii), max(radii)


def _chain_pieces(
    chain: list[tuple[dict[str, Any], str, str]],
) -> tuple[list[PlacedPiece], tuple[float, float], tuple[float, float]]:
    """Place a sequential chain of track pieces starting with piece 0's entry at origin."""
    first_part, first_entry_id, first_exit_id = chain[0]
    first_entry = get_port_spec(first_part, first_entry_id)
    first_exit = get_port_spec(first_part, first_exit_id)
    assert first_entry is not None
    assert first_exit is not None

    # Anchor first piece so its entry port lies at (0, 0) with outward normal (0, -1)
    pos0, rot0 = compute_mated_transform(
        local_port_pos=first_entry.position,
        local_port_normal=first_entry.normal,
        target_world_pos=(0.0, 0.0),
        target_world_normal=(0.0, 1.0),
        is_flipped=False,
    )
    pieces = [
        PlacedPiece(
            instance_id="p0",
            part_number=first_part["part_number"],
            position=pos0,
            rotation_deg=rot0,
            is_flipped=False,
        )
    ]
    prev_piece = pieces[0]
    prev_exit = first_exit

    for idx, (part_def, entry_id, exit_id) in enumerate(chain[1:], start=1):
        entry_spec = get_port_spec(part_def, entry_id)
        exit_spec = get_port_spec(part_def, exit_id)
        assert entry_spec is not None
        assert exit_spec is not None

        anchor_pos = prev_piece.world_point(*prev_exit.position)
        anchor_normal = prev_piece.world_normal(*prev_exit.normal)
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
        pieces.append(curr_piece)
        prev_piece = curr_piece
        prev_exit = exit_spec

    end_pos = prev_piece.world_point(*prev_exit.position)
    end_normal = prev_piece.world_normal(*prev_exit.normal)
    return pieces, end_pos, end_normal


@pytest.mark.parametrize(
    ("part_number", "expected_r_in", "expected_r_out", "expected_width", "expected_sweep"),
    [
        ("C8201 (J)", 58.0, 214.0, 156.0, 90.0),
        ("C8202 (K)", 58.0, 214.0, 156.0, 45.0),
        ("C8278 (V)", 58.0, 214.0, 156.0, 22.5),
        ("C8206 (C)", 214.0, 370.0, 156.0, 45.0),
        ("C8203 (E)", 214.0, 370.0, 156.0, 90.0),
        ("C7007", 214.0, 370.0, 156.0, 90.0),
        ("C8234 (U)", 214.0, 370.0, 156.0, 45.0),
        ("C8204 (N)", 370.0, 526.0, 156.0, 22.5),
        ("C7017", 370.0, 448.0, 78.0, 22.5),
        ("C8235 (S)", 526.0, 682.0, 156.0, 22.5),
        ("C8228 (BD)", 370.0, 415.0, 45.0, 45.0),
    ],
)
def test_concentric_boundary_assertions(
    tmp_path: Path,
    part_number: str,
    expected_r_in: float,
    expected_r_out: float,
    expected_width: float,
    expected_sweep: float,
) -> None:
    """Every Scalextric Sport curve and border conforms to canonical concentric radii."""
    engine = _make_engine(tmp_path)
    part = _load_part(engine, part_number)
    if part.get("category") != "Border":
        assert validate_track_part(part, allow_legacy=False) == []

    surface = part["surface"]
    assert surface["width_mm"] == pytest.approx(expected_width, abs=1e-6)
    assert surface["sweep_angle_deg"] == pytest.approx(expected_sweep, abs=1e-6)

    r_in, r_out = _polygon_radii(part)
    assert r_in == pytest.approx(expected_r_in, abs=1e-5)
    assert r_out == pytest.approx(expected_r_out, abs=1e-5)
    assert (r_out - r_in) == pytest.approx(expected_width, abs=1e-5)


@pytest.mark.parametrize(
    ("part_number", "expected_r_l0", "expected_r_l1"),
    [
        ("C8202 (K)", 97.0, 175.0),
        ("C8278 (V)", 97.0, 175.0),
        ("C8206 (C)", 253.0, 331.0),
        ("C7007", 253.0, 331.0),
        ("C8234 (U)", 253.0, 331.0),
        ("C8204 (N)", 409.0, 487.0),
        ("C8235 (S)", 565.0, 643.0),
    ],
)
def test_standard_concentric_slot_radii_and_78mm_pitch(
    tmp_path: Path,
    part_number: str,
    expected_r_l0: float,
    expected_r_l1: float,
) -> None:
    """Standard 2-lane curves preserve 39.0 mm edge margins and exact 78.0 mm lane pitch."""
    engine = _make_engine(tmp_path)
    part = _load_part(engine, part_number)
    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}

    inner = geometry_from_dict(slots_by_id["SLOT_INNER"]["geometry"])
    outer = geometry_from_dict(slots_by_id["SLOT_OUTER"]["geometry"])
    assert isinstance(inner, Arc)
    assert isinstance(outer, Arc)

    assert inner.radius == pytest.approx(expected_r_l0, abs=1e-6)
    assert outer.radius == pytest.approx(expected_r_l1, abs=1e-6)
    assert (outer.radius - inner.radius) == pytest.approx(78.0, abs=1e-6)


def test_c7017_single_lane_r3_inside_envelope_matches_c8204(tmp_path: Path) -> None:
    """C7017 occupies the exact inner half of R3 (370-448 mm) with R=409 mm slot."""
    engine = _make_engine(tmp_path)
    c7017 = _load_part(engine, "C7017")
    c8204 = _load_part(engine, "C8204 (N)")

    r_in_single, r_out_single = _polygon_radii(c7017)
    r_in_r3, r_out_r3 = _polygon_radii(c8204)

    assert r_in_single == pytest.approx(r_in_r3, abs=1e-6)
    assert r_out_single == pytest.approx((r_in_r3 + r_out_r3) / 2.0, abs=1e-6)

    slot = c7017["slots"][0]
    geom = geometry_from_dict(slot["geometry"])
    assert isinstance(geom, Arc)
    assert geom.radius == pytest.approx(409.0, abs=1e-6)
    assert geom.length_mm() == pytest.approx(160.61, abs=0.01)

    # 39.0 mm margin to both inner and outer roadbed edges
    assert (geom.radius - r_in_single) == pytest.approx(39.0, abs=1e-5)
    assert (r_out_single - geom.radius) == pytest.approx(39.0, abs=1e-5)


def test_concentric_mating_zero_gap_tolerance(tmp_path: Path) -> None:
    """Adjacent radius tiers and the R2 outer border nest with ΔR = 0.0 mm."""
    engine = _make_engine(tmp_path)

    r1_parts = [_load_part(engine, pn) for pn in ("C8201 (J)", "C8202 (K)", "C8278 (V)")]
    r2_parts = [_load_part(engine, pn) for pn in ("C8206 (C)", "C8203 (E)", "C7007", "C8234 (U)")]
    r3_parts = [_load_part(engine, pn) for pn in ("C8204 (N)", "C7017")]
    r4_part = _load_part(engine, "C8235 (S)")
    border_r2 = _load_part(engine, "C8228 (BD)")

    r4_in, _ = _polygon_radii(r4_part)
    border_in, _ = _polygon_radii(border_r2)

    for r1 in r1_parts:
        _, r1_out = _polygon_radii(r1)
        for r2 in r2_parts:
            r2_in, _ = _polygon_radii(r2)
            assert abs(r1_out - r2_in) == pytest.approx(0.0, abs=1e-6)

    for r2 in r2_parts:
        _, r2_out = _polygon_radii(r2)
        assert abs(r2_out - border_in) == pytest.approx(0.0, abs=1e-6)
        for r3 in r3_parts:
            r3_in, _ = _polygon_radii(r3)
            assert abs(r2_out - r3_in) == pytest.approx(0.0, abs=1e-6)

    _, r3_std_out = _polygon_radii(r3_parts[0])
    assert abs(r3_std_out - r4_in) == pytest.approx(0.0, abs=1e-6)


def test_c8201_turnaround_footprint_bug032(tmp_path: Path) -> None:
    """Two mated C8201 (J) 90° pieces span 428.0 mm outer width and 116.0 mm inner gap."""
    engine = _make_engine(tmp_path)
    c8201 = _load_part(engine, "C8201 (J)")

    pieces, end_pos, end_normal = _chain_pieces(
        [
            (c8201, "PORT_ENTRY", "PORT_EXIT"),
            (c8201, "PORT_ENTRY", "PORT_EXIT"),
        ]
    )
    assert len(pieces) == 2

    # Entry port is at (0, 0) with normal (0, -1); exit port after 180° is at (-272, 0)
    assert end_pos[0] == pytest.approx(-272.0, abs=1e-5)
    assert end_pos[1] == pytest.approx(0.0, abs=1e-5)
    assert end_normal[0] == pytest.approx(0.0, abs=1e-5)
    assert end_normal[1] == pytest.approx(-1.0, abs=1e-5)

    # Collect world boundary vertices of both mated pieces
    all_xs: list[float] = []
    inner_base_xs: list[float] = []
    for piece in pieces:
        for pt in c8201["surface"]["boundary_polygon"]:
            wx, wy = piece.world_point(float(pt["x"]), float(pt["y"]))
            all_xs.append(wx)
            if abs(wy) < 1e-4:
                inner_base_xs.append(wx)

    outer_span = max(all_xs) - min(all_xs)
    assert outer_span == pytest.approx(428.0, abs=1e-4)

    # Along y = 0, the inner edges sit at x = -78.0 and x = -194.0 -> gap = 116.0 mm
    sorted_base = sorted({round(x, 4) for x in inner_base_xs})
    assert len(sorted_base) == 4
    inner_gap = sorted_base[2] - sorted_base[1]
    assert inner_gap == pytest.approx(116.0, abs=1e-4)


def test_r1_subdivision_equivalency(tmp_path: Path) -> None:
    """4x C8278 (22.5°), 2x C8202 (45°), and 1x C8201 (90°) yield identical 90° endpoints."""
    engine = _make_engine(tmp_path)
    c8201 = _load_part(engine, "C8201 (J)")
    c8202 = _load_part(engine, "C8202 (K)")
    c8278 = _load_part(engine, "C8278 (V)")

    _, pos_90, norm_90 = _chain_pieces([(c8201, "PORT_ENTRY", "PORT_EXIT")])
    _, pos_45x2, norm_45x2 = _chain_pieces([(c8202, "PORT_A", "PORT_B")] * 2)
    _, pos_225x4, norm_225x4 = _chain_pieces([(c8278, "PORT_A", "PORT_B")] * 4)

    for pos, norm in ((pos_45x2, norm_45x2), (pos_225x4, norm_225x4)):
        assert math.hypot(pos[0] - pos_90[0], pos[1] - pos_90[1]) == pytest.approx(0.0, abs=1e-4)
        assert norm[0] == pytest.approx(norm_90[0], abs=1e-5)
        assert norm[1] == pytest.approx(norm_90[1], abs=1e-5)


def test_oval_circuit_loop_closure_bug029(tmp_path: Path) -> None:
    """Oval combining C8205 straights, C8246 chicanes, C8201 hairpins, and R1 curves closes."""
    engine = _make_engine(tmp_path)
    c8201 = _load_part(engine, "C8201 (J)")
    c8202 = _load_part(engine, "C8202 (K)")
    c8205 = _load_part(engine, "C8205")
    c8246_g = _load_part(engine, "C8246 (G)")
    c8246_h = _load_part(engine, "C8246 (H)")
    c8278 = _load_part(engine, "C8278 (V)")

    # Side 1: C8246 (G) [350 mm] + C8205 [350 mm] = 700 mm
    # Turn 1: 2x C8201 (J) [180° R1 chicane turnaround]
    # Side 2: C8246 (H) [350 mm] + C8205 [350 mm] = 700 mm
    # Turn 2: 2x C8202 (K) [90°] + 4x C8278 (V) [90°] = 180° R1 curve
    chain: list[tuple[dict[str, Any], str, str, bool]] = [
        (c8205, "PORT_A", "PORT_B", True),
        (c8246_g, "PORT_ENTRY", "PORT_EXIT_PINCH", True),
        (c8201, "PORT_EXIT", "PORT_ENTRY", True),
        (c8201, "PORT_EXIT", "PORT_ENTRY", True),
        (c8246_h, "PORT_ENTRY_PINCH", "PORT_EXIT", True),
        (c8205, "PORT_A", "PORT_B", True),
        (c8202, "PORT_B", "PORT_A", True),
        (c8202, "PORT_B", "PORT_A", True),
        (c8278, "PORT_B", "PORT_A", True),
        (c8278, "PORT_B", "PORT_A", True),
        (c8278, "PORT_B", "PORT_A", True),
        (c8278, "PORT_B", "PORT_A", True),
    ]

    first_part, first_entry_id, first_exit_id, _ = chain[0]
    first_entry = get_port_spec(first_part, first_entry_id)
    first_exit = get_port_spec(first_part, first_exit_id)
    assert first_entry is not None
    assert first_exit is not None

    first_piece = PlacedPiece(
        instance_id="oval_0",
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
    prev_exit = first_exit

    for idx, (part_def, entry_id, exit_id, check_terminals) in enumerate(chain[1:], start=1):
        entry_spec = get_port_spec(part_def, entry_id)
        exit_spec = get_port_spec(part_def, exit_id)
        assert entry_spec is not None
        assert exit_spec is not None

        anchor_pos = prev_piece.world_point(*prev_exit.position)
        anchor_normal = prev_piece.world_normal(*prev_exit.normal)

        pos, rot = compute_mated_transform(
            local_port_pos=entry_spec.position,
            local_port_normal=entry_spec.normal,
            target_world_pos=anchor_pos,
            target_world_normal=anchor_normal,
            is_flipped=False,
        )
        curr_piece = PlacedPiece(
            instance_id=f"oval_{idx}",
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
                tolerance_mm=1e-2,
            )

        prev_piece = curr_piece
        prev_part = part_def
        prev_exit_id = exit_id
        prev_exit = exit_spec

    end_pos = prev_piece.world_point(*prev_exit.position)
    end_normal = prev_piece.world_normal(*prev_exit.normal)

    closure_error_mm = math.hypot(end_pos[0] - start_pos[0], end_pos[1] - start_pos[1])
    assert closure_error_mm <= 0.01

    dot = max(-1.0, min(1.0, end_normal[0] * start_normal[0] + end_normal[1] * start_normal[1]))
    deflection_deg = abs(180.0 - math.degrees(math.acos(dot)))
    assert deflection_deg == pytest.approx(0.0, abs=1e-4)
