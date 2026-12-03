"""Tests for global toolbar right-click context menu, style sync, and config persistence."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from moduslot.core.config import ConfigManager
from moduslot.services.event_bus import EventBus
from moduslot.ui.button_bar import ModuSlotToolBar, SFButtonBar


def test_toolbar_context_menu_switches_all_toolbars_and_persists_config(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Right-click menu lists all 4 modes, syncs across toolbars, and persists in config.json."""
    cfg_path = tmp_path / "config.json"
    cfg = ConfigManager(config_path=cfg_path)
    cfg.load_config()
    bus = EventBus()

    bar_a = ModuSlotToolBar(config_manager=cfg, event_bus=bus)
    bar_b = SFButtonBar(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(bar_a)
    qtbot.addWidget(bar_b)

    menu = bar_a.build_style_context_menu()
    labels = [act.text() for act in menu.actions()]
    assert labels == ["Icons Only", "Text Only", "Text Beside Icons", "Text Below Icons"]

    # Trigger "Icons Only" on bar_a -> updates bar_a, bar_b, and persists in config.json
    menu.actions()[0].trigger()
    assert bar_a.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert bar_b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert cfg.get("ui", "toolbar_button_style") == "icon_only"

    # Trigger "Text Below Icons" on bar_a -> updates both bars and persists
    menu_2 = bar_a.build_style_context_menu()
    menu_2.actions()[3].trigger()
    assert bar_a.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
    assert bar_b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
    assert cfg.get("ui", "toolbar_button_style") == "text_under"

    # Reload from disk to confirm persistence
    reloaded = ConfigManager(config_path=cfg_path)
    reloaded.load_config()
    assert reloaded.get("ui", "toolbar_button_style") == "text_under"

    # Trigger "Text Only", "Text Beside Icons", and invalid fallback
    bar_a.select_button_style("text_only")
    assert bar_a.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly
    bar_a.select_button_style("text_beside")
    assert bar_a.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    bar_a.select_button_style("unknown_mode")
    assert bar_a.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert bar_a.sizeHint().height() > 0


def test_segmented_button_group_positions_and_selection(qtbot: QtBot) -> None:
    """SFSegmentedButtonGroup sets segmentPosition for 1, 2, and 3+ segments cleanly."""
    from moduslot.ui.button_bar import SFSegmentedButtonGroup

    group = SFSegmentedButtonGroup()
    qtbot.addWidget(group)
    b1 = group.add_segment("one", "One")
    assert b1.property("segmentPosition") == "only"

    b2 = group.add_segment("two", "Two")
    b3 = group.add_segment("three", "Three")
    assert b1.property("segmentPosition") == "left"
    assert b2.property("segmentPosition") == "middle"
    assert b3.property("segmentPosition") == "right"

    selected: list[str] = []
    group.selection_changed.connect(selected.append)
    b2.click()
    assert selected == ["two"]
    group.refresh_icons()
