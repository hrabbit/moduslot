"""Unit and UI tests for Track Flow Direction, Start Grid / Powerbase arrows, and conflicts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter, QUndoStack
from pytestqt.qtbot import QtBot

from modules.track_designer.commands import SwapFlowDirectionCommand
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import (
    evaluate_flow_direction,
    get_directional_part_constraint,
    is_flow_anchor_part,
    is_start_grid_part,
)
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph
from modules.track_designer.persistence import TrackSerializer
from modules.track_designer.view import TrackDesignerView
from moduslot.services.event_bus import EventBus


def _make_part_def(
    part_number: str,
    *,
    name: str = "Straight",
    category: str = "Straight",
    length_mm: float = 350.0,
    is_powerbase: bool = False,
    is_start_grid: bool = False,
    bidirectional: bool = True,
    is_directional: bool = False,
    allowed_direction: str | None = None,
) -> dict[str, Any]:
    part: dict[str, Any] = {
        "part_number": part_number,
        "name": name,
        "system_id": "test_sys",
        "brand_id": "test_brand",
        "category": category,
        "is_powerbase": is_powerbase,
        "is_start_grid": is_start_grid,
        "is_directional": is_directional,
        "surface": {
            "length_mm": length_mm,
            "width_mm": 156.0,
            "boundary_polygon": [
                {"x": -78.0, "y": 0.0},
                {"x": 78.0, "y": 0.0},
                {"x": 78.0, "y": length_mm},
                {"x": -78.0, "y": length_mm},
            ],
        },
        "ports": [
            {
                "port_id": "port_entry",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
                "terminals": [
                    {
                        "terminal_id": "E_L0",
                        "lane_index": 0,
                        "position": {"x": -39.0, "y": 0.0},
                    },
                    {
                        "terminal_id": "E_L1",
                        "lane_index": 1,
                        "position": {"x": 39.0, "y": 0.0},
                    },
                ],
            },
            {
                "port_id": "port_exit",
                "position": {"x": 0.0, "y": length_mm},
                "normal": {"dx": 0.0, "dy": 1.0},
                "terminals": [
                    {
                        "terminal_id": "X_L0",
                        "lane_index": 0,
                        "position": {"x": -39.0, "y": length_mm},
                    },
                    {
                        "terminal_id": "X_L1",
                        "lane_index": 1,
                        "position": {"x": 39.0, "y": length_mm},
                    },
                ],
            },
        ],
        "slots": [
            {
                "slot_id": "L0",
                "start_terminal_id": "E_L0",
                "end_terminal_id": "X_L0",
                "bidirectional": bidirectional,
                "arc_length_mm": length_mm,
                "geometry": {
                    "type": "line",
                    "start": {"x": -39.0, "y": 0.0},
                    "end": {"x": -39.0, "y": length_mm},
                },
            },
            {
                "slot_id": "L1",
                "start_terminal_id": "E_L1",
                "end_terminal_id": "X_L1",
                "bidirectional": bidirectional,
                "arc_length_mm": length_mm,
                "geometry": {
                    "type": "line",
                    "start": {"x": 39.0, "y": 0.0},
                    "end": {"x": 39.0, "y": length_mm},
                },
            },
        ],
    }
    if allowed_direction is not None:
        part["allowed_direction"] = allowed_direction
    return part


def _make_catalog() -> dict[str, dict[str, Any]]:
    return {
        "PB_1": _make_part_def("PB_1", name="Powerbase", category="Powerbase", is_powerbase=True),
        "SG_1": _make_part_def(
            "SG_1", name="Start Grid", category="Start Grid", is_start_grid=True
        ),
        "STR_1": _make_part_def("STR_1", name="Standard Straight", category="Straight"),
        "LC_1": _make_part_def(
            "LC_1",
            name="Digital Lane Changer",
            category="Lane Changer",
            bidirectional=False,
        ),
        "PIT_REV": _make_part_def(
            "PIT_REV",
            name="Reverse Pit Diverger",
            category="Pit Lane",
            allowed_direction="reverse",
        ),
    }


class _StubPartsEngine:
    """Minimal catalog lookup stub for isolated flow-direction tests."""

    def __init__(self, catalog: dict[str, dict[str, Any]]) -> None:
        self._catalog = dict(catalog)

    def get_part(self, part_number: str) -> dict[str, Any] | None:
        return self._catalog.get(part_number)

    def list_parts(self) -> list[dict[str, Any]]:
        return list(self._catalog.values())

    def list_systems(self) -> list[dict[str, Any]]:
        return []

    def list_brands(self) -> list[dict[str, Any]]:
        return []


def _make_view(
    qtbot: QtBot,
    catalog: dict[str, dict[str, Any]],
) -> tuple[TrackDesignerEngine, TrackDesignerView]:
    bus = EventBus()
    engine = TrackDesignerEngine(parts_engine=_StubPartsEngine(catalog))
    view = TrackDesignerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)
    return engine, view


def _render_canvas(view: TrackDesignerView) -> None:
    """Exercise full scene + foreground paint passes including flow arrows and error highlights."""
    img = QImage(320, 240, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        view.canvas.render(painter, QRectF(0, 0, 320, 240))
    finally:
        painter.end()


def test_metadata_helpers_and_serializer_roundtrip(tmp_path: Path) -> None:
    """Anchor/directional helpers classify parts accurately and flow_direction persists."""
    catalog = _make_catalog()
    assert is_start_grid_part(catalog["SG_1"]) is True
    assert is_start_grid_part(catalog["STR_1"]) is False
    assert is_flow_anchor_part(catalog["PB_1"]) is True
    assert is_flow_anchor_part(catalog["SG_1"]) is True
    assert is_flow_anchor_part(catalog["STR_1"]) is False

    assert get_directional_part_constraint(catalog["STR_1"]) is None
    assert get_directional_part_constraint(catalog["LC_1"]) == "forward"
    assert get_directional_part_constraint(catalog["PIT_REV"]) == "reverse"

    graph = TrackCircuitGraph()
    graph.flow_direction = "reverse"
    graph.add_piece(PlacedPiece(instance_id="pb_1", part_number="PB_1"))

    save_path = tmp_path / "flow_layout.json"
    TrackSerializer.save(graph, save_path)
    loaded = TrackSerializer.load(save_path)
    assert loaded.flow_direction == "reverse"

    # Legacy JSON without metadata.flow_direction defaults cleanly to "forward"
    legacy = TrackSerializer.from_dict({"schema_version": "1.0", "pieces": []})
    assert legacy.flow_direction == "forward"


def test_multi_anchor_flow_arrows_swap_undo_redo_and_persistence(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Powerbase and Start Grid both show arrows, expose Swap Flow Direction, and sync undo/redo."""
    del isolated_runtime_root
    catalog = _make_catalog()
    engine, view = _make_view(qtbot, catalog)

    pb = engine.place_at_position("PB_1", 0.0, 0.0, snap=False)
    sg = engine.place_at_track_head("SG_1")
    straight = engine.place_at_track_head("STR_1")
    assert pb is not None and sg is not None and straight is not None

    # Both PB and SG are flow anchors displaying flow arrows
    assert set(view.canvas.flow_arrow_instance_ids) == {pb.instance_id, sg.instance_id}
    assert view.canvas.flow_state.direction == "forward"
    assert view.canvas.flow_state.is_locked is False
    assert view.canvas.flow_state.anchor_directions[pb.instance_id] == "forward"
    assert view.canvas.flow_state.anchor_directions[sg.instance_id] == "forward"
    _render_canvas(view)

    # Plain straight hides Flow Direction card
    engine.select_piece(straight.instance_id)
    assert view.properties_widget.flow_direction_card.isHidden() is True

    # Selecting Powerbase shows enabled Swap Flow Direction button
    engine.select_piece(pb.instance_id)
    assert view.properties_widget.flow_direction_card.isHidden() is False
    assert view.properties_widget.btn_swap_flow_direction.isEnabled() is True
    assert "Forward" in view.properties_widget.flow_direction_label.text()

    # Clicking Swap Flow Direction from Powerbase reverses both arrows and marks dirty
    view.undo_stack.setClean()
    assert view.undo_stack.isClean() is True
    view.properties_widget.btn_swap_flow_direction.click()

    assert view.undo_stack.isClean() is False
    assert view.canvas.flow_state.direction == "reverse"
    assert view.canvas.flow_state.anchor_directions[pb.instance_id] == "reverse"
    assert view.canvas.flow_state.anchor_directions[sg.instance_id] == "reverse"
    assert "Reversed" in view.properties_widget.flow_direction_label.text()
    _render_canvas(view)

    # Undo/Redo restores and re-applies flow direction cleanly
    view.undo_stack.undo()
    assert view.canvas.flow_state.direction == "forward"
    assert view.canvas.flow_state.anchor_directions[sg.instance_id] == "forward"
    view.undo_stack.redo()
    assert view.canvas.flow_state.direction == "reverse"
    assert view.canvas.flow_state.anchor_directions[pb.instance_id] == "reverse"

    # Persist and reload via TrackSerializer preserves "reverse"
    doc_path = tmp_path / "persisted_flow.json"
    TrackSerializer.save(engine.graph, doc_path)
    reloaded = TrackSerializer.load(doc_path)
    assert reloaded.flow_direction == "reverse"

    # Selecting Start Grid also shows enabled Swap Flow Direction and swaps both back to forward
    engine.select_piece(sg.instance_id)
    assert view.properties_widget.flow_direction_card.isHidden() is False
    assert view.properties_widget.btn_swap_flow_direction.isEnabled() is True
    view.properties_widget.btn_swap_flow_direction.click()
    assert view.canvas.flow_state.direction == "forward"
    assert view.canvas.flow_state.anchor_directions[pb.instance_id] == "forward"
    assert view.canvas.flow_state.anchor_directions[sg.instance_id] == "forward"


