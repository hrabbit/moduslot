"""Reusable opt-in inline help widgets and i18n tooltip helpers for ModuSlot."""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QToolButton, QWidget

from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager, get_icon_manager


def attach_help_tooltip(widget: QWidget, summary: str) -> QWidget:
    """Attach a concise, plain-language tooltip ``summary`` to ``widget``."""
    cleaned = summary.strip()
    if cleaned:
        widget.setToolTip(cleaned)
    return widget


def attach_help_tooltip_key(
    widget: QWidget,
    i18n_key: str,
    default: str,
    *,
    i18n: I18nManager | None = None,
) -> QWidget:
    """Resolve ``i18n_key`` via ``I18nManager`` and attach the translated tooltip to ``widget``."""
    manager = i18n if i18n is not None else get_i18n()
    summary = manager.t(i18n_key, default=default)
    return attach_help_tooltip(widget, summary)


class HelpLinkButton(QToolButton):
    """Compact ``?`` button that shows an inline summary tooltip and opens a Help topic."""

    def __init__(
        self,
        topic_id: str,
        summary: str = "",
        *,
        anchor: str | None = None,
        event_bus: EventBus | None = None,
        icon_manager: IconManager | None = None,
        theme_manager: ThemeManager | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.topic_id = topic_id.strip()
        self.anchor = anchor.strip() if anchor and anchor.strip() else None
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._i18n = i18n if i18n is not None else get_i18n()

        self.setObjectName("HelpLinkButton")
        self.setAutoRaise(True)
        self.setFixedSize(20, 20)
        self.setIconSize(QSize(14, 14))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        tooltip_text = summary.strip() or self._i18n.t(
            "help.open_topic_default",
            default="Open detailed help for this section.",
        )
        self.setToolTip(tooltip_text)
        self.setAccessibleName(tooltip_text)

        self._apply_theme_and_icon()
        self._icon_manager.icons_updated.connect(self._apply_theme_and_icon)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self.clicked.connect(self._on_clicked)

    @property
    def target_reference(self) -> str:
        """Return the ``topic_id`` (with optional ``#anchor``) emitted on click."""
        if self.anchor:
            return f"{self.topic_id}#{self.anchor}"
        return self.topic_id

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        self._apply_theme_and_icon()

    def _apply_theme_and_icon(self) -> None:
        if not shiboken6.isValid(self):
            return
        icon = self._icon_manager.get_icon(
            "help-circle",
            color_token="text-muted",
            size=QSize(14, 14),
        )
        if not icon.isNull():
            self.setIcon(icon)
            self.setText("")
        else:
            self.setText("?")

        card_bg = self._theme_manager.get_color_token("bg-card")
        accent = self._theme_manager.get_color_token("accent-primary")
        text_muted = self._theme_manager.get_color_token("text-muted")
        self.setStyleSheet(
            "QToolButton#HelpLinkButton {"
            "  background: transparent;"
            "  border: 1px solid transparent;"
            "  border-radius: 10px;"
            f"  color: {text_muted};"
            "  padding: 0px;"
            "}"
            "QToolButton#HelpLinkButton:hover {"
            f"  background-color: {card_bg};"
            f"  border: 1px solid {accent};"
            f"  color: {accent};"
            "}"
        )

    def _on_clicked(self) -> None:
        self._event_bus.help_requested.emit(self.target_reference)
