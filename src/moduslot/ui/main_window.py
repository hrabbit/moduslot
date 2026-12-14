"""Main 6-zone responsive desktop shell window for ModuSlot."""

from __future__ import annotations

import contextlib

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from moduslot.core import paths
from moduslot.core.app import ModuSlotApplication, perform_safe_shutdown
from moduslot.core.config import DEFAULT_RIBBON_STYLE, ConfigManager, get_config_manager
from moduslot.core.help import HelpRegistry, get_help_registry
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.modules.base import BaseView
from moduslot.modules.loader import ModuleManager, get_module_manager
from moduslot.services.db import DatabaseManager, get_db_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttService, get_mqtt_service
from moduslot.ui.about_dialog import AboutDialog
from moduslot.ui.button_bar import SFButtonBar
from moduslot.ui.help_dialog import HelpDialog
from moduslot.ui.icons import IconManager, get_icon_manager
from moduslot.ui.preferences.dialog import PreferencesDialog
from moduslot.ui.widgets.inspector_drawer import MessageInspectorWindow
from moduslot.ui.widgets.nav_sidebar import NavSidebar
from moduslot.ui.widgets.status_bar import AppStatusBar
from moduslot.ui.widgets.toast import ToastManager

PROPERTIES_DOCK_WIDTH_PX = 280
APP_WINDOW_BASE_TITLE = "ModuSlot — Modular Desktop Slot Car Suite"


