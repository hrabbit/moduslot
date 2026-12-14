"""Modeless tabbed, dynamic, track-aware IO Simulator window."""

from __future__ import annotations

import time
from typing import override

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from modules.iosimulator.service import IoSimulatorEngine
from moduslot.core.i18n import get_i18n
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    TrackIoBinding,
    endpoint_key,
    get_io_registry,
)
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

_FLAG_COLORS: dict[str, tuple[str, str]] = {
    "off": ("#374151", "OFF"),
    "green": ("#22C55E", "GREEN"),
    "yellow": ("#EAB308", "YELLOW"),
    "red": ("#EF4444", "RED"),
    "blue": ("#3B82F6", "BLUE"),
}

_HARDWARE_TYPE_LABELS: dict[str, tuple[str, str]] = {
    "esp32_relay": ("ESP32", "ESP32 Controller"),
    "scalextric_arc_pro": ("ARC PRO", "Scalextric ARC PRO"),
    "carrera_digital": ("Carrera", "Carrera Digital 124/132"),
}

_RACE_CONTROL_COLORS: dict[str, tuple[str, str]] = {
    "off": ("#374151", "IDLE"),
    "idle": ("#374151", "IDLE"),
    "start_seq": ("#22C55E", "START_SEQ"),
    "start": ("#22C55E", "START_SEQ"),
    "paused": ("#EAB308", "PAUSED"),
    "pause": ("#EAB308", "PAUSED"),
    "reset": ("#3B82F6", "RESET"),
}

_DIGITAL_SECTOR_ENDPOINTS: dict[str, int] = {
    "sf_gate": 1,
    "check_lane_1": 2,
    "check_lane_2": 3,
}


def is_address_based_device(device: IoDeviceManifest) -> bool:
    """Return True when ``device`` uses digital car-address (0..7) input events."""
    hw = device.hardware_type.strip().lower()
    mod = device.module_id.strip().lower()
    if "carrera" in hw or "carrera" in mod or "digital" in hw:
        return True
    return any(ep.endpoint_id in _DIGITAL_SECTOR_ENDPOINTS for ep in device.endpoints)


def sector_for_endpoint(endpoint_id: str) -> int | None:
    """Return the digital sector index for ``endpoint_id``, or ``None`` if not a sector gate."""
    return _DIGITAL_SECTOR_ENDPOINTS.get(endpoint_id.strip().lower())


def format_device_type_badge(hardware_type: str, module_id: str) -> tuple[str, str]:
    """Return ``(short_badge, long_title)`` for a registered device manifest."""
    for key in (hardware_type.strip().lower(), module_id.strip().lower()):
        if key in _HARDWARE_TYPE_LABELS:
            return _HARDWARE_TYPE_LABELS[key]
    raw = (hardware_type or module_id or "IO").strip()
    return (raw.upper(), raw.replace("_", " ").title())


def format_input_style_tag(endpoint: IoEndpoint) -> str:
    """Return a concise sensor-type style badge for an input endpoint."""
    ep_id = endpoint.endpoint_id.lower()
    kind = endpoint.kind.lower()
    if "optical" in ep_id or "optical" in kind:
        return "⚡ Optical"
    if ep_id.startswith(("sf_", "sector_", "pit_")):
        return "📡 Gate Trigger"
    return "🔘 Trigger"


def format_binding_text(bindings: list[TrackIoBinding]) -> str:
    """Format active-track binding(s) for display beneath an endpoint control."""
    lines = [
        f'📍 Track: "{b.marker_label}" • {b.part_number} ({b.instance_id}) • '
        f"{b.slot_label} @ {b.offset_mm:.0f} mm"
        for b in bindings
    ]
    return "\n".join(lines)


