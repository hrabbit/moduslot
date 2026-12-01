"""Unit and UI tests for interactive Parts Palette live search and shortcuts."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import PartsPaletteWidget
from modules.track_designer.view import TrackDesignerView


def _make_parts_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def _select_scalextric_sport(palette: PartsPaletteWidget) -> None:
    brand_idx = palette.brand_combo.findData("scalextric")
    assert brand_idx >= 0
    palette.brand_combo.setCurrentIndex(brand_idx)
    sys_idx = palette.system_combo.findData("scalextric_sport_132")
    assert sys_idx >= 0
    palette.system_combo.setCurrentIndex(sys_idx)


def _visible_part_numbers(palette: PartsPaletteWidget) -> set[str]:
    return {card.part_number for card in palette.part_cards if not card.isHidden()}


def test_palette_search_filters_by_sku_c8529(qtbot: QtBot, tmp_path: Path) -> None:
    """Typing 'C8529' filters down to the new R2 90° curve and hides unrelated categories."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()
    _select_scalextric_sport(palette)

    palette.search_input.setText("C8529")

    assert _visible_part_numbers(palette) == {"C8529 (CF)"}
    curve_btn, curve_body = palette._category_sections["Curve"]
    straight_btn, straight_body = palette._category_sections["Straight"]
    assert not curve_btn.isHidden()
    assert not curve_body.isHidden()
    assert straight_btn.isHidden()
    assert straight_body.isHidden()
    assert palette._no_matches_label is not None
    assert palette._no_matches_label.isHidden()


def test_palette_search_r2_auto_expands_collapsed_categories(qtbot: QtBot, tmp_path: Path) -> None:
    """Searching 'R2' shows all R2 curves and auto-expands collapsed matching categories."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()
    _select_scalextric_sport(palette)

    # Collapse the Curve category before searching
    curve_btn, curve_body = palette._category_sections["Curve"]
    curve_btn.setChecked(False)
    assert curve_body.isHidden()

    palette.search_input.setText("R2")

    visible = _visible_part_numbers(palette)
    assert {"C8206 (C)", "C8529 (CF)", "C8203 (E)", "C8234 (U)", "C7007"} <= visible
    assert "C8205" not in visible
    assert not curve_btn.isHidden()
    assert curve_btn.isChecked()
    assert not curve_body.isHidden()

    # Clearing search restores full catalog visibility and previous collapsed state
    palette.search_input.clear()
    assert len(_visible_part_numbers(palette)) == len(palette.part_cards)
    assert not curve_btn.isChecked()
    assert curve_body.isHidden()
    assert not palette._category_sections["Straight"][0].isHidden()


def test_palette_search_dimension_keywords_and_empty_state(qtbot: QtBot, tmp_path: Path) -> None:
    """Search matches dimensions/keywords and shows empty-state label when nothing matches."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    palette = PartsPaletteWidget(engine=td_engine)
    qtbot.addWidget(palette)
    palette.show()
    _select_scalextric_sport(palette)

    palette.search_input.setText("350mm")
    assert "C8205" in _visible_part_numbers(palette)

    palette.search_input.setText("single-lane")
    assert {"C7016 (CC)", "C7017"} <= _visible_part_numbers(palette)

    palette.search_input.setText("nonexistent_part_xyz")
    assert _visible_part_numbers(palette) == set()
    for btn, body in palette._category_sections.values():
        assert btn.isHidden()
        assert body.isHidden()
    assert palette._no_matches_label is not None
    assert not palette._no_matches_label.isHidden()
    assert palette._no_matches_label.text() == "(No parts matching 'nonexistent_part_xyz')"

    # Whitespace-only query behaves as empty query
    palette.search_input.setText("   ")
    assert len(_visible_part_numbers(palette)) == len(palette.part_cards)
    assert palette._no_matches_label.isHidden()


def test_palette_search_shortcuts_ctrl_f_and_escape(qtbot: QtBot, tmp_path: Path) -> None:
    """Ctrl+F focuses/selects search input; Escape clears query and returns focus to canvas."""
    parts_engine = _make_parts_engine(tmp_path)
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    view = TrackDesignerView(engine=td_engine)
    qtbot.addWidget(view)
    view.show()

    # Hide palette and trigger focus_palette_search (Ctrl+F action target)
    view.toggle_palette(False)
    assert view.palette_widget.isHidden()

    view.palette_widget.search_input.setText("C8529")
    view.action_search_palette.trigger()
    assert not view.palette_widget.isHidden()
    assert view.palette_widget.search_input.selectedText() == "C8529"

    # Pressing Escape inside search_input clears query and emits search_escape_pressed
    escaped: list[bool] = []
    view.palette_widget.search_escape_pressed.connect(lambda: escaped.append(True))
    qtbot.keyPress(view.palette_widget.search_input, Qt.Key.Key_Escape)
    assert view.palette_widget.search_input.text() == ""
    assert escaped == [True]

    # Standalone Ctrl+F keyPress on palette focuses search input
    view.palette_widget.search_input.setText("R3")
    qtbot.keyPress(view.palette_widget, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert view.palette_widget.search_input.selectedText() == "R3"
