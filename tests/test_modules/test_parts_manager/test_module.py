"""Lifecycle and downstream integration tests for PartsManagerModule."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QButtonGroup, QDockWidget, QPushButton, QToolButton
from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.module import PartsManagerModule
from modules.parts_manager.view import (
    VIEW_MODE_2D,
    VIEW_MODE_3D,
    VIEW_MODE_SPLIT,
    PartsManagerView,
)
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
from slotforge.ui.button_bar import SFButtonBar, SFSegmentedButtonGroup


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


def test_parts_manager_toolbar_segmented_view_mode_group(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Toolbar exposes a unified exclusive QButtonGroup that drives viewport mode switching."""
    assert isolated_runtime_root.name == ".slotforge"
    metadata = _load_manifest_metadata()
    module = PartsManagerModule(metadata)
    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        module.initialize(event_bus=bus, db_manager=db_mgr)
        assert isinstance(module.view, PartsManagerView)
        qtbot.addWidget(module.view)
        module.view.show()

        # No in-canvas view mode buttons remain in the view
        assert module.view.schematics_section.findChildren(QPushButton) == []
        assert module.view.schematics_section.findChildren(QToolButton) == []

        items = module.get_toolbar_actions()
        assert len(items) == 5
        segmented = items[0]
        assert isinstance(segmented, SFSegmentedButtonGroup)
        assert module.view_mode_group is segmented
        assert isinstance(items[1], QAction) and items[1].isSeparator()

        # Mount in SFButtonBar and verify button group exclusivity & segment positions
        bar = SFButtonBar()
        qtbot.addWidget(bar)
        bar.set_actions(items)
        bar.show()

        btn_group = segmented.button_group
        assert isinstance(btn_group, QButtonGroup)
        assert btn_group.exclusive() is True

        btn_2d = segmented.button(VIEW_MODE_2D)
        btn_3d = segmented.button(VIEW_MODE_3D)
        btn_split = segmented.button(VIEW_MODE_SPLIT)
        assert btn_2d is not None and btn_3d is not None and btn_split is not None

        assert btn_2d.text() == "2D Schematic"
        assert btn_2d.toolTip() == "Switch to 2D Blueprint Schematic View"
        assert btn_2d.property("segmentPosition") == "left"
        assert btn_2d.property("sf_icon_name") == "view_2d"

        assert btn_3d.text() == "3D Isometric"
        assert btn_3d.toolTip() == "Switch to 3D Isometric View"
        assert btn_3d.property("segmentPosition") == "middle"
        assert btn_3d.property("sf_icon_name") == "view_3d"

        assert btn_split.text() == "Split View"
        assert btn_split.toolTip() == "Switch to Side-by-Side 2D & 3D Split View"
        assert btn_split.property("segmentPosition") == "right"
        assert btn_split.property("sf_icon_name") == "view_split"

        # Default active mode is Split View
        assert btn_split.isChecked() and not btn_2d.isChecked() and not btn_3d.isChecked()
        assert not module.view.canvas_2d.isHidden()
        assert not module.view.canvas_3d.isHidden()

        # Clicking 2D unchecks 3D & Split and hides 3D canvas
        qtbot.mouseClick(btn_2d, Qt.MouseButton.LeftButton)
        assert btn_2d.isChecked() and not btn_3d.isChecked() and not btn_split.isChecked()
        assert module.view.view_mode == VIEW_MODE_2D
        assert not module.view.canvas_2d.isHidden()
        assert module.view.canvas_3d.isHidden()

        # Clicking 3D unchecks 2D & Split and hides 2D canvas
        qtbot.mouseClick(btn_3d, Qt.MouseButton.LeftButton)
        assert btn_3d.isChecked() and not btn_2d.isChecked() and not btn_split.isChecked()
        assert module.view.view_mode == VIEW_MODE_3D
        assert module.view.canvas_2d.isHidden()
        assert not module.view.canvas_3d.isHidden()

        # Clicking Split restores both canvases
        qtbot.mouseClick(btn_split, Qt.MouseButton.LeftButton)
        assert btn_split.isChecked() and not btn_2d.isChecked() and not btn_3d.isChecked()
        assert module.view.view_mode == VIEW_MODE_SPLIT
        assert not module.view.canvas_2d.isHidden()
        assert not module.view.canvas_3d.isHidden()

        # Programmatic view mode changes stay synchronized with the toolbar button group
        module.view.set_view_mode(VIEW_MODE_2D)
        assert segmented.current_key() == VIEW_MODE_2D
        assert btn_2d.isChecked() and not btn_3d.isChecked() and not btn_split.isChecked()

        # Repeated get_toolbar_actions() reuses the same synced group
        assert module.get_toolbar_actions()[0] is segmented

        bar.clear_actions()
        module.teardown()
        assert module.view_mode_group is None
    finally:
        db_mgr.close_all()
