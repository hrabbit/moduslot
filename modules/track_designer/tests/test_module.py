"""Tests for TrackDesignerModule right-hand Properties dock contract and MainWindow integration."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.palette import PartsPaletteWidget
from modules.track_designer.properties_dock import TrackPropertiesPanel
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.main_window import MainWindow


def test_module_get_dock_panel_returns_track_properties_not_palette(
    qtbot: QtBot,
) -> None:
    """get_dock_panel() returns ('Track Properties', TrackPropertiesDock), never palette."""
    assert TrackPropertiesPanel is TrackPropertiesDock
    meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    module = TrackDesignerModule(meta)
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module.initialize(event_bus, db_manager)

    assert isinstance(module.view, TrackDesignerView)
    qtbot.addWidget(module.view)

    # Custom QDockWidget hook must NOT be used for Parts Palette
    assert module.get_dock_widget() is None

    title, panel = module.get_dock_panel()
    assert title == "Track Properties"
    assert isinstance(panel, TrackPropertiesDock)
    assert not isinstance(panel, PartsPaletteWidget)
    assert panel is module.properties_widget
    assert panel is not module.view.palette_widget

    module.teardown()
    db_manager.close_all()


def test_main_window_mounts_palette_left_and_properties_dock_right(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Switching to Track Designer in MainWindow mounts TrackPropertiesDock in module_dock."""
    del isolated_runtime_root

    event_bus = EventBus()
    db_manager = DatabaseManager()
    module_manager = ModuleManager(event_bus=event_bus, db_manager=db_manager)
    module_manager.discover_modules()
    module_manager.load_all()

    module = module_manager.get_module("track_designer")
    assert isinstance(module, TrackDesignerModule)
    assert isinstance(module.engine, TrackDesignerEngine)
    assert isinstance(module.view, TrackDesignerView)

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        module_manager=module_manager,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    assert window.switch_to_module("track_designer") is True
    assert window.active_module_id == "track_designer"
    assert window.module_dock.windowTitle() == "Track Properties"
    assert window.module_dock.widget() is module.properties_widget
    assert window.module_dock.isVisible() is True

    # Left pane inside TrackDesignerView is the Parts Palette; center is Canvas
    assert module.view.workspace_splitter.widget(0) is module.view.palette_widget
    assert module.view.workspace_splitter.widget(1) is module.view.canvas

    # Toggle Properties action toggles MainWindow's right-hand module_dock
    module.view.action_toggle_properties.trigger()
    assert window.module_dock.isHidden() is True
    module.view.action_toggle_properties.trigger()
    assert window.module_dock.isHidden() is False

    module_manager.teardown_all()
    db_manager.close_all()
