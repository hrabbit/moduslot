"""UI tests for modules.dashboard.view.DashboardView using pytest-qt."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from slotforge.core.config import ConfigManager
from slotforge.core.i18n import I18nManager
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService

_EN_I18N_PATH = Path(__file__).resolve().parents[3] / "modules" / "dashboard" / "i18n" / "en.json"


def test_dashboard_view_header_ribbon_and_system_status(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView renders built-in SystemStatusWidget, ribbon actions, and hidden dock."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    i18n = I18nManager()
    i18n.register_module_dictionary("dashboard", "en", _EN_I18N_PATH)

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)
    engine.refresh_summary()

    view = DashboardView(
        engine=engine,
        event_bus=bus,
        i18n=i18n,
        module_manager=mod_mgr,
        mqtt_service=mqtt_svc,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(view)

    assert view.header_title.text() == "Dashboard"
    assert view.system_status_widget.mqtt_status_label.text() == "Stopped (Offline)"
    assert len(view.get_ribbon_actions()) == 3
    assert view.get_dock_widget() is not None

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
    view.cleanup()
    engine.teardown()


def test_dashboard_view_updates_summary_and_dock_metrics(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView propagates engine summary updates to SystemStatusWidget and dock."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    i18n = I18nManager()
    i18n.register_module_dictionary("dashboard", "en", _EN_I18N_PATH)

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)

    view = DashboardView(
        engine=engine,
        event_bus=bus,
        i18n=i18n,
        module_manager=mod_mgr,
        mqtt_service=mqtt_svc,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(view)

    view.update_summary({"hardware_status": {"mqtt_status": "connecting"}})
    assert view.system_status_widget.mqtt_status_label.text() == "Connecting (Port 1883)"

    view.update_summary({"hardware_status": {"mqtt_status": "error"}})
    assert view.system_status_widget.mqtt_status_label.text() == "Error (Offline)"

    view.update_summary(
        {
            "tracks_count": 3,
            "race_stats": {"total_laps": 120},
            "hardware_status": {
                "mqtt_status": "connected",
                "broker_endpoint": "192.168.1.10:1883",
                "active_threads": 5,
            },
        }
    )

    assert view.system_status_widget.mqtt_status_label.text() == "Running (Port 1883)"
    assert view.dock_broker_value.text() == "192.168.1.10:1883 (connected)"
    assert view.dock_threads_value.text() == "5"
    assert view.dock_tracks_value.text() == "3"
    assert view.dock_laps_value.text() == "120"

    view.cleanup()
    engine.teardown()
