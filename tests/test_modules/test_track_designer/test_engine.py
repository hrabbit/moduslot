"""Unit tests for TrackDesignerEngine (decoupled background engine)."""

from __future__ import annotations

import pytest

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import TrackBrand, TrackPieceType


def test_engine_crud_and_signals() -> None:
    engine = TrackDesignerEngine(brand=TrackBrand.CARRERA)
    updates: list[dict[str, object]] = []
    engine.circuit_updated.connect(updates.append)

    p1 = engine.add_piece(TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0)
    p2 = engine.add_piece(TrackPieceType.CURVE_R1_45, 345.0, 0.0, 0.0)
    assert len(engine.get_all_pieces()) == 2
    assert len(updates) == 2

    assert engine.connect_pieces(p1, 1, p2, 0)
    assert not engine.connect_pieces(p1, 1, p1, 0)
    assert not engine.connect_pieces(p1, 1, "missing", 0)

    assert engine.move_piece(p2, 400.0, 10.0, 45.0)
    moved = engine.get_piece(p2)
    assert moved is not None
    assert (moved.x, moved.y, moved.angle) == (400.0, 10.0, 45.0)
    assert not engine.move_piece("missing", 0.0, 0.0, 0.0)

    assert engine.disconnect_port(p1, 1)
    assert not engine.disconnect_port(p1, 1)

    assert engine.remove_piece(p2)
    assert not engine.remove_piece(p2)
    assert len(engine.get_all_pieces()) == 1

    engine.clear_circuit()
    assert len(engine.get_all_pieces()) == 0
    # Clearing an already-empty circuit is a no-op
    count_before = len(updates)
    engine.clear_circuit()
    assert len(updates) == count_before


def test_engine_undo_redo_and_history_cap() -> None:
    engine = TrackDesignerEngine(max_history=3)
    assert not engine.can_undo
    assert not engine.can_redo
    assert not engine.undo()
    assert not engine.redo()

    ids = [
        engine.add_piece(TrackPieceType.STRAIGHT_STANDARD, float(i * 100), 0.0, 0.0)
        for i in range(4)
    ]
    assert len(engine.get_all_pieces()) == 4
    assert engine.can_undo

    assert engine.undo()
    assert len(engine.get_all_pieces()) == 3
    assert engine.get_piece(ids[-1]) is None
    assert engine.can_redo

    assert engine.redo()
    assert len(engine.get_all_pieces()) == 4
    assert engine.get_piece(ids[-1]) is not None


def test_engine_snap_target_detection() -> None:
    engine = TrackDesignerEngine()
    p1 = engine.add_piece(TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0)
    # Place p2 near p1's port 1 (345, 0) within 20mm threshold
    p2 = engine.add_piece(TrackPieceType.STRAIGHT_STANDARD, 355.0, 5.0, 12.0)

    snap = engine.find_snap_target(p2, 355.0, 5.0, 12.0, threshold_mm=20.0)
    assert snap is not None
    assert snap["target_piece_id"] == p1
    assert snap["target_port"] == 1
    assert snap["moving_port"] == 0
    assert snap["x"] == pytest.approx(345.0, abs=1e-3)
    assert snap["y"] == pytest.approx(0.0, abs=1e-3)
    assert snap["angle"] == pytest.approx(0.0, abs=1e-3)

    # Snap moving port 1 to p1's port 0 at (0, 0)
    snap_reverse = engine.find_snap_target(p2, -340.0, 4.0, 0.0, threshold_mm=20.0)
    assert snap_reverse is not None
    assert snap_reverse["target_piece_id"] == p1
    assert snap_reverse["target_port"] == 0
    assert snap_reverse["moving_port"] == 1
    assert snap_reverse["x"] == pytest.approx(-345.0, abs=1e-3)
    assert snap_reverse["y"] == pytest.approx(0.0, abs=1e-3)

    # Out of range returns None
    assert engine.find_snap_target(p2, 900.0, 900.0, 0.0, threshold_mm=20.0) is None
    assert engine.find_snap_target("missing", 0.0, 0.0, 0.0) is None


def test_engine_validate_and_serialization() -> None:
    engine = TrackDesignerEngine()
    sequence = [
        TrackPieceType.STRAIGHT_STANDARD,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.STRAIGHT_STANDARD,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
    ]
    x, y, angle = 0.0, 0.0, 0.0
    prev_id: str | None = None
    first_id: str | None = None
    for ptype in sequence:
        pid = engine.add_piece(ptype, x, y, angle)
        if first_id is None:
            first_id = pid
        if prev_id is not None:
            engine.connect_pieces(prev_id, 1, pid, 0)
        piece = engine.get_piece(pid)
        assert piece is not None
        pose = piece.get_port_pose(1)
        x, y, angle = pose.x, pose.y, pose.travel_angle_deg
        prev_id = pid

    assert prev_id is not None and first_id is not None
    engine.connect_pieces(prev_id, 1, first_id, 0)

    validation = engine.validate_circuit()
    assert validation["is_closed_loop"] is True
    assert validation["piece_count"] == 10
    assert validation["gap_distance_mm"] == pytest.approx(0.0, abs=0.1)
    assert validation["warnings"] == []

    exported = engine.export_circuit()
    assert exported["brand"] == TrackBrand.CARRERA.value
    assert len(exported["pieces"]) == 10

    errors: list[str] = []
    engine2 = TrackDesignerEngine()
    engine2.error_occurred.connect(errors.append)
    assert engine2.import_circuit(exported) is True
    assert engine2.validate_circuit()["is_closed_loop"] is True

    assert engine2.import_circuit({"brand": "invalid_brand", "pieces": []}) is False
    assert len(errors) == 1
