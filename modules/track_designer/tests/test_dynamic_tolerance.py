"""Tests for dynamic per-piece circuit closure tolerance in CircuitHealthAnalyzer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    CircuitHealthAnalyzer,
    CircuitHealthState,
    calculate_allowed_gap_mm,
)
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph
from slotforge.core.config import ConfigManager


def _make_straight_def(part_number: str, *, is_powerbase: bool = False) -> dict[str, Any]:
    return {
        "part_number": part_number,
        "name": part_number,
        "category": "Powerbase" if is_powerbase else "Straight",
        "is_powerbase": is_powerbase,
        "surface": {"length_mm": 100.0},
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "terminals": [{"terminal_id": "A_L0", "position": {"x": 0.0, "y": 0.0}}],
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 0.0, "y": 100.0},
                "normal": {"dx": 0.0, "dy": 1.0},
                "terminals": [{"terminal_id": "B_L0", "position": {"x": 0.0, "y": 100.0}}],
            },
        ],
        "slots": [
            {
                "start_terminal_id": "A_L0",
                "end_terminal_id": "B_L0",
                "bidirectional": True,
                "arc_length_mm": 100.0,
            }
        ],
    }


def _build_chain_with_closing_gap(
    piece_count: int,
    gap_mm: float,
    angle_deflection_deg: float = 0.0,
) -> tuple[TrackCircuitGraph, dict[str, dict[str, Any]]]:
    """Build an N-piece chain whose first and last open ports face each other across ``gap_mm``."""
    pb_def = _make_straight_def("PB", is_powerbase=True)
    seg_def = _make_straight_def("SEG", is_powerbase=False)
    defs = {"PB": pb_def, "SEG": seg_def}

    graph = TrackCircuitGraph()
    graph.part_lookup = lambda pn: defs.get(pn)

    # Place piece 0 (PB) at (0, 0) with PORT_A at (0, 0) normal (0, -1).
    # Place the final piece so its PORT_B sits at (0, -gap_mm) with normal (0, +1)
    # rotated by angle_deflection_deg, facing PB.PORT_A directly!
    pieces: list[PlacedPiece] = []
    pb = PlacedPiece(instance_id="p0", part_number="PB", position=(0.0, 0.0), rotation_deg=0.0)
    graph.add_piece(pb)
    pieces.append(pb)

    for idx in range(1, piece_count - 1):
        piece = PlacedPiece(
            instance_id=f"p{idx}",
            part_number="SEG",
            position=(0.0, 100.0 * idx),
            rotation_deg=0.0,
        )
        graph.add_piece(piece)
        graph.connect_ports(pieces[-1].instance_id, "PORT_B", piece.instance_id, "PORT_A")
        pieces.append(piece)

    # Last piece: PORT_B is at local (0, 100) with normal (0, +1).
    # When placed at (0, -100 - gap_mm) with rotation 0°, PORT_B is at (0, -gap_mm) normal (0, +1),
    # directly opposing PB.PORT_A at (0, 0) normal (0, -1) with distance == gap_mm!
    last = PlacedPiece(
        instance_id=f"p{piece_count - 1}",
        part_number="SEG",
        position=(0.0, -100.0 - gap_mm),
        rotation_deg=angle_deflection_deg,
    )
    graph.add_piece(last)
    graph.connect_ports(pieces[-1].instance_id, "PORT_B", last.instance_id, "PORT_A")
    pieces.append(last)

    return graph, defs


def test_calculate_allowed_gap_formula_dynamic_and_fixed() -> None:
    """Dynamic mode scales by 2.0 mm/piece with 4.0 mm floor and 25.0 mm ceiling."""
    assert calculate_allowed_gap_mm(1) == pytest.approx(4.0)
    assert calculate_allowed_gap_mm(2) == pytest.approx(4.0)
    assert calculate_allowed_gap_mm(6) == pytest.approx(12.0)
    assert calculate_allowed_gap_mm(10) == pytest.approx(20.0)
    assert calculate_allowed_gap_mm(14) == pytest.approx(25.0)
    assert calculate_allowed_gap_mm(20) == pytest.approx(25.0)

    # Fixed mode always returns ceiling
    assert calculate_allowed_gap_mm(6, tolerance_mode="fixed", max_gap_ceiling_mm=18.0) == (
        pytest.approx(18.0)
    )


def test_six_piece_circuit_allows_up_to_12mm_gap(tmp_path: Path) -> None:
    """A 6-piece circuit allows up to 6 * 2.0 = 12.0 mm gap and rejects larger gaps."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    analyzer = CircuitHealthAnalyzer(config_manager=cfg)
    assert analyzer.compute_allowed_gap_mm(6) == pytest.approx(12.0)

    # 11.5 mm gap -> Closed with slop
    graph_ok, _ = _build_chain_with_closing_gap(piece_count=6, gap_mm=11.5)
    report_ok = analyzer.evaluate(graph_ok)
    assert report_ok.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report_ok.is_closed is True
    assert report_ok.is_slop_closed is True
    assert report_ok.gap_mm == pytest.approx(11.5, abs=0.05)

    # 12.5 mm gap -> Open circuit
    graph_open, _ = _build_chain_with_closing_gap(piece_count=6, gap_mm=12.5)
    report_open = analyzer.evaluate(graph_open)
    assert report_open.state == CircuitHealthState.OPEN_CIRCUIT
    assert report_open.is_closed is False
    assert "⚠️ Open Circuit" in report_open.status_chip


