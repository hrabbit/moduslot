"""Tests for multi-port snapping, global topological reconciliation, and loop closure."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthState,
)
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph
from modules.track_designer.snapping import find_snap_candidate
from modules.track_designer.topology import reconcile_topology


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


# ---------------------------------------------------------------------------
# 1. Bridge Insertion Closure & Multi-Port Visual Snap Preview
# ---------------------------------------------------------------------------
def test_bridge_insertion_closes_both_ends_and_shows_multi_port_indicators(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dropping a 350mm C8205 bridge between Piece A and Piece C mates both ends."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)

    # Piece A at y=0..350, Piece C at y=700..1050 (exact 350mm gap between them)
    piece_a = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    piece_c = engine.place_at_position("C8205", 0.0, 700.0, snap=False)
    assert piece_a is not None and piece_c is not None
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 4

    # Preview dragging a bridge C8205 near Piece A's exit port (0, 350)
    c8205_def = engine.get_part_definition("C8205")
    assert c8205_def is not None
    open_terms = engine.graph.get_all_open_terminals(engine.get_part_definition)
    snap_cand = find_snap_candidate(
        c8205_def,
        (0.0, 352.0),
        open_terms,
        snap_threshold_mm=30.0,
    )
    assert snap_cand is not None
    assert len(snap_cand.mated_terminals) == 2
    assert len(snap_cand.secondary_mated_terminals) == 2
    assert len(snap_cand.all_mated_terminals) == 4
    assert len(snap_cand.snap_points) == 4

    # Drag ghost renders green SnapIndicatorItems across BOTH ends (4 terminal rings)
    ghost = engine.set_drag_ghost("C8205", 0.0, 352.0)
    assert ghost is not None
    assert len(canvas.snap_indicator_items) == 4
    indicator_ys = sorted(round(item.scenePos().y(), 1) for item in canvas.snap_indicator_items)
    assert indicator_ys == [350.0, 350.0, 700.0, 700.0]

    # Drop the bridge piece; both Piece A and Piece C must be mated automatically
    bridge = engine.place_at_position("C8205", 0.0, 352.0, snap=True)
    assert bridge is not None
    connected_neighbors = {other_id for other_id, _p in bridge.connected_ports.values()}
    assert connected_neighbors == {piece_a.instance_id, piece_c.instance_id}
    assert len(engine.graph.get_islands()) == 1
    # Only the two outer ends (Piece A entry & Piece C exit) remain open
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 2


def test_group_drag_bridge_preview_shows_secondary_mates(tmp_path: Path) -> None:
    """Dragging an existing placed piece into a bridge gap detects secondary mates."""
    engine = _make_engine(tmp_path)
    piece_a = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    piece_c = engine.place_at_position("C8205", 0.0, 700.0, snap=False)
    mover = engine.place_at_position("C8205", 200.0, 350.0, snap=False)
    assert piece_a is not None and piece_c is not None and mover is not None

    snap_match = engine.find_snap_for_group([mover.instance_id], dx=-195.0, dy=2.0)
    assert snap_match is not None
    assert len(snap_match.mated_terminals) == 2
    assert len(snap_match.secondary_mated_terminals) == 2
    assert len(snap_match.all_mated_terminals) == 4

    moved = engine.move_pieces([mover.instance_id], -195.0, 2.0, snap_match=snap_match)
    assert moved is True
    assert len(engine.graph.get_islands()) == 1
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 2


# ---------------------------------------------------------------------------
# 2. Move / Keyboard Nudge Reconciliation
# ---------------------------------------------------------------------------
def test_keyboard_nudge_reconciles_two_straights_across_5mm_gap(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Nudging a straight by 5mm into contact automatically mates both pieces."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    qtbot.addWidget(canvas)
    canvas.show()

    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("C8205", 0.0, 355.0, snap=False)
    assert p1 is not None and p2 is not None
    assert len(engine.graph.get_islands()) == 2
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 4

    # Select p2 and nudge upward by 1mm five times using Up arrow key
    engine.select_piece(p2.instance_id)
    for _ in range(5):
        qtbot.keyClick(canvas, Qt.Key.Key_Up)

    assert p2.position[1] == pytest.approx(350.0, abs=1e-6)
    assert len(engine.graph.get_islands()) == 1
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 2
    assert p1.instance_id in {other for other, _ in p2.connected_ports.values()}


def test_rotate_shortcut_and_undo_redo_reconcile_topology(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Rotating a piece with 'R' into alignment mates ports; undo/redo stays consistent."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    qtbot.addWidget(canvas)
    canvas.show()

    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("C8205", 0.0, 350.0, snap=False)
    assert p1 is not None and p2 is not None
    assert len(engine.graph.get_islands()) == 1

    # Rotate p2 by 15 degrees -> detaches
    engine.select_piece(p2.instance_id)
    qtbot.keyClick(canvas, Qt.Key.Key_R)
    assert len(engine.graph.get_islands()) == 2

    # Rotate back by -15 degrees (Shift+R) -> reconciles and re-mates
    qtbot.keyClick(canvas, Qt.Key.Key_R, Qt.KeyboardModifier.ShiftModifier)
    assert len(engine.graph.get_islands()) == 1

    # Undo detaches, Redo re-mates
    undo_stack.undo()
    assert len(engine.graph.get_islands()) == 2
    undo_stack.redo()
    assert len(engine.graph.get_islands()) == 1


# ---------------------------------------------------------------------------
# 3. Oval Loop Closure Regression (bug034.png)
# ---------------------------------------------------------------------------
def _build_bug034_oval(engine: TrackDesignerEngine) -> list[PlacedPiece]:
    """Assemble the exact 10-piece Scalextric oval BOM from bug034.png.

    BOM:
      - 1x C8435      (ARC PRO Digital Powerbase Straight 350mm)
      - 2x C8246 (H)  (Side-Swipe Squeeze Out 350mm)
      - 2x C8201 (J)  (Radius 1 Hairpin Curve 90° Chicane Squeeze)
      - 1x C8205      (Standard Straight 350mm)
      - 4x C8202 (K)  (Radius 1 Curve 45°)
    """
    pieces: list[PlacedPiece] = []

    # Top straight left: C8435 powerbase (y: 0 -> 350, standard 78mm pitch on both ends)
    p_pb = engine.place_at_track_head("C8435")
    assert p_pb is not None
    pieces.append(p_pb)

    # Top straight right: C8246 (H) placed with PORT_EXIT mating to C8435 PORT_EXIT
    # so its PORT_ENTRY_PINCH faces +Y ready for C8201 (J).
    # We snap it via place_at_position near C8435's exit port (78, 350) rotated 180 deg.
    p_sq1 = engine.place_at_position("C8246 (H)", 78.0, 350.0, snap=True)
    assert p_sq1 is not None
    # If snap chose PORT_ENTRY_PINCH instead of PORT_EXIT, orient explicitly to mate PORT_EXIT
    if p_sq1.connected_ports.get("PORT_EXIT") != (p_pb.instance_id, "PORT_EXIT"):
        engine.remove_piece(p_sq1.instance_id)
        p_sq1 = PlacedPiece(
            instance_id=engine.graph.next_instance_id(),
            part_number="C8246 (H)",
            system_id="scalextric_sport_132",
            brand_id="scalextric",
            position=(156.0, 700.0),
            rotation_deg=180.0,
            is_flipped=False,
        )
        engine.graph.add_piece(p_sq1)
        reconcile_topology(engine.graph)
    pieces.append(p_sq1)
    engine.set_track_head(p_sq1.instance_id, "PORT_ENTRY_PINCH")

    # Right 180° hairpin squeeze turn: 2x C8201 (J) (90° + 90°)
    for _ in range(2):
        c_j = engine.place_at_track_head("C8201 (J)")
        assert c_j is not None
        pieces.append(c_j)

    # Bottom straight: C8246 (H) flipped so pinch aligns with outer C8201 (J) lanes
    p_sq2 = engine.place_at_track_head("C8246 (H)", is_flipped=True)
    assert p_sq2 is not None
    pieces.append(p_sq2)

    # Bottom straight: C8205 standard 350mm straight
    p_st = engine.place_at_track_head("C8205")
    assert p_st is not None
    pieces.append(p_st)

    # Left 180° turn: 4x C8202 (K) (4 x 45° = 180°), last piece closes back into C8435!
    for _ in range(4):
        c_k = engine.place_at_track_head("C8202 (K)")
        assert c_k is not None
        pieces.append(c_k)

    return pieces


def test_bug034_oval_loop_closure_and_health_dock(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Exact BOM from bug034.png closes with 0 open ports, 0.0mm gap, and Closed Circuit status."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)

    pieces = _build_bug034_oval(engine)
    assert len(pieces) == 10

    # Verify exact BOM counts
    metrics = engine.compute_circuit_metrics()
    bom_map = {str(entry["sku"]): int(entry["qty"]) for entry in metrics["bom"]}
    assert bom_map == {
        "C8201 (J)": 2,
        "C8202 (K)": 4,
        "C8205": 1,
        "C8246 (H)": 2,
        "C8435": 1,
    }

    # Global topological reconciliation must have 0 open ports
    assert reconcile_topology(engine.graph) == 0
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 0

    # CircuitHealthAnalyzer evaluates exact Closed Circuit with non-zero lane metrics
    analyzer = CircuitHealthAnalyzer()
    report = analyzer.evaluate(engine.graph)
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT
    assert report.status == "Closed Circuit"
    assert report.status_chip == "✓ Closed Circuit"
    assert report.is_closed is True
    assert report.is_slop_closed is False
    assert report.has_powerbase is True
    assert report.electrically_continuous is True
    assert report.open_port_count == 0
    assert report.gap_mm == pytest.approx(0.0, abs=1e-6)
    assert report.angle_deflection_deg == pytest.approx(0.0, abs=1e-6)
    assert report.lane_lengths_m["Lane 1"] > 0.0
    assert report.lane_lengths_m["Lane 2"] > 0.0

    # Properties dock displays Closed Circuit and 0.0 mm gap / 0.0° deflection
    engine.select_piece(None)
    assert dock.health_status_label.text() == "✓ Closed Circuit"
    assert "0 open port(s)" in dock.health_detail_label.text()
    assert "Gap: 0.0 mm | Deflection: 0.0°" in dock.health_detail_label.text()
    assert "Lane 1:" in dock.lane_metrics_label.text()
    assert "Lane 2:" in dock.lane_metrics_label.text()


def test_load_track_reconciles_unmated_closing_seam(tmp_path: Path) -> None:
    """Loading a saved layout whose closing seam was not persisted reconciles to 0 open ports."""
    engine = _make_engine(tmp_path)
    pieces = _build_bug034_oval(engine)
    # Artificially disconnect the closing seam before serializing to simulate legacy bug034 save
    engine.graph.disconnect_port(pieces[-1].instance_id, "PORT_B")
    assert len(engine.graph.get_all_open_ports(engine.get_part_definition)) == 2

    save_path = tmp_path / "bug034_unreconciled.json"
    save_path.write_text(json.dumps(engine.graph.to_dict(), indent=2), encoding="utf-8")

    # Loading must automatically run reconcile_topology() and close the seam
    engine2 = _make_engine(tmp_path)
    assert engine2.load_track(save_path) is True
    assert len(engine2.graph.get_all_open_ports(engine2.get_part_definition)) == 0
    report = engine2.evaluate_circuit_health()
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT


# ---------------------------------------------------------------------------
# 4. Slop Tolerance Loop Closure & Virtual Conductor Bridge
# ---------------------------------------------------------------------------
def test_slop_tolerance_closure_and_virtual_bridge_continuity(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """A 2-open-port loop within 15mm / 5° transitions to Closed Circuit (Slop)."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)

    pieces = _build_bug034_oval(engine)
    # Disconnect closing seam and shift the last curve by 6.0mm (within 15mm slop, > 1mm reconcile)
    closing_piece = pieces[-1]
    engine.graph.disconnect_port(closing_piece.instance_id, "PORT_B")
    closing_piece.position = (closing_piece.position[0], closing_piece.position[1] + 6.0)
    # Re-evaluate without touching other connections
    report = CircuitHealthAnalyzer().evaluate(engine.graph)
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report.status == "Closed Circuit (Slop)"
    assert report.status_chip == "✓ Closed Circuit (Slop)"
    assert report.is_closed is True
    assert report.is_slop_closed is True
    assert report.electrically_continuous is True
    assert report.slop_bridge is not None
    assert report.gap_mm == pytest.approx(6.0, abs=0.5)
    assert report.angle_deflection_deg == pytest.approx(0.0, abs=0.5)
    assert report.lane_lengths_m["Lane 1"] > 0.0
    assert report.lane_lengths_m["Lane 2"] > 0.0

    engine.select_piece(None)
    engine.circuit_changed.emit()
    assert dock.health_status_label.text().startswith("✓ Closed Circuit (Slop: 6.0 mm / Max:")
    assert "Gap: 6.0 mm (Max Allowed:" in dock.health_detail_label.text()
    assert "Deflection: 0.0° (Max:" in dock.health_detail_label.text()

    # Shift beyond dynamic slop ceiling (28mm > 25mm) -> genuine Open Circuit
    closing_piece.position = (closing_piece.position[0], closing_piece.position[1] + 22.0)
    open_report = CircuitHealthAnalyzer().evaluate(engine.graph)
    assert open_report.state == CircuitHealthState.OPEN_CIRCUIT
    assert open_report.status_chip == "⚠️ Open Circuit"
    assert open_report.is_closed is False
    assert open_report.electrically_continuous is False
    assert open_report.slop_bridge is None


