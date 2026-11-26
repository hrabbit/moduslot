"""Backward-compatibility tests for slotforge.ui.widgets.ribbon shim."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QToolButton, QWidget
from pytestqt.qtbot import QtBot

from slotforge.ui.button_bar import SFButtonBar
from slotforge.ui.widgets.ribbon import RIBBON_HEIGHT_PX, ContextualRibbon, QRibbonBar


def test_contextual_ribbon_set_replace_and_clear_actions(qtbot: QtBot) -> None:
    """ContextualRibbon alias maps to SFButtonBar and populates, replaces, and clears actions."""
    assert ContextualRibbon is SFButtonBar
    assert QRibbonBar is SFButtonBar

    ribbon = ContextualRibbon()
    qtbot.addWidget(ribbon)
    ribbon.show()

    assert ribbon.sizeHint().height() == RIBBON_HEIGHT_PX
    assert ribbon.minimumSizeHint().height() == RIBBON_HEIGHT_PX
    assert ribbon.action_count == 0

    triggered: list[bool] = []
    start_action = QAction("Start", ribbon)
    start_action.triggered.connect(lambda: triggered.append(True))
    custom_btn = QPushButton("Reset")

    ribbon.set_actions([start_action, custom_btn])
    assert ribbon.action_count == 2

    start_action.trigger()
    assert triggered == [True]

    # Replacing actions clears old items cleanly
    second_action = QAction("Export", ribbon)
    ribbon.set_actions([second_action])
    assert ribbon.action_count == 1

    # Passing an empty list clears toolbar
    ribbon.set_actions([])
    assert ribbon.action_count == 0

    ribbon.clear_actions()
    assert ribbon.action_count == 0


def test_contextual_ribbon_button_style_switching(qtbot: QtBot) -> None:
    """set_button_style updates all child QToolButtons across icon_text, icon_only, text_only."""
    ribbon = ContextualRibbon()
    qtbot.addWidget(ribbon)

    act_a = QAction("Start", ribbon)
    act_b = QAction("Stop", ribbon)

    group = QWidget()
    group_layout = QHBoxLayout(group)
    nested_btn = QToolButton(group)
    nested_btn.setText("Nested")
    group_layout.addWidget(nested_btn)

    def _action_buttons() -> list[QToolButton]:
        return [
            btn
            for btn in ribbon.findChildren(QToolButton)
            if btn.objectName() != "qt_toolbar_ext_button"
        ]

    ribbon.set_actions([act_a, act_b, group])
    assert ribbon.button_style == "icon_text"
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon

    ribbon.set_button_style("icon_only")
    assert ribbon.button_style == "icon_only"
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly

    ribbon.set_button_style("text_only")
    assert ribbon.button_style == "text_only"
    for btn in _action_buttons():
        assert btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly

    # Newly injected actions inherit the active button style
    act_c = QAction("Reset", ribbon)
    ribbon.set_actions([act_c])
    buttons = [b for b in ribbon.findChildren(QToolButton) if b.defaultAction() is act_c]
    assert len(buttons) == 1
    assert buttons[0].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextOnly

    # Invalid style name falls back safely to default icon_text
    ribbon.set_button_style("unsupported_mode")
    assert ribbon.button_style == "icon_text"
    assert buttons[0].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
