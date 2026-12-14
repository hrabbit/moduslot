"""Tests for opt-in inline i18n tooltips, HelpLinkButton click-through, and legacy safety."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from pytestqt.qtbot import QtBot

from modules.carrera_digital.preferences_widget import CarreraPreferencesWidget
from modules.esp32_relay.preferences_widget import Esp32RelayPreferencesWidget
from modules.iosimulator.service import IoSimulatorEngine
from modules.iosimulator.simulator_window import IoSimulatorWindow
from modules.parts_manager.engine import PartsManagerEngine
from modules.scalextric_arc_pro.engine import ArcProEngine
from modules.scalextric_arc_pro.preferences_widget import ArcProPreferencesWidget
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from moduslot.core.config import ConfigManager
from moduslot.core.help import HelpRegistry, HelpTopic
from moduslot.core.i18n import I18nManager
from moduslot.core.theme import ThemeManager
from moduslot.modules.base import BaseEngine, BaseModule, ModuleMetadata, ModuleState
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.icons import IconManager
from moduslot.ui.main_window import MainWindow
from moduslot.ui.preferences.dialog import PreferencesDialog
from moduslot.ui.widgets.help_link import (
    HelpLinkButton,
    attach_help_tooltip,
    attach_help_tooltip_key,
)


def _load_sync_wiki_module() -> Any:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "sync_wiki.py"
    spec = importlib.util.spec_from_file_location("moduslot_sync_wiki_inline", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _assert_translated_tooltip(widget: Any) -> None:
    tip = widget.toolTip().strip()
    assert tip, f"Expected non-empty tooltip on {widget.objectName() or widget}"
    assert " " in tip, f"Tooltip looks like a raw i18n key: {tip!r}"
    assert not tip.startswith(("help.", "track_designer.", "esp32_relay.", "carrera_digital."))


def test_help_link_button_tooltip_theme_and_click_opens_exact_topic(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """HelpLinkButton shows its translated summary tooltip and opens HelpDialog to topic_id."""
    assert isolated_runtime_root.name == ".moduslot"

    registry = HelpRegistry()
    registry.register_core_topics(
        [
            HelpTopic(
                id="getting_started",
                title="Getting Started",
                content_markdown="# Getting Started\n\nWorkbench tour.",
                order=10,
            ),
            HelpTopic(
                id="preferences_reference",
                title="Preferences Reference",
                content_markdown="# Preferences\n\nSettings guide.",
                order=20,
            ),
        ]
    )
    registry.register_module_topics(
        "track_designer",
        "Track Designer",
        [
            HelpTopic(
                id="overview",
                title="Track Designer Overview",
                content_markdown="# Track Designer\n\nOverview.",
                order=10,
            ),
            HelpTopic(
                id="io_markers",
                title="I/O Markers",
                content_markdown="# I/O Markers\n\nSensors guide.",
                order=20,
            ),
        ],
    )

    event_bus = EventBus()
    db_manager = DatabaseManager()
    mqtt_service = MqttService(event_bus=event_bus)
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    theme_manager = ThemeManager()
    icon_manager = IconManager(theme_manager=theme_manager)
    i18n = I18nManager()
    module_manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[],
        help_registry=registry,
    )
    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        mqtt_service=mqtt_service,
        module_manager=module_manager,
        config_manager=config_manager,
        theme_manager=theme_manager,
        help_registry=registry,
    )
    qtbot.addWidget(window)

    summary = i18n.t(
        "help.preferences.general.topic",
        default="Open Preferences help.",
    )
    btn = HelpLinkButton(
        "track_designer.io_markers",
        summary,
        anchor="global-sensors",
        event_bus=event_bus,
        icon_manager=icon_manager,
        theme_manager=theme_manager,
        i18n=i18n,
    )
    qtbot.addWidget(btn)

    # Also test attach_help_tooltip / attach_help_tooltip_key helpers and default summary
    lbl = QLabel("Sample")
    qtbot.addWidget(lbl)
    attach_help_tooltip(lbl, "Plain summary text.")
    assert lbl.toolTip() == "Plain summary text."
    attach_help_tooltip(lbl, "   ")
    assert lbl.toolTip() == "Plain summary text."
    attach_help_tooltip_key(lbl, "help.preferences.general.units", "Fallback units tip", i18n=i18n)
    _assert_translated_tooltip(lbl)

    default_btn = HelpLinkButton("getting_started", event_bus=event_bus, i18n=i18n)
    qtbot.addWidget(default_btn)
    assert default_btn.target_reference == "getting_started"
    _assert_translated_tooltip(default_btn)

    try:
        assert btn.toolTip() == summary
        assert btn.target_reference == "track_designer.io_markers#global-sensors"

        # Theme switch re-renders icon and style cleanly
        theme_manager.apply_theme("Modern", "Light")
        theme_manager.apply_theme("Modern", "Dark")

        # Click opens HelpDialog on the exact topic without importing MainWindow
        qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
        assert window._help_dialog is not None
        assert window._help_dialog.isVisible()
        assert window._help_dialog.current_topic_id == "track_designer.io_markers"

        # Unknown subtopic on a known module falls back to that module's overview topic
        event_bus.help_requested.emit("track_designer.nonexistent_subpage")
        assert window._help_dialog.current_topic_id == "track_designer.overview"

        # Completely unknown topic falls back safely to core first topic without raising
        event_bus.help_requested.emit("unknown_module.unknown_topic")
        assert window._help_dialog.current_topic_id == "getting_started"
    finally:
        window.close()


def test_minimal_legacy_module_without_help_loads_and_passes_validation(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """A minimal legacy BaseModule with no tooltips, HelpLinkButton, or docs/help/ works cleanly."""
    assert isolated_runtime_root.name == ".moduslot"

    class _LegacyEngine(BaseEngine):
        pass

    class _LegacyMinimalModule(BaseModule):
        def create_engine(self) -> BaseEngine:
            return _LegacyEngine()

        def create_view(self, engine: BaseEngine) -> None:
            del engine
            return None

    meta = ModuleMetadata(
        id="legacy_plugin",
        name="Legacy Plugin",
        version="1.0.0",
        author="External",
        description="Minimal legacy module without any inline help.",
        entry_point="module.py",
        has_view=False,
    )
    mod = _LegacyMinimalModule(metadata=meta)
    db_manager = DatabaseManager()
    mod.initialize(event_bus=EventBus(), db_manager=db_manager)
    assert mod.state is ModuleState.LOADED
    assert mod.get_help_topics() == []
    assert mod.get_active_help_topic_id() is None
    mod.teardown()
    db_manager.close_all()

    # Validate that sync_wiki's topic-ID checker never fails on a legacy module without docs/help
    sync_wiki = _load_sync_wiki_module()
    fake_repo = tmp_path / "repo"
    (fake_repo / "modules" / "legacy_plugin").mkdir(parents=True)
    (fake_repo / "modules" / "legacy_plugin" / "module.py").write_text(
        "class Legacy:\n    pass\n",
        encoding="utf-8",
    )
    assert sync_wiki.validate_help_topic_references(fake_repo) == []


def test_all_builtin_help_link_topic_ids_resolve_and_dead_links_fail(
    tmp_path: Path,
) -> None:
    """Every built-in HelpLinkButton topic_id resolves, and broken references are caught."""
    sync_wiki = _load_sync_wiki_module()
    real_repo = Path(__file__).resolve().parents[2]
    assert sync_wiki.validate_help_topic_references(real_repo) == []

    # Verify a dead HelpLinkButton reference in a synthetic repo is detected
    bad_repo = tmp_path / "bad_repo"
    (bad_repo / "src" / "moduslot" / "ui").mkdir(parents=True)
    (bad_repo / "src" / "moduslot" / "docs" / "help").mkdir(parents=True)
    (bad_repo / "src" / "moduslot" / "docs" / "help" / "01_getting_started.md").write_text(
        "# Getting Started\n",
        encoding="utf-8",
    )
    (bad_repo / "src" / "moduslot" / "ui" / "broken.py").write_text(
        "from moduslot.ui.widgets.help_link import HelpLinkButton\n"
        'btn = HelpLinkButton("nonexistent.dead_topic", "Broken")\n',
        encoding="utf-8",
    )
    errors = sync_wiki.validate_help_topic_references(bad_repo)
    assert len(errors) == 1
    assert "nonexistent.dead_topic" in errors[0]


def test_preferences_track_dock_and_hardware_controls_have_i18n_tooltips(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Key controls across Preferences, TrackPropertiesDock, and hardware modules have tooltips."""
    assert isolated_runtime_root.name == ".moduslot"

    event_bus = EventBus()
    db_manager = DatabaseManager()
    mqtt_service = MqttService(event_bus=event_bus)
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    theme_manager = ThemeManager()
    i18n = I18nManager()
    module_manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[],
    )

    # 1. PreferencesDialog tabs
    prefs = PreferencesDialog(
        config_manager=config_manager,
        theme_manager=theme_manager,
        i18n=i18n,
        event_bus=event_bus,
        module_manager=module_manager,
    )
    qtbot.addWidget(prefs)
    for widget in (
        prefs.general_tab.units_combo,
        prefs.general_tab.language_combo,
        prefs.general_tab.hardware_acceleration_checkbox,
        prefs.general_tab.style_combo,
        prefs.general_tab.color_mode_combo,
        prefs.general_tab.toolbar_style_combo,
        prefs.general_tab.help_button,
        prefs.mqtt_tab.auto_start_cb,
        prefs.mqtt_tab.port_spinbox,
        prefs.mqtt_tab.host_combo,
        prefs.mqtt_tab.custom_ip_edit,
        prefs.mqtt_tab.help_button,
        prefs.modules_tab.module_list,
        prefs.modules_tab.check_updates_btn,
        prefs.modules_tab.help_button,
    ):
        _assert_translated_tooltip(widget)

    # 2. TrackPropertiesDock (global & piece Properties + Sensors)
    parts_engine = PartsManagerEngine()
    track_engine = TrackDesignerEngine(parts_engine=parts_engine)
    dock = TrackPropertiesDock(
        engine=track_engine,
        event_bus=event_bus,
        mqtt_service=mqtt_service,
        theme_manager=theme_manager,
    )
    qtbot.addWidget(dock)
    for widget in (
        dock.track_mode_combo,
        dock.track_overview_help_btn,
        dock.btn_add_global_sensor,
        dock.global_sensors_help_btn,
        dock.global_io_label_edit,
        dock.global_io_role_combo,
        dock.global_io_endpoint_combo,
        dock.btn_global_io_test_output,
        dock.btn_global_io_delete,
        dock.piece_properties_help_btn,
        dock.rotation_spinbox,
        dock.btn_layer_top,
        dock.btn_flip,
        dock.btn_delete,
        dock.btn_add_piece_sensor,
        dock.piece_sensors_help_btn,
        dock.io_label_edit,
        dock.io_role_combo,
        dock.io_lane_combo,
        dock.io_offset_spin,
        dock.io_endpoint_combo,
        dock.btn_io_test_output,
        dock.btn_io_delete,
    ):
        _assert_translated_tooltip(widget)

    # 3. Hardware & Utility Modules
    esp32_prefs = Esp32RelayPreferencesWidget(engine=None)
    qtbot.addWidget(esp32_prefs)
    for widget in (
        esp32_prefs.btn_add_device,
        esp32_prefs.btn_add_virtual,
        esp32_prefs.name_edit,
        esp32_prefs.enabled_checkbox,
        esp32_prefs.btn_remove,
        esp32_prefs.help_button,
    ):
        _assert_translated_tooltip(widget)

    arc_engine = ArcProEngine(
        db_manager=db_manager,
        config_manager=config_manager,
        mqtt_service=mqtt_service,
    )
    arc_prefs = ArcProPreferencesWidget(engine=arc_engine, event_bus=event_bus)
    qtbot.addWidget(arc_prefs)
    for widget in (
        arc_prefs.service_active_checkbox,
        arc_prefs.autostart_checkbox,
        arc_prefs.add_powerbase_btn,
        arc_prefs.add_virtual_btn,
        arc_prefs.help_button,
    ):
        _assert_translated_tooltip(widget)

    carrera_prefs = CarreraPreferencesWidget(engine=None)
    qtbot.addWidget(carrera_prefs)
    for widget in (
        carrera_prefs.service_active_checkbox,
        carrera_prefs.autostart_checkbox,
        carrera_prefs.btn_add_virtual_cu,
        carrera_prefs.device_list,
        carrera_prefs.help_button,
    ):
        _assert_translated_tooltip(widget)

    sim_engine = IoSimulatorEngine(mqtt_service=mqtt_service)
    sim_win = IoSimulatorWindow(engine=sim_engine)
    qtbot.addWidget(sim_win)
    for widget in (
        sim_win.device_tabs,
        sim_win.traffic_log,
        sim_win.help_button,
    ):
        _assert_translated_tooltip(widget)
