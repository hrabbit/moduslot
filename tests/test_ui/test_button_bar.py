"""Comprehensive unit and UI tests for slotforge.ui.button_bar and module toolbar actions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QToolBar, QToolButton, QWidget
from pytestqt.qtbot import QtBot

from slotforge.core.theme import ThemeManager
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.button_bar import (
    BUTTON_BAR_HEIGHT_PX,
    ActionButtonBar,
    SegmentedButtonGroup,
    SFButtonBar,
    SFSegmentedButtonGroup,
    make_toolbar_separator,
)
from slotforge.ui.icons import IconManager


def test_sf_button_bar_native_toolbar_properties_and_lifecycle(qtbot: QtBot) -> None:
    """SFButtonBar is a non-movable, non-floatable single-row QToolBar managing actions safely."""
    assert ActionButtonBar is SFButtonBar
    bar = SFButtonBar()
    qtbot.addWidget(bar)
    bar.show()

    assert isinstance(bar, QToolBar)
    assert bar.objectName() == "SFButtonBar"
    assert bar.isMovable() is False
    assert bar.isFloatable() is False
    assert bar.sizeHint().height() == BUTTON_BAR_HEIGHT_PX
    assert bar.minimumSizeHint().height() == BUTTON_BAR_HEIGHT_PX
    assert 36 <= BUTTON_BAR_HEIGHT_PX <= 40
    assert bar.action_count == 0

    triggered: list[bool] = []
    act_a = QAction("Refresh", bar)
    act_a.triggered.connect(lambda: triggered.append(True))
    custom_btn = QPushButton("Filter")
    sep = make_toolbar_separator(bar)

    bar.set_actions([act_a, sep, custom_btn, None])
    assert bar.action_count == 2

    act_a.trigger()
    assert triggered == [True]

    # Switching actions detaches custom_btn without destroying it
    act_b = QAction("Export", bar)
    bar.set_actions([act_b])
    assert bar.action_count == 1
    assert custom_btn.text() == "Filter"

    # Empty list clears toolbar cleanly
    bar.set_actions([])
    assert bar.action_count == 0


def test_sf_button_bar_style_switching_and_legacy_group_flattening(qtbot: QtBot) -> None:
    """set_button_style updates buttons; legacy ribbon group dicts flatten with separators."""
    bar = SFButtonBar()
    qtbot.addWidget(bar)

    act_1 = QAction("One", bar)
    act_2 = QAction("Two", bar)
    act_3 = QAction("Three", bar)

    # Legacy ribbon group format automatically flattens with a separator between groups
    legacy_groups = [
        {"title": "Group A", "actions": [act_1, act_2]},
        {"title": "Empty", "actions": []},
        {"title": "Group B", "actions": [act_3]},
    ]
    bar.set_actions(legacy_groups)
    assert bar.action_count == 3
    separators = [a for a in bar.actions() if a.isSeparator()]
    assert len(separators) == 1

    def _action_buttons() -> list[QToolButton]:
        return [
            btn
            for btn in bar.findChildren(QToolButton)
            if btn.objectName() != "qt_toolbar_ext_button"
        ]

    # Default style is icon_text -> ToolButtonTextBesideIcon
    assert bar.button_style == "icon_text"
    assert bar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert len(_action_buttons()) == 3
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon

    # Switch to icon_only
    bar.set_button_style("icon_only")
    assert bar.button_style == "icon_only"
    assert bar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    # Switch to text_only
    bar.set_button_style("text_only")
    assert bar.button_style == "text_only"
    assert bar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly

    # Direct Qt.ToolButtonStyle enum support & nested QToolButton container
    container = QWidget()
    layout = QHBoxLayout(container)
    nested_btn = QToolButton(container)
    nested_btn.setText("Nested")
    layout.addWidget(nested_btn)
    bar.set_actions([act_1, container])
    bar.set_button_style(Qt.ToolButtonStyle.ToolButtonIconOnly)
    assert bar.button_style == "icon_only"
    assert nested_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    # Unsupported string falls back safely to icon_text
    bar.set_button_style("invalid_style")
    assert bar.button_style == "icon_text"
    assert bar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon


def test_sf_button_bar_dynamic_icon_tinting_on_theme_change(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SFButtonBar dynamically re-tints wireframe icons when ThemeManager switches themes."""
    del isolated_runtime_root
    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern", "Dark")
    icon_mgr = IconManager(theme_manager=theme_mgr)

    bar = SFButtonBar(icon_manager=icon_mgr)
    qtbot.addWidget(bar)

    action = QAction("Refresh", bar)
    action.setProperty("sf_icon_name", "refresh")
    bar.set_actions([action])

    dark_img = action.icon().pixmap(bar.iconSize()).toImage()
    assert not dark_img.isNull()

    # Switch theme to Light -> IconManager emits icons_updated -> SFButtonBar re-tints icon
    theme_mgr.apply_theme("Modern", "Light")
    light_img = action.icon().pixmap(bar.iconSize()).toImage()
    assert not light_img.isNull()
    assert dark_img != light_img


