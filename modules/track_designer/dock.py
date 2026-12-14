"""Right-hand Track Properties dock for the Track Designer module.

Displays contextual Selection Mode controls (Rotation Angle with ghost preview,
Layer / Elevation Z-Index controls, Flip & Delete actions) when one or more
pieces are selected, and Global / Canvas Mode metrics (Circuit Health card,
Lane Lengths, Footprint, and Live BOM table) when no pieces are selected.
"""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import QSize, Qt, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.health import is_flow_anchor_part, is_powerbase_part
from modules.track_designer.io_marker import format_slot_label, get_available_slots
from modules.track_designer.models import ALL_IO_ROLES, GLOBAL_IO_ROLES, IoNode
from moduslot.core.i18n import get_i18n
from moduslot.core.io_discovery import IoDiscoveryRegistry, get_io_registry
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.services.mqtt_service import MqttService, get_mqtt_service
from moduslot.ui.icons import IconManager, get_icon_manager
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key


def format_part_title(name: str, part_number: str) -> str:
    """Format part title cleanly without duplicating SKU/part number suffixes."""
    sku = part_number.strip()
    name_stripped = name.strip()
    if not sku:
        return name_stripped
    sku_tag = f"({sku})"
    if name_stripped == sku or name_stripped.endswith(sku_tag) or f"#{sku}" in name_stripped:
        return name_stripped
    return f"{name_stripped} ({sku})"


