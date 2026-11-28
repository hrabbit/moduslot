"""Tests for Track Designer toolbar persistence across module switches and Spaces icon parity."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QToolButton, QWidgetAction
from pytestqt.qtbot import QtBot

from modules.spaces.module import SpacesModule
from modules.spaces.view import SpacesView
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.space_selector import SpaceUnderlaySelector
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.icons import get_icon_manager
from slotforge.ui.main_window import MainWindow


def _boot_shell(
    qtbot: QtBot,
) -> tuple[MainWindow, ModuleManager, DatabaseManager, TrackDesignerModule, SpacesModule]:
    event_bus = EventBus()
    db_manager = DatabaseManager()
    module_manager = ModuleManager(event_bus=event_bus, db_manager=db_manager)
    module_manager.discover_modules()
    module_manager.load_all()

    td_mod = module_manager.get_module("track_designer")
    spaces_mod = module_manager.get_module("spaces")
    assert isinstance(td_mod, TrackDesignerModule)
    assert isinstance(spaces_mod, SpacesModule)

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        module_manager=module_manager,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)
    return window, module_manager, db_manager, td_mod, spaces_mod


def test_toolbar_actions_persist_across_module_switches(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Switching track_designer -> spaces -> track_designer keeps all actions & selector visible."""
    del isolated_runtime_root
    window, module_manager, db_manager, td_mod, _spaces_mod = _boot_shell(qtbot)
    assert isinstance(td_mod.view, TrackDesignerView)

    try:
        # 1. Activate Track Designer initially
        assert window.switch_to_module("track_designer") is True
        QApplication.processEvents()

        expected_actions = (
            td_mod.view.action_grid,
            td_mod.view.action_snap,
            td_mod.view.action_zoom_fit,
            td_mod.view.action_center,
            td_mod.view.action_flip,
            td_mod.view.action_toggle_head,
            td_mod.view.action_delete,
        )
        for act in expected_actions:
            assert act in window.button_bar.actions()

        # 2. Switch away to Spaces
        assert window.switch_to_module("spaces") is True
        QApplication.processEvents()
        assert window.active_module_id == "spaces"

        # 3. Switch back to Track Designer
        assert window.switch_to_module("track_designer") is True
        QApplication.processEvents()
        assert window.active_module_id == "track_designer"

        returned_items = td_mod.get_toolbar_actions()
        for act in expected_actions:
            assert act in returned_items
            assert act in window.button_bar.actions()
            btn = window.button_bar.widgetForAction(act)
            assert isinstance(btn, QToolButton)
            assert btn.isVisible() is True

        # Space selector widget and its QWidgetAction must remain visible and enabled
        assert any(isinstance(item, SpaceUnderlaySelector) for item in returned_items)
        selector = td_mod.view.space_selector
        assert selector.isVisible() is True
        assert selector.isEnabled() is True

        widget_actions = [
            act
            for act in window.button_bar.actions()
            if isinstance(act, QWidgetAction) and act.defaultWidget() is selector
        ]
        assert len(widget_actions) == 1
        assert widget_actions[0].isVisible() is True
        assert widget_actions[0].isEnabled() is True
    finally:
        module_manager.teardown_all()
        db_manager.close_all()


def test_center_and_zoom_fit_icon_parity_with_spaces_module(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Track Designer Center & Zoom to Fit match Spaces module icons, shortcuts, and styles."""
    del isolated_runtime_root
    window, module_manager, db_manager, td_mod, spaces_mod = _boot_shell(qtbot)
    assert isinstance(td_mod.view, TrackDesignerView)
    assert isinstance(spaces_mod.view, SpacesView)

    try:
        assert window.switch_to_module("track_designer") is True
        QApplication.processEvents()

        # Icon identifier parity with Spaces module
        assert td_mod.view.action_zoom_fit.property(
            "sf_icon_name"
        ) == spaces_mod.view.action_zoom_fit.property("sf_icon_name")
        assert td_mod.view.action_center.property(
            "sf_icon_name"
        ) == spaces_mod.view.action_center.property("sf_icon_name")

        # Valid rendered QIcons present
        assert not td_mod.view.action_zoom_fit.icon().isNull()
        assert not td_mod.view.action_center.icon().isNull()
        assert td_mod.view.action_zoom_fit.shortcut() == QKeySequence("Ctrl+0")

        # Center on track & zoom to fit callbacks execute cleanly (empty & with pieces)
        td_mod.view.action_center.trigger()
        td_mod.view.action_zoom_fit.trigger()

        # Ribbon / toolbar display style reactivity
        window.button_bar.set_button_style("icon_only")
        btn_fit = window.button_bar.widgetForAction(td_mod.view.action_zoom_fit)
        btn_center = window.button_bar.widgetForAction(td_mod.view.action_center)
        assert isinstance(btn_fit, QToolButton)
        assert isinstance(btn_center, QToolButton)
        assert btn_fit.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        assert btn_center.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

        window.button_bar.set_button_style("text_only")
        assert btn_fit.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly

        window.button_bar.set_button_style("icon_text")
        assert btn_fit.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon

        # Dynamic re-tint signal runs cleanly
        get_icon_manager().icons_updated.emit()
        assert not td_mod.view.action_zoom_fit.icon().isNull()
        assert not td_mod.view.action_center.icon().isNull()
    finally:
        module_manager.teardown_all()
        db_manager.close_all()