# ---------------------------------------------------------------------------
# 5. Edge Cases & Topology Guards
# ---------------------------------------------------------------------------
def test_reconcile_topology_edge_cases_and_asymmetric_pit_lane(tmp_path: Path) -> None:
    """Verify engine/graph overloads, TypeError guard, legacy port-only, and asymmetric pit lane."""
    engine = _make_engine(tmp_path)

    # Empty graph returns 0
    assert reconcile_topology(engine) == 0
    assert reconcile_topology(engine.graph) == 0

    # Invalid object raises TypeError
    bad_graph: Any = "not_a_graph"
    with pytest.raises(TypeError):
        reconcile_topology(bad_graph)
    with pytest.raises(TypeError):
        CircuitHealthAnalyzer().evaluate(bad_graph)

    # Graph with no part_lookup returns 0 gracefully
    bare_graph = TrackCircuitGraph()
    assert reconcile_topology(bare_graph) == 0

    # Asymmetric lane count: 1-lane pit diverter C7014 (CA) touching Lane 0 of 2-lane C8205
    main = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert main is not None
    pit = engine.place_at_position("C7014 (CA)", 39.0, 350.0, snap=True)
    assert pit is not None
    # Disconnect and reconcile to verify Case C (asymmetric lane count) in topology.py
    engine.graph.disconnect_port(pit.instance_id, "PORT_ENTRY")
    assert len(pit.connected_terminals) == 0
    assert reconcile_topology(engine.graph) == 1
    assert len(pit.connected_terminals) >= 1

    # Legacy port-only parts (no terminals defined) reconcile via origin distance + opposing normals
    legacy_def: dict[str, Any] = {
        "part_number": "LEGACY_1",
        "ports": [
            {"port_id": "A", "position": {"x": 0.0, "y": 0.0}, "normal": {"dx": 0.0, "dy": -1.0}},
            {"port_id": "B", "position": {"x": 0.0, "y": 100.0}, "normal": {"dx": 0.0, "dy": 1.0}},
        ],
    }
    lg = TrackCircuitGraph()
    lg.add_piece(PlacedPiece(instance_id="p1", part_number="LEGACY_1", position=(0.0, 0.0)))
    lg.add_piece(PlacedPiece(instance_id="p2", part_number="LEGACY_1", position=(0.0, 100.0)))
    assert reconcile_topology(lg, part_lookup=lambda _pn: legacy_def) == 1
    p1_leg = lg.get_piece("p1")
    assert p1_leg is not None
    assert p1_leg.connected_ports["B"] == ("p2", "A")


