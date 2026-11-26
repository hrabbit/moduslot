"""UI and integration tests for RaceManagerView, dock widget, and RaceManagerModule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.race_manager.engine import RaceManagerEngine
from modules.race_manager.module import RaceManagerModule
from modules.race_manager.view import RaceManagerView, format_delta, format_lap_time
from slotforge.modules.base import BaseEngine, ModuleMetadata, ModuleState
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


class _StepClock:
    def __init__(self, initial: float = 10.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _load_manifest_metadata() -> ModuleMetadata:
    manifest = Path("modules/race_manager/module.json")
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    return ModuleMetadata(**raw)


def test_formatting_helpers() -> None:
    assert format_lap_time(None) == "--.--- s"
    assert format_lap_time(8421) == "8.421 s"
    assert format_delta(1, 0, 0) == "LEADER"
    assert format_delta(2, 1, None) == "+1 LAP"
    assert format_delta(2, 3, None) == "+3 LAPS"
    assert format_delta(2, 0, 312) == "+0.312 s"
    assert format_delta(2, 0, None) == "--"


def test_module_manifest_initialization_and_migrations(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    del isolated_runtime_root
    metadata = _load_manifest_metadata()
    assert metadata.id == "race_manager"
    assert metadata.icon == "race_manager"
    assert metadata.entry_point == "modules.race_manager.module:RaceManagerModule"

    event_bus = EventBus()
    db_manager = DatabaseManager()
    module = RaceManagerModule(metadata)
    try:
        module.initialize(event_bus=event_bus, db_manager=db_manager)
        assert module.state == ModuleState.LOADED
        assert isinstance(module.engine, RaceManagerEngine)
        assert isinstance(module.view, RaceManagerView)
        qtbot.addWidget(module.view)

        # Migrations were applied during initialize
        conn = db_manager.get_connection("race_manager")
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }
        assert "race_manager_laps" in tables

        with pytest.raises(TypeError, match="Expected RaceManagerEngine"):
            module.create_view(BaseEngine())
    finally:
        module.teardown()
        db_manager.close_all()


def test_view_ribbon_actions_dock_and_non_destructive_switching(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    del isolated_runtime_root
    clock = _StepClock(100.0)
    engine = RaceManagerEngine(clock=clock)
    view = RaceManagerView(engine=engine)
    qtbot.addWidget(view)

    # Ribbon actions & dock widget
    actions = view.get_ribbon_actions()
    assert len(actions) == 7
    dock = view.get_dock_widget()
    assert dock is view.properties_panel
    assert len(view.lane_cards) == 2

    # Update dock settings: 3 lanes, 10 target laps, custom driver names
    view.properties_panel.heat_name_edit.setText("Grand Prix")
    view.properties_panel.target_laps_spin.setValue(10)
    view.properties_panel.debounce_spin.setValue(400)
    view.properties_panel.lane_count_spin.setValue(3)
    view.properties_panel.lane_name_edits[1].setText("Max")
    view.properties_panel.lane_name_edits[2].setText("Lewis")
    view.properties_panel.lane_name_edits[3].setText("Charles")
    view.properties_panel.apply_button.click()

    assert len(view.lane_cards) == 3
    assert "Grand Prix" in view.heat_title_label.text()
    assert "Max" in view.lane_cards[1].driver_badge.text()

    # Focus driver roster action
    view.assign_drivers_action.trigger()

    # Start heat via ribbon -> Green flag
    view.start_action.trigger()
    assert "GREEN FLAG" in view.flag_banner_label.text()
    assert "GREEN FLAG" in view.lane_cards[1].flag_label.text()

    # Record laps and verify card updates
    clock.advance(6.250)
    assert engine.manual_trigger_lap(1) is True
    assert view.lane_cards[1].lap_counter_label.text() == "LAP 1 / 10"
    assert view.lane_cards[1].last_lap_label.text() == "LAST: 6.250 s"
    assert view.lane_cards[1].best_lap_badge.text() == "BEST: 6.250 s"
    assert "6.250 s" in view.overall_best_label.text()

    clock.advance(0.500)
    assert engine.manual_trigger_lap(2) is True
    assert view.lane_cards[2].delta_label.text() == "+0.500 s"

    # Sensor telemetry indicator updates on dock
    assert view.properties_panel.sensor_labels[1].text() != "No signal"

    # Non-destructive tab switch: deactivate view, record lap in background, reactivate
    view.on_deactivated()
    assert view.is_active is False
    clock.advance(6.000)
    assert engine.manual_trigger_lap(1) is True
    view.on_activated()
    assert view.is_active is True
    assert view.lane_cards[1].lap_counter_label.text() == "LAP 2 / 10"

    # Pause -> Yellow flag, Start again -> resumes Green flag
    view.pause_action.trigger()
    assert "YELLOW FLAG" in view.flag_banner_label.text()
    view.start_action.trigger()
    assert "GREEN FLAG" in view.flag_banner_label.text()

    # Export CSV results
    csv_path = view.export_default_csv()
    assert csv_path is not None
    assert csv_path.is_file()
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4  # header + 3 recorded laps

    # Stop -> Checkered flag, Reset -> Ready
    view.stop_action.trigger()
    assert "CHECKERED" in view.flag_banner_label.text()
    view.reset_action.trigger()
    assert view.flag_banner_label.text() == "READY"
    assert view.lane_cards[1].lap_counter_label.text() == "LAP 0 / 10"
