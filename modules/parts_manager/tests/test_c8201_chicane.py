"""Chicane categorization and constant-radius arc verification tests for Scalextric C8201 (J)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import Arc, Point2D, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.parts_manager.view import PartsManagerView
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.palette import PartsPaletteWidget


def _make_parts_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def _load_c8201(tmp_path: Path) -> dict[str, Any]:
    engine = _make_parts_engine(tmp_path)
    part = engine.get_part("C8201 (J)")
    assert part is not None, "C8201 (J) not found in bundled catalog"
    return part


def _point_strictly_inside_polygon(
    px: float,
    py: float,
    polygon: list[tuple[float, float]],
) -> bool:
    """Ray-casting test returning True when (px, py) lies strictly inside polygon."""
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            x_intersect = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_intersect:
                inside = not inside
    return inside


def test_c8201_category_is_chicane(tmp_path: Path) -> None:
    """C8201 (J) is categorized under Chicane alongside C8246 (G) and C8246 (H)."""
    engine = _make_parts_engine(tmp_path)
    c8201 = engine.get_part("C8201 (J)")
    c8246_g = engine.get_part("C8246 (G)")
    c8246_h = engine.get_part("C8246 (H)")
    assert c8201 is not None and c8246_g is not None and c8246_h is not None

    assert c8201["category"] == "Chicane"
    assert c8201["category"].lower() == "chicane"
    assert c8201["category"] == c8246_g["category"] == c8246_h["category"]
    assert validate_track_part(c8201, allow_legacy=False) == []


def test_c8201_consistent_radius_arcs_and_25_5mm_offset(tmp_path: Path) -> None:
    """Both SLOT_L0 and SLOT_L1 are constant-radius circular arcs with exact 25.5 mm pitch."""
    part = _load_c8201(tmp_path)
    slots_by_id = {slot["slot_id"]: slot for slot in part["slots"]}
    assert set(slots_by_id) == {"SLOT_L0", "SLOT_L1"}

    slot_l0 = slots_by_id["SLOT_L0"]
    slot_l1 = slots_by_id["SLOT_L1"]
    assert slot_l0["geometry"]["type"] == "arc"
    assert slot_l1["geometry"]["type"] == "arc"

    arc_l0 = geometry_from_dict(slot_l0["geometry"])
    arc_l1 = geometry_from_dict(slot_l1["geometry"])
    assert isinstance(arc_l0, Arc)
    assert isinstance(arc_l1, Arc)

    # Outer lane preserves normal 39.0 mm outer border: 300.0 - 39.0 = 261.0 mm
    assert arc_l1.radius == pytest.approx(261.0, abs=1e-6)
    # Inner lane offset inward by exactly 25.5 mm: 261.0 - 25.5 = 235.5 mm
    assert arc_l0.radius == pytest.approx(235.5, abs=1e-6)
    assert (arc_l1.radius - arc_l0.radius) == pytest.approx(25.5, abs=1e-6)

    # Constant 25.5 mm radial pitch from start to finish across 90.0° sweep
    assert arc_l0.start_angle_deg == pytest.approx(0.0, abs=1e-6)
    assert arc_l0.sweep_angle_deg == pytest.approx(90.0, abs=1e-6)
    assert arc_l1.start_angle_deg == pytest.approx(0.0, abs=1e-6)
    assert arc_l1.sweep_angle_deg == pytest.approx(90.0, abs=1e-6)

    for i in range(51):
        t = i / 50.0
        p0 = arc_l0.point_at(t)
        p1 = arc_l1.point_at(t)
        assert math.hypot(p0.x, p0.y) == pytest.approx(235.5, abs=1e-6)
        assert math.hypot(p1.x, p1.y) == pytest.approx(261.0, abs=1e-6)
        assert p0.distance_to(p1) == pytest.approx(25.5, abs=1e-6)


def test_c8201_port_terminal_mating_alignment(tmp_path: Path) -> None:
    """PORT_ENTRY and PORT_EXIT terminals match exact arc endpoints (L2-to-L3 topology)."""
    part = _load_c8201(tmp_path)
    ports_by_id = {port["port_id"]: port for port in part["ports"]}
    assert set(ports_by_id) == {"PORT_ENTRY", "PORT_EXIT"}

    entry_terms = {
        t["terminal_id"]: Point2D.from_dict(t["position"])
        for t in ports_by_id["PORT_ENTRY"]["terminals"]
    }
    exit_terms = {
        t["terminal_id"]: Point2D.from_dict(t["position"])
        for t in ports_by_id["PORT_EXIT"]["terminals"]
    }

    assert entry_terms["T_ENTRY_L0"].x == pytest.approx(235.5, abs=1e-6)
    assert entry_terms["T_ENTRY_L0"].y == pytest.approx(0.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L1"].x == pytest.approx(261.0, abs=1e-6)
    assert entry_terms["T_ENTRY_L1"].y == pytest.approx(0.0, abs=1e-6)

    assert exit_terms["T_EXIT_L0"].x == pytest.approx(0.0, abs=1e-6)
    assert exit_terms["T_EXIT_L0"].y == pytest.approx(235.5, abs=1e-6)
    assert exit_terms["T_EXIT_L1"].x == pytest.approx(0.0, abs=1e-6)
    assert exit_terms["T_EXIT_L1"].y == pytest.approx(261.0, abs=1e-6)

    all_terms = {**entry_terms, **exit_terms}
    for slot in part["slots"]:
        arc = geometry_from_dict(slot["geometry"])
        start_term = all_terms[slot["start_terminal_id"]]
        end_term = all_terms[slot["end_terminal_id"]]
        assert arc.point_at(0.0).distance_to(start_term) == pytest.approx(0.0, abs=1e-6)
        assert arc.point_at(1.0).distance_to(end_term) == pytest.approx(0.0, abs=1e-6)


def test_c8201_arc_points_strictly_inside_boundary_polygon(tmp_path: Path) -> None:
    """50 interior sample points along both arcs lie strictly inside layer 1 boundary polygon."""
    part = _load_c8201(tmp_path)
    poly = [(float(pt["x"]), float(pt["y"])) for pt in part["surface"]["boundary_polygon"]]

    for slot in part["slots"]:
        arc = geometry_from_dict(slot["geometry"])
        for i in range(1, 51):
            t = i / 51.0
            pt = arc.point_at(t)
            assert _point_strictly_inside_polygon(pt.x, pt.y, poly), (
                f"{slot['slot_id']} sample t={t:.4f} ({pt.x:.3f}, {pt.y:.3f}) outside boundary"
            )


def test_c8201_displayed_under_chicane_in_parts_manager_and_track_designer(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """C8201 (J) appears under Chicane alongside C8246 (G)/(H) in both catalog tree and palette."""
    parts_engine = _make_parts_engine(tmp_path)

    # 1. Parts Manager Catalog Tree
    view = PartsManagerView(engine=parts_engine)
    qtbot.addWidget(view)
    view.refresh_catalog_tree()

    chicane_part_ids: list[str] = []
    curve_part_ids: list[str] = []
    for i in range(view.catalog_tree.topLevelItemCount()):
        brand_item = view.catalog_tree.topLevelItem(i)
        if brand_item is None or brand_item.text(0) != "Scalextric":
            continue
        for j in range(brand_item.childCount()):
            sys_item = brand_item.child(j)
            for k in range(sys_item.childCount()):
                cat_item = sys_item.child(k)
                cat_name = cat_item.text(0)
                child_ids = [
                    str(cat_item.child(m).data(0, Qt.ItemDataRole.UserRole))
                    for m in range(cat_item.childCount())
                ]
                if cat_name == "Chicane":
                    chicane_part_ids.extend(child_ids)
                elif cat_name == "Curve":
                    curve_part_ids.extend(child_ids)

    assert "C8201 (J)" in chicane_part_ids
    assert "C8246 (G)" in chicane_part_ids
    assert "C8246 (H)" in chicane_part_ids
    assert "C8201 (J)" not in curve_part_ids

    # 2. Track Designer Parts Palette
    td_engine = TrackDesignerEngine(parts_engine=parts_engine)
    palette = PartsPaletteWidget(td_engine)
    qtbot.addWidget(palette)
    palette.refresh_catalog()

    # Select Scalextric brand & Scalextric Sport 1:32 system
    brand_idx = palette.brand_combo.findData("scalextric")
    assert brand_idx >= 0
    palette.brand_combo.setCurrentIndex(brand_idx)
    sys_idx = palette.system_combo.findData("scalextric_sport_132")
    assert sys_idx >= 0
    palette.system_combo.setCurrentIndex(sys_idx)

    assert "Chicane" in palette._category_sections
    _header, chicane_body = palette._category_sections["Chicane"]
    chicane_cards = [card.part_number for card in palette._cards if card.parent() is chicane_body]
    assert "C8201 (J)" in chicane_cards
    assert "C8246 (G)" in chicane_cards
    assert "C8246 (H)" in chicane_cards
