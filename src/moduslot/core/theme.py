"""Decoupled two-tier theme engine, palette manager, and OS mode detection for ModuSlot."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from moduslot.core import paths
from moduslot.core.logger import get_logger

_logger = get_logger("core.theme")

DEFAULT_STYLE = "Modern"
DEFAULT_COLOR_MODE = "System"
DEFAULT_THEME = "Modern Dark"

SYSTEM_COLOR_MODE = "System"

_BUILTIN_COLOR_PALETTES: dict[str, dict[str, str]] = {
    "Dark": {
        "bg_canvas": "#0B0F19",
        "bg_surface": "#111827",
        "bg_card": "#1F2937",
        "border_subtle": "#1F2937",
        "border_input": "#374151",
        "border_focused": "#38BDF8",
        "text_primary": "#F9FAFB",
        "text_secondary": "#9CA3AF",
        "accent_electric": "#0284C7",
        "accent_success": "#10B981",
        "accent_warning": "#F59E0B",
        "accent_danger": "#EF4444",
    },
    "Light": {
        "bg_canvas": "#F3F4F6",
        "bg_surface": "#F9FAFB",
        "bg_card": "#FFFFFF",
        "border_subtle": "#E5E7EB",
        "border_input": "#D1D5DB",
        "border_focused": "#0284C7",
        "text_primary": "#111827",
        "text_secondary": "#4B5563",
        "accent_electric": "#0284C7",
        "accent_success": "#059669",
        "accent_warning": "#D97706",
        "accent_danger": "#DC2626",
    },
    "High Contrast": {
        "bg_canvas": "#000000",
        "bg_surface": "#000000",
        "bg_card": "#121212",
        "border_subtle": "#FFFFFF",
        "border_input": "#FFFFFF",
        "border_focused": "#00FFFF",
        "text_primary": "#FFFFFF",
        "text_secondary": "#E0E0E0",
        "accent_electric": "#00FFFF",
        "accent_success": "#00FF00",
        "accent_warning": "#FFFF00",
        "accent_danger": "#FF0000",
    },
    "Nordic Frost": {
        "bg_canvas": "#242933",
        "bg_surface": "#2E3440",
        "bg_card": "#3B4252",
        "border_subtle": "#4C566A",
        "border_input": "#4C566A",
        "border_focused": "#88C0D0",
        "text_primary": "#ECEFF4",
        "text_secondary": "#D8DEE9",
        "accent_electric": "#81A1C1",
        "accent_success": "#A3BE8C",
        "accent_warning": "#EBCB8B",
        "accent_danger": "#BF616A",
    },
    "Cyberpunk Neon": {
        "bg_canvas": "#0A0A12",
        "bg_surface": "#121124",
        "bg_card": "#1E1B38",
        "border_subtle": "#2D2854",
        "border_input": "#2D2854",
        "border_focused": "#00F0FF",
        "text_primary": "#F0F0FF",
        "text_secondary": "#9D98D1",
        "accent_electric": "#FF007F",
        "accent_success": "#00FFA3",
        "accent_warning": "#FFE600",
        "accent_danger": "#FF2A6D",
    },
}

_LEGACY_THEME_MAP: dict[str, tuple[str, str]] = {
    "Modern Dark": ("Modern", "Dark"),
    "Modern Light": ("Modern", "Light"),
    "High Contrast": ("Modern", "High Contrast"),
}

_TOKEN_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_-]+)\s*\}\}")
_CHECKMARK_ICON_PATH = (
    Path(__file__).resolve().parent.parent / "ui" / "assets" / "icons" / "checkmark.svg"
).as_posix()

_MODERN_QSS_TEMPLATE = """/* ModuSlot Theme: {{style}} ({{color_mode}}) */
QMainWindow, QDialog {
    background-color: {{bg_canvas}};
    color: {{text_primary}};
}

QDialog#ModuSlotPreferencesDialog {
    background-color: {{bg_surface}};
    color: {{text_primary}};
}

QListWidget#pref_nav_list {
    background-color: {{bg_canvas}};
    border: none;
    border-right: 1px solid {{border_subtle}};
    outline: none;
    padding: 12px 8px;
}

QListWidget#pref_nav_list::item {
    height: 38px;
    padding: 8px 12px;
    margin: 2px 4px;
    border-radius: 6px;
    color: {{text_secondary}};
    font-weight: 500;
}

