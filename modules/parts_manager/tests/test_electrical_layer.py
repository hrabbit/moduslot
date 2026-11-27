"""Unit tests for Layer 4 ElectricalLayer serialization, validation, and UI rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.models import ElectricalLayer, TrackPart
from modules.parts_manager.validator import validate_electrical_layer, validate_track_part
from modules.parts_manager.view import PartsManagerView


def test_electrical_layer_round_trip_serialization() -> None:
    """ElectricalLayer serializes and deserializes powerbase fields accurately."""
    raw: dict[str, Any] = {
        "is_power_feed": True,
        "feed_type": "digital_pwm",
        "supply_voltage_v": 14.8,
        "max_current_a": 3.5,
        "internal_resistance_ohms": 0.05,
        "telemetry_support": ["control_unit", "track_sensors", "app_connect", "control_unit"],
    }
    layer = ElectricalLayer.from_dict(raw)
    assert layer.is_power_feed is True
    assert layer.feed_type == "digital_pwm"
    assert layer.supply_voltage_v == pytest.approx(14.8)
    assert layer.max_current_a == pytest.approx(3.5)
    assert layer.internal_resistance_ohms == pytest.approx(0.05)
    assert layer.telemetry_support == ["control_unit", "track_sensors", "app_connect"]

    dumped = layer.to_dict()
    assert dumped == {
        "is_power_feed": True,
        "feed_type": "digital_pwm",
        "supply_voltage_v": 14.8,
        "max_current_a": 3.5,
        "internal_resistance_ohms": 0.05,
        "telemetry_support": ["control_unit", "track_sensors", "app_connect"],
    }

    # TrackPart embeds and round-trips ElectricalLayer
    part_dict: dict[str, Any] = {
        "part_number": "30352",
        "name": "Control Unit",
        "brand": "Carrera",
        "system_id": "carrera_standard_124_132",
        "scales": ["1:24", "1:32"],
        "system_types": ["digital"],
        "electrical": raw,
    }
    part = TrackPart.from_dict(part_dict)
    assert part.electrical is not None
    assert part.electrical.is_power_feed is True
    assert part.to_dict()["electrical"]["feed_type"] == "digital_pwm"


def test_electrical_layer_validation_rules() -> None:
    """validate_electrical_layer passes valid feeds and rejects invalid types/ranges."""
    assert validate_electrical_layer({}) == []
    assert (
        validate_electrical_layer(
            {
                "electrical": {
                    "is_power_feed": True,
                    "feed_type": "analogue_dc",
                    "supply_voltage_v": 15.0,
                    "max_current_a": 3.0,
                    "internal_resistance_ohms": 0.0,
                    "telemetry_support": ["lap_counter"],
                }
            }
        )
        == []
    )

    assert validate_electrical_layer({"electrical": "invalid"})

    errs = validate_electrical_layer(
        {
            "electrical": {
                "is_power_feed": "yes",
                "feed_type": "ac_mains",
                "supply_voltage_v": -12.0,
                "max_current_a": 0.0,
                "internal_resistance_ohms": -0.5,
                "telemetry_support": ["", 123],
            }
        }
    )
    assert any("is_power_feed" in e for e in errs)
    assert any("feed_type" in e for e in errs)
    assert any("supply_voltage_v" in e for e in errs)
    assert any("max_current_a" in e for e in errs)
    assert any("internal_resistance_ohms" in e for e in errs)
    assert any("telemetry_support" in e for e in errs)

    missing_feed_type = validate_electrical_layer({"electrical": {"is_power_feed": True}})
    assert any("feed_type is required" in e for e in missing_feed_type)


def test_bundled_carrera_30352_electrical_block_and_view_table(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Bundled Carrera 30352 includes valid Layer 4 electrical block and renders Power Feed row."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    part_30352 = engine.get_part("30352")
    assert part_30352 is not None
    assert validate_track_part(part_30352) == []
    elec = part_30352.get("electrical")
    assert isinstance(elec, dict)
    assert elec["is_power_feed"] is True
    assert elec["feed_type"] == "digital_pwm"
    assert elec["supply_voltage_v"] == pytest.approx(14.8)
    assert elec["max_current_a"] == pytest.approx(3.5)
    assert "control_unit" in elec["telemetry_support"]

    view = PartsManagerView(engine=engine)
    qtbot.addWidget(view)
    view.display_part(part_30352)

    assert view.layer4_passive_badge.isHidden()
    assert not view.layer4_table.isHidden()
    row_types = [view.layer4_table.item(r, 0).text() for r in range(view.layer4_table.rowCount())]
    assert "Power Feed" in row_types
    assert "Sensor" in row_types
