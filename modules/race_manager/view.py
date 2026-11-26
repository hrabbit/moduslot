"""Multi-lane timing board view, ribbon actions, and properties dock for Race Manager."""

from __future__ import annotations

import csv
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from modules.race_manager.engine import DEFAULT_LANE_COLORS, RaceManagerEngine
from modules.race_manager.models import Driver, HeatConfig, HeatState
from slotforge.core import paths
from slotforge.modules.base import BaseView
from slotforge.ui.icons import get_icon_manager

_FLAG_STYLES: dict[str, tuple[str, str, str]] = {
    HeatState.PENDING.value: ("READY", "#94A3B8", "#1E293B"),
    HeatState.STAGING.value: ("STAGING", "#38BDF8", "#0C4A6E"),
    HeatState.RUNNING.value: ("GREEN FLAG • RACING", "#10B981", "#064E3B"),
    HeatState.PAUSED.value: ("YELLOW FLAG • CAUTION", "#F59E0B", "#78350F"),
    HeatState.FINISHED.value: ("CHECKERED • FINISHED", "#F8FAFC", "#374151"),
}


def format_lap_time(ms: int | None) -> str:
    """Format a lap duration in milliseconds as ``'8.421 s'`` or ``'--.--- s'``."""
    if ms is None:
        return "--.--- s"
    return f"{ms / 1000.0:.3f} s"


def format_delta(position: int, lap_gap: int, delta_ms: int | None) -> str:
    """Format the timing delta compared to the current race leader."""
    if position == 1:
        return "LEADER"
    if lap_gap > 0:
        unit = "LAP" if lap_gap == 1 else "LAPS"
        return f"+{lap_gap} {unit}"
    if delta_ms is None:
        return "--"
    return f"+{delta_ms / 1000.0:.3f} s"


