"""Native single-row QToolBar button bar populated by the active SlotForge module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, override

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QToolBar, QToolButton, QWidget

from slotforge.core.config import DEFAULT_RIBBON_STYLE
from slotforge.ui.icons import IconManager, get_icon_manager

BUTTON_BAR_HEIGHT_PX = 38
BUTTON_BAR_ICON_SIZE = QSize(18, 18)

TOOLBAR_BUTTON_STYLES: dict[str, Qt.ToolButtonStyle] = {
    "icon_text": Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
    "icon_only": Qt.ToolButtonStyle.ToolButtonIconOnly,
    "text_only": Qt.ToolButtonStyle.ToolButtonTextOnly,
}

_QT_STYLE_TO_MODE: dict[Qt.ToolButtonStyle, str] = {
    Qt.ToolButtonStyle.ToolButtonTextBesideIcon: "icon_text",
    Qt.ToolButtonStyle.ToolButtonTextUnderIcon: "icon_text",
    Qt.ToolButtonStyle.ToolButtonIconOnly: "icon_only",
    Qt.ToolButtonStyle.ToolButtonTextOnly: "text_only",
}


def make_toolbar_separator(parent: QWidget | None = None) -> QAction:
    """Create a separator ``QAction`` suitable for ``get_toolbar_actions()``."""
    separator = QAction(parent)
    separator.setSeparator(True)
    return separator


class SFButtonBar(QToolBar):
    """Sleek single-row native ``QToolBar`` action bar spanning the top of ``MainWindow``."""

    def __init__(
        self,
        parent: QWidget | None = None,
        icon_manager: IconManager | None = None,
    ) -> None:
        super().__init__("Action Toolbar", parent)
        self.setObjectName("SFButtonBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMovable(False)
        self.setFloatable(False)
        self.setFixedHeight(BUTTON_BAR_HEIGHT_PX)
        self.setIconSize(BUTTON_BAR_ICON_SIZE)

        self._icon_manager: IconManager = (
            icon_manager if icon_manager is not None else get_icon_manager()
        )
        self._button_style_mode: str = DEFAULT_RIBBON_STYLE
        self._qt_button_style: Qt.ToolButtonStyle = TOOLBAR_BUTTON_STYLES[DEFAULT_RIBBON_STYLE]
        self.setToolButtonStyle(self._qt_button_style)

        self._registered_actions: list[QAction] = []
        self._injected_widgets: list[QWidget] = []
        self._action_count: int = 0

        self._icon_manager.icons_updated.connect(self.refresh_icons)

    @override
    def sizeHint(self) -> QSize:
        """Enforce a consistent single-row toolbar height regardless of action count."""
        base = super().sizeHint()
        return QSize(base.width(), BUTTON_BAR_HEIGHT_PX)

    @override
    def minimumSizeHint(self) -> QSize:
        """Enforce the single-row height as the minimum vertical size hint."""
        base = super().minimumSizeHint()
        return QSize(base.width(), BUTTON_BAR_HEIGHT_PX)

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
                self.addWidget(item)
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
