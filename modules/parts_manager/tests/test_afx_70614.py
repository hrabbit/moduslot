"""Regression & geometry tests for Tomy AFX 70614 / 8992 15\" Hairpin Curve Turnaround Track."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.models import TrackPart
from modules.parts_manager.validator import validate_track_part
from modules.parts_manager.view import PartsManagerView, _build_rumble_curb_segments
from moduslot.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    user_dir = tmp_path / "user_parts"
    user_dir.mkdir(parents=True, exist_ok=True)
    engine = PartsManagerEngine(user_parts_dir=user_dir)
    engine.reload_catalog()
    return engine


def test_afx_70614_port_distance_and_zero_void_geometry(tmp_path: Path) -> None:
    """PORT_A (+38.1, 0) and PORT_B (-38.1, 0) are exactly 76.2 mm apart with zero void."""
    engine = _make_engine(tmp_path)
    raw = engine.get_part("AFX-70614")
    assert raw is not None
    assert validate_track_part(raw, allow_legacy=False) == []

    part = TrackPart.from_dict(raw)
    assert part.get_port_distance("PORT_A", "PORT_B") == pytest.approx(76.2, abs=1e-6)

    ports_by_id = {p["port_id"]: p for p in part.ports}
    assert ports_by_id["PORT_A"]["position"] == {"x": 38.1, "y": 0.0}
    assert ports_by_id["PORT_B"]["position"] == {"x": -38.1, "y": 0.0}
    assert ports_by_id["PORT_A"]["width_mm"] == pytest.approx(76.2)
    assert ports_by_id["PORT_B"]["width_mm"] == pytest.approx(76.2)

    # Monolithic body dimensions: 152.4 mm width (2 x 3" roadbeds), 457.2 mm length (15" + 3" cap)
    assert raw["surface"]["width_mm"] == pytest.approx(152.4)
    assert raw["surface"]["length_mm"] == pytest.approx(457.2)
    assert raw["surface"]["straight_length_mm"] == pytest.approx(381.0)
    assert raw["surface"]["turn_radius_outer_mm"] == pytest.approx(76.2)

    # Missing port raises KeyError cleanly
    with pytest.raises(KeyError):
        part.get_port_distance("PORT_A", "NONEXISTENT")


def test_afx_70614_outer_and_inner_slot_turn_radii(tmp_path: Path) -> None:
    """Outer slot loops at R=57.15 mm (2.25\") and inner slot loops at R=19.05 mm (0.75\")."""
    engine = _make_engine(tmp_path)
    raw = engine.get_part("AFX-70614")
    assert raw is not None

    slots_by_id = {s["slot_id"]: s for s in raw["slots"]}
    outer_segs = slots_by_id["SLOT_OUTER"]["geometry"]["segments"]
    inner_segs = slots_by_id["SLOT_INNER"]["geometry"]["segments"]

    assert len(outer_segs) == 3
    assert len(inner_segs) == 3

    outer_arc = outer_segs[1]
    inner_arc = inner_segs[1]
    assert outer_arc["type"] == "arc"
    assert inner_arc["type"] == "arc"
    assert outer_arc["center"] == {"x": 0.0, "y": 381.0}
    assert inner_arc["center"] == {"x": 0.0, "y": 381.0}
    assert outer_arc["radius"] == pytest.approx(57.15, abs=1e-6)
    assert inner_arc["radius"] == pytest.approx(19.05, abs=1e-6)


def test_afx_70614_catalog_search_and_alias_lookup(tmp_path: Path) -> None:
    """Searching for '8992', '70614', or 'Hairpin' returns AFX-70614; alias lookup resolves it."""
    engine = _make_engine(tmp_path)

    for query in ("8992", "70614", "Hairpin", "AFX-8992"):
        results = engine.get_catalog({"search": query})
        pns = [p["part_number"] for p in results]
        assert "AFX-70614" in pns, f"Query {query!r} did not return AFX-70614"

    for key in ("AFX-70614", "70614", "8992", "AFX-8992", "701614"):
        resolved = engine.get_part(key)
        assert resolved is not None, f"get_part({key!r}) returned None"
        assert resolved["part_number"] == "AFX-70614"


def test_afx_70614_2d_and_3d_rendering_with_rumble_curbs(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """2D schematic and 3D isometric extrusion render cleanly with red-and-white rumble curbs."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    engine = PartsManagerEngine()
    engine.reload_catalog()

    raw = engine.get_part("AFX-70614")
    assert raw is not None

    curb_segments = _build_rumble_curb_segments(raw)
    assert len(curb_segments) == 12
    assert {color for _, color in curb_segments} == {"#EF4444", "#FFFFFF"}

    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    view.display_part(raw)

    assert view.canvas_2d.part is not None
    assert view.canvas_2d.part["part_number"] == "AFX-70614"
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()
