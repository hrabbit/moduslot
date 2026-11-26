"""Non-blocking top-right floating toast notification overlay."""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.services.event_bus import EventBus, get_event_bus

DEFAULT_TOAST_DURATION_MS = 3500
TOAST_WIDTH_PX = 320
OVERLAY_MARGIN_X_PX = 20
OVERLAY_MARGIN_Y_PX = 60
OVERLAY_MARGIN_PX = OVERLAY_MARGIN_X_PX
TOAST_STACK_GAP_PX = 8
SLIDE_IN_OFFSET_PX = 28
ANIMATION_DURATION_MS = 180

_LEVEL_TOKEN_KEYS: dict[str, str] = {
    "success": "accent_success",
    "warning": "accent_warning",
    "error": "accent_danger",
    "danger": "accent_danger",
    "info": "border_focused",
}

_LEVEL_SYMBOLS: dict[str, str] = {
    "success": "✓",
    "warning": "▲",
    "error": "✕",
    "danger": "✕",
    "info": "ℹ",
}


class ToastNotification(QFrame):
    """Single theme-aware toast card with fade-in and slide-in animations."""

    def __init__(
        self,
        title: str,
        message: str,
        level: str = "info",
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        normalized = level.strip().lower()
        self.level = normalized if normalized in _LEVEL_TOKEN_KEYS else "info"
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()

        self.setObjectName("ToastNotification")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(TOAST_WIDTH_PX)

        outer_layout = QHBoxLayout(self)
        outer_layout.setContentsMargins(12, 10, 12, 10)
        outer_layout.setSpacing(10)

        self.icon_label = QLabel(_LEVEL_SYMBOLS[self.level], self)
        self.icon_label.setObjectName("ToastSeverityIcon")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.icon_label.setFixedWidth(18)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(3)

        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("ToastTitle")
        self.message_label = QLabel(message, self)
        self.message_label.setObjectName("ToastMessage")
        self.message_label.setWordWrap(True)

        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.message_label)

        outer_layout.addWidget(self.icon_label)
        outer_layout.addLayout(text_layout, 1)

        self.apply_theme()
        self.adjustSize()

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_in = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_in.setDuration(ANIMATION_DURATION_MS)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_in.start()

        self._pos_anim: QPropertyAnimation | None = None

    def apply_theme(self, tokens: dict[str, str] | None = None) -> None:
        """Apply active ``ThemeManager`` card, border, text, and severity accent tokens."""
        resolved = tokens if tokens is not None else self._theme_manager.get_tokens()
        bg_card = resolved["bg_card"]
        border_subtle = resolved["border_subtle"]
        text_primary = resolved["text_primary"]
        text_secondary = resolved["text_secondary"]
        accent_color = resolved[_LEVEL_TOKEN_KEYS[self.level]]

        self.setStyleSheet(
            "QFrame#ToastNotification {"
            f"  background-color: {bg_card};"
            f"  border: 1px solid {border_subtle};"
            f"  border-left: 4px solid {accent_color};"
            "  border-radius: 6px;"
            "}"
        )
        self.icon_label.setStyleSheet(
            f"color: {accent_color}; font-size: 14px; font-weight: 700; "
            "background-color: transparent;"
        )
        self.title_label.setStyleSheet(
            f"color: {text_primary}; font-weight: 600; background-color: transparent;"
        )
        self.message_label.setStyleSheet(f"color: {text_secondary}; background-color: transparent;")

    def animate_to(self, target: QPoint, *, start: QPoint | None = None) -> None:
        """Animate the toast smoothly to ``target`` within the overlay container."""
        if self._pos_anim is not None:
            self._pos_anim.stop()
            self._pos_anim.deleteLater()
            self._pos_anim = None

        origin = start if start is not None else self.pos()
        if origin == target:
            self.move(target)
            return

        self.move(origin)
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(ANIMATION_DURATION_MS)
        anim.setStartValue(origin)
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._pos_anim = anim
        anim.start()


