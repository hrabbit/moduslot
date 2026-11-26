"""Responsive theme-aware modular widget aggregator view for the Dashboard module."""

from __future__ import annotations

import contextlib
from typing import Any

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.dashboard.engine import DashboardEngine
from modules.dashboard.widgets.system_status import SystemStatusWidget
from slotforge.core.config import ConfigManager, get_config_manager
from slotforge.core.i18n import I18nManager, get_i18n
from slotforge.core.logger import get_logger
from slotforge.core.theme import ThemeManager
from slotforge.modules.base import BaseView, ModuleState
from slotforge.modules.loader import ModuleManager, get_module_manager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.services.mqtt_service import MqttService, get_mqtt_service
from slotforge.ui.icons import get_icon_manager

_logger = get_logger("modules.dashboard.view")

DASHBOARD_GRID_COLUMNS = 2


def _build_dashboard_stylesheet(tokens: dict[str, str]) -> str:
    """Compile a dynamic Dashboard QSS stylesheet from active ``ThemeManager`` tokens."""
    bg_canvas = tokens["bg_canvas"]
    bg_surface = tokens["bg_surface"]
    bg_card = tokens["bg_card"]
    border_subtle = tokens["border_subtle"]
    border_focused = tokens["border_focused"]
    text_primary = tokens["text_primary"]
    text_secondary = tokens["text_secondary"]
    accent_electric = tokens["accent_electric"]

    return f"""
QWidget#DashboardView, QScrollArea#DashboardScrollArea, QWidget#DashboardCanvas {{
    background-color: {bg_canvas};
    color: {text_primary};
}}
QFrame[cardRole="dashboard_card"] {{
    background-color: {bg_card};
    border: 1px solid {border_subtle};
    border-radius: 8px;
    color: {text_primary};
}}
QFrame[cardRole="dashboard_card"] QWidget {{
    color: {text_primary};
}}
QFrame[cardRole="dashboard_card"] QLabel {{
    background-color: transparent;
    color: {text_primary};
}}
QLabel#dashboard_header_title {{
    background-color: transparent;
    color: {text_primary};
    font-size: 22px;
    font-weight: 700;
}}
QLabel#dashboard_header_subtitle {{
    background-color: transparent;
    color: {text_secondary};
    font-size: 12px;
}}
QLabel[role="card_title"] {{
    background-color: transparent;
    color: {border_focused};
    font-size: 15px;
    font-weight: 700;
}}
QLabel[role="metric_value"] {{
    background-color: transparent;
    color: {text_primary};
    font-size: 16px;
    font-weight: 600;
}}
QLabel[role="muted"] {{
    background-color: transparent;
    color: {text_secondary};
    font-size: 12px;
}}
QLabel#dashboard_dock_title {{
    background-color: transparent;
    color: {border_focused};
    font-size: 13px;
    font-weight: 700;
}}
QPushButton[role="quick_launch"] {{
    background-color: {accent_electric};
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton[role="quick_launch"]:hover {{
    background-color: {border_focused};
    color: #FFFFFF;
}}
QPushButton[role="secondary_action"] {{
    background-color: {bg_surface};
    color: {text_primary};
    border: 1px solid {border_subtle};
    border-radius: 6px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton[role="secondary_action"]:hover {{
    border-color: {accent_electric};
    color: {border_focused};
}}
"""