QListWidget#pref_nav_list::item:hover {
    background-color: {{bg_card}};
    color: {{text_primary}};
}

QListWidget#pref_nav_list::item:selected {
    background-color: {{accent_electric}};
    color: #FFFFFF;
}

QWidget#pref_nav_separator_container {
    background-color: transparent;
}

QFrame#pref_nav_separator {
    background-color: {{border_subtle}};
    color: {{border_subtle}};
    max-height: 1px;
    border: none;
}

QTabWidget::pane {
    background-color: {{bg_surface}};
    border: 1px solid {{border_subtle}};
    border-radius: 4px;
    top: -1px;
}

QTabBar::tab {
    background-color: {{bg_canvas}};
    color: {{text_secondary}};
    border: 1px solid {{border_subtle}};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 6px 14px;
    margin-right: 2px;
}

QTabBar::tab:selected {
    background-color: {{bg_surface}};
    color: {{text_primary}};
    border-color: {{border_subtle}};
    font-weight: 600;
}

QTabBar::tab:hover:!selected {
    background-color: {{bg_card}};
    color: {{text_primary}};
}

QMenuBar {
    background-color: {{bg_canvas}};
    color: {{text_primary}};
    border-bottom: 1px solid {{border_subtle}};
}

QMenuBar::item {
    background-color: transparent;
    color: {{text_primary}};
    padding: 4px 10px;
}

QMenuBar::item:selected, QMenuBar::item:pressed {
    background-color: {{bg_card}};
    color: {{text_primary}};
}

QMenu {
    background-color: {{bg_surface}};
    color: {{text_primary}};
    border: 1px solid {{border_subtle}};
    border-radius: 6px;
    padding: 4px;
}

QMenu::item {
    background-color: transparent;
    color: {{text_primary}};
    padding: 6px 28px 6px 32px;
    margin: 1px 4px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: {{bg_card}};
    color: {{text_primary}};
}

QMenu::item:disabled {
    color: {{text_secondary}};
}

QMenu::icon {
    position: absolute;
    left: 8px;
    top: 6px;
    width: 16px;
    height: 16px;
}

QMenu::indicator {
    position: absolute;
    left: 8px;
    top: 6px;
    width: 16px;
    height: 16px;
    border: 1px solid {{border_input}};
    border-radius: 3px;
    background-color: transparent;
}

QMenu::indicator:checked {
    background-color: {{accent_electric}};
    border-color: {{accent_electric}};
    image: url("{{checkmark_icon}}");
}

QMenu::indicator:non-exclusive:unchecked {
    background-color: transparent;
    border: 1px solid {{border_input}};
}

QMenu::separator {
    height: 1px;
    background-color: {{border_subtle}};
    margin: 4px 8px;
}

QWidget {
    background-color: {{bg_surface}};
    color: {{text_primary}};
}

QFrame {
    background-color: {{bg_card}};
    border: none;
    border-radius: 6px;
}

QFrame#ribbon_separator {
    background-color: {{border_subtle}};
    border-radius: 0px;
}

QWidget#NavSidebar {
    background-color: {{bg_surface}};
    border-right: 1px solid {{border_subtle}};
    border-top: none;
    border-bottom: none;
    border-left: none;
}

QToolBar, QToolBar#SFButtonBar {
    background-color: {{bg_surface}};
    border-bottom: 1px solid {{border_subtle}};
    border-top: none;
    border-left: none;
    border-right: none;
    min-height: 38px;
    max-height: 38px;
    spacing: 4px;
    padding: 2px 8px;
}

QToolBar#SFButtonBar::separator {
    background-color: {{border_subtle}};
    width: 1px;
    margin: 6px 4px;
}

QToolBar#SFButtonBar QToolButton {
    background-color: transparent;
    color: {{text_primary}};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 4px 8px;
}

QToolBar#SFButtonBar QToolButton:hover {
    background-color: {{bg_card}};
    border-color: {{border_focused}};
}

QToolBar#SFButtonBar QToolButton:checked {
    background-color: {{accent_electric}};
    border-color: {{border_focused}};
    color: #FFFFFF;
}

QWidget#SFSegmentedButtonGroup {
    background-color: transparent;
    border: none;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton,
QWidget#SFSegmentedButtonGroup QToolButton {
    background-color: transparent;
    color: {{text_primary}};
    border: 1px solid {{border_input}};
    border-radius: 0px;
    padding: 4px 10px;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="left"],
QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="left"] {
    border-top-left-radius: 4px;
    border-bottom-left-radius: 4px;
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="middle"],
QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="middle"] {
    border-radius: 0px;
    border-left: none;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="right"],
QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="right"] {
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
    border-left: none;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="only"],
QWidget#SFSegmentedButtonGroup QToolButton[segmentPosition="only"] {
    border-radius: 4px;
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton:hover,
QWidget#SFSegmentedButtonGroup QToolButton:hover {
    background-color: {{bg_card}};
    border-color: {{border_focused}};
}

QToolBar#SFButtonBar QWidget#SFSegmentedButtonGroup QToolButton:checked,
QWidget#SFSegmentedButtonGroup QToolButton:checked {
    background-color: {{bg_card}};
    border-color: {{border_focused}};
    color: {{accent_electric}};
    font-weight: 600;
}

QGroupBox {
    border: none;
    margin-top: 18px;
    padding-top: 12px;
    background-color: transparent;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 0px;
    padding: 0px 0px 4px 0px;
    color: {{text_secondary}};
    font-weight: 600;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    border-bottom: 1px solid {{border_subtle}};
    background-color: transparent;
}

QLabel {
    background-color: transparent;
    color: {{text_primary}};
}

QLabel[role="secondary"] {
    color: {{text_secondary}};
}

QPushButton, QToolButton {
    background-color: {{bg_card}};
    color: {{text_primary}};
    border: 1px solid {{border_subtle}};
    border-radius: 4px;
    padding: 4px 10px;
}

QPushButton:hover, QToolButton:hover {
    background-color: {{bg_surface}};
    border-color: {{border_focused}};
}

QPushButton:checked, QToolButton:checked {
    background-color: {{accent_electric}};
    border-color: {{border_focused}};
    color: #FFFFFF;
}

QPushButton[accent="primary"] {
    background-color: {{accent_electric}};
    border-color: {{border_focused}};
    color: #FFFFFF;
}

QCheckBox {
    background-color: transparent;
    color: {{text_primary}};
    spacing: 8px;
}

QCheckBox:disabled {
    color: {{text_secondary}};
}

QCheckBox::indicator,
QGroupBox::indicator,
QListWidget::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid {{border_input}};
    border-radius: 3px;
    background-color: transparent;
}

QCheckBox::indicator:hover,
QGroupBox::indicator:hover,
QListWidget::indicator:hover {
    border-color: {{border_focused}};
}

QCheckBox::indicator:checked,
QGroupBox::indicator:checked,
QListWidget::indicator:checked {
    background-color: {{accent_electric}};
    border-color: {{accent_electric}};
    image: url("{{checkmark_icon}}");
}

QCheckBox::indicator:disabled,
QGroupBox::indicator:disabled,
QListWidget::indicator:disabled {
    background-color: {{bg_canvas}};
    border-color: {{border_subtle}};
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: {{bg_card}};
    color: {{text_primary}};
    border: 1px solid {{border_input}};
    border-radius: 4px;
    padding: 4px 8px;
}

QComboBox QAbstractItemView {
    background-color: {{bg_card}};
    color: {{text_primary}};
    border: 1px solid {{border_input}};
    selection-background-color: {{accent_electric}};
    selection-color: #FFFFFF;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid {{border_focused}};
}

QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {
    background-color: {{bg_canvas}};
    color: {{text_secondary}};
    border-color: {{border_subtle}};
}

QListWidget#modules_order_list {
    background-color: {{bg_card}};
    color: {{text_primary}};
    border: 1px solid {{border_input}};
    border-radius: 6px;
    padding: 4px;
    outline: none;
}

QListWidget#modules_order_list::item {
    color: {{text_primary}};
    min-height: 28px;
    padding: 4px 8px;
    border-radius: 4px;
    margin-bottom: 2px;
}

QListWidget#modules_order_list::indicator {
    width: 16px;
    height: 16px;
    margin-left: 2px;
    margin-right: 8px;
}

QListWidget#modules_order_list::item:selected {
    background-color: {{accent_electric}};
    color: #FFFFFF;
}

QFrame#module_summary_card {
    background-color: {{bg_card}};
    color: {{text_primary}};
    border: 1px solid {{border_input}};
    border-radius: 6px;
}

