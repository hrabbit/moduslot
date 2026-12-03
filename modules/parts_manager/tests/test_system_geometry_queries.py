"""Unit tests for PartsManagerEngine per-system minimum radius and roadbed width queries."""

from __future__ import annotations

import pytest

from modules.parts_manager.engine import PartsManagerEngine


def test_system_min_curve_radius_and_roadbed_width_queries() -> None:
    """Each registered track system reports authentic 2-lane minimum radius and roadbed width."""
    engine = PartsManagerEngine()
    engine.reload_catalog()

    assert engine.get_system_min_curve_radius("afx_ho_164") == pytest.approx(133.35, abs=1.0)
    assert engine.get_system_roadbed_width("afx_ho_164") == pytest.approx(76.2, abs=0.5)

    assert engine.get_system_min_curve_radius("carrera_go") == pytest.approx(171.0, abs=1.0)
    assert engine.get_system_roadbed_width("carrera_go") == pytest.approx(114.0, abs=0.5)

    assert engine.get_system_min_curve_radius("scalextric_sport_132") == pytest.approx(
        136.0, abs=1.0
    )
    assert engine.get_system_roadbed_width("scalextric_sport_132") == pytest.approx(156.0, abs=0.5)

    assert engine.get_system_min_curve_radius("carrera_standard_124_132") == pytest.approx(
        299.5, abs=1.0
    )
    assert engine.get_system_roadbed_width("carrera_standard_124_132") == pytest.approx(
        198.0, abs=0.5
    )

    assert engine.get_system_min_curve_radius("nonexistent_system") is None
    assert engine.get_system_roadbed_width("nonexistent_system") is None


def test_parts_engine_metadata_and_slot_helpers() -> None:
    """Exercise legacy scale/system normalization, slot length fallbacks, and set/brand lookup."""
    from modules.parts_manager.engine import (
        _compute_slot_lengths,
        _item_scales,
        _item_systems,
    )

    # _compute_slot_lengths guards: non-list slots, non-dict entry, non-dict geometry, bad geom
    part_no_slots: dict[str, object] = {"slots": "invalid"}
    _compute_slot_lengths(part_no_slots)
    part_mixed: dict[str, object] = {
        "slots": [
            "not-a-dict",
            {"geometry": "not-a-dict"},
            {"geometry": {"type": "unknown_curve_type"}},
        ]
    }
    _compute_slot_lengths(part_mixed)
    slots_list = part_mixed["slots"]
    assert isinstance(slots_list, list)
    assert isinstance(slots_list[2], dict)
    assert slots_list[2]["arc_length_mm"] == 0.0

    # _item_scales and _item_systems legacy fallbacks
    assert _item_scales({"scale": "1:43"}) == ["1:43"]
    assert _item_scales({}) == ["1:32"]
    assert _item_systems({"system_type": "Digital"}) == ["digital"]
    assert _item_systems({}) == ["analogue", "digital"]

    # Brand and set lookup by fallback / missing IDs
    engine = PartsManagerEngine()
    engine.reload_catalog()
    assert engine.get_brand("Tomy AFX") is not None
    assert engine.get_brand("nonexistent_brand") is None
    assert engine.get_set("NONEXISTENT_SET_999") is None
    sets = engine.get_sets()
    if sets:
        set_num = str(sets[0].get("set_number", ""))
        if set_num:
            assert engine.get_set(set_num) is not None
