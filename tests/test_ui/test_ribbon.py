"""Unit and UI tests for slotforge.ui.widgets.ribbon."""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

from slotforge.ui.widgets.ribbon import RIBBON_HEIGHT_PX, ContextualRibbon


def test_contextual_ribbon_set_replace_and_clear_actions(qtbot: QtBot) -> None:
    """ContextualRibbon dynamically populates, replaces, and clears QActions and QWidgets."""
    ribbon = ContextualRibbon()
    qtbot.addWidget(ribbon)
    ribbon.show()

    assert ribbon.height() == RIBBON_HEIGHT_PX
    assert ribbon.action_count == 0
    assert ribbon._empty_label.isVisible()

    triggered: list[bool] = []
    start_action = QAction("Start", ribbon)
    start_action.triggered.connect(lambda: triggered.append(True))
    custom_btn = QPushButton("Reset")

    ribbon.set_actions([start_action, custom_btn])
    assert ribbon.action_count == 2
    assert not ribbon._empty_label.isVisible()

    start_action.trigger()
    assert triggered == [True]

    # Replacing actions clears old items cleanly
    second_action = QAction("Export", ribbon)
    ribbon.set_actions([second_action])
    assert ribbon.action_count == 1

    # Passing an empty list restores neutral state
    ribbon.set_actions([])
    assert ribbon.action_count == 0
    assert ribbon._empty_label.isVisible()

    ribbon.clear_actions()
    assert ribbon.action_count == 0
