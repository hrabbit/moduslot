"""Dependency resolution and runtime wiring tests for track_designer -> parts_manager."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from slotforge.core.i18n import I18nManager
from slotforge.core.resolver import DependencyResolver
from slotforge.modules.loader import WORKSPACE_MODULES_DIR, ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus


def test_track_designer_manifest_declares_parts_manager_dependency() -> None:
    """modules/track_designer/module.json formally requires parts_manager>=1.0.0."""
    manifest_path = WORKSPACE_MODULES_DIR / "track_designer" / "module.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    deps = raw.get("dependencies", [])
    assert isinstance(deps, list)
    assert any(d.startswith("parts_manager") for d in deps)


def test_resolver_orders_parts_manager_before_track_designer() -> None:
    """DependencyResolver places parts_manager strictly before track_designer."""
    td_manifest = json.loads(
        (WORKSPACE_MODULES_DIR / "track_designer" / "module.json").read_text(encoding="utf-8")
    )
    pm_manifest = json.loads(
        (WORKSPACE_MODULES_DIR / "parts_manager" / "module.json").read_text(encoding="utf-8")
    )
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies([td_manifest, pm_manifest])
    assert failed == []
    assert order.index("parts_manager") < order.index("track_designer")


def test_module_loader_loads_parts_manager_and_wires_track_designer_engine(
    qapp: QApplication,
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Loading track_designer via ModuleManager loads parts_manager first and wires its engine."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".slotforge"

    bus = EventBus()
    db_mgr = DatabaseManager()
    i18n = I18nManager()
    manager = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        i18n=i18n,
        search_dirs=[WORKSPACE_MODULES_DIR],
    )
    manager.discover_modules()

    load_order = manager.resolve_load_order(["track_designer"])
    assert load_order == ["parts_manager", "track_designer"]

    assert manager.load_module("track_designer") is True

    parts_module = manager.get_module("parts_manager")
    td_module = manager.get_module("track_designer")
    assert parts_module is not None
    assert isinstance(td_module, TrackDesignerModule)

    parts_engine = parts_module.get_engine()
    td_engine = td_module.get_engine()
    assert parts_engine is not None
    assert isinstance(td_engine, TrackDesignerEngine)
    assert td_module.parts_engine is parts_engine
    assert td_engine.parts_engine is parts_engine

    qtbot.waitUntil(lambda: parts_engine.is_running and td_engine.is_running, timeout=3000)

    # Catalog query flows through the wired parts_manager engine
    parts = td_engine.get_available_parts()
    assert isinstance(parts, list)
    assert len(parts) > 0

    manager.teardown_all()
    db_mgr.close_all()
