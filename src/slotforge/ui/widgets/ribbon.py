"""Fixed 76px contextual action ribbon populated by the active BaseView."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QWidget

from slotforge.core.config import DEFAULT_RIBBON_STYLE

RIBBON_HEIGHT_PX = 76
RIBBON_ICON_SIZE = QSize(20, 20)

RIBBON_BUTTON_STYLES: dict[str, Qt.ToolButtonStyle] = {
    "icon_text": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
    "icon_only": Qt.ToolButtonStyle.ToolButtonIconOnly,
    "text_only": Qt.ToolButtonStyle.ToolButtonTextOnly,
}


def _make_separator(parent: QWidget) -> QFrame:
    separator = QFrame(parent)
    separator.setObjectName("ribbon_separator")
    separator.setFrameShape(QFrame.Shape.VLine)
    separator.setFrameShadow(QFrame.Shadow.Plain)
    separator.setFixedWidth(1)
    return separator


class ContextualRibbon(QWidget):
    """76px contextual toolbar ribbon displaying active module actions."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ContextualRibbon")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(RIBBON_HEIGHT_PX)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(12, 8, 12, 8)
        root_layout.setSpacing(10)

        self._actions_container = QWidget(self)
        self._actions_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._actions_layout = QHBoxLayout(self._actions_container)
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)

        self._empty_label = QLabel("No contextual actions", self)
        self._empty_label.setProperty("role", "secondary")

        root_layout.addWidget(self._actions_container)
        root_layout.addWidget(self._empty_label)
        root_layout.addStretch(1)

        self._injected_widgets: list[QWidget] = []
        self._owned_widgets: list[QWidget] = []
        self._button_style_mode: str = DEFAULT_RIBBON_STYLE
        self._qt_button_style: Qt.ToolButtonStyle = RIBBON_BUTTON_STYLES[DEFAULT_RIBBON_STYLE]

    @property
    def action_count(self) -> int:
        """Return the number of active contextual actions currently rendered."""
        return len(self._injected_widgets)

    @property
    def button_style(self) -> str:
        """Return the active ribbon button display mode (icon_text, icon_only, or text_only)."""
        return self._button_style_mode

    def _apply_style_to_buttons(self, root: QWidget) -> None:
        """Apply the active ``ToolButtonStyle`` recursively to all child ``QToolButton``s."""
        if isinstance(root, QToolButton):
            root.setToolButtonStyle(self._qt_button_style)
            root.setIconSize(RIBBON_ICON_SIZE)
        for btn in root.findChildren(QToolButton):
            btn.setToolButtonStyle(self._qt_button_style)
            btn.setIconSize(RIBBON_ICON_SIZE)

    def set_button_style(self, style_mode: str) -> None:
        """Update the ribbon toolbar button display style and apply it to all child buttons."""
        normalized = style_mode.strip().lower()
        if normalized not in RIBBON_BUTTON_STYLES:
            normalized = DEFAULT_RIBBON_STYLE
        self._button_style_mode = normalized
        self._qt_button_style = RIBBON_BUTTON_STYLES[normalized]
        self._apply_style_to_buttons(self)

    def set_actions(self, actions: list[QAction | QWidget]) -> None:
        """Clear existing ribbon controls and populate them with ``actions``."""
        self.clear_actions()
        if not actions:
            return

        self._empty_label.hide()
        for idx, item in enumerate(actions):
            if idx > 0:
                sep = _make_separator(self._actions_container)
                self._actions_layout.addWidget(sep)
                self._owned_widgets.append(sep)

            if isinstance(item, QAction):
                btn = QToolButton(self._actions_container)
                btn.setDefaultAction(item)
                btn.setToolButtonStyle(self._qt_button_style)
                btn.setIconSize(RIBBON_ICON_SIZE)
                self._actions_layout.addWidget(btn)
                self._injected_widgets.append(btn)
                self._owned_widgets.append(btn)
            else:
                item.setParent(self._actions_container)
                self._apply_style_to_buttons(item)
                self._actions_layout.addWidget(item)
                item.show()
                self._injected_widgets.append(item)

    def clear_actions(self) -> None:
        """Remove all contextual actions and restore the neutral empty ribbon state."""
        while self._actions_layout.count():
            layout_item = self._actions_layout.takeAt(0)
            widget = layout_item.widget()
            if widget is not None:
                widget.setParent(None)

        for owned in self._owned_widgets:
            owned.deleteLater()

        self._owned_widgets.clear()
        self._injected_widgets.clear()
        self._empty_label.show()


QRibbonBar = ContextualRibbon
