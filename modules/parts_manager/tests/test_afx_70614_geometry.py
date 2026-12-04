"""Geometric verification tests for AFX-70614 / 8992 9\" Hairpin Squeeze Turnaround."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import geometry_from_dict
from modules.parts_manager.validator import validate_track_part


def _load_afx_70614(tmp_path: Path) -> dict:
    user_dir = tmp_path / "user_parts"
    user_dir.mkdir(parents=True, exist_ok=True)
    engine = PartsManagerEngine(user_parts_dir=user_dir)
    engine.reload_catalog()
    part = engine.get_part("AFX-70614")
    assert part is not None
    assert validate_track_part(part, allow_legacy=False) == []
    return part


def _unit_tangent(dx: float, dy: float) -> tuple[float, float]:
    mag = math.hypot(dx, dy)
    assert mag > 1e-9
    return (dx / mag, dy / mag)


def test_afx_70614_overall_dimensions(tmp_path: Path) -> None:
    """Length = 228.6 mm (9.0\"), Width = 152.4 mm (6.0\"), Lead-in = 152.4 mm (6.0\")."""
    part = _load_afx_70614(tmp_path)
    surface = part["surface"]

    assert surface["length_mm"] == pytest.approx(228.6, abs=1e-6)
    assert surface["width_mm"] == pytest.approx(152.4, abs=1e-6)
    assert surface["straight_length_mm"] == pytest.approx(152.4, abs=1e-6)
    assert surface["turn_radius_outer_mm"] == pytest.approx(76.2, abs=1e-6)
    assert surface["center_seam_gap_mm"] == pytest.approx(0.0, abs=1e-6)

    xs = [pt["x"] for pt in surface["boundary_polygon"]]
    ys = [pt["y"] for pt in surface["boundary_polygon"]]
    assert min(xs) == pytest.approx(-76.2, abs=1e-4)
    assert max(xs) == pytest.approx(76.2, abs=1e-4)
    assert min(ys) == pytest.approx(0.0, abs=1e-4)
    assert max(ys) == pytest.approx(228.6, abs=1e-4)


def test_afx_70614_ports_and_normals(tmp_path: Path) -> None:
    """Port A at (+38.1, 0.0) and Port B at (-38.1, 0.0) with outward normals (0, -1)."""
    part = _load_afx_70614(tmp_path)
    ports = {p["port_id"]: p for p in part["ports"]}

    assert ports["PORT_A"]["position"] == {"x": 38.1, "y": 0.0}
    assert ports["PORT_A"]["normal"] == {"dx": 0.0, "dy": -1.0}
    assert ports["PORT_A"]["width_mm"] == pytest.approx(76.2, abs=1e-6)

    assert ports["PORT_B"]["position"] == {"x": -38.1, "y": 0.0}
    assert ports["PORT_B"]["normal"] == {"dx": 0.0, "dy": -1.0}
    assert ports["PORT_B"]["width_mm"] == pytest.approx(76.2, abs=1e-6)


def test_afx_70614_lane_clearance_and_pitch_profile(tmp_path: Path) -> None:
    """Verify 38.10 mm pitch on entry/exit and 19.05 mm squeeze pitch through the 180 deg arc."""
    part = _load_afx_70614(tmp_path)
    slots = {s["slot_id"]: s for s in part["slots"]}
    outer_segs = slots["SLOT_OUTER"]["geometry"]["segments"]
    inner_segs = slots["SLOT_INNER"]["geometry"]["segments"]

    assert len(outer_segs) == 3
    assert len(inner_segs) == 5

    # y = 0.0 (Port A entry): 57.15 - 19.05 = 38.10 mm
    assert outer_segs[0]["p0"]["x"] - inner_segs[0]["p0"]["x"] == pytest.approx(38.10, abs=1e-6)
    # y = 76.2 (end of straight parallel lead-in): 57.15 - 19.05 = 38.10 mm
    assert inner_segs[0]["p1"] == {"x": 19.05, "y": 76.2}
    assert outer_segs[0]["p1"]["x"] - inner_segs[0]["p1"]["x"] == pytest.approx(38.10, abs=1e-6)
    # y = 152.4 (turnaround apex start): 57.15 - 38.10 = 19.05 mm (half normal pitch)
    assert inner_segs[1]["p3"] == {"x": 38.1, "y": 152.4}
    assert outer_segs[0]["p1"]["x"] - inner_segs[1]["p3"]["x"] == pytest.approx(19.05, abs=1e-6)

    # Constant 19.05 mm radial clearance throughout the entire 180 deg turnaround arc
    outer_arc = geometry_from_dict(outer_segs[1])
    inner_arc = geometry_from_dict(inner_segs[2])
    assert outer_segs[1]["radius"] == pytest.approx(57.15, abs=1e-6)
    assert inner_segs[2]["radius"] == pytest.approx(38.10, abs=1e-6)
    for k in range(19):
        t = k / 18.0
        po = outer_arc.point_at(t)
        pi = inner_arc.point_at(t)
        radial_sep = math.hypot(po.x - pi.x, po.y - pi.y)
        assert radial_sep == pytest.approx(19.05, abs=1e-4)

    # Return leg symmetry at y = 152.4, y = 76.2, y = 0.0
    assert inner_segs[3]["p0"] == {"x": -38.1, "y": 152.4}
    assert inner_segs[3]["p3"] == {"x": -19.05, "y": 76.2}
    assert inner_segs[4]["p1"] == {"x": -19.05, "y": 0.0}
    assert abs(outer_segs[2]["p1"]["x"] - inner_segs[4]["p1"]["x"]) == pytest.approx(
        38.10, abs=1e-6
    )


def test_afx_70614_c1_tangent_continuity_at_transitions(tmp_path: Path) -> None:
    """Tangent vectors at y=76.2 and y=152.4 transitions are strictly C1 continuous."""
    part = _load_afx_70614(tmp_path)
    slots = {s["slot_id"]: s for s in part["slots"]}
    inner_segs = slots["SLOT_INNER"]["geometry"]["segments"]

    # Entry straight -> entry cubic Bezier at y = 76.2
    seg0 = inner_segs[0]
    seg1 = inner_segs[1]
    assert seg0["p1"] == seg1["p0"]
    t_line_in = _unit_tangent(seg0["p1"]["x"] - seg0["p0"]["x"], seg0["p1"]["y"] - seg0["p0"]["y"])
    t_bez1_start = _unit_tangent(
        seg1["p1"]["x"] - seg1["p0"]["x"], seg1["p1"]["y"] - seg1["p0"]["y"]
    )
    assert t_line_in == pytest.approx((0.0, 1.0), abs=1e-6)
    assert t_bez1_start == pytest.approx(t_line_in, abs=1e-6)

    # Entry cubic Bezier -> 180 deg arc at y = 152.4 (theta = 0 -> tangent (0, +1))
    t_bez1_end = _unit_tangent(seg1["p3"]["x"] - seg1["p2"]["x"], seg1["p3"]["y"] - seg1["p2"]["y"])
    assert t_bez1_end == pytest.approx((0.0, 1.0), abs=1e-6)

    # 180 deg arc -> exit cubic Bezier at y = 152.4 (theta = 180 -> tangent (0, -1))
    seg3 = inner_segs[3]
    t_bez2_start = _unit_tangent(
        seg3["p1"]["x"] - seg3["p0"]["x"], seg3["p1"]["y"] - seg3["p0"]["y"]
    )
    assert t_bez2_start == pytest.approx((0.0, -1.0), abs=1e-6)

    # Exit cubic Bezier -> exit straight at y = 76.2
    seg4 = inner_segs[4]
    assert seg3["p3"] == seg4["p0"]
    t_bez2_end = _unit_tangent(seg3["p3"]["x"] - seg3["p2"]["x"], seg3["p3"]["y"] - seg3["p2"]["y"])
    t_line_out = _unit_tangent(seg4["p1"]["x"] - seg4["p0"]["x"], seg4["p1"]["y"] - seg4["p0"]["y"])
    assert t_line_out == pytest.approx((0.0, -1.0), abs=1e-6)
    assert t_bez2_end == pytest.approx(t_line_out, abs=1e-6)
