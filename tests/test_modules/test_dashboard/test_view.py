"""UI tests for modules.dashboard.view.DashboardView using pytest-qt."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from slotforge.core.i18n import I18nManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService

_EN_I18N_PATH = Path(__file__).resolve().parents[3] / "modules" / "dashboard" / "i18n" / "en.json"


def test_dashboard_view_cards_quick_launch_and_i18n(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView renders dark cards, uses i18n translations, and emits quick-launch signals."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    i18n = I18nManager()
    i18n.register_module_dictionary("dashboard", "en", _EN_I18N_PATH)

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)
    engine.refresh_summary()

    view = DashboardView(engine=engine, event_bus=bus, i18n=i18n)
    qtbot.addWidget(view)

    assert view.header_title.text() == "Dashboard"
    assert view.new_track_button.text() == "New Track Layout"
    assert view.start_race_button.text() == "Start Race Heat"
    assert view.mqtt_status_chip.text() == "Broker Offline"
    assert len(view.get_ribbon_actions()) == 3
    assert view.get_dock_widget() is not None

    # Quick launch buttons emit EventBus.active_module_changed
    module_switches: list[str] = []
    bus.active_module_changed.connect(module_switches.append)

    qtbot.mouseClick(view.new_track_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(view.start_race_button, Qt.MouseButton.LeftButton)
    assert module_switches == ["track_designer", "race_manager"]

    # Ribbon actions emit toasts / refresh summary
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    view.refresh_action.trigger()
    view.docs_action.trigger()
    view.diagnostics_action.trigger()
    assert len(toasts) == 2
    assert toasts[0][0] == "Documentation"
    assert toasts[1][0] == "System Diagnostics"

    view.on_activated()
    assert view.is_active is True
    engine.teardown()


def test_dashboard_view_updates_all_states_and_recent_track_click(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView renders MQTT states, recent tracks click, and leaderboard entries."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    i18n = I18nManager()
    i18n.register_module_dictionary("dashboard", "en", _EN_I18N_PATH)

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)

    view = DashboardView(engine=engine, event_bus=bus, i18n=i18n)
    qtbot.addWidget(view)

    # Test connecting & error MQTT states
    view.update_summary({"hardware_status": {"mqtt_status": "connecting"}})
    assert view.mqtt_status_chip.text() == "Broker Connecting"

    view.update_summary({"hardware_status": {"mqtt_status": "error"}})
    assert view.mqtt_status_chip.text() == "Broker Error"

    # Clicking empty placeholder item does not trigger module switch
    module_switches: list[str] = []
    opened_paths: list[str] = []
    bus.active_module_changed.connect(module_switches.append)
    view.track_open_requested.connect(opened_paths.append)

    placeholder_item = view.recent_tracks_list.item(0)
    assert placeholder_item is not None
    view._on_recent_track_clicked(placeholder_item)
    assert module_switches == []
    assert opened_paths == []

    # Full populated summary
    view.update_summary(
        {
            "tracks_count": 1,
            "recent_tracks": [
                {
                    "filename": "monza.json",
                    "path": "/tmp/monza.json",
                    "modified_date": "2026-11-25 18:00",
                    "piece_count": 18,
                }
            ],
            "race_stats": {
                "total_heats": 4,
                "total_laps": 120,
                "fastest_lap": {
                    "driver": "Ayrton",
                    "lap_time_ms": 3895,
                    "date": "2026-11-25 17:30",
                },
                "leaderboard": [
                    {"driver": "Ayrton", "best_lap_ms": 3895, "lap_count": 60},
                    {"driver": "Alain", "best_lap_ms": 4010, "lap_count": 60},
                ],
            },
            "hardware_status": {
                "mqtt_status": "connected",
                "broker_endpoint": "192.168.1.10:1883",
                "active_threads": 5,
            },
        }
    )

    assert view.mqtt_status_chip.text() == "Broker Active"
    assert view.hardware_status_label.text() == "Hardware Connected"
    assert view.broker_endpoint_label.text() == "192.168.1.10:1883"
    assert "Ayrton" in view.fastest_lap_badge.text()
    assert "3.895 s" in view.fastest_lap_badge.text()
    assert view.leaderboard_list.count() == 2
    assert view.dock_tracks_value.text() == "1"
    assert view.dock_laps_value.text() == "120"

    track_item = view.recent_tracks_list.item(0)
    assert track_item is not None
    assert "monza.json" in track_item.text()
    assert "18 pieces" in track_item.text()
    view._on_recent_track_clicked(track_item)
    assert opened_paths == ["/tmp/monza.json"]
    assert module_switches == ["track_designer"]

    engine.teardown()
