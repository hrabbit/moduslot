"""General preferences tab (measurement units, language, and UI theme)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QVBoxLayout,
    QWidget,
)

from slotforge.core import paths
from slotforge.core.i18n import DEFAULT_LANGUAGE
from slotforge.core.theme import DEFAULT_THEME, ThemeManager, get_theme_manager

UNIT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Metric (mm)", "metric"),
    ("Imperial (in)", "imperial"),
)


def discover_available_languages() -> list[str]:
    """Return sorted available language codes from ``paths.get_languages_dir()`` plus ``en``."""
    languages: set[str] = {DEFAULT_LANGUAGE}
    lang_dir = paths.get_languages_dir()
    if lang_dir.is_dir():
        for entry in lang_dir.iterdir():
            if entry.is_dir() and entry.name.strip():
                languages.add(entry.name.strip())
            elif entry.is_file() and entry.suffix == ".json" and entry.stem.strip():
                languages.add(entry.stem.strip())

    ordered = [DEFAULT_LANGUAGE]
    ordered.extend(sorted(code for code in languages if code != DEFAULT_LANGUAGE))
    return ordered


class GeneralTab(QWidget):
    """Preferences tab for global unit system, language, and theme settings."""

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GeneralPreferencesTab")
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        group = QGroupBox("Application Settings", self)
        form = QFormLayout(group)
        form.setSpacing(10)

        self.units_combo = QComboBox(group)
        self.units_combo.setObjectName("general_units_combo")
        for label, value in UNIT_OPTIONS:
            self.units_combo.addItem(label, userData=value)
        form.addRow("Measurement System:", self.units_combo)

        self.language_combo = QComboBox(group)
        self.language_combo.setObjectName("general_language_combo")
        self.refresh_languages()
        form.addRow("Language:", self.language_combo)

        self.theme_combo = QComboBox(group)
        self.theme_combo.setObjectName("general_theme_combo")
        self.refresh_themes()
        form.addRow("Appearance / Theme:", self.theme_combo)

        root_layout.addWidget(group)
        root_layout.addStretch(1)

    def refresh_languages(self) -> None:
        """Populate the language dropdown from bundled and user language directories."""
        current = self.language_combo.currentData()
        self.language_combo.clear()
        for lang_code in discover_available_languages():
            self.language_combo.addItem(lang_code, userData=lang_code)
        if isinstance(current, str):
            idx = self.language_combo.findData(current)
            if idx >= 0:
                self.language_combo.setCurrentIndex(idx)

    def refresh_themes(self) -> None:
        """Populate the theme dropdown from ``ThemeManager``."""
        current = self.theme_combo.currentText()
        self.theme_combo.clear()
        for theme_name in self._theme_manager.get_available_themes():
            self.theme_combo.addItem(theme_name, userData=theme_name)
        if current:
            idx = self.theme_combo.findText(current)
            if idx >= 0:
                self.theme_combo.setCurrentIndex(idx)

    def load_from_config(self, general_cfg: dict[str, Any]) -> None:
        """Populate controls from the ``general`` configuration section."""
        units = str(general_cfg.get("units", "metric"))
        units_idx = self.units_combo.findData(units)
        self.units_combo.setCurrentIndex(units_idx if units_idx >= 0 else 0)

        language = str(general_cfg.get("language", DEFAULT_LANGUAGE))
        lang_idx = self.language_combo.findData(language)
        if lang_idx < 0 and language.strip():
            self.language_combo.addItem(language, userData=language)
            lang_idx = self.language_combo.findData(language)
        self.language_combo.setCurrentIndex(lang_idx if lang_idx >= 0 else 0)

        theme = str(general_cfg.get("theme", DEFAULT_THEME))
        theme_idx = self.theme_combo.findText(theme)
        self.theme_combo.setCurrentIndex(theme_idx if theme_idx >= 0 else 0)

    def export_config(self) -> dict[str, str]:
        """Export current tab values as a ``general`` configuration dictionary."""
        units = str(self.units_combo.currentData() or "metric")
        language = str(self.language_combo.currentData() or DEFAULT_LANGUAGE)
        theme = self.theme_combo.currentText() or DEFAULT_THEME
        return {
            "units": units,
            "language": language,
            "theme": theme,
        }
