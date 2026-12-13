"""Unit and pytest-qt UI tests for the Preferences subsystem."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QWidget
from pytestqt.qtbot import QtBot

from moduslot.core.config import ConfigManager
from moduslot.core.i18n import I18nManager
from moduslot.core.theme import ThemeManager
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui import preferences as preferences_pkg
from moduslot.ui.main_window import MainWindow
from moduslot.ui.preferences import (
    GeneralTab,
    ModulesTab,
    MqttTab,
    PreferencesDialog,
)
from moduslot.ui.widgets.nav_sidebar import NavSidebar


class _SaveablePrefWidget(QLabel):
    """Test preference widget exposing a ``save_settings()`` hook."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.save_calls = 0

    def save_settings(self) -> None:
        self.save_calls += 1


class _StubModule(BaseModule):
    """Minimal concrete BaseModule for preferences dialog testing."""

    def __init__(self, metadata: ModuleMetadata, *, with_prefs: bool = False) -> None:
        super().__init__(metadata)
        self._with_prefs = with_prefs
        self.pref_widget: _SaveablePrefWidget | None = None

    def create_engine(self) -> BaseEngine:
        return BaseEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return BaseView(engine=engine)

    def get_preference_widget(self) -> QWidget | None:
        if not self._with_prefs:
            return None
        if self.pref_widget is None:
            self.pref_widget = _SaveablePrefWidget(f"Settings for {self.metadata.name}")
        return self.pref_widget


