"""Tests for placement alignment math, canvas center fallback, snapping, ghosting, and F flip."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_canvas_center_fallback_and_click_to_append_chain(tmp_path: Path) -> None:
    """First piece places at (0, 0); subsequent pieces mate cleanly along the chain."""
    engine = _make_engine(tmp_path)

    first = engine.place_at_track_head("20509")
    assert first is not None
    assert first.position == (0.0, 0.0)
    assert first.rotation_deg == pytest.approx(0.0)
    assert engine.is_dirty is True

    # Append a 60-degree curve (20571) to the straight's PORT_B
    curve = engine.place_at_track_head("20571")
    assert curve is not None
    assert "PORT_A" in curve.connected_ports
    assert curve.connected_ports["PORT_A"] == (first.instance_id, "PORT_B")
    assert first.connected_ports["PORT_B"] == (curve.instance_id, "PORT_A")

    # Verify curve PORT_A world coordinates coincide with first PORT_B (99, 345)
    curve_def = engine.get_part_definition("20571")
    assert curve_def is not None
    port_a = curve_def["ports"][0]
    wx, wy = curve.world_point(port_a["position"]["x"], port_a["position"]["y"])
    wnx, wny = curve.world_normal(port_a["normal"]["dx"], port_a["normal"]["dy"])
    assert wx == pytest.approx(99.0, abs=1e-5)
    assert wy == pytest.approx(345.0, abs=1e-5)
    assert wnx == pytest.approx(0.0, abs=1e-5)
    assert wny == pytest.approx(-1.0, abs=1e-5)


def test_ghost_preview_and_real_time_f_flip(tmp_path: Path) -> None:
    """Hovering a palette part produces a ghost preview and pressing F flips it live."""
    engine = _make_engine(tmp_path)

    # Empty canvas ghost falls back to (0, 0)
    ghost = engine.set_ghost_candidate("20571")
    assert ghost is not None
    assert ghost.position == (0.0, 0.0)
    assert ghost.is_flipped is False

    # Flip candidate via F while hovering
    assert engine.flip_active() is True
    assert engine.candidate_flipped is True
    assert engine.ghost_preview is not None
    assert engine.ghost_preview.is_flipped is True

    # Dismiss ghost preview
    engine.clear_ghost_candidate()
    assert engine.ghost_preview is None


def test_flipping_placed_curve_preserves_connected_anchor(tmp_path: Path) -> None:
    """Selecting a placed curve and pressing F inverts curve direction around its mated port."""
    engine = _make_engine(tmp_path)
    straight = engine.place_at_track_head("20509")
    curve = engine.place_at_track_head("20571", is_flipped=False)
    assert straight is not None and curve is not None

    curve_def = engine.get_part_definition("20571")
    assert curve_def is not None
    port_a = curve_def["ports"][0]
    port_b = curve_def["ports"][1]

    anchor_before = curve.world_point(port_a["position"]["x"], port_a["position"]["y"])
    exit_before = curve.world_point(port_b["position"]["x"], port_b["position"]["y"])

    engine.select_piece(curve.instance_id)
    assert engine.flip_active() is True
    assert curve.is_flipped is True

    anchor_after = curve.world_point(port_a["position"]["x"], port_a["position"]["y"])
    exit_after = curve.world_point(port_b["position"]["x"], port_b["position"]["y"])

    # Anchor port stays locked on the mated joint (99, 345)
    assert anchor_after[0] == pytest.approx(anchor_before[0], abs=1e-5)
    assert anchor_after[1] == pytest.approx(anchor_before[1], abs=1e-5)
    # Exit port swings symmetrically to the opposite side of x = 99
    assert exit_after[0] != pytest.approx(exit_before[0], abs=1.0)
    assert abs(exit_after[0] - 99.0) == pytest.approx(abs(exit_before[0] - 99.0), abs=1e-4)
    assert exit_after[1] == pytest.approx(exit_before[1], abs=1e-4)


def test_drag_and_drop_placement_with_magnetic_snap_and_free_drop(tmp_path: Path) -> None:
    """Dropping within 25mm of an open port snaps; dropping far away creates a new island."""
    engine = _make_engine(tmp_path)
    p1 = engine.place_at_track_head("20509")
    assert p1 is not None

    # Drag ghost near PORT_B (99, 345) within 25mm threshold -> snaps!
    drag_ghost = engine.set_drag_ghost("20509", 105.0, 355.0)
    assert drag_ghost is not None
    assert drag_ghost.snapped_port is not None
    assert drag_ghost.snapped_port.instance_id == p1.instance_id

    # Drop within 25mm -> magnetically mates to p1:PORT_B
    snapped = engine.place_at_position("20509", 105.0, 355.0)
    assert snapped is not None
    assert snapped.connected_ports.get("PORT_A") == (p1.instance_id, "PORT_B")

    # Drop far away (1500, 1500) -> free placement as a separate island
    free_piece = engine.place_at_position("20509", 1500.0, 1500.0)
    assert free_piece is not None
    assert free_piece.connected_ports == {}
    assert free_piece.position == (1500.0, 1500.0)
    assert len(engine.graph.get_islands()) == 2

    # Save & reload layout round-trip
    save_path = tmp_path / "layout.json"
    assert engine.save_track(save_path) is True
    assert engine.is_dirty is False

    engine.new_track()
    assert len(engine.graph) == 0
    assert engine.load_track(save_path) is True
    assert len(engine.graph) == 3
    assert engine.track_head is not None
    assert math.isfinite(engine.track_head.world_pos[0])

    # Deleting selected piece cleans up graph and updates dirty state
    engine.select_piece(free_piece.instance_id)
    assert engine.delete_selected() is True
    assert len(engine.graph) == 2
    assert engine.is_dirty is True
