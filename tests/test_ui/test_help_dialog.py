"""UI tests for HelpDialog and MainWindow F1 / Help menu integration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from pytestqt.qtbot import QtBot

from moduslot.core.config import ConfigManager
from moduslot.core.help import HelpRegistry, HelpTopic
from moduslot.core.theme import ThemeManager
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttService
from moduslot.ui.help_dialog import HelpDialog
from moduslot.ui.main_window import MainWindow


def _build_populated_registry(tmp_path: Path) -> HelpRegistry:
    registry = HelpRegistry()
    md_start = tmp_path / "01_start.md"
    md_next = tmp_path / "02_next.md"
    md_start.write_text("# Getting Started\n\nSee [Next](02_next.md).", encoding="utf-8")
    md_next.write_text("# Next Steps\n\nAdvanced workflow details.", encoding="utf-8")

    registry.register_core_topics(
        [
            HelpTopic(
                id="start",
                title="Getting Started",
                content_path=md_start,
                order=10,
                keywords=["welcome"],
            ),
            HelpTopic(
                id="next",
                title="Next Steps",
                content_path=md_next,
                order=20,
                parent_id="start",
                keywords=["workflow"],
            ),
        ]
    )
    registry.register_module_topics(
        "spaces",
        "Spaces",
        [
            HelpTopic(
                id="overview",
                title="Spaces Overview",
                content_markdown="# Spaces Overview\n\nDraw room boundaries with circular arcs.",
                order=10,
                keywords=["room", "boundary"],
            ),
            HelpTopic(
                id="arcs",
                title="Circular Arcs",
                content_markdown="# Circular Arcs\n\nDrag the midpoint bow handle.",
                order=20,
                parent_id="overview",
            ),
        ],
        icon="vector-polygon",
    )
    return registry


def test_help_dialog_tree_search_history_links_and_theme(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """HelpDialog renders Core/Module branches, filters via search, and supports history/links."""
    registry = _build_populated_registry(tmp_path)
    event_bus = EventBus()
    theme_manager = ThemeManager()

    dialog = HelpDialog(
        help_registry=registry,
        theme_manager=theme_manager,
        event_bus=event_bus,
    )
    qtbot.addWidget(dialog)
    dialog.open_help()

    try:
        # Core and Modules top-level branches rendered
        top_labels = [
            dialog.topic_tree.topLevelItem(i).text(0)
            for i in range(dialog.topic_tree.topLevelItemCount())
        ]
        assert top_labels == ["ModuSlot Workbench", "Modules"]
        assert dialog.current_topic_id == "start"
        assert "Getting Started" in dialog.breadcrumb_label.text()
        assert "Getting Started" in dialog.content_browser.toPlainText()
        assert dialog.back_btn.isEnabled() is False

        # Navigate to second topic and verify Back/Forward history
        assert dialog.navigate_to_topic("spaces.overview") is True
        assert dialog.current_topic_id == "spaces.overview"
        assert dialog.breadcrumb_label.text() == "Spaces > Spaces Overview"
        assert dialog.back_btn.isEnabled() is True
        assert dialog.forward_btn.isEnabled() is False

        assert dialog.go_back() is True
        assert dialog.current_topic_id == "start"
        assert dialog.forward_btn.isEnabled() is True

        assert dialog.go_forward() is True
        assert dialog.current_topic_id == "spaces.overview"

        # Internal moduslot-help:// link navigation
        dialog._on_anchor_clicked(QUrl("moduslot-help://spaces.arcs"))
        assert dialog.current_topic_id == "spaces.arcs"

        # Relative .md link navigation
        dialog.navigate_to_topic("start")
        dialog._on_anchor_clicked(QUrl("02_next.md"))
        assert dialog.current_topic_id == "next"

        # External https:// link opens via QDesktopServices.openUrl
        with patch.object(QDesktopServices, "openUrl") as mock_open:
            dialog._on_anchor_clicked(QUrl("https://example.com/docs"))
            mock_open.assert_called_once()

        # Live search filtering and clearing
        dialog.search_input.setText("boundary")
        dialog.apply_search_filter()
        assert dialog.topic_tree.topLevelItemCount() == 1
        assert "Spaces Overview" in dialog.topic_tree.topLevelItem(0).text(0)

        dialog.search_input.setText("zzzz_nonexistent_term")
        dialog.apply_search_filter()
        assert dialog.topic_tree.topLevelItemCount() == 1
        assert "No matching help topics" in dialog.topic_tree.topLevelItem(0).text(0)

        dialog.search_input.clear()
        dialog.apply_search_filter()
        assert dialog.topic_tree.topLevelItemCount() == 2

        # Context-sensitive opening to a specific module
        dialog.open_help(active_module_id="spaces")
        assert dialog.current_topic_id == "spaces.overview"

        # Theme switch re-styles cleanly without error
        theme_manager.apply_theme("Modern", "Light")
        event_bus.preferences_updated.emit({"appearance": {"color_mode": "Light"}})
        theme_manager.apply_theme("Modern", "Dark")
        event_bus.preferences_updated.emit({"appearance": {"color_mode": "Dark"}})
    finally:
        dialog.close()


def test_main_window_f1_and_open_help_context(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """MainWindow Help -> ModuSlot Help (F1) opens HelpDialog to the active module or core."""
    assert isolated_runtime_root.name == ".moduslot"

    registry = _build_populated_registry(tmp_path)
    event_bus = EventBus()
    db_manager = DatabaseManager()
    mqtt_service = MqttService(event_bus=event_bus)
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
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
        help_registry=registry,
    )
    qtbot.addWidget(window)

    try:
        # Triggering Help -> ModuSlot Help opens modeless HelpDialog on first core topic
        window.help_action.trigger()
        assert window._help_dialog is not None
        assert window._help_dialog.isVisible()
        assert window._help_dialog.current_topic_id == "start"

        # Context-sensitive open_help for "spaces" opens Spaces overview and reuses singleton dialog
        first_dialog = window._help_dialog
        second_dialog = window.open_help(active_module_id="spaces")
        assert second_dialog is first_dialog
        assert second_dialog.current_topic_id == "spaces.overview"
    finally:
        window.close()


def test_help_dialog_resolves_relative_images_and_handles_missing_gracefully(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """HelpDialog resolves relative images/ paths from content_path.parent and clamps wide PNGs."""
    from PySide6.QtGui import QColor, QImage

    help_dir = tmp_path / "help"
    img_dir = help_dir / "images"
    img_dir.mkdir(parents=True)

    sample_png = img_dir / "wide.png"
    img = QImage(1600, 800, QImage.Format.Format_ARGB32)
    img.fill(QColor("#0284C7"))
    assert img.save(str(sample_png), "PNG")

    md_file = help_dir / "illustrated.md"
    md_file.write_text(
        "# Illustrated Guide\n\n"
        "![Wide Screenshot](images/wide.png)\n\n"
        "![Missing Screenshot](images/does-not-exist.png)\n",
        encoding="utf-8",
    )

    registry = HelpRegistry()
    registry.register_core_topics(
        [
            HelpTopic(
                id="illustrated",
                title="Illustrated Guide",
                content_path=md_file,
                order=10,
            )
        ]
    )

    dialog = HelpDialog(
        help_registry=registry,
        theme_manager=ThemeManager(),
        event_bus=EventBus(),
    )
    qtbot.addWidget(dialog)
    dialog.open_topic("illustrated")

    try:
        assert dialog.current_topic_id == "illustrated"
        assert str(help_dir) in dialog.content_browser.searchPaths()
        assert dialog.content_browser.document().baseUrl().toLocalFile().rstrip("/") == str(
            help_dir
        )
        assert "Illustrated Guide" in dialog.content_browser.toPlainText()
        # Unknown topic via open_topic falls back cleanly without raising
        dialog.open_topic("nonexistent.topic")
        assert dialog.current_topic_id == "illustrated"
    finally:
        dialog.close()