def test_general_tab_languages_themes_and_roundtrip(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """GeneralTab discovers languages, custom styles/palettes, applies live, and persists."""
    langs_dir = isolated_runtime_root / "languages"
    (langs_dir / "de").mkdir(parents=True, exist_ok=True)
    (langs_dir / "fr.json").write_text("{}", encoding="utf-8")

    themes_dir = isolated_runtime_root / "themes"
    themes_dir.mkdir(parents=True, exist_ok=True)
    (themes_dir / "MidnightBlue.qss").write_text(
        "QWidget { background: {{bg_canvas}}; }",
        encoding="utf-8",
    )
    (themes_dir / "nord.palette.json").write_text(
        '{"name": "Nord", "tokens": {"bg-canvas": "#2E3440"}}',
        encoding="utf-8",
    )

    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    applied_events: list[tuple[str, str]] = []
    theme_mgr.theme_changed.connect(lambda style, mode: applied_events.append((style, mode)))

    tab = GeneralTab(theme_manager=theme_mgr, config_manager=cfg_mgr)
    qtbot.addWidget(tab)

    lang_items = [tab.language_combo.itemData(i) for i in range(tab.language_combo.count())]
    assert lang_items == ["en", "de", "fr"]

    style_items = [tab.style_combo.itemText(i) for i in range(tab.style_combo.count())]
    assert "Modern" in style_items
    assert "MidnightBlue" in style_items

    mode_items = [tab.color_mode_combo.itemText(i) for i in range(tab.color_mode_combo.count())]
    assert mode_items == [
        "System",
        "Dark",
        "Light",
        "High Contrast",
        "Nordic Frost",
        "Cyberpunk Neon",
        "Nord",
    ]

    tab.load_from_config(
        {"units": "imperial", "language": "es"},
        {"style": "Modern", "color_mode": "Light"},
    )
    # Programmatic load does not trigger spurious apply_theme calls
    assert applied_events == []
    assert tab.export_config() == {
        "units": "imperial",
        "language": "es",
        "hardware_acceleration": True,
    }
    tab.hardware_acceleration_checkbox.setChecked(False)
    assert tab.export_config()["hardware_acceleration"] is False
    assert tab.export_appearance_config() == {"style": "Modern", "color_mode": "Light"}

    # Changing Color Scheme combo triggers live theme apply and persists to ConfigManager
    tab.color_mode_combo.setCurrentText("Nord")
    assert applied_events[-1] == ("Modern", "Nord")
    assert cfg_mgr.get("appearance", "style") == "Modern"
    assert cfg_mgr.get("appearance", "color_mode") == "Nord"

    # Changing Theme / Style combo triggers live theme apply and persists to ConfigManager
    tab.style_combo.setCurrentText("MidnightBlue")
    assert applied_events[-1] == ("MidnightBlue", "Nord")
    assert cfg_mgr.get("appearance", "style") == "MidnightBlue"
    assert cfg_mgr.get("appearance", "color_mode") == "Nord"

    # Refreshing preserves current selections when still available
    tab.language_combo.setCurrentIndex(tab.language_combo.findData("de"))
    tab.refresh_languages()
    assert tab.language_combo.currentData() == "de"

    tab.refresh_themes()
    assert tab.style_combo.currentText() == "MidnightBlue"
    assert tab.color_mode_combo.currentText() == "Nord"


def test_mqtt_tab_host_presets_custom_ip_validation_and_port_limits(qtbot: QtBot) -> None:
    """MqttTab removes runtime enable toggle, keeps auto_start always interactive, and validates."""
    tab = MqttTab()
    qtbot.addWidget(tab)

    # Non-checkable QGroupBox without "Enable Embedded MQTT Broker" toggle
    assert tab.broker_group.isCheckable() is False
    assert "Enable Embedded MQTT Broker" not in tab.broker_group.title()
    group_layout = tab.broker_group.layout()
    assert group_layout is not None
    margins = group_layout.contentsMargins()
    assert margins.left() >= 16
    assert margins.top() >= 24
    assert margins.right() >= 16
    assert margins.bottom() >= 16
    assert group_layout.spacing() >= 12

    assert tab.port_spinbox.minimum() == 1024
    assert tab.port_spinbox.maximum() == 65535
    assert tab.port_spinbox.value() == 1883
    assert tab.auto_start_cb.objectName() == "auto_start_checkbox"
    assert tab.broker_group.title() == "Message service (MQTT)"
    assert tab.auto_start_cb.text() == "Start Message service automatically on application startup"
    assert "application boot" in tab.auto_start_cb.toolTip()
    assert tab.auto_start_cb.isChecked() is True
    assert tab.auto_start_cb.isEnabled() is True
    assert tab.custom_ip_edit.isEnabled() is False
    assert tab.is_valid() is True

    # Switching combo text to Custom enables custom_ip_edit; switching back disables and clears it
    tab.host_combo.setCurrentText("Custom")
    assert tab.custom_ip_edit.isEnabled() is True
    tab.custom_ip_edit.setText("192.168.1.50")

    tab.host_combo.setCurrentText("All (0.0.0.0)")
    assert tab.custom_ip_edit.isEnabled() is False
    assert tab.custom_ip_edit.text() == ""

    tab.host_combo.setCurrentText("Localhost (127.0.0.1)")
    assert tab.custom_ip_edit.isEnabled() is False

    # auto_start_cb remains always enabled and interactive regardless of config values
    tab.load_from_config({"auto_start": False, "host": "0.0.0.0", "port": 99999})
    assert tab.auto_start_cb.isEnabled() is True
    assert tab.auto_start_cb.isChecked() is False
    assert tab.port_spinbox.value() == 65535
    assert tab.custom_ip_edit.isEnabled() is False
    assert tab.export_config() == {
        "auto_start": False,
        "host": "0.0.0.0",
        "port": 65535,
        "bind_interface": "All (0.0.0.0)",
        "custom_ip": "",
    }

    # Toggle auto_start_cb back on interactively
    tab.auto_start_cb.setChecked(True)
    assert tab.auto_start_cb.isChecked() is True
    assert tab.export_config()["auto_start"] is True

    # Select Custom Static IP via config with auto_start disabled
    tab.load_from_config(
        {
            "auto_start": False,
            "host": "192.168.10.25",
            "port": 1884,
            "bind_interface": "Custom",
            "custom_ip": "192.168.10.25",
        }
    )
    assert tab.auto_start_cb.isEnabled() is True
    assert tab.auto_start_cb.isChecked() is False
    assert tab.custom_ip_edit.isEnabled() is True
    assert tab.custom_ip_edit.text() == "192.168.10.25"
    assert tab.is_valid() is True
    assert tab.export_config() == {
        "auto_start": False,
        "host": "192.168.10.25",
        "port": 1884,
        "bind_interface": "Custom",
        "custom_ip": "192.168.10.25",
    }

    # Invalid custom IP fails validation and shows feedback
    tab.custom_ip_edit.setText("999.1.2.3")
    assert tab.is_valid() is False
    assert not tab.validation_label.isHidden()

    # Switching back to Localhost clears invalid state
    tab.host_combo.setCurrentIndex(tab.host_combo.findData("127.0.0.1"))
    assert tab.custom_ip_edit.isEnabled() is False
    assert tab.is_valid() is True
    assert tab.validation_label.isHidden()


def test_theme_qss_contains_groupbox_title_spacing(isolated_runtime_root: Path) -> None:
    """Theme QSS defines QGroupBox spacing and non-overlapping QMenu/QCheckBox indicators."""
    del isolated_runtime_root
    qss = ThemeManager().load_theme_qss("Modern Dark")
    assert "QGroupBox {" in qss
    assert "margin-top: 18px;" in qss
    assert "padding-top: 12px;" in qss
    assert "QGroupBox::title {" in qss
    assert "subcontrol-origin: margin;" in qss
    assert "subcontrol-position: top left;" in qss
    assert "QMenu::indicator {" in qss
    assert "QMenu::indicator:checked {" in qss
    assert "QCheckBox::indicator," in qss
    assert "QListWidget::indicator:checked {" in qss
    assert "checkmark.svg" in qss


def test_modules_tab_auto_populates_bundled_modules_and_persists_toggle(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """ModulesTab auto-populates bundled modules, updates metadata on select, and saves toggles."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    i18n = I18nManager()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    dialog = PreferencesDialog(
        config_manager=cfg_mgr,
        theme_manager=theme_mgr,
        i18n=i18n,
        event_bus=bus,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(dialog)

    tab = dialog.modules_tab
    ordered_ids = tab.get_ordered_module_ids()
    assert "dashboard" not in ordered_ids
    assert set(ordered_ids) == {
        "carrera_digital",
        "esp32_relay",
        "inventory",
        "iosimulator",
        "parts_manager",
        "scalextric_arc_pro",
        "sketcher",
        "spaces",
        "track_designer",
    }
    assert tab.module_list.currentRow() == 0

    # Selecting each module updates all 6 metadata summary labels
    discovered = mod_mgr.get_discovered_modules()
    for row in range(tab.module_list.count()):
        tab.module_list.setCurrentRow(row)
        item = tab.module_list.item(row)
        mod_id = item.data(Qt.ItemDataRole.UserRole)
        expected = discovered[mod_id]
        assert tab.id_value.text() == expected.id
        assert tab.name_value.text() == expected.name
        assert tab.version_value.text() == expected.version
        assert tab.author_value.text() == (expected.author or "Unknown")
        assert tab.description_value.text() == (expected.description or "No description provided.")
        expected_deps = (
            ", ".join(f"{k} ({v})" for k, v in expected.dependencies.items())
            if expected.dependencies
            else "None"
        )
        assert tab.dependencies_value.text() == expected_deps

    # Toggling a module checkbox updates enabled/disabled state in saved configuration
    target_row = ordered_ids.index("parts_manager")
    tab.module_list.item(target_row).setCheckState(Qt.CheckState.Unchecked)
    assert "parts_manager" in tab.get_disabled_ids()
    assert "parts_manager" not in tab.get_enabled_order()

    assert dialog.apply_changes() is True
    saved_modules = cfg_mgr.load_config()["modules"]
    assert "parts_manager" in saved_modules["disabled"]
    assert "parts_manager" not in saved_modules["enabled_order"]


def test_modules_tab_reordering_checkboxes_and_summary_card(qtbot: QtBot) -> None:
    """ModulesTab supports reordering, checkbox toggling, and metadata inspection."""
    tab = ModulesTab()
    qtbot.addWidget(tab)

    meta_a = ModuleMetadata(
        id="alpha",
        name="Alpha Module",
        version="1.2.0",
        author="ModuSlot",
        description="First module",
        dependencies={"core_lib": "^1.0.0"},
        soft_dependencies={"spaces": "^1.0.0"},
    )
    meta_b = ModuleMetadata(
        id="beta",
        name="Beta Module",
        version="2.0.1",
        description="",
    )

    tab.populate_modules([meta_a, meta_b], enabled_order=["beta", "alpha"], disabled=["alpha"])
    assert tab.get_ordered_module_ids() == ["beta", "alpha"]
    assert tab.get_enabled_order() == ["beta"]
    assert tab.get_disabled_ids() == ["alpha"]

    # Summary card shows initially selected row (beta)
    assert tab.id_value.text() == "beta"
    assert tab.author_value.text() == "Unknown"
    assert tab.dependencies_value.text() == "None"

    # Selecting second row updates summary card to alpha
    tab.module_list.setCurrentRow(1)
    assert tab.id_value.text() == "alpha"
    assert tab.name_value.text() == "Alpha Module"
    assert tab.version_value.text() == "1.2.0"
    assert tab.author_value.text() == "ModuSlot"
    assert tab.description_value.text() == "First module"
    assert tab.dependencies_value.text() == "core_lib (^1.0.0)"
    assert tab.soft_dependencies_value.text() == "spaces (^1.0.0)"
    assert tab.error_value.isVisible() is False

    # Enabling alpha emits module_order_changed
    with qtbot.waitSignal(tab.module_order_changed, timeout=1000) as blocker:
        tab.module_list.item(1).setCheckState(Qt.CheckState.Checked)
    assert blocker.args == [["beta", "alpha"]]

    # Reordering row 1 -> row 0 emits updated order
    with qtbot.waitSignal(tab.module_order_changed, timeout=1000) as blocker:
        assert tab.move_module(1, 0) is True
    assert blocker.args == [["alpha", "beta"]]
    assert tab.export_config() == {"enabled_order": ["alpha", "beta"], "disabled": []}

    # Invalid move indices return False
    assert tab.move_module(0, 0) is False
    assert tab.move_module(-1, 5) is False

    # Empty list clears summary card
    tab.populate_modules([])
    assert tab.id_value.text() == "-"


def test_preferences_vertical_sidebar_base_items_separator_and_removal(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """PreferencesDialog renders base nav items, non-selectable separator, without dynamic_tab."""
    del isolated_runtime_root

    # dynamic_tab.py and ModulePreferencesTab must be completely removed
    dynamic_tab_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "moduslot"
        / "ui"
        / "preferences"
        / "dynamic_tab.py"
    )
    assert not dynamic_tab_path.exists()
    assert not hasattr(preferences_pkg, "ModulePreferencesTab")

    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    qss = theme_mgr.compile_qss("Modern", "Dark")
    assert "QListWidget#pref_nav_list {" in qss
    assert "QListWidget#pref_nav_list::item {" in qss
    assert "QListWidget#pref_nav_list::item:selected {" in qss
    assert "QFrame#pref_nav_separator {" in qss

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={}),
        patch.object(mod_mgr, "get_all_modules", return_value={}),
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
        )
        qtbot.addWidget(dialog)

        assert dialog.nav_list.count() == 4
        assert dialog.nav_list.item(0).text() == "General"
        assert dialog.nav_list.item(1).text() == "Message service (MQTT)"
        assert dialog.nav_list.item(2).text() == "Installed Modules"

        # Separator at row 3 is non-selectable and does not alter the active stacked page
        assert dialog.separator_row == 3
        sep_item = dialog.nav_list.item(dialog.separator_row)
        assert sep_item.flags() == Qt.ItemFlag.NoItemFlags
        assert not (sep_item.flags() & Qt.ItemFlag.ItemIsSelectable)
        assert dialog.nav_list.itemWidget(sep_item) is not None

        assert dialog.stacked_widget.currentWidget() is dialog.general_tab
        dialog.nav_list.setCurrentRow(1)
        assert dialog.stacked_widget.currentWidget() is dialog.mqtt_tab
        dialog._on_nav_changed(dialog.separator_row)
        assert dialog.stacked_widget.currentWidget() is dialog.mqtt_tab
        dialog.nav_list.setCurrentRow(2)
        assert dialog.stacked_widget.currentWidget() is dialog.modules_tab
        assert dialog.select_page(QWidget()) is False


def test_preferences_dynamic_module_sidebar_entries_and_save_settings(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Modules with preference widgets appear below the separator and invoke save_settings()."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    mod_a = _StubModule(ModuleMetadata(id="alpha", name="Alpha", version="1.0.0"), with_prefs=True)
    mod_b = _StubModule(ModuleMetadata(id="beta", name="Beta", version="1.0.0"), with_prefs=False)
    mod_c = _StubModule(ModuleMetadata(id="gamma", name="Gamma", version="1.0.0"), with_prefs=True)
    modules_map = {"alpha": mod_a, "beta": mod_b, "gamma": mod_c}

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={}),
        patch.object(mod_mgr, "get_all_modules", return_value=modules_map),
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
        )
        qtbot.addWidget(dialog)

        # Only alpha and gamma provide preference widgets; beta is omitted
        assert dialog.active_module_ids == ["alpha", "gamma"]
        assert dialog.nav_list.count() == 6
        assert dialog.nav_list.item(4).text() == "Alpha"
        assert dialog.nav_list.item(5).text() == "Gamma"

        # Selecting dynamic module entries switches stacked_widget to their widgets
        dialog.nav_list.setCurrentRow(4)
        assert dialog.stacked_widget.currentWidget() is mod_a.pref_widget
        dialog.nav_list.setCurrentRow(5)
        assert dialog.stacked_widget.currentWidget() is mod_c.pref_widget

        # Reordering modules keeps selection on Gamma in its new row
        assert dialog.modules_tab.move_module(2, 0) is True
        assert dialog.active_module_ids == ["gamma", "alpha"]
        assert dialog.nav_list.item(4).text() == "Gamma"
        assert dialog.nav_list.item(5).text() == "Alpha"
        assert dialog.stacked_widget.currentWidget() is mod_c.pref_widget

        # Disabling the currently selected module falls back to General (row 0)
        dialog.modules_tab.module_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert dialog.active_module_ids == ["alpha"]
        assert dialog.nav_list.currentRow() == 0
        assert dialog.stacked_widget.currentWidget() is dialog.general_tab

        # Apply invokes save_settings() on active module preference widgets
        assert dialog.apply_changes() is True
        assert mod_a.pref_widget is not None
        assert mod_a.pref_widget.save_calls == 1
        assert mod_c.pref_widget is not None
        assert mod_c.pref_widget.save_calls == 0


def test_preferences_dialog_apply_ok_cancel_and_live_propagation(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """PreferencesDialog persists config and propagates theme, i18n, units, and sidebar order."""
    (isolated_runtime_root / "languages" / "fr").mkdir(parents=True, exist_ok=True)

    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    mod_a = _StubModule(ModuleMetadata(id="alpha", name="Alpha", version="1.0.0"), with_prefs=True)
    mod_b = _StubModule(ModuleMetadata(id="beta", name="Beta", version="1.0.0"), with_prefs=True)

    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)
    sidebar.add_module_button("alpha", "", "Alpha")
    sidebar.add_module_button("beta", "", "Beta")

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={}),
        patch.object(mod_mgr, "get_all_modules", return_value={"alpha": mod_a, "beta": mod_b}),
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
            nav_sidebar=sidebar,
        )
        qtbot.addWidget(dialog)

        assert dialog.nav_list.count() == 6
        assert dialog.active_module_ids == ["alpha", "beta"]

        units_events: list[str] = []
        lang_events: list[str] = []
        order_events: list[list[str]] = []
        badge_events: list[tuple[str, str]] = []
        toast_events: list[tuple[str, str, str]] = []
        theme_events: list[tuple[str, str]] = []

        bus.units_changed.connect(units_events.append)
        bus.language_changed.connect(lang_events.append)
        bus.module_order_changed.connect(order_events.append)
        bus.status_badge_updated.connect(lambda k, v: badge_events.append((k, v)))
        bus.toast_requested.connect(lambda t, m, lvl: toast_events.append((t, m, lvl)))
        theme_mgr.theme_changed.connect(lambda style, mode: theme_events.append((style, mode)))

        # Invalid custom IP blocks Apply and switches to MQTT tab
        dialog.mqtt_tab.host_combo.setCurrentIndex(dialog.mqtt_tab.host_combo.findData("custom"))
        dialog.mqtt_tab.custom_ip_edit.setText("bad.ip")
        assert dialog.apply_changes() is False
        assert dialog.stacked_widget.currentWidget() is dialog.mqtt_tab
        assert toast_events[-1][2] == "warning"

        # Fix custom IP and change general + appearance + module order settings
        dialog.mqtt_tab.auto_start_checkbox.setChecked(False)
        dialog.mqtt_tab.custom_ip_edit.setText("10.0.0.5")
        dialog.mqtt_tab.port_spinbox.setValue(1885)
        dialog.general_tab.units_combo.setCurrentIndex(
            dialog.general_tab.units_combo.findData("imperial")
        )
        dialog.general_tab.language_combo.setCurrentIndex(
            dialog.general_tab.language_combo.findData("fr")
        )
        dialog.general_tab.color_mode_combo.setCurrentIndex(
            dialog.general_tab.color_mode_combo.findText("Light")
        )
        assert dialog.modules_tab.move_module(1, 0) is True
        assert dialog.active_module_ids == ["beta", "alpha"]

        # Click Apply -> persists and propagates without closing
        qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)

        assert theme_mgr.current_style == "Modern"
        assert theme_mgr.current_color_mode == "Light"
        assert ("Modern", "Light") in theme_events
        assert i18n.current_language == "fr"
        assert lang_events == ["fr"]
        assert units_events == ["imperial"]
        assert order_events == [["beta", "alpha"]]
        assert sidebar.module_ids == ["beta", "alpha"]
        assert ("preferences", "Saved") in badge_events
        assert toast_events[-1][2] == "success"

        saved_on_disk = cfg_mgr.load_config()
        assert saved_on_disk["general"] == {
            "units": "imperial",
            "language": "fr",
            "hardware_acceleration": True,
        }
        assert saved_on_disk["appearance"] == {
            "style": "Modern",
            "color_mode": "Light",
        }
        assert saved_on_disk["mqtt"] == {
            "enabled": True,
            "auto_start": False,
            "host": "10.0.0.5",
            "port": 1885,
            "bind_interface": "Custom",
            "custom_ip": "10.0.0.5",
        }
        assert saved_on_disk["modules"] == {
            "enabled_order": ["beta", "alpha"],
            "disabled": [],
        }

        # Save failure emits error toast
        with patch.object(cfg_mgr, "save_config", return_value=False):
            assert dialog.apply_changes() is False
            assert toast_events[-1][2] == "error"

        # OK button accepts dialog
        qtbot.mouseClick(dialog.ok_button, Qt.MouseButton.LeftButton)
        assert dialog.result() == QDialog.DialogCode.Accepted

        # Cancel button rejects without saving changes and reverts live theme preview
        dialog.general_tab.units_combo.setCurrentIndex(
            dialog.general_tab.units_combo.findData("metric")
        )
        dialog.general_tab.color_mode_combo.setCurrentText("High Contrast")
        assert theme_mgr.current_color_mode == "High Contrast"
        qtbot.mouseClick(dialog.cancel_button, Qt.MouseButton.LeftButton)
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert cfg_mgr.load_config()["general"]["units"] == "imperial"
        assert theme_mgr.current_color_mode == "Light"
        assert cfg_mgr.load_config()["appearance"]["color_mode"] == "Light"


def test_main_window_preferences_bindings(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Edit -> Preferences (Ctrl+,) and sidebar gear button launch PreferencesDialog."""
    del isolated_runtime_root
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(window)

    assert window.preferences_action.shortcut().toString() == "Ctrl+,"

    with patch.object(
        PreferencesDialog,
        "exec",
        return_value=QDialog.DialogCode.Accepted,
    ) as m_exec:
        window.preferences_action.trigger()
        assert m_exec.call_count == 1

        qtbot.mouseClick(window.nav_sidebar.preferences_button, Qt.MouseButton.LeftButton)
        assert m_exec.call_count == 2

    window.close()


def test_preferences_dialog_disabling_module_updates_config_and_sidebar(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Disabling a module in PreferencesDialog hides it in NavSidebar and re-enabling restores."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    mod_dash = _StubModule(ModuleMetadata(id="dashboard", name="Dashboard", version="1.0.0"))
    mod_a = _StubModule(ModuleMetadata(id="alpha", name="Alpha", version="1.0.0"))
    mod_b = _StubModule(ModuleMetadata(id="beta", name="Beta", version="1.0.0"))

    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)
    sidebar.add_module_button("dashboard", "", "Dashboard", pinned=True)
    sidebar.add_module_button("alpha", "", "Alpha")
    sidebar.add_module_button("beta", "", "Beta")

    pref_events: list[dict[str, object]] = []
    bus.preferences_updated.connect(pref_events.append)

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={}),
        patch.object(
            mod_mgr,
            "get_all_modules",
            return_value={"dashboard": mod_dash, "alpha": mod_a, "beta": mod_b},
        ),
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
            nav_sidebar=sidebar,
        )
        qtbot.addWidget(dialog)

        # dashboard must not appear in ModulesTab
        assert "dashboard" not in dialog.modules_tab.get_ordered_module_ids()
        assert dialog.modules_tab.get_ordered_module_ids() == ["alpha", "beta"]

        # Disable alpha and apply
        dialog.modules_tab.module_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        assert dialog.apply_changes() is True
        assert sidebar.visible_module_ids == ["dashboard", "beta"]
        assert "alpha" in cfg_mgr.load_config()["modules"]["disabled"]
        assert len(pref_events) == 1

        # Re-enable alpha and apply -> restored in order
        dialog.modules_tab.module_list.item(0).setCheckState(Qt.CheckState.Checked)
        assert dialog.apply_changes() is True
        assert sidebar.visible_module_ids == ["dashboard", "alpha", "beta"]
        assert "alpha" not in cfg_mgr.load_config()["modules"]["disabled"]


