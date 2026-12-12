"""Unit and UI tests for Track Mode (analog/digital) flag, auto-locking, and conflicts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import classify_part_system_mode
from modules.track_designer.models import TrackCircuitGraph
from modules.track_designer.persistence import TrackSerializer
from modules.track_designer.view import TrackDesignerView
from moduslot.services.event_bus import EventBus


def _make_parts_engine(tmp_path: Path) -> PartsManagerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return parts_engine


def _make_view(
    qtbot: QtBot,
    tmp_path: Path,
) -> tuple[TrackDesignerEngine, TrackDesignerView]:
    bus = EventBus()
    parts_engine = _make_parts_engine(tmp_path)
    engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)
    return engine, view


def _render_canvas(view: TrackDesignerView) -> None:
    img = QImage(320, 240, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        view.canvas.render(painter, QRectF(0, 0, 320, 240))
    finally:
        painter.end()


def test_catalog_system_types_and_serializer_roundtrip(tmp_path: Path) -> None:
    """C8435 is dual-mode, C8222 is analog-only, C7036 is digital-only, and track_mode persists."""
    parts_engine = _make_parts_engine(tmp_path)
    c8435 = parts_engine.get_part("C8435")
    c8222 = parts_engine.get_part("C8222")
    c7036 = parts_engine.get_part("C7036")
    c8205 = parts_engine.get_part("C8205")

    assert classify_part_system_mode(c8435) == "dual"
    assert classify_part_system_mode(c8222) == "analog_only"
    assert classify_part_system_mode(c7036) == "digital_only"
    assert classify_part_system_mode(c8205) == "dual"

    # System inheritance fallback when part omits system_types
    inherited_part: dict[str, Any] = {"part_number": "CUSTOM_1", "system_id": "custom_dig"}
    assert classify_part_system_mode(inherited_part, {"system_types": ["digital"]}) == (
        "digital_only"
    )
    assert classify_part_system_mode(inherited_part, {"system_types": ["analog"]}) == "analog_only"

    # Default new layout is "analog" and persists/restores "digital"
    graph = TrackCircuitGraph()
    assert graph.track_mode == "analog"
    graph.track_mode = "digital"

    save_path = tmp_path / "mode_layout.json"
    TrackSerializer.save(graph, save_path)
    loaded = TrackSerializer.load(save_path)
    assert loaded.track_mode == "digital"

    # Legacy JSON without metadata.track_mode defaults to "analog"
    legacy = TrackSerializer.from_dict({"schema_version": "1.0", "pieces": []})
    assert legacy.track_mode == "analog"


def test_dual_mode_c8435_allows_toggle_with_undo_redo_and_persistence(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Placing C8435 with standard straights keeps Track Mode unlocked and undoable."""
    del isolated_runtime_root
    engine, view = _make_view(qtbot, tmp_path)

    pb = engine.place_at_position("C8435", 0.0, 0.0, snap=False)
    straight = engine.place_at_track_head("C8205")
    assert pb is not None and straight is not None

    state = engine.evaluate_track_mode()
    assert state.mode == "analog"
    assert state.is_locked is False
    assert state.lock_reason == "none"
    assert state.has_conflict is False

    # Global Track Mode selector is unlocked and defaults to Analog
    assert view.properties_widget.track_mode_combo.isEnabled() is True
    assert view.properties_widget.track_mode_combo.currentData() == "analog"

    # Selecting C8435 shows the Powerbase Properties Track Mode card, also unlocked
    engine.select_piece(pb.instance_id)
    assert view.properties_widget.selection_track_mode_card.isHidden() is False
    assert view.properties_widget.selection_track_mode_combo.isEnabled() is True
    assert view.properties_widget.selection_track_mode_combo.currentData() == "analog"

    # Switch to Digital via the Powerbase Properties combo -> marks dirty & persists
    view.undo_stack.setClean()
    digital_idx = view.properties_widget.selection_track_mode_combo.findData("digital")
    view.properties_widget.selection_track_mode_combo.setCurrentIndex(digital_idx)

    assert engine.track_mode == "digital"
    assert view.undo_stack.isClean() is False
    assert view.properties_widget.track_mode_combo.currentData() == "digital"

    # Persist & reload preserves "digital"
    save_path = tmp_path / "c8435_digital.json"
    TrackSerializer.save(engine.graph, save_path)
    reloaded = TrackSerializer.load(save_path)
    assert reloaded.track_mode == "digital"

    # Undo/Redo toggles back to analog and forward to digital
    view.undo_stack.undo()
    assert engine.track_mode == "analog"
    assert view.properties_widget.selection_track_mode_combo.currentData() == "analog"

    view.undo_stack.redo()
    assert engine.track_mode == "digital"
    assert view.properties_widget.track_mode_combo.currentData() == "digital"