def test_directional_part_auto_updates_locks_and_unlocks_on_removal(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Adding a directional part auto-sets & locks flow; removing all directional parts unlocks."""
    del isolated_runtime_root
    catalog = _make_catalog()
    engine, view = _make_view(qtbot, catalog)

    pb = engine.place_at_position("PB_1", 0.0, 0.0, snap=False)
    sg = engine.place_at_track_head("SG_1")
    assert pb is not None and sg is not None

    # User swaps to reverse first
    assert engine.swap_flow_direction() is True
    assert engine.flow_direction == "reverse"

    # Adding a forward directional lane changer auto-updates flow to "forward" and locks both
    lc = engine.place_at_track_head("LC_1")
    assert lc is not None
    state = engine.evaluate_flow_direction()
    assert state.direction == "forward"
    assert state.is_locked is True
    assert state.has_conflict is False
    assert state.source == "directional_parts"
    assert engine.swap_flow_direction() is False

    for anchor_id in (pb.instance_id, sg.instance_id):
        engine.select_piece(anchor_id)
        assert view.properties_widget.btn_swap_flow_direction.isEnabled() is False
        assert view.properties_widget.flow_status_label.isHidden() is False
    _render_canvas(view)

    # Removing the directional part unlocks Swap Flow Direction across all anchors
    engine.select_piece(lc.instance_id)
    engine.delete_selected()
    unlocked = engine.evaluate_flow_direction()
    assert unlocked.is_locked is False
    assert unlocked.has_conflict is False
    assert unlocked.source == "start_grid"
    assert unlocked.direction == "forward"

    for anchor_id in (pb.instance_id, sg.instance_id):
        engine.select_piece(anchor_id)
        assert view.properties_widget.btn_swap_flow_direction.isEnabled() is True


def test_contradictory_directional_parts_highlight_conflict_and_clear_on_fix(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Opposing directional parts trigger conflict highlighting, lock swap, and clear on fix."""
    del isolated_runtime_root
    catalog = _make_catalog()
    engine, view = _make_view(qtbot, catalog)

    pb = engine.place_at_position("PB_1", 0.0, 0.0, snap=False)
    lc1 = engine.place_at_track_head("LC_1")
    # Place a second directional part oriented against LC_1 (allowed_direction="reverse")
    lc2 = engine.place_at_track_head("PIT_REV")
    assert pb is not None and lc1 is not None and lc2 is not None

    state = engine.evaluate_flow_direction()
    assert state.has_conflict is True
    assert state.is_locked is True
    assert state.source == "conflict"
    assert state.conflicting_instance_ids == frozenset({lc1.instance_id, lc2.instance_id})
    assert view.canvas.conflicting_flow_piece_ids == frozenset({lc1.instance_id, lc2.instance_id})
    assert "Conflicting" in view.canvas.piece_items[lc1.instance_id].toolTip()
    assert "Conflicting" in view.canvas.piece_items[lc2.instance_id].toolTip()

    # Global Circuit Health shows conflict banner + Inspect Conflict button
    engine.select_pieces([])
    assert view.properties_widget.flow_conflict_banner.isHidden() is False
    assert view.properties_widget.btn_select_flow_conflict.isHidden() is False
    _render_canvas(view)

    # Clicking Inspect Conflict selects the conflicting pieces
    view.properties_widget.btn_select_flow_conflict.click()
    assert engine.selected_piece_ids == {lc1.instance_id, lc2.instance_id}

    # Powerbase Properties keeps Swap Flow Direction locked during conflict
    engine.select_piece(pb.instance_id)
    assert view.properties_widget.btn_swap_flow_direction.isEnabled() is False
    assert "Conflict" in view.properties_widget.flow_status_label.text()

    # Removing the contradicting piece clears the conflict immediately
    engine.select_piece(lc2.instance_id)
    engine.delete_selected()
    resolved = engine.evaluate_flow_direction()
    assert resolved.has_conflict is False
    assert resolved.conflicting_instance_ids == frozenset()
    assert view.canvas.conflicting_flow_piece_ids == frozenset()
    assert view.canvas.piece_items[lc1.instance_id].toolTip() == ""

    engine.select_pieces([])
    assert view.properties_widget.flow_conflict_banner.isHidden() is True
    assert view.properties_widget.btn_select_flow_conflict.isHidden() is True


def test_disconnected_directional_parts_detect_world_vector_conflict() -> None:
    """Unconnected directional pieces pointing in opposite world directions flag conflict."""
    catalog = _make_catalog()
    graph = TrackCircuitGraph()
    pb = PlacedPiece(instance_id="pb_1", part_number="PB_1", position=(0.0, 0.0), rotation_deg=0.0)
    lc1 = PlacedPiece(
        instance_id="lc_1", part_number="LC_1", position=(400.0, 0.0), rotation_deg=0.0
    )
    lc2 = PlacedPiece(
        instance_id="lc_2", part_number="LC_1", position=(800.0, 0.0), rotation_deg=180.0
    )
    graph.add_piece(pb)
    graph.add_piece(lc1)
    graph.add_piece(lc2)

    state = evaluate_flow_direction(graph, catalog.get)
    assert state.has_conflict is True
    assert state.conflicting_instance_ids == frozenset({"lc_1", "lc_2"})

    # Rotating lc_2 to 0 deg aligns both directional pieces -> resolves conflict
    lc2.rotation_deg = 0.0
    aligned = evaluate_flow_direction(graph, catalog.get)
    assert aligned.has_conflict is False
    assert aligned.is_locked is True
    assert aligned.direction == "forward"

    # Undo command directly swaps when unlocked
    engine = TrackDesignerEngine(parts_engine=_StubPartsEngine(catalog))
    engine.place_at_position("PB_1", 0.0, 0.0, snap=False)
    stack = QUndoStack()
    stack.push(SwapFlowDirectionCommand(engine))
    assert engine.flow_direction == "reverse"
    stack.undo()
    assert engine.flow_direction == "forward"