def test_preferences_ribbon_style_persistence_live_reactivity_and_cancel_rollback(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Toolbar Button Style updates MainWindow.button_bar live, persists, and reverts on Cancel."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        theme_manager=theme_mgr,
        config_manager=cfg_mgr,
        i18n=i18n,
    )
    qtbot.addWidget(window)
    assert window.button_bar.button_style == "icon_text"

    dialog = PreferencesDialog(
        config_manager=cfg_mgr,
        theme_manager=theme_mgr,
        i18n=i18n,
        event_bus=bus,
        module_manager=mod_mgr,
        nav_sidebar=window.nav_sidebar,
    )
    qtbot.addWidget(dialog)

    toolbar_events: list[str] = []
    bus.toolbar_style_changed.connect(toolbar_events.append)

    combo = dialog.general_tab.toolbar_style_combo
    options = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]
    assert options == [
        ("Icon and Text", "icon_text"),
        ("Icon Only", "icon_only"),
        ("Text Only", "text_only"),
    ]

    # Live preview change to Icon Only immediately updates MainWindow.button_bar
    combo.setCurrentIndex(combo.findData("icon_only"))
    assert window.button_bar.button_style == "icon_only"
    assert cfg_mgr.load_config()["ui"]["ribbon_style"] == "icon_only"
    assert toolbar_events[-1] == "icon_only"

    # Cancel reverts toolbar style back to initial icon_text
    dialog.reject()
    assert window.button_bar.button_style == "icon_text"
    assert cfg_mgr.load_config()["ui"]["ribbon_style"] == "icon_text"
    assert toolbar_events[-1] == "icon_text"

    # Re-open, select Text Only, and Apply -> persisted across restarts
    dialog2 = PreferencesDialog(
        config_manager=cfg_mgr,
        theme_manager=theme_mgr,
        i18n=i18n,
        event_bus=bus,
        module_manager=mod_mgr,
        nav_sidebar=window.nav_sidebar,
    )
    qtbot.addWidget(dialog2)
    combo2 = dialog2.general_tab.toolbar_style_combo
    combo2.setCurrentIndex(combo2.findData("text_only"))
    assert dialog2.apply_changes() is True
    assert window.button_bar.button_style == "text_only"
    assert cfg_mgr.load_config()["ui"]["ribbon_style"] == "text_only"