class _StartGantryStrip(QWidget):
    """Compact 5-LED visual strip for a ``start_gantry`` output endpoint."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.leds: list[QLabel] = []
        for _ in range(5):
            led = QLabel(self)
            led.setFixedSize(16, 16)
            layout.addWidget(led)
            self.leds.append(led)
        self.state_label = QLabel("OFF", self)
        layout.addWidget(self.state_label)
        layout.addStretch(1)
        self.set_state("off")

    def set_state(self, state: str) -> None:
        """Update the 5-LED gantry colors for ``state``."""
        normalized = state.strip().lower()
        self.state_label.setText(normalized.upper())
        colors = ["#374151"] * 5
        if normalized.startswith("red_"):
            try:
                lit = max(0, min(5, int(normalized.split("_")[1])))
            except ValueError:
                lit = 0
            for idx in range(lit):
                colors[idx] = "#EF4444"
        elif normalized == "green":
            colors = ["#22C55E"] * 5
        elif normalized == "yellow":
            colors = ["#EAB308"] * 5
        for led, color in zip(self.leds, colors, strict=True):
            led.setStyleSheet(
                f"background-color: {color}; border-radius: 8px; border: 1px solid #1F2937;"
            )


class IoSimulatorWindow(QDialog):
    """Floating modeless tabbed IO Simulator dynamically reflecting registered devices."""

    def __init__(
        self,
        engine: IoSimulatorEngine,
        io_registry: IoDiscoveryRegistry | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("IoSimulatorWindow")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowTitle("IO Simulator")
        self.setModal(False)
        self.resize(620, 700)

        self._engine = engine
        self._io_registry = io_registry if io_registry is not None else get_io_registry()
        self._tab_device_keys: list[tuple[str, str]] = []
        self.external_sensor_buttons: dict[str, QPushButton] = {}
        self.endpoint_mapping_labels: dict[str, QLabel] = {}
        self.device_address_combos: dict[tuple[str, str], QComboBox] = {}
        self._output_widgets: dict[str, tuple[str, QWidget]] = {}

        self._build_ui()
        self._connect_signals()
        self._sync_connection_header(self._engine.is_mqtt_connected)
        self._rebuild_device_tabs()

    def _build_ui(self) -> None:
        i18n = get_i18n()
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # 1. Connection Header
        header_row = QHBoxLayout()
        self.connection_status_label = QLabel("Message service: Offline", self)
        self.connection_status_label.setObjectName("lbl_sim_mqtt_status")
        self.active_track_label = QLabel("Active Track: None", self)
        self.active_track_label.setObjectName("lbl_sim_active_track")
        self.help_button = HelpLinkButton(
            "iosimulator.overview",
            i18n.t(
                "iosimulator.help.overview_topic",
                default=(
                    "Open IO Simulator help for triggering simulated inputs, monitoring outputs, "
                    "and reading track mappings."
                ),
            ),
            i18n=i18n,
            parent=self,
        )
        header_row.addWidget(self.connection_status_label)
        header_row.addStretch(1)
        header_row.addWidget(self.active_track_label)
        header_row.addWidget(self.help_button)
        root.addLayout(header_row)

        # 2. Tabbed Device Controllers (1 tab per online IoDeviceManifest)
        self.device_tabs = QTabWidget(self)
        self.device_tabs.setObjectName("tab_sim_devices")
        attach_help_tooltip_key(
            self.device_tabs,
            "iosimulator.help.device_tabs",
            "Each tab represents an online hardware or virtual controller discovered via "
            "Message service (MQTT).",
            i18n=i18n,
        )
        root.addWidget(self.device_tabs, 1)

        # 3. Live Message service (MQTT) Traffic Log
        log_group = QGroupBox("Live Message service (MQTT) Traffic Log", self)
        log_layout = QVBoxLayout(log_group)
        self.traffic_log = QPlainTextEdit(log_group)
        self.traffic_log.setObjectName("txt_sim_traffic_log")
        self.traffic_log.setReadOnly(True)
        self.traffic_log.setMaximumHeight(140)
        attach_help_tooltip_key(
            self.traffic_log,
            "iosimulator.help.traffic_log",
            "Live feed of simulated input events and output commands exchanged over "
            "Message service (MQTT).",
            i18n=i18n,
        )
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.StyleHint.TypeWriter)
        mono.setPointSize(9)
        self.traffic_log.setFont(mono)
        log_layout.addWidget(self.traffic_log)

        btn_clear = QPushButton("Clear Log", log_group)
        btn_clear.setObjectName("btn_sim_clear_log")
        attach_help_tooltip_key(
            btn_clear,
            "iosimulator.help.clear_log",
            "Clear all entries from the live Message service (MQTT) traffic log.",
            i18n=i18n,
        )
        btn_clear.clicked.connect(self.traffic_log.clear)
        log_layout.addWidget(btn_clear, alignment=Qt.AlignmentFlag.AlignRight)
        root.addWidget(log_group)

    def _connect_signals(self) -> None:
        self._engine.mqtt_connection_changed.connect(self._sync_connection_header)
        self._engine.output_command_received.connect(self._on_output_command_received)
        self._engine.traffic_logged.connect(self.append_traffic_line)
        self._io_registry.devices_changed.connect(self._rebuild_device_tabs)
        self._io_registry.track_bindings_changed.connect(self._rebuild_device_tabs)

    @override
    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync_connection_header(self._engine.is_mqtt_connected)
        self._rebuild_device_tabs()

    def _sync_connection_header(self, connected: bool) -> None:
        if not shiboken6.isValid(self):
            return
        if connected:
            self.connection_status_label.setText("Message service: Connected")
            self.connection_status_label.setStyleSheet("color: #22C55E; font-weight: 600;")
        else:
            self.connection_status_label.setText("Message service: Offline")
            self.connection_status_label.setStyleSheet("color: #F59E0B; font-weight: 600;")

    def _current_selected_device_key(self) -> tuple[str, str] | None:
        idx = self.device_tabs.currentIndex()
        if 0 <= idx < len(self._tab_device_keys):
            return self._tab_device_keys[idx]
        return None

    def _rebuild_device_tabs(self) -> None:
        """Rebuild ``self.device_tabs`` with one tab per online registered device."""
        if not shiboken6.isValid(self):
            return
        prev_key = self._current_selected_device_key()
        track_name, _all_bindings = self._io_registry.get_active_track_bindings()
        self.active_track_label.setText(
            f"Active Track: {track_name}" if track_name else "Active Track: None"
        )

        self.device_tabs.clear()
        self._tab_device_keys.clear()
        self.external_sensor_buttons.clear()
        self.endpoint_mapping_labels.clear()
        self.device_address_combos.clear()
        self._output_widgets.clear()

        devices = self._io_registry.list_devices(online_only=True)
        if not devices:
            empty_page = QWidget(self.device_tabs)
            empty_layout = QVBoxLayout(empty_page)
            empty_layout.setContentsMargins(16, 24, 16, 24)
            msg = QLabel(
                "No online hardware or virtual controllers detected.\n\n"
                "Enable or add devices in Preferences → ESP32 Relay or "
                "Preferences → Scalextric ARC PRO, and ensure the Message service is online.",
                empty_page,
            )
            msg.setObjectName("lbl_sim_empty_state")
            msg.setWordWrap(True)
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(msg)
            self.device_tabs.addTab(empty_page, "No Devices")
            return

        restore_index = 0
        for idx, device in enumerate(devices):
            dev_key = (device.module_id, device.device_id)
            if dev_key == prev_key:
                restore_index = idx
            short_type, long_type = format_device_type_badge(device.hardware_type, device.module_id)
            tab_page = self._build_device_tab(device, long_type, track_name)
            tab_idx = self.device_tabs.addTab(tab_page, f"[{short_type}] {device.device_name}")
            self.device_tabs.setTabToolTip(
                tab_idx,
                f"{device.module_id} :: {device.device_id} ({short_type})",
            )
            self._tab_device_keys.append(dev_key)

        self.device_tabs.setCurrentIndex(restore_index)

    def _build_device_tab(
        self,
        device: IoDeviceManifest,
        long_type: str,
        track_name: str,
    ) -> QWidget:
        scroll = QScrollArea(self.device_tabs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Device header banner
        hdr_frame = QFrame(content)
        hdr_layout = QHBoxLayout(hdr_frame)
        hdr_layout.setContentsMargins(8, 6, 8, 6)
        title_lbl = QLabel(f"<b>{device.device_name}</b>  •  {long_type}", hdr_frame)
        id_lbl = QLabel(f"ID: {device.device_id}", hdr_frame)
        hdr_layout.addWidget(title_lbl)
        hdr_layout.addStretch(1)
        hdr_layout.addWidget(id_lbl)
        layout.addWidget(hdr_frame)

        inputs = [ep for ep in device.endpoints if ep.direction == "input"]
        outputs = [ep for ep in device.endpoints if ep.direction == "output"]

        if inputs:
            in_group = QGroupBox("Inputs (Simulated Sensor Triggers)", content)
            in_layout = QVBoxLayout(in_group)
            in_layout.setSpacing(6)
            address_combo: QComboBox | None = None
            if is_address_based_device(device):
                addr_row = QHBoxLayout()
                addr_row.addWidget(QLabel("Car Address (0–7):", in_group))
                address_combo = QComboBox(in_group)
                address_combo.setObjectName(
                    f"combo_sim_address_{device.module_id}_{device.device_id}"
                )
                for addr in range(6):
                    address_combo.addItem(f"Car {addr + 1} (Addr {addr})", addr)
                address_combo.addItem("Autonomous Car (Addr 6)", 6)
                address_combo.addItem("Pace Car (Addr 7)", 7)
                addr_row.addWidget(address_combo, 1)
                in_layout.addLayout(addr_row)
                self.device_address_combos[(device.module_id, device.device_id)] = address_combo
            for ep in inputs:
                in_layout.addWidget(
                    self._build_input_row(device, ep, in_group, address_combo=address_combo)
                )
            layout.addWidget(in_group)

        if outputs:
            out_group = QGroupBox("Outputs (Live Actuators & Lights)", content)
            out_layout = QVBoxLayout(out_group)
            out_layout.setSpacing(6)
            for ep in outputs:
                out_layout.addWidget(self._build_output_row(device, ep, out_group))
            layout.addWidget(out_group)

        if track_name:
            mapped_count = sum(
                1
                for ep in device.endpoints
                if self._io_registry.get_bindings_for_endpoint(
                    endpoint_key(device.module_id, device.device_id, ep.endpoint_id)
                )
            )
            if mapped_count:
                summary = QLabel(
                    f"Mapped to active track '{track_name}': {mapped_count} endpoint(s)",
                    content,
                )
                layout.addWidget(summary)

        layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _build_input_row(
        self,
        device: IoDeviceManifest,
        ep: IoEndpoint,
        parent: QWidget,
        *,
        address_combo: QComboBox | None = None,
    ) -> QFrame:
        ep_key = endpoint_key(device.module_id, device.device_id, ep.endpoint_id)
        bindings = self._io_registry.get_bindings_for_endpoint(ep_key)

        card = QFrame(parent)
        if bindings:
            card.setStyleSheet(
                "QFrame { border: 1px solid #10B981; border-radius: 4px; padding: 4px; }"
            )
        row_layout = QVBoxLayout(card)
        row_layout.setContentsMargins(6, 4, 6, 4)
        row_layout.setSpacing(4)

        top = QHBoxLayout()
        style_tag = format_input_style_tag(ep)
        btn = QPushButton(f"{style_tag}  •  {ep.label}", card)
        btn.setObjectName(f"btn_sim_input_{device.module_id}_{device.device_id}_{ep.endpoint_id}")

        def _on_trigger(
            _checked: bool = False,
            m: str = device.module_id,
            d: str = device.device_id,
            e: str = ep.endpoint_id,
            combo: QComboBox | None = address_combo,
        ) -> None:
            extra: dict[str, object] | None = None
            if combo is not None:
                addr = int(combo.currentData() or 0)
                extra = {"address": addr}
                sec = sector_for_endpoint(e)
                if sec is not None:
                    extra["sector"] = sec
            elif e == "marshal_pause":
                extra = {"action": "toggle"}
            self._engine.trigger_endpoint(m, d, e, extra_payload=extra)

        btn.clicked.connect(_on_trigger)
        top.addWidget(btn)
        row_layout.addLayout(top)
        self.external_sensor_buttons[ep_key] = btn

        map_label = self._build_mapping_label(bindings, card)
        row_layout.addWidget(map_label)
        self.endpoint_mapping_labels[ep_key] = map_label
        return card

    def _build_output_row(
        self,
        device: IoDeviceManifest,
        ep: IoEndpoint,
        parent: QWidget,
    ) -> QFrame:
        ep_key = endpoint_key(device.module_id, device.device_id, ep.endpoint_id)
        bindings = self._io_registry.get_bindings_for_endpoint(ep_key)
        current_state = self._engine.get_output_state(ep_key)

        card = QFrame(parent)
        if bindings:
            card.setStyleSheet(
                "QFrame { border: 1px solid #10B981; border-radius: 4px; padding: 4px; }"
            )
        row_layout = QVBoxLayout(card)
        row_layout.setContentsMargins(6, 4, 6, 4)
        row_layout.setSpacing(4)

        top = QHBoxLayout()
        if ep.endpoint_id == "start_gantry":
            top.addWidget(QLabel(f"🚦 {ep.label}:", card))
            strip = _StartGantryStrip(card)
            strip.set_state(current_state)
            top.addWidget(strip, 1)
            self._output_widgets[ep_key] = ("gantry", strip)
        elif ep.endpoint_id == "sector_flag":
            top.addWidget(QLabel(f"🚩 {ep.label}:", card))
            pill = QLabel(card)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedHeight(22)
            self._apply_flag_style(pill, current_state)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("flag", pill)
        elif ep.endpoint_id == "track_power" or ep.kind == "relay":
            top.addWidget(QLabel(f"🔌 {ep.label}:", card))
            pill = QLabel(card)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedHeight(22)
            self._apply_relay_style(pill, current_state)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("relay", pill)
        elif ep.kind == "race_control":
            top.addWidget(QLabel(f"🏁 {ep.label}:", card))
            pill = QLabel(card)
            pill.setObjectName(
                f"lbl_sim_out_{device.module_id}_{device.device_id}_{ep.endpoint_id}"
            )
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedHeight(22)
            self._apply_race_control_style(pill, current_state)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("race_control", pill)
        elif ep.kind == "car_control":
            top.addWidget(QLabel(f"🏎️ {ep.label}:", card))
            pill = QLabel(card)
            pill.setObjectName(
                f"lbl_sim_out_{device.module_id}_{device.device_id}_{ep.endpoint_id}"
            )
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedHeight(22)
            self._apply_summary_pill_style(pill, current_state)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("car_control", pill)
        elif ep.kind == "display":
            top.addWidget(QLabel(f"📊 {ep.label}:", card))
            pill = QLabel(card)
            pill.setObjectName(
                f"lbl_sim_out_{device.module_id}_{device.device_id}_{ep.endpoint_id}"
            )
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedHeight(22)
            self._apply_summary_pill_style(pill, current_state)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("display", pill)
        else:
            top.addWidget(QLabel(f"⚙️ {ep.label}:", card))
            pill = QLabel(current_state.upper(), card)
            top.addWidget(pill, 1)
            self._output_widgets[ep_key] = ("generic", pill)
        row_layout.addLayout(top)

        map_label = self._build_mapping_label(bindings, card)
        row_layout.addWidget(map_label)
        self.endpoint_mapping_labels[ep_key] = map_label
        return card

    @staticmethod
    def _build_mapping_label(bindings: list[TrackIoBinding], parent: QWidget) -> QLabel:
        if bindings:
            lbl = QLabel(format_binding_text(bindings), parent)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #34D399; font-size: 11px; border: none;")
        else:
            lbl = QLabel("Not mapped on current track", parent)
            lbl.setStyleSheet("color: #9CA3AF; font-size: 11px; border: none;")
        return lbl

    def _on_output_command_received(self, ep_key: str, state: str) -> None:
        entry = self._output_widgets.get(ep_key)
        if entry is None:
            return
        kind, widget = entry
        if not shiboken6.isValid(widget):
            return
        if kind == "gantry" and isinstance(widget, _StartGantryStrip):
            widget.set_state(state)
        elif kind == "flag" and isinstance(widget, QLabel):
            self._apply_flag_style(widget, state)
        elif kind == "relay" and isinstance(widget, QLabel):
            self._apply_relay_style(widget, state)
        elif kind == "race_control" and isinstance(widget, QLabel):
            self._apply_race_control_style(widget, state)
        elif kind in {"car_control", "display"} and isinstance(widget, QLabel):
            self._apply_summary_pill_style(widget, state)
        elif isinstance(widget, QLabel):
            widget.setText(state.upper())

    @staticmethod
    def _apply_race_control_style(label: QLabel, state: str) -> None:
        color, text = _RACE_CONTROL_COLORS.get(state.strip().lower(), ("#374151", state.upper()))
        label.setText(text)
        label.setStyleSheet(
            f"background-color: {color}; color: #FFFFFF; border-radius: 4px; "
            f"font-weight: 600; padding: 2px 8px; border: none;"
        )

    @staticmethod
    def _apply_summary_pill_style(label: QLabel, state: str) -> None:
        cleaned = state.strip()
        text = "IDLE" if not cleaned or cleaned.lower() == "off" else cleaned
        color = "#374151" if text == "IDLE" else "#0284C7"
        label.setText(text)
        label.setStyleSheet(
            f"background-color: {color}; color: #FFFFFF; border-radius: 4px; "
            f"font-weight: 600; padding: 2px 8px; border: none;"
        )

    @staticmethod
    def _apply_flag_style(label: QLabel, state: str) -> None:
        color, text = _FLAG_COLORS.get(state.strip().lower(), ("#374151", state.upper()))
        label.setText(text)
        label.setStyleSheet(
            f"background-color: {color}; color: #FFFFFF; border-radius: 4px; "
            f"font-weight: 600; padding: 2px 8px; border: none;"
        )

    @staticmethod
    def _apply_relay_style(label: QLabel, state: str) -> None:
        is_on = state.strip().lower() in {"on", "true", "1"}
        color = "#22C55E" if is_on else "#EF4444"
        label.setText("ON" if is_on else "OFF")
        label.setStyleSheet(
            f"background-color: {color}; color: #FFFFFF; border-radius: 4px; "
            f"font-weight: 600; padding: 2px 8px; border: none;"
        )

    def append_traffic_line(self, line: str) -> None:
        """Append a timestamped entry to the live Message service traffic log."""
        if not shiboken6.isValid(self.traffic_log):
            return
        stamp = time.strftime("%H:%M:%S")
        self.traffic_log.appendPlainText(f"[{stamp}] {line}")

    def stop_auto_lap(self) -> None:
        """Backward-compatible no-op hook for module teardown."""
        return


# Backward-compatible alias
Esp32SimulatorWindow = IoSimulatorWindow
