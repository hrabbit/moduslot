"""UI integration tests for MainWindow cross-module navigation via EventBus."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pytestqt.qtbot import QtBot

from slotforge.core.config import ConfigManager
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def test_inspect_part_requested_switches_to_parts_manager_and_selects_sku(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """inspect_part_requested activates parts_manager and invokes view.select_part_by_sku()."""
    assert isolated_runtime_root.name == ".slotforge"

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    config = ConfigManager(config_path=isolated_runtime_root / "config.json")
    module_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)

    # Mock a parts_manager module with a view exposing select_part_by_sku
    mock_view = MagicMock()
    mock_view.select_part_by_sku.return_value = True
    mock_parts_module = MagicMock()
    mock_parts_module.view = mock_view

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt,
        module_manager=module_mgr,
        config_manager=config,
    )
    qtbot.addWidget(window)

    set_active_calls: list[str] = []
    monkeypatch.setattr(
        window,
        "set_active_module",
        lambda mod_id: set_active_calls.append(mod_id) or True,
    )
    monkeypatch.setattr(
        module_mgr,
        "get_all_modules",
        lambda: {"parts_manager": mock_parts_module},
    )

    bus.inspect_part_requested.emit("C8205", "scalextric_sport_132")

    assert set_active_calls == ["parts_manager"]
    mock_view.select_part_by_sku.assert_called_once_with("C8205", "scalextric_sport_132")
    db_mgr.close_all()
