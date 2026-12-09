"""Standalone modeless pop-out MQTT Message Inspector window."""

from __future__ import annotations

import json

import shiboken6
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from moduslot.core.i18n import get_i18n
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import (
    MqttMessage,
    MqttService,
    _is_toast_topic,
    get_mqtt_service,
)
from moduslot.ui.icons import IconManager

DEFAULT_WINDOW_WIDTH_PX = 920
DEFAULT_WINDOW_HEIGHT_PX = 620
MIN_WINDOW_WIDTH_PX = 640
MIN_WINDOW_HEIGHT_PX = 420
_COLUMNS = ("Timestamp", "Dir", "Topic", "Payload", "QoS", "Retain")
STANDARD_PUBLISH_TOPICS: tuple[str, ...] = (
    "moduslot/toast",
    "moduslot/hardware/lane/1/trigger",
    "moduslot/hardware/lane/2/trigger",
    "moduslot/hardware/track/power",
    "moduslot/diagnostics/ping",
)
PRESET_TOAST_TOPIC = "moduslot/toast"
PRESET_TOAST_PAYLOAD = json.dumps(
    {
        "title": "Test Toast",
        "message": "Hardware telemetry connected!",
        "level": "success",
    }
)
PRESET_LAP1_TOPIC = "moduslot/hardware/lane/1/trigger"
PRESET_LAP1_PAYLOAD = json.dumps({"lane": 1, "timestamp": 12345.67})
OFFLINE_WARNING_MESSAGE = "Broker is currently offline. Start the service first."


def _format_payload_detail(payload: str) -> str:
    """Pretty-format JSON payloads, falling back to raw text."""
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return payload
    return json.dumps(parsed, indent=2, sort_keys=True)