def test_reconcile_rejects_misaligned_angle_and_lateral_offset(tmp_path: Path) -> None:
    """Ports with non-opposing normals or shifted sideways by one lane must NOT falsely mate."""
    engine = _make_engine(tmp_path)
    p1 = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    # Shifted sideways by 78mm (only 1 of 2 lanes touches, port origins 78mm apart)
    p2 = engine.place_at_position("C8205", 78.0, 350.0, snap=False)
    assert p1 is not None and p2 is not None
    assert p1.connected_ports == {}
    assert p2.connected_ports == {}
    assert reconcile_topology(engine.graph) == 0

    # Rotated by 10° (> 2° angle tolerance) at same port origin -> must NOT mate
    p3 = PlacedPiece(
        instance_id=engine.graph.next_instance_id(),
        part_number="C8205",
        position=(0.0, 350.0),
        rotation_deg=10.0,
    )
    engine.graph.add_piece(p3)
    assert reconcile_topology(engine.graph) == 0
    assert math.isfinite(engine.evaluate_circuit_health().gap_mm)


def test_health_analyzer_engine_overload_and_properties(tmp_path: Path) -> None:
    """Verify CircuitHealthAnalyzer accepts an engine, exposes tolerances, and handles 1 port."""
    engine = _make_engine(tmp_path)
    analyzer = CircuitHealthAnalyzer(gap_tolerance_mm=12.0, angle_tolerance_deg=4.0)
    assert analyzer.gap_tolerance_mm == 12.0
    assert analyzer.angle_tolerance_deg == 4.0

    # Empty engine
    empty_report = analyzer.evaluate(engine)
    assert empty_report.state == CircuitHealthState.EMPTY
    assert empty_report.piece_count == 0

    # Single piece with 1 open port (e.g. one port artificially mated to itself or missing def)
    single_port_def: dict[str, Any] = {
        "part_number": "ENDCAP_1",
        "surface": {"length_mm": 100.0},
        "slots": [{"arc_length_mm": 0.0}],
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
            }
        ],
    }
    g = TrackCircuitGraph()
    g.add_piece(PlacedPiece(instance_id="p1", part_number="ENDCAP_1", position=(0.0, 0.0)))
    rep = analyzer.evaluate(g, part_lookup=lambda _pn: single_port_def)
    assert rep.state == CircuitHealthState.OPEN_CIRCUIT
    assert rep.subtitle == "1 open port(s)"
    assert rep.lane_lengths_m["Lane 1"] == pytest.approx(0.1, abs=1e-6)