class MainWindow(QMainWindow):
    """6-zone desktop shell hosting decoupled microkernel modules."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        db_manager: DatabaseManager | None = None,
        mqtt_service: MqttService | None = None,
        module_manager: ModuleManager | None = None,
        theme_manager: ThemeManager | None = None,
        config_manager: ConfigManager | None = None,
        i18n: I18nManager | None = None,
        help_registry: HelpRegistry | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ModuSlotMainWindow")
        self.setWindowTitle(APP_WINDOW_BASE_TITLE)
        self.resize(1280, 800)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._module_manager = (
            module_manager if module_manager is not None else get_module_manager()
        )
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._i18n = i18n if i18n is not None else get_i18n()
        self._help_registry = (
            help_registry
            if help_registry is not None
            else getattr(self._module_manager, "help_registry", get_help_registry())
        )
        if not self._help_registry.get_core_topics():
            self._help_registry.register_core_topics(HelpRegistry.discover_core_help())
        self._icon_manager: IconManager = get_icon_manager()
        self._help_dialog: HelpDialog | None = None

        self._active_module_id: str | None = None
        self._active_view: BaseView | None = None
        self._toolbar_visible: bool = bool(self._config_manager.get("ui", "toolbar_visible", True))
        self._dock_visible: bool = bool(self._config_manager.get("ui", "dock_visible", True))
        self._module_has_dock: bool = False
        self._active_dock_title: str = ""
        self._active_custom_dock: QDockWidget | None = None
        self._updating_dock_state: bool = False
        self._menus: dict[str, QMenu] = {}
        self._injected_menu_actions: list[tuple[QMenu, QAction]] = []
        self._active_dock_toggle_action: QAction | None = None
        self._shutdown_performed: bool = False

        self._setup_menu_bar()
        self._setup_button_bar()
        self._setup_central_shell()
        self._setup_module_dock()
        self._setup_status_bar_and_toasts()
        self._apply_configured_toolbar_style()
        self._apply_configured_ui_visibility()
        self._refresh_menu_icons()

        self._icon_manager.icons_updated.connect(self._refresh_menu_icons)
        self._event_bus.active_module_changed.connect(self._on_external_module_switch)
        self._event_bus.preferences_updated.connect(self._on_preferences_updated)
        self._event_bus.toolbar_style_changed.connect(self.button_bar.set_button_style)
        self._event_bus.ribbon_style_changed.connect(self.button_bar.set_button_style)
        self._event_bus.document_state_changed.connect(self.update_window_title)
        self._event_bus.preferences_requested.connect(self._on_preferences_requested)
        self._event_bus.help_requested.connect(self._on_help_requested)
        self._event_bus.inspect_part_requested.connect(self._on_inspect_part_requested)
        self._event_bus.module_switch_requested.connect(self._on_module_switch_requested)
        self._module_manager.module_state_changed.connect(self._on_module_state_changed)

    @property
    def module_manager(self) -> ModuleManager:
        """Return the ``ModuleManager`` bound to this window."""
        return self._module_manager

    @property
    def active_module_id(self) -> str | None:
        """Return the ID of the currently active module view, if any."""
        return self._active_module_id

    @property
    def active_view(self) -> BaseView | None:
        """Return the currently active ``BaseView``, if any."""
        return self._active_view

    @property
    def ribbon(self) -> SFButtonBar:
        """Backward-compatible alias for the native single-row ``button_bar``."""
        return self.button_bar

    @property
    def properties_dock(self) -> QDockWidget:
        """Backward-compatible alias for the single dynamic ``module_dock``."""
        return self.module_dock

    @property
    def quit_action(self) -> QAction:
        """Alias for ``exit_action`` bound to the global Quit shortcut."""
        return self.exit_action

    def _register_global_shortcut(
        self,
        action: QAction,
        shortcut: QKeySequence | QKeySequence.StandardKey | str,
        *,
        fallback: str | None = None,
    ) -> None:
        """Bind a shortcut with ``ApplicationShortcut`` context and register on ``MainWindow``."""
        key_sequence = QKeySequence(shortcut)
        if key_sequence.isEmpty() and fallback is not None:
            key_sequence = QKeySequence(fallback)
        action.setShortcut(key_sequence)
        action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self.addAction(action)

    def _setup_menu_bar(self) -> None:
        menu_bar = self.menuBar()
        menu_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.file_menu = menu_bar.addMenu("File")
        self.exit_action = self.file_menu.addAction("Exit")
        self._register_global_shortcut(
            self.exit_action,
            QKeySequence.StandardKey.Quit,
            fallback="Ctrl+Q",
        )
        self.exit_action.triggered.connect(self.close)

        edit_menu = menu_bar.addMenu("Edit")
        self.preferences_action = edit_menu.addAction("ModuSlot Preferences")
        self._register_global_shortcut(self.preferences_action, "Ctrl+,")
        self.preferences_action.triggered.connect(self.open_preferences_dialog)

        self.view_menu = menu_bar.addMenu("View")
        self.toggle_toolbar_action = self.view_menu.addAction("Toolbar")
        self.toggle_toolbar_action.setCheckable(True)
        self.toggle_toolbar_action.setChecked(self._toolbar_visible)
        self._register_global_shortcut(self.toggle_toolbar_action, "Ctrl+Alt+T")
        self.toggle_toolbar_action.triggered.connect(self._on_toolbar_action_toggled)

        self.toggle_statusbar_action = self.view_menu.addAction("Status Bar")
        self.toggle_statusbar_action.setCheckable(True)
        self.toggle_statusbar_action.setChecked(True)
        self.toggle_statusbar_action.triggered.connect(self._on_statusbar_action_toggled)

        self.toggle_fullscreen_action = self.view_menu.addAction("Fullscreen")
        self.toggle_fullscreen_action.setCheckable(True)
        self.toggle_fullscreen_action.setChecked(False)
        self._register_global_shortcut(self.toggle_fullscreen_action, "F11")
        self.toggle_fullscreen_action.triggered.connect(self._on_fullscreen_action_toggled)

        self.tools_menu = menu_bar.addMenu("Tools")
        self.reload_modules_action = self.tools_menu.addAction("Reload Modules")
        self.reload_modules_action.triggered.connect(self.register_loaded_modules)
        self.toggle_inspector_action = self.tools_menu.addAction(
            self._i18n.t("core.message_inspector", default="Message Inspector")
        )
        self.toggle_inspector_action.setCheckable(True)
        self.toggle_inspector_action.setChecked(False)
        self.toggle_inspector_action.toggled.connect(self._on_inspector_action_toggled)

        help_menu = menu_bar.addMenu("Help")
        self.help_action = help_menu.addAction("ModuSlot Help")
        self._register_global_shortcut(
            self.help_action,
            QKeySequence.StandardKey.HelpContents,
            fallback="F1",
        )
        self.help_action.triggered.connect(self._show_help_dialog)
        help_menu.addSeparator()
        self.about_action = help_menu.addAction(
            self._i18n.t("menu.help_about", default="About ModuSlot")
        )
        self.about_action.triggered.connect(self._show_about_dialog)

        self._menus = {
            "File": self.file_menu,
            "Edit": edit_menu,
            "View": self.view_menu,
            "Tools": self.tools_menu,
            "Help": help_menu,
        }

    def _refresh_menu_icons(self) -> None:
        """Apply or re-tint procedural SVG icons across top-level menu actions."""
        if not shiboken6.isValid(self):
            return
        icon_size = QSize(16, 16)
        menu_icons = (
            (self.exit_action, "close"),
            (self.preferences_action, "preferences"),
            (self.toggle_inspector_action, "log_drawer"),
            (self.reload_modules_action, "reload_catalog"),
            (self.help_action, "documentation"),
            (self.about_action, "documentation"),
        )
        for action, icon_name in menu_icons:
            action.setIcon(
                self._icon_manager.get_icon(
                    icon_name,
                    color_token="text-primary",
                    size=icon_size,
                )
            )

    def _setup_button_bar(self) -> None:
        """Mount the native single-row ``SFButtonBar`` directly below ``QMenuBar``."""
        self.button_bar = SFButtonBar(
            parent=self,
            icon_manager=self._icon_manager,
            config_manager=self._config_manager,
            event_bus=self._event_bus,
        )
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.button_bar)

    def _apply_configured_toolbar_style(self) -> None:
        """Read ``ui.ribbon_style`` from ConfigManager and apply it to ``button_bar``."""
        toolbar_style = str(self._config_manager.get("ui", "ribbon_style", DEFAULT_RIBBON_STYLE))
        self.button_bar.set_button_style(toolbar_style)

    def _apply_configured_ui_visibility(self) -> None:
        """Restore persisted toolbar and dock visibility preferences and connect sync signals."""
        self.button_bar.setVisible(self._toolbar_visible)
        self.toggle_toolbar_action.setChecked(self._toolbar_visible)
        self.button_bar.visibilityChanged.connect(self._on_toolbar_visibility_changed)
        self.module_dock.visibilityChanged.connect(self._on_module_dock_visibility_changed)

    def _persist_ui_visibility(self) -> None:
        """Persist current toolbar and dock visibility states to ``config.json``."""
        self._config_manager.set("ui", "toolbar_visible", self._toolbar_visible)
        self._config_manager.set("ui", "dock_visible", self._dock_visible)
        self._config_manager.save_config(self._config_manager.get_all())

    def _on_toolbar_action_toggled(self, checked: bool) -> None:
        """Show or hide the top button bar from ``View -> Toolbar`` and persist state."""
        self._toolbar_visible = bool(checked)
        self.button_bar.setVisible(self._toolbar_visible)
        self._persist_ui_visibility()

    def _on_toolbar_visibility_changed(self, _visible: bool) -> None:
        """Keep ``View -> Toolbar`` checkmark in sync with ``button_bar`` visibility."""
        if not shiboken6.isValid(self):
            return
        explicit_visible = not self.button_bar.isHidden()
        if explicit_visible != self._toolbar_visible:
            self._toolbar_visible = explicit_visible
            self._persist_ui_visibility()
        self.toggle_toolbar_action.blockSignals(True)
        self.toggle_toolbar_action.setChecked(explicit_visible)
        self.toggle_toolbar_action.blockSignals(False)

    def _on_statusbar_action_toggled(self, checked: bool) -> None:
        """Show or hide the persistent status bar from ``View -> Status Bar``."""
        self.app_status_bar.setVisible(bool(checked))

    def _on_fullscreen_action_toggled(self, checked: bool) -> None:
        """Toggle window fullscreen mode from ``View -> Fullscreen`` or ``F11``."""
        if checked:
            self.showFullScreen()
        else:
            self.showNormal()

    def _active_dock_widget(self) -> QDockWidget | None:
        """Return the active module's ``QDockWidget`` (custom or shared), if any."""
        if not self._module_has_dock:
            return None
        if self._active_custom_dock is not None and shiboken6.isValid(self._active_custom_dock):
            return self._active_custom_dock
        return self.module_dock

    def _on_module_dock_action_toggled(self, checked: bool) -> None:
        """Show or hide the active module dock from the ``View`` menu and persist state."""
        target_dock = self._active_dock_widget()
        if target_dock is None:
            return
        self._dock_visible = bool(checked)
        target_dock.setVisible(self._dock_visible)
        self._persist_ui_visibility()

    def _on_module_dock_visibility_changed(self, _visible: bool) -> None:
        """Keep the dynamic ``View -> <Module Dock>`` action synced when closed via title bar."""
        target_dock = self._active_dock_widget()
        if not shiboken6.isValid(self) or self._updating_dock_state or target_dock is None:
            return
        explicit_visible = not target_dock.isHidden()
        if explicit_visible != self._dock_visible:
            self._dock_visible = explicit_visible
            self._persist_ui_visibility()
        if self._active_dock_toggle_action is not None and shiboken6.isValid(
            self._active_dock_toggle_action
        ):
            self._active_dock_toggle_action.blockSignals(True)
            self._active_dock_toggle_action.setChecked(explicit_visible)
            self._active_dock_toggle_action.blockSignals(False)

    def _setup_central_shell(self) -> None:
        central_root = QWidget(self)
        central_root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root_layout = QVBoxLayout(central_root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        body_container = QWidget(central_root)
        body_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        body_layout = QHBoxLayout(body_container)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # Zone 3: Left Nav Sidebar (56px)
        self.nav_sidebar = NavSidebar(body_container)
        self.nav_sidebar.module_selected.connect(self.switch_to_module)
        self.nav_sidebar.preferences_requested.connect(self.open_preferences_dialog)
        body_layout.addWidget(self.nav_sidebar)

        # Zone 4: Sub-host QMainWindow strictly below the ribbon so the single
        # right-hand side dock can never extend upward into the ribbon's vertical space.
        self._workspace_host = QMainWindow(body_container)
        self._workspace_host.setObjectName("WorkspaceDockHost")
        self._workspace_host.setWindowFlags(Qt.WindowType.Widget)
        self._workspace_host.setCorner(
            Qt.Corner.TopLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self._workspace_host.setCorner(
            Qt.Corner.TopRightCorner, Qt.DockWidgetArea.RightDockWidgetArea
        )

        workspace_column = QWidget(self._workspace_host)
        workspace_layout = QVBoxLayout(workspace_column)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        self.workspace_stack = QStackedWidget(workspace_column)
        self.workspace_stack.setObjectName("WorkspaceStack")
        self.inspector_window = MessageInspectorWindow(
            event_bus=self._event_bus,
            mqtt_service=self._mqtt_service,
            theme_manager=self._theme_manager,
            parent=None,
        )
        self.inspector_drawer = self.inspector_window
        self._event_bus.message_inspector_toggled.connect(self._sync_inspector_action_checked)
        self._event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
        self._on_mqtt_status_changed(self._mqtt_service.status)

        workspace_layout.addWidget(self.workspace_stack, 1)
        self._workspace_host.setCentralWidget(workspace_column)
        body_layout.addWidget(self._workspace_host, 1)

        root_layout.addWidget(body_container, 1)
        self.setCentralWidget(central_root)

    def _setup_module_dock(self) -> None:
        # Zone 5: Single Dynamic Right Module Side Dock (280px default width)
        self.module_dock = QDockWidget("", self._workspace_host)
        self.module_dock.setObjectName("ModuleSideDock")
        self.module_dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.module_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.module_dock.setMinimumWidth(PROPERTIES_DOCK_WIDTH_PX)
        self._workspace_host.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea,
            self.module_dock,
        )
        self.module_dock.hide()

    def _setup_status_bar_and_toasts(self) -> None:
        # Zone 6: Persistent Status Bar (28px)
        self.app_status_bar = AppStatusBar(
            event_bus=self._event_bus,
            mqtt_service=self._mqtt_service,
            config_manager=self._config_manager,
            parent=self,
        )
        self.setStatusBar(self.app_status_bar)
        self.toast_manager = ToastManager(parent=self, event_bus=self._event_bus)

    def register_loaded_modules(self) -> None:
        """Populate the sidebar and workspace stack from loaded ``ModuleManager`` modules."""
        first_module_id: str | None = None
        global_status_widgets: list[QWidget] = []
        loaded_modules = self._module_manager.get_all_modules()
        for module_id, module in loaded_modules.items():
            view = self._module_manager.get_view(module_id)
            if not module.metadata.has_view or view is None:
                get_widgets = getattr(module, "get_status_bar_widgets", None)
                if callable(get_widgets):
                    global_status_widgets.extend(get_widgets())
                continue
            if first_module_id is None:
                first_module_id = module_id
            if module_id not in self.nav_sidebar.module_ids:
                self.nav_sidebar.add_module_button(
                    module_id=module_id,
                    icon_name=module.metadata.icon,
                    label=module.metadata.name,
                    pinned=(module_id == "dashboard"),
                )
            if self.workspace_stack.indexOf(view) == -1:
                self.workspace_stack.addWidget(view)

        self.app_status_bar.set_global_module_widgets(global_status_widgets)
        self.refresh_sidebar_modules()

        if self._active_module_id is None and first_module_id is not None:
            visible_ids = self.nav_sidebar.visible_module_ids
            if "dashboard" in loaded_modules and self._module_manager.get_view("dashboard"):
                initial_id = "dashboard"
            elif visible_ids:
                initial_id = visible_ids[0]
            else:
                initial_id = first_module_id
            self.switch_to_module(initial_id)

    def refresh_status_bar_modules(self, enabled_module_ids: set[str] | None = None) -> None:
        """Synchronize status bar widgets with the set of currently enabled modules."""
        if enabled_module_ids is None:
            enabled_module_ids = set(self._module_manager.get_enabled_module_ids())

        global_widgets = set(self.app_status_bar.global_module_widgets)
        all_modules = self._module_manager.get_all_modules()
        for mod_id, module in all_modules.items():
            get_widgets = getattr(module, "get_status_bar_widgets", None)
            if not callable(get_widgets):
                continue
            is_global = not module.metadata.has_view
            is_enabled = mod_id in enabled_module_ids
            if not is_global and is_enabled and mod_id != self._active_module_id:
                continue
            widgets = list(get_widgets())
            for widget in widgets:
                if widget is None or not shiboken6.isValid(widget):
                    continue
                if is_global and widget not in global_widgets:
                    self.app_status_bar.add_global_module_widget(widget)
                    global_widgets.add(widget)
                if widget.parent() is not None:
                    widget.setVisible(is_enabled)
        self.app_status_bar.sync_global_widgets_visibility()

    def _on_module_state_changed(self, _module_id: str, _state: object) -> None:
        """Reflect programmatic ``ModuleManager`` enable/disable transitions in the status bar."""
        if not shiboken6.isValid(self):
            return
        self.refresh_status_bar_modules()

    def refresh_sidebar_modules(self) -> None:
        """Synchronize ``NavSidebar``, module lifecycle states, and status bar widgets."""
        modules_cfg = self._config_manager.load_config().get("modules", {})
        enabled_order = [str(m) for m in modules_cfg.get("enabled_order", []) if isinstance(m, str)]
        disabled_ids = {
            str(m)
            for m in modules_cfg.get("disabled", [])
            if isinstance(m, str) and m != "dashboard"
        }

        if enabled_order:
            self.nav_sidebar.reorder_modules(enabled_order)

        all_loaded_ids = set(self._module_manager.get_all_modules().keys())
        enabled_sidebar_ids = (set(self.nav_sidebar.module_ids) - disabled_ids) | {"dashboard"}
        self.nav_sidebar.update_visibility(enabled_sidebar_ids)

        if self._active_module_id is not None and self._active_module_id in disabled_ids:
            if self._module_manager.get_view("dashboard") is not None:
                self.set_active_module("dashboard")
            elif self.nav_sidebar.visible_module_ids:
                self.set_active_module(self.nav_sidebar.visible_module_ids[0])

        enabled_all_ids = (all_loaded_ids | set(self.nav_sidebar.module_ids)) - disabled_ids
        enabled_all_ids.add("dashboard")

        for mod_id in all_loaded_ids:
            if mod_id == "dashboard":
                continue
            self._module_manager.set_module_enabled(mod_id, mod_id not in disabled_ids)

        self.refresh_status_bar_modules(enabled_all_ids)

    def _on_preferences_updated(self, config: dict[str, object]) -> None:
        """Refresh sidebar visibility, ordering, and toolbar display style immediately."""
        self.refresh_sidebar_modules()
        ui_cfg = config.get("ui")
        if isinstance(ui_cfg, dict):
            toolbar_style = str(ui_cfg.get("ribbon_style", DEFAULT_RIBBON_STYLE))
            self.button_bar.set_button_style(toolbar_style)

    def _on_external_module_switch(self, module_id: str) -> None:
        """Respond to module switch requests emitted on ``EventBus.active_module_changed``."""
        if module_id != self._active_module_id:
            self.set_active_module(module_id)

    def _on_inspect_part_requested(self, part_number: str, system_id: str) -> None:
        """Switch to the catalog module exposing ``select_part_by_sku`` and inspect the SKU."""
        for mod_id, module in self._module_manager.get_all_modules().items():
            view = getattr(module, "view", None)
            select_fn = getattr(view, "select_part_by_sku", None)
            if callable(select_fn):
                self.set_active_module(mod_id)
                select_fn(part_number, system_id or None)
                return

    def _on_module_switch_requested(self, module_id: str, payload: dict[str, object]) -> None:
        """Switch to ``module_id`` and forward an optional hand-off payload if supported."""
        if self.set_active_module(module_id):
            module = self._module_manager.get_module(module_id)
            if module is not None:
                handler = getattr(module, "receive_handoff", None)
                if callable(handler):
                    handler(payload)

    def set_active_module(self, module_id: str) -> bool:
        """Activate ``module_id`` in the shell workspace, ribbon, and dynamic side dock."""
        return self.switch_to_module(module_id)

    def _detach_custom_dock(self) -> None:
        """Remove and hide any previously mounted module-provided ``QDockWidget``."""
        if self._active_custom_dock is None:
            return
        custom_dock = self._active_custom_dock
        self._active_custom_dock = None
        if shiboken6.isValid(custom_dock):
            with contextlib.suppress(RuntimeError, TypeError):
                custom_dock.visibilityChanged.disconnect(self._on_module_dock_visibility_changed)
            custom_dock.hide()
            self._workspace_host.removeDockWidget(custom_dock)

    def _update_module_dock(self, module_id: str, view: BaseView) -> None:
        """Mount or hide the active module's dock widget (custom or shared panel)."""
        module = self._module_manager.get_module(module_id)
        custom_spec = module.get_dock_widget() if module is not None else None

        self._updating_dock_state = True
        try:
            self._detach_custom_dock()

            if isinstance(custom_spec, tuple) and len(custom_spec) == 3:
                previous = self.module_dock.widget()
                if previous is not None:
                    previous.hide()
                    self.module_dock.setWidget(None)
                    previous.setParent(None)
                self.module_dock.setWindowTitle("")
                self.module_dock.hide()

                title, custom_dock, area = custom_spec
                resolved_title = title.strip() or custom_dock.windowTitle() or "Properties"
                self._module_has_dock = True
                self._active_dock_title = resolved_title
                self._active_custom_dock = custom_dock
                custom_dock.setWindowTitle(resolved_title)
                self._workspace_host.addDockWidget(area, custom_dock)
                custom_dock.visibilityChanged.connect(
                    self._on_module_dock_visibility_changed,
                    Qt.ConnectionType.UniqueConnection,
                )
                custom_dock.setVisible(self._dock_visible)
                return

            if isinstance(custom_spec, QWidget):
                title = custom_spec.windowTitle().strip() or "Properties"
                panel_widget: QWidget | None = custom_spec
            elif module is not None:
                dock_info: object = (
                    module.get_dock_panel() if hasattr(module, "get_dock_panel") else ("", None)
                )
                if isinstance(dock_info, tuple) and len(dock_info) == 2:
                    title, panel_widget = dock_info
                elif isinstance(dock_info, QWidget):
                    title = dock_info.windowTitle().strip() or "Properties"
                    panel_widget = dock_info
                else:
                    title, panel_widget = "", None
            else:
                legacy_widget = view.get_dock_widget()
                title, panel_widget = (
                    ("Properties", legacy_widget) if legacy_widget is not None else ("", None)
                )

            previous = self.module_dock.widget()
            if previous is not None and previous is not panel_widget:
                previous.hide()
                self.module_dock.setWidget(None)
                previous.setParent(None)

            if panel_widget is None:
                self._module_has_dock = False
                self._active_dock_title = ""
                self.module_dock.setWindowTitle("")
                self.module_dock.hide()
                return

            self._module_has_dock = True
            self._active_dock_title = title.strip() or "Properties"
            self.module_dock.setWindowTitle(self._active_dock_title)
            if self.module_dock.widget() is not panel_widget:
                self.module_dock.setWidget(panel_widget)
            panel_widget.show()
            self.module_dock.setVisible(self._dock_visible)
        finally:
            self._updating_dock_state = False

    def _clear_injected_menu_actions(self) -> None:
        """Remove all previously injected module menu actions and separators."""
        if self._active_dock_toggle_action is not None and shiboken6.isValid(
            self._active_dock_toggle_action
        ):
            with contextlib.suppress(RuntimeError, TypeError):
                self._active_dock_toggle_action.triggered.disconnect(
                    self._on_module_dock_action_toggled
                )
        self._active_dock_toggle_action = None

        for menu, action in self._injected_menu_actions:
            if shiboken6.isValid(menu) and shiboken6.isValid(action):
                menu.removeAction(action)
            if shiboken6.isValid(action) and action in self.actions():
                self.removeAction(action)
        self._injected_menu_actions.clear()

    def _update_module_menus(self, module_id: str) -> None:
        """Query the active module's ``get_menu_actions()`` and inject actions into shell menus."""
        self._clear_injected_menu_actions()
        module = self._module_manager.get_module(module_id)
        injected_view_separator = False

        if module is not None:
            menu_items = module.get_menu_actions()
            for menu_name, actions in menu_items.items():
                target_menu = self._menus.get(menu_name)
                if target_menu is None or not actions:
                    continue
                if menu_name == "File" and shiboken6.isValid(self.exit_action):
                    for action in actions:
                        target_menu.insertAction(self.exit_action, action)
                        self._injected_menu_actions.append((target_menu, action))
                    separator = target_menu.insertSeparator(self.exit_action)
                    self._injected_menu_actions.append((target_menu, separator))
                    continue

                separator = target_menu.addSeparator()
                self._injected_menu_actions.append((target_menu, separator))
                if target_menu is self.view_menu:
                    injected_view_separator = True
                for action in actions:
                    target_menu.addAction(action)
                    self._injected_menu_actions.append((target_menu, action))
                    if bool(action.property("moduslot_dock_toggle")):
                        self._active_dock_toggle_action = action
                        action.blockSignals(True)
                        action.setChecked(self._dock_visible and self._module_has_dock)
                        action.blockSignals(False)
                        action.triggered.connect(self._on_module_dock_action_toggled)

        if (
            self._module_has_dock
            and self._active_dock_toggle_action is None
            and self._active_dock_title
        ):
            if not injected_view_separator:
                separator = self.view_menu.addSeparator()
                self._injected_menu_actions.append((self.view_menu, separator))
            dock_action = QAction(self._active_dock_title, self)
            dock_action.setCheckable(True)
            dock_action.setChecked(self._dock_visible)
            dock_action.setProperty("moduslot_dock_toggle", True)
            dock_action.triggered.connect(self._on_module_dock_action_toggled)
            self.view_menu.addAction(dock_action)
            self._injected_menu_actions.append((self.view_menu, dock_action))
            self._active_dock_toggle_action = dock_action

    def _inject_module_menu_items(self, module_id: str) -> None:
        """Backward-compatible alias for ``_update_module_menus()``."""
        self._update_module_menus(module_id)

    def _update_module_status_bar(self, module_id: str) -> None:
        """Mount status bar widgets contributed by ``module_id`` into ``AppStatusBar``."""
        module = self._module_manager.get_module(module_id)
        if module is None:
            self.app_status_bar.set_module_widgets([])
            return
        get_widgets = getattr(module, "get_status_bar_widgets", None)
        widgets = list(get_widgets()) if callable(get_widgets) else []
        self.app_status_bar.set_module_widgets(widgets)

    def update_window_title(self) -> None:
        """Update the desktop title bar and native modified flag for the active module."""
        if not shiboken6.isValid(self):
            return
        module = (
            self._module_manager.get_module(self._active_module_id)
            if self._active_module_id is not None
            else None
        )
        if module is None:
            self.setWindowTitle(APP_WINDOW_BASE_TITLE)
            self.setWindowModified(False)
            return

        module_name = getattr(module.metadata, "name", module.get_id())
        get_doc_name = getattr(module, "get_document_name", None)
        doc_name = get_doc_name() if callable(get_doc_name) else None
        is_modified = bool(module.is_dirty())

        if doc_name:
            self.setWindowTitle(f"ModuSlot — {module_name} — {doc_name}[*]")
            self.setWindowModified(is_modified)
        else:
            self.setWindowTitle(f"ModuSlot — {module_name}")
            self.setWindowModified(False)

    def switch_to_module(self, module_id: str) -> bool:
        """Switch the active central view non-destructively and update ribbon/dock."""
        view = self._module_manager.get_view(module_id)
        if view is None:
            return False

        if self._active_view is not None and self._active_view is not view:
            self._active_view.on_deactivated()

        if self.workspace_stack.indexOf(view) == -1:
            self.workspace_stack.addWidget(view)

        self.workspace_stack.setCurrentWidget(view)
        self._active_view = view
        self._active_module_id = module_id
        view.on_activated()

        module = self._module_manager.get_module(module_id)
        actions = module.get_toolbar_actions() if module is not None else view.get_ribbon_actions()
        self.button_bar.set_actions(actions)
        self._apply_configured_toolbar_style()
        self.button_bar.refresh_icons()
        self._update_module_dock(module_id, view)
        self._update_module_menus(module_id)
        self._update_module_status_bar(module_id)
        self.update_window_title()

        if module_id in self.nav_sidebar.module_ids:
            self.nav_sidebar.set_active_module(module_id)

        self._event_bus.active_module_changed.emit(module_id)
        return True

    def _on_inspector_action_toggled(self, checked: bool) -> None:
        self._event_bus.message_inspector_toggled.emit(bool(checked))

    def _sync_inspector_action_checked(self, is_open: bool) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.toggle_inspector_action):
            return
        if self.toggle_inspector_action.isChecked() != bool(is_open):
            self.toggle_inspector_action.blockSignals(True)
            self.toggle_inspector_action.setChecked(bool(is_open))
            self.toggle_inspector_action.blockSignals(False)

    def _on_mqtt_status_changed(self, state: str) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.toggle_inspector_action):
            return
        is_connected = state.strip().lower() == "connected"
        self.toggle_inspector_action.setEnabled(is_connected)

    def open_help(
        self,
        topic_id: str | None = None,
        active_module_id: str | None = None,
    ) -> HelpDialog:
        """Open the modeless Help Browser, defaulting to the currently active module."""
        if self._help_dialog is None or not shiboken6.isValid(self._help_dialog):
            self._help_dialog = HelpDialog(
                help_registry=self._help_registry,
                module_manager=self._module_manager,
                theme_manager=self._theme_manager,
                icon_manager=self._icon_manager,
                event_bus=self._event_bus,
                parent=self,
            )
        resolved_module_id = (
            active_module_id
            if active_module_id is not None
            else (self._active_module_id if topic_id is None else None)
        )
        self._help_dialog.open_help(topic_id=topic_id, active_module_id=resolved_module_id)
        return self._help_dialog

    def _show_help_dialog(self) -> None:
        """Open the unified, context-sensitive ModuSlot Help Browser."""
        self.open_help()

    def _on_help_requested(self, topic_id: str) -> None:
        """Open the Help Browser to ``topic_id`` when requested via ``EventBus.help_requested``."""
        base_topic = topic_id.split("#", 1)[0].strip() if topic_id else None
        self.open_help(topic_id=base_topic or None)

    def _show_about_dialog(self) -> int:
        dialog = AboutDialog(
            theme_manager=self._theme_manager,
            i18n=self._i18n,
            parent=self,
        )
        return dialog.exec()

    def _on_preferences_requested(self, module_id: str) -> None:
        """Open the Preferences dialog focused on ``module_id`` when requested via EventBus."""
        self.open_preferences_dialog(module_id=module_id or None)

    def open_preferences_dialog(self, module_id: str | None = None) -> int:
        """Open the modal multi-tab Preferences dialog, optionally selecting ``module_id``."""
        dialog = PreferencesDialog(
            config_manager=self._config_manager,
            theme_manager=self._theme_manager,
            i18n=self._i18n,
            event_bus=self._event_bus,
            module_manager=self._module_manager,
            nav_sidebar=self.nav_sidebar,
            parent=self,
        )
        if module_id:
            dialog.select_module_page(module_id)
        dialog.accepted.connect(self.refresh_sidebar_modules)
        return dialog.exec()

    def _get_dirty_views(self) -> list[tuple[str, BaseView]]:
        dirty: list[tuple[str, BaseView]] = []
        for module_id in self._module_manager.get_all_modules():
            view = self._module_manager.get_view(module_id)
            if view is not None and view.is_dirty():
                dirty.append((module_id, view))
        return dirty

    def _prompt_unsaved_changes(
        self,
        dirty_views: list[tuple[str, BaseView]],
    ) -> QMessageBox.StandardButton:
        names = ", ".join(mod_id for mod_id, _ in dirty_views)
        return QMessageBox.question(
            self,
            "Unsaved Changes",
            f"Save unsaved changes before closing ({names})?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        """Prompt for unsaved documents and cleanly shut down services on exit."""
        dirty_views = self._get_dirty_views()
        if dirty_views:
            choice = self._prompt_unsaved_changes(dirty_views)
            if choice == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return
            if choice == QMessageBox.StandardButton.Save:
                docs_dir = paths.get_documents_dir()
                docs_dir.mkdir(parents=True, exist_ok=True)
                for module_id, view in dirty_views:
                    view.save_document(docs_dir / f"{module_id}.moduslot")

        if self._help_dialog is not None and shiboken6.isValid(self._help_dialog):
            self._help_dialog.close()
        if shiboken6.isValid(self.inspector_window) and self.inspector_window.isVisible():
            self.inspector_window.close()
        self._persist_ui_visibility()
        if not self._shutdown_performed:
            self._shutdown_performed = True
            app = QApplication.instance()
            if isinstance(app, ModuSlotApplication) and app._module_manager is self._module_manager:
                app.safe_shutdown()
            else:
                perform_safe_shutdown(
                    module_manager=self._module_manager,
                    mqtt_service=self._mqtt_service,
                    db_manager=self._db_manager,
                )

        for widget in list(QApplication.topLevelWidgets()):
            if widget is not self and shiboken6.isValid(widget) and widget.isVisible():
                widget.close()

        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep the floating ToastManager anchored to the top-right corner."""
        super().resizeEvent(event)
        self.toast_manager.reposition()