class MessageInspectorWindow(QWidget):
    """Standalone modeless pop-out window for inspecting and publishing MQTT telemetry."""

    visibility_changed = Signal(bool)

    def __init__(
        self,
        event_bus: EventBus | None = None,
        mqtt_service: MqttService | None = None,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("MessageInspectorWindow")
        self.setWindowTitle(get_i18n().t("core.message_inspector", default="Message Inspector"))
        self.resize(DEFAULT_WINDOW_WIDTH_PX, DEFAULT_WINDOW_HEIGHT_PX)
        self.setMinimumSize(MIN_WINDOW_WIDTH_PX, MIN_WINDOW_HEIGHT_PX)

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._is_open = False
        self._visible_messages: list[MqttMessage] = []

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 8, 10, 8)
        root_layout.setSpacing(8)

        # Offline status banner (shown whenever Message service is not connected)
        self.offline_banner = QLabel(OFFLINE_WARNING_MESSAGE, self)
        self.offline_banner.setObjectName("inspector_offline_banner")
        self.offline_banner.setWordWrap(True)
        root_layout.addWidget(self.offline_banner)

        # Top control strip
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(8)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("inspector_search_input")
        self.search_input.setPlaceholderText("Filter topic or payload...")
        self.search_input.textChanged.connect(self.refresh_table)

        self.prefix_combo = QComboBox(self)
        self.prefix_combo.setObjectName("inspector_prefix_combo")
        self.prefix_combo.setEditable(True)
        self.prefix_combo.addItems(["", "moduslot/", "sensors/", "track/"])
        self.prefix_combo.currentTextChanged.connect(self.refresh_table)

        self.clear_btn = QPushButton("Clear", self)
        self.clear_btn.setObjectName("inspector_clear_btn")
        self.clear_btn.clicked.connect(self._on_clear_clicked)

        self.auto_scroll_checkbox = QCheckBox("Auto-scroll", self)
        self.auto_scroll_checkbox.setObjectName("inspector_autoscroll_cb")
        self.auto_scroll_checkbox.setChecked(True)

        self.toggle_publisher_btn = QPushButton("Publish...", self)
        self.toggle_publisher_btn.setObjectName("inspector_toggle_publisher_btn")
        self.toggle_publisher_btn.setCheckable(True)
        self.toggle_publisher_btn.setChecked(True)
        self.toggle_publisher_btn.toggled.connect(self._on_publisher_toggled)

        self.close_btn = QPushButton("Close", self)
        self.close_btn.setObjectName("inspector_close_btn")
        self.close_btn.clicked.connect(self._on_close_clicked)

        controls_layout.addWidget(self.search_input, 2)
        controls_layout.addWidget(self.prefix_combo, 1)
        controls_layout.addWidget(self.clear_btn)
        controls_layout.addWidget(self.auto_scroll_checkbox)
        controls_layout.addWidget(self.toggle_publisher_btn)
        controls_layout.addWidget(self.close_btn)
        root_layout.addLayout(controls_layout)

        # Collapsible compact Publish Test Message bar
        self.publisher_bar = QWidget(self)
        self.publisher_bar.setObjectName("inspector_publisher_bar")
        pub_layout = QHBoxLayout(self.publisher_bar)
        pub_layout.setContentsMargins(0, 0, 0, 0)
        pub_layout.setSpacing(6)

        self.publish_topic_combo = QComboBox(self.publisher_bar)
        self.publish_topic_combo.setObjectName("inspector_publish_topic_combo")
        self.publish_topic_combo.setEditable(True)
        self.publish_topic_combo.addItems(list(STANDARD_PUBLISH_TOPICS))

        self.publish_payload_input = QLineEdit(self.publisher_bar)
        self.publish_payload_input.setObjectName("inspector_publish_payload_input")
        self.publish_payload_input.setPlaceholderText(
            '{"title": "Test", "message": "Hello from MQTT!", "level": "info"}'
        )
        self.publish_payload_input.returnPressed.connect(self._on_publish_clicked)

        self.preset_toast_btn = QPushButton("Preset: Toast", self.publisher_bar)
        self.preset_toast_btn.setObjectName("inspector_preset_toast_btn")
        self.preset_toast_btn.clicked.connect(self._apply_toast_preset)

        self.preset_lap1_btn = QPushButton("Preset: Lap 1 Trigger", self.publisher_bar)
        self.preset_lap1_btn.setObjectName("inspector_preset_lap1_btn")
        self.preset_lap1_btn.clicked.connect(self._apply_lap1_preset)

        self.publish_btn = QPushButton("Publish", self.publisher_bar)
        self.publish_btn.setObjectName("inspector_publish_btn")
        self.publish_btn.setIconSize(QSize(16, 16))
        self.publish_btn.clicked.connect(self._on_publish_clicked)
        self._refresh_publish_icon()

        pub_layout.addWidget(self.publish_topic_combo, 2)
        pub_layout.addWidget(self.publish_payload_input, 3)
        pub_layout.addWidget(self.preset_toast_btn)
        pub_layout.addWidget(self.preset_lap1_btn)
        pub_layout.addWidget(self.publish_btn)
        root_layout.addWidget(self.publisher_bar)

        # Split telemetry table and payload detail pane
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        self.table = QTableWidget(0, len(_COLUMNS), splitter)
        self.table.setObjectName("inspector_table")
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)

        self.detail_pane = QPlainTextEdit(splitter)
        self.detail_pane.setObjectName("inspector_detail_pane")
        self.detail_pane.setReadOnly(True)
        self.detail_pane.setPlaceholderText("Select a message row to inspect its payload...")

        splitter.addWidget(self.table)
        splitter.addWidget(self.detail_pane)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root_layout.addWidget(splitter, 1)

        self._mqtt_service.message_received.connect(self._on_mqtt_activity)
        self._mqtt_service.message_published.connect(self._on_mqtt_activity)
        self._event_bus.message_inspector_toggled.connect(self.set_open)
        self._event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
        self._theme_manager.theme_changed.connect(self._apply_theme_styles)

        self._apply_theme_styles()
        self._on_mqtt_status_changed(self._mqtt_service.status)
        self.hide()

    @property
    def is_open(self) -> bool:
        """Return True while the Message Inspector window is visible."""
        return self._is_open

    def _apply_theme_styles(self, *_args: object) -> None:
        """Apply theme-reactive QSS tokens and refresh button icons."""
        if not shiboken6.isValid(self):
            return
        bg_surface = self._theme_manager.get_color_token("bg-surface")
        bg_card = self._theme_manager.get_color_token("bg-card")
        border_warning = self._theme_manager.get_color_token("accent-warning")
        text_primary = self._theme_manager.get_color_token("text-primary")
        self.setStyleSheet(
            f"QWidget#MessageInspectorWindow {{"
            f"  background-color: {bg_surface};"
            f"  color: {text_primary};"
            f"}}"
            f"QLabel#inspector_offline_banner {{"
            f"  background-color: {bg_card};"
            f"  border: 1px solid {border_warning};"
            f"  border-radius: 4px;"
            f"  color: {text_primary};"
            f"  padding: 6px 10px;"
            f"}}"
        )
        self._refresh_publish_icon()

    def _on_mqtt_status_changed(self, state: str) -> None:
        """Show or hide the offline banner based on Message service connection state."""
        if not shiboken6.isValid(self):
            return
        is_connected = state.strip().lower() == "connected"
        self.offline_banner.setVisible(not is_connected)

    def set_open(self, is_open: bool) -> None:
        """Show/focus or hide the standalone Message Inspector window."""
        target = bool(is_open)
        if target:
            was_open = self._is_open
            self._is_open = True
            self._on_mqtt_status_changed(self._mqtt_service.status)
            self.show()
            self.raise_()
            self.activateWindow()
            self.refresh_table()
            if not was_open:
                self.visibility_changed.emit(True)
        else:
            was_open = self._is_open
            self._is_open = False
            self.hide()
            if was_open:
                self.visibility_changed.emit(False)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Hide cleanly on OS titlebar close and synchronize toggle controls."""
        was_open = self._is_open
        self._is_open = False
        event.accept()
        if was_open:
            self.visibility_changed.emit(False)
            self._event_bus.message_inspector_toggled.emit(False)

    def refresh_table(self) -> None:
        """Reload filtered telemetry records from ``MqttService`` into the table."""
        search = self.search_input.text().strip() or None
        prefix = self.prefix_combo.currentText().strip() or None
        messages = self._mqtt_service.get_history(search=search, topic_prefix=prefix)
        self._visible_messages = messages

        self.table.setRowCount(len(messages))
        for row_idx, msg in enumerate(messages):
            direction_badge = "IN" if msg.direction == "incoming" else "OUT"
            values = (
                msg.timestamp.strftime("%H:%M:%S.%f")[:-3],
                direction_badge,
                msg.topic,
                msg.payload,
                str(msg.qos),
                "Yes" if msg.retain else "No",
            )
            for col_idx, val in enumerate(values):
                self.table.setItem(row_idx, col_idx, QTableWidgetItem(val))

        if not messages:
            self.detail_pane.clear()
        elif self.auto_scroll_checkbox.isChecked():
            self.table.scrollToBottom()

    def _on_mqtt_activity(self, _message: MqttMessage) -> None:
        self.refresh_table()

    def _on_selection_changed(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._visible_messages):
            self.detail_pane.setPlainText(
                _format_payload_detail(self._visible_messages[row].payload)
            )
        else:
            self.detail_pane.clear()

    def _refresh_publish_icon(self) -> None:
        self.publish_btn.setIcon(IconManager.get_icon("send", size=QSize(16, 16)))

    def _on_publisher_toggled(self, visible: bool) -> None:
        self.publisher_bar.setVisible(visible)

    def _apply_toast_preset(self) -> None:
        self.publish_topic_combo.setCurrentText(PRESET_TOAST_TOPIC)
        self.publish_payload_input.setText(PRESET_TOAST_PAYLOAD)

    def _apply_lap1_preset(self) -> None:
        self.publish_topic_combo.setCurrentText(PRESET_LAP1_TOPIC)
        self.publish_payload_input.setText(PRESET_LAP1_PAYLOAD)

    def _on_publish_clicked(self) -> None:
        topic = self.publish_topic_combo.currentText().strip()
        payload = self.publish_payload_input.text()
        if not topic:
            self._event_bus.toast_requested.emit(
                "Message service",
                "Topic cannot be empty.",
                "warning",
            )
            return

        if self._mqtt_service.status != "connected":
            self._event_bus.toast_requested.emit(
                "Message service",
                OFFLINE_WARNING_MESSAGE,
                "warning",
            )
            return

        published = self._mqtt_service.publish(topic, payload)
        if published:
            self._event_bus.status_badge_updated.emit("mqtt_publisher", f"Published: {topic}")
            if not _is_toast_topic(topic):
                self._event_bus.toast_requested.emit(
                    "Message service",
                    f"Published message to {topic}",
                    "info",
                )
        else:
            self._event_bus.toast_requested.emit(
                "Message service",
                OFFLINE_WARNING_MESSAGE,
                "warning",
            )

    def _on_clear_clicked(self) -> None:
        self._mqtt_service.clear_history()
        self.refresh_table()

    def _on_close_clicked(self) -> None:
        self._event_bus.message_inspector_toggled.emit(False)


# Backward-compatible alias
MessageInspectorDrawer = MessageInspectorWindow
