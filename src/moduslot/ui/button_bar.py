"""Native single-row QToolBar button bar populated by the active ModuSlot module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, override

import shiboken6
from PySide6.QtCore import QPoint, QSize, Qt, Signal, Slot
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QMenu,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QWidget,
)

from moduslot.core.config import (
    DEFAULT_RIBBON_STYLE,
    ConfigManager,
    get_config_manager,
)
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager, get_icon_manager

BUTTON_BAR_HEIGHT_PX = 38
BUTTON_BAR_TEXT_UNDER_HEIGHT_PX = 56
BUTTON_BAR_ICON_SIZE = QSize(18, 18)

TOOLBAR_BUTTON_STYLES: dict[str, Qt.ToolButtonStyle] = {
    "icon_only": Qt.ToolButtonStyle.ToolButtonIconOnly,
    "text_only": Qt.ToolButtonStyle.ToolButtonTextOnly,
    "icon_text": Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
    "text_under": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
}

TOOLBAR_STYLE_MENU_ITEMS: tuple[tuple[str, str, Qt.ToolButtonStyle], ...] = (
    ("icon_only", "Icons Only", Qt.ToolButtonStyle.ToolButtonIconOnly),
    ("text_only", "Text Only", Qt.ToolButtonStyle.ToolButtonTextOnly),
    ("icon_text", "Text Beside Icons", Qt.ToolButtonStyle.ToolButtonTextBesideIcon),
    ("text_under", "Text Below Icons", Qt.ToolButtonStyle.ToolButtonTextUnderIcon),
)

_QT_STYLE_TO_MODE: dict[Qt.ToolButtonStyle, str] = {
    Qt.ToolButtonStyle.ToolButtonTextBesideIcon: "icon_text",
    Qt.ToolButtonStyle.ToolButtonTextUnderIcon: "text_under",
    Qt.ToolButtonStyle.ToolButtonIconOnly: "icon_only",
    Qt.ToolButtonStyle.ToolButtonTextOnly: "text_only",
}


def make_toolbar_separator(parent: QWidget | None = None) -> QAction:
    """Create a separator ``QAction`` suitable for ``get_toolbar_actions()``."""
    separator = QAction(parent)
    separator.setSeparator(True)
    return separator


class SFSegmentedButtonGroup(QWidget):
    """Unified mutually exclusive segmented ``QToolButton`` control for ``SFButtonBar``."""

    selection_changed = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        icon_manager: IconManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SFSegmentedButtonGroup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._icon_manager: IconManager = (
            icon_manager if icon_manager is not None else get_icon_manager()
        )
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)

        self._buttons: dict[str, QToolButton] = {}
        self._ordered_buttons: list[QToolButton] = []

        self._icon_manager.icons_updated.connect(self.refresh_icons)

    @property
    def button_group(self) -> QButtonGroup:
        """Return the underlying exclusive ``QButtonGroup``."""
        return self._button_group

    @property
    def buttons(self) -> list[QToolButton]:
        """Return all segmented ``QToolButton`` instances in left-to-right order."""
        return list(self._ordered_buttons)

    def button(self, key: str) -> QToolButton | None:
        """Return the ``QToolButton`` registered under ``key``, or ``None``."""
        return self._buttons.get(key)

    def current_key(self) -> str | None:
        """Return the key of the currently checked segment button, or ``None``."""
        for key, btn in self._buttons.items():
            if btn.isChecked():
                return key
        return None

    def add_segment(
        self,
        key: str,
        text: str,
        *,
        icon_name: str = "",
        tooltip: str = "",
        checked: bool = False,
    ) -> QToolButton:
        """Append a checkable ``QToolButton`` segment and update connected corner styling."""
        btn = QToolButton(self)
        btn.setObjectName(f"segment_btn_{key}")
        btn.setText(text)
        btn.setCheckable(True)
        btn.setAutoRaise(False)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIconSize(BUTTON_BAR_ICON_SIZE)
        if tooltip:
            btn.setToolTip(tooltip)
        if icon_name:
            btn.setProperty("sf_icon_name", icon_name)

        self._button_group.addButton(btn)
        self._layout.addWidget(btn)
        self._buttons[key] = btn
        self._ordered_buttons.append(btn)
        self._update_segment_positions()

        btn.toggled.connect(
            lambda is_checked, seg_key=key: self._on_segment_toggled(seg_key, is_checked)
        )
        if checked:
            btn.setChecked(True)
        self._tint_button(btn)
        return btn

    def set_current_key(self, key: str) -> None:
        """Select the segment for ``key`` programmatically without emitting duplicate signals."""
        target = self._buttons.get(key)
        if target is None or not shiboken6.isValid(target):
            return
        if target.isChecked():
            self._tint_button(target)
            return
        prev_block = self.blockSignals(True)
        try:
            target.setChecked(True)
        finally:
            self.blockSignals(prev_block)
        self.refresh_icons()

    def _on_segment_toggled(self, key: str, is_checked: bool) -> None:
        btn = self._buttons.get(key)
        if btn is not None and shiboken6.isValid(btn):
            self._tint_button(btn)
        if is_checked:
            self.selection_changed.emit(key)

    def _update_segment_positions(self) -> None:
        count = len(self._ordered_buttons)
        for idx, btn in enumerate(self._ordered_buttons):
            if count == 1:
                pos = "only"
            elif idx == 0:
                pos = "left"
            elif idx == count - 1:
                pos = "right"
            else:
                pos = "middle"
            btn.setProperty("segmentPosition", pos)
            style = btn.style()
            if style is not None:
                style.unpolish(btn)
                style.polish(btn)

    def _tint_button(self, btn: QToolButton) -> None:
        if not shiboken6.isValid(btn):
            return
        icon_name = btn.property("sf_icon_name")
        if isinstance(icon_name, str) and icon_name.strip():
            token = "accent-electric" if btn.isChecked() else "text-primary"
            btn.setIcon(
                self._icon_manager.get_icon(
                    icon_name.strip(),
                    color_token=token,
                    size=btn.iconSize(),
                )
            )

    def refresh_icons(self) -> None:
        """Re-tint all segment icons to match the active theme and checked states."""
        if not shiboken6.isValid(self):
            return
        for btn in self._ordered_buttons:
            self._tint_button(btn)
        self.update()


SegmentedButtonGroup = SFSegmentedButtonGroup


class SFButtonBar(QToolBar):
    """Sleek single-row native ``QToolBar`` action bar spanning the top of ``MainWindow``."""

    def __init__(
        self,
        parent: QWidget | None = None,
        icon_manager: IconManager | None = None,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        super().__init__("Action Toolbar", parent)
        self.setObjectName("SFButtonBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMovable(False)
        self.setFloatable(False)
        self.setFixedHeight(BUTTON_BAR_HEIGHT_PX)
        self.setIconSize(BUTTON_BAR_ICON_SIZE)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self._icon_manager: IconManager = (
            icon_manager if icon_manager is not None else get_icon_manager()
        )
        self._config_manager: ConfigManager | None = config_manager
        self._event_bus: EventBus = event_bus if event_bus is not None else get_event_bus()
        self._button_style_mode: str = DEFAULT_RIBBON_STYLE
        self._qt_button_style: Qt.ToolButtonStyle = TOOLBAR_BUTTON_STYLES[DEFAULT_RIBBON_STYLE]
        self._current_height_px: int = BUTTON_BAR_HEIGHT_PX
        self.setToolButtonStyle(self._qt_button_style)

        self._registered_actions: list[QAction] = []
        self._injected_widgets: list[QWidget] = []
        self._action_count: int = 0

        self._icon_manager.icons_updated.connect(self.refresh_icons)
        self._event_bus.toolbar_style_changed.connect(self._on_external_toolbar_style_changed)
        self.customContextMenuRequested.connect(self._on_context_menu_requested)

    @Slot(str)
    def _on_external_toolbar_style_changed(self, style_mode: str) -> None:
        if shiboken6.isValid(self):
            self.set_button_style(style_mode)

    def build_style_context_menu(self) -> QMenu:
        """Build the right-click context menu offering all 4 toolbar button display modes."""
        menu = QMenu(self)
        menu.setObjectName("ToolbarStyleContextMenu")
        group = QActionGroup(menu)
        group.setExclusive(True)
        for mode_key, label, _qt_style in TOOLBAR_STYLE_MENU_ITEMS:
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(self._button_style_mode == mode_key)
            action.setData(mode_key)
            action.triggered.connect(lambda _checked=False, m=mode_key: self.select_button_style(m))
            group.addAction(action)
            menu.addAction(action)
        return menu

    def select_button_style(self, style_mode: str) -> None:
        """Apply ``style_mode``, persist to ``config.json``, and broadcast via ``EventBus``."""
        normalized = style_mode.strip().lower()
        if normalized not in TOOLBAR_BUTTON_STYLES:
            normalized = DEFAULT_RIBBON_STYLE
        self.set_button_style(normalized)
        cfg = self._config_manager if self._config_manager is not None else get_config_manager()
        cfg.set("ui", "toolbar_button_style", normalized)
        cfg.set("ui", "ribbon_style", normalized)
        cfg.save_config(cfg.get_all())
        self._event_bus.toolbar_style_changed.emit(normalized)
        self._event_bus.ribbon_style_changed.emit(normalized)

    def _on_context_menu_requested(self, pos: QPoint) -> None:
        menu = self.build_style_context_menu()
        menu.exec(self.mapToGlobal(pos))

    @override
    def sizeHint(self) -> QSize:
        """Enforce a consistent toolbar height matching the active button display style."""
        base = super().sizeHint()
        return QSize(base.width(), self._current_height_px)

    @override
    def minimumSizeHint(self) -> QSize:
        """Enforce the active style height as the minimum vertical size hint."""
        base = super().minimumSizeHint()
        return QSize(base.width(), self._current_height_px)

    def _compute_height_for_style(self, qt_style: Qt.ToolButtonStyle) -> int:
        if qt_style == Qt.ToolButtonStyle.ToolButtonTextUnderIcon:
            fm_h = self.fontMetrics().height()
            return max(BUTTON_BAR_TEXT_UNDER_HEIGHT_PX, BUTTON_BAR_ICON_SIZE.height() + fm_h + 18)
        return BUTTON_BAR_HEIGHT_PX

    @override
    def setToolButtonStyle(self, toolButtonStyle: Qt.ToolButtonStyle) -> None:
        super().setToolButtonStyle(toolButtonStyle)
        target_h = self._compute_height_for_style(toolButtonStyle)
        self._current_height_px = target_h
        self.setMinimumHeight(target_h)
        self.setFixedHeight(target_h)
        v_policy = (
            QSizePolicy.Policy.Expanding
            if toolButtonStyle == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
            else QSizePolicy.Policy.Preferred
        )
        for btn in self.findChildren(QToolButton):
            if btn.objectName() == "qt_toolbar_ext_button":
                continue
            sp = btn.sizePolicy()
            sp.setVerticalPolicy(v_policy)
            btn.setSizePolicy(sp)
        self.updateGeometry()

    @property
    def action_count(self) -> int:
        """Return the number of active non-separator actions/widgets currently displayed."""
        return self._action_count

    @property
    def button_style(self) -> str:
        """Return active button display mode (``icon_text``, ``icon_only``, or ``text_only``)."""
        return self._button_style_mode

    @staticmethod
    def flatten_ribbon_groups(groups: Sequence[dict[str, Any]]) -> list[QAction | QWidget]:
        """Flatten legacy categorized ribbon group dicts into a single separator-delimited list."""
        flattened: list[QAction | QWidget] = []
        for group in groups:
            raw_actions = group.get("actions", [])
            if not raw_actions:
                continue
            if flattened:
                flattened.append(make_toolbar_separator())
            for item in raw_actions:
                if isinstance(item, (QAction, QWidget)):
                    flattened.append(item)
        return flattened

    def _apply_style_to_widget_tree(self, root: QWidget) -> None:
        """Apply the active ``ToolButtonStyle`` recursively to any nested ``QToolButton``s."""
        if isinstance(root, QToolButton):
            root.setToolButtonStyle(self._qt_button_style)
            root.setIconSize(BUTTON_BAR_ICON_SIZE)
        for btn in root.findChildren(QToolButton):
            btn.setToolButtonStyle(self._qt_button_style)
            btn.setIconSize(BUTTON_BAR_ICON_SIZE)

    def _tint_action_icon(self, action: QAction) -> None:
        """Apply or re-tint ``action``'s wireframe icon if it declares ``sf_icon_name``."""
        if not shiboken6.isValid(action):
            return
        icon_name = action.property("sf_icon_name") or action.property("icon_name")
        if isinstance(icon_name, str) and icon_name.strip():
            color_token = action.property("sf_icon_color_token")
            token = (
                color_token
                if isinstance(color_token, str) and color_token.strip()
                else "text-primary"
            )
            action.setIcon(
                self._icon_manager.get_icon(
                    icon_name.strip(),
                    color_token=token,
                    size=self.iconSize(),
                )
            )

    def refresh_icons(self) -> None:
        """Dynamically re-tint all registered toolbar actions when the active theme changes."""
        if not shiboken6.isValid(self):
            return
        for action in self._registered_actions:
            self._tint_action_icon(action)
        for widget in self._injected_widgets:
            if shiboken6.isValid(widget):
                refresher = getattr(widget, "refresh_icons", None)
                if callable(refresher):
                    refresher()
        self.update()

    def set_button_style(self, style_mode: str | Qt.ToolButtonStyle) -> None:
        """Update the toolbar button display style and apply it immediately to all buttons."""
        if isinstance(style_mode, Qt.ToolButtonStyle):
            self._qt_button_style = style_mode
            self._button_style_mode = _QT_STYLE_TO_MODE.get(style_mode, DEFAULT_RIBBON_STYLE)
        else:
            normalized = style_mode.strip().lower()
            if normalized not in TOOLBAR_BUTTON_STYLES:
                normalized = DEFAULT_RIBBON_STYLE
            self._button_style_mode = normalized
            self._qt_button_style = TOOLBAR_BUTTON_STYLES[normalized]

        self.setToolButtonStyle(self._qt_button_style)
        for widget in self._injected_widgets:
            if shiboken6.isValid(widget):
                self._apply_style_to_widget_tree(widget)
        for btn in self.findChildren(QToolButton):
            if btn.objectName() == "qt_toolbar_ext_button":
                continue
            btn.setToolButtonStyle(self._qt_button_style)
            btn.setIconSize(BUTTON_BAR_ICON_SIZE)

    def set_actions(self, actions: Sequence[QAction | QWidget | dict[str, Any] | None]) -> None:
        """Clear existing toolbar controls and populate with ``actions`` (or legacy groups)."""
        self.clear_actions()
        if not actions:
            return

        # Support legacy ribbon group dicts transparently
        normalized_items: list[QAction | QWidget | None] = []
        if all(isinstance(entry, dict) for entry in actions):
            group_dicts = [entry for entry in actions if isinstance(entry, dict)]
            normalized_items.extend(self.flatten_ribbon_groups(group_dicts))
        else:
            for entry in actions:
                if isinstance(entry, dict):
                    if normalized_items:
                        normalized_items.append(None)
                    normalized_items.extend(self.flatten_ribbon_groups([entry]))
                else:
                    normalized_items.append(entry)

        for item in normalized_items:
            if item is None:
                self.addSeparator()
                continue

            if isinstance(item, QAction):
                if item.isSeparator():
                    self.addSeparator()
                    continue
                self._tint_action_icon(item)
                self.addAction(item)
                self._registered_actions.append(item)
                self._action_count += 1
                widget = self.widgetForAction(item)
                if isinstance(widget, QToolButton):
                    widget.setToolButtonStyle(self._qt_button_style)
                    widget.setIconSize(BUTTON_BAR_ICON_SIZE)
            elif isinstance(item, QWidget):
                self._apply_style_to_widget_tree(item)
                widget_action = self.addWidget(item)
                widget_action.setVisible(True)
                widget_action.setEnabled(item.isEnabled())
                item.show()
                self._injected_widgets.append(item)
                self._action_count += 1

    def clear_actions(self) -> None:
        """Detach module-owned widgets safely and clear all actions and separators."""
        # Detach module-owned widgets BEFORE QToolBar.clear() so QWidgetAction
        # deletion does not destroy caller-owned widgets across module switches.
        for widget in self._injected_widgets:
            if shiboken6.isValid(widget):
                widget.hide()
                widget.setParent(None)

        self._injected_widgets.clear()
        self._registered_actions.clear()
        self._action_count = 0
        self.clear()


ActionButtonBar = SFButtonBar
ModuSlotToolBar = SFButtonBar
