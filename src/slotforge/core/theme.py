"""Theme manager and dynamic QSS styling subsystem for SlotForge."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from slotforge.core import paths
from slotforge.core.logger import get_logger

_logger = get_logger("core.theme")

DEFAULT_THEME = "Modern Dark"

_THEME_TOKENS: dict[str, dict[str, str]] = {
    "Modern Dark": {
        "bg_canvas": "#0B0F19",
        "bg_surface": "#111827",
        "bg_card": "#1F2937",
        "border_subtle": "#374151",
        "border_focused": "#38BDF8",
        "text_primary": "#F9FAFB",
        "text_secondary": "#9CA3AF",
        "accent_electric": "#0284C7",
        "accent_success": "#10B981",
        "accent_warning": "#F59E0B",
        "accent_danger": "#EF4444",
    },
    "Modern Light": {
        "bg_canvas": "#F8FAFC",
        "bg_surface": "#FFFFFF",
        "bg_card": "#F1F5F9",
        "border_subtle": "#CBD5E1",
        "border_focused": "#0284C7",
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "accent_electric": "#0284C7",
        "accent_success": "#059669",
        "accent_warning": "#D97706",
        "accent_danger": "#DC2626",
    },
    "High Contrast": {
        "bg_canvas": "#000000",
        "bg_surface": "#000000",
        "bg_card": "#0A0A0A",
        "border_subtle": "#FFFFFF",
        "border_focused": "#00FFFF",
        "text_primary": "#FFFFFF",
        "text_secondary": "#00FFFF",
        "accent_electric": "#00FFFF",
        "accent_success": "#00FF00",
        "accent_warning": "#FFFF00",
        "accent_danger": "#FF0000",
    },
}

_QSS_TEMPLATE = """/* SlotForge Theme: {name} */
QMainWindow, QDialog {{
    background-color: {bg_canvas};
    color: {text_primary};
}}

QWidget {{
    background-color: {bg_surface};
    color: {text_primary};
}}

QFrame {{
    background-color: {bg_card};
    border: 1px solid {border_subtle};
    border-radius: 6px;
}}

QGroupBox {{
    border: 1px solid {border_subtle};
    border-radius: 6px;
    margin-top: 18px;
    padding-top: 12px;
    background-color: {bg_surface};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {text_primary};
    font-weight: 600;
    background-color: {bg_surface};
}}

QLabel {{
    background-color: transparent;
    color: {text_primary};
}}

QLabel[role="secondary"] {{
    color: {text_secondary};
}}

QPushButton {{
    background-color: {bg_card};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: 4px;
    padding: 6px 12px;
}}

QPushButton:hover {{
    border-color: {border_focused};
}}

QPushButton[accent="primary"] {{
    background-color: {accent_electric};
    border-color: {border_focused};
    color: #FFFFFF;
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: {bg_card};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: 4px;
    padding: 4px 8px;
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {border_focused};
}}

QLineEdit:disabled {{
    background-color: {bg_surface};
    color: {text_secondary};
}}

QStatusBar {{
    background-color: {bg_surface};
    color: {text_secondary};
    border-top: 1px solid {border_subtle};
}}

QDockWidget {{
    background-color: {bg_surface};
    color: {text_primary};
    border-left: 1px solid {border_subtle};
}}

QDockWidget::title {{
    background-color: {bg_card};
    color: {text_primary};
    text-align: left;
    padding: 5px 10px;
    min-height: 20px;
    max-height: 30px;
    font-weight: 600;
    border-bottom: 1px solid {border_subtle};
}}

QDockWidget::close-button, QDockWidget::float-button {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 2px;
    subcontrol-origin: padding;
}}

QDockWidget::close-button:hover, QDockWidget::float-button:hover {{
    background-color: {bg_surface};
    border-color: {border_focused};
}}

QScrollArea {{
    background-color: {bg_surface};
    border: none;
}}

QTableWidget, QTreeWidget {{
    background-color: {bg_surface};
    alternate-background-color: {bg_card};
    color: {text_primary};
    gridline-color: {border_subtle};
    border: 1px solid {border_subtle};
    selection-background-color: {accent_electric};
    selection-color: #FFFFFF;
}}

QHeaderView::section {{
    background-color: {bg_card};
    color: {text_secondary};
    border: 1px solid {border_subtle};
    padding: 4px 6px;
    font-weight: 600;
}}

QWidget[status="success"] {{
    color: {accent_success};
}}

QWidget[status="warning"] {{
    color: {accent_warning};
}}

QWidget[status="danger"] {{
    color: {accent_danger};
}}
"""


def _render_builtin_qss(theme_name: str) -> str:
    """Render a built-in theme's QSS stylesheet from its design tokens."""
    tokens = _THEME_TOKENS[theme_name]
    return _QSS_TEMPLATE.format(name=theme_name, **tokens)


class ThemeManager(QObject):
    """Manages built-in and user-defined QSS themes with live application switching."""

    theme_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current_theme: str = DEFAULT_THEME

    @property
    def current_theme(self) -> str:
        """Return the name of the currently active theme."""
        return self._current_theme

    def get_tokens(self, theme_name: str | None = None) -> dict[str, str]:
        """Return a copy of the design token dictionary for ``theme_name`` or active theme."""
        name = theme_name if theme_name is not None else self._current_theme
        if name in _THEME_TOKENS:
            return dict(_THEME_TOKENS[name])
        return dict(_THEME_TOKENS[DEFAULT_THEME])

    def get_available_themes(self) -> list[str]:
        """Return built-in theme names combined with discovered user ``.qss`` themes."""
        themes = list(_THEME_TOKENS.keys())
        themes_dir = paths.get_themes_dir()
        if themes_dir.is_dir():
            for qss_file in sorted(themes_dir.glob("*.qss")):
                if qss_file.is_file() and qss_file.stem not in themes:
                    themes.append(qss_file.stem)
        return themes

    def load_theme_qss(self, theme_name: str) -> str:
        """Return the QSS stylesheet text for ``theme_name`` or raise ``ValueError``."""
        if theme_name in _THEME_TOKENS:
            return _render_builtin_qss(theme_name)

        custom_path = paths.get_themes_dir() / f"{theme_name}.qss"
        if custom_path.is_file():
            return custom_path.read_text(encoding="utf-8")

        msg = f"Unknown theme: {theme_name!r}"
        _logger.warning(msg)
        raise ValueError(msg)

    def apply_theme(self, theme_name: str, app: QApplication | None = None) -> bool:
        """Apply ``theme_name`` to ``app`` (or active QApplication) and emit ``theme_changed``."""
        try:
            qss = self.load_theme_qss(theme_name)
        except ValueError:
            return False

        target_app = app if app is not None else QApplication.instance()
        if not isinstance(target_app, QApplication):
            _logger.warning("Cannot apply theme %r: no active QApplication instance.", theme_name)
            return False

        target_app.setStyleSheet(qss)
        self._current_theme = theme_name
        self.theme_changed.emit(theme_name)
        return True


_theme_lock = threading.Lock()
_theme_manager_instance: ThemeManager | None = None


def get_theme_manager() -> ThemeManager:
    """Return the process-wide ``ThemeManager`` singleton."""
    global _theme_manager_instance
    with _theme_lock:
        if _theme_manager_instance is None:
            _theme_manager_instance = ThemeManager()
        return _theme_manager_instance


def reset_theme_manager() -> None:
    """Reset the global ``ThemeManager`` singleton (primarily for testing)."""
    global _theme_manager_instance
    with _theme_lock:
        _theme_manager_instance = None
