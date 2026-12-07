"""Regression tests ensuring MainWindow exit closes all child & pop-out windows (Task 133)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from modules.iosimulator.module import IoSimulatorModule
from modules.iosimulator.simulator_window import IoSimulatorWindow
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.main_window import MainWindow


def test_main_window_close_closes_open_io_simulator_and_modeless_windows(
    qapp: QApplication,
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Closing MainWindow closes IoSimulatorWindow and arbitrary visible top-level windows."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[])

    pre_existing = {w for w in QApplication.topLevelWidgets() if w.isVisible()}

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
    sim_mod.initialize(bus, db_mgr)

    window = MainWindow(
        event_bus=bus,
        mqtt_service=mqtt,
        module_manager=mod_mgr,
        config_manager=cfg,
    )
    qtbot.addWidget(window)
    window.show()

    # Open IO Simulator pop-out window AND an arbitrary unparented tool window
    sim_win = sim_mod.open_simulator_window()
    assert isinstance(sim_win, IoSimulatorWindow)
    qtbot.addWidget(sim_win)
    assert sim_win.isVisible() is True

    extra_tool = QWidget()
    extra_tool.setWindowTitle("Detached Tool")
    qtbot.addWidget(extra_tool)
    extra_tool.show()
    assert extra_tool.isVisible() is True
    qapp.processEvents()

    try:
        window.close()
        qapp.processEvents()

        assert sim_win.isVisible() is False
        assert extra_tool.isVisible() is False
        remaining_visible = [
            w for w in QApplication.topLevelWidgets() if w.isVisible() and w not in pre_existing
        ]
        assert remaining_visible == []
    finally:
        sim_mod.teardown()
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_iosimulator_module_teardown_closes_visible_window(
    qapp: QApplication,
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """IoSimulatorModule.teardown() closes its visible IoSimulatorWindow cleanly."""
    paths.set_runtime_root(tmp_path / ".moduslot")
    paths.ensure_runtime_directories()
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)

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
        sim_mod.initialize(bus, db_mgr)
        sim_win = sim_mod.open_simulator_window()
        assert isinstance(sim_win, IoSimulatorWindow)
        qtbot.addWidget(sim_win)
        assert sim_win.isVisible() is True

        sim_mod.teardown()
        qapp.processEvents()
        assert sim_mod.simulator_window is None
        assert sim_win.isVisible() is False
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