def test_preferences_dialog_light_theme_contrast_and_showcase_selection(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Light theme applies high-contrast QSS on Preferences tabs and supports showcase themes."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    dialog = PreferencesDialog(
        config_manager=cfg_mgr,
        theme_manager=theme_mgr,
        i18n=i18n,
        event_bus=bus,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(dialog)

    # Apply Light theme and verify high-contrast stylesheet rules for dialog, tabs, inputs, lists
    assert theme_mgr.apply_theme("Modern", "Light") is True
    light_qss = theme_mgr.compile_qss("Modern", "Light")
    assert "QDialog#ModuSlotPreferencesDialog {" in light_qss
    assert "QTabWidget::pane {" in light_qss
    assert "QListWidget#modules_order_list {" in light_qss
    assert "QFrame#module_summary_card {" in light_qss
    assert "QComboBox QAbstractItemView {" in light_qss
    assert "#F9FAFB" in light_qss
    assert "#FFFFFF" in light_qss
    assert "#111827" in light_qss
    assert "#4B5563" in light_qss
    assert "#D1D5DB" in light_qss

    # Verify showcase themes appear in Color Scheme dropdown and apply live
    combo = dialog.general_tab.color_mode_combo
    assert combo.findText("Nordic Frost") >= 0
    assert combo.findText("Cyberpunk Neon") >= 0
    combo.setCurrentText("Nordic Frost")
    assert theme_mgr.current_color_mode == "Nordic Frost"
    combo.setCurrentText("Cyberpunk Neon")
    assert theme_mgr.current_color_mode == "Cyberpunk Neon"


def test_modules_tab_item_geometry(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """ModulesTab list items have explicit vertical size hints and never overlap on initial show."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    assert theme_mgr.apply_theme("Modern", "Dark") is True
    qss = theme_mgr.compile_qss("Modern", "Dark")
    assert "QListWidget#modules_order_list::item {" in qss
    assert "min-height: 28px;" in qss
    assert "QListWidget#modules_order_list::indicator {" in qss

    dialog = PreferencesDialog(
        config_manager=cfg_mgr,
        theme_manager=theme_mgr,
        i18n=i18n,
        event_bus=bus,
        module_manager=mod_mgr,
    )
    qtbot.addWidget(dialog)
    dialog.select_page(dialog.modules_tab)
    dialog.show()
    qtbot.waitExposed(dialog)

    list_widget = dialog.modules_tab.module_list
    assert list_widget.uniformItemSizes() is True
    assert list_widget.spacing() == 2
    assert list_widget.count() == 9
    assert list_widget.item(0).sizeHint().height() >= 28
    assert list_widget.visualItemRect(list_widget.item(0)).height() >= 28

    # Populate multiple modules to verify non-overlapping multi-row item geometry
    dialog.modules_tab.populate_modules(
        [
            ModuleMetadata(id="parts_manager", name="Parts Manager", version="1.0.0"),
            ModuleMetadata(id="alpha_mod", name="Alpha Module", version="1.0.0"),
            ModuleMetadata(id="beta_mod", name="Beta Module", version="1.0.0"),
        ],
        enabled_order=["parts_manager", "alpha_mod", "beta_mod"],
        disabled=[],
    )
    list_widget.doItemsLayout()
    assert list_widget.count() == 3

    for row in range(list_widget.count()):
        item = list_widget.item(row)
        assert item.sizeHint().height() >= 28

    for row in range(list_widget.count() - 1):
        rect_curr = list_widget.visualItemRect(list_widget.item(row))
        rect_next = list_widget.visualItemRect(list_widget.item(row + 1))
        assert rect_curr.height() >= 28
        assert rect_next.top() >= rect_curr.bottom()
        assert not rect_curr.intersects(rect_next)

    # Explicit doItemsLayout() runs cleanly and maintains non-overlapping rects
    list_widget.doItemsLayout()
    rect0 = list_widget.visualItemRect(list_widget.item(0))
    rect1 = list_widget.visualItemRect(list_widget.item(1))
    assert rect1.top() >= rect0.bottom()
    assert not rect0.intersects(rect1)
    dialog.close()


def test_preferences_nav_sidebar_spacing_sizing_and_button_labels(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Nav sidebar has >=4px spacing, >=36px item heights, inset margins, and clean button text."""
    del isolated_runtime_root
    bus = EventBus()
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    db_mgr = DatabaseManager()
    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr, i18n=i18n)

    for mode in ("Dark", "Light"):
        qss = theme_mgr.compile_qss("Modern", mode)
        assert "QListWidget#pref_nav_list {" in qss
        assert "padding: 12px 8px;" in qss
        assert "QListWidget#pref_nav_list::item {" in qss
        assert "height: 38px;" in qss
        assert "margin: 2px 4px;" in qss

    mod_a = _StubModule(ModuleMetadata(id="alpha", name="Alpha", version="1.0.0"), with_prefs=True)

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={}),
        patch.object(mod_mgr, "get_all_modules", return_value={"alpha": mod_a}),
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
        )
        qtbot.addWidget(dialog)

        # Navigation list spacing and container padding margins
        assert dialog.nav_list.spacing() >= 4
        margins = dialog.nav_list.contentsMargins()
        assert margins.left() == 8
        assert margins.top() == 12
        assert margins.right() == 8
        assert margins.bottom() == 12

        # Core and dynamic navigation items have >= 36px height; separator has 24px height
        for row in range(dialog.nav_list.count()):
            item = dialog.nav_list.item(row)
            if row == dialog.separator_row:
                assert item.sizeHint().height() == 24
            else:
                assert item.sizeHint().height() >= 36

        # Button labels render cleanly without raw GTK mnemonic underscores
        assert "Cancel" in dialog.cancel_button.text()
        assert "_Cancel" not in dialog.cancel_button.text()
        assert dialog.ok_button.text() == "OK"
        assert dialog.apply_button.text() == "Apply"


