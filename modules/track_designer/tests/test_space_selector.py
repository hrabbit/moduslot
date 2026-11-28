"""Tests for SpaceUnderlaySelector toolbar widget and canvas underlay collision rendering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QFileDialog, QGraphicsPolygonItem
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.space_selector import (
    NONE_UNDERLAY_LABEL,
    OPEN_SPACE_FILE_LABEL,
    RECENT_SPACES_HEADER,
    SPACE_SELECTOR_MIN_WIDTH_PX,
    SpaceUnderlaySelector,
)
from modules.track_designer.view import TrackDesignerView


def _write_sample_space(
    path: Path, name: str, half_w: float = 400.0, half_h: float = 400.0
) -> None:
    """Write a closed rectangular Space JSON file centered at (0, 0)."""
    payload = {
        "schema_version": 1,
        "name": name,
        "metadata": {"units": "mm"},
        "handles": [
            {
                "id": "h1",
                "position": {"x": -half_w, "y": -half_h},
                "connected_segment_ids": ["s1", "s4"],
            },
            {
                "id": "h2",
                "position": {"x": half_w, "y": -half_h},
                "connected_segment_ids": ["s1", "s2"],
            },
            {
                "id": "h3",
                "position": {"x": half_w, "y": half_h},
                "connected_segment_ids": ["s2", "s3"],
            },
            {
                "id": "h4",
                "position": {"x": -half_w, "y": half_h},
                "connected_segment_ids": ["s3", "s4"],
            },
        ],
        "segments": [
            {
                "id": "s1",
                "handle_a_id": "h1",
                "handle_b_id": "h2",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s2",
                "handle_a_id": "h2",
                "handle_b_id": "h3",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s3",
                "handle_a_id": "h3",
                "handle_b_id": "h4",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s4",
                "handle_a_id": "h4",
                "handle_b_id": "h1",
                "is_curve": False,
                "bow_offset": 0.0,
            },
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_space_selector_populates_none_plus_saved_spaces_and_min_width(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """SpaceUnderlaySelector has >=160px min width, index 0 None, and lists saved Space JSONs."""
    spaces_dir = tmp_path / "spaces"
    _write_sample_space(spaces_dir / "garage.json", "Garage Table")
    _write_sample_space(spaces_dir / "basement.json", "Basement Room")

    selector = SpaceUnderlaySelector(spaces_dir=spaces_dir)
    qtbot.addWidget(selector)

    assert selector.minimumWidth() >= SPACE_SELECTOR_MIN_WIDTH_PX
    # Index 0: None, Index 1: Open Space File..., Index 2: Disabled header, Index 3+: spaces
    assert selector.count() == 5
    assert selector.itemText(0) == NONE_UNDERLAY_LABEL
    assert selector.itemData(0) is None
    assert selector.itemText(1) == OPEN_SPACE_FILE_LABEL
    assert selector.itemText(2) == RECENT_SPACES_HEADER
    model = selector.model()
    assert isinstance(model, QStandardItemModel)
    header_item = model.item(2)
    assert header_item is not None
    assert not (header_item.flags() & Qt.ItemFlag.ItemIsEnabled)
    assert not (header_item.flags() & Qt.ItemFlag.ItemIsSelectable)
    assert selector.itemText(3) == "Basement Room"
    assert selector.itemText(4) == "Garage Table"
    assert selector.selected_space_path is None

    # Selecting index 3 emits space_selected with the Path
    with qtbot.waitSignal(selector.space_selected, timeout=1000) as sig:
        selector.setCurrentIndex(3)
    assert sig.args == [spaces_dir / "basement.json"]
    assert selector.selected_space_path == spaces_dir / "basement.json"

    # Refreshing preserves current selection
    selector.refresh_spaces()
    assert selector.selected_space_path == spaces_dir / "basement.json"

    # Switching back to index 0 clears selection
    with qtbot.waitSignal(selector.space_selected, timeout=1000) as sig_clear:
        selector.setCurrentIndex(0)
    assert sig_clear.args == [None]


def test_selecting_space_renders_underlay_and_detects_overhang_collision(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Selecting a Space renders the underlay on TrackCanvas and flags overhanging pieces."""
    spaces_dir = tmp_path / "spaces"
    small_space = spaces_dir / "compact.json"
    _write_sample_space(small_space, "Compact Table", half_w=250.0, half_h=250.0)

    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(700, 500)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    selector = SpaceUnderlaySelector(spaces_dir=spaces_dir)
    qtbot.addWidget(selector)
    selector.space_selected.connect(canvas.set_space_underlay)

    # Place a 345mm straight starting at (0, 0) -> extends to y=345 > 250 (overhangs!)
    p1 = engine.place_at_track_head("20509")
    assert p1 is not None

    selector.setCurrentIndex(3)
    assert canvas.space_underlay is not None
    assert canvas.space_underlay.name == "Compact Table"
    assert len(canvas.space_underlay_items) == 1
    underlay_item = canvas.space_underlay_items[0]
    assert isinstance(underlay_item, QGraphicsPolygonItem)
    assert underlay_item.scene() is canvas.scene()
    assert underlay_item.zValue() == -1000.0
    assert p1.instance_id in canvas.overhanging_piece_ids
    assert not canvas.grab().isNull()

    # Clearing underlay removes QGraphicsPolygonItem from scene and clears collision highlight
    selector.setCurrentIndex(0)
    assert canvas.space_underlay is None
    assert canvas.space_underlay_items == []
    assert canvas.overhanging_piece_ids == frozenset()


