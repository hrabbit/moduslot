"""Modeless pop-out window for simulating an ESP32 MQTT track controller."""

from __future__ import annotations

import time
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from modules.iosimulator.service import (
    SIMULATOR_DEVICE_ID,
    SIMULATOR_MODULE_ID,
    IoSimulatorEngine,
)
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    event_topic,
    get_io_registry,
)

_AUTO_LAP_SEQUENCE: tuple[str, ...] = (
    "sf_lane_1",
    "sector_1_all",
    "sector_2_all",
    "sf_lane_1",
)

_FLAG_COLORS: dict[str, tuple[str, str]] = {
    "off": ("#374151", "OFF"),
    "green": ("#22C55E", "GREEN"),
    "yellow": ("#EAB308", "YELLOW"),
    "red": ("#EF4444", "RED"),
    "blue": ("#3B82F6", "BLUE"),
}


class Esp32SimulatorWindow(QDialog):
    """Floating modeless simulator panel for testing MQTT inputs and outputs."""

    def __init__(
        self,
        engine: IoSimulatorEngine,
        io_registry: IoDiscoveryRegistry | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Esp32SimulatorWindow")
        self.setWindowTitle("IO Simulator")
        self.setModal(False)
        self.resize(560, 680)

        self._engine = engine
        self._io_registry = io_registry if io_registry is not None else get_io_registry()
        self._external_device_widgets: list[QWidget] = []
        self.external_sensor_buttons: dict[str, QPushButton] = {}
        self._auto_lap_index = 0
        self._auto_lap_timer = QTimer(self)
        self._auto_lap_timer.timeout.connect(self._on_auto_lap_tick)

        self._build_ui()
        self._connect_engine()
        self._sync_initial_state()
        self._io_registry.devices_changed.connect(self._refresh_external_devices)
        self._refresh_external_devices()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # 1. Connection Header
        header_row = QHBoxLayout()
        self.connection_status_label = QLabel("Message service: Offline", self)
        self.connection_status_label.setObjectName("lbl_sim_mqtt_status")
        self.device_id_label = QLabel(f"Device: {SIMULATOR_DEVICE_ID}", self)
        self.device_id_label.setObjectName("lbl_sim_device_id")
        self.btn_reannounce = QPushButton("Re-announce Discovery", self)
        self.btn_reannounce.setObjectName("btn_sim_reannounce")
        self.btn_reannounce.clicked.connect(self._engine.reannounce_discovery)
        header_row.addWidget(self.connection_status_label)
        header_row.addWidget(self.device_id_label)
        header_row.addStretch(1)
        header_row.addWidget(self.btn_reannounce)
        root.addLayout(header_row)

        # 2. Sensor Triggers (Inputs -> MQTT)
        inputs_group = QGroupBox("Sensor Triggers (Inputs → Message service (MQTT))", self)
        inputs_layout = QVBoxLayout(inputs_group)
        grid = QGridLayout()
        self.sensor_buttons: dict[str, QPushButton] = {}
        sensor_specs = (
            ("sf_lane_1", "Start/Finish L1", 0, 0),
            ("sf_lane_2", "Start/Finish L2", 0, 1),
            ("sector_1_all", "Sector 1", 1, 0),
            ("sector_2_all", "Sector 2", 1, 1),
            ("pit_entry", "Pit Entry", 2, 0),
            ("pit_exit", "Pit Exit", 2, 1),
        )
        for ep_id, label, row, col in sensor_specs:
            btn = QPushButton(label, inputs_group)
            btn.setObjectName(f"btn_sensor_{ep_id}")
            btn.clicked.connect(lambda _checked=False, eid=ep_id: self._engine.trigger_sensor(eid))
            self.sensor_buttons[ep_id] = btn
            grid.addWidget(btn, row, col)
        inputs_layout.addLayout(grid)

        auto_row = QHBoxLayout()
        self.btn_auto_lap = QPushButton("▶ Auto-Lap Sequence", inputs_group)
        self.btn_auto_lap.setObjectName("btn_sim_auto_lap")
        self.btn_auto_lap.setCheckable(True)
        self.btn_auto_lap.toggled.connect(self._on_auto_lap_toggled)
        self.auto_lap_interval_spin = QSpinBox(inputs_group)
        self.auto_lap_interval_spin.setRange(200, 10000)
        self.auto_lap_interval_spin.setSingleStep(100)
        self.auto_lap_interval_spin.setValue(1000)
        self.auto_lap_interval_spin.setSuffix(" ms")
        auto_row.addWidget(self.btn_auto_lap)
        auto_row.addWidget(QLabel("Interval:", inputs_group))
        auto_row.addWidget(self.auto_lap_interval_spin)
        auto_row.addStretch(1)
        inputs_layout.addLayout(auto_row)
        root.addWidget(inputs_group)

        # 3. Circuit Lights & Relays (Outputs <- MQTT)
        outputs_group = QGroupBox(
            "Circuit Lights & Relays (Outputs ← Message service (MQTT))",
            self,
        )
        outputs_layout = QVBoxLayout(outputs_group)

        gantry_row = QHBoxLayout()
        gantry_row.addWidget(QLabel("Start Gantry:", outputs_group))
        self.start_gantry_leds: list[QLabel] = []
        for idx in range(5):
            led = QLabel("●", outputs_group)
            led.setObjectName(f"lbl_gantry_led_{idx + 1}")
            led.setAlignment(Qt.AlignmentFlag.AlignCenter)
            led.setFixedSize(26, 26)
            self.start_gantry_leds.append(led)
            gantry_row.addWidget(led)
        self.start_gantry_state_label = QLabel("OFF", outputs_group)
        self.start_gantry_state_label.setObjectName("lbl_gantry_state")
        gantry_row.addWidget(self.start_gantry_state_label)
        gantry_row.addStretch(1)
        outputs_layout.addLayout(gantry_row)

        flag_row = QHBoxLayout()
        flag_row.addWidget(QLabel("Sector Flag:", outputs_group))
        self.sector_flag_label = QLabel("OFF", outputs_group)
        self.sector_flag_label.setObjectName("lbl_sector_flag")
        self.sector_flag_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sector_flag_label.setMinimumWidth(90)
        flag_row.addWidget(self.sector_flag_label)
        flag_row.addStretch(1)
        outputs_layout.addLayout(flag_row)

        power_row = QHBoxLayout()
        power_row.addWidget(QLabel("Track Power Relay:", outputs_group))
        self.track_power_label = QLabel("OFF", outputs_group)
        self.track_power_label.setObjectName("lbl_track_power")
        self.track_power_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.track_power_label.setMinimumWidth(90)
        power_row.addWidget(self.track_power_label)
        power_row.addStretch(1)
        outputs_layout.addLayout(power_row)
        root.addWidget(outputs_group)

        # 3b. Dynamic External Registered Devices (Input Simulator)
        ext_group = QGroupBox("External Registered Devices (Input Simulator)", self)
        ext_group.setObjectName("grp_external_devices")
        ext_outer = QVBoxLayout(ext_group)
        ext_outer.setContentsMargins(8, 8, 8, 8)
        ext_scroll = QScrollArea(ext_group)
        ext_scroll.setWidgetResizable(True)
        ext_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ext_scroll.setMinimumHeight(110)
        self._ext_container = QWidget(ext_scroll)
        self._ext_layout = QVBoxLayout(self._ext_container)
        self._ext_layout.setContentsMargins(0, 0, 0, 0)
        self._ext_layout.setSpacing(6)
        ext_scroll.setWidget(self._ext_container)
        ext_outer.addWidget(ext_scroll)
        root.addWidget(ext_group)

        # 4. Live MQTT Traffic Log
        log_group = QGroupBox("Live Message service (MQTT) Traffic Log", self)
        log_layout = QVBoxLayout(log_group)
        self.traffic_log = QPlainTextEdit(log_group)
        self.traffic_log.setObjectName("txt_sim_traffic_log")
        self.traffic_log.setReadOnly(True)
        mono = QFont("monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.traffic_log.setFont(mono)
        log_layout.addWidget(self.traffic_log, stretch=1)

        log_btn_row = QHBoxLayout()
        log_btn_row.addStretch(1)
        self.btn_clear_log = QPushButton("Clear", log_group)
        self.btn_clear_log.setObjectName("btn_sim_clear_log")
        self.btn_clear_log.clicked.connect(self.traffic_log.clear)
        log_btn_row.addWidget(self.btn_clear_log)
        log_layout.addLayout(log_btn_row)
        root.addWidget(log_group, stretch=1)

    def _connect_engine(self) -> None:
        self._engine.mqtt_connection_changed.connect(self.update_connection_status)
        self._engine.start_gantry_changed.connect(self.update_start_gantry)
        self._engine.sector_flag_changed.connect(self.update_sector_flag)
        self._engine.track_power_changed.connect(self.update_track_power)
        self._engine.traffic_logged.connect(self.append_traffic_line)

    def _sync_initial_state(self) -> None:
        self.update_connection_status(self._engine.is_mqtt_connected)
        self.update_start_gantry(self._engine.start_gantry_state)
        self.update_sector_flag(self._engine.sector_flag_state)
        self.update_track_power(self._engine.track_power_on)

    def update_connection_status(self, connected: bool) -> None:
        """Update the connection status badge."""
        if connected:
            self.connection_status_label.setText("Message service: Connected")
            self.connection_status_label.setStyleSheet("color: #22C55E; font-weight: bold;")
        else:
            self.connection_status_label.setText("Message service: Offline")
            self.connection_status_label.setStyleSheet("color: #9CA3AF; font-weight: bold;")

    def update_start_gantry(self, state: str) -> None:
        """Render the 5-LED Start Gantry indicator for ``state``."""
        normalized = state.strip().lower()
        self.start_gantry_state_label.setText(normalized.upper())
        for idx, led in enumerate(self.start_gantry_leds, start=1):
            color = "#374151"
            if normalized.startswith("red_"):
                count = int(normalized.split("_")[1]) if normalized.split("_")[1].isdigit() else 0
                if idx <= count:
                    color = "#EF4444"
            elif normalized == "green":
                color = "#22C55E"
            elif normalized == "yellow":
                color = "#EAB308"
            led.setStyleSheet(
                f"background-color: {color}; color: #FFFFFF; "
                "border-radius: 13px; font-weight: bold;"
            )

    def update_sector_flag(self, state: str) -> None:
        """Render the Sector Flag indicator for ``state``."""
        color, label = _FLAG_COLORS.get(state.strip().lower(), ("#374151", "OFF"))
        self.sector_flag_label.setText(label)
        self.sector_flag_label.setStyleSheet(
            f"background-color: {color}; color: #FFFFFF; padding: 4px 10px; "
            "border-radius: 4px; font-weight: bold;"
        )

    def update_track_power(self, power_on: bool) -> None:
        """Render the Track Power Relay ON/OFF state."""
        if power_on:
            self.track_power_label.setText("ON")
            self.track_power_label.setStyleSheet(
                "background-color: #22C55E; color: #FFFFFF; padding: 4px 10px; "
                "border-radius: 4px; font-weight: bold;"
            )
        else:
            self.track_power_label.setText("OFF")
            self.track_power_label.setStyleSheet(
                "background-color: #374151; color: #FFFFFF; padding: 4px 10px; "
                "border-radius: 4px; font-weight: bold;"
            )

    def append_traffic_line(self, line: str) -> None:
        """Append a line to the live MQTT traffic log."""
        self.traffic_log.appendPlainText(line)

    def _on_auto_lap_toggled(self, checked: bool) -> None:
        if checked:
            self._auto_lap_index = 0
            self.btn_auto_lap.setText("■ Stop Auto-Lap")
            self._auto_lap_timer.start(self.auto_lap_interval_spin.value())
        else:
            self._auto_lap_timer.stop()
            self.btn_auto_lap.setText("▶ Auto-Lap Sequence")

    def _on_auto_lap_tick(self) -> None:
        ep_id = _AUTO_LAP_SEQUENCE[self._auto_lap_index % len(_AUTO_LAP_SEQUENCE)]
        self._auto_lap_index += 1
        self._engine.trigger_sensor(ep_id)

    def stop_auto_lap(self) -> None:
        """Stop the auto-lap timer cleanly."""
        self._auto_lap_timer.stop()
        if self.btn_auto_lap.isChecked():
            self.btn_auto_lap.setChecked(False)

    @override
    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._refresh_external_devices()

    def _clear_external_device_widgets(self) -> None:
        self.external_sensor_buttons.clear()
        for widget in self._external_device_widgets:
            if shiboken6.isValid(widget):
                self._ext_layout.removeWidget(widget)
                widget.deleteLater()
        self._external_device_widgets.clear()
        while self._ext_layout.count():
            item = self._ext_layout.takeAt(0)
            w = item.widget()
            if w is not None and shiboken6.isValid(w):
                w.deleteLater()

    def _refresh_external_devices(self) -> None:
        """Rebuild dynamic input trigger buttons for all external online I/O devices."""
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._ext_container):
            return
        self._clear_external_device_widgets()

        external_devices: list[tuple[IoDeviceManifest, list[IoEndpoint]]] = []
        for device in self._io_registry.list_devices(online_only=True):
            if device.module_id == SIMULATOR_MODULE_ID:
                continue
            inputs = [ep for ep in device.endpoints if ep.direction == "input"]
            if inputs:
                external_devices.append((device, inputs))

        if not external_devices:
            empty_label = QLabel(
                "No external I/O devices discovered. Enable or pair a hardware module "
                "(e.g. Scalextric ARC PRO) to simulate its inputs.",
                self._ext_container,
            )
            empty_label.setObjectName("lbl_ext_devices_empty")
            empty_label.setWordWrap(True)
            empty_label.setStyleSheet("color: #9CA3AF;")
            self._ext_layout.addWidget(empty_label)
            self._external_device_widgets.append(empty_label)
            return

        for device, inputs in external_devices:
            card = QFrame(self._ext_container)
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 6, 8, 6)
            card_layout.setSpacing(4)

            title = QLabel(f"<b>{device.device_name}</b>", card)
            subtitle = QLabel(f"{device.module_id} :: {device.device_id}", card)
            subtitle.setStyleSheet("color: #9CA3AF; font-size: 11px;")
            card_layout.addWidget(title)
            card_layout.addWidget(subtitle)

            btn_row = QHBoxLayout()
            for ep in inputs:
                btn = QPushButton(ep.label, card)
                topic = event_topic(device.module_id, device.device_id, ep.endpoint_id)
                btn.setToolTip(topic)
                btn.clicked.connect(
                    lambda _checked=False, d=device, e=ep: self._trigger_external_input(d, e)
                )
                key = f"{device.module_id}/{device.device_id}/{ep.endpoint_id}"
                self.external_sensor_buttons[key] = btn
                btn_row.addWidget(btn)
            btn_row.addStretch(1)
            card_layout.addLayout(btn_row)
            self._ext_layout.addWidget(card)
            self._external_device_widgets.append(card)
        self._ext_layout.addStretch(1)

    def _trigger_external_input(self, device: IoDeviceManifest, endpoint: IoEndpoint) -> None:
        payload: dict[str, Any] = {
            "simulated": True,
            "source": SIMULATOR_MODULE_ID,
            "timestamp_ms": int(time.time() * 1000),
        }
        ep_id = endpoint.endpoint_id
        if ep_id.endswith("_1") or ep_id.endswith("lane_1"):
            payload["lane"] = 1
        elif ep_id.endswith("_2") or ep_id.endswith("lane_2"):
            payload["lane"] = 2

        topic = event_topic(device.module_id, device.device_id, ep_id)
        ok = IoDiscoveryRegistry.publish_input_event(
            self._engine.mqtt_service,
            device.module_id,
            device.device_id,
            ep_id,
            payload,
        )
        if ok:
            self.append_traffic_line(f"[SIM ->] {topic}")
        else:
            self.append_traffic_line(f"[SIM SKIP] {topic} (Message service offline)")
