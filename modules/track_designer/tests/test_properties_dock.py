"""Tests for part title deduplication and Circuit Health thresholds in TrackPropertiesDock."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.dock import TrackPropertiesDock, format_part_title
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_format_part_title_deduplication() -> None:
    """format_part_title avoids duplicating trailing (SKU) or #SKU suffixes."""
    assert format_part_title("Standard Straight (C8205)", "C8205") == "Standard Straight (C8205)"
    assert format_part_title("Standard Straight", "C8205") == "Standard Straight (C8205)"
    assert (
        format_part_title("Curved Lane Changer Exit Curve 1/60° (30365-B)", "30365-B")
        == "Curved Lane Changer Exit Curve 1/60° (30365-B)"
    )
    assert format_part_title("Custom Track #C8205", "C8205") == "Custom Track #C8205"
    assert format_part_title("30365-B", "30365-B") == "30365-B"
    assert format_part_title("Unnamed Part", "") == "Unnamed Part"


def test_dock_single_selection_deduplicates_30365_b_title(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Selecting Carrera 30365-B renders a single (30365-B) suffix in TrackPropertiesDock."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)

    piece = engine.place_at_track_head("30365-B")
    assert piece is not None
    engine.select_piece(piece.instance_id)

    title = dock.selection_summary_label.text()
    assert title.count("(30365-B)") == 1
    assert "(30365-B) (30365-B)" not in title


def test_circuit_health_open_gap_displays_thresholds_and_warning(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Open circuit with 42.8 mm gap vs 25.0 mm limit shows threshold subtitle and 17.8 mm warn."""
    del isolated_runtime_root
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)
    dock.show()

    dock.update_circuit_health(
        {
            "piece_count": 14,
            "is_closed": False,
            "has_powerbase": True,
            "open_port_count": 2,
            "current_gap_mm": 42.8,
            "max_allowed_gap_mm": 25.0,
            "current_deflection_deg": 1.4,
            "max_allowed_deflection_deg": 5.0,
            "has_open_gap": True,
        }
    )

    assert dock.health_status_label.text() == "⚠️ Open Circuit"
    assert (
        dock.health_detail_label.text()
        == "Gap: 42.8 mm (Max Allowed: 25.0 mm) | Deflection: 1.4° (Max: 5.0°)"
    )
    assert dock.health_warning_label.isHidden() is False
    assert dock.health_warning_label.text() == "⚠️ Gap exceeds closure tolerance by 17.8 mm."
    assert dock.health_detail_label.toolTip() == "⚠️ Gap exceeds closure tolerance by 17.8 mm."
    assert dock.btn_locate_gap.isHidden() is False


def test_circuit_health_slop_closed_and_fallback_preferences(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Closed via slop displays slop ratio in status; missing limits fall back to analyzer."""
    del isolated_runtime_root
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)
    dock.show()

    # Closed via slop with powerbase
    dock.update_circuit_health(
        {
            "piece_count": 6,
            "is_closed": True,
            "is_slop_closed": True,
            "has_powerbase": True,
            "current_gap_mm": 8.4,
            "max_allowed_gap_mm": 12.0,
            "current_deflection_deg": 1.2,
            "max_allowed_deflection_deg": 5.0,
        }
    )
    assert dock.health_status_label.text() == "✓ Closed Circuit (Slop: 8.4 mm / Max: 12.0 mm)"
    assert (
        dock.health_detail_label.text()
        == "Gap: 8.4 mm (Max Allowed: 12.0 mm) | Deflection: 1.2° (Max: 5.0°)"
    )
    assert dock.health_warning_label.isHidden() is True
    assert dock.btn_locate_gap.isHidden() is True

    # Closed via slop without powerbase, omitting explicit max_allowed_* to exercise fallback
    dock.update_circuit_health(
        {
            "piece_count": 6,
            "is_closed": True,
            "has_powerbase": False,
            "gap_mm": 6.5,
            "angle_deflection_deg": 0.5,
        }
    )
    assert dock.health_status_label.text() == "⚠️ Missing Powerbase"
    assert "Slop: 6.5 mm / Max: 12.0 mm" in dock.health_detail_label.text()
    assert dock.health_warning_label.isHidden() is True

    # Exact closed circuit with powerbase
    dock.update_circuit_health(
        {
            "piece_count": 8,
            "is_closed": True,
            "is_slop_closed": False,
            "has_powerbase": True,
            "gap_mm": 0.0,
            "angle_deflection_deg": 0.0,
        }
    )
    assert dock.health_status_label.text() == "✓ Closed Circuit"
    assert "Gap: 0.0 mm | Deflection: 0.0°" in dock.health_detail_label.text()
    assert dock.health_warning_label.isHidden() is True
