"""Responsive dark card workspace view for the default Dashboard module."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from modules.dashboard.engine import DashboardEngine
from slotforge.core.i18n import I18nManager, get_i18n
from slotforge.modules.base import BaseView
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.icons import get_icon_manager

CANVAS_BG = "#0B0F19"
SURFACE_BG = "#111827"
CARD_BG = "#1F2937"
BORDER_COLOR = "#374151"
ACCENT_BLUE = "#0284C7"
ACCENT_LIGHT = "#38BDF8"

_VIEW_STYLESHEET = f"""
QWidget#DashboardView, QScrollArea#DashboardScrollArea, QWidget#DashboardCanvas {{
    background-color: {CANVAS_BG};
    color: #F9FAFB;
}}
QFrame.dashboardCard {{
    background-color: {CARD_BG};
    border: 1px solid {BORDER_COLOR};
    border-radius: 8px;
}}
QLabel.cardTitle {{
    color: {ACCENT_LIGHT};
    font-size: 15px;
    font-weight: 700;
}}
QLabel.metricValue {{
    color: #F9FAFB;
    font-size: 16px;
    font-weight: 600;
}}
QLabel.mutedText {{
    color: #9CA3AF;
    font-size: 12px;
}}
QPushButton.quickLaunchBtn {{
    background-color: {ACCENT_BLUE};
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 10px 16px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton.quickLaunchBtn:hover {{
    background-color: {ACCENT_LIGHT};
    color: #0B0F19;
}}
QListWidget {{
    background-color: {SURFACE_BG};
    border: 1px solid {BORDER_COLOR};
    border-radius: 6px;
    color: #F9FAFB;
    padding: 4px;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 4px;
}}
QListWidget::item:hover {{
    background-color: {CARD_BG};
}}
"""


def _format_lap_ms(lap_time_ms: int) -> str:
    """Format a lap time in milliseconds as ``S.mmm s``."""
    return f"{lap_time_ms / 1000.0:.3f} s"


class DashboardView(BaseView):
    """Scrollable dark-card Dashboard workspace view connected to ``DashboardEngine``."""

    track_open_requested = Signal(str)

    def __init__(
        self,
        engine: DashboardEngine,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("DashboardView")
        self.setStyleSheet(_VIEW_STYLESHEET)

        self._dashboard_engine = engine
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._i18n = i18n if i18n is not None else get_i18n()

        self._build_layout()
        self._build_ribbon_actions()
        self._build_dock_widget()

        self._dashboard_engine.summary_updated.connect(self.update_summary)

        if self._dashboard_engine.last_summary:
            self.update_summary(self._dashboard_engine.last_summary)

    def _t(self, key: str, default: str | None = None, **kwargs: Any) -> str:
        return self._i18n.t(key, default=default, **kwargs)

    def _make_card(self, object_name: str, title_text: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setObjectName(object_name)
        card.setProperty("class", "dashboardCard")
        card.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        title = QLabel(title_text, card)
        title.setProperty("class", "cardTitle")
        layout.addWidget(title)
        return card, layout

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("DashboardScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        canvas = QWidget(self.scroll_area)
        canvas.setObjectName("DashboardCanvas")
        canvas_layout = QVBoxLayout(canvas)
        canvas_layout.setContentsMargins(24, 20, 24, 24)
        canvas_layout.setSpacing(16)

        # Header
        self.header_title = QLabel(self._t("dashboard.title", "Dashboard"), canvas)
        self.header_title.setStyleSheet("font-size: 22px; font-weight: 700; color: #F9FAFB;")
        self.header_subtitle = QLabel(
            self._t(
                "dashboard.subtitle",
                "System overview, hardware telemetry status, and quick-launch portal.",
            ),
            canvas,
        )
        self.header_subtitle.setProperty("class", "mutedText")
        canvas_layout.addWidget(self.header_title)
        canvas_layout.addWidget(self.header_subtitle)

        # 2x2 Responsive Card Grid
        grid = QGridLayout()
        grid.setSpacing(16)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # Card 1: Quick Launch
        quick_card, quick_layout = self._make_card(
            "QuickLaunchCard",
            self._t("dashboard.card.quick_launch", "Quick Launch"),
        )
        self.new_track_button = QPushButton(
            self._t("dashboard.action.new_track", "New Track Layout"),
            quick_card,
        )
        self.new_track_button.setObjectName("btn_quick_new_track")
        self.new_track_button.setProperty("class", "quickLaunchBtn")
        self.new_track_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_track_button.clicked.connect(self._on_new_track_clicked)

        self.start_race_button = QPushButton(
            self._t("dashboard.action.start_race", "Start Race Heat"),
            quick_card,
        )
        self.start_race_button.setObjectName("btn_quick_start_race")
        self.start_race_button.setProperty("class", "quickLaunchBtn")
        self.start_race_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_race_button.clicked.connect(self._on_start_race_clicked)

        quick_layout.addWidget(self.new_track_button)
        quick_layout.addWidget(self.start_race_button)
        quick_layout.addStretch(1)
        grid.addWidget(quick_card, 0, 0)

        # Card 2: System Health & Hardware
        health_card, health_layout = self._make_card(
            "SystemHealthCard",
            self._t("dashboard.card.system_health", "System Health & Hardware"),
        )
        status_row = QHBoxLayout()
        self.mqtt_led_label = QLabel("●", health_card)
        self.mqtt_led_label.setObjectName("lbl_mqtt_led")
        self.mqtt_status_chip = QLabel(
            self._t("dashboard.status.broker_offline", "Broker Offline"),
            health_card,
        )
        self.mqtt_status_chip.setObjectName("lbl_mqtt_status")
        status_row.addWidget(self.mqtt_led_label)
        status_row.addWidget(self.mqtt_status_chip)
        status_row.addStretch(1)
        health_layout.addLayout(status_row)

        health_form = QFormLayout()
        health_form.setSpacing(6)
        self.broker_endpoint_label = QLabel("127.0.0.1:1883", health_card)
        self.broker_endpoint_label.setObjectName("lbl_broker_endpoint")
        self.active_threads_label = QLabel("0", health_card)
        self.active_threads_label.setObjectName("lbl_active_threads")
        self.hardware_status_label = QLabel(
            self._t("dashboard.status.hardware_disconnected", "Hardware Disconnected"),
            health_card,
        )
        self.hardware_status_label.setObjectName("lbl_hardware_status")

        health_form.addRow(
            self._t("dashboard.metric.broker_endpoint", "MQTT Broker") + ":",
            self.broker_endpoint_label,
        )
        health_form.addRow(
            self._t("dashboard.metric.active_threads", "Active Worker Threads") + ":",
            self.active_threads_label,
        )
        health_form.addRow("Hardware:", self.hardware_status_label)
        health_layout.addLayout(health_form)
        health_layout.addStretch(1)
        grid.addWidget(health_card, 0, 1)

        # Card 3: Recent Tracks
        tracks_card, tracks_layout = self._make_card(
            "RecentTracksCard",
            self._t("dashboard.card.recent_tracks", "Recent Tracks"),
        )
        self.tracks_count_label = QLabel("0", tracks_card)
        self.tracks_count_label.setProperty("class", "mutedText")
        tracks_layout.addWidget(self.tracks_count_label)

        self.recent_tracks_list = QListWidget(tracks_card)
        self.recent_tracks_list.setObjectName("list_recent_tracks")
        self.recent_tracks_list.itemClicked.connect(self._on_recent_track_clicked)
        tracks_layout.addWidget(self.recent_tracks_list, 1)
        grid.addWidget(tracks_card, 1, 0)

        # Card 4: High Scores & Leaderboard
        records_card, records_layout = self._make_card(
            "LeaderboardCard",
            self._t("dashboard.card.leaderboard", "High Scores & Leaderboard"),
        )
        self.fastest_lap_badge = QLabel(
            self._t("dashboard.metric.no_records", "No race records yet"),
            records_card,
        )
        self.fastest_lap_badge.setObjectName("lbl_fastest_lap")
        self.fastest_lap_badge.setProperty("class", "metricValue")
        records_layout.addWidget(self.fastest_lap_badge)

        stats_row = QHBoxLayout()
        self.total_heats_label = QLabel(
            f"{self._t('dashboard.metric.total_heats', 'Completed Heats')}: 0",
            records_card,
        )
        self.total_laps_label = QLabel(
            f"{self._t('dashboard.metric.total_laps', 'Recorded Laps')}: 0",
            records_card,
        )
        self.total_heats_label.setProperty("class", "mutedText")
        self.total_laps_label.setProperty("class", "mutedText")
        stats_row.addWidget(self.total_heats_label)
        stats_row.addWidget(self.total_laps_label)
        stats_row.addStretch(1)
        records_layout.addLayout(stats_row)

        self.leaderboard_list = QListWidget(records_card)
        self.leaderboard_list.setObjectName("list_leaderboard")
        records_layout.addWidget(self.leaderboard_list, 1)
        grid.addWidget(records_card, 1, 1)

        canvas_layout.addLayout(grid, 1)
        self.scroll_area.setWidget(canvas)
        outer.addWidget(self.scroll_area)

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
        title.setStyleSheet(f"font-weight: 700; color: {ACCENT_LIGHT}; font-size: 13px;")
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

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return contextual actions for the 76px Ribbon."""
        return [self.refresh_action, self.docs_action, self.diagnostics_action]

    def get_dock_widget(self) -> QWidget | None:
        """Return the compact system info summary pane for the Right Properties Dock."""
        return self._dock_widget

    def on_activated(self) -> None:
        """Refresh statistics whenever the user navigates back to the Dashboard."""
        super().on_activated()
        self._dashboard_engine.refresh_summary()

    def update_summary(self, summary: dict[str, Any]) -> None:
        """Update all dashboard cards and the system info dock from an engine summary payload."""
        hardware = summary.get("hardware_status", {})
        mqtt_status = str(hardware.get("mqtt_status", "disconnected")).lower()
        endpoint = str(hardware.get("broker_endpoint", "127.0.0.1:1883"))
        active_threads = int(hardware.get("active_threads", 0))

        self.broker_endpoint_label.setText(endpoint)
        self.active_threads_label.setText(str(active_threads))

        if mqtt_status == "connected":
            led_color = "#10B981"
            chip_text = self._t("dashboard.status.broker_active", "Broker Active")
            hw_text = self._t("dashboard.status.hardware_connected", "Hardware Connected")
        elif mqtt_status == "connecting":
            led_color = "#F59E0B"
            chip_text = self._t("dashboard.status.broker_connecting", "Broker Connecting")
            hw_text = self._t("dashboard.status.hardware_disconnected", "Hardware Disconnected")
        elif mqtt_status == "error":
            led_color = "#EF4444"
            chip_text = self._t("dashboard.status.broker_error", "Broker Error")
            hw_text = self._t("dashboard.status.hardware_disconnected", "Hardware Disconnected")
        else:
            led_color = "#EF4444"
            chip_text = self._t("dashboard.status.broker_offline", "Broker Offline")
            hw_text = self._t("dashboard.status.hardware_disconnected", "Hardware Disconnected")

        self.mqtt_led_label.setStyleSheet(f"color: {led_color}; font-size: 16px;")
        self.mqtt_status_chip.setText(chip_text)
        self.hardware_status_label.setText(hw_text)

        # Recent Tracks
        tracks_count = int(summary.get("tracks_count", 0))
        self.tracks_count_label.setText(
            f"{self._t('dashboard.metric.tracks_count', 'Saved Track Layouts')}: {tracks_count}"
        )
        self.recent_tracks_list.clear()
        recent_tracks = summary.get("recent_tracks", [])
        if not recent_tracks:
            placeholder = QListWidgetItem(
                self._t("dashboard.metric.no_tracks", "No saved track layouts found")
            )
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.recent_tracks_list.addItem(placeholder)
        else:
            for track in recent_tracks:
                pieces_text = self._t(
                    "dashboard.metric.pieces",
                    "{count} pieces",
                    count=int(track.get("piece_count", 0)),
                )
                label = (
                    f"{track.get('filename', '')}  •  {pieces_text}"
                    f"  •  {track.get('modified_date', '')}"
                )
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, str(track.get("path", "")))
                self.recent_tracks_list.addItem(item)

        # Race Statistics & Leaderboard
        race_stats = summary.get("race_stats", {})
        total_heats = int(race_stats.get("total_heats", 0))
        total_laps = int(race_stats.get("total_laps", 0))
        self.total_heats_label.setText(
            f"{self._t('dashboard.metric.total_heats', 'Completed Heats')}: {total_heats}"
        )
        self.total_laps_label.setText(
            f"{self._t('dashboard.metric.total_laps', 'Recorded Laps')}: {total_laps}"
        )

        fastest = race_stats.get("fastest_lap")
        if isinstance(fastest, dict):
            driver = str(fastest.get("driver", "Unknown"))
            lap_str = _format_lap_ms(int(fastest.get("lap_time_ms", 0)))
            date_str = str(fastest.get("date", ""))
            suffix = f" ({date_str})" if date_str else ""
            self.fastest_lap_badge.setText(f"{driver} — {lap_str}{suffix}")
        else:
            self.fastest_lap_badge.setText(
                self._t("dashboard.metric.no_records", "No race records yet")
            )

        self.leaderboard_list.clear()
        leaderboard = race_stats.get("leaderboard", [])
        if not leaderboard:
            empty_item = QListWidgetItem(
                self._t("dashboard.metric.no_records", "No race records yet")
            )
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.leaderboard_list.addItem(empty_item)
        else:
            for rank, entry in enumerate(leaderboard, start=1):
                driver = str(entry.get("driver", "Unknown"))
                best_str = _format_lap_ms(int(entry.get("best_lap_ms", 0)))
                laps = int(entry.get("lap_count", 0))
                self.leaderboard_list.addItem(
                    QListWidgetItem(f"#{rank}  {driver}  —  {best_str}  ({laps} laps)")
                )

        # Dock summary
        self.dock_broker_value.setText(f"{endpoint} ({mqtt_status})")
        self.dock_threads_value.setText(str(active_threads))
        self.dock_tracks_value.setText(str(tracks_count))
        self.dock_laps_value.setText(str(total_laps))

    def _on_new_track_clicked(self) -> None:
        self._event_bus.active_module_changed.emit("track_designer")

    def _on_start_race_clicked(self) -> None:
        self._event_bus.active_module_changed.emit("race_manager")

    def _on_recent_track_clicked(self, item: QListWidgetItem) -> None:
        track_path = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(track_path, str) or not track_path:
            return
        self.track_open_requested.emit(track_path)
        self._event_bus.active_module_changed.emit("track_designer")

    def _on_refresh_triggered(self) -> None:
        self._dashboard_engine.refresh_summary()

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
                f"Tracks: {summary.get('tracks_count', 0)}"
            ),
            "info",
        )
