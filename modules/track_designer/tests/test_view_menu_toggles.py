"""Tests for Track Designer View menu toggles, toolbar cleanup, and icon/tooltip polish."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction
from pytestqt.qtbot import QtBot

from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.space_selector import SpaceUnderlaySelector
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.icons import get_icon_manager
from slotforge.ui.main_window import MainWindow


def test_palette_and_properties_toggles_in_view_menu_and_removed_from_toolbar(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """View menu contains checkable Parts Palette & Track Properties; toolbar excludes them."""
    del isolated_runtime_root
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module_manager = ModuleManager(event_bus=event_bus, db_manager=db_manager)
    module_manager.discover_modules()
    module_manager.load_all()

    module = module_manager.get_module("track_designer")
    assert isinstance(module, TrackDesignerModule)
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

    # Toolbar must NOT contain palette or properties toggle actions
    toolbar_items = module.get_toolbar_actions()
    assert module.view.action_toggle_palette not in toolbar_items
    assert module.view.action_toggle_properties not in toolbar_items

    # Toolbar must contain SpaceUnderlaySelector with NO adjacent separators
    assert any(isinstance(item, SpaceUnderlaySelector) for item in toolbar_items)
    prev_was_sep = False
    for item in toolbar_items:
        is_sep = isinstance(item, QAction) and item.isSeparator()
        assert not (is_sep and prev_was_sep), "Adjacent toolbar separators detected"
        prev_was_sep = is_sep
    assert not prev_was_sep, "Trailing dangling toolbar separator detected"

    # View menu must contain checkable Parts Palette & Track Properties actions
    view_actions = module.get_menu_items()["View"]
    assert module.view.action_toggle_palette in view_actions
    assert module.view.action_toggle_properties in view_actions
    assert module.view.action_toggle_palette.text() == "Parts Palette"
    assert module.view.action_toggle_properties.text() == "Track Properties"
    assert module.view.action_toggle_palette.isCheckable() is True
    assert module.view.action_toggle_properties.isCheckable() is True

    # Edit menu must contain Copy & Paste
    edit_actions = module.get_menu_items()["Edit"]
    assert module.view.action_copy in edit_actions
    assert module.view.action_paste in edit_actions

    # Toggling Parts Palette syncs widget visibility & checked state
    module.view.action_toggle_palette.setChecked(False)
    assert module.view.palette_widget.isHidden() is True
    module.view.palette_widget.show()
    assert module.view.action_toggle_palette.isChecked() is True

    # Toggling Track Properties syncs host module_dock visibility & close synchronization
    module.view.action_toggle_properties.trigger()
    assert window.module_dock.isHidden() is True
    assert module.view.action_toggle_properties.isChecked() is False
    window.module_dock.show()
    assert module.view.action_toggle_properties.isChecked() is True

    module_manager.teardown_all()
    db_manager.close_all()


def test_toolbar_icons_and_tooltips_polish(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Flip, Track Head, and Snap actions use dedicated wireframe SVG icons and clear tooltips."""
    del isolated_runtime_root
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module_manager = ModuleManager(event_bus=event_bus, db_manager=db_manager)
    module_manager.discover_modules()
    module_manager.load_all()

    module = module_manager.get_module("track_designer")
    assert isinstance(module, TrackDesignerModule)
    assert isinstance(module.view, TrackDesignerView)
    qtbot.addWidget(module.view)

    icon_mgr = get_icon_manager()
    assert not icon_mgr.get_icon("flip_horizontal").isNull()
    assert not icon_mgr.get_icon("track_head").isNull()
    assert not icon_mgr.get_icon("tool_snap").isNull()

    assert module.view.action_flip.property("sf_icon_name") == "flip_horizontal"
    assert "Flip Part (F)" in module.view.action_flip.toolTip()

    assert module.view.action_toggle_head.property("sf_icon_name") == "track_head"
    assert "Toggle Track Head (H)" in module.view.action_toggle_head.toolTip()

    assert module.view.action_snap.property("sf_icon_name") == "tool_snap"
    assert module.view.action_snap.toolTip() == "Toggle Port Snapping"

    module_manager.teardown_all()
    db_manager.close_all()
