"""Geometric verification tests for AFX-70617 / 8993 9\" x 6\" LR & RL Chicane Tracks."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.parts_manager.view import PartsManagerView
from moduslot.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    user_dir = tmp_path / "user_parts"
    user_dir.mkdir(parents=True, exist_ok=True)
    engine = PartsManagerEngine(user_parts_dir=user_dir)
    engine.reload_catalog()
    return engine


def _unit_tangent(dx: float, dy: float) -> tuple[float, float]:
    mag = math.hypot(dx, dy)
    assert mag > 1e-9
    return (dx / mag, dy / mag)


@pytest.mark.parametrize(
    ("part_number", "expected_offset"),
    [
        ("AFX-70617-LR", 76.2),
        ("AFX-70617-RL", -76.2),
    ],
)
def test_afx_70617_bounding_dimensions_and_validation(
    tmp_path: Path,
    part_number: str,
    expected_offset: float,
) -> None:
    """Both LR and RL variants have 9x6in roadbed footprint, 3in offset, and pass validation."""
    engine = _make_engine(tmp_path)
    part = engine.get_part(part_number)
    assert part is not None
    assert validate_track_part(part, allow_legacy=False) == []

    surface = part["surface"]
    assert surface["length_mm"] == pytest.approx(228.6, abs=1e-6)
    assert surface["width_mm"] == pytest.approx(152.4, abs=1e-6)
    assert surface["roadbed_width_mm"] == pytest.approx(76.2, abs=1e-6)
    assert surface["overall_width_with_curbs_mm"] == pytest.approx(190.5, abs=1e-6)
    assert surface["lateral_offset_mm"] == pytest.approx(expected_offset, abs=1e-6)

    xs = [pt["x"] for pt in surface["boundary_polygon"]]
    ys = [pt["y"] for pt in surface["boundary_polygon"]]
    assert max(xs) - min(xs) == pytest.approx(152.4, abs=1e-3)
    assert max(ys) - min(ys) == pytest.approx(228.6, abs=1e-3)


@pytest.mark.parametrize(
    ("part_number", "expected_offset"),
    [
        ("AFX-70617-LR", 76.2),
        ("AFX-70617-RL", -76.2),
    ],
)
def test_afx_70617_longitudinal_sectors_and_c1_continuity(
    tmp_path: Path,
    part_number: str,
    expected_offset: float,
) -> None:
    """Verify straight entry/exit sectors, C1 cubic Bezier shift, and constant 38.1 mm pitch."""
    engine = _make_engine(tmp_path)
    part = engine.get_part(part_number)
    assert part is not None

    slots = {s["slot_id"]: s for s in part["slots"]}
    l0_segs = slots["SLOT_L0"]["geometry"]["segments"]
    l1_segs = slots["SLOT_L1"]["geometry"]["segments"]
    assert len(l0_segs) == 3
    assert len(l1_segs) == 3

    for segs, entry_x in ((l0_segs, -19.05), (l1_segs, 19.05)):
        exit_x = entry_x + expected_offset
        # 1. Straight entry (y = 0.0 -> 44.45)
        assert segs[0]["p0"] == pytest.approx({"x": entry_x, "y": 0.0}, abs=1e-4)
        assert segs[0]["p1"] == pytest.approx({"x": entry_x, "y": 44.45}, abs=1e-4)

        # 2. Cubic Bezier diversion (y = 44.45 -> 184.15) with vertical C1 tangents
        bez = segs[1]
        assert bez["type"] == "cubic_bezier"
        assert bez["p0"] == pytest.approx({"x": entry_x, "y": 44.45}, abs=1e-4)
        assert bez["p3"] == pytest.approx({"x": exit_x, "y": 184.15}, abs=1e-4)
        t_start = _unit_tangent(bez["p1"]["x"] - bez["p0"]["x"], bez["p1"]["y"] - bez["p0"]["y"])
        t_end = _unit_tangent(bez["p3"]["x"] - bez["p2"]["x"], bez["p3"]["y"] - bez["p2"]["y"])
        assert t_start == pytest.approx((0.0, 1.0), abs=1e-6)
        assert t_end == pytest.approx((0.0, 1.0), abs=1e-6)

        # 3. Straight exit (y = 184.15 -> 228.6)
        assert segs[2]["p0"] == pytest.approx({"x": exit_x, "y": 184.15}, abs=1e-4)
        assert segs[2]["p1"] == pytest.approx({"x": exit_x, "y": 228.6}, abs=1e-4)

    # Constant 38.10 mm lateral lane pitch across the entire S-curve
    bez_l0 = geometry_from_dict(l0_segs[1])
    bez_l1 = geometry_from_dict(l1_segs[1])
    for k in range(21):
        t = k / 20.0
        p0 = bez_l0.point_at(t)
        p1 = bez_l1.point_at(t)
        assert p1.y == pytest.approx(p0.y, abs=1e-4)
        assert p1.x - p0.x == pytest.approx(38.10, abs=1e-4)


def test_afx_70617_paired_lr_plus_rl_cancellation(tmp_path: Path) -> None:
    """Chaining AFX-70617-LR followed by AFX-70617-RL returns centerline to (0.0, 457.2)."""
    engine = _make_engine(tmp_path)
    lr = engine.get_part("AFX-70617-LR")
    rl = engine.get_part("AFX-70617-RL")
    assert lr is not None
    assert rl is not None

    lr_ports = {p["port_id"]: p for p in lr["ports"]}
    rl_ports = {p["port_id"]: p for p in rl["ports"]}

    # Snap RL PORT_A onto LR PORT_B (identical heading; opposing normals (0,1) vs (0,-1))
    dx = lr_ports["PORT_B"]["position"]["x"] - rl_ports["PORT_A"]["position"]["x"]
    dy = lr_ports["PORT_B"]["position"]["y"] - rl_ports["PORT_A"]["position"]["y"]

    final_x = rl_ports["PORT_B"]["position"]["x"] + dx
    final_y = rl_ports["PORT_B"]["position"]["y"] + dy
    assert final_x == pytest.approx(0.0, abs=1e-6)
    assert final_y == pytest.approx(457.2, abs=1e-6)


def test_afx_70617_alias_search_and_2d_3d_rendering(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Searching '70617' or '8993' returns both LR and RL variants and renders cleanly."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    engine = PartsManagerEngine()
    engine.reload_catalog()

    for query in ("70617", "8993"):
        pns = {p["part_number"] for p in engine.get_catalog({"search": query})}
        assert {"AFX-70617-LR", "AFX-70617-RL"} <= pns
        assert "AFX-8993" not in pns

    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()

    for pn in ("AFX-70617-LR", "AFX-70617-RL"):
        part = engine.get_part(pn)
        assert part is not None
        view.display_part(part)
        assert not view.canvas_2d.grab().isNull()
        assert not view.canvas_3d.grab().isNull()