class DashboardView(BaseView):
    """Scrollable modular widget aggregator Dashboard view adhering to microkernel isolation."""

    def __init__(
        self,
        engine: DashboardEngine,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        theme_manager: ThemeManager | None = None,
        module_manager: ModuleManager | None = None,
        mqtt_service: MqttService | None = None,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("DashboardView")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._dashboard_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._theme_manager = (
            theme_manager if theme_manager is not None else ThemeManager.get_theme_manager()
        )
        self._module_manager = (
            module_manager if module_manager is not None else get_module_manager()
        )
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )

        self._current_tokens: dict[str, str] = {}
        self._module_cards: dict[str, QFrame] = {}
        self._mounted_widgets: dict[str, QWidget] = {}

        self._build_layout()
        self._build_ribbon_actions()
        self._build_dock_widget()
        self._apply_theme()

        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self._dashboard_engine.summary_updated.connect(self.update_summary)
        self._module_manager.module_loaded.connect(self._on_modules_changed)
        self._module_manager.module_unloaded.connect(self._on_modules_changed)
        self._event_bus.preferences_updated.connect(self._on_preferences_updated)
        self._event_bus.module_order_changed.connect(self._on_module_order_changed)

        self.refresh_widgets()
        if self._dashboard_engine.last_summary:
            self.update_summary(self._dashboard_engine.last_summary)

    @property
    def current_palette_tokens(self) -> dict[str, str]:
        """Return a copy of the ``ThemeManager`` palette tokens currently applied."""
        return dict(self._current_tokens)

    @property
    def module_cards(self) -> dict[str, QFrame]:
        """Return a mapping of mounted module IDs to their styled card wrappers."""
        return dict(self._module_cards)

    def get_mounted_module_ids(self) -> list[str]:
        """Return the ordered list of module IDs currently contributing dashboard cards."""
        return list(self._module_cards.keys())

    def get_mounted_widget(self, module_id: str) -> QWidget | None:
        """Return the raw widget contributed by ``module_id``, or ``None`` if not mounted."""
        return self._mounted_widgets.get(module_id)

    def _t(self, key: str, default: str | None = None, **kwargs: Any) -> str:
        return self._i18n.t(key, default=default, **kwargs)

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        """Re-apply theme tokens whenever ``ThemeManager`` switches styles or palettes."""
        if not shiboken6.isValid(self):
            return
        self._apply_theme()

    def _apply_theme(self) -> None:
        """Re-evaluate card, surface, border, and text colors from ``ThemeManager``."""
        tokens = self._theme_manager.get_tokens()
        self._current_tokens = dict(tokens)
        self.setStyleSheet(_build_dashboard_stylesheet(tokens))

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("DashboardScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        self._canvas = QWidget(self.scroll_area)
        self._canvas.setObjectName("DashboardCanvas")
        self._canvas.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        canvas_layout = QVBoxLayout(self._canvas)
        canvas_layout.setContentsMargins(24, 20, 24, 24)
        canvas_layout.setSpacing(16)

        # Header
        self.header_title = QLabel(self._t("dashboard.title", "Dashboard"), self._canvas)
        self.header_title.setObjectName("dashboard_header_title")
        self.header_subtitle = QLabel(
            self._t(
                "dashboard.subtitle",
                "System overview, hardware telemetry status, and modular workspace portal.",
            ),
            self._canvas,
        )
        self.header_subtitle.setObjectName("dashboard_header_subtitle")
        canvas_layout.addWidget(self.header_title)
        canvas_layout.addWidget(self.header_subtitle)

        # Dynamic responsive widget grid
        self.widget_grid = QGridLayout()
        self.widget_grid.setSpacing(16)
        for col in range(DASHBOARD_GRID_COLUMNS):
            self.widget_grid.setColumnStretch(col, 1)

        # Built-in System Status card owned by Dashboard
        self.system_status_widget = SystemStatusWidget(
            mqtt_service=self._mqtt_service,
            module_manager=self._module_manager,
            config_manager=self._config_manager,
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            i18n=self._i18n,
            parent=self._canvas,
        )

        canvas_layout.addLayout(self.widget_grid)
        canvas_layout.addStretch(1)
        self.scroll_area.setWidget(self._canvas)
        outer.addWidget(self.scroll_area)

    def _clear_modular_cards(self) -> None:
        """Detach and dispose of all previously mounted module card containers."""
        # Remove every item from the grid without destroying self.system_status_widget
        while self.widget_grid.count() > 0:
            item = self.widget_grid.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None and widget is not self.system_status_widget:
                widget.hide()

        for module_id, contributed_widget in list(self._mounted_widgets.items()):
            if shiboken6.isValid(contributed_widget):
                contributed_widget.hide()
                contributed_widget.setParent(None)
            card_wrapper = self._module_cards.get(module_id)
            if card_wrapper is not None and shiboken6.isValid(card_wrapper):
                card_wrapper.setParent(None)
                card_wrapper.deleteLater()

        self._mounted_widgets.clear()
        self._module_cards.clear()

    def _wrap_module_widget(self, module_id: str, widget: QWidget) -> QFrame:
        """Wrap a module-contributed widget inside a theme-styled card container."""
        card = QFrame(self._canvas)
        card.setObjectName(f"dashboard_module_card_{module_id}")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setProperty("cardRole", "dashboard_card")
        card.setFrameShape(QFrame.Shape.StyledPanel)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        widget.setParent(card)
        widget.show()
        layout.addWidget(widget)
        return card

    def _get_ordered_enabled_modules(self) -> list[tuple[str, Any]]:
        """Return ``(module_id, module)`` pairs for active, enabled modules in display order."""
        all_modules = self._module_manager.get_all_modules()
        modules_cfg = self._config_manager.load_config().get("modules", {})
        enabled_order = [
            str(mod_id)
            for mod_id in modules_cfg.get("enabled_order", [])
            if isinstance(mod_id, str)
        ]
        disabled_ids = {
            str(mod_id)
            for mod_id in modules_cfg.get("disabled", [])
            if isinstance(mod_id, str) and mod_id != "dashboard"
        }

        ordered_ids: list[str] = []
        for mod_id in enabled_order:
            if mod_id in all_modules and mod_id not in ordered_ids:
                ordered_ids.append(mod_id)
        for mod_id in all_modules:
            if mod_id not in ordered_ids:
                ordered_ids.append(mod_id)

        result: list[tuple[str, Any]] = []
        for mod_id in ordered_ids:
            if mod_id == "dashboard":
                continue
            if mod_id in disabled_ids or self._module_manager.is_disabled(mod_id):
                continue
            module = all_modules[mod_id]
            if module.state in {ModuleState.DISABLED, ModuleState.ERROR, ModuleState.UNLOADED}:
                continue
            result.append((mod_id, module))
        return result

    def refresh_widgets(self) -> None:
        """Rebuild the Dashboard grid with built-in System Status and active module cards."""
        if not shiboken6.isValid(self):
            return

        self._clear_modular_cards()

        # Mount built-in System Status card first
        self.system_status_widget.refresh()
        self.system_status_widget.show()
        self.widget_grid.addWidget(self.system_status_widget, 0, 0)

        slot_index = 1
        for module_id, module in self._get_ordered_enabled_modules():
            try:
                contributed = module.get_dashboard_widget()
            except Exception as exc:
                _logger.warning(
                    "Module %r raised an error in get_dashboard_widget(): %s",
                    module_id,
                    exc,
                )
                continue

            if contributed is None:
                continue

            card_wrapper = self._wrap_module_widget(module_id, contributed)
            row = slot_index // DASHBOARD_GRID_COLUMNS
            col = slot_index % DASHBOARD_GRID_COLUMNS
            self.widget_grid.addWidget(card_wrapper, row, col)
            self._module_cards[module_id] = card_wrapper
            self._mounted_widgets[module_id] = contributed
            slot_index += 1

    def _on_modules_changed(self, _module_id: str) -> None:
        self.refresh_widgets()

    def _on_module_order_changed(self, _order: list[str]) -> None:
        self.refresh_widgets()

    def _on_preferences_updated(self, _config: dict[str, object]) -> None:
        self.refresh_widgets()

    def _build_ribbon_actions(self) -> None:
        self.refresh_action = QAction(
            self._t("dashboard.action.refresh", "Refresh Statistics"),
            self,
        )
        self.refresh_action.triggered.connect(self._on_refresh_triggered)

        self.docs_action = QAction(
            self._t("dashboard.action.docs", "Open Documentation"),
            self,
        )
        self.docs_action.triggered.connect(self._on_docs_triggered)

        self.diagnostics_action = QAction(
            self._t("dashboard.action.diagnostics", "System Diagnostics"),
            self,
        )
        self.diagnostics_action.triggered.connect(self._on_diagnostics_triggered)

        self.refresh_action.setProperty("sf_icon_name", "refresh")
        self.docs_action.setProperty("sf_icon_name", "documentation")
        self.diagnostics_action.setProperty("sf_icon_name", "diagnostics")
        self._apply_ribbon_icons()
        get_icon_manager().icons_updated.connect(self._apply_ribbon_icons)

    def _apply_ribbon_icons(self) -> None:
        if not shiboken6.isValid(self):
            return
        icon_mgr = get_icon_manager()
        self.refresh_action.setIcon(icon_mgr.get_icon("refresh"))
        self.docs_action.setIcon(icon_mgr.get_icon("documentation"))
        self.diagnostics_action.setIcon(icon_mgr.get_icon("diagnostics"))

    def _build_dock_widget(self) -> None:
        self._dock_widget = QWidget(self)
        self._dock_widget.setObjectName("DashboardSystemInfoDock")
        dock_layout = QVBoxLayout(self._dock_widget)
        dock_layout.setContentsMargins(12, 12, 12, 12)
        dock_layout.setSpacing(8)

        title = QLabel(self._t("dashboard.dock.title", "System Info"), self._dock_widget)
        title.setObjectName("dashboard_dock_title")
        dock_layout.addWidget(title)

        form = QFormLayout()
        self.dock_broker_value = QLabel("-", self._dock_widget)
        self.dock_threads_value = QLabel("-", self._dock_widget)
        self.dock_tracks_value = QLabel("0", self._dock_widget)
        self.dock_laps_value = QLabel("0", self._dock_widget)

        form.addRow("Broker:", self.dock_broker_value)
        form.addRow("Threads:", self.dock_threads_value)
        form.addRow("Tracks:", self.dock_tracks_value)
        form.addRow("Laps:", self.dock_laps_value)
        dock_layout.addLayout(form)
        dock_layout.addStretch(1)
        # Keep hidden unless explicitly mounted into a dock host so it never overlaps (0, 0)
        self._dock_widget.hide()

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return contextual actions for the top toolbar."""
        return [self.refresh_action, self.docs_action, self.diagnostics_action]

    def get_dock_widget(self) -> QWidget | None:
        """Return the compact system info summary pane."""
        return self._dock_widget

    def on_activated(self) -> None:
        """Refresh statistics and dynamically re-aggregate module cards on view activation."""
        super().on_activated()
        self._dashboard_engine.refresh_summary()
        self.refresh_widgets()

    def update_summary(self, summary: dict[str, Any]) -> None:
        """Update system status telemetry and dock metrics from an engine summary payload."""
        hardware = summary.get("hardware_status", {})
        mqtt_status = str(hardware.get("mqtt_status", "disconnected")).lower()
        endpoint = str(hardware.get("broker_endpoint", "127.0.0.1:1883"))
        active_threads = int(hardware.get("active_threads", 0))
        tracks_count = int(summary.get("tracks_count", 0))
        race_stats = summary.get("race_stats", {})
        total_laps = int(race_stats.get("total_laps", 0))

        self.system_status_widget.update_mqtt_status(mqtt_status)

        self.dock_broker_value.setText(f"{endpoint} ({mqtt_status})")
        self.dock_threads_value.setText(str(active_threads))
        self.dock_tracks_value.setText(str(tracks_count))
        self.dock_laps_value.setText(str(total_laps))

    def _on_refresh_triggered(self) -> None:
        self._dashboard_engine.refresh_summary()
        self.refresh_widgets()

    def _on_docs_triggered(self) -> None:
        self._event_bus.toast_requested.emit(
            "Documentation",
            "SlotForge documentation is available in the project docs directory.",
            "info",
        )

    def _on_diagnostics_triggered(self) -> None:
        summary = self._dashboard_engine.refresh_summary()
        hw = summary.get("hardware_status", {})
        self._event_bus.toast_requested.emit(
            "System Diagnostics",
            (
                f"MQTT: {hw.get('mqtt_status', 'unknown')} | "
                f"Threads: {hw.get('active_threads', 0)} | "
                f"Cards: {len(self._module_cards)}"
            ),
            "info",
        )

    def cleanup(self) -> None:
        """Disconnect signal handlers cleanly."""
        self.system_status_widget.cleanup()
        with contextlib.suppress(RuntimeError, TypeError):
            self._theme_manager.theme_changed.disconnect(self._on_theme_changed)
        with contextlib.suppress(RuntimeError, TypeError):
            self._module_manager.module_loaded.disconnect(self._on_modules_changed)
        with contextlib.suppress(RuntimeError, TypeError):
            self._module_manager.module_unloaded.disconnect(self._on_modules_changed)
        with contextlib.suppress(RuntimeError, TypeError):
            self._event_bus.preferences_updated.disconnect(self._on_preferences_updated)
        with contextlib.suppress(RuntimeError, TypeError):
            self._event_bus.module_order_changed.disconnect(self._on_module_order_changed)
