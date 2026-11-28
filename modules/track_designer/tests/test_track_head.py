"""Tests for Track Head positioning, advancing on append, selection, and H toggling."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_track_head_defaults_to_latest_exit_port_and_advances(tmp_path: Path) -> None:
    """Placing pieces automatically sets and advances the Track Head to the new exit port."""
    engine = _make_engine(tmp_path)
    assert engine.track_head is None

    p1 = engine.place_at_track_head("20509")
    assert p1 is not None
    assert engine.track_head is not None
    assert engine.track_head.instance_id == p1.instance_id
    assert engine.track_head.port_id == "PORT_B"
    assert engine.track_head.world_pos == pytest.approx((99.0, 345.0), abs=1e-5)

    p2 = engine.place_at_track_head("20509")
    assert p2 is not None
    assert engine.track_head is not None
    assert engine.track_head.instance_id == p2.instance_id
    assert engine.track_head.port_id == "PORT_B"
    assert engine.track_head.world_pos == pytest.approx((99.0, 690.0), abs=1e-5)


def test_toggle_track_head_with_h_transfers_to_opposite_open_port(tmp_path: Path) -> None:
    """Pressing H transfers the Track Head between open ports on a piece or island."""
    engine = _make_engine(tmp_path)
    assert engine.toggle_track_head() is None

    # Single piece has PORT_A and PORT_B open -> H toggles between them
    p1 = engine.place_at_track_head("20509")
    assert p1 is not None
    assert engine.track_head is not None
    assert engine.track_head.port_id == "PORT_B"

    toggled = engine.toggle_track_head()
    assert toggled is not None
    assert toggled.instance_id == p1.instance_id
    assert toggled.port_id == "PORT_A"

    toggled_back = engine.toggle_track_head()
    assert toggled_back is not None
    assert toggled_back.port_id == "PORT_B"

    # Append a second piece -> island has two open ends (p1:PORT_A and p2:PORT_B)
    p2 = engine.place_at_track_head("20509")
    assert p2 is not None
    assert engine.track_head is not None
    assert (engine.track_head.instance_id, engine.track_head.port_id) == (p2.instance_id, "PORT_B")

    other_end = engine.toggle_track_head()
    assert other_end is not None
    assert (other_end.instance_id, other_end.port_id) == (p1.instance_id, "PORT_A")


def test_selecting_piece_designates_closest_open_port_as_track_head(tmp_path: Path) -> None:
    """Clicking a piece sets the Track Head to the open port nearest the click coordinate."""
    engine = _make_engine(tmp_path)
    p1 = engine.place_at_track_head("20509")
    assert p1 is not None

    # Click near PORT_A (99, 0)
    engine.select_piece(p1.instance_id, click_pos=(99.0, 10.0))
    assert engine.selected_piece_id == p1.instance_id
    assert engine.track_head is not None
    assert engine.track_head.port_id == "PORT_A"

    # Click near PORT_B (99, 345)
    engine.select_piece(p1.instance_id, click_pos=(99.0, 330.0))
    assert engine.track_head is not None
    assert engine.track_head.port_id == "PORT_B"

    # Explicit set_track_head
    head = engine.set_track_head(p1.instance_id, "PORT_A")
    assert head is not None
    assert head.port_id == "PORT_A"
    assert engine.set_track_head("missing", "PORT_A") is None
    assert engine.set_track_head(p1.instance_id, "PORT_INVALID") is None
