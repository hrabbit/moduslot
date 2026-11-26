"""Modal multi-tab Preferences dialog with live EventBus and subsystem propagation."""

from __future__ import annotations

import copy
from typing import Any, override

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from slotforge.core.config import ConfigManager, get_config_manager
from slotforge.core.i18n import I18nManager, get_i18n
from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.modules.base import BaseModule, ModuleMetadata
from slotforge.modules.loader import ModuleManager, get_module_manager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.preferences.dynamic_tab import ModulePreferencesTab
from slotforge.ui.preferences.general_tab import GeneralTab
from slotforge.ui.preferences.modules_tab import ModulesTab
from slotforge.ui.preferences.mqtt_tab import MqttTab
from slotforge.ui.widgets.nav_sidebar import NavSidebar


class PreferencesDialog(QDialog):
    """Modal tabbed preferences dialog for SlotForge global and module settings."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        theme_manager: ThemeManager | None = None,
        i18n: I18nManager | None = None,
        event_bus: EventBus | None = None,
        module_manager: ModuleManager | None = None,
        nav_sidebar: NavSidebar | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SlotForgePreferencesDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("Preferences")
        self.setModal(True)
        self.setMinimumSize(720, 500)

        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._module_manager = (
            module_manager if module_manager is not None else get_module_manager()
        )
        self._nav_sidebar = nav_sidebar

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("preferences_tab_widget")

        self.general_tab = GeneralTab(
            theme_manager=self._theme_manager,
            config_manager=self._config_manager,
            event_bus=self._event_bus,
            parent=self.tabs,
        )
        self.mqtt_tab = MqttTab(i18n=self._i18n, parent=self.tabs)
        self.modules_tab = ModulesTab(
            module_manager=self._module_manager,
            config_manager=self._config_manager,
            parent=self.tabs,
        )
        self.module_preferences_tab = ModulePreferencesTab(parent=self.tabs)

        self.tabs.addTab(self.general_tab, "General")
        self.tabs.addTab(self.mqtt_tab, "MQTT Service")
        self.tabs.addTab(self.modules_tab, "Modules")
        self.tabs.addTab(self.module_preferences_tab, "Module Settings")
        root_layout.addWidget(self.tabs, 1)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.setObjectName("preferences_button_box")
        self.apply_button = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        self.ok_button = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.cancel_button = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)

        self.apply_button.clicked.connect(self.apply_changes)
        self.ok_button.clicked.connect(self._on_ok_clicked)
        self.cancel_button.clicked.connect(self.reject)
        root_layout.addWidget(self.button_box)

        self.modules_tab.module_order_changed.connect(self._refresh_dynamic_panes)

        self._initial_config: dict[str, Any] = {}
        self._load_initial_state()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Recalculate module list item layout against active dialog geometry and theme."""
        super().showEvent(event)
        self.modules_tab.module_list.doItemsLayout()

    def _collect_module_metadata(self) -> list[ModuleMetadata]:
        """Gather metadata from discovered and loaded modules without duplicates."""
        by_id: dict[str, ModuleMetadata] = dict(self._module_manager.get_discovered_modules())
        for mod_id, module in self._module_manager.get_all_modules().items():
            by_id.setdefault(mod_id, module.metadata)
        if not by_id:
            for meta in self._module_manager.discover_modules():
                by_id.setdefault(meta.id, meta)
        return list(by_id.values())

    def _load_initial_state(self) -> None:
        config = self._config_manager.load_config()
        self._initial_config = copy.deepcopy(config)

        self.general_tab.load_from_config(
            config.get("general", {}),
            config.get("appearance", {}),
            config.get("ui", {}),
        )
        self.mqtt_tab.load_from_config(config.get("mqtt", {}))

        modules_cfg = config.get("modules", {})
        enabled_order = list(modules_cfg.get("enabled_order", []))
        disabled = list(modules_cfg.get("disabled", []))
        self.modules_tab.populate_modules(
            self._collect_module_metadata(),
            enabled_order=enabled_order,
            disabled=disabled,
        )
        self._refresh_dynamic_panes(self.modules_tab.get_enabled_order())

    def _refresh_dynamic_panes(self, ordered_enabled_ids: list[str]) -> None:
        loaded_modules: dict[str, BaseModule] = self._module_manager.get_all_modules()
        self.module_preferences_tab.rebuild_panes(ordered_enabled_ids, loaded_modules)

    def _build_config_payload(self) -> dict[str, Any]:
        return {
            "general": self.general_tab.export_config(),
            "appearance": self.general_tab.export_appearance_config(),
            "ui": self.general_tab.export_ui_config(),
            "mqtt": self.mqtt_tab.export_config(),
            "modules": self.modules_tab.export_config(),
            "module_settings": copy.deepcopy(self._initial_config.get("module_settings", {})),
        }

    def apply_changes(self) -> bool:
        """Validate, persist preferences, and propagate live subsystem updates."""
        if not self.mqtt_tab.is_valid():
            self.tabs.setCurrentWidget(self.mqtt_tab)
            self._event_bus.toast_requested.emit(
                "Preferences",
                "Invalid custom IPv4 address in MQTT settings.",
                "warning",
            )
            return False

        new_config = self._build_config_payload()
        if not self._config_manager.save_config(new_config):
            self._event_bus.toast_requested.emit(
                "Preferences",
                "Failed to save configuration file.",
                "error",
            )
            return False

        old_general = self._initial_config.get("general", {})
        new_general = new_config["general"]

        new_appearance = new_config["appearance"]
        new_style = new_appearance["style"]
        new_color_mode = new_appearance["color_mode"]
        if (
            self._theme_manager.current_style != new_style
            or self._theme_manager.current_color_mode != new_color_mode
        ):
            self._theme_manager.apply_theme(new_style, new_color_mode)

        new_lang = new_general["language"]
        if new_lang != old_general.get("language"):
            self._i18n.set_language(new_lang)
            self._event_bus.language_changed.emit(new_lang)

        new_units = new_general["units"]
        if new_units != old_general.get("units"):
            self._event_bus.units_changed.emit(new_units)

        new_toolbar_style = str(new_config.get("ui", {}).get("ribbon_style", "icon_text"))
        self._event_bus.toolbar_style_changed.emit(new_toolbar_style)
        self._event_bus.ribbon_style_changed.emit(new_toolbar_style)

        old_modules = self._initial_config.get("modules", {})
        old_order = old_modules.get("enabled_order", [])
        old_disabled = old_modules.get("disabled", [])
        new_order = new_config["modules"]["enabled_order"]
        new_disabled = new_config["modules"]["disabled"]
        if new_order != old_order or new_disabled != old_disabled:
            if self._nav_sidebar is not None:
                self._nav_sidebar.reorder_modules(new_order)
                self._nav_sidebar.update_visibility(set(new_order))
            self._event_bus.module_order_changed.emit(list(new_order))

        self._initial_config = copy.deepcopy(new_config)
        self._event_bus.preferences_updated.emit(copy.deepcopy(new_config))
        self._event_bus.status_badge_updated.emit("preferences", "Saved")
        self._event_bus.toast_requested.emit("Preferences", "Settings saved.", "success")
        return True

    def _on_ok_clicked(self) -> None:
        if self.apply_changes():
            self.accept()

    def reject(self) -> None:
        """Revert any live appearance or ribbon preview changes before closing on Cancel."""
        initial_appearance = self._initial_config.get("appearance", {})
        if initial_appearance:
            orig_style = str(initial_appearance.get("style", self._theme_manager.current_style))
            orig_mode = str(
                initial_appearance.get("color_mode", self._theme_manager.current_color_mode)
            )
            if (
                self._theme_manager.current_style != orig_style
                or self._theme_manager.current_color_mode != orig_mode
            ):
                self._theme_manager.apply_theme(orig_style, orig_mode)
                self._config_manager.set("appearance", "style", orig_style)
                self._config_manager.set("appearance", "color_mode", orig_mode)
                self._config_manager.save_config(self._config_manager.get_all())

        initial_ui = self._initial_config.get("ui", {})
        if initial_ui:
            orig_toolbar = str(initial_ui.get("ribbon_style", "icon_text"))
            if self._config_manager.get("ui", "ribbon_style", "icon_text") != orig_toolbar:
                self._config_manager.set("ui", "ribbon_style", orig_toolbar)
                self._config_manager.save_config(self._config_manager.get_all())
                self._event_bus.toolbar_style_changed.emit(orig_toolbar)
                self._event_bus.ribbon_style_changed.emit(orig_toolbar)
        super().reject()
