"""Regression tests for Layer 3 nearest-opposing terminal gap pairing (Task 124)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import GapIndicatorItem, TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthState,
    pair_open_terminals,
)
from modules.track_designer.models import OpenTerminalInfo, PlacedPiece, TrackCircuitGraph


def _make_two_lane_part_def(
    part_number: str,
    *,
    length_mm: float = 100.0,
    lane_pitch_mm: float = 40.7,
    is_powerbase: bool = False,
) -> dict[str, Any]:
    """Build a 2-lane straight part definition with exact Layer 3 slot terminals."""
    half_pitch = lane_pitch_mm / 2.0
    return {
        "part_number": part_number,
        "name": part_number,
        "category": "Powerbase" if is_powerbase else "Straight",
        "is_powerbase": is_powerbase,
        "surface": {
            "length_mm": length_mm,
            "width_mm": lane_pitch_mm * 2.0,
            "outline": [
                {"x": -lane_pitch_mm, "y": 0.0},
                {"x": lane_pitch_mm, "y": 0.0},
                {"x": lane_pitch_mm, "y": length_mm},
                {"x": -lane_pitch_mm, "y": length_mm},
            ],
        },
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "terminals": [
                    {
                        "terminal_id": "PORT_A_L0",
                        "lane_index": 0,
                        "position": {"x": -half_pitch, "y": 0.0},
                    },
                    {
                        "terminal_id": "PORT_A_L1",
                        "lane_index": 1,
                        "position": {"x": half_pitch, "y": 0.0},
                    },
                ],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 0.0, "y": length_mm},
                "normal": {"dx": 0.0, "dy": 1.0},
                "terminals": [
                    {
                        "terminal_id": "PORT_B_L0",
                        "lane_index": 0,
                        "position": {"x": -half_pitch, "y": length_mm},
                    },
                    {
                        "terminal_id": "PORT_B_L1",
                        "lane_index": 1,
                        "position": {"x": half_pitch, "y": length_mm},
                    },
                ],
            },
        ],
        "slots": [
            {
                "start_terminal_id": "PORT_A_L0",
                "end_terminal_id": "PORT_B_L0",
                "bidirectional": True,
                "arc_length_mm": length_mm,
            },
            {
                "start_terminal_id": "PORT_A_L1",
                "end_terminal_id": "PORT_B_L1",
                "bidirectional": True,
                "arc_length_mm": length_mm,
            },
        ],
    }


def _build_two_lane_loop_with_gap(
    *,
    gap_mm: float = 13.2,
    lane_pitch_mm: float = 40.7,
    piece_count: int = 14,
) -> tuple[TrackCircuitGraph, dict[str, dict[str, Any]]]:
    """Build a 2-lane track loop whose closing seam has exact ``gap_mm`` across both lanes.

    With ``gap_mm = 13.2`` and ``lane_pitch_mm = 40.7``, the direct opposing terminal gap
    (``L0 <-> L0`` and ``L1 <-> L1``) is ``13.2 mm`` while the diagonal cross-lane distance
    (``L0 <-> L1``) is ``hypot(13.2, 40.7) ≈ 42.8 mm``.
    """
    pb_def = _make_two_lane_part_def(
        "PB2",
        length_mm=100.0,
        lane_pitch_mm=lane_pitch_mm,
        is_powerbase=True,
    )
    seg_def = _make_two_lane_part_def(
        "SEG2",
        length_mm=100.0,
        lane_pitch_mm=lane_pitch_mm,
        is_powerbase=False,
    )
    defs = {"PB2": pb_def, "SEG2": seg_def}

    graph = TrackCircuitGraph()
    graph.part_lookup = lambda pn: defs.get(pn)

    pb = PlacedPiece(
        instance_id="pb",
        part_number="PB2",
        system_id="test_sys",
        position=(0.0, 0.0),
        rotation_deg=0.0,
    )
    graph.add_piece(pb)

    prev_id = "pb"
    for idx in range(1, piece_count - 1):
        iid = f"seg_{idx}"
        seg = PlacedPiece(
            instance_id=iid,
            part_number="SEG2",
            system_id="test_sys",
            position=(0.0, idx * 100.0),
            rotation_deg=0.0,
        )
        graph.add_piece(seg)
        graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L0", iid, "PORT_A", "PORT_A_L0")
        graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L1", iid, "PORT_A", "PORT_A_L1")
        prev_id = iid

    # Final piece wraps its PORT_B directly opposite pb.PORT_A across ``gap_mm``
    last_id = f"seg_{piece_count - 1}"
    last = PlacedPiece(
        instance_id=last_id,
        part_number="SEG2",
        system_id="test_sys",
        position=(0.0, -100.0 - gap_mm),
        rotation_deg=0.0,
    )
    graph.add_piece(last)
    graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L0", last_id, "PORT_A", "PORT_A_L0")
    graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L1", last_id, "PORT_A", "PORT_A_L1")
    return graph, defs


def test_pair_open_terminals_matches_nearest_opposing_lanes_not_diagonal() -> None:
    """Opposing 2-lane terminals pair L0<->L0 and L1<->L1 (13.2 mm), never diagonally (42.8 mm)."""
    half_pitch = 40.7 / 2.0
    diagonal_mm = math.hypot(13.2, 40.7)
    assert diagonal_mm > 42.0

    # Deliberately reverse list order on piece B to verify list-order independence
    open_terminals = [
        OpenTerminalInfo("p_a", "PORT_B", "PORT_B_L0", 0, (-half_pitch, 0.0), (0.0, 1.0)),
        OpenTerminalInfo("p_a", "PORT_B", "PORT_B_L1", 1, (half_pitch, 0.0), (0.0, 1.0)),
        OpenTerminalInfo("p_b", "PORT_A", "PORT_A_L1", 1, (half_pitch, 13.2), (0.0, -1.0)),
        OpenTerminalInfo("p_b", "PORT_A", "PORT_A_L0", 0, (-half_pitch, 13.2), (0.0, -1.0)),
    ]

    pairs = pair_open_terminals(open_terminals)
    assert len(pairs) == 2

    paired_ids = {(p.terminal_a.terminal_id, p.terminal_b.terminal_id) for p in pairs}
    assert paired_ids == {("PORT_B_L0", "PORT_A_L0"), ("PORT_B_L1", "PORT_A_L1")}
    for match in pairs:
        assert match.gap_mm == pytest.approx(13.2, abs=1e-6)
        assert match.angle_deflection_deg == pytest.approx(0.0, abs=1e-6)


def test_pair_open_terminals_edge_cases() -> None:
    """Handle <2 terminals and non-opposing fallback cleanly."""
    assert pair_open_terminals([]) == []
    single = OpenTerminalInfo("p_a", "PORT_A", "A_L0", 0, (0.0, 0.0), (0.0, -1.0))
    assert pair_open_terminals([single]) == []

    # Orthogonal cross-piece terminals (dot == 0) fall back and report 90 deg deflection
    ortho = [
        OpenTerminalInfo("p_a", "PORT_B", "B_L0", 0, (0.0, 0.0), (0.0, 1.0)),
        OpenTerminalInfo("p_b", "PORT_A", "A_L0", 0, (20.0, 0.0), (1.0, 0.0)),
    ]
    pairs = pair_open_terminals(ortho)
    assert len(pairs) == 1
    assert pairs[0].gap_mm == pytest.approx(20.0, abs=1e-6)
    assert pairs[0].angle_deflection_deg == pytest.approx(90.0, abs=1e-6)


def test_circuit_health_pairs_two_lane_seam_and_closes_within_tolerance() -> None:
    """2-lane loop with 13.2 mm seam (42.8 mm diagonal) pairs at 13.2 mm and closes under 26 mm."""
    graph, _defs = _build_two_lane_loop_with_gap(gap_mm=13.2, lane_pitch_mm=40.7, piece_count=14)
    analyzer = CircuitHealthAnalyzer(
        gap_tolerance_mm=26.0,
        angle_tolerance_deg=5.0,
    )

    report = analyzer.evaluate(graph)
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report.is_closed is True
    assert report.gap_mm == pytest.approx(13.2, abs=0.05)
    assert report.angle_deflection_deg == pytest.approx(0.0, abs=0.05)
    assert len(report.matched_terminal_gaps) == 2
    assert all(m.gap_mm == pytest.approx(13.2, abs=0.05) for m in report.matched_terminal_gaps)


def test_gap_indicator_anchors_to_exact_layer3_slot_terminals(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Open 2-lane seam anchors GapIndicatorItem to exact Layer 3 slot terminal coordinates."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)

    # Register custom 2-lane parts with lane pitch 40.7 mm (diagonal across 13.2 mm gap ≈ 42.8 mm)
    graph, defs = _build_two_lane_loop_with_gap(gap_mm=13.2, lane_pitch_mm=40.7, piece_count=4)
    engine._graph = graph
    orig_lookup = engine.get_part_definition
    monkeypatch.setattr(
        engine,
        "get_part_definition",
        lambda pn: defs.get(pn) or orig_lookup(pn),
    )
    engine._health_analyzer = CircuitHealthAnalyzer(
        gap_tolerance_mm=10.0,
        angle_tolerance_deg=5.0,
    )

    report = engine.evaluate_circuit_health()
    assert report.state == CircuitHealthState.OPEN_CIRCUIT
    assert report.gap_mm == pytest.approx(13.2, abs=0.05)
    assert report.gap_pair is not None
    assert len(report.matched_terminal_gaps) == 2

    # Verify gap_pair is anchored to an exact Layer 3 slot terminal (x = ±20.35), not center x = 0
    pa, pb = report.gap_pair
    assert abs(pa.world_pos[0]) == pytest.approx(40.7 / 2.0, abs=1e-4)
    assert abs(pb.world_pos[0]) == pytest.approx(40.7 / 2.0, abs=1e-4)
    assert pa.world_pos[0] == pytest.approx(pb.world_pos[0], abs=1e-4)

    canvas = TrackCanvas(engine=engine)
    qtbot.addWidget(canvas)
    canvas.show()
    canvas.flush_circuit_analysis()

    indicator = canvas.gap_indicator_item
    assert isinstance(indicator, GapIndicatorItem)
    assert indicator.gap_mm == pytest.approx(13.2, abs=0.05)
    assert abs(indicator.port_a.world_pos[0]) == pytest.approx(40.7 / 2.0, abs=1e-4)
    assert abs(indicator.port_b.world_pos[0]) == pytest.approx(40.7 / 2.0, abs=1e-4)
    assert indicator.port_a.world_pos[0] == pytest.approx(indicator.port_b.world_pos[0], abs=1e-4)
