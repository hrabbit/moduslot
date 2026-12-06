"""Tests for virtually bridging within-tolerance open seams as Closed Circuit (Task 125)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import GapIndicatorItem
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthState,
)
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph
from modules.track_designer.preferences_widget import TrackDesignerPreferencesWidget
from modules.track_designer.view import TrackDesignerView
from moduslot.core.config import ConfigManager


def _make_two_lane_def(
    part_number: str,
    *,
    length_mm: float = 100.0,
    lane_pitch_mm: float = 40.7,
    is_powerbase: bool = False,
) -> dict[str, Any]:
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


def _build_two_lane_loop(
    *,
    gap_mm: float = 13.2,
    deflection_deg: float = 0.0,
    piece_count: int = 14,
    second_gap_mm: float | None = None,
    add_dead_end_spur: bool = False,
) -> tuple[TrackCircuitGraph, dict[str, dict[str, Any]]]:
    """Build a 2-lane loop with an open closing seam (plus optional second seam or dead end)."""
    pb_def = _make_two_lane_def("PB2", is_powerbase=True)
    seg_def = _make_two_lane_def("SEG2", is_powerbase=False)
    defs: dict[str, dict[str, Any]] = {"PB2": pb_def, "SEG2": seg_def}

    if add_dead_end_spur:
        # 3-port diverger whose extra port leaves an unpaired reachable dead-end terminal
        half_pitch = 40.7 / 2.0
        defs["DIV2"] = {
            "part_number": "DIV2",
            "name": "DIV2",
            "category": "Diverger",
            "is_powerbase": False,
            "surface": {"length_mm": 100.0, "width_mm": 81.4},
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
                    "position": {"x": 0.0, "y": 100.0},
                    "normal": {"dx": 0.0, "dy": 1.0},
                    "terminals": [
                        {
                            "terminal_id": "PORT_B_L0",
                            "lane_index": 0,
                            "position": {"x": -half_pitch, "y": 100.0},
                        },
                        {
                            "terminal_id": "PORT_B_L1",
                            "lane_index": 1,
                            "position": {"x": half_pitch, "y": 100.0},
                        },
                    ],
                },
                {
                    "port_id": "PORT_SPUR",
                    "position": {"x": 120.0, "y": 100.0},
                    "normal": {"dx": 1.0, "dy": 0.0},
                    "terminals": [
                        {
                            "terminal_id": "PORT_SPUR_L0",
                            "lane_index": 0,
                            "position": {"x": 120.0, "y": 100.0},
                        },
                    ],
                },
            ],
            "slots": [
                {
                    "start_terminal_id": "PORT_A_L0",
                    "end_terminal_id": "PORT_B_L0",
                    "bidirectional": True,
                    "arc_length_mm": 100.0,
                },
                {
                    "start_terminal_id": "PORT_A_L1",
                    "end_terminal_id": "PORT_B_L1",
                    "bidirectional": True,
                    "arc_length_mm": 100.0,
                },
                {
                    "start_terminal_id": "PORT_A_L1",
                    "end_terminal_id": "PORT_SPUR_L0",
                    "bidirectional": True,
                    "arc_length_mm": 110.0,
                },
            ],
        }

    graph = TrackCircuitGraph()
    graph.part_lookup = lambda pn: defs.get(pn)

    pb = PlacedPiece(instance_id="pb", part_number="PB2", system_id="test_sys", position=(0.0, 0.0))
    graph.add_piece(pb)

    prev_id = "pb"
    y_cursor = 100.0
    for idx in range(1, piece_count - 1):
        iid = f"seg_{idx}"
        part_num = "DIV2" if (add_dead_end_spur and idx == 1) else "SEG2"
        if second_gap_mm is not None and idx == piece_count // 2:
            y_cursor += second_gap_mm
        seg = PlacedPiece(
            instance_id=iid,
            part_number=part_num,
            system_id="test_sys",
            position=(0.0, y_cursor),
        )
        graph.add_piece(seg)
        if not (second_gap_mm is not None and idx == piece_count // 2):
            graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L0", iid, "PORT_A", "PORT_A_L0")
            graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L1", iid, "PORT_A", "PORT_A_L1")
        prev_id = iid
        y_cursor += 100.0

    # Place closing piece so its PORT_B opposes pb.PORT_A across ``gap_mm`` with ``deflection_deg``
    last_id = f"seg_{piece_count - 1}"
    last = PlacedPiece(
        instance_id=last_id,
        part_number="SEG2",
        system_id="test_sys",
        position=(0.0, -100.0 - gap_mm),
        rotation_deg=deflection_deg,
    )
    # Compensate pivot offset when rotated so PORT_B center remains near (0, -gap_mm)
    if deflection_deg != 0.0:
        bx, by = last.world_point(0.0, 100.0)
        last.position = (-bx, -gap_mm - by)
    graph.add_piece(last)
    graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L0", last_id, "PORT_A", "PORT_A_L0")
    graph.connect_terminals(prev_id, "PORT_B", "PORT_B_L1", last_id, "PORT_A", "PORT_A_L1")
    return graph, defs


def _make_view_with_graph(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    graph: TrackCircuitGraph,
    defs: dict[str, dict[str, Any]],
    *,
    max_gap_ceiling_mm: float = 26.0,
    angular_deflection_deg: float = 5.0,
) -> tuple[TrackDesignerView, ConfigManager]:
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.set_section(
        "track_designer",
        {
            "tolerance_mode": "fixed",
            "slop_per_piece_mm": 2.0,
            "min_gap_floor_mm": 4.0,
            "max_gap_ceiling_mm": max_gap_ceiling_mm,
            "angular_deflection_deg": angular_deflection_deg,
        },
    )
    cfg.save_config(cfg.get_all())

    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    engine._graph = graph
    orig_lookup = engine.get_part_definition
    monkeypatch.setattr(
        engine,
        "get_part_definition",
        lambda pn: defs.get(pn) or orig_lookup(pn),
    )
    engine._health_analyzer = CircuitHealthAnalyzer(config_manager=cfg)

    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.flush_circuit_analysis()
    view.properties_widget.refresh()
    return view, cfg


def test_closed_within_tolerance_hides_gap_indicator_and_locate_gap(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2-lane loop with 13.2 mm / 0.0° seam closes when allowed_gap=26.0 mm and deflection=5.0°."""
    graph, defs = _build_two_lane_loop(gap_mm=13.2, deflection_deg=0.0, piece_count=14)
    view, _cfg = _make_view_with_graph(
        qtbot,
        tmp_path,
        monkeypatch,
        graph,
        defs,
        max_gap_ceiling_mm=26.0,
        angular_deflection_deg=5.0,
    )

    report = view.engine.evaluate_circuit_health()
    assert report.is_closed is True
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report.gap_mm == pytest.approx(13.2, abs=0.05)
    assert report.angle_deflection_deg == pytest.approx(0.0, abs=0.05)
    assert report.lane_lengths_m["Lane 1"] > 0.0
    assert report.lane_lengths_m["Lane 2"] > 0.0

    # No error rings/badges on canvas and Locate Gap hidden + disabled in dock
    assert view.canvas.gap_indicator_item is None
    assert view.properties_widget.btn_locate_gap.isHidden() is True
    assert view.properties_widget.btn_locate_gap.isEnabled() is False
    assert "✓ Closed Circuit" in view.properties_widget.health_status_label.text()


