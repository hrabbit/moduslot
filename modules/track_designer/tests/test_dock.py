"""Tests for TrackPropertiesDock (Global metrics/BOM vs Selection Mode controls)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_dock_empty_selection_displays_health_lanes_footprint_and_bom(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Empty selection switches TrackPropertiesDock to Global mode with live circuit metrics."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)
    dock.show()

    # Initially empty canvas
    assert dock.is_selection_mode is False
    assert "No pieces placed" in dock.health_status_label.text()
    assert dock.lane_metrics_label.text() == "—"
    assert "0.00 × 0.00 m" in dock.footprint_label.text()
    assert dock.bom_table.rowCount() == 0

    # Place 2 identical straights and 1 curve, then clear selection
    p1 = engine.place_at_track_head("20509")
    p2 = engine.place_at_track_head("20509")
    p3 = engine.place_at_track_head("20571")
    assert p1 is not None and p2 is not None and p3 is not None

    engine.select_piece(None)
    assert dock.is_selection_mode is False
    assert "Open Circuit" in dock.health_status_label.text()
    assert "Lane 1:" in dock.lane_metrics_label.text()
    assert "Lane 2:" in dock.lane_metrics_label.text()
    assert "0.00 × 0.00 m" not in dock.footprint_label.text()

    # BOM table aggregates quantities by SKU
    assert dock.bom_table.rowCount() == 2
    bom_rows = {
        dock.bom_table.item(row, 0).text(): int(dock.bom_table.item(row, 2).text())
        for row in range(dock.bom_table.rowCount())
        if dock.bom_table.item(row, 0) is not None and dock.bom_table.item(row, 2) is not None
    }
    assert bom_rows == {"20509": 2, "20571": 1}


def test_dock_closed_circuit_health_with_and_without_powerbase(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Closed circuit shows Missing Powerbase until a powerbase is present, then Closed Circuit."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)

    # Build a minimal 6-piece closed circle of 60-degree R1 curves (20571)
    pieces = []
    for _ in range(6):
        placed = engine.place_at_track_head("20571")
        assert placed is not None
        pieces.append(placed)
    # Close the loop between last exit port and first entry port
    engine.graph.connect_ports(pieces[-1].instance_id, "PORT_B", pieces[0].instance_id, "PORT_A")
    engine.select_piece(None)
    engine.circuit_changed.emit()

    assert dock.is_selection_mode is False
    assert "Missing Powerbase" in dock.health_status_label.text()
    assert "Closed Circuit" in dock.health_detail_label.text()


def test_dock_selection_mode_shows_rotation_layer_and_action_controls(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Selecting 1 or multiple pieces switches TrackPropertiesDock to Selection mode."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    dock = view.properties_widget
    p1 = engine.place_at_track_head("20509")
    p2 = engine.place_at_track_head("20571")
    assert p1 is not None and p2 is not None

    # Single piece selection
    engine.select_piece(p1.instance_id)
    assert dock.is_selection_mode is True
    assert "20509" in dock.selection_summary_label.text()
    assert dock.z_index_label.text() == "Z-Index: 0"
    assert dock.rotation_spinbox.isEnabled() is True
    assert dock.apply_button.isEnabled() is True

    # Applying rotation commits to QUndoStack
    dock.rotation_spinbox.setValue(45.0)
    assert view.canvas.rotation_preview_delta_deg == pytest.approx(45.0)
    dock.apply_button.click()
    assert view.canvas.rotation_preview_delta_deg is None
    rotated = engine.graph.get_piece(p1.instance_id)
    assert rotated is not None
    assert rotated.rotation_deg == pytest.approx(45.0, abs=1e-4)
    assert view.undo_stack.canUndo() is True

    # Layer buttons emit command and update Z-Index readout
    dock.btn_layer_up.click()
    assert dock.z_index_label.text() == "Z-Index: 1"
    dock.btn_layer_down.click()
    assert dock.z_index_label.text() == "Z-Index: 0"
    dock.btn_layer_top.click()
    assert dock.z_index_label.text() == "Z-Index: 1"
    dock.btn_layer_bottom.click()
    assert dock.z_index_label.text() == "Z-Index: -1"

    # Multi-selection header and Mixed Z-Index
    engine.select_pieces([p1.instance_id, p2.instance_id])
    assert dock.is_selection_mode is True
    assert dock.selection_summary_label.text() == "Multiple Parts (2 selected)"
    assert dock.z_index_label.text() == "Z-Index: Mixed"

    # Flip and Delete buttons wired to undo stack
    engine.select_piece(p1.instance_id)
    dock.btn_flip.click()
    flipped = engine.graph.get_piece(p1.instance_id)
    assert flipped is not None
    assert flipped.is_flipped is True

    dock.btn_delete.click()
    assert engine.graph.get_piece(p1.instance_id) is None
    assert dock.is_selection_mode is False


def test_view_in_catalog_button_visibility(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """View in Parts Catalog button is visible only when exactly 1 piece is selected."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)
    dock.show()

    # 0 pieces selected -> button hidden
    assert dock.btn_view_in_catalog.isHidden() is True

    p1 = engine.place_at_track_head("C8205")
    p2 = engine.place_at_track_head("C8205")
    assert p1 is not None and p2 is not None

    # 1 piece selected -> button visible
    engine.select_piece(p1.instance_id)
    assert dock.btn_view_in_catalog.isHidden() is False
    assert dock.btn_view_in_catalog.isVisible() is True

    # 2 pieces selected -> button hidden
    engine.select_pieces([p1.instance_id, p2.instance_id])
    assert dock.btn_view_in_catalog.isHidden() is True

    # Deselected -> button hidden
    engine.select_piece(None)
    assert dock.btn_view_in_catalog.isHidden() is True


def test_view_in_catalog_signal_emission(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Clicking View in Parts Catalog emits EventBus.inspect_part_requested(sku, system_id)."""
    engine = _make_engine(tmp_path)
    bus = EventBus()
    dock = TrackPropertiesDock(engine=engine, event_bus=bus)
    qtbot.addWidget(dock)
    dock.show()

    piece = engine.place_at_track_head("C8205")
    assert piece is not None
    piece.system_id = "scalextric_sport_132"
    engine.select_piece(piece.instance_id)

    emitted: list[tuple[str, str]] = []
    bus.inspect_part_requested.connect(lambda pn, sys_id: emitted.append((pn, sys_id)))

    qtbot.mouseClick(dock.btn_view_in_catalog, Qt.MouseButton.LeftButton)

    assert emitted == [("C8205", "scalextric_sport_132")]