class LaneTimingCard(QFrame):
    """Individual lane card displaying driver badge, lap counter, times, and flag status."""

    def __init__(
        self,
        lane_id: int,
        driver: Driver,
        target_laps: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.lane_id = lane_id
        self._target_laps = target_laps

        self.setObjectName(f"LaneTimingCard_{lane_id}")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            f"QFrame#LaneTimingCard_{lane_id} {{"
            "background-color: #1F2937;"
            f"border: 1px solid #374151; border-left: 4px solid {driver.color};"
            "border-radius: 6px; padding: 10px;"
            "}"
        )

        root = QVBoxLayout(self)
        root.setSpacing(6)

        header = QHBoxLayout()
        self.position_label = QLabel("P1")
        self.position_label.setStyleSheet(
            "font-weight: 700; font-size: 13px; color: #38BDF8; padding: 2px 6px;"
            "background-color: #111827; border-radius: 4px;"
        )
        self.driver_badge = QLabel(f"LANE {lane_id} • {driver.name}")
        self.driver_badge.setStyleSheet(
            f"font-weight: 700; font-size: 14px; color: {driver.color};"
        )
        self.flag_label = QLabel("READY")
        self.flag_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.position_label)
        header.addWidget(self.driver_badge, stretch=1)
        header.addWidget(self.flag_label)
        root.addLayout(header)

        self.lap_counter_label = QLabel(self._format_lap_counter(0))
        self.lap_counter_label.setStyleSheet(
            "font-family: monospace; font-size: 28px; font-weight: 700; color: #F9FAFB;"
        )
        root.addWidget(self.lap_counter_label)

        metrics_row = QHBoxLayout()
        self.last_lap_label = QLabel("LAST: --.--- s")
        self.last_lap_label.setStyleSheet(
            "font-family: monospace; font-size: 14px; color: #E5E7EB;"
        )
        self.delta_label = QLabel("LEADER")
        self.delta_label.setStyleSheet("font-family: monospace; font-size: 13px; color: #9CA3AF;")
        self.best_lap_badge = QLabel("BEST: --.--- s")
        self.best_lap_badge.setStyleSheet(
            "font-family: monospace; font-size: 12px; font-weight: 700;"
            "color: #10B981; background-color: #064E3B; padding: 2px 6px; border-radius: 4px;"
        )
        metrics_row.addWidget(self.last_lap_label)
        metrics_row.addWidget(self.delta_label)
        metrics_row.addStretch(1)
        metrics_row.addWidget(self.best_lap_badge)
        root.addLayout(metrics_row)

        self.set_heat_state(HeatState.PENDING.value)

    def _format_lap_counter(self, current_lap: int) -> str:
        target = str(self._target_laps) if self._target_laps is not None else "∞"
        return f"LAP {current_lap} / {target}"

    def set_heat_state(self, state_value: str) -> None:
        """Update the flag status badge styling for ``state_value``."""
        text, fg, bg = _FLAG_STYLES.get(state_value, _FLAG_STYLES[HeatState.PENDING.value])
        self.flag_label.setText(text)
        self.flag_label.setStyleSheet(
            f"font-size: 11px; font-weight: 700; color: {fg}; background-color: {bg};"
            "padding: 2px 6px; border-radius: 4px;"
        )

    def update_from_standing(self, standing: dict[str, Any], target_laps: int | None) -> None:
        """Refresh card counters and badges from a leaderboard standing entry."""
        self._target_laps = target_laps
        driver_data = standing["driver"]
        color = str(driver_data.get("color", "#38BDF8"))
        name = str(driver_data.get("name", f"Lane {self.lane_id}"))

        self.driver_badge.setText(f"LANE {self.lane_id} • {name}")
        self.driver_badge.setStyleSheet(f"font-weight: 700; font-size: 14px; color: {color};")
        self.position_label.setText(f"P{int(standing.get('position', 1))}")
        self.lap_counter_label.setText(self._format_lap_counter(int(standing["current_lap"])))
        self.last_lap_label.setText(f"LAST: {format_lap_time(standing.get('last_lap_time_ms'))}")
        self.best_lap_badge.setText(f"BEST: {format_lap_time(standing.get('best_lap_time_ms'))}")
        self.delta_label.setText(
            format_delta(
                int(standing.get("position", 1)),
                int(standing.get("lap_gap", 0)),
                standing.get("delta_ms"),
            )
        )


