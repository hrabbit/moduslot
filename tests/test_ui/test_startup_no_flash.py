"""Regression test ensuring zero unparented top-level windows flash during boot (Task 131)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.esp32_relay.module import Esp32RelayModule
from modules.iosimulator.module import IoSimulatorModule
from modules.scalextric_arc_pro.module import ArcProModule
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.main_window import MainWindow


def test_startup_produces_zero_flashing_unparented_windows(
    qapp: QApplication,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Initializing headless status-bar modules + MainWindow shows zero windows before show()."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])

    # Snapshot any pre-existing visible top-level widgets from other tests (usually empty)
    pre_existing = {w for w in QApplication.topLevelWidgets() if w.isVisible()}

    arc_mod = ArcProModule(
        ModuleMetadata(
            id="scalextric_arc_pro",
            name="Scalextric ARC PRO",
            version="1.0.0",
            api_version="1.0.0",
            has_view=False,
        ),
    )
    esp_mod = Esp32RelayModule(
        ModuleMetadata(
            id="esp32_relay",
            name="ESP32 Relay",
            version="1.0.0",
            api_version="1.0.0",
            has_view=False,
        ),
        mqtt_service=mqtt,
    )
    sim_mod = IoSimulatorModule(
        ModuleMetadata(
            id="iosimulator",
            name="IO Simulator",
            version="1.0.0",
            api_version="1.0.0",
            has_view=False,
        ),
        mqtt_service=mqtt,
    )

    try:
        arc_mod.initialize(bus, db_mgr)
        esp_mod.initialize(bus, db_mgr)
        sim_mod.initialize(bus, db_mgr)
        qapp.processEvents()

        # Before MainWindow is even created or shown, ZERO new top-level windows may be visible!
        visible_after_init = [
            w for w in QApplication.topLevelWidgets() if w.isVisible() and w not in pre_existing
        ]
        assert visible_after_init == []

        # Mount all 3 modules into MainWindow and register them
        monkeypatch.setattr(
            mod_mgr,
            "get_all_modules",
            lambda: {
                "scalextric_arc_pro": arc_mod,
                "esp32_relay": esp_mod,
                "iosimulator": sim_mod,
            },
        )
        monkeypatch.setattr(
            mod_mgr,
            "get_enabled_module_ids",
            lambda: [
                "scalextric_arc_pro",
                "esp32_relay",
                "iosimulator",
            ],
        )

        window = MainWindow(
            event_bus=bus,
            mqtt_service=mqtt,
            module_manager=mod_mgr,
            config_manager=cfg,
        )
        qtbot.addWidget(window)
        window.register_loaded_modules()
        qapp.processEvents()

        # Before window.show(), ZERO new top-level windows may be visible!
        visible_before_show = [
            w for w in QApplication.topLevelWidgets() if w.isVisible() and w not in pre_existing
        ]
        assert visible_before_show == []

        # After window.show(), ONLY MainWindow itself is a visible top-level window!
        window.show()
        qapp.processEvents()
        visible_after_show = [
            w for w in QApplication.topLevelWidgets() if w.isVisible() and w not in pre_existing
        ]
        assert visible_after_show == [window]
    finally:
        arc_mod.teardown()
        esp_mod.teardown()
        sim_mod.teardown()
        db_mgr.close_all()
        paths.set_runtime_root(None)
