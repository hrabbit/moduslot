"""Reusable theme-aware Dashboard Widget visibility section for module Preferences pages."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QGroupBox, QVBoxLayout, QWidget

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.modules.base import get_dashboard_widget_visible, set_dashboard_widget_visible
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.widgets.help_link import attach_help_tooltip_key


class DashboardWidgetPreferencesSection(QGroupBox):
    """Standardized ``Dashboard Widget`` preference group with live Dashboard refresh."""

    def __init__(
        self,
        module_id: str,
        *,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self._module_id = module_id
        self._config_manager = config_manager
        self._event_bus = event_bus
        self._i18n = i18n or get_i18n()

        super().__init__(
            self._i18n.t("preferences.dashboard_widget.group", default="Dashboard Widget"),
            parent,
        )
        self.setObjectName(f"group_{module_id}_dashboard_widget")

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.show_dashboard_checkbox = QCheckBox(
            self._i18n.t(
                "preferences.dashboard_widget.show",
                default="Show widget on Dashboard",
            ),
            self,
        )
        self.show_dashboard_checkbox.setObjectName(f"chk_{module_id}_show_dashboard_widget")
        attach_help_tooltip_key(
            self.show_dashboard_checkbox,
            "help.preferences.dashboard_widget.show",
            "Display or hide this module's summary card on the ModuSlot Dashboard home screen.",
            i18n=self._i18n,
        )
        layout.addWidget(self.show_dashboard_checkbox)

        self.load_settings()

    def _resolve_config_manager(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def _resolve_event_bus(self) -> EventBus:
        return self._event_bus if self._event_bus is not None else get_event_bus()

    def load_settings(self) -> bool:
        """Load the current ``show_dashboard_widget`` value into the checkbox."""
        visible = get_dashboard_widget_visible(
            self._module_id,
            config_manager=self._resolve_config_manager(),
        )
        self.show_dashboard_checkbox.setChecked(visible)
        return visible

    def save_settings(self) -> bool:
        """Persist ``show_dashboard_widget`` and emit ``EventBus.dashboard_changed``."""
        visible = bool(self.show_dashboard_checkbox.isChecked())
        set_dashboard_widget_visible(
            self._module_id,
            visible,
            config_manager=self._resolve_config_manager(),
        )
        self._resolve_event_bus().dashboard_changed.emit()
        return visible


class ModuleDashboardPreferencesWidget(QWidget):
    """Lightweight standalone Preferences page exposing a module's Dashboard Widget toggle."""

    def __init__(
        self,
        module_id: str,
        *,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(f"{module_id}_preferences_widget")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        self.dashboard_section = DashboardWidgetPreferencesSection(
            module_id,
            config_manager=config_manager,
            event_bus=event_bus,
            i18n=i18n,
            parent=self,
        )
        self.show_dashboard_checkbox = self.dashboard_section.show_dashboard_checkbox
        root.addWidget(self.dashboard_section)
        root.addStretch(1)

    def load_settings(self) -> bool:
        """Reload checkbox state from ``ConfigManager``."""
        return self.dashboard_section.load_settings()

    def save_settings(self) -> bool:
        """Persist checkbox state and trigger live Dashboard refresh."""
        return self.dashboard_section.save_settings()
