"""Non-blocking bottom-right floating toast notification overlay."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from slotforge.services.event_bus import EventBus, get_event_bus

DEFAULT_TOAST_DURATION_MS = 4000
TOAST_WIDTH_PX = 320
OVERLAY_MARGIN_PX = 16

_LEVEL_BORDER_COLORS: dict[str, str] = {
    "success": "#10B981",
    "warning": "#F59E0B",
    "error": "#EF4444",
    "info": "#38BDF8",
}


class ToastNotification(QFrame):
    """Single styled toast card with fade-in animation and auto-dismiss timer."""

    def __init__(
        self,
        title: str,
        message: str,
        level: str = "info",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.level = level.lower() if level.lower() in _LEVEL_BORDER_COLORS else "info"
        border_color = _LEVEL_BORDER_COLORS[self.level]

        self.setObjectName("ToastNotification")
        self.setFixedWidth(TOAST_WIDTH_PX)
        self.setStyleSheet(
            "QFrame#ToastNotification {"
            "  background-color: #1F2937;"
            f"  border: 1px solid #374151;"
            f"  border-left: 4px solid {border_color};"
            "  border-radius: 6px;"
            "}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        self.title_label = QLabel(title, self)
        self.title_label.setStyleSheet(
            "color: #F9FAFB; font-weight: 600; background-color: transparent;"
        )
        self.message_label = QLabel(message, self)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("color: #9CA3AF; background-color: transparent;")

        layout.addWidget(self.title_label)
        layout.addWidget(self.message_label)

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_in = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_in.setDuration(150)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_in.start()


class ToastManager(QWidget):
    """Floating bottom-right toast notification container bound to EventBus."""

    def __init__(
        self,
        parent: QWidget | None = None,
        event_bus: EventBus | None = None,
        default_duration_ms: int = DEFAULT_TOAST_DURATION_MS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ToastManager")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._default_duration_ms = default_duration_ms
        self._active_toasts: list[ToastNotification] = []
        self._timers: dict[ToastNotification, QTimer] = {}

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)

        self._event_bus.toast_requested.connect(self.show_toast)
        self.hide()

    @property
    def active_count(self) -> int:
        """Return the number of currently visible toasts."""
        return len(self._active_toasts)

    @property
    def active_toasts(self) -> list[ToastNotification]:
        """Return a snapshot of active toast widgets."""
        return list(self._active_toasts)

    def show_toast(
        self,
        title: str,
        message: str,
        level: str = "info",
        duration_ms: int | None = None,
    ) -> ToastNotification:
        """Display a new floating toast and schedule its auto-dismissal."""
        toast = ToastNotification(title=title, message=message, level=level, parent=self)
        self._active_toasts.append(toast)
        self._layout.addWidget(toast)

        timeout_ms = self._default_duration_ms if duration_ms is None else duration_ms
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(lambda t=toast: self.dismiss_toast(t))
        self._timers[toast] = timer
        timer.start()

        self.show()
        self.reposition()
        self.raise_()
        return toast

    def dismiss_toast(self, toast: ToastNotification) -> None:
        """Remove and clean up a specific toast notification."""
        if toast not in self._active_toasts:
            return

        self._active_toasts.remove(toast)
        timer = self._timers.pop(toast, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

        self._layout.removeWidget(toast)
        toast.setParent(None)
        toast.deleteLater()

        if not self._active_toasts:
            self.hide()
        else:
            self.reposition()

    def reposition(self) -> None:
        """Anchor the toast stack to the bottom-right corner of the parent widget."""
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            x = max(0, parent.width() - self.width() - OVERLAY_MARGIN_PX)
            y = max(0, parent.height() - self.height() - OVERLAY_MARGIN_PX)
            self.move(x, y)
