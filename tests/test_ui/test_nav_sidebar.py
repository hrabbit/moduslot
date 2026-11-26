"""Unit and UI tests for slotforge.ui.widgets.nav_sidebar."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from pytestqt.qtbot import QtBot

from slotforge.ui.widgets.nav_sidebar import (
    ACTIVE_STRIP_COLOR,
    SIDEBAR_WIDTH_PX,
    NavSidebar,
)


def test_nav_sidebar_registration_selection_and_active_style(
    qtbot: QtBot,
    tmp_path,
) -> None:
    """NavSidebar registers buttons, emits module_selected, and applies 3px active strip."""
    from slotforge.core.theme import get_theme_manager

    get_theme_manager().apply_theme("Modern", "Dark")
    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)

    assert sidebar.width() == SIDEBAR_WIDTH_PX
    assert sidebar.active_module_id is None
    assert sidebar.module_ids == []

    # Create a tiny valid icon file to test file-backed icon loading
    icon_file = tmp_path / "dash.png"
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.cyan)
    pixmap.save(str(icon_file))

    btn_dash = sidebar.add_module_button("dashboard", str(icon_file), "Dashboard")
    btn_race = sidebar.add_module_button("race_control", "nonexistent-icon", "Race Control")

    assert sidebar.module_ids == ["dashboard", "race_control"]
    assert btn_dash.toolTip() == "Dashboard"
    assert not btn_dash.icon().isNull()
    assert btn_race.text() == "RA"

    with qtbot.waitSignal(sidebar.module_selected, timeout=1000) as blocker:
        qtbot.mouseClick(btn_race, Qt.MouseButton.LeftButton)

    assert blocker.args == ["race_control"]
    assert sidebar.active_module_id == "race_control"
    assert btn_race.property("active") is True
    assert btn_dash.property("active") is False
    assert ACTIVE_STRIP_COLOR in btn_race.styleSheet()
    assert ACTIVE_STRIP_COLOR not in btn_dash.styleSheet()

    sidebar.set_active_module("dashboard")
    assert sidebar.active_module_id == "dashboard"
    assert btn_dash.property("active") is True
    assert btn_race.property("active") is False


def test_nav_sidebar_invalid_and_duplicate_ids(qtbot: QtBot) -> None:
    """Invalid, duplicate, or unknown module IDs raise descriptive errors."""
    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)

    with pytest.raises(ValueError, match="non-empty"):
        sidebar.add_module_button("   ", "", "Empty")

    sidebar.add_module_button("telemetry", "", "Telemetry")
    with pytest.raises(ValueError, match="already registered"):
        sidebar.add_module_button("telemetry", "", "Duplicate")

    with pytest.raises(KeyError, match="Unknown module_id"):
        sidebar.set_active_module("missing_module")


def test_nav_sidebar_pinned_module_stays_at_top_across_add_and_reorder(qtbot: QtBot) -> None:
    """Pinned modules remain permanently anchored at index 0 above dynamic modules."""
    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)

    sidebar.add_module_button("track_designer", "", "Track Designer")
    sidebar.add_module_button("race_manager", "", "Race Manager")
    btn_dash = sidebar.add_module_button("dashboard", "grid", "Dashboard", pinned=True)

    assert sidebar.pinned_module_ids == ["dashboard"]
    assert btn_dash.property("pinned") is True
    assert sidebar.module_ids == ["dashboard", "track_designer", "race_manager"]

    # Reordering dynamic modules cannot dislodge the pinned top anchor
    sidebar.reorder_modules(["race_manager", "track_designer", "dashboard"])
    assert sidebar.module_ids == ["dashboard", "race_manager", "track_designer"]


def test_nav_sidebar_auto_pins_dashboard_and_updates_visibility(qtbot: QtBot) -> None:
    """Dashboard auto-pins at index 0 and update_visibility dynamically hides/shows modules."""
    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)

    sidebar.add_module_button("track_designer", "", "Track Designer")
    sidebar.add_module_button("race_manager", "", "Race Manager")
    # Even without pinned=True, dashboard is automatically pinned at index 0
    sidebar.add_module_button("dashboard", "", "Dashboard")

    assert sidebar.module_ids == ["dashboard", "track_designer", "race_manager"]
    assert sidebar.pinned_module_ids == ["dashboard"]
    assert sidebar.visible_module_ids == ["dashboard", "track_designer", "race_manager"]

    # Disable track_designer -> hidden, while dashboard remains visible even if omitted
    sidebar.update_visibility({"race_manager"})
    assert sidebar.is_module_visible("dashboard") is True
    assert sidebar.is_module_visible("track_designer") is False
    assert sidebar.is_module_visible("race_manager") is True
    assert sidebar.visible_module_ids == ["dashboard", "race_manager"]

    # Re-enable track_designer -> restored in its configured order
    sidebar.update_visibility({"track_designer", "race_manager"})
    assert sidebar.is_module_visible("track_designer") is True
    assert sidebar.visible_module_ids == ["dashboard", "track_designer", "race_manager"]
    assert sidebar.is_module_visible("nonexistent") is False


def test_nav_sidebar_procedural_svg_icons_and_theme_refresh(qtbot: QtBot) -> None:
    """NavSidebar loads procedural SVG icons for modules and preferences and refreshes on theme."""
    from slotforge.core.theme import get_theme_manager

    theme_mgr = get_theme_manager()
    theme_mgr.apply_theme("Modern", "Dark")

    sidebar = NavSidebar()
    qtbot.addWidget(sidebar)

    assert not sidebar.preferences_button.icon().isNull()
    btn_dash = sidebar.add_module_button("dashboard", "dashboard", "Dashboard")
    btn_parts = sidebar.add_module_button("parts_manager", "parts_manager", "Parts")
    assert not btn_dash.icon().isNull()
    assert not btn_parts.icon().isNull()

    sidebar.set_active_module("parts_manager")
    theme_mgr.apply_theme("Modern", "Light")
    assert not btn_dash.icon().isNull()
    assert not btn_parts.icon().isNull()
    assert not sidebar.preferences_button.icon().isNull()
