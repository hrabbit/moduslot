"""Tests for Electrical Power Overlay, voltage drop simulation, and booster tap pins."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QImage, QPainter
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import PlacedPiece, TrackCircuitGraph
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.power import (
    AMBER_VOLTAGE_HEX,
    CORAL_VOLTAGE_HEX,
    EMERALD_VOLTAGE_HEX,
    POWER_OVERLAY_UNAVAILABLE_TOOLTIP,
    compute_voltage_drop,
    simulate_power_distribution,
    voltage_to_hex,
)
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import ModuleMetadata
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_power_overlay_action_state_awareness_and_toolbar_integration(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Power Overlay action is disabled without powerbase/baseline and enabled when both exist."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)

    # Empty canvas -> disabled with unavailable tooltip
    assert view.action_power_overlay.isEnabled() is False
    assert view.action_power_overlay.toolTip() == POWER_OVERLAY_UNAVAILABLE_TOOLTIP

    # Plain straight without powerbase -> still disabled
    p_str = engine.place_at_track_head("C8205")
    assert p_str is not None
    assert view.circuit_analysis_pending is True
    assert view.flush_circuit_analysis() is True
    assert view.flush_circuit_analysis() is False
    assert view.action_power_overlay.isEnabled() is False

    # Place C8435 powerbase (Scalextric Sport defines electrical_baseline) -> enabled!
    p_pb = engine.place_at_track_head("C8435")
    assert p_pb is not None
    view.flush_circuit_analysis()
    assert view.action_power_overlay.isEnabled() is True

    # Toggling on activates canvas overlay and shows dock Electrical Telemetry Card
    engine.select_piece(None)
    view.action_power_overlay.setChecked(True)
    assert view.canvas.power_overlay_enabled is True
    assert view.properties_widget.power_overlay_active is True
    assert view.properties_widget.electrical_card.isHidden() is False
    assert "15.0 V" in view.properties_widget.supply_voltage_label.text()
    assert "ARC PRO" in view.properties_widget.supply_voltage_label.text()
    assert "Max Predicted Drop:" in view.properties_widget.max_drop_label.text()
    assert "Booster Taps Required: 0" in view.properties_widget.booster_taps_label.text()

    # Removing the powerbase automatically unchecks and disables the action and hides telemetry
    engine.remove_piece(p_pb.instance_id)
    view.flush_circuit_analysis()
    assert view.action_power_overlay.isChecked() is False
    assert view.action_power_overlay.isEnabled() is False
    assert view.properties_widget.electrical_card.isHidden() is True


def test_power_overlay_disabled_when_system_lacks_electrical_baseline() -> None:
    """A placed powerbase whose TrackSystem lacks electrical_baseline leaves overlay unavailable."""
    pb_def: dict[str, Any] = {
        "part_number": "PB_NO_SYS",
        "system_id": "custom_no_elec",
        "is_powerbase": True,
        "ports": [],
        "slots": [],
    }
    sys_no_elec: dict[str, Any] = {
        "system_id": "custom_no_elec",
        "name": "Custom Unspecified System",
    }
    graph = TrackCircuitGraph()
    graph.add_piece(
        PlacedPiece(instance_id="pb1", part_number="PB_NO_SYS", system_id="custom_no_elec")
    )

    sim = simulate_power_distribution(
        graph,
        part_lookup=lambda _pn: pb_def,
        system_lookup=lambda _sid: sys_no_elec,
    )
    assert sim.available is False
    assert sim.unavailable_reason == POWER_OVERLAY_UNAVAILABLE_TOOLTIP


def test_voltage_drop_formula_and_color_bands() -> None:
    """Cumulative resistance accounts for both rail length and joint count; colors match spec."""
    # R_total = 10.0 * 0.15 + 20 * 0.02 = 1.50 + 0.40 = 1.90 ohm
    # Drop = 1.5 * 1.90 = 2.85 V -> V = 14.8 - 2.85 = 11.95 V
    r_tot, v_out, drop_v = compute_voltage_drop(
        distance_m=10.0,
        joint_count=20,
        supply_voltage_v=14.8,
        rail_resistance_ohm_per_m=0.15,
        joint_resistance_ohm=0.02,
        nominal_current_a=1.5,
    )
    assert r_tot == pytest.approx(1.90, abs=1e-9)
    assert drop_v == pytest.approx(2.85, abs=1e-9)
    assert v_out == pytest.approx(11.95, abs=1e-9)

    assert voltage_to_hex(14.8) == EMERALD_VOLTAGE_HEX
    assert voltage_to_hex(13.5) == EMERALD_VOLTAGE_HEX
    assert voltage_to_hex(13.49) == AMBER_VOLTAGE_HEX
    assert voltage_to_hex(12.8) == AMBER_VOLTAGE_HEX
    assert voltage_to_hex(12.79) == CORAL_VOLTAGE_HEX


def test_long_run_voltage_drop_places_booster_tap_and_renders_heatmap(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Long chain exceeding 2.0 V drop places booster tap recommendations and paints heatmap."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()

    # Place C8435 powerbase (15.0 V) followed by 25 x C8205 (350 mm each = 8.75 m, 25 joints)
    # R_total(25) = 8.75 * 0.15 + 25 * 0.02 = 1.3125 + 0.50 = 1.8125 ohm
    # Drop = 1.5 * 1.8125 = 2.71875 V >= 2.0 V max drop!
    pb = engine.place_at_track_head("C8435")
    assert pb is not None
    for _ in range(25):
        piece = engine.place_at_track_head("C8205")
        assert piece is not None

    sim = engine.evaluate_power_distribution()
    assert sim.available is True
    assert sim.supply_voltage_v == pytest.approx(15.0, abs=1e-6)
    expected_drop = 1.5 * (25 * 0.35 * 0.15 + 25 * 0.02)
    assert sim.max_drop_v == pytest.approx(expected_drop, abs=1e-3)
    assert sim.max_drop_distance_m == pytest.approx(25 * 0.35, abs=1e-3)
    assert len(sim.booster_taps) > 0
    assert all(tap.voltage_drop_v >= 2.0 - 1e-6 for tap in sim.booster_taps)

    # Enable power overlay and verify dock telemetry lists booster taps
    engine.select_piece(None)
    view.action_power_overlay.setChecked(True)
    assert f"Booster Taps Required: {len(sim.booster_taps)}" in (
        view.properties_widget.booster_taps_label.text()
    )

    # Render the canvas with power overlay and booster tap pins active to verify painting
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    try:
        view.canvas.render(painter)
    finally:
        painter.end()


def test_module_exposes_power_overlay_in_toolbar_and_ribbon(
    qtbot: QtBot,
) -> None:
    """TrackDesignerModule registers action_power_overlay in toolbar and ribbon groups."""
    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
    )
    mod = TrackDesignerModule(meta)
    bus = EventBus()
    db = DatabaseManager()
    mod.initialize(bus, db)
    view = mod.get_view()
    assert isinstance(view, TrackDesignerView)
    qtbot.addWidget(view)

    toolbar_actions = mod.get_toolbar_actions()
    assert view.action_power_overlay in toolbar_actions

    ribbon_groups = mod.get_ribbon_groups()
    all_ribbon_actions = [act for grp in ribbon_groups for act in grp["actions"]]
    assert view.action_power_overlay in all_ribbon_actions
    mod.teardown()
