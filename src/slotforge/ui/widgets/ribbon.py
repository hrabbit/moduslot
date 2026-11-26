"""Backward-compatible re-export shim for the refactored native SFButtonBar."""

from __future__ import annotations

from slotforge.ui.button_bar import (
    BUTTON_BAR_HEIGHT_PX,
    BUTTON_BAR_ICON_SIZE,
    TOOLBAR_BUTTON_STYLES,
    ActionButtonBar,
    SFButtonBar,
    make_toolbar_separator,
)

RIBBON_HEIGHT_PX = BUTTON_BAR_HEIGHT_PX
RIBBON_ICON_SIZE = BUTTON_BAR_ICON_SIZE
RIBBON_BUTTON_STYLES = TOOLBAR_BUTTON_STYLES

ContextualRibbon = SFButtonBar
QRibbonBar = SFButtonBar

__all__ = [
    "ActionButtonBar",
    "BUTTON_BAR_HEIGHT_PX",
    "BUTTON_BAR_ICON_SIZE",
    "ContextualRibbon",
    "QRibbonBar",
    "RIBBON_BUTTON_STYLES",
    "RIBBON_HEIGHT_PX",
    "RIBBON_ICON_SIZE",
    "SFButtonBar",
    "TOOLBAR_BUTTON_STYLES",
    "make_toolbar_separator",
]
