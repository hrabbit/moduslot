"""Alignment tests for Scalextric Digital Pit Lane (525mm) vs 3x C7016 (CC) half straights."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.placement import get_port_spec


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def _terminal_world_xy(
    engine: TrackDesignerEngine,
    instance_id: str,
    port_id: str,
    terminal_id: str,
) -> tuple[float, float]:
    piece = engine.graph.get_piece(instance_id)
    assert piece is not None
    part_def = engine.get_part_definition(piece.part_number)
    assert part_def is not None
    spec = get_port_spec(part_def, port_id)
    assert spec is not None
    for term_id, _lane_idx, (lx, ly) in spec.terminals:
        if term_id == terminal_id:
            return piece.world_point(lx, ly)
    raise AssertionError(f"Terminal {terminal_id!r} not found on {port_id!r}")


def test_bug018_powerbase_c7014_ca_aligns_with_three_c7016_cc(tmp_path: Path) -> None:
    """C8435 (350mm) + C7014 (CA) (525mm) aligns identically with C8435 + 3x C7016 (CC) (525mm)."""
    engine = _make_engine(tmp_path)

    # 1. Place ARC PRO Powerbase (C8435, 350mm, x in [0, 156]) at (-78, 0) -> lanes at x=-39/+39
    powerbase = engine.place_at_position("C8435", -78.0, 0.0, snap=False)
    assert powerbase is not None

    # 2. Snap C7014 (CA) (525mm) onto Powerbase left lane (T_EXIT_L0 at (-39, 350))
    #    C7014 (CA) PORT_ENTRY_L0 is at local (+39, 0), so snapped origin is (-78, 350).
    pit_in = engine.place_at_position("C7014 (CA)", -37.0, 352.0, snap=True)
    assert pit_in is not None
    assert pit_in.position[0] == pytest.approx(-78.0, abs=1e-5)
    assert pit_in.position[1] == pytest.approx(350.0, abs=1e-5)
    assert pit_in.rotation_deg == pytest.approx(0.0, abs=1e-5)

    # 3. Snap 3x C7016 (CC) (175mm each) onto Powerbase right lane (T_EXIT_L1 at (+39, 350))
    #    C7016 (CC) PORT_A_L0 is at local (+39, 0); snapped origins: (0, 350), (0, 525), (0, 700).
    half_1 = engine.place_at_position("C7016 (CC)", 41.0, 352.0, snap=True)
    assert half_1 is not None
    assert half_1.position == pytest.approx((0.0, 350.0), abs=1e-5)

    half_2 = engine.place_at_position("C7016 (CC)", 41.0, 527.0, snap=True)
    assert half_2 is not None
    assert half_2.position == pytest.approx((0.0, 525.0), abs=1e-5)

    half_3 = engine.place_at_position("C7016 (CC)", 41.0, 702.0, snap=True)
    assert half_3 is not None
    assert half_3.position == pytest.approx((0.0, 700.0), abs=1e-5)

    # 4. Verify exit y-coordinates match identically: 350 + 525 == 875 and 350 + 3*175 == 875
    pit_main_exit = _terminal_world_xy(
        engine, pit_in.instance_id, "PORT_MAIN_EXIT", "PORT_MAIN_EXIT_L0"
    )
    pit_branch_exit = _terminal_world_xy(
        engine, pit_in.instance_id, "PORT_PIT_EXIT", "PORT_PIT_EXIT_L0"
    )
    third_straight_exit = _terminal_world_xy(engine, half_3.instance_id, "PORT_B", "PORT_B_L0")

    assert pit_main_exit[1] == pytest.approx(875.0, abs=1e-6)
    assert pit_branch_exit[1] == pytest.approx(875.0, abs=1e-6)
    assert third_straight_exit[1] == pytest.approx(875.0, abs=1e-6)
    assert (third_straight_exit[1] - pit_main_exit[1]) == pytest.approx(0.0, abs=1e-6)
    assert (third_straight_exit[1] - pit_branch_exit[1]) == pytest.approx(0.0, abs=1e-6)

    # 5. Verify zero gap / zero deflection by snapping a dual-lane C8205 across both exit terminals
    closing_straight = engine.place_at_position("C8205", -37.0, 877.0, snap=True)
    assert closing_straight is not None
    assert closing_straight.position[0] == pytest.approx(0.0, abs=1e-5)
    assert closing_straight.position[1] == pytest.approx(875.0, abs=1e-5)
    assert closing_straight.rotation_deg == pytest.approx(0.0, abs=1e-5)

    c8205_l0 = _terminal_world_xy(engine, closing_straight.instance_id, "PORT_A", "PORT_A_L0")
    c8205_l1 = _terminal_world_xy(engine, closing_straight.instance_id, "PORT_A", "PORT_A_L1")
    assert c8205_l0 == pytest.approx(pit_main_exit, abs=1e-6)
    assert c8205_l1 == pytest.approx(third_straight_exit, abs=1e-6)


def test_c7015_ca_pit_merge_aligns_with_three_c7016_cc(tmp_path: Path) -> None:
    """C7015 (CA) (525mm) exit port aligns identically in y with 3x C7016 (CC) (525mm)."""
    engine = _make_engine(tmp_path)

    pit_out = engine.place_at_position("C7015 (CA)", -78.0, 0.0, snap=False)
    assert pit_out is not None

    h1 = engine.place_at_position("C7016 (CC)", 0.0, 0.0, snap=False)
    assert h1 is not None
    h2 = engine.place_at_position("C7016 (CC)", 40.0, 176.0, snap=True)
    assert h2 is not None
    h3 = engine.place_at_position("C7016 (CC)", 40.0, 351.0, snap=True)
    assert h3 is not None

    pit_exit = _terminal_world_xy(engine, pit_out.instance_id, "PORT_EXIT", "PORT_EXIT_L0")
    h3_exit = _terminal_world_xy(engine, h3.instance_id, "PORT_B", "PORT_B_L0")

    assert pit_exit[1] == pytest.approx(525.0, abs=1e-6)
    assert h3_exit[1] == pytest.approx(525.0, abs=1e-6)
    assert (h3_exit[1] - pit_exit[1]) == pytest.approx(0.0, abs=1e-6)
