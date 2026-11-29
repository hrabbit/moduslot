"""Tests for the Specification Section 5.1 directed multigraph reachability solver."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthState,
    is_powerbase_part,
)
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def _build_digital_pit_lane_circuit(engine: TrackDesignerEngine) -> dict[str, PlacedPiece]:
    """Assemble a closed digital circuit with Powerbase, X-Changer, and 1:2/2:1 Pit Lane.

    Topology (all discrete Layer 2 terminals mated cleanly):
      * ``pb``   (`C8435` Powerbase) -> ``lc`` (`C7036` Double Lane Changer)
      * ``lc`` Lane 0 -> ``pit_div`` (`C7014 (CA)` 1:2 Pit Diverger):
          - ``PORT_MAIN_EXIT_L0`` -> ``main_s`` (`C7016 (CC)`) -> ``pit_mrg.PORT_MAIN_ENTRY_L0``
          - ``PORT_PIT_EXIT_L0``  -> ``pit_s``  (`C7016 (CC)`) -> ``pit_mrg.PORT_PIT_ENTRY_L0``
      * ``pit_mrg`` (`C7015 (CA)` 2:1 Pit Merge) ``PORT_EXIT_L0`` -> ``pb.T_ENTRY_L0``
      * ``lc`` Lane 1 -> ``outer_s`` (`C7016 (CC)`) -> ``pb.T_ENTRY_L1``
    """
    g = engine.graph
    pb = PlacedPiece(instance_id="pb", part_number="C8435", system_id="scalextric_sport_132")
    lc = PlacedPiece(
        instance_id="lc",
        part_number="C7036",
        system_id="scalextric_sport_132",
        position=(78.0, 350.0),
    )
    pit_div = PlacedPiece(
        instance_id="pit_div",
        part_number="C7014 (CA)",
        system_id="scalextric_sport_132",
        position=(0.0, 875.0),
    )
    main_s = PlacedPiece(
        instance_id="main_s",
        part_number="C7016 (CC)",
        system_id="scalextric_sport_132",
        position=(0.0, 1400.0),
    )
    pit_s = PlacedPiece(
        instance_id="pit_s",
        part_number="C7016 (CC)",
        system_id="scalextric_sport_132",
        position=(-78.0, 1400.0),
    )
    pit_mrg = PlacedPiece(
        instance_id="pit_mrg",
        part_number="C7015 (CA)",
        system_id="scalextric_sport_132",
        position=(0.0, 1575.0),
    )
    outer_s = PlacedPiece(
        instance_id="outer_s",
        part_number="C7016 (CC)",
        system_id="scalextric_sport_132",
        position=(78.0, 875.0),
    )
    for piece in (pb, lc, pit_div, main_s, pit_s, pit_mrg, outer_s):
        g.add_piece(piece)

    # Powerbase -> Lane Changer (both lanes)
    g.connect_terminals("pb", "PORT_EXIT", "T_EXIT_L0", "lc", "PORT_ENTRY", "PORT_ENTRY_L0")
    g.connect_terminals("pb", "PORT_EXIT", "T_EXIT_L1", "lc", "PORT_ENTRY", "PORT_ENTRY_L1")

    # Lane 0 -> Pit Diverger -> (Main straight + Pit straight) -> Pit Merge -> Powerbase Entry L0
    g.connect_terminals("lc", "PORT_EXIT", "PORT_EXIT_L0", "pit_div", "PORT_ENTRY", "PORT_ENTRY_L0")
    g.connect_terminals(
        "pit_div", "PORT_MAIN_EXIT", "PORT_MAIN_EXIT_L0", "main_s", "PORT_A", "PORT_A_L0"
    )
    g.connect_terminals(
        "pit_div", "PORT_PIT_EXIT", "PORT_PIT_EXIT_L0", "pit_s", "PORT_A", "PORT_A_L0"
    )
    g.connect_terminals(
        "main_s", "PORT_B", "PORT_B_L0", "pit_mrg", "PORT_MAIN_ENTRY", "PORT_MAIN_ENTRY_L0"
    )
    g.connect_terminals(
        "pit_s", "PORT_B", "PORT_B_L0", "pit_mrg", "PORT_PIT_ENTRY", "PORT_PIT_ENTRY_L0"
    )
    g.connect_terminals("pit_mrg", "PORT_EXIT", "PORT_EXIT_L0", "pb", "PORT_ENTRY", "T_ENTRY_L0")

    # Lane 1 -> Outer Single-Lane Straight -> Powerbase Entry L1
    g.connect_terminals("lc", "PORT_EXIT", "PORT_EXIT_L1", "outer_s", "PORT_A", "PORT_A_L0")
    g.connect_terminals("outer_s", "PORT_B", "PORT_B_L0", "pb", "PORT_ENTRY", "T_ENTRY_L1")

    return {
        "pb": pb,
        "lc": lc,
        "pit_div": pit_div,
        "main_s": main_s,
        "pit_s": pit_s,
        "pit_mrg": pit_mrg,
        "outer_s": outer_s,
    }


def test_pit_lane_circuit_ignores_inert_offset_ports_and_closes(tmp_path: Path) -> None:
    """Completed digital circuit with C7014/C7015/C7016/C7036 and inert ports is Closed Circuit."""
    engine = _make_engine(tmp_path)
    _build_digital_pit_lane_circuit(engine)

    # Add an extra asymmetric/unreachable piece with open ports that no car from PB can reach
    inert_piece = PlacedPiece(
        instance_id="inert_spur",
        part_number="C7016 (CC)",
        system_id="scalextric_sport_132",
        position=(500.0, 500.0),
    )
    engine.graph.add_piece(inert_piece)

    report = CircuitHealthAnalyzer().evaluate(engine)
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT
    assert report.status_chip == "✓ Closed Circuit"
    assert report.is_closed is True
    assert report.has_powerbase is True
    assert report.electrically_continuous is True
    assert report.open_port_count == 0
    assert len(report.reachable_open_ports) == 0
    assert len(report.inert_open_ports) == 2
    assert {p.instance_id for p in report.inert_open_ports} == {"inert_spur"}
    assert "inert_spur" not in report.reachable_piece_ids
    assert report.lane_lengths_m["Lane 1"] > 0.0


def test_intentional_break_in_racing_slot_reports_open_circuit_and_gap(tmp_path: Path) -> None:
    """Breaking a racing slot reports Open Circuit and identifies the exact reachable gap."""
    engine = _make_engine(tmp_path)
    _build_digital_pit_lane_circuit(engine)

    # Also add an inert piece far away to verify it is excluded from gap calculations
    engine.graph.add_piece(
        PlacedPiece(
            instance_id="inert_spur",
            part_number="C7016 (CC)",
            system_id="scalextric_sport_132",
            position=(5000.0, 5000.0),
        )
    )

    # Disconnect the main straight from pit_mrg and shift it slightly to create a 40 mm gap
    engine.graph.disconnect_terminal("main_s", "PORT_B_L0")
    main_s = engine.graph.get_piece("main_s")
    assert main_s is not None
    main_s.position = (0.0, 1360.0)

    report = CircuitHealthAnalyzer().evaluate(engine)
    assert report.state == CircuitHealthState.OPEN_CIRCUIT
    assert report.status_chip == "⚠️ Open Circuit"
    assert report.is_closed is False
    assert report.electrically_continuous is False
    assert report.open_port_count == 2
    assert report.gap_pair is not None
    assert {report.gap_pair[0].instance_id, report.gap_pair[1].instance_id} == {
        "main_s",
        "pit_mrg",
    }
    assert report.gap_mm == pytest.approx(40.0, abs=1.0)
    assert report.gap_midpoint is not None
    assert {p.instance_id for p in report.inert_open_ports} == {"inert_spur"}


def test_unconnected_pit_branch_dead_end_flags_open_circuit(tmp_path: Path) -> None:
    """Leaving the C7014 pit diverge branch open is reachable from PB and flags Open Circuit."""
    engine = _make_engine(tmp_path)
    _build_digital_pit_lane_circuit(engine)
    engine.graph.remove_piece("pit_s")

    report = CircuitHealthAnalyzer().evaluate(engine)
    assert report.state == CircuitHealthState.OPEN_CIRCUIT
    assert report.is_closed is False
    assert any(p.instance_id == "pit_div" for p in report.reachable_open_ports)


def test_missing_powerbase_flags_warning_and_explicit_is_powerbase_flag() -> None:
    """Explicit ``is_powerbase: True`` metadata is recognized; absence flags Missing Powerbase."""
    custom_pb: dict[str, Any] = {
        "part_number": "CUSTOM_PB",
        "is_powerbase": True,
        "surface": {"length_mm": 200.0},
        "ports": [
            {
                "port_id": "PORT_ENTRY",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "terminals": [
                    {
                        "terminal_id": "T_IN",
                        "lane_index": 0,
                        "position": {"x": 0.0, "y": 0.0},
                    }
                ],
            },
            {
                "port_id": "PORT_EXIT",
                "position": {"x": 0.0, "y": 200.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "terminals": [
                    {
                        "terminal_id": "T_OUT",
                        "lane_index": 0,
                        "position": {"x": 0.0, "y": 200.0},
                    }
                ],
            },
        ],
        "slots": [
            {
                "slot_id": "S0",
                "start_terminal_id": "T_IN",
                "end_terminal_id": "T_OUT",
                "bidirectional": True,
            }
        ],
    }
    plain_seg: dict[str, Any] = {
        "part_number": "PLAIN_SEG",
        "surface": {"length_mm": 200.0},
        "ports": custom_pb["ports"],
        "slots": custom_pb["slots"],
    }

    assert is_powerbase_part(custom_pb) is True
    assert is_powerbase_part(plain_seg) is False

    # Closed loop with no powerbase -> flags Missing Powerbase
    g_no_pb = TrackCircuitGraph()
    g_no_pb.add_piece(PlacedPiece(instance_id="a", part_number="PLAIN_SEG"))
    g_no_pb.add_piece(PlacedPiece(instance_id="b", part_number="PLAIN_SEG"))
    g_no_pb.connect_terminals("a", "PORT_EXIT", "T_OUT", "b", "PORT_ENTRY", "T_IN")
    g_no_pb.connect_terminals("b", "PORT_EXIT", "T_OUT", "a", "PORT_ENTRY", "T_IN")

    rep_no_pb = CircuitHealthAnalyzer().evaluate(g_no_pb, part_lookup=lambda _pn: plain_seg)
    assert rep_no_pb.has_powerbase is False
    assert rep_no_pb.status_chip == "⚠️ Missing Powerbase"
    assert rep_no_pb.electrically_continuous is False

    # Reverse-polarity loop with custom powerbase (leaving PORT_ENTRY -> returning to PORT_EXIT)
    one_way_seg: dict[str, Any] = {
        "part_number": "ONE_WAY",
        "surface": {"length_mm": 200.0},
        "ports": custom_pb["ports"],
        "slots": [
            {
                "slot_id": "S0",
                "start_terminal_id": "T_IN",
                "end_terminal_id": "T_OUT",
                "bidirectional": False,
            }
        ],
    }
    lookup = {"CUSTOM_PB": custom_pb, "ONE_WAY": one_way_seg}.get
    g_rev = TrackCircuitGraph()
    g_rev.add_piece(PlacedPiece(instance_id="pb", part_number="CUSTOM_PB"))
    g_rev.add_piece(PlacedPiece(instance_id="s1", part_number="ONE_WAY"))
    # Car leaves PB PORT_ENTRY -> enters s1 PORT_ENTRY -> exits s1 PORT_EXIT -> enters PB PORT_EXIT
    g_rev.connect_terminals("pb", "PORT_ENTRY", "T_IN", "s1", "PORT_ENTRY", "T_IN")
    g_rev.connect_terminals("s1", "PORT_EXIT", "T_OUT", "pb", "PORT_EXIT", "T_OUT")

    rep_rev = CircuitHealthAnalyzer().evaluate(g_rev, part_lookup=lookup)
    assert rep_rev.state == CircuitHealthState.CLOSED_CIRCUIT
    assert rep_rev.status_chip == "✓ Closed Circuit"
    assert rep_rev.is_closed is True
    assert rep_rev.electrically_continuous is True