QStatusBar, QStatusBar#AppStatusBar {
    background-color: {{bg_canvas}};
    color: {{text_secondary}};
    border-top: 1px solid {{border_subtle}};
    border-bottom: none;
    border-left: none;
    border-right: none;
}

QStatusBar::item {
    border: none;
}

QStatusBar QWidget {
    background-color: transparent;
}

QStatusBar QPushButton, QStatusBar QLabel {
    background-color: {{bg_card}};
    color: {{text_secondary}};
    border: 1px solid {{border_subtle}};
    border-radius: 3px;
    padding: 2px 6px;
}

QStatusBar QPushButton:hover {
    background-color: {{bg_surface}};
    border-color: {{border_focused}};
    color: {{text_primary}};
}

QStatusBar QPushButton:checked {
    background-color: {{accent_electric}};
    border-color: {{border_focused}};
    color: #FFFFFF;
}

QStatusBar QLabel#status_message_label {
    background-color: transparent;
    border: none;
    color: {{text_primary}};
    padding-left: 8px;
}

QStatusBar QFrame#message_service_group {
    background-color: {{bg_card}};
    border: 1px solid {{border_subtle}};
    border-radius: 3px;
    padding: 0px;
}

QStatusBar QFrame#message_service_group QFrame#mqtt_status_pill {
    background-color: transparent;
    border: none;
    border-top-left-radius: 2px;
    border-bottom-left-radius: 2px;
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
    padding: 0px 4px;
}

QStatusBar QFrame#message_service_group QFrame#mqtt_status_pill:hover {
    background-color: {{bg_surface}};
}

QStatusBar QFrame#message_service_group QPushButton#inspector_toggle_btn {
    background-color: transparent;
    border: none;
    border-left: 1px solid {{border_subtle}};
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
    border-top-right-radius: 2px;
    border-bottom-right-radius: 2px;
    padding: 0px 8px;
}

QStatusBar QFrame#message_service_group QPushButton#inspector_toggle_btn:hover {
    background-color: {{bg_surface}};
    color: {{text_primary}};
}

QStatusBar QFrame#message_service_group QPushButton#inspector_toggle_btn:checked {
    background-color: {{accent_electric}};
    color: #FFFFFF;
}

QStatusBar QFrame#message_service_group QPushButton#inspector_toggle_btn:disabled {
    background-color: transparent;
    color: {{text_muted}};
    border-left: 1px solid {{border_subtle}};
}

QStatusBar QFrame#mqtt_status_pill {
    background-color: {{bg_card}};
    border: 1px solid {{border_subtle}};
    border-radius: 3px;
    padding: 0px 4px;
}

QStatusBar QFrame#mqtt_status_pill:hover {
    background-color: {{bg_surface}};
    border-color: {{border_focused}};
}

QStatusBar QFrame#mqtt_status_pill QLabel#mqtt_status_label {
    background-color: transparent;
    border: none;
    color: {{text_secondary}};
    padding: 0px 2px;
}

QStatusBar QPushButton[statusPill="true"] {
    background-color: {{bg_card}};
    border: 1px solid {{border_subtle}};
    border-radius: 3px;
    padding: 0px 4px;
    color: {{text_secondary}};
}

QStatusBar QPushButton[statusPill="true"]:hover {
    background-color: {{bg_surface}};
    border-color: {{border_focused}};
    color: {{text_primary}};
}

QStatusBar QPushButton[statusPill="true"]:pressed {
    background-color: {{bg_surface}};
    border-color: {{accent_electric}};
}

QStatusBar QPushButton[statusPill="true"] QLabel {
    background-color: transparent;
    border: none;
    color: {{text_secondary}};
    padding: 0px 2px;
}

QStatusBar QLabel#mqtt_led_dot {
    border: none;
    padding: 0px;
}

QStatusBar QLabel#mqtt_status_icon {
    background-color: transparent;
    border: none;
    padding: 0px;
}

QDockWidget {
    background-color: {{bg_surface}};
    color: {{text_primary}};
    border-left: 1px solid {{border_subtle}};
    border-right: none;
    border-top: none;
    border-bottom: none;
}

QDockWidget::title {
    background-color: {{bg_card}};
    color: {{text_primary}};
    text-align: left;
    padding: 5px 10px;
    min-height: 20px;
    max-height: 30px;
    font-weight: 600;
    border-bottom: 1px solid {{border_subtle}};
}

QDockWidget::close-button, QDockWidget::float-button {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 2px;
    subcontrol-origin: padding;
}