class TrackPropertiesDock(QWidget):
    """Contextual right-hand Properties dock for the Track Designer module."""

    rotation_preview_changed = Signal(float)
    rotation_apply_requested = Signal(float)
    rotation_preview_cleared = Signal()
    layer_change_requested = Signal(str)
    flip_requested = Signal()
    delete_requested = Signal()
    locate_gap_requested = Signal()
    swap_flow_direction_requested = Signal()
    select_flow_conflict_requested = Signal()
    track_mode_change_requested = Signal(str)
    select_mode_conflict_requested = Signal()
    io_node_updated = Signal(str, dict)
    io_node_delete_requested = Signal(str)
    io_node_add_requested = Signal(str, str)
    io_node_edit_requested = Signal(str)

    GLOBAL_PAGE_INDEX = 0
    SELECTION_PAGE_INDEX = 1
    PROPERTIES_TAB_INDEX = 0
    SENSORS_TAB_INDEX = 1

    def __init__(
        self,
        engine: TrackDesignerEngine,
        theme_manager: ThemeManager | None = None,
        event_bus: EventBus | None = None,
        io_registry: IoDiscoveryRegistry | None = None,
        mqtt_service: MqttService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackPropertiesDock")
        self._engine = engine
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._event_bus = event_bus
        self._io_registry = io_registry if io_registry is not None else get_io_registry()
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._icon_manager: IconManager = get_icon_manager()
        self._tokens: dict[str, str] = self._theme_manager.get_tokens()
        self._base_angle_deg: float = 0.0
        self._is_updating: bool = False
        self._refreshing: bool = False
        self._power_overlay_active: bool = False
        self._active_io_node_id: str | None = None
        self._active_global_io_node_id: str | None = None
        self._active_piece_id: str | None = None

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.mode_stack = QStackedWidget(scroll)
        self.mode_stack.setObjectName("TrackPropertiesModeStack")

        self.global_page = self._build_global_page()
        self.selection_page = self._build_selection_page()

        self.mode_stack.addWidget(self.global_page)
        self.mode_stack.addWidget(self.selection_page)

        self._io_registry.devices_changed.connect(self._refresh_io_endpoints_combo)
        self._engine.io_node_selected.connect(self._on_io_node_selected)
        self._engine.io_nodes_changed.connect(self._on_io_nodes_changed)

        scroll.setWidget(self.mode_stack)
        outer_layout.addWidget(scroll)

        # Wire Selection Mode UI controls
        self.rotation_spinbox.valueChanged.connect(self._on_spinbox_changed)
        self.rotation_spinbox.lineEdit().returnPressed.connect(self.apply_rotation)
        self.rotation_slider.valueChanged.connect(self._on_slider_changed)
        self.apply_button.clicked.connect(self.apply_rotation)

        self.btn_layer_top.clicked.connect(lambda: self.layer_change_requested.emit("top"))
        self.btn_layer_up.clicked.connect(lambda: self.layer_change_requested.emit("up"))
        self.btn_layer_down.clicked.connect(lambda: self.layer_change_requested.emit("down"))
        self.btn_layer_bottom.clicked.connect(lambda: self.layer_change_requested.emit("bottom"))

        self.btn_flip.clicked.connect(self.flip_requested.emit)
        self.btn_delete.clicked.connect(self.delete_requested.emit)
        self.btn_show_in_part_manager.clicked.connect(self.on_show_in_part_manager_clicked)
        self.btn_locate_gap.clicked.connect(self.locate_gap_requested.emit)
        self.btn_swap_flow_direction.clicked.connect(self.swap_flow_direction_requested.emit)
        self.btn_select_flow_conflict.clicked.connect(self.select_flow_conflict_requested.emit)
        self.btn_select_mode_conflict.clicked.connect(self.select_mode_conflict_requested.emit)
        self.track_mode_combo.currentIndexChanged.connect(self._on_global_track_mode_changed)
        self.selection_track_mode_combo.currentIndexChanged.connect(
            self._on_selection_track_mode_changed
        )

        # Wire Engine state updates
        self._engine.selection_changed.connect(self.refresh_from_selection)
        self._engine.circuit_changed.connect(self.refresh)

        self.apply_theme_tokens(self._tokens)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

        self.refresh()

    # ------------------------------------------------------------------
    # Page Builders
    # ------------------------------------------------------------------
    def _build_global_page(self) -> QWidget:
        i18n = get_i18n()
        outer = QWidget(self.mode_stack)
        outer.setObjectName("TrackPropertiesGlobalPage")
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(6, 6, 6, 6)
        outer_layout.setSpacing(6)

        self.global_tabs = QTabWidget(outer)
        self.global_tabs.setObjectName("TrackPropertiesGlobalTabs")

        page = QWidget(self.global_tabs)
        page.setObjectName("TrackPropertiesGlobalPropertiesTab")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(10)

        # Circuit Health Card
        self.health_card = QFrame(page)
        self.health_card.setObjectName("CircuitHealthCard")
        health_layout = QVBoxLayout(self.health_card)
        health_layout.setContentsMargins(10, 10, 10, 10)
        health_layout.setSpacing(4)

        self.health_header = QLabel("CIRCUIT HEALTH", self.health_card)
        hdr_font = QFont()
        hdr_font.setPointSize(8)
        hdr_font.setBold(True)
        self.health_header.setFont(hdr_font)
        health_layout.addWidget(self.health_header)

        self.health_status_label = QLabel("No pieces placed", self.health_card)
        self.health_status_label.setObjectName("lbl_circuit_health_status")
        self.health_status_label.setWordWrap(True)
        status_font = QFont()
        status_font.setPointSize(10)
        status_font.setBold(True)
        self.health_status_label.setFont(status_font)
        health_layout.addWidget(self.health_status_label)

        self.health_detail_label = QLabel("", self.health_card)
        self.health_detail_label.setObjectName("lbl_circuit_health_detail")
        self.health_detail_label.setWordWrap(True)
        self.health_detail_label.hide()
        health_layout.addWidget(self.health_detail_label)

        self.health_warning_label = QLabel("", self.health_card)
        self.health_warning_label.setObjectName("lbl_circuit_health_warning")
        self.health_warning_label.setWordWrap(True)
        self.health_warning_label.hide()
        health_layout.addWidget(self.health_warning_label)

        self.btn_locate_gap = QPushButton("🎯 Locate Gap", self.health_card)
        self.btn_locate_gap.setObjectName("btn_locate_gap")
        self.btn_locate_gap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_locate_gap.setToolTip("Center and zoom the canvas onto the open circuit gap")
        self.btn_locate_gap.hide()
        health_layout.addWidget(self.btn_locate_gap)

        i18n = get_i18n()
        self.flow_conflict_banner = QLabel("", self.health_card)
        self.flow_conflict_banner.setObjectName("lbl_flow_conflict_warning")
        self.flow_conflict_banner.setWordWrap(True)
        self.flow_conflict_banner.hide()
        health_layout.addWidget(self.flow_conflict_banner)

        self.btn_select_flow_conflict = QPushButton(
            i18n.t("track_designer.flow.inspect_conflict", default="Inspect Conflict"),
            self.health_card,
        )
        self.btn_select_flow_conflict.setObjectName("btn_select_flow_conflict")
        self.btn_select_flow_conflict.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_select_flow_conflict.setToolTip(
            i18n.t(
                "track_designer.flow.inspect_conflict_tooltip",
                default="Select conflicting directional track pieces on the canvas",
            )
        )
        self.btn_select_flow_conflict.hide()
        health_layout.addWidget(self.btn_select_flow_conflict)

        self.mode_conflict_banner = QLabel("", self.health_card)
        self.mode_conflict_banner.setObjectName("lbl_mode_conflict_warning")
        self.mode_conflict_banner.setWordWrap(True)
        self.mode_conflict_banner.hide()
        health_layout.addWidget(self.mode_conflict_banner)

        self.btn_select_mode_conflict = QPushButton(
            i18n.t("track_designer.mode.inspect_conflict", default="Inspect Mode Conflict"),
            self.health_card,
        )
        self.btn_select_mode_conflict.setObjectName("btn_select_mode_conflict")
        self.btn_select_mode_conflict.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_select_mode_conflict.setToolTip(
            i18n.t(
                "track_designer.mode.inspect_conflict_tooltip",
                default="Select incompatible analog and digital track pieces on the canvas",
            )
        )
        self.btn_select_mode_conflict.hide()
        health_layout.addWidget(self.btn_select_mode_conflict)

        layout.addWidget(self.health_card)

        # Track Mode Card (Analog / Digital)
        self.track_mode_card = QFrame(page)
        self.track_mode_card.setObjectName("TrackModeCard")
        mode_layout = QVBoxLayout(self.track_mode_card)
        mode_layout.setContentsMargins(10, 10, 10, 10)
        mode_layout.setSpacing(6)

        mode_hdr_row = QHBoxLayout()
        mode_hdr_row.setContentsMargins(0, 0, 0, 0)
        self.track_mode_header = QLabel(
            i18n.t("track_designer.mode.header", default="TRACK MODE"),
            self.track_mode_card,
        )
        self.track_mode_header.setFont(hdr_font)
        mode_hdr_row.addWidget(self.track_mode_header)
        mode_hdr_row.addStretch(1)
        self.track_overview_help_btn = HelpLinkButton(
            "track_designer.overview",
            i18n.t(
                "track_designer.help.overview_topic",
                default=(
                    "Open Track Designer help for layout editing, track mode, and flow direction."
                ),
            ),
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            icon_manager=self._icon_manager,
            i18n=i18n,
            parent=self.track_mode_card,
        )
        mode_hdr_row.addWidget(self.track_overview_help_btn)
        mode_layout.addLayout(mode_hdr_row)

        self.track_mode_combo = QComboBox(self.track_mode_card)
        self.track_mode_combo.setObjectName("combo_track_mode")
        self.track_mode_combo.addItem(
            i18n.t("track_designer.mode.analog", default="Analog"),
            "analog",
        )
        self.track_mode_combo.addItem(
            i18n.t("track_designer.mode.digital", default="Digital"),
            "digital",
        )
        attach_help_tooltip_key(
            self.track_mode_combo,
            "track_designer.help.track_mode",
            "Choose Analog or Digital electrical mode for this layout.",
            i18n=i18n,
        )
        mode_layout.addWidget(self.track_mode_combo)

        self.track_mode_status_label = QLabel("", self.track_mode_card)
        self.track_mode_status_label.setObjectName("lbl_track_mode_status")
        self.track_mode_status_label.setWordWrap(True)
        self.track_mode_status_label.hide()
        mode_layout.addWidget(self.track_mode_status_label)

        layout.addWidget(self.track_mode_card)

        # Lane Metrics & Footprint Card
        self.metrics_card = QFrame(page)
        self.metrics_card.setObjectName("CircuitMetricsCard")
        metrics_layout = QVBoxLayout(self.metrics_card)
        metrics_layout.setContentsMargins(10, 10, 10, 10)
        metrics_layout.setSpacing(6)

        self.lane_header = QLabel("LANE METRICS", self.metrics_card)
        self.lane_header.setFont(hdr_font)
        metrics_layout.addWidget(self.lane_header)

        self.lane_metrics_label = QLabel("—", self.metrics_card)
        self.lane_metrics_label.setObjectName("lbl_lane_metrics")
        self.lane_metrics_label.setWordWrap(True)
        metrics_layout.addWidget(self.lane_metrics_label)

        self.footprint_header = QLabel("FOOTPRINT", self.metrics_card)
        self.footprint_header.setFont(hdr_font)
        metrics_layout.addWidget(self.footprint_header)

        self.footprint_label = QLabel("0.00 × 0.00 m (0.00 m²)", self.metrics_card)
        self.footprint_label.setObjectName("lbl_circuit_footprint")
        self.footprint_label.setWordWrap(True)
        metrics_layout.addWidget(self.footprint_label)

        layout.addWidget(self.metrics_card)

        # Electrical Telemetry Card (shown when Power Overlay is active)
        self.electrical_card = QFrame(page)
        self.electrical_card.setObjectName("ElectricalTelemetryCard")
        elec_layout = QVBoxLayout(self.electrical_card)
        elec_layout.setContentsMargins(10, 10, 10, 10)
        elec_layout.setSpacing(4)

        self.electrical_header = QLabel("ELECTRICAL TELEMETRY", self.electrical_card)
        self.electrical_header.setFont(hdr_font)
        elec_layout.addWidget(self.electrical_header)

        self.supply_voltage_label = QLabel("Supply Voltage: —", self.electrical_card)
        self.supply_voltage_label.setObjectName("lbl_power_supply_voltage")
        self.supply_voltage_label.setWordWrap(True)
        elec_layout.addWidget(self.supply_voltage_label)

        self.max_drop_label = QLabel("Max Predicted Drop: —", self.electrical_card)
        self.max_drop_label.setObjectName("lbl_power_max_drop")
        self.max_drop_label.setWordWrap(True)
        elec_layout.addWidget(self.max_drop_label)

        self.booster_taps_label = QLabel("Booster Taps Required: 0", self.electrical_card)
        self.booster_taps_label.setObjectName("lbl_power_booster_taps")
        self.booster_taps_label.setWordWrap(True)
        elec_layout.addWidget(self.booster_taps_label)

        self.electrical_card.hide()
        layout.addWidget(self.electrical_card)

        # Compact Configured I/O & Sectors Summary
        self.io_summary_label = QLabel("", page)
        self.io_summary_label.setObjectName("lbl_configured_io_summary")
        self.io_summary_label.setWordWrap(True)
        self.io_summary_label.hide()
        layout.addWidget(self.io_summary_label)

        # Live Bill of Materials (BOM) Section
        self.bom_header = QLabel("BILL OF MATERIALS (BOM)", page)
        self.bom_header.setFont(hdr_font)
        layout.addWidget(self.bom_header)

        self.bom_table = QTableWidget(0, 3, page)
        self.bom_table.setObjectName("tbl_track_bom")
        self.bom_table.setHorizontalHeaderLabels(["SKU", "Name", "Qty"])
        self.bom_table.verticalHeader().setVisible(False)
        self.bom_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.bom_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.bom_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.bom_table.setAlternatingRowColors(True)
        header = self.bom_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.bom_table, 1)

        self.global_sensors_tab = self._build_global_sensors_tab()
        self.global_tabs.addTab(
            page,
            i18n.t("track_designer.dock.tab_properties", default="Properties"),
        )
        self.global_tabs.addTab(
            self.global_sensors_tab,
            i18n.t("track_designer.dock.tab_sensors", default="Sensors"),
        )
        outer_layout.addWidget(self.global_tabs, 1)
        return outer

    def _build_global_sensors_tab(self) -> QWidget:
        i18n = get_i18n()
        page = QWidget(self.global_tabs)
        page.setObjectName("TrackPropertiesGlobalSensorsTab")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Left-aligned Add Sensor bar (no redundant top Role dropdown)
        add_row = QHBoxLayout()
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(6)

        self.btn_add_global_sensor = QPushButton("+ Add Sensor", page)
        self.btn_add_global_sensor.setObjectName("btn_add_global_sensor")
        self.btn_add_global_sensor.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_help_tooltip_key(
            self.btn_add_global_sensor,
            "track_designer.help.add_global_sensor",
            "Add a track-wide I/O sensor or output (such as Start Lights, Power Relay, or "
            "Marshal Pause) not anchored to a single piece.",
            i18n=i18n,
        )
        self.btn_add_global_sensor.clicked.connect(self._on_add_global_sensor_clicked)
        add_row.addWidget(self.btn_add_global_sensor)
        add_row.addStretch(1)
        self.global_sensors_help_btn = HelpLinkButton(
            "track_designer.io_markers",
            i18n.t(
                "track_designer.help.io_markers_topic",
                default="Open Track Designer I/O Markers & Global Sensors help.",
            ),
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            icon_manager=self._icon_manager,
            i18n=i18n,
            parent=page,
        )
        add_row.addWidget(self.global_sensors_help_btn)
        layout.addLayout(add_row)

        # Global Track Sensors List
        self.global_sensors_list = QListWidget(page)
        self.global_sensors_list.setObjectName("list_global_sensors")
        self.global_sensors_list.setMaximumHeight(120)
        self.global_sensors_list.currentItemChanged.connect(
            self._on_global_sensor_list_selection_changed
        )
        layout.addWidget(self.global_sensors_list)

        # Empty State Prompt
        self.no_global_sensors_label = QLabel(
            "No global track sensors configured. Click '+ Add Sensor' above to add one.",
            page,
        )
        self.no_global_sensors_label.setObjectName("lbl_no_global_sensors")
        self.no_global_sensors_label.setWordWrap(True)
        layout.addWidget(self.no_global_sensors_label)

        # Inline Selected Global Sensor Configuration Form (no Slot / Lane or Offset fields)
        self.global_sensor_detail_container = QWidget(page)
        self.global_sensor_detail_container.setObjectName("GlobalSensorDetailFormContainer")
        detail_layout = QVBoxLayout(self.global_sensor_detail_container)
        detail_layout.setContentsMargins(0, 4, 0, 0)
        detail_layout.setSpacing(6)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.global_io_label_edit = QLineEdit(self.global_sensor_detail_container)
        self.global_io_label_edit.setObjectName("edit_global_io_label")
        attach_help_tooltip_key(
            self.global_io_label_edit,
            "track_designer.help.io_label",
            "Human-readable name shown in the sensor list, canvas badge, and IO Simulator.",
            i18n=i18n,
        )
        self.global_io_label_edit.editingFinished.connect(self._emit_global_io_node_update)
        form.addRow("Label:", self.global_io_label_edit)

        self.global_io_role_combo = QComboBox(self.global_sensor_detail_container)
        self.global_io_role_combo.setObjectName("combo_global_io_role")
        for role in GLOBAL_IO_ROLES:
            self.global_io_role_combo.addItem(role, role)
        attach_help_tooltip_key(
            self.global_io_role_combo,
            "track_designer.help.io_role",
            "Functional role of this sensor or actuator.",
            i18n=i18n,
        )
        self.global_io_role_combo.currentIndexChanged.connect(self._on_global_io_role_changed)
        form.addRow("Role:", self.global_io_role_combo)

        self.global_io_endpoint_combo = QComboBox(self.global_sensor_detail_container)
        self.global_io_endpoint_combo.setObjectName("combo_global_io_endpoint")
        attach_help_tooltip_key(
            self.global_io_endpoint_combo,
            "track_designer.help.io_endpoint",
            "Bind this sensor or output to an online Message service (MQTT) endpoint.",
            i18n=i18n,
        )
        self.global_io_endpoint_combo.currentIndexChanged.connect(
            self._on_global_io_endpoint_changed
        )
        form.addRow("Message service (MQTT):", self.global_io_endpoint_combo)

        detail_layout.addLayout(form)

        # Output-only test panel
        self.global_io_output_test_container = QWidget(self.global_sensor_detail_container)
        test_layout = QVBoxLayout(self.global_io_output_test_container)
        test_layout.setContentsMargins(0, 4, 0, 0)
        test_layout.setSpacing(4)
        self.global_io_command_combo = QComboBox(self.global_io_output_test_container)
        self.global_io_command_combo.setObjectName("combo_global_io_test_command")
        test_layout.addWidget(QLabel("Test Command:", self.global_io_output_test_container))
        test_layout.addWidget(self.global_io_command_combo)
        self.btn_global_io_test_output = QPushButton(
            "⚡ Test Output", self.global_io_output_test_container
        )
        self.btn_global_io_test_output.setObjectName("btn_global_io_test_output")
        attach_help_tooltip_key(
            self.btn_global_io_test_output,
            "track_designer.help.io_test_output",
            "Publish the selected test command immediately over the Message service (MQTT).",
            i18n=i18n,
        )
        self.btn_global_io_test_output.clicked.connect(self._on_global_io_test_output_clicked)
        test_layout.addWidget(self.btn_global_io_test_output)
        self.global_io_output_test_container.hide()
        detail_layout.addWidget(self.global_io_output_test_container)

        self.btn_global_io_delete = QPushButton(
            "🗑 Delete Sensor", self.global_sensor_detail_container
        )
        self.btn_global_io_delete.setObjectName("btn_global_io_delete")
        attach_help_tooltip_key(
            self.btn_global_io_delete,
            "track_designer.help.io_delete",
            "Remove the selected sensor from the track (undoable with Ctrl+Z).",
            i18n=i18n,
        )
        self.btn_global_io_delete.clicked.connect(self._on_global_io_delete_clicked)
        detail_layout.addWidget(self.btn_global_io_delete)

        layout.addWidget(self.global_sensor_detail_container)
        layout.addStretch(1)
        return page

    def _build_selection_page(self) -> QWidget:
        i18n = get_i18n()
        outer = QWidget(self.mode_stack)
        outer.setObjectName("TrackPropertiesSelectionPage")
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(6, 6, 6, 6)
        outer_layout.setSpacing(6)

        self.selection_tabs = QTabWidget(outer)
        self.selection_tabs.setObjectName("TrackPropertiesSelectionTabs")
        outer_layout.addWidget(self.selection_tabs, 1)

        # Tab 0: Properties
        page = QWidget(self.selection_tabs)
        page.setObjectName("TrackPropertiesTabPage")
        self.properties_tab = page
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        hdr_font = QFont()
        hdr_font.setPointSize(8)
        hdr_font.setBold(True)

        # Header / Selection Title Card
        self.selection_header_card = QFrame(page)
        self.selection_header_card.setObjectName("SelectionHeaderCard")
        sel_hdr_layout = QVBoxLayout(self.selection_header_card)
        sel_hdr_layout.setContentsMargins(10, 10, 10, 10)
        sel_hdr_layout.setSpacing(4)

        self.header_label = QLabel(
            i18n.tr("track_designer.properties.title", default="Selection Properties"),
            self.selection_header_card,
        )
        self.header_label.setFont(hdr_font)
        sel_hdr_layout.addWidget(self.header_label)

        self.selection_summary_label = QLabel(
            i18n.tr("track_designer.properties.none", default="No pieces selected"),
            self.selection_header_card,
        )
        self.selection_summary_label.setObjectName("lbl_track_selection_summary")
        self.selection_summary_label.setWordWrap(True)
        title_font = QFont()
        title_font.setPointSize(10)
        title_font.setBold(True)
        self.selection_summary_label.setFont(title_font)
        sel_hdr_layout.addWidget(self.selection_summary_label)

        layout.addWidget(self.selection_header_card)

        self.btn_view_in_catalog = QPushButton(
            i18n.tr(
                "track_designer.properties.view_in_catalog",
                default="Show in Part Manager",
            ),
            page,
        )
        self.btn_view_in_catalog.setObjectName("btn_view_in_catalog")
        self.btn_view_in_catalog.setToolTip(
            i18n.tr(
                "track_designer.properties.view_in_catalog_tooltip",
                default=(
                    "Inspect this part's 2D CAD blueprint and technical "
                    "specifications in the Parts Catalog"
                ),
            )
        )
        self.btn_view_in_catalog.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_in_catalog.hide()
        self.btn_show_in_part_manager = self.btn_view_in_catalog
        layout.addWidget(self.btn_view_in_catalog)

        # Rotation Angle Control
        self.rotation_card = QFrame(page)
        self.rotation_card.setObjectName("RotationControlCard")
        rot_layout = QVBoxLayout(self.rotation_card)
        rot_layout.setContentsMargins(10, 10, 10, 10)
        rot_layout.setSpacing(6)

        rot_hdr_row = QHBoxLayout()
        rot_hdr_row.setContentsMargins(0, 0, 0, 0)
        self.rotation_header = QLabel("ROTATION", self.rotation_card)
        self.rotation_header.setFont(hdr_font)
        rot_hdr_row.addWidget(self.rotation_header)
        rot_hdr_row.addStretch(1)
        self.piece_properties_help_btn = HelpLinkButton(
            "track_designer.overview",
            i18n.t(
                "track_designer.help.overview_topic",
                default=(
                    "Open Track Designer help for layout editing, track mode, and flow direction."
                ),
            ),
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            icon_manager=self._icon_manager,
            i18n=i18n,
            parent=self.rotation_card,
        )
        rot_hdr_row.addWidget(self.piece_properties_help_btn)
        rot_layout.addLayout(rot_hdr_row)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        angle_row = QHBoxLayout()
        angle_row.setContentsMargins(0, 0, 0, 0)
        angle_row.setSpacing(6)

        self.rotation_spinbox = QDoubleSpinBox(self.rotation_card)
        self.rotation_spinbox.setObjectName("spin_track_rotation_angle")
        self.rotation_spinbox.setRange(0.0, 360.0)
        self.rotation_spinbox.setDecimals(1)
        self.rotation_spinbox.setSingleStep(15.0)
        self.rotation_spinbox.setSuffix("°")
        self.rotation_spinbox.setWrapping(True)
        self.rotation_spinbox.setKeyboardTracking(True)
        self.rotation_spinbox.setEnabled(False)
        attach_help_tooltip_key(
            self.rotation_spinbox,
            "track_designer.help.rotation",
            "Rotate the selected track piece to a precise angle in degrees (0–360°).",
            i18n=i18n,
        )
        angle_row.addWidget(self.rotation_spinbox, 1)

        self.apply_button = QPushButton(
            i18n.tr("track_designer.properties.apply", default="Apply"),
            self.rotation_card,
        )
        self.apply_button.setObjectName("btn_track_rotation_apply")
        self.apply_button.setEnabled(False)
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        angle_row.addWidget(self.apply_button)

        form.addRow(
            i18n.tr("track_designer.properties.rotation_angle", default="Angle"),
            angle_row,
        )

        self.rotation_slider = QSlider(Qt.Orientation.Horizontal, self.rotation_card)
        self.rotation_slider.setObjectName("slider_track_rotation_angle")
        self.rotation_slider.setRange(0, 360)
        self.rotation_slider.setSingleStep(15)
        self.rotation_slider.setPageStep(15)
        self.rotation_slider.setEnabled(False)
        form.addRow("", self.rotation_slider)

        rot_layout.addLayout(form)
        layout.addWidget(self.rotation_card)

        # Layer / Elevation Controls
        self.layer_card = QFrame(page)
        self.layer_card.setObjectName("LayerControlCard")
        layer_layout = QVBoxLayout(self.layer_card)
        layer_layout.setContentsMargins(10, 10, 10, 10)
        layer_layout.setSpacing(6)

        layer_hdr_row = QHBoxLayout()
        layer_hdr_row.setContentsMargins(0, 0, 0, 0)
        self.layer_header = QLabel("LAYER / ELEVATION", self.layer_card)
        self.layer_header.setFont(hdr_font)
        layer_hdr_row.addWidget(self.layer_header)
        layer_hdr_row.addStretch(1)

        self.z_index_label = QLabel("Z-Index: 0", self.layer_card)
        self.z_index_label.setObjectName("lbl_track_z_index")
        layer_hdr_row.addWidget(self.z_index_label)
        layer_layout.addLayout(layer_hdr_row)

        layer_btn_row = QHBoxLayout()
        layer_btn_row.setContentsMargins(0, 0, 0, 0)
        layer_btn_row.setSpacing(4)

        self.btn_layer_top = QPushButton("⏫ Top", self.layer_card)
        self.btn_layer_top.setObjectName("btn_layer_top")
        self.btn_layer_top.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_layer_up = QPushButton("🔼 Up", self.layer_card)
        self.btn_layer_up.setObjectName("btn_layer_up")
        self.btn_layer_up.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_layer_down = QPushButton("🔽 Down", self.layer_card)
        self.btn_layer_down.setObjectName("btn_layer_down")
        self.btn_layer_down.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_layer_bottom = QPushButton("⏬ Bottom", self.layer_card)
        self.btn_layer_bottom.setObjectName("btn_layer_bottom")
        self.btn_layer_bottom.setCursor(Qt.CursorShape.PointingHandCursor)

        for btn in (
            self.btn_layer_top,
            self.btn_layer_up,
            self.btn_layer_down,
            self.btn_layer_bottom,
        ):
            attach_help_tooltip_key(
                btn,
                "track_designer.help.elevation",
                "Adjust the vertical stacking Z-index of this track piece for bridges and "
                "overpasses.",
                i18n=i18n,
            )
            layer_btn_row.addWidget(btn)

        layer_layout.addLayout(layer_btn_row)
        layout.addWidget(self.layer_card)

        # Flow Direction Control (shown for start-grid & powerbase pieces)
        self.flow_direction_card = QFrame(page)
        self.flow_direction_card.setObjectName("FlowDirectionCard")
        flow_layout = QVBoxLayout(self.flow_direction_card)
        flow_layout.setContentsMargins(10, 10, 10, 10)
        flow_layout.setSpacing(6)

        self.flow_direction_header = QLabel(
            i18n.t("track_designer.flow.header", default="FLOW DIRECTION"),
            self.flow_direction_card,
        )
        self.flow_direction_header.setFont(hdr_font)
        flow_layout.addWidget(self.flow_direction_header)

        self.flow_direction_label = QLabel(
            i18n.t("track_designer.flow.forward", default="Forward (Entry → Exit)"),
            self.flow_direction_card,
        )
        self.flow_direction_label.setObjectName("lbl_flow_direction")
        self.flow_direction_label.setWordWrap(True)
        flow_layout.addWidget(self.flow_direction_label)

        self.flow_status_label = QLabel("", self.flow_direction_card)
        self.flow_status_label.setObjectName("lbl_flow_direction_status")
        self.flow_status_label.setWordWrap(True)
        self.flow_status_label.hide()
        flow_layout.addWidget(self.flow_status_label)

        self.btn_swap_flow_direction = QPushButton(
            i18n.t("track_designer.flow.swap_button", default="Swap Flow Direction"),
            self.flow_direction_card,
        )
        self.btn_swap_flow_direction.setObjectName("btn_swap_flow_direction")
        self.btn_swap_flow_direction.setCursor(Qt.CursorShape.PointingHandCursor)
        flow_layout.addWidget(self.btn_swap_flow_direction)

        self.flow_direction_card.hide()
        layout.addWidget(self.flow_direction_card)

        # Selection Track Mode Card (shown on Powerbase Properties tab)
        self.selection_track_mode_card = QFrame(page)
        self.selection_track_mode_card.setObjectName("SelectionTrackModeCard")
        sel_mode_layout = QVBoxLayout(self.selection_track_mode_card)
        sel_mode_layout.setContentsMargins(10, 10, 10, 10)
        sel_mode_layout.setSpacing(6)

        self.selection_track_mode_header = QLabel(
            i18n.t("track_designer.mode.header", default="TRACK MODE"),
            self.selection_track_mode_card,
        )
        self.selection_track_mode_header.setFont(hdr_font)
        sel_mode_layout.addWidget(self.selection_track_mode_header)

        self.selection_track_mode_combo = QComboBox(self.selection_track_mode_card)
        self.selection_track_mode_combo.setObjectName("combo_selection_track_mode")
        self.selection_track_mode_combo.addItem(
            i18n.t("track_designer.mode.analog", default="Analog"),
            "analog",
        )
        self.selection_track_mode_combo.addItem(
            i18n.t("track_designer.mode.digital", default="Digital"),
            "digital",
        )
        sel_mode_layout.addWidget(self.selection_track_mode_combo)

        self.selection_track_mode_status_label = QLabel("", self.selection_track_mode_card)
        self.selection_track_mode_status_label.setObjectName("lbl_selection_track_mode_status")
        self.selection_track_mode_status_label.setWordWrap(True)
        self.selection_track_mode_status_label.hide()
        sel_mode_layout.addWidget(self.selection_track_mode_status_label)

        self.selection_track_mode_card.hide()
        layout.addWidget(self.selection_track_mode_card)

        # Action Buttons
        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(6)

        self.btn_flip = QPushButton("⇄ Flip (F)", page)
        self.btn_flip.setObjectName("btn_track_flip")
        self.btn_flip.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_help_tooltip_key(
            self.btn_flip,
            "track_designer.help.flip",
            "Mirror or invert the selected curve or lane-changer around its entry port (F).",
            i18n=i18n,
        )
        actions_row.addWidget(self.btn_flip, 1)

        self.btn_delete = QPushButton("🗑️ Delete (Del)", page)
        self.btn_delete.setObjectName("btn_track_delete")
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_help_tooltip_key(
            self.btn_delete,
            "track_designer.help.delete",
            "Delete the selected track piece and any attached piece sensors from the canvas (Del).",
            i18n=i18n,
        )
        actions_row.addWidget(self.btn_delete, 1)

        layout.addLayout(actions_row)
        layout.addStretch(1)

        # Tab 1: Sensors (inline list + selected sensor configuration form)
        self.sensors_tab = self._build_sensors_tab()

        self.selection_tabs.addTab(self.properties_tab, "Properties")
        self.selection_tabs.addTab(self.sensors_tab, "Sensors")

        return outer

    # ------------------------------------------------------------------
    # Properties & Theme
    # ------------------------------------------------------------------
    @property
    def base_angle_deg(self) -> float:
        """Return the committed baseline angle of the current selection."""
        return self._base_angle_deg

    @property
    def is_selection_mode(self) -> bool:
        """Return True when the dock is displaying Selection Mode controls."""
        return self.mode_stack.currentIndex() == self.SELECTION_PAGE_INDEX

    @property
    def power_overlay_active(self) -> bool:
        """Return True when the Electrical Telemetry card is enabled for Power Overlay."""
        return self._power_overlay_active

    def set_power_overlay_active(self, active: bool) -> None:
        """Show or hide the Electrical Telemetry Card when Power Overlay toggles."""
        self._power_overlay_active = bool(active)
        self._refresh_electrical_telemetry()

    @Slot(str, str)
    def _on_theme_changed(self, _style: str, color_mode: str) -> None:
        if not shiboken6.isValid(self):
            return
        self.apply_theme_tokens(self._theme_manager.get_tokens(color_mode))

    def apply_theme_tokens(self, tokens: dict[str, str]) -> None:
        """Apply active ``ThemeManager`` design tokens to dock cards and labels."""
        self._tokens = dict(tokens)
        bg_card = self._tokens["bg_card"]
        border_subtle = self._tokens["border_subtle"]
        text_secondary = self._tokens["text_secondary"]

        card_qss = (
            f"QFrame {{ background-color: {bg_card}; "
            f"border: 1px solid {border_subtle}; border-radius: 6px; }}"
        )
        for card in (
            self.health_card,
            self.track_mode_card,
            self.metrics_card,
            self.electrical_card,
            self.selection_header_card,
            self.rotation_card,
            self.layer_card,
            self.flow_direction_card,
            self.selection_track_mode_card,
        ):
            if shiboken6.isValid(card):
                card.setStyleSheet(card_qss)

        hdr_qss = (
            f"color: {text_secondary}; letter-spacing: 0.6px; "
            "background: transparent; border: none;"
        )
        for hdr in (
            self.health_header,
            self.track_mode_header,
            self.lane_header,
            self.footprint_header,
            self.electrical_header,
            self.bom_header,
            self.header_label,
            self.rotation_header,
            self.layer_header,
            self.flow_direction_header,
            self.selection_track_mode_header,
        ):
            if shiboken6.isValid(hdr):
                hdr.setStyleSheet(hdr_qss)

        if shiboken6.isValid(self.health_warning_label):
            self.health_warning_label.setStyleSheet(
                "color: #F59E0B; background: transparent; border: none; font-weight: 600;"
            )

        danger_color = self._tokens.get("accent_danger", "#EF4444")
        if shiboken6.isValid(self.flow_conflict_banner):
            self.flow_conflict_banner.setStyleSheet(
                f"color: {danger_color}; background: transparent; border: none; font-weight: 600;"
            )
        if shiboken6.isValid(self.mode_conflict_banner):
            self.mode_conflict_banner.setStyleSheet(
                f"color: {danger_color}; background: transparent; border: none; font-weight: 600;"
            )

        if shiboken6.isValid(self.btn_swap_flow_direction):
            swap_icon = "flip" if self._icon_manager.has_icon("flip") else "sync"
            self.btn_swap_flow_direction.setIcon(
                self._icon_manager.get_icon(
                    swap_icon,
                    color_token="text-primary",
                    size=QSize(16, 16),
                )
            )

        if shiboken6.isValid(self.btn_view_in_catalog):
            text_primary = self._tokens["text_primary"]
            border_focused = self._tokens["border_focused"]
            accent_primary = self._tokens.get("accent_primary", self._tokens["accent_electric"])
            self.btn_view_in_catalog.setStyleSheet(
                f"QPushButton#btn_view_in_catalog {{ "
                f"background-color: {bg_card}; "
                f"border: 1px solid {border_subtle}; "
                f"border-radius: 6px; "
                f"color: {text_primary}; "
                f"padding: 6px 10px; "
                f"font-weight: 600; "
                f"}} "
                f"QPushButton#btn_view_in_catalog:hover {{ "
                f"border-color: {border_focused}; "
                f"color: {accent_primary}; "
                f"}}"
            )
            icon_name = (
                "parts_manager" if self._icon_manager.has_icon("parts_manager") else "search"
            )
            self.btn_view_in_catalog.setIcon(
                self._icon_manager.get_icon(
                    icon_name,
                    color_token="text-primary",
                    size=QSize(16, 16),
                )
            )

    # ------------------------------------------------------------------
    # State Synchronization
    # ------------------------------------------------------------------
    def refresh(self, *_args: object) -> None:
        """Synchronize both Global metrics and Selection controls with the engine."""
        if self._refreshing:
            return
        self._refreshing = True
        try:
            self._refresh_global_metrics()
            self.refresh_from_selection()
        finally:
            self._refreshing = False

    def update_circuit_health(self, health_data: dict[str, Any]) -> None:
        """Update Circuit Health status, gap/deflection threshold readout, and warning callout."""
        piece_count = int(health_data.get("piece_count", 1 if health_data else 0))
        is_closed = bool(health_data.get("is_closed", False))
        has_powerbase = bool(health_data.get("has_powerbase", True))
        status_text = str(
            health_data.get(
                "health_status",
                "Closed Circuit" if is_closed else "Open Circuit",
            )
        )
        status_chip = str(
            health_data.get(
                "health_status_chip",
                "✓ Closed Circuit" if is_closed else "⚠️ Open Circuit",
            )
        )
        raw_subtitle = str(health_data.get("health_subtitle", ""))
        has_open_gap = bool(health_data.get("has_open_gap", False))
        open_port_count = int(health_data.get("open_port_count", 0 if is_closed else 2))

        current_gap_mm = float(health_data.get("current_gap_mm", health_data.get("gap_mm", 0.0)))
        if "max_allowed_gap_mm" in health_data:
            max_allowed_gap_mm = float(health_data["max_allowed_gap_mm"])
        else:
            max_allowed_gap_mm = self._engine.health_analyzer.compute_allowed_gap_mm(piece_count)

        current_deflection_deg = float(
            health_data.get(
                "current_deflection_deg",
                health_data.get("angle_deflection_deg", 0.0),
            )
        )
        if "max_allowed_deflection_deg" in health_data:
            max_allowed_deflection_deg = float(health_data["max_allowed_deflection_deg"])
        else:
            max_allowed_deflection_deg = self._engine.health_analyzer.angle_tolerance_deg

        is_slop_closed = bool(
            health_data.get(
                "is_slop_closed",
                is_closed and 0.0 < current_gap_mm <= max_allowed_gap_mm,
            )
        )

        self.health_warning_label.setText("")
        self.health_warning_label.hide()
        self.health_detail_label.setToolTip("")

        flow_has_conflict = bool(health_data.get("flow_has_conflict", False))
        flow_conflicting_ids = health_data.get("flow_conflicting_ids", [])
        if flow_has_conflict:
            i18n = get_i18n()
            conflict_count = (
                len(flow_conflicting_ids) if isinstance(flow_conflicting_ids, list) else 0
            )
            conflict_msg = i18n.t(
                "track_designer.flow.conflict_banner",
                default=(
                    f"Directional conflict detected across {conflict_count} piece(s). "
                    "Flip, rotate, or remove contradicting directional parts."
                ),
            )
            self.flow_conflict_banner.setText(conflict_msg)
            self.flow_conflict_banner.show()
            self.btn_select_flow_conflict.setEnabled(True)
            self.btn_select_flow_conflict.show()
        else:
            self.flow_conflict_banner.setText("")
            self.flow_conflict_banner.hide()
            self.btn_select_flow_conflict.setEnabled(False)
            self.btn_select_flow_conflict.hide()

        mode_has_conflict = bool(health_data.get("track_mode_has_conflict", False))
        mode_conflicting_ids = health_data.get("track_mode_conflicting_ids", [])
        if mode_has_conflict:
            i18n = get_i18n()
            m_count = len(mode_conflicting_ids) if isinstance(mode_conflicting_ids, list) else 0
            mode_msg = i18n.t(
                "track_designer.mode.conflict_banner",
                default=(
                    f"Analog/Digital conflict detected across {m_count} piece(s). "
                    "Remove incompatible analog-only or digital-only parts."
                ),
            )
            self.mode_conflict_banner.setText(mode_msg)
            self.mode_conflict_banner.show()
            self.btn_select_mode_conflict.setEnabled(True)
            self.btn_select_mode_conflict.show()
        else:
            self.mode_conflict_banner.setText("")
            self.mode_conflict_banner.hide()
            self.btn_select_mode_conflict.setEnabled(False)
            self.btn_select_mode_conflict.hide()

        self._refresh_track_mode_controls()

        if piece_count == 0:
            self.health_status_label.setText("No pieces placed")
            self.health_detail_label.setText("")
            self.health_detail_label.hide()
            self.btn_locate_gap.setEnabled(False)
            self.btn_locate_gap.hide()
            return

        threshold_subtitle = (
            f"Gap: {current_gap_mm:.1f} mm (Max Allowed: {max_allowed_gap_mm:.1f} mm) | "
            f"Deflection: {current_deflection_deg:.1f}° (Max: {max_allowed_deflection_deg:.1f}°)"
        )

        if is_closed and is_slop_closed:
            slop_status = (
                f"✓ Closed Circuit "
                f"(Slop: {current_gap_mm:.1f} mm / Max: {max_allowed_gap_mm:.1f} mm)"
            )
            if has_powerbase:
                self.health_status_label.setText(slop_status)
                self.health_detail_label.setText(threshold_subtitle)
            else:
                self.health_status_label.setText("⚠️ Missing Powerbase")
                self.health_detail_label.setText(
                    f"Closed Circuit (Slop: {current_gap_mm:.1f} mm / "
                    f"Max: {max_allowed_gap_mm:.1f} mm) ({piece_count} pieces) • "
                    f"{threshold_subtitle}"
                )
            self.health_detail_label.show()
            self.btn_locate_gap.setEnabled(False)
            self.btn_locate_gap.hide()
            return

        if is_closed:
            subtitle = raw_subtitle or "0 open port(s) • Gap: 0.0 mm | Deflection: 0.0°"
            if has_powerbase:
                self.health_status_label.setText(status_chip)
                self.health_detail_label.setText(subtitle)
            else:
                self.health_status_label.setText("⚠️ Missing Powerbase")
                self.health_detail_label.setText(
                    f"{status_text} ({piece_count} pieces) • {subtitle}"
                )
            self.health_detail_label.show()
            self.btn_locate_gap.setEnabled(False)
            self.btn_locate_gap.hide()
            return

        # Open Circuit
        if open_port_count >= 2 or current_gap_mm > 0.0:
            detail_text = threshold_subtitle
        else:
            detail_text = raw_subtitle or f"{open_port_count} open port(s)"
        if not has_powerbase:
            detail_text = f"{detail_text} • ⚠️ Missing Powerbase"

        self.health_status_label.setText(status_chip)
        self.health_detail_label.setText(detail_text)
        self.health_detail_label.show()

        if current_gap_mm > max_allowed_gap_mm:
            excess_mm = current_gap_mm - max_allowed_gap_mm
            warning_text = f"⚠️ Gap exceeds closure tolerance by {excess_mm:.1f} mm."
            self.health_warning_label.setText(warning_text)
            self.health_warning_label.show()
            self.health_detail_label.setToolTip(warning_text)

        self.btn_locate_gap.setEnabled(has_open_gap)
        self.btn_locate_gap.setVisible(has_open_gap)

    def _refresh_global_metrics(self) -> None:
        metrics = self._engine.compute_circuit_metrics()
        self.update_circuit_health(metrics)

        self._refresh_electrical_telemetry()

        lane_lengths: dict[str, float] = metrics["lane_lengths_m"]
        if lane_lengths:
            self.lane_metrics_label.setText(
                " | ".join(f"{lane}: {length:.2f} m" for lane, length in lane_lengths.items())
            )
        else:
            self.lane_metrics_label.setText("—")

        w_m = float(metrics["footprint_width_m"])
        h_m = float(metrics["footprint_height_m"])
        area_m2 = float(metrics["footprint_area_m2"])
        self.footprint_label.setText(f"{w_m:.2f} × {h_m:.2f} m ({area_m2:.2f} m²)")

        bom: list[dict[str, object]] = metrics["bom"]
        self.bom_table.setRowCount(len(bom))
        for row_idx, entry in enumerate(bom):
            sku_item = QTableWidgetItem(str(entry["sku"]))
            name_item = QTableWidgetItem(str(entry["name"]))
            qty_item = QTableWidgetItem(str(entry["qty"]))
            qty_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.bom_table.setItem(row_idx, 0, sku_item)
            self.bom_table.setItem(row_idx, 1, name_item)
            self.bom_table.setItem(row_idx, 2, qty_item)

        self._refresh_io_summary()
        self._refresh_global_sensors()

    def _refresh_io_summary(self) -> None:
        nodes = self._engine.list_io_nodes()
        if not nodes:
            self.io_summary_label.hide()
            return
        gates = sum(1 for n in nodes if n.role in {"lap_gate", "sector_gate"})
        outputs = sum(1 for n in nodes if n.direction == "output")
        self.io_summary_label.setText(
            f"Configured I/O & Sectors: {len(nodes)} markers ({gates} gates, {outputs} outputs)"
        )
        self.io_summary_label.show()

    def _build_sensors_tab(self) -> QWidget:
        i18n = get_i18n()
        page = QWidget(self.selection_tabs)
        page.setObjectName("TrackPropertiesSensorsTab")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Left-aligned Add Sensor Bar (Role is chosen in the configuration form below)
        add_row = QHBoxLayout()
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(6)

        self.btn_add_piece_sensor = QPushButton("+ Add Sensor", page)
        self.btn_add_piece_sensor.setObjectName("btn_add_piece_sensor")
        self.btn_add_piece_sensor.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_help_tooltip_key(
            self.btn_add_piece_sensor,
            "track_designer.help.add_piece_sensor",
            "Attach an I/O sensor or output marker directly to the selected track piece.",
            i18n=i18n,
        )
        self.btn_add_piece_sensor.clicked.connect(self._on_add_piece_sensor_clicked)
        add_row.addWidget(self.btn_add_piece_sensor)
        add_row.addStretch(1)
        self.piece_sensors_help_btn = HelpLinkButton(
            "track_designer.io_markers",
            i18n.t(
                "track_designer.help.io_markers_topic",
                default="Open Track Designer I/O Markers & Global Sensors help.",
            ),
            event_bus=self._event_bus,
            theme_manager=self._theme_manager,
            icon_manager=self._icon_manager,
            i18n=i18n,
            parent=page,
        )
        add_row.addWidget(self.piece_sensors_help_btn)
        layout.addLayout(add_row)

        # Piece Sensors List
        self.piece_sensors_list = QListWidget(page)
        self.piece_sensors_list.setObjectName("list_piece_sensors")
        self.piece_sensors_list.setMaximumHeight(120)
        self.piece_sensors_list.currentItemChanged.connect(self._on_sensor_list_selection_changed)
        layout.addWidget(self.piece_sensors_list)

        # Empty State Prompt
        self.no_sensors_label = QLabel(
            "No sensors on this piece. Click '+ Add Sensor' above to attach one.",
            page,
        )
        self.no_sensors_label.setObjectName("lbl_no_piece_sensors")
        self.no_sensors_label.setWordWrap(True)
        layout.addWidget(self.no_sensors_label)

        # Inline Selected Sensor Configuration Form
        self.sensor_detail_container = QWidget(page)
        self.sensor_detail_container.setObjectName("SensorDetailFormContainer")
        detail_layout = QVBoxLayout(self.sensor_detail_container)
        detail_layout.setContentsMargins(0, 4, 0, 0)
        detail_layout.setSpacing(6)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.io_label_edit = QLineEdit(self.sensor_detail_container)
        self.io_label_edit.setObjectName("edit_io_label")
        attach_help_tooltip_key(
            self.io_label_edit,
            "track_designer.help.io_label",
            "Human-readable name shown in the sensor list, canvas badge, and IO Simulator.",
            i18n=i18n,
        )
        self.io_label_edit.editingFinished.connect(self._emit_io_node_update)
        form.addRow("Label:", self.io_label_edit)

        self.io_role_combo = QComboBox(self.sensor_detail_container)
        self.io_role_combo.setObjectName("combo_io_role")
        for role in ALL_IO_ROLES:
            self.io_role_combo.addItem(role, role)
        attach_help_tooltip_key(
            self.io_role_combo,
            "track_designer.help.io_role",
            "Functional role of this sensor or actuator.",
            i18n=i18n,
        )
        self.io_role_combo.currentIndexChanged.connect(self._on_io_role_changed)
        form.addRow("Role:", self.io_role_combo)

        self.io_lane_combo = QComboBox(self.sensor_detail_container)
        self.io_lane_combo.setObjectName("combo_io_lane")
        self.io_lane_combo.addItem("All", "all")
        attach_help_tooltip_key(
            self.io_lane_combo,
            "track_designer.help.io_lane",
            "Track slot or lane this sensor monitors, or All for sensors spanning every lane.",
            i18n=i18n,
        )
        self.io_lane_combo.currentIndexChanged.connect(self._on_io_lane_changed)
        form.addRow("Slot / Lane:", self.io_lane_combo)

        self.io_offset_spin = QDoubleSpinBox(self.sensor_detail_container)
        self.io_offset_spin.setObjectName("spin_io_offset")
        self.io_offset_spin.setRange(0.0, 1000.0)
        self.io_offset_spin.setDecimals(1)
        self.io_offset_spin.setSuffix(" mm")
        attach_help_tooltip_key(
            self.io_offset_spin,
            "track_designer.help.io_offset",
            "Distance in millimetres along the selected slot from the entry edge of the piece.",
            i18n=i18n,
        )
        self.io_offset_spin.valueChanged.connect(self._emit_io_node_update)
        form.addRow("Offset (mm):", self.io_offset_spin)

        self.io_endpoint_combo = QComboBox(self.sensor_detail_container)
        self.io_endpoint_combo.setObjectName("combo_io_endpoint")
        attach_help_tooltip_key(
            self.io_endpoint_combo,
            "track_designer.help.io_endpoint",
            "Bind this sensor or output to an online Message service (MQTT) endpoint.",
            i18n=i18n,
        )
        self.io_endpoint_combo.currentIndexChanged.connect(self._on_io_endpoint_changed)
        form.addRow("Message service (MQTT):", self.io_endpoint_combo)

        detail_layout.addLayout(form)

        # Output-only test panel
        self.io_output_test_container = QWidget(self.sensor_detail_container)
        test_layout = QVBoxLayout(self.io_output_test_container)
        test_layout.setContentsMargins(0, 4, 0, 0)
        test_layout.setSpacing(4)
        self.io_command_combo = QComboBox(self.io_output_test_container)
        self.io_command_combo.setObjectName("combo_io_test_command")
        test_layout.addWidget(QLabel("Test Command:", self.io_output_test_container))
        test_layout.addWidget(self.io_command_combo)
        self.btn_io_test_output = QPushButton("⚡ Test Output", self.io_output_test_container)
        self.btn_io_test_output.setObjectName("btn_io_test_output")
        attach_help_tooltip_key(
            self.btn_io_test_output,
            "track_designer.help.io_test_output",
            "Publish the selected test command immediately over the Message service (MQTT).",
            i18n=i18n,
        )
        self.btn_io_test_output.clicked.connect(self._on_io_test_output_clicked)
        test_layout.addWidget(self.btn_io_test_output)
        self.io_output_test_container.hide()
        detail_layout.addWidget(self.io_output_test_container)

        self.btn_io_delete = QPushButton("🗑 Delete Sensor", self.sensor_detail_container)
        self.btn_io_delete.setObjectName("btn_io_delete")
        attach_help_tooltip_key(
            self.btn_io_delete,
            "track_designer.help.io_delete",
            "Remove the selected sensor from the track (undoable with Ctrl+Z).",
            i18n=i18n,
        )
        self.btn_io_delete.clicked.connect(self._on_io_delete_clicked)
        detail_layout.addWidget(self.btn_io_delete)

        layout.addWidget(self.sensor_detail_container)
        layout.addStretch(1)
        return page

    def _on_io_nodes_changed(self) -> None:
        self._refresh_io_summary()
        self._refresh_global_sensors()
        if self._active_piece_id:
            self._refresh_piece_sensors(self._active_piece_id)

    def _on_io_node_selected(self, node_id: object) -> None:
        if isinstance(node_id, str) and node_id:
            self.show_io_node(node_id)
        else:
            self._active_io_node_id = None
            self.refresh_from_selection()

    def select_global_sensor_in_tab(self, node_id: str) -> None:
        """Switch to the track-level ``Sensors`` tab and highlight global ``node_id``."""
        node = self._engine.get_io_node(node_id)
        if node is None or not node.is_global:
            return
        self._active_global_io_node_id = node.node_id
        self.mode_stack.setCurrentIndex(self.GLOBAL_PAGE_INDEX)
        self._refresh_global_sensors(select_node_id=node.node_id)
        self.global_tabs.setCurrentIndex(self.SENSORS_TAB_INDEX)

    def select_sensor_in_tab(self, node_id: str) -> None:
        """Switch to the ``Sensors`` tab and highlight ``node_id`` in the sensor list."""
        node = self._engine.get_io_node(node_id)
        if node is None:
            return
        if node.is_global:
            self.select_global_sensor_in_tab(node.node_id)
            return
        self._active_piece_id = node.instance_id
        self._active_io_node_id = node.node_id
        self.mode_stack.setCurrentIndex(self.SELECTION_PAGE_INDEX)
        self.selection_tabs.setTabEnabled(self.SENSORS_TAB_INDEX, True)
        self._refresh_piece_sensors(node.instance_id, select_node_id=node.node_id)
        self.selection_tabs.setCurrentIndex(self.SENSORS_TAB_INDEX)

    def show_io_node(self, node_id: str) -> None:
        """Select parent piece, switch to the ``Sensors`` tab, and populate ``node_id``."""
        node = self._engine.get_io_node(node_id)
        if node is None:
            self._active_io_node_id = None
            self.mode_stack.setCurrentIndex(self.GLOBAL_PAGE_INDEX)
            return
        self.select_sensor_in_tab(node.node_id)

    def _populate_sensor_detail_form(self, node: IoNode | None) -> None:
        if node is None:
            self._active_io_node_id = None
            self.sensor_detail_container.setEnabled(False)
            self.no_sensors_label.setVisible(self.piece_sensors_list.count() == 0)
            self._is_updating = True
            try:
                self.io_label_edit.clear()
                self.io_output_test_container.hide()
            finally:
                self._is_updating = False
            return

        self._active_io_node_id = node.node_id
        self.no_sensors_label.hide()
        self.sensor_detail_container.setEnabled(True)
        self._is_updating = True
        try:
            self.io_label_edit.setText(node.label)
            role_idx = self.io_role_combo.findData(node.role)
            if role_idx >= 0:
                self.io_role_combo.setCurrentIndex(role_idx)

            piece = self._engine.graph.get_piece(node.instance_id) if node.instance_id else None
            part_def = (
                self._engine.get_part_definition(piece.part_number) if piece is not None else None
            )
            slots = get_available_slots(part_def)
            lane_val = node.lane or "all"
            self._populate_io_lane_combo(slots, lane_val)
            max_len = self._max_length_for_selected_slot(slots, lane_val)
            self.io_offset_spin.setRange(0.0, max_len)
            offset_val = float(node.offset_mm if node.offset_mm is not None else 0.0)
            self.io_offset_spin.setValue(max(0.0, min(max_len, offset_val)))
            self._populate_io_endpoints_for_node(node)
        finally:
            self._is_updating = False

    def _on_sensor_list_selection_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if self._is_updating:
            return
        if current is None:
            self._populate_sensor_detail_form(None)
            return
        node_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        node = self._engine.get_io_node(node_id) if node_id else None
        self._populate_sensor_detail_form(node)

    def _populate_io_lane_combo(self, slots: list[dict[str, Any]], current_lane: str) -> None:
        self.io_lane_combo.blockSignals(True)
        self.io_lane_combo.clear()
        self.io_lane_combo.addItem("All", "all")
        for slot in slots:
            self.io_lane_combo.addItem(str(slot["label"]), str(slot["slot_id"]))
        idx = self.io_lane_combo.findData(current_lane)
        if idx < 0 and current_lane.isdigit():
            idx = self.io_lane_combo.findData(f"L{current_lane}")
        self.io_lane_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.io_lane_combo.blockSignals(False)

    @staticmethod
    def _max_length_for_selected_slot(slots: list[dict[str, Any]], slot_id: str) -> float:
        if not slots:
            return 350.0
        for s in slots:
            if str(s["slot_id"]).lower() == str(slot_id).strip().lower():
                return max(1.0, float(s["length_mm"]))
        return max(1.0, max(float(s["length_mm"]) for s in slots))

    def _on_io_lane_changed(self, _index: int) -> None:
        if self._is_updating or self._active_io_node_id is None:
            return
        node = self._engine.get_io_node(self._active_io_node_id)
        if node is not None:
            piece = self._engine.graph.get_piece(node.instance_id)
            part_def = (
                self._engine.get_part_definition(piece.part_number) if piece is not None else None
            )
            slots = get_available_slots(part_def)
            lane_val = str(self.io_lane_combo.currentData() or "all")
            max_len = self._max_length_for_selected_slot(slots, lane_val)
            self._is_updating = True
            try:
                self.io_offset_spin.setRange(0.0, max_len)
                if self.io_offset_spin.value() > max_len:
                    self.io_offset_spin.setValue(max_len)
            finally:
                self._is_updating = False
        self._emit_io_node_update()

    def _on_add_piece_sensor_clicked(self) -> None:
        ids = self._engine.selected_piece_ids
        target_id = next(iter(ids)) if len(ids) == 1 else self._active_piece_id
        if not target_id:
            return
        self.io_node_add_requested.emit(target_id, "lap_gate")

    def _on_add_global_sensor_clicked(self) -> None:
        self.io_node_add_requested.emit("", "start_lights")

    def _refresh_global_sensors(self, *, select_node_id: str | None = None) -> None:
        global_nodes = [n for n in self._engine.list_io_nodes() if n.is_global]
        tab_title = f"Sensors ({len(global_nodes)})" if global_nodes else "Sensors"
        self.global_tabs.setTabText(self.SENSORS_TAB_INDEX, tab_title)

        target_node_id = select_node_id or self._active_global_io_node_id
        self.global_sensors_list.blockSignals(True)
        self.global_sensors_list.clear()
        selected_row = -1
        for idx, node in enumerate(global_nodes):
            ep_txt = node.bound_endpoint or "Unbound"
            item = QListWidgetItem(f"{node.label} [{node.role}] ({ep_txt})")
            item.setData(Qt.ItemDataRole.UserRole, node.node_id)
            self.global_sensors_list.addItem(item)
            if node.node_id == target_node_id:
                selected_row = idx

        if selected_row < 0 and global_nodes:
            selected_row = 0
        if selected_row >= 0:
            self.global_sensors_list.setCurrentRow(selected_row)
            chosen_node: IoNode | None = global_nodes[selected_row]
        else:
            chosen_node = None
        self.global_sensors_list.blockSignals(False)
        self._populate_global_sensor_detail_form(chosen_node)

    def _populate_global_sensor_detail_form(self, node: IoNode | None) -> None:
        if node is None:
            self._active_global_io_node_id = None
            self.global_sensor_detail_container.setEnabled(False)
            self.no_global_sensors_label.setVisible(self.global_sensors_list.count() == 0)
            self._is_updating = True
            try:
                self.global_io_label_edit.clear()
                self.global_io_output_test_container.hide()
            finally:
                self._is_updating = False
            return

        self._active_global_io_node_id = node.node_id
        self.no_global_sensors_label.hide()
        self.global_sensor_detail_container.setEnabled(True)
        self._is_updating = True
        try:
            self.global_io_label_edit.setText(node.label)
            role_idx = self.global_io_role_combo.findData(node.role)
            if role_idx < 0:
                self.global_io_role_combo.addItem(node.role, node.role)
                role_idx = self.global_io_role_combo.count() - 1
            self.global_io_role_combo.setCurrentIndex(role_idx)
            self._populate_endpoints_into_combo(
                node,
                self.global_io_endpoint_combo,
                self.global_io_output_test_container,
                self.global_io_command_combo,
            )
        finally:
            self._is_updating = False

    def _on_global_sensor_list_selection_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if self._is_updating:
            return
        if current is None:
            self._populate_global_sensor_detail_form(None)
            return
        node_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        node = self._engine.get_io_node(node_id) if node_id else None
        self._populate_global_sensor_detail_form(node)

    def _on_global_io_role_changed(self, _index: int) -> None:
        self._emit_global_io_node_update()
        if self._active_global_io_node_id:
            node = self._engine.get_io_node(self._active_global_io_node_id)
            if node is not None:
                self._populate_endpoints_into_combo(
                    node,
                    self.global_io_endpoint_combo,
                    self.global_io_output_test_container,
                    self.global_io_command_combo,
                )

    def _on_global_io_endpoint_changed(self, _index: int) -> None:
        self._emit_global_io_node_update()
        if self._active_global_io_node_id:
            node = self._engine.get_io_node(self._active_global_io_node_id)
            if node is not None:
                self._refresh_output_commands_into_combo(
                    node,
                    self.global_io_output_test_container,
                    self.global_io_command_combo,
                )

    def _emit_global_io_node_update(self, *_args: object) -> None:
        if self._is_updating or self._active_global_io_node_id is None:
            return
        updates = {
            "label": self.global_io_label_edit.text().strip(),
            "role": str(self.global_io_role_combo.currentData() or "start_lights"),
            "bound_endpoint": str(self.global_io_endpoint_combo.currentData() or ""),
        }
        self.io_node_updated.emit(self._active_global_io_node_id, updates)

    def _on_global_io_test_output_clicked(self) -> None:
        if self._active_global_io_node_id is None:
            return
        node = self._engine.get_io_node(self._active_global_io_node_id)
        if node is None or not node.bound_endpoint:
            return
        cmd = str(
            self.global_io_command_combo.currentData() or self.global_io_command_combo.currentText()
        )
        self._send_output_test_command(node, cmd)

    def _on_global_io_delete_clicked(self) -> None:
        if self._active_global_io_node_id is not None:
            self.io_node_delete_requested.emit(self._active_global_io_node_id)

    def _refresh_piece_sensors(
        self,
        instance_id: str | None,
        *,
        select_node_id: str | None = None,
    ) -> None:
        if not instance_id:
            self._active_piece_id = None
            self.selection_tabs.setTabText(self.SENSORS_TAB_INDEX, "Sensors")
            self.selection_tabs.setTabEnabled(self.SENSORS_TAB_INDEX, False)
            self.selection_tabs.setCurrentIndex(self.PROPERTIES_TAB_INDEX)
            self.piece_sensors_list.blockSignals(True)
            self.piece_sensors_list.clear()
            self.piece_sensors_list.blockSignals(False)
            self._populate_sensor_detail_form(None)
            return

        self._active_piece_id = instance_id
        self.selection_tabs.setTabEnabled(self.SENSORS_TAB_INDEX, True)
        piece = self._engine.graph.get_piece(instance_id)
        part_def = (
            self._engine.get_part_definition(piece.part_number) if piece is not None else None
        )
        attached = [n for n in self._engine.list_io_nodes() if n.instance_id == instance_id]
        tab_title = f"Sensors ({len(attached)})" if attached else "Sensors"
        self.selection_tabs.setTabText(self.SENSORS_TAB_INDEX, tab_title)

        target_node_id = select_node_id or self._active_io_node_id
        self.piece_sensors_list.blockSignals(True)
        self.piece_sensors_list.clear()
        selected_row = -1
        for idx, node in enumerate(attached):
            slot_txt = format_slot_label(node.lane, part_def)
            ep_txt = node.bound_endpoint or "Unbound"
            item = QListWidgetItem(
                f"{node.label} [{node.role}] • {slot_txt} @ {node.offset_mm:.0f} mm ({ep_txt})"
            )
            item.setData(Qt.ItemDataRole.UserRole, node.node_id)
            self.piece_sensors_list.addItem(item)
            if node.node_id == target_node_id:
                selected_row = idx

        if selected_row < 0 and attached:
            selected_row = 0
        if selected_row >= 0:
            self.piece_sensors_list.setCurrentRow(selected_row)
            chosen_node: IoNode | None = attached[selected_row]
        else:
            chosen_node = None
        self.piece_sensors_list.blockSignals(False)
        self._populate_sensor_detail_form(chosen_node)

    def _populate_endpoints_into_combo(
        self,
        node: IoNode,
        endpoint_combo: QComboBox,
        output_container: QWidget,
        command_combo: QComboBox,
    ) -> None:
        endpoint_combo.blockSignals(True)
        endpoint_combo.clear()
        endpoint_combo.addItem("(Unbound / Virtual)", "")
        matched_index = 0
        for manifest, ep, key in self._io_registry.list_endpoints(direction=node.direction):
            endpoint_combo.addItem(f"{manifest.device_name}: {ep.label}", key)
            if key == node.bound_endpoint:
                matched_index = endpoint_combo.count() - 1
        if node.bound_endpoint and matched_index == 0:
            endpoint_combo.addItem(f"{node.bound_endpoint} (Offline)", node.bound_endpoint)
            matched_index = endpoint_combo.count() - 1
        endpoint_combo.setCurrentIndex(matched_index)
        endpoint_combo.blockSignals(False)

        self._refresh_output_commands_into_combo(node, output_container, command_combo)

    def _populate_io_endpoints_for_node(self, node: IoNode) -> None:
        self._populate_endpoints_into_combo(
            node,
            self.io_endpoint_combo,
            self.io_output_test_container,
            self.io_command_combo,
        )

    def _refresh_output_commands_into_combo(
        self,
        node: IoNode,
        output_container: QWidget,
        command_combo: QComboBox,
    ) -> None:
        if node.direction != "output":
            output_container.hide()
            return
        command_combo.clear()
        commands: list[str] = []
        if node.bound_endpoint:
            resolved = self._io_registry.get_endpoint(node.bound_endpoint)
            if resolved is not None:
                commands = list(resolved[1].commands)
        if not commands:
            if node.role == "race_control":
                commands = ["start", "pause", "reset"]
            elif node.role == "car_control":
                commands = ["set_speed", "set_brake", "set_fuel", "set_power_limit"]
            elif node.role == "position_tower":
                commands = ["set_pos", "set_lap", "clear"]
            else:
                commands = ["on", "off", "green", "yellow", "red_1", "red_5"]
        for cmd in commands:
            command_combo.addItem(cmd, cmd)
        output_container.show()

    def _refresh_io_output_commands(self, node: IoNode) -> None:
        self._refresh_output_commands_into_combo(
            node, self.io_output_test_container, self.io_command_combo
        )

    def _refresh_io_endpoints_combo(self) -> None:
        if self._active_io_node_id is not None:
            node = self._engine.get_io_node(self._active_io_node_id)
            if node is not None:
                self._populate_io_endpoints_for_node(node)
        if self._active_global_io_node_id is not None:
            gnode = self._engine.get_io_node(self._active_global_io_node_id)
            if gnode is not None:
                self._populate_endpoints_into_combo(
                    gnode,
                    self.global_io_endpoint_combo,
                    self.global_io_output_test_container,
                    self.global_io_command_combo,
                )

    def _on_io_role_changed(self, _index: int) -> None:
        self._emit_io_node_update()
        if self._active_io_node_id:
            node = self._engine.get_io_node(self._active_io_node_id)
            if node is not None:
                self._populate_io_endpoints_for_node(node)

    def _on_io_endpoint_changed(self, _index: int) -> None:
        self._emit_io_node_update()
        if self._active_io_node_id:
            node = self._engine.get_io_node(self._active_io_node_id)
            if node is not None:
                self._refresh_io_output_commands(node)

    def _emit_io_node_update(self, *_args: object) -> None:
        if self._is_updating or self._active_io_node_id is None:
            return
        updates = {
            "label": self.io_label_edit.text().strip(),
            "role": str(self.io_role_combo.currentData() or "sector_gate"),
            "lane": str(self.io_lane_combo.currentData() or "all"),
            "offset_mm": float(self.io_offset_spin.value()),
            "bound_endpoint": str(self.io_endpoint_combo.currentData() or ""),
        }
        self.io_node_updated.emit(self._active_io_node_id, updates)

    def _send_output_test_command(self, node: IoNode, cmd: str) -> None:
        cmd_lower = cmd.strip().lower()
        if cmd_lower in {"on", "off"} and node.role == "power_relay":
            payload: dict[str, Any] = {"power": cmd_lower == "on"}
        elif node.role == "race_control" or cmd_lower in {"start", "pause", "reset"}:
            payload = {"command": cmd_lower}
        elif node.role == "car_control" or cmd_lower in {
            "set_speed",
            "set_brake",
            "set_fuel",
            "set_power_limit",
        }:
            payload = {"command": cmd_lower, "address": 0, "value": 10}
        elif node.role == "position_tower" or cmd_lower in {"set_pos", "set_lap", "clear"}:
            payload = (
                {"command": "clear"}
                if cmd_lower == "clear"
                else {"command": cmd_lower, "address": 0, "position": 1, "value": 1}
            )
        else:
            payload = {"state": cmd}
        self._io_registry.send_output_command(self._mqtt_service, node.bound_endpoint, payload)

    def _on_io_test_output_clicked(self) -> None:
        if self._active_io_node_id is None:
            return
        node = self._engine.get_io_node(self._active_io_node_id)
        if node is None or not node.bound_endpoint:
            return
        cmd = str(self.io_command_combo.currentData() or self.io_command_combo.currentText())
        self._send_output_test_command(node, cmd)

    def _on_io_delete_clicked(self) -> None:
        if self._active_io_node_id is not None:
            self.io_node_delete_requested.emit(self._active_io_node_id)

    def _refresh_electrical_telemetry(self) -> None:
        """Populate and toggle the Electrical Telemetry Card when Power Overlay is active."""
        if not self._power_overlay_active:
            self.electrical_card.hide()
            return
        sim = self._engine.evaluate_power_distribution()
        if not sim.available:
            self.electrical_card.hide()
            return
        self.supply_voltage_label.setText(f"Supply Voltage: {sim.supply_label}")
        self.max_drop_label.setText(
            f"Max Predicted Drop: {sim.max_drop_v:.2f} V at "
            f"{sim.max_drop_distance_m:.1f} m ({sim.max_drop_lane})"
        )
        if sim.booster_taps:
            joints = ", ".join(tap.joint_id for tap in sim.booster_taps)
            self.booster_taps_label.setText(
                f"Booster Taps Required: {len(sim.booster_taps)} ({joints})"
            )
        else:
            self.booster_taps_label.setText("Booster Taps Required: 0")
        self.electrical_card.show()

    def refresh_from_selection(self, *_args: object) -> None:
        """Synchronize the dock mode and selection controls with the engine's selection."""
        ids = self._engine.selected_piece_ids
        # Populate controls with their own signals blocked so programmatic value changes
        # can never echo rotation previews / property edits back into the scene.
        prev_spin_blocked = self.rotation_spinbox.blockSignals(True)
        prev_slider_blocked = self.rotation_slider.blockSignals(True)
        self._is_updating = True
        try:
            if not ids:
                if self._engine.selected_io_node_id is not None:
                    self.show_io_node(self._engine.selected_io_node_id)
                    return
                self._base_angle_deg = 0.0
                self.selection_summary_label.setText("No pieces selected")
                self.btn_view_in_catalog.hide()
                self.flow_direction_card.hide()
                self.selection_track_mode_card.hide()
                self.rotation_spinbox.setValue(0.0)
                self.rotation_slider.setValue(0)
                self.rotation_spinbox.setEnabled(False)
                self.rotation_slider.setEnabled(False)
                self.apply_button.setEnabled(False)
                self.z_index_label.setText("Z-Index: —")
                self.mode_stack.setCurrentIndex(self.GLOBAL_PAGE_INDEX)
                self._refresh_global_sensors()
                self.rotation_preview_cleared.emit()
                return

            self.mode_stack.setCurrentIndex(self.SELECTION_PAGE_INDEX)

            selected_pieces = [
                p for iid in ids if (p := self._engine.graph.get_piece(iid)) is not None
            ]
            if len(ids) == 1 and selected_pieces:
                piece = selected_pieces[0]
                self._base_angle_deg = float(piece.rotation_deg) % 360.0
                part_def = self._engine.get_part_definition(piece.part_number)
                part_name = (
                    str(part_def.get("name") or piece.part_number)
                    if part_def is not None
                    else piece.part_number
                )
                self.selection_summary_label.setText(
                    format_part_title(part_name, piece.part_number)
                )
                self.z_index_label.setText(f"Z-Index: {piece.z_index}")
                self.btn_view_in_catalog.show()
                self._refresh_flow_direction_card(part_def)
                self._refresh_selection_track_mode_card(part_def)
                self._refresh_piece_sensors(piece.instance_id)
            else:
                primary = (
                    self._engine.graph.get_piece(self._engine.selected_piece_id)
                    if self._engine.selected_piece_id is not None
                    else None
                )
                self._base_angle_deg = (
                    float(primary.rotation_deg) % 360.0 if primary is not None else 0.0
                )
                self.selection_summary_label.setText(f"Multiple Parts ({len(ids)} selected)")
                z_values = {p.z_index for p in selected_pieces}
                if len(z_values) == 1:
                    self.z_index_label.setText(f"Z-Index: {next(iter(z_values))}")
                else:
                    self.z_index_label.setText("Z-Index: Mixed")
                self.btn_view_in_catalog.hide()
                self.flow_direction_card.hide()
                self.selection_track_mode_card.hide()
                self._refresh_piece_sensors(None)

            self.rotation_spinbox.setEnabled(True)
            self.rotation_slider.setEnabled(True)
            self.apply_button.setEnabled(True)
            self.rotation_spinbox.setValue(self._base_angle_deg)
            self.rotation_slider.setValue(int(round(self._base_angle_deg)) % 360)
        finally:
            self._is_updating = False
            self.rotation_spinbox.blockSignals(prev_spin_blocked)
            self.rotation_slider.blockSignals(prev_slider_blocked)

    def _refresh_flow_direction_card(self, part_def: dict[str, Any] | None) -> None:
        """Show and synchronize the Flow Direction card for start-grid/powerbase pieces."""
        if not is_flow_anchor_part(part_def):
            self.flow_direction_card.hide()
            return

        i18n = get_i18n()
        flow_state = self._engine.evaluate_flow_direction()
        if flow_state.direction == "reverse":
            dir_text = i18n.t("track_designer.flow.reverse", default="Reversed (Exit → Entry)")
        else:
            dir_text = i18n.t("track_designer.flow.forward", default="Forward (Entry → Exit)")
        self.flow_direction_label.setText(dir_text)

        if flow_state.has_conflict:
            self.flow_status_label.setText(
                i18n.t(
                    "track_designer.flow.status_conflict",
                    default="Conflict: directional parts disagree on travel direction",
                )
            )
            danger = self._tokens.get("accent_danger", "#EF4444")
            self.flow_status_label.setStyleSheet(
                f"color: {danger}; background: transparent; border: none; font-weight: 600;"
            )
            self.flow_status_label.show()
            self.btn_swap_flow_direction.setEnabled(False)
            self.btn_swap_flow_direction.setToolTip(
                i18n.t(
                    "track_designer.flow.swap_conflict_tooltip",
                    default="Resolve conflicting directional parts before changing flow direction",
                )
            )
        elif flow_state.is_locked:
            self.flow_status_label.setText(
                i18n.t(
                    "track_designer.flow.status_locked",
                    default="Locked by directional track pieces",
                )
            )
            accent = self._tokens.get("accent_electric", "#38BDF8")
            self.flow_status_label.setStyleSheet(
                f"color: {accent}; background: transparent; border: none; font-weight: 600;"
            )
            self.flow_status_label.show()
            self.btn_swap_flow_direction.setEnabled(False)
            self.btn_swap_flow_direction.setToolTip(
                i18n.t(
                    "track_designer.flow.swap_locked_tooltip",
                    default=(
                        "Directional parts on the track determine and lock the flow direction"
                    ),
                )
            )
        else:
            self.flow_status_label.setText("")
            self.flow_status_label.hide()
            self.btn_swap_flow_direction.setEnabled(True)
            self.btn_swap_flow_direction.setToolTip(
                i18n.t(
                    "track_designer.flow.swap_tooltip",
                    default="Swap the circuit's racing flow direction between forward and reverse",
                )
            )

        self.flow_direction_card.show()

    def _sync_mode_combo_and_status(
        self,
        combo: QComboBox,
        status_label: QLabel,
    ) -> None:
        i18n = get_i18n()
        state = self._engine.evaluate_track_mode()
        combo.blockSignals(True)
        idx = combo.findData(state.mode)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.setEnabled(not state.is_locked)
        combo.blockSignals(False)

        if state.has_conflict:
            msg = i18n.t(
                "track_designer.mode.status_conflict",
                default="Conflict: analog-only and digital-only parts cannot be mixed",
            )
            tip = i18n.t(
                "track_designer.mode.tooltip_conflict",
                default="Resolve analog/digital part conflict before changing track mode",
            )
            danger = self._tokens.get("accent_danger", "#EF4444")
            status_label.setText(msg)
            status_label.setStyleSheet(
                f"color: {danger}; background: transparent; border: none; font-weight: 600;"
            )
            status_label.show()
            combo.setToolTip(tip)
        elif state.lock_reason == "digital_parts":
            msg = i18n.t(
                "track_designer.mode.status_locked_digital",
                default="Locked to Digital: digital-only parts are installed on the track",
            )
            accent = self._tokens.get("accent_electric", "#38BDF8")
            status_label.setText(msg)
            status_label.setStyleSheet(
                f"color: {accent}; background: transparent; border: none; font-weight: 600;"
            )
            status_label.show()
            combo.setToolTip(msg)
        elif state.lock_reason == "analog_parts":
            msg = i18n.t(
                "track_designer.mode.status_locked_analog",
                default="Locked to Analog: analog-only parts are installed on the track",
            )
            accent = self._tokens.get("accent_electric", "#38BDF8")
            status_label.setText(msg)
            status_label.setStyleSheet(
                f"color: {accent}; background: transparent; border: none; font-weight: 600;"
            )
            status_label.show()
            combo.setToolTip(msg)
        else:
            status_label.setText("")
            status_label.hide()
            combo.setToolTip(
                i18n.t(
                    "track_designer.mode.tooltip_unlocked",
                    default="Switch layout electrical mode between Analog and Digital",
                )
            )

    def _refresh_track_mode_controls(self) -> None:
        self._sync_mode_combo_and_status(self.track_mode_combo, self.track_mode_status_label)
        self._sync_mode_combo_and_status(
            self.selection_track_mode_combo,
            self.selection_track_mode_status_label,
        )

    def _refresh_selection_track_mode_card(self, part_def: dict[str, Any] | None) -> None:
        if not is_powerbase_part(part_def):
            self.selection_track_mode_card.hide()
            return
        self._sync_mode_combo_and_status(
            self.selection_track_mode_combo,
            self.selection_track_mode_status_label,
        )
        self.selection_track_mode_card.show()

    def _on_global_track_mode_changed(self, _index: int) -> None:
        mode = str(self.track_mode_combo.currentData() or "analog")
        self.track_mode_change_requested.emit(mode)

    def _on_selection_track_mode_changed(self, _index: int) -> None:
        mode = str(self.selection_track_mode_combo.currentData() or "analog")
        self.track_mode_change_requested.emit(mode)

    def _on_spinbox_changed(self, value: float) -> None:
        if self._is_updating or not self._engine.selected_piece_ids:
            return
        self._is_updating = True
        try:
            self.rotation_slider.setValue(int(round(value)) % 360)
        finally:
            self._is_updating = False
        delta = float(value) - self._base_angle_deg
        self.rotation_preview_changed.emit(delta)

    def _on_slider_changed(self, value: int) -> None:
        if self._is_updating or not self._engine.selected_piece_ids:
            return
        self._is_updating = True
        try:
            self.rotation_spinbox.setValue(float(value))
        finally:
            self._is_updating = False
        delta = float(value) - self._base_angle_deg
        self.rotation_preview_changed.emit(delta)

    def apply_rotation(self) -> None:
        """Commit the previewed rotation delta and clear the ghost outline."""
        if not self._engine.selected_piece_ids:
            return
        delta = float(self.rotation_spinbox.value()) - self._base_angle_deg
        self.rotation_preview_cleared.emit()
        if abs(delta) > 1e-6:
            self.rotation_apply_requested.emit(delta)

    def on_show_in_part_manager_clicked(self) -> None:
        """Request cross-module inspection of the single selected track piece in Parts Manager."""
        ids = self._engine.selected_piece_ids
        if len(ids) != 1:
            return
        piece = self._engine.graph.get_piece(next(iter(ids)))
        if piece is None:
            return
        part_number = str(piece.part_number)
        system_id = str(getattr(piece, "system_id", "") or "")
        if not system_id:
            part_def = self._engine.get_part_definition(part_number)
            if part_def is not None:
                system_id = str(part_def.get("system_id") or "")
        if not system_id:
            system_id = "scalextric_sport_132"
        bus = self._event_bus if self._event_bus is not None else get_event_bus()
        bus.inspect_part_requested.emit(part_number, system_id)

    def _on_view_in_catalog_clicked(self) -> None:
        """Backward-compatible alias for ``on_show_in_part_manager_clicked``."""
        self.on_show_in_part_manager_clicked()
