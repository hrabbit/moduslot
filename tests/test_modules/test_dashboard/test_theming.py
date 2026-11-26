"""Dynamic ThemeManager reactivity tests for modules.dashboard.view.DashboardView."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.view import DashboardView
from slotforge.core.config import ConfigManager
from slotforge.core.i18n import I18nManager
from slotforge.core.theme import ThemeManager
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService


def test_dashboard_view_reacts_to_light_dark_and_showcase_themes(
    qapp: QApplication,
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardView adapts canvas, cards, borders, text, and LED colors across all themes."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg_mgr = ConfigManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])
    i18n = I18nManager()
    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern", "Dark", app=qapp)

    engine = DashboardEngine(mqtt_service=mqtt_svc, db_manager=db_mgr)
    engine.initialize(db_conn=None, event_bus=bus)

    view = DashboardView(
        engine=engine,
        event_bus=bus,
        i18n=i18n,
        theme_manager=theme_mgr,
        module_manager=mod_mgr,
        mqtt_service=mqtt_svc,
        config_manager=cfg_mgr,
    )
    qtbot.addWidget(view)

    # Unmounted system info dock must stay hidden (eliminates top-left rectangular artifact)
    dock_widget = view.get_dock_widget()
    assert dock_widget is not None
    assert dock_widget.isHidden() is True

    # Dark theme tokens
    dark_qss = view.styleSheet()
    assert "#0B0F19" in dark_qss
    assert "#1F2937" in dark_qss
    assert "#F9FAFB" in dark_qss
    assert view.current_palette_tokens["bg_canvas"] == "#0B0F19"

    # Switch to Light theme -> crisp white cards on light canvas, charcoal text, blue CTA
    assert theme_mgr.apply_theme("Modern", "Light", app=qapp) is True
    light_qss = view.styleSheet()
    assert "#F3F4F6" in light_qss
    assert "#FFFFFF" in light_qss
    assert "#E5E7EB" in light_qss
    assert "#111827" in light_qss
    assert "#0284C7" in light_qss
    assert "#0B0F19" not in light_qss
    assert view.current_palette_tokens["bg_card"] == "#FFFFFF"

    # Switch to Nordic Frost showcase theme
    assert theme_mgr.apply_theme("Modern", "Nordic Frost", app=qapp) is True
    nordic_qss = view.styleSheet()
    assert "#242933" in nordic_qss
    assert "#3B4252" in nordic_qss
    assert "#4C566A" in nordic_qss
    assert "#ECEFF4" in nordic_qss
    assert "#81A1C1" in nordic_qss

    # MQTT LED uses theme accent tokens when connected / connecting / offline
    view.update_summary({"hardware_status": {"mqtt_status": "connected"}})
    assert "#A3BE8C" in view.system_status_widget.mqtt_led_label.styleSheet()
    view.update_summary({"hardware_status": {"mqtt_status": "connecting"}})
    assert "#EBCB8B" in view.system_status_widget.mqtt_led_label.styleSheet()

    # Switch to Cyberpunk Neon showcase theme
    assert theme_mgr.apply_theme("Modern", "Cyberpunk Neon", app=qapp) is True
    cyber_qss = view.styleSheet()
    assert "#0A0A12" in cyber_qss
    assert "#1E1B38" in cyber_qss
    assert "#FF007F" in cyber_qss
    assert "#FFE600" in view.system_status_widget.mqtt_led_label.styleSheet()

    view.cleanup()
    engine.teardown()