def test_open_when_gap_exceeds_tolerance_and_live_preference_update(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """13.2 mm seam with max_gap_ceiling_mm=10.0 mm is Open; raising tolerance closes it live."""
    graph, defs = _build_two_lane_loop(gap_mm=13.2, deflection_deg=0.0, piece_count=14)
    view, cfg = _make_view_with_graph(
        qtbot,
        tmp_path,
        monkeypatch,
        graph,
        defs,
        max_gap_ceiling_mm=10.0,
        angular_deflection_deg=5.0,
    )

    report_open = view.engine.evaluate_circuit_health()
    assert report_open.is_closed is False
    assert report_open.state == CircuitHealthState.OPEN_CIRCUIT
    assert isinstance(view.canvas.gap_indicator_item, GapIndicatorItem)
    assert view.properties_widget.btn_locate_gap.isHidden() is False
    assert view.properties_widget.btn_locate_gap.isEnabled() is True

    # Update Tolerance Preferences via TrackDesignerPreferencesWidget -> immediately closes
    pref_widget = TrackDesignerPreferencesWidget(engine=view.engine, config_manager=cfg)
    qtbot.addWidget(pref_widget)
    pref_widget.max_gap_ceiling_spin.setValue(26.0)
    pref_widget.save_settings()
    view.flush_circuit_analysis()

    report_closed = view.engine.evaluate_circuit_health()
    assert report_closed.is_closed is True
    assert view.canvas.gap_indicator_item is None
    assert view.properties_widget.btn_locate_gap.isHidden() is True
    assert view.properties_widget.btn_locate_gap.isEnabled() is False


def test_open_when_deflection_exceeds_tolerance() -> None:
    """Seam within allowed_gap (13.2 <= 26.0 mm) but with 8.0° > 5.0° deflection stays Open."""
    graph, _defs = _build_two_lane_loop(gap_mm=13.2, deflection_deg=8.0, piece_count=14)
    analyzer = CircuitHealthAnalyzer(gap_tolerance_mm=26.0, angle_tolerance_deg=5.0)

    report = analyzer.evaluate(graph)
    assert report.is_closed is False
    assert report.state == CircuitHealthState.OPEN_CIRCUIT
    assert report.angle_deflection_deg == pytest.approx(8.0, abs=0.1)


def test_open_when_unpaired_reachable_dead_end_exists() -> None:
    """Circuit with an unpaired reachable dead-end terminal stays Open despite good closing seam."""
    graph, _defs = _build_two_lane_loop(
        gap_mm=13.2,
        deflection_deg=0.0,
        piece_count=8,
        add_dead_end_spur=True,
    )
    analyzer = CircuitHealthAnalyzer(gap_tolerance_mm=26.0, angle_tolerance_deg=5.0)

    report = analyzer.evaluate(graph)
    assert report.is_closed is False
    assert report.state == CircuitHealthState.OPEN_CIRCUIT


def test_multi_seam_within_tolerance_virtually_bridges_to_closed() -> None:
    """A 2-lane loop with two separate within-tolerance seams virtually bridges both to Closed."""
    graph, _defs = _build_two_lane_loop(
        gap_mm=13.2,
        deflection_deg=0.0,
        piece_count=10,
        second_gap_mm=8.5,
    )
    analyzer = CircuitHealthAnalyzer(gap_tolerance_mm=26.0, angle_tolerance_deg=5.0)

    report = analyzer.evaluate(graph)
    assert report.is_closed is True
    assert report.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report.gap_mm == pytest.approx(13.2, abs=0.05)
    assert len(report.matched_terminal_gaps) == 4