def test_space_underlay_supports_curved_arcs_holes_and_invalid_files(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Space loader handles curved arc segments, inner cutout holes, and malformed JSON safely."""
    spaces_dir = tmp_path / "spaces"
    curved_hole_path = spaces_dir / "curved_with_hole.json"
    payload = {
        "schema_version": 1,
        "name": "Curved Arena",
        "metadata": {"units": "mm"},
        "handles": [
            {"id": "h1", "position": {"x": -600.0, "y": -600.0}},
            {"id": "h2", "position": {"x": 600.0, "y": -600.0}},
            {"id": "h3", "position": {"x": 600.0, "y": 600.0}},
            {"id": "h4", "position": {"x": -600.0, "y": 600.0}},
            # Inner hole (pillar cutout centered at origin)
            {"id": "k1", "position": {"x": -80.0, "y": -80.0}},
            {"id": "k2", "position": {"x": 80.0, "y": -80.0}},
            {"id": "k3", "position": {"x": 80.0, "y": 80.0}},
            {"id": "k4", "position": {"x": -80.0, "y": 80.0}},
        ],
        "segments": [
            {
                "id": "s1",
                "handle_a_id": "h1",
                "handle_b_id": "h2",
                "is_curve": True,
                "bow_offset": 80.0,
            },
            {
                "id": "s2",
                "handle_a_id": "h2",
                "handle_b_id": "h3",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "s3",
                "handle_a_id": "h3",
                "handle_b_id": "h4",
                "is_curve": True,
                "bow_offset": -60.0,
            },
            {
                "id": "s4",
                "handle_a_id": "h4",
                "handle_b_id": "h1",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "ks1",
                "handle_a_id": "k1",
                "handle_b_id": "k2",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "ks2",
                "handle_a_id": "k2",
                "handle_b_id": "k3",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "ks3",
                "handle_a_id": "k3",
                "handle_b_id": "k4",
                "is_curve": False,
                "bow_offset": 0.0,
            },
            {
                "id": "ks4",
                "handle_a_id": "k4",
                "handle_b_id": "k1",
                "is_curve": False,
                "bow_offset": 0.0,
            },
        ],
    }
    spaces_dir.mkdir(parents=True, exist_ok=True)
    curved_hole_path.write_text(json.dumps(payload), encoding="utf-8")

    bad_path = spaces_dir / "broken.json"
    bad_path.write_text("{not valid json", encoding="utf-8")

    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(700, 500)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    # Piece placed at (0, 0) overlaps the inner pillar hole -> flagged as overhang
    p1 = engine.place_at_track_head("20509")
    assert p1 is not None

    assert canvas.set_space_underlay(curved_hole_path) is True
    assert canvas.space_underlay is not None
    assert len(canvas.space_underlay.outer_polygons) == 1
    assert len(canvas.space_underlay.hole_polygons) == 1
    assert p1.instance_id in canvas.overhanging_piece_ids
    assert not canvas.grab().isNull()

    # Malformed file fails gracefully and clears underlay
    assert canvas.set_space_underlay(bad_path) is False
    assert canvas.space_underlay is None

    # refresh_icons() runs cleanly on SpaceUnderlaySelector
    selector = SpaceUnderlaySelector(spaces_dir=spaces_dir)
    qtbot.addWidget(selector)
    selector.refresh_icons()


def test_open_space_file_dialog_loads_external_space_and_handles_cancel(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selecting 'Open Space File...' opens QFileDialog, loads selection, and handles cancel."""
    spaces_dir = tmp_path / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    external_space = tmp_path / "external_rooms" / "loft.space.json"
    _write_sample_space(external_space, "Loft Table", half_w=500.0, half_h=500.0)

    selector = SpaceUnderlaySelector(spaces_dir=spaces_dir)
    qtbot.addWidget(selector)

    # 1. Choosing a file via dialog adds it to recent spaces and emits space_selected
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(external_space), "Space Files (*.json *.space.json)"),
    )
    with qtbot.waitSignal(selector.space_selected, timeout=1000) as sig:
        selector.setCurrentIndex(1)  # Open Space File...
    assert sig.args == [external_space]
    assert selector.selected_space_path == external_space
    assert selector.currentText() == "Loft Table"

    # 2. Cancelling the dialog restores previous active selection without clearing it
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: ("", ""),
    )
    selector.setCurrentIndex(1)
    assert selector.selected_space_path == external_space


def test_track_document_persists_and_reloads_space_underlay_path(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Saving and reloading a Track layout persists and restores space_underlay_path."""
    space_path = tmp_path / "spaces" / "garage.json"
    _write_sample_space(space_path, "Garage Floor", half_w=800.0, half_h=800.0)
    track_path = tmp_path / "tracks" / "circuit.json"

    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)

    assert engine.place_at_track_head("20509") is not None
    assert view.space_selector.select_space_path(space_path, emit=True) is True
    assert view.canvas.space_underlay is not None
    assert engine.space_underlay_path == str(space_path)
    assert view.save_document(track_path) is True

    saved_json = json.loads(track_path.read_text(encoding="utf-8"))
    assert saved_json["space_underlay_path"] == str(space_path)

    # New track clears underlay; reloading restores it automatically
    assert view.new_track() is True
    assert view.canvas.space_underlay is None
    assert engine.space_underlay_path is None

    assert view.load_document(track_path) is True
    assert view.canvas.space_underlay is not None
    assert view.canvas.space_underlay.name == "Garage Floor"
    assert len(view.canvas.space_underlay_items) == 1
    assert view.space_selector.selected_space_path == space_path