QDockWidget::close-button:hover, QDockWidget::float-button:hover {
    background-color: {{bg_surface}};
    border-color: {{border_focused}};
}

QScrollArea,
QScrollArea > QWidget,
QScrollArea > QWidget > QWidget,
QListWidget,
QTreeWidget,
QTableView,
QTableWidget {
    border: none;
    background: transparent;
    color: {{text_primary}};
}

QTableView, QTableWidget {
    alternate-background-color: {{bg_card}};
    gridline-color: {{border_subtle}};
    selection-background-color: {{accent_electric}};
    selection-color: #FFFFFF;
}

QTreeWidget, QListWidget {
    alternate-background-color: {{bg_card}};
    selection-background-color: {{accent_electric}};
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: {{bg_card}};
    color: {{text_secondary}};
    border: none;
    border-bottom: 1px solid {{border_subtle}};
    padding: 6px 10px;
    font-weight: 600;
}

QWidget[status="success"] {
    color: {{accent_success}};
}

QWidget[status="warning"] {
    color: {{accent_warning}};
}

QWidget[status="danger"] {
    color: {{accent_danger}};
}
"""


def resolve_system_color_mode() -> str:
    """Resolve the active OS color scheme via Qt ``styleHints()``, defaulting to ``'Dark'``."""
    hints = QGuiApplication.styleHints()
    if hints is not None:
        scheme = hints.colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return "Dark"
        if scheme == Qt.ColorScheme.Light:
            return "Light"
    return "Dark"


def _normalize_token_key(key: str) -> str:
    """Normalize kebab-case palette keys (e.g. ``bg-canvas``) to snake_case."""
    return key.strip().replace("-", "_")


def _strip_style_suffix(path: Path) -> str:
    """Return the display name for a ``*.qss`` or ``*.theme.qss`` stylesheet file."""
    name = path.name
    if name.endswith(".theme.qss"):
        return name[: -len(".theme.qss")]
    return path.stem


def _strip_palette_suffix(path: Path) -> str:
    """Return the fallback display name for a ``*.palette.json`` or ``*.colors.json`` file."""
    name = path.name
    for suffix in (".palette.json", ".colors.json"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _parse_palette_file(path: Path) -> tuple[str, dict[str, str]] | None:
    """Parse a user JSON palette file into ``(palette_name, normalized_tokens)``."""
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _logger.warning("Skipping invalid palette file %s: %s", path, exc)
        return None

    if not isinstance(raw, dict):
        _logger.warning("Skipping palette file %s: root must be a JSON object.", path)
        return None

    name_val = raw.get("name")
    palette_name = (
        name_val.strip()
        if isinstance(name_val, str) and name_val.strip()
        else _strip_palette_suffix(path)
    )

    tokens_raw = raw.get("tokens")
    if not isinstance(tokens_raw, dict):
        tokens_raw = {k: v for k, v in raw.items() if k != "name" and isinstance(v, str)}

    tokens: dict[str, str] = {}
    for key, val in tokens_raw.items():
        if isinstance(key, str) and isinstance(val, str) and val.strip():
            tokens[_normalize_token_key(key)] = val.strip()

    if not tokens:
        _logger.warning("Skipping palette file %s: no valid color tokens found.", path)
        return None

    return palette_name, tokens


def _discover_user_styles() -> dict[str, Path]:
    """Scan ``paths.get_themes_dir()`` for custom ``*.qss`` and ``*.theme.qss`` files."""
    styles: dict[str, Path] = {}
    themes_dir = paths.get_themes_dir()
    if not themes_dir.is_dir():
        return styles

    for qss_file in sorted(themes_dir.glob("*.qss")):
        if not qss_file.is_file():
            continue
        style_name = _strip_style_suffix(qss_file)
        if style_name and style_name not in styles:
            styles[style_name] = qss_file
    return styles


def _discover_user_palettes() -> dict[str, dict[str, str]]:
    """Scan ``paths.get_themes_dir()`` for ``*.palette.json`` and ``*.colors.json`` files."""
    palettes: dict[str, dict[str, str]] = {}
    themes_dir = paths.get_themes_dir()
    if not themes_dir.is_dir():
        return palettes

    candidates = sorted(
        list(themes_dir.glob("*.palette.json")) + list(themes_dir.glob("*.colors.json"))
    )
    for palette_file in candidates:
        if not palette_file.is_file():
            continue
        parsed = _parse_palette_file(palette_file)
        if parsed is None:
            continue
        name, tokens = parsed
        if name in palettes:
            palettes[name].update(tokens)
        else:
            palettes[name] = tokens
    return palettes


def _interpolate_tokens(
    template: str,
    tokens: dict[str, str],
    *,
    style_name: str,
    color_mode: str,
) -> str:
    """Replace ``{{token}}`` placeholders in ``template`` using ``tokens`` and metadata."""
    lookup = dict(tokens)
    lookup["style"] = style_name
    lookup["color_mode"] = color_mode
    lookup["checkmark_icon"] = _CHECKMARK_ICON_PATH

    def _replace(match: re.Match[str]) -> str:
        key = _normalize_token_key(match.group(1))
        return lookup.get(key, match.group(0))

    return _TOKEN_PATTERN.sub(_replace, template)


class ThemeManager(QObject):
    """Two-tier theme manager separating structural QSS styles from color palettes."""

    theme_changed = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current_style: str = DEFAULT_STYLE
        self._current_color_mode: str = DEFAULT_COLOR_MODE
        self._system_listener_connected: bool = False
        self._connect_system_color_listener()

    def _connect_system_color_listener(self) -> None:
        """Listen to OS color scheme changes when a QGuiApplication is active."""
        if self._system_listener_connected:
            return
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
            self._system_listener_connected = True

    def _on_system_color_scheme_changed(self, _scheme: Qt.ColorScheme) -> None:
        """Re-apply the active stylesheet automatically when OS theme changes in System mode."""
        if self._current_color_mode == SYSTEM_COLOR_MODE:
            self.apply_theme(self._current_style, SYSTEM_COLOR_MODE)

    @property
    def current_style(self) -> str:
        """Return the currently active structural QSS style name."""
        return self._current_style

    @property
    def current_color_mode(self) -> str:
        """Return the currently selected color mode (including ``'System'``)."""
        return self._current_color_mode

    @property
    def effective_color_mode(self) -> str:
        """Return the concrete palette name active right now (resolving ``'System'``)."""
        if self._current_color_mode == SYSTEM_COLOR_MODE:
            return resolve_system_color_mode()
        return self._current_color_mode

    @property
    def current_theme(self) -> str:
        """Return a legacy-compatible combined theme label for the active selection."""
        if self._current_style == DEFAULT_STYLE:
            if self._current_color_mode == "Dark":
                return "Modern Dark"
            if self._current_color_mode == "Light":
                return "Modern Light"
            if self._current_color_mode == "High Contrast":
                return "High Contrast"
            return f"{self._current_style} ({self._current_color_mode})"
        return self._current_style

    def get_available_styles(self) -> list[str]:
        """Return built-in style names combined with user ``*.qss`` / ``*.theme.qss`` files."""
        styles = [DEFAULT_STYLE]
        for name in _discover_user_styles():
            if name not in styles:
                styles.append(name)
        return styles

    def get_available_color_modes(self) -> list[str]:
        """Return ``System``, built-in color palettes, and discovered user JSON palettes."""
        modes = [SYSTEM_COLOR_MODE, *_BUILTIN_COLOR_PALETTES.keys()]
        for name in _discover_user_palettes():
            if name not in modes:
                modes.append(name)
        return modes

    def get_available_themes(self) -> list[str]:
        """Return legacy-compatible list of built-in themes plus custom user ``.qss`` files."""
        themes = list(_LEGACY_THEME_MAP.keys())
        for name in _discover_user_styles():
            if name not in themes and name != DEFAULT_STYLE:
                themes.append(name)
        return themes

    def _resolve_palette_tokens(self, color_mode: str) -> dict[str, str]:
        """Resolve concrete design tokens for ``color_mode`` or raise ``ValueError``."""
        resolved_mode = (
            resolve_system_color_mode() if color_mode == SYSTEM_COLOR_MODE else color_mode
        )
        if resolved_mode in _LEGACY_THEME_MAP:
            _, resolved_mode = _LEGACY_THEME_MAP[resolved_mode]

        user_palettes = _discover_user_palettes()
        if resolved_mode in _BUILTIN_COLOR_PALETTES:
            tokens = dict(_BUILTIN_COLOR_PALETTES[resolved_mode])
            if resolved_mode in user_palettes:
                tokens.update(user_palettes[resolved_mode])
            return tokens

        if resolved_mode in user_palettes:
            tokens = dict(_BUILTIN_COLOR_PALETTES["Dark"])
            tokens.update(user_palettes[resolved_mode])
            return tokens

        msg = f"Unknown color mode: {color_mode!r}"
        _logger.warning(msg)
        raise ValueError(msg)

    def get_tokens(self, color_mode: str | None = None) -> dict[str, str]:
        """Return a copy of the design token dictionary for ``color_mode`` or active mode."""
        target = color_mode if color_mode is not None else self._current_color_mode
        try:
            return self._resolve_palette_tokens(target)
        except ValueError:
            return dict(_BUILTIN_COLOR_PALETTES["Dark"])

    def get_color_token(self, token_name: str, color_mode: str | None = None) -> str:
        """Resolve a single hex color for ``token_name`` (kebab- or snake-case).

        If ``token_name`` is already a hex color (e.g. ``'#38BDF8'``), it is returned as-is.
        Unknown token names fall back to the active palette's ``text_primary`` color.
        """
        cleaned = token_name.strip()
        if cleaned.startswith("#"):
            return cleaned
        tokens = self.get_tokens(color_mode)
        normalized = _normalize_token_key(cleaned)
        if normalized in tokens:
            return tokens[normalized]
        return tokens.get("text_primary", _BUILTIN_COLOR_PALETTES["Dark"]["text_primary"])

    @staticmethod
    def get_theme_manager() -> ThemeManager:
        """Return the process-wide ``ThemeManager`` singleton."""
        return get_theme_manager()

    def compile_qss(self, style_name: str, color_mode: str) -> str:
        """Compile a complete QSS stylesheet for ``(style_name, color_mode)``."""
        tokens = self._resolve_palette_tokens(color_mode)
        resolved_mode = (
            resolve_system_color_mode() if color_mode == SYSTEM_COLOR_MODE else color_mode
        )

        if style_name == DEFAULT_STYLE:
            template = _MODERN_QSS_TEMPLATE
        else:
            user_styles = _discover_user_styles()
            if style_name not in user_styles:
                msg = f"Unknown style: {style_name!r}"
                _logger.warning(msg)
                raise ValueError(msg)
            template = user_styles[style_name].read_text(encoding="utf-8")

        return _interpolate_tokens(
            template,
            tokens,
            style_name=style_name,
            color_mode=resolved_mode,
        )

    def resolve_legacy_theme(self, theme_name: str) -> tuple[str, str]:
        """Map a legacy single-string theme identifier onto ``(style, color_mode)``."""
        if theme_name in _LEGACY_THEME_MAP:
            return _LEGACY_THEME_MAP[theme_name]
        if theme_name in self.get_available_color_modes():
            return self._current_style, theme_name
        if theme_name in self.get_available_styles():
            return theme_name, self._current_color_mode
        msg = f"Unknown theme: {theme_name!r}"
        _logger.warning(msg)
        raise ValueError(msg)

    def load_theme_qss(self, theme_name: str) -> str:
        """Legacy helper: compile QSS for a single-string theme name or raise ``ValueError``."""
        style_name, color_mode = self.resolve_legacy_theme(theme_name)
        return self.compile_qss(style_name, color_mode)

    def apply_theme(
        self,
        style: str,
        color_mode: str | None = None,
        app: QApplication | None = None,
    ) -> bool:
        """Apply ``(style, color_mode)`` to ``app`` and emit ``theme_changed(style, color_mode)``.

        When ``color_mode`` is omitted, ``style`` is resolved as a legacy single-string
        theme identifier (e.g. ``'Modern Dark'``, ``'Modern Light'``, ``'High Contrast'``).
        """
        self._connect_system_color_listener()

        try:
            if color_mode is None:
                resolved_style, resolved_color_mode = self.resolve_legacy_theme(style)
            else:
                resolved_style, resolved_color_mode = style, color_mode
            qss = self.compile_qss(resolved_style, resolved_color_mode)
        except ValueError:
            return False

        target_app = app if app is not None else QApplication.instance()
        if not isinstance(target_app, QApplication):
            _logger.warning(
                "Cannot apply theme (%r, %r): no active QApplication instance.",
                resolved_style,
                resolved_color_mode,
            )
            return False

        target_app.setStyleSheet(qss)
        self._current_style = resolved_style
        self._current_color_mode = resolved_color_mode
        self.theme_changed.emit(resolved_style, resolved_color_mode)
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
