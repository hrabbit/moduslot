"""Tests for Layer 2 discrete SlotTerminal snapping and multi-lane lateral offsets."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from PySide6.QtGui import QUndoStack

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.commands import MovePartsCommand, PlacePartCommand
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.placement import get_port_spec
from modules.track_designer.snapping import (
    DEFAULT_SNAP_THRESHOLD_MM,
    solve_terminal_snap_for_part,
)


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_dual_to_dual_full_snap_scalextric_c8205(tmp_path: Path) -> None:
    """Two standard 2-lane Scalextric C8205 straights snap with both L0<->L0 and L1<->L1."""
    engine = _make_engine(tmp_path)
    assert engine.snap_threshold_mm == pytest.approx(DEFAULT_SNAP_THRESHOLD_MM)

    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert p1 is not None

    # Drag second C8205 centered near p1 PORT_B (terminals at (-39, 350) and (+39, 350))
    cand = engine.find_terminal_snap_for_part("C8205", 2.0, 355.0)
    assert cand is not None
    assert cand.position[0] == pytest.approx(0.0, abs=1e-5)
    assert cand.position[1] == pytest.approx(350.0, abs=1e-5)
    assert cand.rotation_deg == pytest.approx(0.0, abs=1e-5)
    assert len(cand.mated_terminals) == 2

    mated_pairs = {(m.candidate_lane_index, m.target_lane_index) for m in cand.mated_terminals}
    assert mated_pairs == {(0, 0), (1, 1)}

    # Place via QUndoStack and verify both terminal pairs are registered
    undo_stack = QUndoStack()
    cmd = PlacePartCommand(engine, "C8205", drop_position=(2.0, 355.0))
    undo_stack.push(cmd)
    p2 = cmd.placed_piece
    assert p2 is not None
    assert p2.position[0] == pytest.approx(0.0, abs=1e-5)
    assert p2.position[1] == pytest.approx(350.0, abs=1e-5)
    assert p2.connected_terminals["PORT_A_L0"] == (p1.instance_id, "PORT_B", "PORT_B_L0")
    assert p2.connected_terminals["PORT_A_L1"] == (p1.instance_id, "PORT_B", "PORT_B_L1")
    assert p1.connected_terminals["PORT_B_L0"] == (p2.instance_id, "PORT_A", "PORT_A_L0")
    assert p1.connected_terminals["PORT_B_L1"] == (p2.instance_id, "PORT_A", "PORT_A_L1")

    # Verify undo / redo round-trip restores terminal topology
    undo_stack.undo()
    assert len(engine.graph) == 1
    p1_after = engine.graph.get_piece(p1.instance_id)
    assert p1_after is not None
    assert p1_after.connected_terminals == {}
    undo_stack.redo()
    assert len(engine.graph) == 2


def test_dual_to_dual_offset_snap_left_and_right_scalextric_and_carrera(tmp_path: Path) -> None:
    """Dragging a 2-lane straight offset by 1 lane snaps L1<->L0 or L0<->L1 by exact lane pitch."""
    engine = _make_engine(tmp_path)

    # --- Scalextric C8205 (lane spacing = 78.0 mm) ---
    s1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    s2 = engine.place_at_position("C8205", 0.0, 500.0, snap=False)
    assert s1 is not None and s2 is not None

    # Drag s2 shifted left by ~78mm so s2.PORT_A_L1 (+39) approaches s1.PORT_B_L0 (-39)
    snap_left_offset = engine.find_snap_for_group([s2.instance_id], dx=-75.0, dy=-145.0)
    assert snap_left_offset is not None
    assert len(snap_left_offset.mated_terminals) == 1
    mate_l = snap_left_offset.mated_terminals[0]
    assert mate_l.candidate_lane_index == 1
    assert mate_l.target_lane_index == 0
    assert snap_left_offset.position[0] == pytest.approx(-78.0, abs=1e-5)
    assert snap_left_offset.position[1] == pytest.approx(350.0, abs=1e-5)

    # Drag s2 shifted right by ~78mm so s2.PORT_A_L0 (-39) approaches s1.PORT_B_L1 (+39)
    snap_right_offset = engine.find_snap_for_group([s2.instance_id], dx=75.0, dy=-145.0)
    assert snap_right_offset is not None
    assert len(snap_right_offset.mated_terminals) == 1
    mate_r = snap_right_offset.mated_terminals[0]
    assert mate_r.candidate_lane_index == 0
    assert mate_r.target_lane_index == 1
    assert snap_right_offset.position[0] == pytest.approx(78.0, abs=1e-5)
    assert snap_right_offset.position[1] == pytest.approx(350.0, abs=1e-5)

    # Commit the right-offset snap and verify opposite terminals remain OPEN
    undo_stack = QUndoStack()
    undo_stack.push(
        MovePartsCommand(engine, [s2.instance_id], 75.0, -145.0, snap_match=snap_right_offset)
    )
    s1_def = engine.get_part_definition("C8205")
    s2_def = engine.get_part_definition("C8205")
    assert s1_def is not None and s2_def is not None
    open_s1 = {t.terminal_id for t in engine.graph.get_open_terminals(s1.instance_id, s1_def)}
    open_s2 = {t.terminal_id for t in engine.graph.get_open_terminals(s2.instance_id, s2_def)}
    assert "PORT_B_L0" in open_s1
    assert "PORT_B_L1" not in open_s1
    assert "PORT_A_L1" in open_s2
    assert "PORT_A_L0" not in open_s2

    # --- Carrera 20509 (lane spacing = 99.0 mm) ---
    engine.new_track()
    c1 = engine.place_at_position("20509", 0.0, 0.0, snap=False)
    c2 = engine.place_at_position("20509", 0.0, 500.0, snap=False)
    assert c1 is not None and c2 is not None

    # Drag c2 left by ~99mm -> c2.PORT_A_L1 (148.5) mates c1.PORT_B_L0 (49.5)
    c_snap_l = engine.find_snap_for_group([c2.instance_id], dx=-96.0, dy=-150.0)
    assert c_snap_l is not None
    assert len(c_snap_l.mated_terminals) == 1
    assert c_snap_l.position[0] == pytest.approx(-99.0, abs=1e-5)
    assert c_snap_l.position[1] == pytest.approx(345.0, abs=1e-5)

    # Drag c2 right by ~99mm -> c2.PORT_A_L0 (49.5) mates c1.PORT_B_L1 (148.5)
    c_snap_r = engine.find_snap_for_group([c2.instance_id], dx=96.0, dy=-150.0)
    assert c_snap_r is not None
    assert len(c_snap_r.mated_terminals) == 1
    assert c_snap_r.position[0] == pytest.approx(99.0, abs=1e-5)
    assert c_snap_r.position[1] == pytest.approx(345.0, abs=1e-5)


def test_single_lane_c7014_snaps_to_left_or_right_lane_and_never_roadbed_center(
    tmp_path: Path,
) -> None:
    """Single-lane C7014 (CA) snaps to L0 when x < 0, L1 when x > 0, and never at roadbed center."""
    engine = _make_engine(tmp_path)
    straight = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert straight is not None
    straight_def = engine.get_part_definition("C8205")
    pit_def = engine.get_part_definition("C7014 (CA)")
    assert straight_def is not None and pit_def is not None

    # 1. Zero Roadbed Center Snaps: exact midpoint (0.0, 350.0) is 39mm from both L0 and L1 (> 30mm)
    center_snap = engine.find_terminal_snap_for_part("C7014 (CA)", 0.0, 350.0)
    assert center_snap is None

    # Also verify via direct solver with a wider threshold that no snap point equals roadbed center
    open_terms = engine.graph.get_all_open_terminals(engine.get_part_definition)
    wide_snap = solve_terminal_snap_for_part(
        pit_def,
        (-1.0, 350.0),
        open_terms,
        snap_threshold_mm=50.0,
    )
    assert wide_snap is not None
    for sx, sy in wide_snap.snap_points:
        assert math.hypot(sx - 0.0, sy - 350.0) > 10.0

    # 2. Drag near x < 0 (-30, 350) -> snaps to Lane 0 (-39, 350)
    left_snap = engine.find_terminal_snap_for_part("C7014 (CA)", -30.0, 350.0)
    assert left_snap is not None
    assert len(left_snap.mated_terminals) == 1
    assert left_snap.mated_terminals[0].target_terminal_id == "PORT_B_L0"
    assert left_snap.snap_points == ((-39.0, 350.0),)

    # 3. Drag near x > 0 (+30, 350) -> snaps to Lane 1 (+39, 350)
    right_snap = engine.find_terminal_snap_for_part("C7014 (CA)", 30.0, 350.0)
    assert right_snap is not None
    assert len(right_snap.mated_terminals) == 1
    assert right_snap.mated_terminals[0].target_terminal_id == "PORT_B_L1"
    assert right_snap.snap_points == ((39.0, 350.0),)

    # 4. Drop C7014 (CA) onto Lane 0 -> verify PORT_B_L1 remains open for a second single-lane part
    pit_left = engine.place_at_position("C7014 (CA)", -35.0, 350.0)
    assert pit_left is not None
    assert pit_left.connected_terminals["PORT_ENTRY_L0"] == (
        straight.instance_id,
        "PORT_B",
        "PORT_B_L0",
    )

    pit_port = get_port_spec(pit_def, "PORT_ENTRY")
    assert pit_port is not None
    wx, wy = pit_left.world_point(*pit_port.terminals[0][2])
    assert wx == pytest.approx(-39.0, abs=1e-5)
    assert wy == pytest.approx(350.0, abs=1e-5)

    # Lane 1 on straight is still open -> a second pit piece can mate onto PORT_B_L1!
    remaining_open = engine.graph.get_open_terminals(straight.instance_id, straight_def)
    remaining_ids = {t.terminal_id for t in remaining_open}
    assert "PORT_B_L0" not in remaining_ids
    assert "PORT_B_L1" in remaining_ids

    pit_right = engine.place_at_position("C7014 (CB)", 35.0, 350.0)
    assert pit_right is not None
    assert pit_right.connected_terminals["PORT_ENTRY_L0"] == (
        straight.instance_id,
        "PORT_B",
        "PORT_B_L1",
    )

    # BFS island traversal reaches all 3 pieces through terminal connections
    island = set(engine.graph.traverse_island(straight.instance_id))
    assert island == {straight.instance_id, pit_left.instance_id, pit_right.instance_id}


def test_single_piece_drag_auto_rotates_to_opposing_normal_and_persists_terminals(
    tmp_path: Path,
) -> None:
    """Dragging a rotated single piece into snap range aligns theta_align and persists terminals."""
    engine = _make_engine(tmp_path)
    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("C8205", 0.0, 400.0, snap=False)
    assert p1 is not None and p2 is not None

    # Rotate p2 by 25 deg before dragging it near p1 PORT_B
    p2.rotation_deg = 25.0
    snap = engine.find_snap_for_group([p2.instance_id], dx=0.0, dy=-48.0)
    assert snap is not None
    assert snap.rotation_deg == pytest.approx(0.0, abs=1e-5)
    assert snap.position[0] == pytest.approx(0.0, abs=1e-5)
    assert snap.position[1] == pytest.approx(350.0, abs=1e-5)

    assert engine.move_pieces([p2.instance_id], 0.0, -48.0, snap_match=snap) is True
    assert p2.rotation_deg == pytest.approx(0.0, abs=1e-5)
    assert len(p2.connected_terminals) == 2

    # Save and reload layout -> connected_terminals survives serialization
    save_file = tmp_path / "terminal_layout.json"
    assert engine.save_track(save_file) is True
    engine.new_track()
    assert engine.load_track(save_file) is True
    reloaded = engine.graph.get_piece(p2.instance_id)
    assert reloaded is not None
    assert reloaded.connected_terminals["PORT_A_L0"] == (p1.instance_id, "PORT_B", "PORT_B_L0")
    assert reloaded.connected_terminals["PORT_A_L1"] == (p1.instance_id, "PORT_B", "PORT_B_L1")

    # Disconnect a single terminal -> leaves the other terminal mated and frees only L0
    assert engine.graph.disconnect_terminal(p2.instance_id, "PORT_A_L0") is True
    assert "PORT_A_L0" not in reloaded.connected_terminals
    assert "PORT_A_L1" in reloaded.connected_terminals


def test_multi_piece_group_drag_snaps_preserving_group_orientation(tmp_path: Path) -> None:
    """Dragging a 2-piece connected group snaps its open terminals without rotating the group."""
    engine = _make_engine(tmp_path)
    anchor = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    g1 = engine.place_at_position("C8205", 0.0, 420.0, snap=False)
    g2 = engine.place_at_position("C8205", 0.0, 770.0, snap=False)
    assert anchor is not None and g1 is not None and g2 is not None
    engine.graph.connect_terminals(
        g1.instance_id,
        "PORT_B",
        "PORT_B_L0",
        g2.instance_id,
        "PORT_A",
        "PORT_A_L0",
    )
    engine.graph.connect_terminals(
        g1.instance_id,
        "PORT_B",
        "PORT_B_L1",
        g2.instance_id,
        "PORT_A",
        "PORT_A_L1",
    )

    # Drag both g1 and g2 upward by -65mm so g1.PORT_A is within 30mm of anchor.PORT_B
    snap = engine.find_snap_for_group([g1.instance_id, g2.instance_id], dx=0.0, dy=-65.0)
    assert snap is not None
    assert len(snap.mated_terminals) == 2
    assert snap.moving_port_id == "PORT_A"

    assert engine.move_pieces([g1.instance_id, g2.instance_id], 0.0, -65.0, snap_match=snap) is True
    assert g1.position[1] == pytest.approx(350.0, abs=1e-4)
    assert g2.position[1] == pytest.approx(700.0, abs=1e-4)
    assert g1.connected_terminals["PORT_A_L0"] == (anchor.instance_id, "PORT_B", "PORT_B_L0")
    assert g1.connected_terminals["PORT_A_L1"] == (anchor.instance_id, "PORT_B", "PORT_B_L1")
