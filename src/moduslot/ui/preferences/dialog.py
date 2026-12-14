"""Modal vertical-sidebar Preferences dialog with live EventBus and subsystem propagation."""

from __future__ import annotations

import copy
import inspect
from typing import Any, override

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.logger import get_logger
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.modules.base import BaseModule, ModuleMetadata, ModuleState
from moduslot.modules.loader import ModuleManager, get_module_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager
from moduslot.ui.preferences.general_tab import GeneralTab
from moduslot.ui.preferences.modules_tab import ModulesTab
from moduslot.ui.preferences.mqtt_tab import MqttTab
from moduslot.ui.widgets.nav_sidebar import NavSidebar

_logger = get_logger("ui.preferences.dialog")

_ROLE_MODULE_ID = Qt.ItemDataRole.UserRole
_ROLE_STACK_INDEX = Qt.ItemDataRole.UserRole + 1
_NAV_ICON_SIZE = QSize(16, 16)
_NAV_SIDEBAR_WIDTH = 190
_NAV_ITEM_HEIGHT = 38
_NAV_SEPARATOR_HEIGHT = 24


class PreferencesDialog(QDialog):
    """Modal vertical-sidebar preferences dialog for ModuSlot global and module settings."""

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
        self.setObjectName("ModuSlotPreferencesDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("Preferences")
        self.setModal(True)
        self.setMinimumSize(760, 520)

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

        self._cached_module_widgets: dict[str, QWidget] = {}
        self._active_module_prefs: list[tuple[str, QWidget]] = []
        self._settings_saved_in_ok = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 12)
        root_layout.setSpacing(12)

        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # Left vertical navigation sidebar
        self.nav_list = QListWidget(self)
        self.nav_list.setObjectName("pref_nav_list")
        self.nav_list.setFixedWidth(_NAV_SIDEBAR_WIDTH)
        self.nav_list.setIconSize(_NAV_ICON_SIZE)
        self.nav_list.setSpacing(4)
        self.nav_list.setContentsMargins(8, 12, 8, 12)
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)

        # Right stacked content area
        self.stacked_widget = QStackedWidget(self)
        self.stacked_widget.setObjectName("preferences_stacked_widget")

        self.general_tab = GeneralTab(
            theme_manager=self._theme_manager,
            config_manager=self._config_manager,
            event_bus=self._event_bus,
            i18n=self._i18n,
            parent=self.stacked_widget,
        )
        self.mqtt_tab = MqttTab(
            i18n=self._i18n,
            event_bus=self._event_bus,
            parent=self.stacked_widget,
        )
        self.modules_tab = ModulesTab(
            module_manager=self._module_manager,
            config_manager=self._config_manager,
            event_bus=self._event_bus,
            i18n=self._i18n,
            parent=self.stacked_widget,
        )

        self._add_core_nav_entry("General", "preferences", self.general_tab)
        self._add_core_nav_entry("Message service (MQTT)", "mqtt_online", self.mqtt_tab)
        self._add_core_nav_entry("Installed Modules", "dashboard", self.modules_tab)
        self._separator_row = self._add_nav_separator()

        body_layout.addWidget(self.nav_list)
        body_layout.addWidget(self.stacked_widget, 1)
        root_layout.addLayout(body_layout, 1)

        # Bottom dialog action strip
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(12, 0, 12, 0)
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
        self.apply_button.setText("Apply")
        self.ok_button.setText("OK")
        self.cancel_button.setText("Cancel")

        self.apply_button.clicked.connect(self.apply_changes)
        self.ok_button.clicked.connect(self._on_ok_clicked)
        self.cancel_button.clicked.connect(self.reject)
        footer_layout.addWidget(self.button_box)
        root_layout.addLayout(footer_layout)

        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        self.modules_tab.module_order_changed.connect(self._refresh_module_nav_items)

        self._initial_config: dict[str, Any] = {}
        self._load_initial_state()
        self.nav_list.setCurrentRow(0)
        self.nav_list.setContentsMargins(8, 12, 8, 12)

    @property
    def separator_row(self) -> int:
        """Return the row index of the non-selectable core/module separator item."""
        return self._separator_row

    @property
    def active_module_ids(self) -> list[str]:
        """Return the ordered list of module IDs currently mounted as preference pages."""
        return [mod_id for mod_id, _widget in self._active_module_prefs]

    def _add_core_nav_entry(self, label: str, icon_name: str, widget: QWidget) -> int:
        """Add a core navigation entry and bind it to ``widget`` in ``stacked_widget``."""
        stack_index = self.stacked_widget.addWidget(widget)
        icon = IconManager.get_icon(icon_name, color_token="text-secondary", size=_NAV_ICON_SIZE)
        item = QListWidgetItem(icon, label)
        item.setSizeHint(QSize(0, _NAV_ITEM_HEIGHT))
        item.setData(_ROLE_STACK_INDEX, stack_index)
        self.nav_list.addItem(item)
        return stack_index

    def _add_nav_separator(self) -> int:
        """Insert a non-selectable visual horizontal separator item into ``nav_list``."""
        separator = QListWidgetItem()
        separator.setFlags(Qt.ItemFlag.NoItemFlags)
        separator.setSizeHint(QSize(0, _NAV_SEPARATOR_HEIGHT))
        self.nav_list.addItem(separator)

        sep_widget = QWidget(self.nav_list)
        sep_widget.setObjectName("pref_nav_separator_container")
        sep_layout = QHBoxLayout(sep_widget)
        sep_layout.setContentsMargins(12, 8, 12, 8)
        line = QFrame(sep_widget)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        line.setObjectName("pref_nav_separator")
        sep_layout.addWidget(line)
        self.nav_list.setItemWidget(separator, sep_widget)
        return self.nav_list.row(separator)

    def _on_nav_changed(self, row: int) -> None:
        """Switch ``stacked_widget`` to the page bound to ``row``, ignoring separator items."""
        if row < 0:
            return
        item = self.nav_list.item(row)
        if item is None or not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        stack_index = item.data(_ROLE_STACK_INDEX)
        if isinstance(stack_index, int) and 0 <= stack_index < self.stacked_widget.count():
            self.stacked_widget.setCurrentIndex(stack_index)

    def select_page(self, widget: QWidget) -> bool:
        """Select the navigation entry corresponding to ``widget``."""
        target_index = self.stacked_widget.indexOf(widget)
        if target_index < 0:
            return False
        for row in range(self.nav_list.count()):
            item = self.nav_list.item(row)
            if item is not None and item.data(_ROLE_STACK_INDEX) == target_index:
                self.nav_list.setCurrentRow(row)
                return True
        return False

    def select_module_page(self, module_id: str) -> bool:
        """Select the navigation entry corresponding to ``module_id``."""
        for row in range(self.nav_list.count()):
            item = self.nav_list.item(row)
            if item is not None and item.data(_ROLE_MODULE_ID) == module_id:
                self.nav_list.setCurrentRow(row)
                return True
        return False

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Recalculate list item layouts against active dialog geometry and theme."""
        super().showEvent(event)
        self.nav_list.doItemsLayout()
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
        self._refresh_module_nav_items(self.modules_tab.get_enabled_order())

    @staticmethod
    def _invoke_widget_factory(
        factory: Any,
        parent: QWidget | None,
        config_manager: ConfigManager | None = None,
    ) -> Any:
        """Invoke a module preferences factory, passing supported keyword arguments."""
        try:
            sig = inspect.signature(factory)
            params = sig.parameters
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            accepts_parent = "parent" in params or has_var_kw
            accepts_config = "config_manager" in params or has_var_kw
        except (TypeError, ValueError):
            accepts_parent = False
            accepts_config = False

        kwargs: dict[str, Any] = {}
        if accepts_parent:
            kwargs["parent"] = parent
        if accepts_config and config_manager is not None:
            kwargs["config_manager"] = config_manager
        return factory(**kwargs)

    @classmethod
    def _resolve_module_preference_widget(
        cls,
        module: BaseModule,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget | None:
        """Query a module's preference widget, supporting factory and getter conventions."""
        for attr_name in (
            "create_preferences_widget",
            "get_preferences_widget",
            "get_preference_widget",
        ):
            getter = getattr(module, attr_name, None)
            if not callable(getter):
                continue
            try:
                widget = cls._invoke_widget_factory(
                    getter,
                    parent,
                    config_manager=config_manager,
                )
            except RuntimeError as exc:
                _logger.warning(
                    "Module %r preference widget getter %s failed: %s",
                    module.metadata.id,
                    attr_name,
                    exc,
                )
                return None
            if widget is None:
                return None
            if isinstance(widget, QWidget) and shiboken6.isValid(widget):
                return widget
            _logger.warning(
                "Module %r returned an invalid or deleted preference widget from %s.",
                module.metadata.id,
                attr_name,
            )
            return None
        return None

    def _refresh_module_nav_items(self, ordered_enabled_ids: list[str]) -> None:
        """Rebuild dynamic module entries below the separator in ``nav_list``."""
        current_item = self.nav_list.currentItem()
        selected_mod_id = current_item.data(_ROLE_MODULE_ID) if current_item is not None else None

        # Remove existing dynamic nav rows below the separator
        while self.nav_list.count() > self._separator_row + 1:
            self.nav_list.takeItem(self.nav_list.count() - 1)

        # Detach dynamic module widgets from stacked_widget while keeping valid instances alive
        for _mod_id, widget in self._active_module_prefs:
            if shiboken6.isValid(widget):
                self.stacked_widget.removeWidget(widget)
                widget.setParent(self.stacked_widget)
                widget.hide()
        self._active_module_prefs.clear()

        loaded_modules: dict[str, BaseModule] = self._module_manager.get_all_modules()
        disabled_ids = set(self.modules_tab.get_disabled_ids())

        candidate_ids: list[str] = list(ordered_enabled_ids)
        for mod_id in loaded_modules:
            if mod_id not in candidate_ids and mod_id not in disabled_ids:
                candidate_ids.append(mod_id)

        restored_row: int | None = None
        for mod_id in candidate_ids:
            module = loaded_modules.get(mod_id)
            if module is None:
                continue

            pref_widget = self._cached_module_widgets.get(mod_id)
            if pref_widget is not None and not shiboken6.isValid(pref_widget):
                self._cached_module_widgets.pop(mod_id, None)
                pref_widget = None

            if pref_widget is None:
                pref_widget = self._resolve_module_preference_widget(
                    module,
                    parent=self.stacked_widget,
                    config_manager=self._config_manager,
                )
                if pref_widget is not None:
                    self._cached_module_widgets[mod_id] = pref_widget

            if pref_widget is None or not shiboken6.isValid(pref_widget):
                continue

            try:
                stack_index = self.stacked_widget.addWidget(pref_widget)
            except RuntimeError as exc:
                _logger.warning(
                    "Skipping preference widget for module %r due to C++ lifetime error: %s",
                    mod_id,
                    exc,
                )
                self._cached_module_widgets.pop(mod_id, None)
                continue

            item = QListWidgetItem(module.metadata.name)
            item.setSizeHint(QSize(0, _NAV_ITEM_HEIGHT))
            item.setData(_ROLE_MODULE_ID, mod_id)
            item.setData(_ROLE_STACK_INDEX, stack_index)
            self.nav_list.addItem(item)
            self._active_module_prefs.append((mod_id, pref_widget))
            if mod_id == selected_mod_id:
                restored_row = self.nav_list.row(item)

        if restored_row is not None:
            self.nav_list.setCurrentRow(restored_row)
        elif isinstance(selected_mod_id, str):
            self.nav_list.setCurrentRow(0)

    def _build_config_payload(self) -> dict[str, Any]:
        current_all = self._config_manager.get_all()
        module_settings = copy.deepcopy(
            current_all.get("module_settings", self._initial_config.get("module_settings", {}))
        )
        payload: dict[str, Any] = {
            "general": self.general_tab.export_config(),
            "appearance": self.general_tab.export_appearance_config(),
            "ui": self.general_tab.export_ui_config(),
            "mqtt": self.mqtt_tab.export_config(),
            "modules": self.modules_tab.export_config(),
            "module_settings": module_settings,
        }
        for key, value in current_all.items():
            if key not in payload:
                payload[key] = copy.deepcopy(value)
        return payload

    def _save_active_module_settings(self) -> None:
        """Persist settings on all currently valid dynamic module preference widgets."""
        for _mod_id, pref_widget in self._active_module_prefs:
            if not shiboken6.isValid(pref_widget):
                continue
            save_fn = getattr(pref_widget, "save_settings", None)
            if callable(save_fn):
                save_fn()

    def _cleanup_module_widgets(self) -> None:
        """Dereference dynamic module preference widgets safely on dialog teardown."""
        self._active_module_prefs.clear()
        self._cached_module_widgets.clear()

    def apply_changes(self) -> bool:
        """Validate, persist preferences, and propagate live subsystem updates."""
        if not self.mqtt_tab.is_valid():
            self.select_page(self.mqtt_tab)
            self._event_bus.toast_requested.emit(
                "Preferences",
                "Invalid custom IPv4 address in MQTT settings.",
                "warning",
            )
            return False

        old_modules = self._initial_config.get("modules", {})
        old_order = old_modules.get("enabled_order", [])
        old_disabled = old_modules.get("disabled", [])
        old_disabled_set = set(old_disabled)
        pending_modules = self.modules_tab.export_config()
        pending_disabled = pending_modules["disabled"]

        # Guard module deactivations before persisting config or updating shell chrome.
        loaded_modules = self._module_manager.get_all_modules()
        previously_enabled = {
            mod_id
            for mod_id, loaded_mod in loaded_modules.items()
            if loaded_mod.state == ModuleState.ENABLED
        }
        for mod_id in pending_disabled:
            if mod_id == "dashboard" or mod_id in old_disabled_set:
                continue
            loaded_mod = loaded_modules.get(mod_id)
            if loaded_mod is None or loaded_mod.state != ModuleState.ENABLED:
                continue
            if not self._module_manager.set_module_enabled(mod_id, False):
                self.modules_tab.set_module_checked(mod_id, True)
                return False

        # Sync any cascaded disabled dependents back into ModulesTab checkboxes.
        for mod_id in previously_enabled:
            if mod_id != "dashboard" and loaded_modules[mod_id].state == ModuleState.DISABLED:
                self.modules_tab.set_module_checked(mod_id, False)

        self._save_active_module_settings()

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

        new_order = new_config["modules"]["enabled_order"]
        new_disabled = new_config["modules"]["disabled"]
        if new_order != old_order or new_disabled != old_disabled:
            if self._nav_sidebar is not None:
                self._nav_sidebar.reorder_modules(new_order)
                self._nav_sidebar.update_visibility(set(new_order))
            self._event_bus.module_order_changed.emit(list(new_order))

        self._initial_config = copy.deepcopy(new_config)
        self._event_bus.preferences_updated.emit(copy.deepcopy(new_config))
        if new_order != old_order or new_disabled != old_disabled:
            new_disabled_set = set(new_disabled)
            for mod_id in list(self._module_manager.get_all_modules().keys()):
                if mod_id == "dashboard":
                    continue
                if mod_id not in new_disabled_set:
                    self._module_manager.set_module_enabled(mod_id, True)
        self._event_bus.status_badge_updated.emit("preferences", "Saved")
        self._event_bus.toast_requested.emit("Preferences", "Settings saved.", "success")
        return True

    def _on_ok_clicked(self) -> None:
        if self.apply_changes():
            self._settings_saved_in_ok = True
            self.accept()

    @override
    def accept(self) -> None:
        """Save active module preference widgets and release references before accepting."""
        if not self._settings_saved_in_ok:
            self._save_active_module_settings()
        self._settings_saved_in_ok = False
        self._cleanup_module_widgets()
        super().accept()

    @override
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
        self._cleanup_module_widgets()
        super().reject()

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure stacked module widget references are cleared when the dialog closes."""
        self._cleanup_module_widgets()
        super().closeEvent(event)
