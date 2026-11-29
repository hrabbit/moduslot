"""Tests for the 'Show in Part Manager' contextual action in TrackPropertiesDock."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from slotforge.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_show_in_part_manager_button_label_tooltip_and_visibility(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Show in Part Manager button is visible only on single selection and hidden for 0 or >1."""
    engine = _make_engine(tmp_path)
    dock = TrackPropertiesDock(engine=engine)
    qtbot.addWidget(dock)
    dock.show()

    btn = dock.btn_show_in_part_manager
    assert btn is dock.btn_view_in_catalog
    assert btn.text() == "Show in Part Manager"
    assert "2D CAD blueprint" in btn.toolTip()

    # Empty selection -> hidden
    assert btn.isVisible() is False

    p1 = engine.place_at_track_head("C8205")
    p2 = engine.place_at_track_head("C8206 (C)")
    assert p1 is not None and p2 is not None

    # Single selection -> visible
    engine.select_piece(p1.instance_id)
    assert btn.isVisible() is True

    # Multi-selection -> hidden
    engine.select_pieces([p1.instance_id, p2.instance_id])
    assert btn.isVisible() is False

    # Cleared selection -> hidden
    engine.select_piece(None)
    assert btn.isVisible() is False


def test_show_in_part_manager_click_emits_inspect_part_requested(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Clicking Show in Part Manager emits EventBus.inspect_part_requested(sku, system_id)."""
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
    bus.inspect_part_requested.connect(lambda sku, sys_id: emitted.append((sku, sys_id)))

    qtbot.mouseClick(dock.btn_show_in_part_manager, Qt.MouseButton.LeftButton)

    assert emitted == [("C8205", "scalextric_sport_132")]


def test_show_in_part_manager_falls_back_to_default_system_id(
    qtbot: QtBot,
) -> None:
    """When piece and catalog lack system_id, handler defaults to scalextric_sport_132."""
    engine = TrackDesignerEngine()
    bus = EventBus()
    dock = TrackPropertiesDock(engine=engine, event_bus=bus)
    qtbot.addWidget(dock)

    # No-op when nothing selected
    emitted: list[tuple[str, str]] = []
    bus.inspect_part_requested.connect(lambda sku, sys_id: emitted.append((sku, sys_id)))
    dock.on_show_in_part_manager_clicked()
    assert emitted == []

    # Piece without system_id or parts catalog entry
    from modules.track_designer.models import PlacedPiece

    custom_piece = PlacedPiece(instance_id="p_custom", part_number="CUSTOM_1", system_id="")
    engine.graph.add_piece(custom_piece)
    engine.select_piece(custom_piece.instance_id)
    dock.on_show_in_part_manager_clicked()

    assert emitted == [("CUSTOM_1", "scalextric_sport_132")]
