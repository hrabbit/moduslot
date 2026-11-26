"""Lifecycle and downstream integration tests for PartsManagerModule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDockWidget
from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.module import PartsManagerModule
from modules.parts_manager.view import PartsManagerView
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import (
    TrackBrand,
    get_parts_manager_catalog,
    get_piece_catalog,
)
from slotforge.modules.base import BaseEngine, ModuleMetadata, ModuleState
from slotforge.modules.loader import ModuleManager, get_module_manager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def _load_manifest_metadata() -> ModuleMetadata:
    root = Path(__file__).resolve().parents[3]
    manifest_path = root / "modules" / "parts_manager" / "module.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    return ModuleMetadata(**raw)


def test_parts_manager_module_lifecycle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """PartsManagerModule initializes engine, view, dock, i18n, and tears down cleanly."""
    assert isolated_runtime_root.name == ".slotforge"
    metadata = _load_manifest_metadata()
    module = PartsManagerModule(metadata)
    assert module.state == ModuleState.UNLOADED
    assert module.get_dock_panel() == ("", None)

    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        module.initialize(event_bus=bus, db_manager=db_mgr)
        assert module.state == ModuleState.LOADED
        assert isinstance(module.engine, PartsManagerEngine)
        assert module.get_engine() is module.engine
        assert isinstance(module.view, PartsManagerView)
        assert isinstance(module.dock, PartsSpecificationsDock)
        assert not isinstance(module.dock, QDockWidget)
        assert module.view.get_dock_widget() is module.dock
        assert module.get_dock_panel() == ("Technical Specifications", module.dock)
        qtbot.addWidget(module.view)

        # Catalog is populated on initialize and signal wiring drives view + dock
        assert module.view.catalog_tree.topLevelItemCount() >= 2
        module.engine.select_part("20577")
        assert module.dock.current_part is not None
        assert module.dock.current_part["part_number"] == "20577"

        # Invalid engine type raises TypeError in create_view
        with pytest.raises(TypeError, match="Expected PartsManagerEngine"):
            module.create_view(BaseEngine())

        module.teardown()
        assert module.state == ModuleState.UNLOADED
        assert module.engine is None
        assert module.view is None
        assert module.dock is None
    finally:
        db_mgr.close_all()


def test_track_designer_queries_parts_manager_via_module_manager(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Downstream track_designer resolves catalog definitions dynamically from parts_manager."""
    assert isolated_runtime_root.name == ".slotforge"

    # Without parts_manager loaded, fallback returns built-in definitions
    assert get_parts_manager_catalog() == []
    td_engine = TrackDesignerEngine(brand=TrackBrand.CARRERA)
    fallback_parts = td_engine.get_available_parts()
    assert len(fallback_parts) == 7

    # Load parts_manager via the global ModuleManager singleton
    manager: ModuleManager = get_module_manager()
    manager.discover_modules()
    assert manager.load_module("parts_manager") is True
    engine = manager.get_engine("parts_manager")
    assert engine is not None
    qtbot.waitUntil(lambda: engine.is_running, timeout=2000)
    view = manager.get_view("parts_manager")
    if view is not None:
        qtbot.addWidget(view)

    try:
        carrera_parts = get_parts_manager_catalog({"brand": "carrera"})
        assert len(carrera_parts) > 10
        assert any(p["part_number"] == "20577" for p in carrera_parts)

        td_parts = td_engine.get_available_parts()
        assert len(td_parts) == len(carrera_parts)

        piece_catalog = get_piece_catalog(TrackBrand.CARRERA)
        assert piece_catalog
    finally:
        manager.teardown_all()