def test_modules_tab_highlights_incompatible_semver_dependency_error(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """ModulesTab highlights SemVer incompatibility errors in both list item and summary card."""
    del isolated_runtime_root
    mod_mgr = ModuleManager(search_dirs=[])
    meta_ok = ModuleMetadata(id="base", name="Base Module", version="2.0.0")
    meta_bad = ModuleMetadata(
        id="broken_mod",
        name="Broken Module",
        version="1.0.0",
        dependencies={"base": "^1.0.0"},
    )
    err_msg = "Dependency 'base' version 2.0.0 does not satisfy '^1.0.0' required by 'broken_mod'."

    with (
        patch.object(
            mod_mgr,
            "get_discovered_modules",
            return_value={"base": meta_ok, "broken_mod": meta_bad},
        ),
        patch.object(mod_mgr, "get_all_modules", return_value={}),
        patch.object(mod_mgr, "get_disabled_modules", return_value={"broken_mod": err_msg}),
    ):
        tab = ModulesTab(module_manager=mod_mgr)
        qtbot.addWidget(tab)
        tab.show()

        assert tab.module_list.count() == 2
        bad_row = tab.get_ordered_module_ids().index("broken_mod")
        bad_item = tab.module_list.item(bad_row)
        assert "[Error]" in bad_item.text()
        assert bad_item.toolTip() == err_msg

        tab.module_list.setCurrentRow(bad_row)
        assert tab.dependencies_value.text() == "base (^1.0.0)"
        assert tab.error_value.isVisible() is True
        assert err_msg in tab.error_value.text()

        ok_row = tab.get_ordered_module_ids().index("base")
        tab.module_list.setCurrentRow(ok_row)
        assert tab.error_value.isVisible() is False


def test_preferences_dialog_reverts_dirty_module_checkbox_on_cancel(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Cancelling save prompt when disabling a dirty module reverts checkbox and keeps it live."""
    del isolated_runtime_root
    cfg_mgr = ConfigManager()
    theme_mgr = ThemeManager()
    i18n = I18nManager()
    bus = EventBus()
    mod_mgr = ModuleManager(search_dirs=[])

    dirty_meta = ModuleMetadata(id="editor", name="Editor Module", version="1.0.0")
    dirty_mod = _StubModule(dirty_meta)
    dirty_mod.state = ModuleState.ENABLED
    prompt_calls = 0

    def _is_dirty() -> bool:
        return True

    def _prompt_cancel() -> bool:
        nonlocal prompt_calls
        prompt_calls += 1
        return False

    dirty_mod.is_dirty = _is_dirty
    dirty_mod.prompt_save_dialog = _prompt_cancel

    cfg = cfg_mgr.load_config()
    cfg["modules"] = {"enabled_order": ["editor"], "disabled": []}
    cfg_mgr.save_config(cfg)

    with (
        patch.object(mod_mgr, "get_discovered_modules", return_value={"editor": dirty_meta}),
        patch.object(mod_mgr, "get_all_modules", return_value={"editor": dirty_mod}),
        patch.object(mod_mgr, "set_module_enabled", return_value=False) as mock_set_enabled,
    ):
        dialog = PreferencesDialog(
            config_manager=cfg_mgr,
            theme_manager=theme_mgr,
            i18n=i18n,
            event_bus=bus,
            module_manager=mod_mgr,
        )
        qtbot.addWidget(dialog)
        dialog.show()

        tab = dialog.modules_tab
        assert tab.module_list.count() == 1
        item = tab.module_list.item(0)
        assert item.checkState() == Qt.CheckState.Checked

        # Uncheck the dirty module and click OK -> apply_changes aborts, checkbox reverts,
        # ConfigManager is untouched, and dialog remains open.
        item.setCheckState(Qt.CheckState.Unchecked)
        assert "editor" in tab.get_disabled_ids()

        dialog._on_ok_clicked()

        mock_set_enabled.assert_called_once_with("editor", False)
        assert item.checkState() == Qt.CheckState.Checked
        assert "editor" in tab.get_enabled_order()
        assert "editor" not in tab.get_disabled_ids()
        saved_modules = cfg_mgr.load_config()["modules"]
        assert "editor" in saved_modules["enabled_order"]
        assert "editor" not in saved_modules["disabled"]
        assert dialog.isVisible() is True


def test_modules_tab_url_link_and_update_check_ui(qtbot: QtBot) -> None:
    """ModulesTab renders clickable url link, toggles update button, and displays check results."""
    from moduslot.core.update_checker import UpdateCheckResult

    tab = ModulesTab()
    qtbot.addWidget(tab)

    meta_with_urls = ModuleMetadata(
        id="ext_mod",
        name="External Mod",
        version="1.0.0",
        url="https://github.com/moduslot/ext_mod",
        update_url="https://example.com/ext_mod/version.json",
    )
    meta_plain = ModuleMetadata(
        id="plain_mod",
        name="Plain Mod",
        version="1.0.0",
    )

    tab.populate_modules([meta_with_urls, meta_plain])

    # First row (ext_mod) has clickable Homepage link and enabled Check for Updates button
    assert tab.url_value.openExternalLinks() is True
    assert tab.url_value.isEnabled() is True
    assert 'href="https://github.com/moduslot/ext_mod"' in tab.url_value.text()
    assert tab.check_updates_btn.isEnabled() is True

    # Trigger update check with mocked worker returning update available
    update_result = UpdateCheckResult(
        module_id="ext_mod",
        current_version="1.0.0",
        latest_version="1.2.0",
        update_available=True,
        release_url="https://github.com/moduslot/ext_mod/releases/v1.2.0",
    )
    fake_worker = MagicMock()
    fake_worker.isRunning.return_value = False
    with patch.object(tab, "_create_update_worker", return_value=fake_worker):
        tab.check_updates_btn.click()
        fake_worker.start.assert_called_once()
        tab._on_update_check_finished(update_result)

    assert "Update available: v1.2.0" in tab.update_status_label.text()
    assert 'href="https://github.com/moduslot/ext_mod/releases/v1.2.0"' in (
        tab.update_status_label.text()
    )

    # Up-to-date result
    tab._on_update_check_finished(
        UpdateCheckResult(
            module_id="ext_mod",
            current_version="1.0.0",
            latest_version="1.0.0",
            update_available=False,
        )
    )
    assert tab.update_status_label.text() == "Up to date (v1.0.0)"

    # Error result
    tab._on_update_check_finished(
        UpdateCheckResult(
            module_id="ext_mod",
            current_version="1.0.0",
            update_available=False,
            error="Connection timed out",
        )
    )
    assert "Connection timed out" in tab.update_status_label.text()

    # Selecting plain_mod shows disabled '-' for url and disabled Check for Updates button
    tab.module_list.setCurrentRow(1)
    assert tab.url_value.text() == "-"
    assert tab.url_value.isEnabled() is False
    assert tab.check_updates_btn.isEnabled() is False
    assert tab.update_status_label.text() == ""
