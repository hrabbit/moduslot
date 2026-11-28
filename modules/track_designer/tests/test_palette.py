"""Unit and UI tests for PartsPaletteWidget brand/system filtering and MIME drag data."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import MIME_TYPE_SLOTFORGE_PART
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import PartsPaletteWidget, build_part_mime_data


def _make_parts_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def test_palette_filters_by_brand_and_track_system(qtbot: QtBot, tmp_path: Path) -> None:
    """Selecting Tier 1 Brand dynamically filters Tier 2 Track Systems and Part Cards."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)

    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()

    # Brands dropdown includes Carrera and Scalextric
    brand_ids = [
        palette.brand_combo.itemData(i)
        for i in range(palette.brand_combo.count())
        if palette.brand_combo.itemData(i)
    ]
    assert "carrera" in brand_ids
    assert "scalextric" in brand_ids

    # Select Carrera -> should populate Carrera systems (Standard 1:24/1:32 & Carrera GO!!!)
    carrera_idx = palette.brand_combo.findData("carrera")
    assert carrera_idx >= 0
    palette.brand_combo.setCurrentIndex(carrera_idx)
    carrera_systems = [
        palette.system_combo.itemData(i)
        for i in range(palette.system_combo.count())
        if palette.system_combo.itemData(i)
    ]
    assert "carrera_standard_124_132" in carrera_systems
    assert "carrera_go" in carrera_systems
    assert "scalextric_sport_132" not in carrera_systems

    # Select Carrera Standard 1:24/1:32 -> all cards belong to that system
    std_idx = palette.system_combo.findData("carrera_standard_124_132")
    palette.system_combo.setCurrentIndex(std_idx)
    assert len(palette.part_cards) > 0
    assert all(card.system_id == "carrera_standard_124_132" for card in palette.part_cards)

    # Switch to Scalextric -> only Scalextric Sport system appears
    scalextric_idx = palette.brand_combo.findData("scalextric")
    palette.brand_combo.setCurrentIndex(scalextric_idx)
    scalextric_systems = [
        palette.system_combo.itemData(i)
        for i in range(palette.system_combo.count())
        if palette.system_combo.itemData(i)
    ]
    assert scalextric_systems == ["scalextric_sport_132"]
    assert len(palette.part_cards) > 0
    assert all(card.system_id == "scalextric_sport_132" for card in palette.part_cards)


def test_palette_card_mime_data_and_signals(qtbot: QtBot, tmp_path: Path) -> None:
    """Part cards produce valid application/x-slotforge-part MIME data and emit hover/click."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)

    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()

    assert len(palette.part_cards) > 0
    first_card = palette.part_cards[0]

    mime = first_card.create_mime_data()
    assert mime.hasFormat(MIME_TYPE_SLOTFORGE_PART)
    decoded = json.loads(bytes(mime.data(MIME_TYPE_SLOTFORGE_PART).data()).decode("utf-8"))
    assert decoded["part_number"] == first_card.part_number
    assert decoded["system_id"] == first_card.system_id

    # Helper function test
    helper_mime = build_part_mime_data("20509", "carrera_standard_124_132")
    assert helper_mime.hasFormat(MIME_TYPE_SLOTFORGE_PART)

    clicked: list[str] = []
    hovered: list[str] = []
    unhovered: list[bool] = []
    flips: list[bool] = []
    heads: list[bool] = []

    palette.part_clicked.connect(clicked.append)
    palette.part_hovered.connect(hovered.append)
    palette.part_unhovered.connect(lambda: unhovered.append(True))
    palette.flip_requested.connect(lambda: flips.append(True))
    palette.toggle_head_requested.connect(lambda: heads.append(True))

    qtbot.mouseClick(first_card, Qt.MouseButton.LeftButton)
    assert clicked == [first_card.part_number]

    first_card.hovered.emit(first_card.part_number)
    first_card.unhovered.emit(first_card.part_number)
    assert hovered == [first_card.part_number]
    assert unhovered == [True]

    # Keyboard F and H forwarding from palette
    qtbot.keyPress(palette, Qt.Key.Key_F)
    qtbot.keyPress(palette, Qt.Key.Key_H)
    assert flips == [True]
    assert heads == [True]


def test_palette_handles_empty_catalog(qtbot: QtBot) -> None:
    """PartsPaletteWidget gracefully renders an empty state when no parts engine is bound."""
    td_engine = TrackDesignerEngine(parts_engine=None)
    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()
    assert palette.part_cards == []
