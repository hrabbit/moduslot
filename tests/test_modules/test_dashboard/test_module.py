"""Lifecycle and integration tests for modules.dashboard.module.DashboardModule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.module import DashboardModule
from modules.dashboard.view import DashboardView
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, ModuleMetadata, ModuleState
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus

_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "modules" / "dashboard" / "module.json"


def _load_manifest_metadata() -> ModuleMetadata:
    raw = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
    return ModuleMetadata(
        id=raw["id"],
        name=raw["name"],
        version=raw["version"],
        description=raw["description"],
        author=raw["author"],
        icon=raw["icon"],
        entry_point=raw["entry_point"],
        dependencies=raw["dependencies"],
    )


def test_dashboard_module_manifest_and_full_lifecycle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """DashboardModule validates manifest, registers i18n, wires engine/view, and tears down."""
    del isolated_runtime_root
    metadata = _load_manifest_metadata()
    assert metadata.id == "dashboard"
    assert metadata.icon == "dashboard"
    assert metadata.entry_point == "modules.dashboard.module:DashboardModule"
    assert metadata.dependencies == []

    bus = EventBus()
    db_mgr = DatabaseManager()
    module = DashboardModule(metadata)

    module.initialize(event_bus=bus, db_manager=db_mgr)
    assert module.state == ModuleState.LOADED
    assert isinstance(module.engine, DashboardEngine)
    assert isinstance(module.view, DashboardView)
    qtbot.addWidget(module.view)

    # English i18n dictionary was registered during initialize()
    assert get_i18n().t("dashboard.card.system_status") == "System Status"
    assert get_i18n().t("dashboard.status.broker_active") == "Broker Active"

    # Non-DashboardEngine rejected by create_view
    with pytest.raises(TypeError, match="Expected DashboardEngine"):
        module.create_view(BaseEngine())

    module.teardown()
    assert module.state == ModuleState.UNLOADED
    assert module.engine is None
    assert module.view is None
