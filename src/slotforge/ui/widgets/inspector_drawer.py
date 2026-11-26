"""Collapsible slide-out MQTT telemetry inspector drawer."""

from __future__ import annotations

import json

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.services.mqtt_service import (
    MqttMessage,
    MqttService,
    _is_toast_topic,
    get_mqtt_service,
)
from slotforge.ui.icons import IconManager

DRAWER_OPEN_HEIGHT_PX = 240
_COLUMNS = ("Timestamp", "Dir", "Topic", "Payload", "QoS", "Retain")
STANDARD_PUBLISH_TOPICS: tuple[str, ...] = (
    "slotforge/toast",
    "slotforge/hardware/lane/1/trigger",
    "slotforge/hardware/lane/2/trigger",
    "slotforge/hardware/track/power",
    "slotforge/diagnostics/ping",
)
PRESET_TOAST_TOPIC = "slotforge/toast"
PRESET_TOAST_PAYLOAD = json.dumps(
    {
        "title": "Test Toast",
        "message": "Hardware telemetry connected!",
        "level": "success",
    }
)
PRESET_LAP1_TOPIC = "slotforge/hardware/lane/1/trigger"
PRESET_LAP1_PAYLOAD = json.dumps({"lane": 1, "timestamp": 12345.67})
OFFLINE_WARNING_MESSAGE = "Broker is currently offline. Start the service first."


def _format_payload_detail(payload: str) -> str:
    """Pretty-format JSON payloads, falling back to raw text."""
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return payload
    return json.dumps(parsed, indent=2, sort_keys=True)


class MessageInspectorDrawer(QWidget):
    """Bottom-docked collapsible MQTT telemetry inspector drawer."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        mqtt_service: MqttService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("MessageInspectorDrawer")
        self.setStyleSheet(
            "QWidget#MessageInspectorDrawer {"
            "  background-color: #111827;"
            "  border-top: 1px solid #374151;"
            "}"
        )

        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._is_open = False
        self._visible_messages: list[MqttMessage] = []

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 6, 8, 6)
        root_layout.setSpacing(6)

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
        self.prefix_combo.addItems(["", "slotforge/", "sensors/", "track/"])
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

        self.setFixedHeight(0)
        self.hide()

    @property
    def is_open(self) -> bool:
        """Return True while the telemetry drawer is expanded."""
        return self._is_open

    def set_open(self, is_open: bool) -> None:
        """Expand or collapse the drawer."""
        self._is_open = bool(is_open)
        if self._is_open:
            self.setFixedHeight(DRAWER_OPEN_HEIGHT_PX)
            self.show()
            self.refresh_table()
        else:
            self.setFixedHeight(0)
            self.hide()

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
                "MQTT Publisher",
                "Topic cannot be empty.",
                "warning",
            )
            return

        if self._mqtt_service.status != "connected":
            self._event_bus.toast_requested.emit(
                "MQTT Publisher",
                OFFLINE_WARNING_MESSAGE,
                "warning",
            )
            return

        published = self._mqtt_service.publish(topic, payload)
        if published:
            self._event_bus.status_badge_updated.emit("mqtt_publisher", f"Published: {topic}")
            if not _is_toast_topic(topic):
                self._event_bus.toast_requested.emit(
                    "MQTT Published",
                    f"Published message to {topic}",
                    "info",
                )
        else:
            self._event_bus.toast_requested.emit(
                "MQTT Publisher",
                OFFLINE_WARNING_MESSAGE,
                "warning",
            )

    def _on_clear_clicked(self) -> None:
        self._mqtt_service.clear_history()
        self.refresh_table()

    def _on_close_clicked(self) -> None:
        self._event_bus.message_inspector_toggled.emit(False)
