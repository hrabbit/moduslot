"""Tests for cross-module part inspection navigation into Parts Manager."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.module import PartsManagerModule
from modules.parts_manager.view import PartsManagerView
from slotforge.core.config import ConfigManager
from slotforge.modules.base import ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def _load_parts_manifest() -> ModuleMetadata:
    manifest_path = Path(__file__).resolve().parents[1] / "module.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    return ModuleMetadata(**raw)


def _make_parts_view(qtbot: QtBot, tmp_path: Path) -> PartsManagerView:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    view = PartsManagerView(engine=engine)
    engine.catalog_reindexed.connect(view.on_catalog_reindexed)
    engine.part_selected.connect(view.display_part)
    engine.reload_catalog()
    qtbot.addWidget(view)
    view.show()
    return view


def test_select_part_by_sku_locates_expands_and_loads_blueprint(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """select_part_by_sku selects C8205 in the tree and loads its 2D CAD blueprint & dock."""
    view = _make_parts_view(qtbot, tmp_path)

    # Collapse tree first to prove ancestor expansion works
    view.catalog_tree.collapseAll()

    found = view.select_part_by_sku("C8205", "scalextric_sport_132")
    assert found is True

    current = view.catalog_tree.currentItem()
    assert current is not None
    assert "C8205" in current.text(0)
    assert current.data(0, Qt.ItemDataRole.UserRole) == "C8205"

    # All parent nodes up to root are expanded
    parent = current.parent()
    assert parent is not None
    while parent is not None:
        assert parent.isExpanded() is True
        parent = parent.parent()

    # 2D CAD blueprint canvas and specifications dock loaded C8205
    assert view.canvas_2d.part is not None
    assert view.canvas_2d.part["part_number"] == "C8205"
    assert view.dock.current_part is not None
    assert view.dock.current_part["part_number"] == "C8205"
    assert view.layer1_table.rowCount() >= 1


def test_select_part_by_sku_clears_active_filters_when_hidden(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """select_part_by_sku clears active search/facet filters if the target part was filtered out."""
    view = _make_parts_view(qtbot, tmp_path)

    view.search_input.setText("20509")
    assert view.select_part_by_sku("C8205", "scalextric_sport_132") is True
    assert view.search_input.text() == ""
    assert view.canvas_2d.part is not None
    assert view.canvas_2d.part["part_number"] == "C8205"


def test_select_part_by_sku_nonexistent_returns_false_gracefully(
    qtbot: QtBot,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Non-existent or empty part SKUs return False and log a warning without crashing."""
    view = _make_parts_view(qtbot, tmp_path)

    with caplog.at_level(logging.WARNING, logger="slotforge.modules.parts_manager.view"):
        assert view.select_part_by_sku("NONEXISTENT_PART") is False
        assert view.select_part_by_sku("   ") is False

    assert any("NONEXISTENT_PART" in rec.message for rec in caplog.records)


def test_end_to_end_inspect_part_signal_switches_module_and_selects_part(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emitting inspect_part_requested activates parts_manager and inspects C8201."""
    assert isolated_runtime_root.name == ".slotforge"

    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt = MqttService(event_bus=bus)
    config = ConfigManager(config_path=isolated_runtime_root / "config.json")
    module_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    module_mgr.discover_modules()
    assert module_mgr.load_module("parts_manager") is True
    assert module_mgr.load_module("track_designer") is True

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt,
        module_manager=module_mgr,
        config_manager=config,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.set_active_module("track_designer")
    assert window.active_module_id == "track_designer"

    set_active_calls: list[str] = []
    original_set_active = window.set_active_module

    def _spy_set_active(module_id: str) -> bool:
        set_active_calls.append(module_id)
        return original_set_active(module_id)

    monkeypatch.setattr(window, "set_active_module", _spy_set_active)

    try:
        bus.inspect_part_requested.emit("C8201", "scalextric_sport_132")

        assert "parts_manager" in set_active_calls
        assert window.active_module_id == "parts_manager"

        pm_view = module_mgr.get_view("parts_manager")
        assert isinstance(pm_view, PartsManagerView)
        assert pm_view.canvas_2d.part is not None
        assert pm_view.canvas_2d.part.get("catalog_sku") == "C8201"
        assert pm_view.dock.current_part is not None
        assert pm_view.dock.current_part.get("catalog_sku") == "C8201"
    finally:
        module_mgr.teardown_all()
        db_mgr.close_all()


def test_parts_manager_module_inspect_uses_attached_main_window_reference(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """PartsManagerModule._on_inspect_part_requested delegates to _main_window when attached."""
    assert isolated_runtime_root.name == ".slotforge"
    metadata = _load_parts_manifest()
    module = PartsManagerModule(metadata)
    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        module.initialize(event_bus=bus, db_manager=db_mgr)
        assert isinstance(module.view, PartsManagerView)
        qtbot.addWidget(module.view)

        mock_window = MagicMock()
        module._main_window = mock_window

        bus.inspect_part_requested.emit("C8205", "scalextric_sport_132")

        mock_window.set_active_module.assert_called_once_with("parts_manager")
        assert module.view.canvas_2d.part is not None
        assert module.view.canvas_2d.part["part_number"] == "C8205"
    finally:
        module.teardown()
        db_mgr.close_all()
