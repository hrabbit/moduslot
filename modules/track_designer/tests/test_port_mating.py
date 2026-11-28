"""Tests for strict Layer 2 port-to-port alignment (bug016.png fix) and zero face snapping."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.placement import (
    compute_strict_port_mating,
    get_port_spec,
    select_default_mating_port,
    verify_terminal_alignment,
)


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_c7014_ca_pit_entry_mates_to_c8201_curve_with_opposing_normals_and_aligned_terminals(
    tmp_path: Path,
) -> None:
    """Appending C7014 (CA) onto C8201 (J) aligns opposing normals and slot terminals."""
    engine = _make_engine(tmp_path)

    curve = engine.place_at_track_head("C8201 (J)")
    assert curve is not None
    assert engine.track_head is not None
    assert engine.track_head.port_id == "PORT_EXIT"

    pit = engine.place_at_track_head("C7014 (CA)")
    assert pit is not None
    assert "PORT_ENTRY" in pit.connected_ports
    assert pit.connected_ports["PORT_ENTRY"] == (curve.instance_id, "PORT_EXIT")

    curve_def = engine.get_part_definition("C8201 (J)")
    pit_def = engine.get_part_definition("C7014 (CA)")
    assert curve_def is not None and pit_def is not None

    curve_port = get_port_spec(curve_def, "PORT_EXIT")
    pit_port = get_port_spec(pit_def, "PORT_ENTRY")
    assert curve_port is not None and pit_port is not None

    # Verify strictly anti-parallel normals (dot product == -1.0)
    na = curve.world_normal(*curve_port.normal)
    nb = pit.world_normal(*pit_port.normal)
    dot = na[0] * nb[0] + na[1] * nb[1]
    assert dot == pytest.approx(-1.0, abs=1e-6)

    # Verify slot terminal pin alignment (C7014 PORT_ENTRY_L0 coincides with C8201 T_EXIT_L0)
    assert verify_terminal_alignment(
        curve,
        curve_def,
        "PORT_EXIT",
        pit,
        pit_def,
        "PORT_ENTRY",
        tolerance_mm=1e-4,
    )

    pit_t0_world = pit.world_point(*pit_port.terminals[0][2])
    curve_terms_world = [curve.world_point(*t[2]) for t in curve_port.terminals]
    min_terminal_dist = min(
        math.hypot(pit_t0_world[0] - cx, pit_t0_world[1] - cy) for cx, cy in curve_terms_world
    )
    assert min_terminal_dist == pytest.approx(0.0, abs=1e-4)


def test_c7014_cb_right_diverge_selects_outer_lane_for_zero_overlap(tmp_path: Path) -> None:
    """C7014 (CB) right diverge aligns its single entry slot onto the matching curve terminal."""
    engine = _make_engine(tmp_path)
    curve = engine.place_at_track_head("C8201 (J)")
    pit_cb = engine.place_at_track_head("C7014 (CB)")
    assert curve is not None and pit_cb is not None

    curve_def = engine.get_part_definition("C8201 (J)")
    pit_def = engine.get_part_definition("C7014 (CB)")
    assert curve_def is not None and pit_def is not None
    assert verify_terminal_alignment(curve, curve_def, "PORT_EXIT", pit_cb, pit_def, "PORT_ENTRY")


def test_zero_face_or_bounding_box_corner_snapping(tmp_path: Path) -> None:
    """Dropping near a piece's side edge or bbox corner never snaps; only Layer 2 ports snap."""
    engine = _make_engine(tmp_path)
    straight = engine.place_at_track_head("20509")
    assert straight is not None

    # 20509 is x in [0, 198], y in [0, 345], ports at (99, 0) and (99, 345).
    # Drop right on the outer side face (0.0, 172.5) and near corner (0.0, 0.0):
    # Both are > 25mm from any Layer 2 ConnectionPort center!
    side_drop = engine.place_at_position("20509", 0.0, 172.5)
    assert side_drop is not None
    assert side_drop.connected_ports == {}
    assert side_drop.position == (0.0, 172.5)

    corner_drop = engine.place_at_position("20509", 0.0, 0.0)
    assert corner_drop is not None
    assert corner_drop.connected_ports == {}
    assert corner_drop.position == (0.0, 0.0)

    # Verify default mating port selection helper on asymmetric part
    pit_def = engine.get_part_definition("C7014 (CA)")
    assert pit_def is not None
    default_port = select_default_mating_port(pit_def)
    assert default_port is not None
    assert default_port.port_id == "PORT_ENTRY"

    mating = compute_strict_port_mating(pit_def, (100.0, 200.0), (1.0, 0.0))
    assert mating is not None
    assert mating.normal_dot == pytest.approx(-1.0, abs=1e-6)