def test_digital_only_part_auto_switches_locks_and_unlocks_on_removal(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Adding C7036 on an analog track auto-switches to Digital and locks; removing unlocks."""
    del isolated_runtime_root
    engine, view = _make_view(qtbot, tmp_path)

    pb = engine.place_at_position("C8435", 0.0, 0.0, snap=False)
    assert pb is not None
    assert engine.track_mode == "analog"

    # Add digital-only double lane changer C7036 -> auto-switches to "digital" and locks
    lc = engine.place_at_track_head("C7036")
    assert lc is not None
    state = engine.evaluate_track_mode()
    assert state.mode == "digital"
    assert state.is_locked is True
    assert state.lock_reason == "digital_parts"
    assert state.has_conflict is False
    assert engine.set_track_mode("analog") is False

    assert view.properties_widget.track_mode_combo.isEnabled() is False
    assert view.properties_widget.track_mode_combo.currentData() == "digital"
    assert view.properties_widget.track_mode_status_label.isHidden() is False

    engine.select_piece(pb.instance_id)
    assert view.properties_widget.selection_track_mode_combo.isEnabled() is False
    assert view.properties_widget.selection_track_mode_status_label.isHidden() is False

    # Removing C7036 unlocks the mode toggle again
    engine.select_piece(lc.instance_id)
    engine.delete_selected()
    unlocked = engine.evaluate_track_mode()
    assert unlocked.is_locked is False
    assert unlocked.lock_reason == "none"
    assert unlocked.mode == "digital"
    assert view.properties_widget.track_mode_combo.isEnabled() is True


def test_analog_and_digital_only_parts_trigger_conflict_and_clear_on_removal(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Mixing C8222 (analog-only) and C7036 (digital-only) flags conflict on canvas and dock."""
    del isolated_runtime_root
    engine, view = _make_view(qtbot, tmp_path)

    pb_analog = engine.place_at_position("C8222", 0.0, 0.0, snap=False)
    assert pb_analog is not None

    # Analog-only powerbase alone locks to Analog cleanly
    analog_state = engine.evaluate_track_mode()
    assert analog_state.mode == "analog"
    assert analog_state.is_locked is True
    assert analog_state.lock_reason == "analog_parts"
    assert analog_state.has_conflict is False

    # Adding digital-only C7036 triggers analog/digital conflict
    lc_digital = engine.place_at_track_head("C7036")
    assert lc_digital is not None
    conflict_state = engine.evaluate_track_mode()
    assert conflict_state.has_conflict is True
    assert conflict_state.is_locked is True
    assert conflict_state.lock_reason == "conflict"
    assert conflict_state.conflicting_instance_ids == frozenset(
        {pb_analog.instance_id, lc_digital.instance_id}
    )
    assert view.canvas.conflicting_mode_piece_ids == frozenset(
        {pb_analog.instance_id, lc_digital.instance_id}
    )
    assert "Incompatible" in view.canvas.piece_items[pb_analog.instance_id].toolTip()
    assert "Incompatible" in view.canvas.piece_items[lc_digital.instance_id].toolTip()

    # Circuit Health shows mode conflict banner & Inspect Mode Conflict selects both pieces
    engine.select_pieces([])
    assert view.properties_widget.mode_conflict_banner.isHidden() is False
    assert view.properties_widget.btn_select_mode_conflict.isHidden() is False
    _render_canvas(view)

    view.properties_widget.btn_select_mode_conflict.click()
    assert engine.selected_piece_ids == {pb_analog.instance_id, lc_digital.instance_id}

    # Removing the digital-only part clears the conflict immediately
    engine.select_piece(lc_digital.instance_id)
    engine.delete_selected()
    cleared = engine.evaluate_track_mode()
    assert cleared.has_conflict is False
    assert cleared.conflicting_instance_ids == frozenset()
    assert view.canvas.conflicting_mode_piece_ids == frozenset()

    engine.select_pieces([])
    assert view.properties_widget.mode_conflict_banner.isHidden() is True
    assert view.properties_widget.btn_select_mode_conflict.isHidden() is True