class RacePropertiesWidget(QWidget):
    """Dockable properties panel for heat settings, driver roster, and sensor telemetry."""

    settings_applied = Signal(dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RacePropertiesWidget")
        self.lane_name_edits: dict[int, QLineEdit] = {}
        self.sensor_labels: dict[int, QLabel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Heat Settings
        settings_group = QGroupBox("Heat Settings")
        settings_form = QFormLayout(settings_group)

        self.heat_name_edit = QLineEdit("Heat 1")
        self.target_laps_spin = QSpinBox()
        self.target_laps_spin.setRange(0, 9999)
        self.target_laps_spin.setSpecialValueText("Unlimited")
        self.target_laps_spin.setValue(20)

        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(0, 5000)
        self.debounce_spin.setSingleStep(50)
        self.debounce_spin.setSuffix(" ms")
        self.debounce_spin.setValue(500)

        self.lane_count_spin = QSpinBox()
        self.lane_count_spin.setRange(1, 6)
        self.lane_count_spin.setValue(2)
        self.lane_count_spin.valueChanged.connect(self._rebuild_lane_rows)

        settings_form.addRow("Heat Name:", self.heat_name_edit)
        settings_form.addRow("Target Laps:", self.target_laps_spin)
        settings_form.addRow("Debounce:", self.debounce_spin)
        settings_form.addRow("Lanes:", self.lane_count_spin)

        self.apply_button = QPushButton("Apply Heat Settings")
        self.apply_button.clicked.connect(self._emit_settings)
        settings_form.addRow(self.apply_button)
        layout.addWidget(settings_group)

        # Driver Roster
        roster_group = QGroupBox("Driver Roster")
        self._roster_form = QFormLayout(roster_group)
        layout.addWidget(roster_group)

        # Hardware Sensor Telemetry
        sensor_group = QGroupBox("Hardware Sensor Telemetry")
        self._sensor_form = QFormLayout(sensor_group)
        layout.addWidget(sensor_group)

        layout.addStretch(1)
        self._rebuild_lane_rows(self.lane_count_spin.value())

    def _clear_form(self, form: QFormLayout) -> None:
        while form.rowCount() > 0:
            form.removeRow(0)

    def _rebuild_lane_rows(self, lane_count: int) -> None:
        existing_names = {
            lane_id: edit.text().strip() for lane_id, edit in self.lane_name_edits.items()
        }
        self._clear_form(self._roster_form)
        self._clear_form(self._sensor_form)
        self.lane_name_edits.clear()
        self.sensor_labels.clear()

        for lane_id in range(1, lane_count + 1):
            edit = QLineEdit(existing_names.get(lane_id) or f"Lane {lane_id} Driver")
            self.lane_name_edits[lane_id] = edit
            self._roster_form.addRow(f"Lane {lane_id}:", edit)

            sensor_lbl = QLabel("No signal")
            sensor_lbl.setStyleSheet("font-family: monospace; color: #9CA3AF;")
            self.sensor_labels[lane_id] = sensor_lbl
            self._sensor_form.addRow(f"Sensor {lane_id}:", sensor_lbl)

    def sync_from_config(self, config: HeatConfig, lane_drivers: dict[int, Driver]) -> None:
        """Populate dock controls from an active ``HeatConfig`` and driver roster."""
        self.heat_name_edit.setText(config.name)
        self.target_laps_spin.setValue(config.target_laps or 0)
        self.debounce_spin.setValue(config.debounce_ms)
        if self.lane_count_spin.value() != config.lane_count:
            self.lane_count_spin.setValue(config.lane_count)
        for lane_id, driver in lane_drivers.items():
            edit = self.lane_name_edits.get(lane_id)
            if edit is not None:
                edit.setText(driver.name)

    def update_sensor_telemetry(
        self,
        lane_id: int,
        timestamp: float,
        signal_strength: int | None,
    ) -> None:
        """Update the hardware sensor indicator for ``lane_id``."""
        label = self.sensor_labels.get(lane_id)
        if label is None:
            return
        time_str = datetime.fromtimestamp(timestamp).strftime("%H:%M:%S")
        sig_text = f" | SIG {signal_strength}" if signal_strength is not None else ""
        label.setText(f"{time_str}{sig_text}")
        label.setStyleSheet("font-family: monospace; color: #10B981;")

    def build_settings_payload(self) -> dict[str, Any]:
        """Collect current dock settings into a dictionary."""
        target_val = self.target_laps_spin.value()
        lane_count = self.lane_count_spin.value()
        drivers: dict[int, Driver] = {}
        for lane_id in range(1, lane_count + 1):
            edit = self.lane_name_edits.get(lane_id)
            raw_name = edit.text().strip() if edit is not None else ""
            name = raw_name or f"Lane {lane_id}"
            color = DEFAULT_LANE_COLORS[(lane_id - 1) % len(DEFAULT_LANE_COLORS)]
            drivers[lane_id] = Driver(
                driver_id=f"driver_lane_{lane_id}",
                name=name,
                color=color,
                car_model="Standard GT",
            )
        return {
            "name": self.heat_name_edit.text().strip() or "Heat 1",
            "lane_count": lane_count,
            "target_laps": target_val if target_val > 0 else None,
            "debounce_ms": self.debounce_spin.value(),
            "drivers": drivers,
        }

    def _emit_settings(self) -> None:
        self.settings_applied.emit(self.build_settings_payload())


class RaceManagerView(BaseView):
    """Multi-lane real-time lap timing board wired to ``RaceManagerEngine``."""

    def __init__(
        self,
        engine: RaceManagerEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self._race_engine = engine
        self._lane_cards: dict[int, LaneTimingCard] = {}

        self.setObjectName("RaceManagerView")
        self.setStyleSheet("QWidget#RaceManagerView { background-color: #0B0F19; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Header banner
        banner = QFrame()
        banner.setStyleSheet(
            "background-color: #111827; border: 1px solid #374151;border-radius: 6px; padding: 8px;"
        )
        banner_layout = QHBoxLayout(banner)
        self.heat_title_label = QLabel("Race Manager — Ready")
        self.heat_title_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #F9FAFB;")
        self.flag_banner_label = QLabel("READY")
        self.overall_best_label = QLabel("FASTEST LAP: --.--- s")
        self.overall_best_label.setStyleSheet(
            "font-family: monospace; font-size: 13px; color: #38BDF8;"
        )
        banner_layout.addWidget(self.heat_title_label, stretch=1)
        banner_layout.addWidget(self.overall_best_label)
        banner_layout.addWidget(self.flag_banner_label)
        root.addWidget(banner)

        # Responsive scrollable grid of lane cards
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background-color: transparent;")
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(12)
        scroll.setWidget(self._grid_container)
        root.addWidget(scroll, stretch=1)

        # Properties Dock
        self.properties_panel = RacePropertiesWidget()
        self.properties_panel.settings_applied.connect(self._on_dock_settings_applied)

        # Contextual Ribbon Actions
        self._ribbon_actions = self._build_ribbon_actions()

        # Connect Engine Signals
        self._race_engine.lap_recorded.connect(self._on_lap_recorded)
        self._race_engine.heat_state_changed.connect(self._on_heat_state_changed)
        self._race_engine.standings_updated.connect(self._on_standings_updated)
        self._race_engine.sensor_telemetry_updated.connect(self._on_sensor_telemetry_updated)

        if self._race_engine.heat_config is None:
            self.apply_dock_settings()
        else:
            self._sync_view_from_engine()

    @property
    def lane_cards(self) -> dict[int, LaneTimingCard]:
        """Return the mapping of lane IDs to active ``LaneTimingCard`` widgets."""
        return dict(self._lane_cards)

    def _build_ribbon_actions(self) -> list[QAction]:
        self.start_action = QAction("Start Race", self)
        self.start_action.setToolTip("Start or resume the active heat (Green Flag)")
        self.start_action.setProperty("sf_icon_name", "race_start")
        self.start_action.triggered.connect(self._on_start_triggered)

        self.pause_action = QAction("Pause", self)
        self.pause_action.setToolTip("Pause the active heat (Yellow Flag)")
        self.pause_action.setProperty("sf_icon_name", "race_pause")
        self.pause_action.triggered.connect(self._race_engine.pause_heat)

        self.stop_action = QAction("Stop", self)
        self.stop_action.setToolTip("Finish the active heat (Checkered Flag)")
        self.stop_action.setProperty("sf_icon_name", "race_stop")
        self.stop_action.triggered.connect(self._race_engine.stop_heat)

        self.reset_action = QAction("Reset Laps", self)
        self.reset_action.setToolTip("Reset lap counters for a new run")
        self.reset_action.setProperty("sf_icon_name", "lap_reset")
        self.reset_action.triggered.connect(self._race_engine.reset_heat)

        self.calibrate_sensors_action = QAction("Calibrate Sensors", self)
        self.calibrate_sensors_action.setToolTip("Calibrate optical lane timing sensors")
        self.calibrate_sensors_action.setProperty("sf_icon_name", "calibrate_sensors")
        self.calibrate_sensors_action.triggered.connect(self.calibrate_sensors)

        self.new_heat_action = QAction("New Heat", self)
        self.new_heat_action.setToolTip("Configure a new heat using current dock settings")
        self.new_heat_action.setProperty("sf_icon_name", "file_new")
        self.new_heat_action.triggered.connect(self.apply_dock_settings)

        self.assign_drivers_action = QAction("Assign Drivers", self)
        self.assign_drivers_action.setToolTip("Focus the driver roster panel")
        self.assign_drivers_action.setProperty("sf_icon_name", "calibrate_sensors")
        self.assign_drivers_action.triggered.connect(self._focus_driver_roster)

        self.export_csv_action = QAction("Export Results (CSV)", self)
        self.export_csv_action.setToolTip("Export active heat lap records to CSV")
        self.export_csv_action.setProperty("sf_icon_name", "file_export")
        self.export_csv_action.triggered.connect(self.export_default_csv)

        self._apply_ribbon_icons()
        get_icon_manager().icons_updated.connect(self._apply_ribbon_icons)

        return [
            self.start_action,
            self.pause_action,
            self.stop_action,
            self.reset_action,
            self.new_heat_action,
            self.assign_drivers_action,
            self.export_csv_action,
        ]

    def _apply_ribbon_icons(self) -> None:
        if not shiboken6.isValid(self):
            return
        icon_mgr = get_icon_manager()
        self.start_action.setIcon(icon_mgr.get_icon("race_start"))
        self.pause_action.setIcon(icon_mgr.get_icon("race_pause"))
        self.stop_action.setIcon(icon_mgr.get_icon("race_stop"))
        self.reset_action.setIcon(icon_mgr.get_icon("lap_reset"))
        self.calibrate_sensors_action.setIcon(icon_mgr.get_icon("calibrate_sensors"))
        self.new_heat_action.setIcon(icon_mgr.get_icon("file_new"))
        self.assign_drivers_action.setIcon(icon_mgr.get_icon("calibrate_sensors"))
        self.export_csv_action.setIcon(icon_mgr.get_icon("file_export"))

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return contextual heat control and configuration ribbon actions."""
        return list(self._ribbon_actions)

    def get_dock_widget(self) -> QWidget | None:
        """Return the ``RacePropertiesWidget`` for the right properties dock."""
        return self.properties_panel

    def on_activated(self) -> None:
        """Non-destructive activation: refresh visible cards without interrupting timing."""
        super().on_activated()
        self._sync_view_from_engine()

    def on_deactivated(self) -> None:
        """Non-destructive deactivation: leave background timing engine running."""
        super().on_deactivated()

    def _on_start_triggered(self) -> None:
        if self._race_engine.heat_state == HeatState.PAUSED:
            self._race_engine.resume_heat()
        else:
            self._race_engine.start_heat()

    def _focus_driver_roster(self) -> None:
        first_edit = self.properties_panel.lane_name_edits.get(1)
        if first_edit is not None:
            first_edit.setFocus()
            first_edit.selectAll()

    def calibrate_sensors(self) -> None:
        """Emit a sensor calibration notification via the engine's EventBus, if connected."""
        if self._race_engine.event_bus is not None:
            self._race_engine.event_bus.toast_requested.emit(
                "Sensor Calibration",
                "Optical lane sensors ready for calibration.",
                "info",
            )

    def apply_dock_settings(self) -> None:
        """Apply current dock widget configuration to the engine as a new heat."""
        self._on_dock_settings_applied(self.properties_panel.build_settings_payload())

    def _on_dock_settings_applied(self, payload: dict[str, Any]) -> None:
        config = HeatConfig(
            heat_id=f"heat_{uuid.uuid4().hex[:8]}",
            name=str(payload["name"]),
            lane_count=int(payload["lane_count"]),
            target_laps=payload["target_laps"],
            debounce_ms=int(payload["debounce_ms"]),
        )
        drivers: dict[int, Driver] = payload["drivers"]
        self._race_engine.configure_heat(config, drivers)
        self._rebuild_lane_cards()

    def _rebuild_lane_cards(self) -> None:
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._lane_cards.clear()

        config = self._race_engine.heat_config
        if config is None:
            return

        self.heat_title_label.setText(f"{config.name} ({config.lane_count} Lanes)")
        statuses = self._race_engine.lane_statuses
        columns = 2 if config.lane_count <= 4 else 3

        for idx, lane_id in enumerate(sorted(statuses)):
            status = statuses[lane_id]
            card = LaneTimingCard(
                lane_id=lane_id,
                driver=status.driver,
                target_laps=config.target_laps,
            )
            card.set_heat_state(self._race_engine.heat_state.value)
            row = idx // columns
            col = idx % columns
            self._grid_layout.addWidget(card, row, col)
            self._lane_cards[lane_id] = card

        self._on_standings_updated(self._race_engine.get_standings())

    def _sync_view_from_engine(self) -> None:
        config = self._race_engine.heat_config
        if config is None:
            return
        drivers = {
            lane_id: status.driver for lane_id, status in self._race_engine.lane_statuses.items()
        }
        self.properties_panel.sync_from_config(config, drivers)
        if set(self._lane_cards.keys()) != set(self._race_engine.lane_statuses.keys()):
            self._rebuild_lane_cards()
        self._on_heat_state_changed(self._race_engine.heat_state.value)
        self._on_standings_updated(self._race_engine.get_standings())
        self._update_overall_best_label()

    def _update_overall_best_label(self) -> None:
        best_ms = self._race_engine.overall_best_ms
        self.overall_best_label.setText(f"FASTEST LAP: {format_lap_time(best_ms)}")

    def _on_lap_recorded(self, payload: dict[str, Any]) -> None:
        del payload
        self._update_overall_best_label()

    def _on_heat_state_changed(self, state_value: str) -> None:
        text, fg, bg = _FLAG_STYLES.get(state_value, _FLAG_STYLES[HeatState.PENDING.value])
        self.flag_banner_label.setText(text)
        self.flag_banner_label.setStyleSheet(
            f"font-size: 12px; font-weight: 700; color: {fg}; background-color: {bg};"
            "padding: 4px 10px; border-radius: 4px;"
        )
        for card in self._lane_cards.values():
            card.set_heat_state(state_value)

    def _on_standings_updated(self, standings: list[dict[str, Any]]) -> None:
        config = self._race_engine.heat_config
        target_laps = config.target_laps if config is not None else None
        if config is not None and len(self._lane_cards) != config.lane_count:
            self._rebuild_lane_cards()
            return
        for entry in standings:
            lane_id = int(entry["lane_id"])
            card = self._lane_cards.get(lane_id)
            if card is not None:
                card.update_from_standing(entry, target_laps)

    def _on_sensor_telemetry_updated(self, telemetry: dict[str, Any]) -> None:
        self.properties_panel.update_sensor_telemetry(
            lane_id=int(telemetry["lane_id"]),
            timestamp=float(telemetry["last_sensor_ping"]),
            signal_strength=telemetry.get("signal_strength"),
        )

    def default_exports_dir(self) -> Path:
        """Return the directory under ``~/.slotforge/documents/races`` for CSV exports."""
        export_dir = paths.get_documents_dir() / "races"
        export_dir.mkdir(parents=True, exist_ok=True)
        return export_dir

    def export_default_csv(self) -> Path | None:
        """Export the current heat's laps to a default CSV file in ``documents/races``."""
        config = self._race_engine.heat_config
        if config is None:
            return None
        output_path = self.default_exports_dir() / f"{config.heat_id}.csv"
        if self.export_results_csv(output_path):
            return output_path
        return None

    def export_results_csv(self, output_path: Path) -> bool:
        """Write active heat lap records to ``output_path`` in CSV format."""
        laps = self._race_engine.get_heat_laps()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "lap_id",
                    "heat_id",
                    "lane_id",
                    "driver_id",
                    "lap_number",
                    "lap_time_ms",
                    "is_personal_best",
                    "timestamp",
                ]
            )
            for lap in laps:
                writer.writerow(
                    [
                        lap.lap_id,
                        lap.heat_id,
                        lap.lane_id,
                        lap.driver_id,
                        lap.lap_number,
                        lap.lap_time_ms,
                        int(lap.is_personal_best),
                        f"{lap.timestamp:.6f}",
                    ]
                )
        return True