def test_sf_segmented_button_group_exclusivity_positions_and_theme_tinting(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SFSegmentedButtonGroup manages exclusive checkable segments and theme-aware icon tints."""
    del isolated_runtime_root
    assert SegmentedButtonGroup is SFSegmentedButtonGroup

    theme_mgr = ThemeManager()
    theme_mgr.apply_theme("Modern", "Dark")
    icon_mgr = IconManager(theme_manager=theme_mgr)

    group = SFSegmentedButtonGroup(icon_manager=icon_mgr)
    qtbot.addWidget(group)

    assert group.current_key() is None
    btn_a = group.add_segment("a", "A", icon_name="view_2d", tooltip="View A", checked=True)
    assert btn_a.property("segmentPosition") == "only"
    assert group.current_key() == "a"

    btn_b = group.add_segment("b", "B", icon_name="view_3d", tooltip="View B")
    btn_c = group.add_segment("c", "C", icon_name="view_split", tooltip="View C")
    assert [b.property("segmentPosition") for b in group.buttons] == ["left", "middle", "right"]

    changes: list[str] = []
    group.selection_changed.connect(changes.append)

    qtbot.mouseClick(btn_b, Qt.MouseButton.LeftButton)
    assert group.current_key() == "b"
    assert btn_b.isChecked() and not btn_a.isChecked() and not btn_c.isChecked()
    assert changes == ["b"]

    # Programmatic sync updates checked state without firing duplicate selection_changed
    group.set_current_key("c")
    assert group.current_key() == "c"
    assert btn_c.isChecked()
    assert changes == ["b"]

    # Idempotent and unknown key calls are safe no-ops
    group.set_current_key("c")
    group.set_current_key("nonexistent")
    assert group.current_key() == "c"

    bar = SFButtonBar(icon_manager=icon_mgr)
    qtbot.addWidget(bar)
    bar.set_actions([group])
    dark_unchecked_img = btn_a.icon().pixmap(btn_a.iconSize()).toImage()
    dark_checked_img = btn_c.icon().pixmap(btn_c.iconSize()).toImage()
    theme_mgr.apply_theme("Modern", "Light")
    light_unchecked_img = btn_a.icon().pixmap(btn_a.iconSize()).toImage()
    assert not dark_unchecked_img.isNull() and not light_unchecked_img.isNull()
    assert dark_unchecked_img != light_unchecked_img

    theme_mgr.apply_theme("Modern", "High Contrast")
    hc_checked_img = btn_c.icon().pixmap(btn_c.iconSize()).toImage()
    assert not dark_checked_img.isNull() and not hc_checked_img.isNull()
    assert dark_checked_img != hc_checked_img


def test_base_module_legacy_ribbon_groups_fallback(qtbot: QtBot) -> None:
    """BaseModule.get_toolbar_actions() flattens legacy get_ribbon_groups() automatically."""

    class _LegacyModule(BaseModule):
        def create_engine(self) -> BaseEngine:
            return BaseEngine()

        def create_view(self, engine: BaseEngine) -> BaseView:
            return BaseView(engine=engine)

        def get_ribbon_groups(self) -> list[dict[str, object]]:
            return [
                {"title": "A", "actions": [QAction("First"), QAction("Second")]},
                {"title": "B", "actions": [QAction("Third")]},
            ]

    meta = ModuleMetadata(id="legacy_mod", name="Legacy", version="1.0.0")
    mod = _LegacyModule(meta)
    bus = EventBus()
    db_mgr = DatabaseManager()
    mod.initialize(bus, db_mgr)
    try:
        assert mod.view is not None
        qtbot.addWidget(mod.view)
        items = mod.get_toolbar_actions()
        assert len(items) == 4  # First, Second, separator, Third
        assert isinstance(items[2], QAction) and items[2].isSeparator()
    finally:
        mod.teardown()
        db_mgr.close_all()


def test_all_core_modules_contribute_valid_toolbar_actions(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """All four bundled modules expose their expected structured toolbar actions."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()

    for mod_id in ("dashboard", "parts_manager", "track_designer", "race_manager"):
        assert mod_mgr.load_module(mod_id) is True

    bar = SFButtonBar()
    qtbot.addWidget(bar)

    try:
        # 1. Dashboard: Refresh Statistics | Open Documentation, System Diagnostics
        dash_mod = mod_mgr.get_module("dashboard")
        assert dash_mod is not None
        dash_items = dash_mod.get_toolbar_actions()
        dash_labels = [
            a.text() for a in dash_items if isinstance(a, QAction) and not a.isSeparator()
        ]
        assert dash_labels == ["Refresh Statistics", "Open Documentation", "System Diagnostics"]
        assert isinstance(dash_items[1], QAction) and dash_items[1].isSeparator()
        bar.set_actions(dash_items)
        assert bar.action_count == 3

        # 2. Parts Manager: Segmented [2D | 3D | Split] | Validate Schema, Reload Catalog, Export
        parts_mod = mod_mgr.get_module("parts_manager")
        assert parts_mod is not None
        parts_items = parts_mod.get_toolbar_actions()
        assert isinstance(parts_items[0], SFSegmentedButtonGroup)
        assert isinstance(parts_items[1], QAction) and parts_items[1].isSeparator()
        parts_actions = [a for a in parts_items if isinstance(a, QAction) and not a.isSeparator()]
        assert [a.text() for a in parts_actions] == [
            "Validate Schema",
            "Reload Catalog",
            "Export Sheet",
        ]
        # Exclusive segmented button group check
        seg_group = parts_items[0]
        btn_2d = seg_group.button("2d")
        btn_3d = seg_group.button("3d")
        btn_split = seg_group.button("split")
        assert btn_2d is not None and btn_3d is not None and btn_split is not None
        assert btn_2d.isCheckable() and btn_3d.isCheckable() and btn_split.isCheckable()
        assert btn_split.isChecked()
        btn_2d.click()
        assert btn_2d.isChecked() and not btn_3d.isChecked() and not btn_split.isChecked()
        btn_3d.click()
        assert btn_3d.isChecked() and not btn_2d.isChecked() and not btn_split.isChecked()

        # Exercise Export Sheet action
        parts_actions[2].trigger()
        bar.set_actions(parts_items)
        assert bar.action_count == 4

        # 3. Track Designer: Select, Draw Track, Snap Pieces | Zoom In, Zoom Out, Fit View | Clear
        track_mod = mod_mgr.get_module("track_designer")
        assert track_mod is not None
        track_items = track_mod.get_toolbar_actions()
        track_actions = [a for a in track_items if isinstance(a, QAction) and not a.isSeparator()]
        assert [a.text() for a in track_actions] == [
            "Select",
            "Draw Track",
            "Snap Pieces",
            "Zoom In",
            "Zoom Out",
            "Fit View",
            "Clear",
        ]
        # Exercise drafting actions
        track_actions[1].trigger()  # Draw Track
        track_actions[2].setChecked(False)  # Snap Pieces toggle
        track_actions[3].trigger()  # Zoom In
        track_actions[4].trigger()  # Zoom Out
        track_actions[5].trigger()  # Fit View
        track_actions[6].trigger()  # Clear
        track_actions[5].trigger()  # Fit View when empty
        bar.set_actions(track_items)
        assert bar.action_count == 7

        # 4. Race Manager: Start Race, Pause, Stop | Reset Laps, Calibrate Sensors
        race_mod = mod_mgr.get_module("race_manager")
        assert race_mod is not None
        race_items = race_mod.get_toolbar_actions()
        race_actions = [a for a in race_items if isinstance(a, QAction) and not a.isSeparator()]
        assert [a.text() for a in race_actions] == [
            "Start Race",
            "Pause",
            "Stop",
            "Reset Laps",
            "Calibrate Sensors",
        ]
        toasts: list[tuple[str, str, str]] = []
        bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
        race_actions[4].trigger()  # Calibrate Sensors
        assert any(t[0] == "Sensor Calibration" for t in toasts)
        bar.set_actions(race_items)
        assert bar.action_count == 5
    finally:
        mod_mgr.teardown_all()
        db_mgr.close_all()