def test_twenty_piece_circuit_caps_allowable_gap_at_25mm(tmp_path: Path) -> None:
    """A 20-piece circuit caps allowable gap at 25.0 mm (not 40.0 mm)."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    analyzer = CircuitHealthAnalyzer(config_manager=cfg)
    assert analyzer.compute_allowed_gap_mm(20) == pytest.approx(25.0)

    # 24.5 mm -> Closed with slop
    graph_ok, _ = _build_chain_with_closing_gap(piece_count=20, gap_mm=24.5)
    report_ok = analyzer.evaluate(graph_ok)
    assert report_ok.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report_ok.is_closed is True

    # 26.0 mm -> Open circuit
    graph_open, _ = _build_chain_with_closing_gap(piece_count=20, gap_mm=26.0)
    report_open = analyzer.evaluate(graph_open)
    assert report_open.state == CircuitHealthState.OPEN_CIRCUIT
    assert report_open.is_closed is False


def test_tolerance_preference_changes_reactively_update_closure(tmp_path: Path) -> None:
    """Increasing tolerance in ConfigManager immediately transitions an open gap to closed."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    analyzer = CircuitHealthAnalyzer(config_manager=cfg)

    # 6-piece circuit with 14.0 mm gap is open at default 2.0 mm/piece (12.0 mm allowed)
    graph, _ = _build_chain_with_closing_gap(piece_count=6, gap_mm=14.0)
    assert analyzer.evaluate(graph).is_closed is False

    # Increase slop_per_piece_mm to 3.0 mm/piece (6 * 3.0 = 18.0 mm allowed)
    section = cfg.get_section("track_designer")
    section["slop_per_piece_mm"] = 3.0
    cfg.set_section("track_designer", section)
    cfg.save_config(cfg.get_all())

    report_closed = analyzer.evaluate(graph)
    assert report_closed.state == CircuitHealthState.CLOSED_CIRCUIT_WITH_SLOP
    assert report_closed.is_closed is True

    # Switch to fixed mode with 10.0 mm ceiling -> open again
    section["tolerance_mode"] = "fixed"
    section["max_gap_ceiling_mm"] = 10.0
    cfg.set_section("track_designer", section)
    cfg.save_config(cfg.get_all())

    assert analyzer.evaluate(graph).is_closed is False


def test_angular_deflection_limit_enforced_from_config(tmp_path: Path) -> None:
    """Angular deflection exceeding configured threshold rejects slop closure."""
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    analyzer = CircuitHealthAnalyzer(config_manager=cfg)

    # 6-piece circuit with 0.0 mm port shift but 6.0° deflection (> 5.0° default)
    graph, _ = _build_chain_with_closing_gap(
        piece_count=6,
        gap_mm=0.0,
        angle_deflection_deg=6.0,
    )
    # Rotating around (0, -100) shifts PORT_B slightly (~10.45mm <= 12mm); angle is 6.0° > 5.0°
    assert analyzer.evaluate(graph).is_closed is False

    # Raise angular_deflection_deg to 8.0° -> now closes
    section = cfg.get_section("track_designer")
    section["angular_deflection_deg"] = 8.0
    cfg.set_section("track_designer", section)
    cfg.save_config(cfg.get_all())

    assert analyzer.evaluate(graph).is_closed is True


def test_engine_reload_tolerance_settings_emits_circuit_changed(tmp_path: Path) -> None:
    """reload_tolerance_settings() refreshes analyzer and emits circuit_changed."""
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    engine = TrackDesignerEngine(parts_engine=parts_engine)

    notified: list[bool] = []
    engine.circuit_changed.connect(lambda: notified.append(True))

    settings = engine.reload_tolerance_settings()
    assert settings["tolerance_mode"] == "dynamic"
    assert engine.health_analyzer is not None
    assert len(notified) == 1
