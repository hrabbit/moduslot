"""Tests for SpaceUnderlaySelector toolbar widget and canvas underlay collision rendering."""

from __future__ import annotations

import json
from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.space_selector import (
    NONE_UNDERLAY_LABEL,
    SPACE_SELECTOR_MIN_WIDTH_PX,
    SpaceUnderlaySelector,
)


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
    assert selector.count() == 3
    assert selector.itemText(0) == NONE_UNDERLAY_LABEL
    assert selector.itemData(0) is None
    assert selector.itemText(1) == "Basement Room"
    assert selector.itemText(2) == "Garage Table"
    assert selector.selected_space_path is None

    # Selecting index 1 emits space_selected with the Path
    with qtbot.waitSignal(selector.space_selected, timeout=1000) as sig:
        selector.setCurrentIndex(1)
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

    selector.setCurrentIndex(1)
    assert canvas.space_underlay is not None
    assert canvas.space_underlay.name == "Compact Table"
    assert p1.instance_id in canvas.overhanging_piece_ids
    assert not canvas.grab().isNull()

    # Clearing underlay clears collision highlight
    selector.setCurrentIndex(0)
    assert canvas.space_underlay is None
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