class ToastManager(QWidget):
    """Floating top-right toast notification container bound to EventBus."""

    def __init__(
        self,
        parent: QWidget | None = None,
        event_bus: EventBus | None = None,
        theme_manager: ThemeManager | None = None,
        default_duration_ms: int = DEFAULT_TOAST_DURATION_MS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ToastManager")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._default_duration_ms = default_duration_ms
        self._active_toasts: list[ToastNotification] = []
        self._timers: dict[ToastNotification, QTimer] = {}

        self._event_bus.toast_requested.connect(self.show_toast)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self.hide()

    @property
    def active_count(self) -> int:
        """Return the number of currently visible toasts."""
        return len(self._active_toasts)

    @property
    def active_toasts(self) -> list[ToastNotification]:
        """Return a snapshot of active toast widgets."""
        return list(self._active_toasts)

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        if not shiboken6.isValid(self):
            return
        tokens = self._theme_manager.get_tokens()
        for toast in list(self._active_toasts):
            if shiboken6.isValid(toast):
                toast.apply_theme(tokens)

    def _compute_top_margin(self, parent: QWidget) -> int:
        """Compute top clearance so toasts sit below the menu bar and top button bar."""
        top_offset = 0
        menu_bar_getter = getattr(parent, "menuBar", None)
        if callable(menu_bar_getter):
            bar = menu_bar_getter()
            if isinstance(bar, QWidget) and bar.isVisible():
                top_offset += bar.height()
        button_bar = getattr(parent, "button_bar", None)
        if isinstance(button_bar, QWidget) and button_bar.isVisible():
            top_offset += button_bar.height()
        if top_offset > 0:
            return top_offset + 12
        return OVERLAY_MARGIN_Y_PX

    def show_toast(
        self,
        title: str,
        message: str,
        level: str = "info",
        duration_ms: int | None = None,
    ) -> ToastNotification:
        """Display a new floating toast in the top-right stack and schedule auto-dismissal."""
        toast = ToastNotification(
            title=title,
            message=message,
            level=level,
            theme_manager=self._theme_manager,
            parent=self,
        )
        toast.show()
        self._active_toasts.append(toast)

        timeout_ms = self._default_duration_ms if duration_ms is None else duration_ms
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(lambda t=toast: self.dismiss_toast(t))
        self._timers[toast] = timer
        timer.start()

        self.show()
        self.reposition(animate=True, slide_in_toast=toast)
        self.raise_()
        return toast

    def dismiss_toast(self, toast: ToastNotification) -> None:
        """Remove and clean up a specific toast notification and smoothly restack."""
        if toast not in self._active_toasts:
            return

        self._active_toasts.remove(toast)
        timer = self._timers.pop(toast, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

        toast.hide()
        toast.setParent(None)
        toast.deleteLater()

        if not self._active_toasts:
            self.hide()
        else:
            self.reposition(animate=True)

    def reposition(
        self,
        *,
        animate: bool = False,
        slide_in_toast: ToastNotification | None = None,
    ) -> None:
        """Anchor the toast stack to the top-right corner of the parent widget."""
        targets: list[tuple[ToastNotification, QPoint]] = []
        y_cursor = 0
        for toast in self._active_toasts:
            toast.adjustSize()
            targets.append((toast, QPoint(0, y_cursor)))
            y_cursor += toast.height() + TOAST_STACK_GAP_PX

        total_height = max(0, y_cursor - TOAST_STACK_GAP_PX) if targets else 0
        self.resize(TOAST_WIDTH_PX, total_height)

        parent = self.parentWidget()
        if parent is not None:
            x = max(0, parent.width() - TOAST_WIDTH_PX - OVERLAY_MARGIN_X_PX)
            y = self._compute_top_margin(parent)
            self.move(x, y)

        for toast, target in targets:
            if toast is slide_in_toast and animate:
                toast.animate_to(target, start=QPoint(SLIDE_IN_OFFSET_PX, target.y()))
            elif animate:
                toast.animate_to(target)
            else:
                toast.move(target)
