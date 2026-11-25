"""Fixed 76px contextual action ribbon populated by the active BaseView."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QWidget

RIBBON_HEIGHT_PX = 76


def _make_separator(parent: QWidget) -> QFrame:
    separator = QFrame(parent)
    separator.setFrameShape(QFrame.Shape.VLine)
    separator.setFrameShadow(QFrame.Shadow.Plain)
    separator.setFixedWidth(1)
    separator.setStyleSheet("background-color: #374151;")
    return separator


class ContextualRibbon(QWidget):
    """76px contextual toolbar ribbon displaying active module actions."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ContextualRibbon")
        self.setFixedHeight(RIBBON_HEIGHT_PX)
        self.setStyleSheet(
            "QWidget#ContextualRibbon {"
            "  background-color: #111827;"
            "  border-bottom: 1px solid #374151;"
            "}"
        )

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(12, 8, 12, 8)
        root_layout.setSpacing(10)

        self._actions_container = QWidget(self)
        self._actions_layout = QHBoxLayout(self._actions_container)
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)

        self._empty_label = QLabel("No contextual actions", self)
        self._empty_label.setStyleSheet("color: #9CA3AF; background-color: transparent;")

        root_layout.addWidget(self._actions_container)
        root_layout.addWidget(self._empty_label)
        root_layout.addStretch(1)

        self._injected_widgets: list[QWidget] = []
        self._owned_widgets: list[QWidget] = []

    @property
    def action_count(self) -> int:
        """Return the number of active contextual actions currently rendered."""
        return len(self._injected_widgets)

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
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                self._actions_layout.addWidget(btn)
                self._injected_widgets.append(btn)
                self._owned_widgets.append(btn)
            else:
                item.setParent(self._actions_container)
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
