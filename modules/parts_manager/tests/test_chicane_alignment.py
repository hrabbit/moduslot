"""Regression tests verifying 25.5 mm chicane pitch harmonization across C8246 and C8201."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import CubicBezier, Point2D, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.track_designer.models import PlacedPiece
from modules.track_designer.placement import (
    compute_strict_port_mating,
    get_port_spec,
    verify_terminal_alignment,
)


def _load_chicane_parts(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    c8246_g = engine.get_part("C8246 (G)")
    c8246_h = engine.get_part("C8246 (H)")
    c8201_j = engine.get_part("C8201 (J)")
    assert c8246_g is not None, "C8246 (G) not found in bundled catalog"
    assert c8246_h is not None, "C8246 (H) not found in bundled catalog"
    assert c8201_j is not None, "C8201 (J) not found in bundled catalog"
    return c8246_g, c8246_h, c8201_j


def _port_terminals_world(
    piece: PlacedPiece,
    part_def: dict[str, Any],
    port_id: str,
) -> list[tuple[float, float]]:
    spec = get_port_spec(part_def, port_id)
    assert spec is not None
    return [piece.world_point(tx, ty) for (_tid, _lane, (tx, ty)) in spec.terminals]


def _assert_zero_jog_terminal_alignment(
    piece_a: PlacedPiece,
    part_a: dict[str, Any],
    port_a_id: str,
    piece_b: PlacedPiece,
    part_b: dict[str, Any],
    port_b_id: str,
    tolerance_mm: float = 1e-5,
) -> None:
    """Assert every slot terminal on port A coincides with a slot terminal on port B (Δx=Δy=0)."""
    assert verify_terminal_alignment(
        piece_a,
        part_a,
        port_a_id,
        piece_b,
        part_b,
        port_b_id,
        tolerance_mm=tolerance_mm,
    )
    pts_a = _port_terminals_world(piece_a, part_a, port_a_id)
    pts_b = _port_terminals_world(piece_b, part_b, port_b_id)
    assert len(pts_a) == len(pts_b) == 2

    for ax, ay in pts_a:
        nearest = min(pts_b, key=lambda pt: math.hypot(ax - pt[0], ay - pt[1]))
        assert abs(ax - nearest[0]) == pytest.approx(0.0, abs=tolerance_mm)
        assert abs(ay - nearest[1]) == pytest.approx(0.0, abs=tolerance_mm)


def test_chicane_pinch_pitch_harmonized_to_25_5mm(tmp_path: Path) -> None:
    """C8246 (G), C8246 (H), and C8201 (J) share the exact 25.5 mm pinch pitch standard."""
    c8246_g, c8246_h, c8201_j = _load_chicane_parts(tmp_path)

    for part in (c8246_g, c8246_h, c8201_j):
        assert validate_track_part(part, allow_legacy=False) == []

    # C8246 (G) PORT_EXIT_PINCH: L0 at x=39.0, L1 at x=64.5 (25.5 mm pitch, 91.5 mm inner margin)
    g_exit = get_port_spec(c8246_g, "PORT_EXIT_PINCH")
    assert g_exit is not None
    g_terms = {tid: Point2D(pos[0], pos[1]) for tid, _lane, pos in g_exit.terminals}
    assert g_terms["PORT_EXIT_PINCH_L0"].x == pytest.approx(39.0, abs=1e-6)
    assert g_terms["PORT_EXIT_PINCH_L0"].y == pytest.approx(350.0, abs=1e-6)
    assert g_terms["PORT_EXIT_PINCH_L1"].x == pytest.approx(64.5, abs=1e-6)
    assert g_terms["PORT_EXIT_PINCH_L1"].y == pytest.approx(350.0, abs=1e-6)
    assert g_terms["PORT_EXIT_PINCH_L0"].distance_to(g_terms["PORT_EXIT_PINCH_L1"]) == (
        pytest.approx(25.5, abs=1e-6)
    )
    assert (156.0 - g_terms["PORT_EXIT_PINCH_L1"].x) == pytest.approx(91.5, abs=1e-6)

    # C8246 (H) PORT_ENTRY_PINCH: L0 at x=39.0, L1 at x=64.5 (25.5 mm pitch, 91.5 mm inner margin)
    h_entry = get_port_spec(c8246_h, "PORT_ENTRY_PINCH")
    assert h_entry is not None
    h_terms = {tid: Point2D(pos[0], pos[1]) for tid, _lane, pos in h_entry.terminals}
    assert h_terms["PORT_ENTRY_PINCH_L0"].x == pytest.approx(39.0, abs=1e-6)
    assert h_terms["PORT_ENTRY_PINCH_L0"].y == pytest.approx(0.0, abs=1e-6)
    assert h_terms["PORT_ENTRY_PINCH_L1"].x == pytest.approx(64.5, abs=1e-6)
    assert h_terms["PORT_ENTRY_PINCH_L1"].y == pytest.approx(0.0, abs=1e-6)
    assert h_terms["PORT_ENTRY_PINCH_L0"].distance_to(h_terms["PORT_ENTRY_PINCH_L1"]) == (
        pytest.approx(25.5, abs=1e-6)
    )
    assert (156.0 - h_terms["PORT_ENTRY_PINCH_L1"].x) == pytest.approx(91.5, abs=1e-6)

    # C8201 (J) PORT_ENTRY and PORT_EXIT: exact 25.5 mm pitch
    for port_id in ("PORT_ENTRY", "PORT_EXIT"):
        j_port = get_port_spec(c8201_j, port_id)
        assert j_port is not None
        j_pts = [Point2D(pos[0], pos[1]) for _tid, _lane, pos in j_port.terminals]
        assert len(j_pts) == 2
        assert j_pts[0].distance_to(j_pts[1]) == pytest.approx(25.5, abs=1e-6)


def test_c8246_bezier_control_points_and_parallel_tangents(tmp_path: Path) -> None:
    """C8246 (G) and (H) Cubic Bézier squeeze slots terminate at x=64.5 with parallel tangents."""
    c8246_g, c8246_h, _c8201_j = _load_chicane_parts(tmp_path)

    # C8246 (G) SLOT_SQUEEZE_L1
    g_slots = {s["slot_id"]: s for s in c8246_g["slots"]}
    g_bez = geometry_from_dict(g_slots["SLOT_SQUEEZE_L1"]["geometry"])
    assert isinstance(g_bez, CubicBezier)
    assert (g_bez.p0.x, g_bez.p0.y) == pytest.approx((117.0, 0.0), abs=1e-6)
    assert (g_bez.p1.x, g_bez.p1.y) == pytest.approx((117.0, 120.0), abs=1e-6)
    assert (g_bez.p2.x, g_bez.p2.y) == pytest.approx((64.5, 230.0), abs=1e-6)
    assert (g_bez.p3.x, g_bez.p3.y) == pytest.approx((64.5, 350.0), abs=1e-6)

    g_t0 = g_bez.tangent_at(0.0).normalized()
    g_t1 = g_bez.tangent_at(1.0).normalized()
    assert (g_t0.dx, g_t0.dy) == pytest.approx((0.0, 1.0), abs=1e-6)
    assert (g_t1.dx, g_t1.dy) == pytest.approx((0.0, 1.0), abs=1e-6)

    # C8246 (H) SLOT_EXPAND_L1
    h_slots = {s["slot_id"]: s for s in c8246_h["slots"]}
    h_bez = geometry_from_dict(h_slots["SLOT_EXPAND_L1"]["geometry"])
    assert isinstance(h_bez, CubicBezier)
    assert (h_bez.p0.x, h_bez.p0.y) == pytest.approx((64.5, 0.0), abs=1e-6)
    assert (h_bez.p1.x, h_bez.p1.y) == pytest.approx((64.5, 120.0), abs=1e-6)
    assert (h_bez.p2.x, h_bez.p2.y) == pytest.approx((117.0, 230.0), abs=1e-6)
    assert (h_bez.p3.x, h_bez.p3.y) == pytest.approx((117.0, 350.0), abs=1e-6)

    h_t0 = h_bez.tangent_at(0.0).normalized()
    h_t1 = h_bez.tangent_at(1.0).normalized()
    assert (h_t0.dx, h_t0.dy) == pytest.approx((0.0, 1.0), abs=1e-6)
    assert (h_t1.dx, h_t1.dy) == pytest.approx((0.0, 1.0), abs=1e-6)


def test_c8246_g_mates_to_c8201_j_with_zero_lateral_step(tmp_path: Path) -> None:
    """C8246 (G) PORT_EXIT_PINCH mates to C8201 (J) PORT_ENTRY (flipped) & PORT_EXIT with Δ=0."""
    c8246_g, _c8246_h, c8201_j = _load_chicane_parts(tmp_path)

    # Case 1: Flipped C8246 (G) PORT_EXIT_PINCH -> C8201 (J) PORT_ENTRY
    piece_g_flipped = PlacedPiece(
        instance_id="g_flipped",
        part_number="C8246 (G)",
        position=(0.0, 0.0),
        rotation_deg=0.0,
        is_flipped=True,
    )
    g_exit_spec = get_port_spec(c8246_g, "PORT_EXIT_PINCH")
    assert g_exit_spec is not None
    mating_entry = compute_strict_port_mating(
        candidate_part_def=c8201_j,
        anchor_world_pos=piece_g_flipped.world_point(*g_exit_spec.position),
        anchor_world_normal=piece_g_flipped.world_normal(*g_exit_spec.normal),
        candidate_port_id="PORT_ENTRY",
        anchor_piece=piece_g_flipped,
        anchor_part_def=c8246_g,
        anchor_port_id="PORT_EXIT_PINCH",
    )
    assert mating_entry is not None
    assert mating_entry.normal_dot == pytest.approx(-1.0, abs=1e-5)
    assert mating_entry.aligned_terminals is True

    piece_j_entry = PlacedPiece(
        instance_id="j_entry",
        part_number="C8201 (J)",
        position=mating_entry.position,
        rotation_deg=mating_entry.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(
        piece_g_flipped,
        c8246_g,
        "PORT_EXIT_PINCH",
        piece_j_entry,
        c8201_j,
        "PORT_ENTRY",
    )

    # Case 2: Unflipped C8246 (G) PORT_EXIT_PINCH -> C8201 (J) PORT_EXIT
    piece_g = PlacedPiece(
        instance_id="g_std",
        part_number="C8246 (G)",
        position=(0.0, 0.0),
        rotation_deg=0.0,
    )
    mating_exit = compute_strict_port_mating(
        candidate_part_def=c8201_j,
        anchor_world_pos=piece_g.world_point(*g_exit_spec.position),
        anchor_world_normal=piece_g.world_normal(*g_exit_spec.normal),
        candidate_port_id="PORT_EXIT",
        anchor_piece=piece_g,
        anchor_part_def=c8246_g,
        anchor_port_id="PORT_EXIT_PINCH",
    )
    assert mating_exit is not None
    assert mating_exit.normal_dot == pytest.approx(-1.0, abs=1e-5)
    assert mating_exit.aligned_terminals is True

    piece_j_exit = PlacedPiece(
        instance_id="j_exit",
        part_number="C8201 (J)",
        position=mating_exit.position,
        rotation_deg=mating_exit.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(
        piece_g,
        c8246_g,
        "PORT_EXIT_PINCH",
        piece_j_exit,
        c8201_j,
        "PORT_EXIT",
    )


def test_c8201_j_mates_to_c8246_h_with_zero_lateral_step(tmp_path: Path) -> None:
    """C8201 (J) PORT_EXIT mates to C8246 (H) PORT_ENTRY_PINCH with Δx = 0.0 mm, Δy = 0.0 mm."""
    _c8246_g, c8246_h, c8201_j = _load_chicane_parts(tmp_path)

    piece_j = PlacedPiece(
        instance_id="j_std",
        part_number="C8201 (J)",
        position=(0.0, 0.0),
        rotation_deg=0.0,
    )
    j_exit_spec = get_port_spec(c8201_j, "PORT_EXIT")
    assert j_exit_spec is not None

    # Flipped C8246 (H) exiting C8201 (J) PORT_EXIT
    mating_h_flipped = compute_strict_port_mating(
        candidate_part_def=c8246_h,
        anchor_world_pos=piece_j.world_point(*j_exit_spec.position),
        anchor_world_normal=piece_j.world_normal(*j_exit_spec.normal),
        candidate_port_id="PORT_ENTRY_PINCH",
        is_flipped=True,
        anchor_piece=piece_j,
        anchor_part_def=c8201_j,
        anchor_port_id="PORT_EXIT",
    )
    assert mating_h_flipped is not None
    assert mating_h_flipped.normal_dot == pytest.approx(-1.0, abs=1e-5)
    assert mating_h_flipped.aligned_terminals is True

    piece_h_flipped = PlacedPiece(
        instance_id="h_flipped",
        part_number="C8246 (H)",
        position=mating_h_flipped.position,
        rotation_deg=mating_h_flipped.rotation_deg,
        is_flipped=True,
    )
    _assert_zero_jog_terminal_alignment(
        piece_j,
        c8201_j,
        "PORT_EXIT",
        piece_h_flipped,
        c8246_h,
        "PORT_ENTRY_PINCH",
    )

    # Unflipped C8246 (H) exiting C8201 (J) PORT_ENTRY
    j_entry_spec = get_port_spec(c8201_j, "PORT_ENTRY")
    assert j_entry_spec is not None
    mating_h = compute_strict_port_mating(
        candidate_part_def=c8246_h,
        anchor_world_pos=piece_j.world_point(*j_entry_spec.position),
        anchor_world_normal=piece_j.world_normal(*j_entry_spec.normal),
        candidate_port_id="PORT_ENTRY_PINCH",
        anchor_piece=piece_j,
        anchor_part_def=c8201_j,
        anchor_port_id="PORT_ENTRY",
    )
    assert mating_h is not None
    assert mating_h.normal_dot == pytest.approx(-1.0, abs=1e-5)
    assert mating_h.aligned_terminals is True

    piece_h = PlacedPiece(
        instance_id="h_std",
        part_number="C8246 (H)",
        position=mating_h.position,
        rotation_deg=mating_h.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(
        piece_j,
        c8201_j,
        "PORT_ENTRY",
        piece_h,
        c8246_h,
        "PORT_ENTRY_PINCH",
    )


def test_full_4_piece_chicane_assembly_continuous_alignment(tmp_path: Path) -> None:
    """4-piece chicane C8246 (G) -> C8201 (J) -> C8201 (J) -> C8246 (H) has zero jog."""
    c8246_g, c8246_h, c8201_j = _load_chicane_parts(tmp_path)

    # Piece 1: C8246 (G) at origin
    p1_g = PlacedPiece(
        instance_id="chicane_1_g",
        part_number="C8246 (G)",
        position=(0.0, 0.0),
        rotation_deg=0.0,
    )

    # Piece 2: C8201 (J) #1 mated to C8246 (G) PORT_EXIT_PINCH
    g_exit = get_port_spec(c8246_g, "PORT_EXIT_PINCH")
    assert g_exit is not None
    m2 = compute_strict_port_mating(
        candidate_part_def=c8201_j,
        anchor_world_pos=p1_g.world_point(*g_exit.position),
        anchor_world_normal=p1_g.world_normal(*g_exit.normal),
        candidate_port_id="PORT_EXIT",
        anchor_piece=p1_g,
        anchor_part_def=c8246_g,
        anchor_port_id="PORT_EXIT_PINCH",
    )
    assert m2 is not None and m2.aligned_terminals
    p2_j1 = PlacedPiece(
        instance_id="chicane_2_j1",
        part_number="C8201 (J)",
        position=m2.position,
        rotation_deg=m2.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(
        p1_g, c8246_g, "PORT_EXIT_PINCH", p2_j1, c8201_j, "PORT_EXIT"
    )

    # Piece 3: C8201 (J) #2 mated to C8201 (J) #1 PORT_ENTRY
    j_entry = get_port_spec(c8201_j, "PORT_ENTRY")
    assert j_entry is not None
    m3 = compute_strict_port_mating(
        candidate_part_def=c8201_j,
        anchor_world_pos=p2_j1.world_point(*j_entry.position),
        anchor_world_normal=p2_j1.world_normal(*j_entry.normal),
        candidate_port_id="PORT_EXIT",
        anchor_piece=p2_j1,
        anchor_part_def=c8201_j,
        anchor_port_id="PORT_ENTRY",
    )
    assert m3 is not None and m3.aligned_terminals
    p3_j2 = PlacedPiece(
        instance_id="chicane_3_j2",
        part_number="C8201 (J)",
        position=m3.position,
        rotation_deg=m3.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(p2_j1, c8201_j, "PORT_ENTRY", p3_j2, c8201_j, "PORT_EXIT")

    # Piece 4: C8246 (H) mated to C8201 (J) #2 PORT_ENTRY
    m4 = compute_strict_port_mating(
        candidate_part_def=c8246_h,
        anchor_world_pos=p3_j2.world_point(*j_entry.position),
        anchor_world_normal=p3_j2.world_normal(*j_entry.normal),
        candidate_port_id="PORT_ENTRY_PINCH",
        anchor_piece=p3_j2,
        anchor_part_def=c8201_j,
        anchor_port_id="PORT_ENTRY",
    )
    assert m4 is not None and m4.aligned_terminals
    p4_h = PlacedPiece(
        instance_id="chicane_4_h",
        part_number="C8246 (H)",
        position=m4.position,
        rotation_deg=m4.rotation_deg,
    )
    _assert_zero_jog_terminal_alignment(
        p3_j2, c8201_j, "PORT_ENTRY", p4_h, c8246_h, "PORT_ENTRY_PINCH"
    )
