"""General preferences tab (measurement units, language, and dual theme/color settings)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from moduslot.core import paths
from moduslot.core.config import DEFAULT_RIBBON_STYLE, ConfigManager, get_config_manager
from moduslot.core.i18n import DEFAULT_LANGUAGE, I18nManager, get_i18n
from moduslot.core.theme import (
    DEFAULT_COLOR_MODE,
    DEFAULT_STYLE,
    ThemeManager,
    get_theme_manager,
)
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

UNIT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Metric (mm)", "metric"),
    ("Imperial (in)", "imperial"),
)

RIBBON_STYLE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Icon and Text", "icon_text"),
    ("Icon Only", "icon_only"),
    ("Text Only", "text_only"),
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
    """Preferences tab for global unit system, language, style, and color scheme settings."""

    toolbar_style_changed = Signal(str)

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GeneralPreferencesTab")
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._loading = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_label = QLabel("General & Appearance", self)
        header_row.addWidget(header_label)
        header_row.addStretch(1)
        self.help_button = HelpLinkButton(
            "preferences_reference",
            self._i18n.t(
                "help.preferences.general.topic",
                default=(
                    "Open Preferences help for measurement units, language, graphics, and themes."
                ),
            ),
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            i18n=self._i18n,
            parent=self,
        )
        header_row.addWidget(self.help_button)
        root_layout.addLayout(header_row)

        general_group = QGroupBox("Application Settings", self)
        general_form = QFormLayout(general_group)
        general_form.setSpacing(10)

        self.units_combo = QComboBox(general_group)
        self.units_combo.setObjectName("general_units_combo")
        for label, value in UNIT_OPTIONS:
            self.units_combo.addItem(label, userData=value)
        attach_help_tooltip_key(
            self.units_combo,
            "help.preferences.general.units",
            "Choose whether track lengths, room dimensions, and rulers display in millimetres "
            "(Metric) or inches (Imperial).",
            i18n=self._i18n,
        )
        general_form.addRow("Measurement System:", self.units_combo)

        self.language_combo = QComboBox(general_group)
        self.language_combo.setObjectName("general_language_combo")
        self.refresh_languages()
        attach_help_tooltip_key(
            self.language_combo,
            "help.preferences.general.language",
            "Select the display language for menus, labels, and tooltips.",
            i18n=self._i18n,
        )
        general_form.addRow("Language:", self.language_combo)

        self.hardware_acceleration_checkbox = QCheckBox(
            "Enable Hardware OpenGL Canvas Acceleration (requires restart or new canvas)",
            general_group,
        )
        self.hardware_acceleration_checkbox.setObjectName("general_hardware_acceleration_checkbox")
        self.hardware_acceleration_checkbox.setChecked(True)
        attach_help_tooltip_key(
            self.hardware_acceleration_checkbox,
            "help.preferences.general.hw_accel",
            "Use OpenGL hardware acceleration for smoother zooming and panning on large tracks.",
            i18n=self._i18n,
        )
        general_form.addRow("Graphics:", self.hardware_acceleration_checkbox)

        appearance_group = QGroupBox("Appearance", self)
        appearance_form = QFormLayout(appearance_group)
        appearance_form.setSpacing(10)

        self.style_combo = QComboBox(appearance_group)
        self.style_combo.setObjectName("general_style_combo")
        attach_help_tooltip_key(
            self.style_combo,
            "help.preferences.general.style",
            "Choose the overall ModuSlot visual theme style.",
            i18n=self._i18n,
        )
        appearance_form.addRow("Theme / Style:", self.style_combo)

        self.color_mode_combo = QComboBox(appearance_group)
        self.color_mode_combo.setObjectName("general_color_mode_combo")
        attach_help_tooltip_key(
            self.color_mode_combo,
            "help.preferences.general.color_mode",
            "Switch between Dark and Light color schemes immediately.",
            i18n=self._i18n,
        )
        appearance_form.addRow("Color Scheme:", self.color_mode_combo)

        self.toolbar_style_combo = QComboBox(appearance_group)
        self.toolbar_style_combo.setObjectName("general_toolbar_style_combo")
        for label, value in RIBBON_STYLE_OPTIONS:
            self.toolbar_style_combo.addItem(label, userData=value)
        attach_help_tooltip_key(
            self.toolbar_style_combo,
            "help.preferences.general.toolbar_style",
            "Control whether top toolbar buttons show icons with text, icons only, or text only.",
            i18n=self._i18n,
        )
        appearance_form.addRow("Toolbar Button Style:", self.toolbar_style_combo)
        self.ribbon_style_combo = self.toolbar_style_combo

        self.refresh_themes()

        self.style_combo.currentTextChanged.connect(self._on_appearance_changed)
        self.color_mode_combo.currentTextChanged.connect(self._on_appearance_changed)
        self.toolbar_style_combo.currentIndexChanged.connect(self._on_toolbar_style_changed)

        root_layout.addWidget(general_group)
        root_layout.addWidget(appearance_group)
        root_layout.addStretch(1)

    def _on_appearance_changed(self, _value: str) -> None:
        """Apply and persist style + color scheme immediately when either dropdown changes."""
        if self._loading:
            return
        style = self.style_combo.currentText() or DEFAULT_STYLE
        color_mode = self.color_mode_combo.currentText() or DEFAULT_COLOR_MODE
        self._theme_manager.apply_theme(style, color_mode)
        self._config_manager.set("appearance", "style", style)
        self._config_manager.set("appearance", "color_mode", color_mode)
        self._config_manager.save_config(self._config_manager.get_all())

    def _on_toolbar_style_changed(self, _index: int) -> None:
        """Apply and persist toolbar button style immediately when dropdown changes."""
        if self._loading:
            return
        toolbar_style = str(self.toolbar_style_combo.currentData() or DEFAULT_RIBBON_STYLE)
        self._config_manager.set("ui", "ribbon_style", toolbar_style)
        self._config_manager.save_config(self._config_manager.get_all())
        self.toolbar_style_changed.emit(toolbar_style)
        self._event_bus.toolbar_style_changed.emit(toolbar_style)
        self._event_bus.ribbon_style_changed.emit(toolbar_style)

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

    def refresh_styles(self) -> None:
        """Populate the Theme / Style dropdown from ``ThemeManager``."""
        was_loading = self._loading
        self._loading = True
        try:
            current = self.style_combo.currentText()
            self.style_combo.clear()
            for style_name in self._theme_manager.get_available_styles():
                self.style_combo.addItem(style_name, userData=style_name)
            if current:
                idx = self.style_combo.findText(current)
                if idx >= 0:
                    self.style_combo.setCurrentIndex(idx)
        finally:
            self._loading = was_loading

    def refresh_color_modes(self) -> None:
        """Populate the Color Scheme dropdown from ``ThemeManager``."""
        was_loading = self._loading
        self._loading = True
        try:
            current = self.color_mode_combo.currentText()
            self.color_mode_combo.clear()
            for mode_name in self._theme_manager.get_available_color_modes():
                self.color_mode_combo.addItem(mode_name, userData=mode_name)
            if current:
                idx = self.color_mode_combo.findText(current)
                if idx >= 0:
                    self.color_mode_combo.setCurrentIndex(idx)
        finally:
            self._loading = was_loading

    def refresh_themes(self) -> None:
        """Refresh both Theme / Style and Color Scheme dropdowns."""
        self.refresh_styles()
        self.refresh_color_modes()

    def load_from_config(
        self,
        general_cfg: dict[str, Any],
        appearance_cfg: dict[str, Any] | None = None,
        ui_cfg: dict[str, Any] | None = None,
    ) -> None:
        """Populate controls from ``general``, ``appearance``, and ``ui`` config sections."""
        self._loading = True
        try:
            units = str(general_cfg.get("units", "metric"))
            units_idx = self.units_combo.findData(units)
            self.units_combo.setCurrentIndex(units_idx if units_idx >= 0 else 0)

            language = str(general_cfg.get("language", DEFAULT_LANGUAGE))
            lang_idx = self.language_combo.findData(language)
            if lang_idx < 0 and language.strip():
                self.language_combo.addItem(language, userData=language)
                lang_idx = self.language_combo.findData(language)
            self.language_combo.setCurrentIndex(lang_idx if lang_idx >= 0 else 0)

            hw_accel = bool(general_cfg.get("hardware_acceleration", True))
            self.hardware_acceleration_checkbox.setChecked(hw_accel)

            app_cfg = appearance_cfg if appearance_cfg is not None else {}
            style = str(app_cfg.get("style", DEFAULT_STYLE))
            color_mode = str(app_cfg.get("color_mode", DEFAULT_COLOR_MODE))

            style_idx = self.style_combo.findText(style)
            self.style_combo.setCurrentIndex(style_idx if style_idx >= 0 else 0)

            mode_idx = self.color_mode_combo.findText(color_mode)
            self.color_mode_combo.setCurrentIndex(mode_idx if mode_idx >= 0 else 0)

            ui_section = ui_cfg if ui_cfg is not None else {}
            ribbon_style = str(ui_section.get("ribbon_style", DEFAULT_RIBBON_STYLE))
            ribbon_idx = self.ribbon_style_combo.findData(ribbon_style)
            self.ribbon_style_combo.setCurrentIndex(ribbon_idx if ribbon_idx >= 0 else 0)
        finally:
            self._loading = False

    def export_config(self) -> dict[str, Any]:
        """Export current tab values as a ``general`` configuration dictionary."""
        units = str(self.units_combo.currentData() or "metric")
        language = str(self.language_combo.currentData() or DEFAULT_LANGUAGE)
        return {
            "units": units,
            "language": language,
            "hardware_acceleration": self.hardware_acceleration_checkbox.isChecked(),
        }

    def export_appearance_config(self) -> dict[str, str]:
        """Export current Theme / Style and Color Scheme values for ``appearance``."""
        style = self.style_combo.currentText() or DEFAULT_STYLE
        color_mode = self.color_mode_combo.currentText() or DEFAULT_COLOR_MODE
        return {
            "style": style,
            "color_mode": color_mode,
        }

    def export_ui_config(self) -> dict[str, str]:
        """Export current UI layout preferences (including ``ribbon_style``)."""
        ribbon_style = str(self.ribbon_style_combo.currentData() or DEFAULT_RIBBON_STYLE)
        return {
            "ribbon_style": ribbon_style,
        }
