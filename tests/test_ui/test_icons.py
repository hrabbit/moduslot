"""Unit and UI tests for slotforge.ui.icons (IconManager)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor
from pytestqt.qtbot import QtBot

from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.ui.icons import IconManager, get_icon_manager

EXPECTED_ICONS: tuple[str, ...] = (
    # Modules & Navigation
    "dashboard",
    "parts_manager",
    "track_designer",
    "race_manager",
    "preferences",
    # General & Document Actions
    "file_new",
    "file_open",
    "file_save",
    "file_export",
    "undo",
    "redo",
    # Parts Manager
    "view_2d",
    "view_3d",
    "view_split",
    "validate_schema",
    "reload_catalog",
    # Track Designer
    "tool_select",
    "tool_draw",
    "tool_snap",
    "zoom_in",
    "zoom_out",
    "zoom_fit",
    "delete",
    # Race Manager
    "race_start",
    "race_pause",
    "race_stop",
    "lap_reset",
    "calibrate_sensors",
    # Dashboard
    "refresh",
    "documentation",
    "diagnostics",
    # Shell & Utility
    "mqtt_online",
    "mqtt_offline",
    "log_drawer",
    "filter",
    "search",
    "chevron_down",
    "chevron_right",
    "close",
)


def _sample_opaque_pixel_color(pixmap) -> QColor | None:
    """Return the first fully or mostly opaque pixel color in ``pixmap``."""
    image = pixmap.toImage()
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                return color
    return None


def test_icon_suite_discovery_and_rendering(qtbot: QtBot) -> None:
    """All required procedural wireframe SVG icons exist and render non-null QIcons."""
    del qtbot
    mgr = get_icon_manager()
    available = set(mgr.list_available_icons())
    assert set(EXPECTED_ICONS).issubset(available)

    for icon_name in EXPECTED_ICONS:
        assert mgr.has_icon(icon_name) is True
        icon = IconManager.get_icon(icon_name)
        assert not icon.isNull(), f"Expected non-null QIcon for {icon_name!r}"

    assert mgr.cache_size >= len(EXPECTED_ICONS)
    IconManager.clear_cache()
    assert mgr.cache_size == 0


def test_icon_missing_empty_and_invalid_svg_fallbacks(qtbot: QtBot, tmp_path: Path) -> None:
    """Missing names, empty strings, and malformed SVGs return null QIcons safely."""
    del qtbot
    broken_dir = tmp_path / "icons"
    broken_dir.mkdir()
    (broken_dir / "broken.svg").write_text("<svg><unclosed>", encoding="utf-8")

    mgr = IconManager(icons_dir=broken_dir)
    assert mgr.has_icon("missing") is False
    assert mgr.has_icon("   ") is False
    assert mgr.get_icon("missing").isNull() is True
    assert mgr.get_icon("").isNull() is True
    assert mgr.get_icon("broken").isNull() is True

    empty_mgr = IconManager(icons_dir=tmp_path / "does_not_exist")
    assert empty_mgr.list_available_icons() == []


def test_icon_dynamic_tinting_theme_change_and_cache_invalidation(qtbot: QtBot) -> None:
    """IconManager tints SVGs from active ThemeManager tokens and invalidates cache on change."""
    theme_mgr = get_theme_manager()
    theme_mgr.apply_theme("Modern", "Dark")

    icon_mgr = IconManager(theme_manager=theme_mgr)
    assert icon_mgr.icons_dir.is_dir()

    dark_pixmap = icon_mgr.get_pixmap(
        "race_stop.svg",
        color_token="text-primary",
        size=QSize(24, 24),
    )
    assert not dark_pixmap.isNull()
    dark_px = _sample_opaque_pixel_color(dark_pixmap)
    assert dark_px is not None
    expected_dark = QColor(theme_mgr.get_color_token("text-primary"))
    assert abs(dark_px.red() - expected_dark.red()) <= 2
    assert abs(dark_px.green() - expected_dark.green()) <= 2
    assert abs(dark_px.blue() - expected_dark.blue()) <= 2
    assert icon_mgr.cache_size == 1

    # Direct hex color and unknown token fallback both render cleanly
    accent_pixmap = icon_mgr.get_pixmap("race_stop", color_token="#38BDF8", size=QSize(24, 24))
    assert not accent_pixmap.isNull()
    fallback_pixmap = icon_mgr.get_pixmap("race_stop", color_token="nonexistent-token")
    assert not fallback_pixmap.isNull()

    # Switching to Light theme clears cache and emits icons_updated
    with qtbot.waitSignal(icon_mgr.icons_updated, timeout=1000):
        theme_mgr.apply_theme("Modern", "Light")

    assert icon_mgr.cache_size == 0

    light_pixmap = icon_mgr.get_pixmap("race_stop", color_token="text-primary", size=QSize(24, 24))
    assert not light_pixmap.isNull()
    light_px = _sample_opaque_pixel_color(light_pixmap)
    assert light_px is not None
    expected_light = QColor(theme_mgr.get_color_token("text-primary"))
    assert abs(light_px.red() - expected_light.red()) <= 2
    assert abs(light_px.green() - expected_light.green()) <= 2
    assert abs(light_px.blue() - expected_light.blue()) <= 2
    assert ThemeManager.get_theme_manager() is theme_mgr
