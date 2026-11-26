"""Theme integration tests for PartsManagerView, canvases, and PartsSpecificationsDock."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import PartsManagerView
from slotforge.core.theme import ThemeManager


def test_parts_manager_retrieves_tokens_from_theme_manager(
    qtbot: QtBot,
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """PartsManagerView initializes 2D/3D canvas palettes from ThemeManager tokens."""
    assert isolated_runtime_root.name == ".slotforge"
    theme_mgr = ThemeManager()
    assert theme_mgr.apply_theme("Modern Dark", app=qapp) is True

    engine = PartsManagerEngine()
    engine.reload_catalog()
    view = PartsManagerView(engine=engine, theme_manager=theme_mgr)
    qtbot.addWidget(view)

    dark_tokens = theme_mgr.get_tokens("Modern Dark")
    assert view.theme_manager is theme_mgr
    assert view.canvas_2d.theme_palette.canvas_bg == QColor(dark_tokens["bg_canvas"])
    assert view.canvas_2d.theme_palette.roadbed_fill == QColor(dark_tokens["bg_card"])
    assert view.canvas_2d.theme_palette.hull_outline == QColor(dark_tokens["border_focused"])
    assert view.canvas_3d.theme_palette.canvas_bg == QColor(dark_tokens["bg_canvas"])
    assert view.canvas_3d.theme_palette.roadbed_fill == QColor(dark_tokens["bg_card"])

    # Specification tables must rely on global application QSS rather than hardcoded inline styles
    assert view.layer1_table.styleSheet() == ""
    assert view.layer2_table.styleSheet() == ""
    assert view.layer3_table.styleSheet() == ""
    assert view.layer4_table.styleSheet() == ""


def test_theme_changed_updates_canvases_and_dock_dynamically(
    qtbot: QtBot,
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Switching themes at runtime repaints 2D/3D canvases and updates dock accents."""
    assert isolated_runtime_root.name == ".slotforge"
    theme_mgr = ThemeManager()
    assert theme_mgr.apply_theme("Modern Dark", app=qapp) is True

    engine = PartsManagerEngine()
    engine.reload_catalog()
    view = PartsManagerView(engine=engine, theme_manager=theme_mgr)
    qtbot.addWidget(view)
    view.display_part(engine.get_part("30373-A"))
    view.resize(960, 540)
    view.show()

    # Switch to Modern Light
    assert theme_mgr.apply_theme("Modern Light", app=qapp) is True
    light_tokens = theme_mgr.get_tokens("Modern Light")
    assert view.canvas_2d.theme_palette.canvas_bg == QColor(light_tokens["bg_canvas"])
    assert view.canvas_3d.theme_palette.canvas_bg == QColor(light_tokens["bg_canvas"])
    assert view.canvas_2d.theme_palette.text_primary == QColor(light_tokens["text_primary"])
    assert view.canvas_2d.theme_palette.border_subtle == QColor(light_tokens["border_subtle"])
    assert light_tokens["border_focused"] in view.layer1_header.styleSheet()
    assert light_tokens["bg_card"] in view.dock.btn_nav_schematics.styleSheet()
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()

    # Switch to High Contrast
    assert theme_mgr.apply_theme("High Contrast", app=qapp) is True
    hc_tokens = theme_mgr.get_tokens("High Contrast")
    assert view.canvas_2d.theme_palette.canvas_bg == QColor(hc_tokens["bg_canvas"])
    assert view.canvas_3d.theme_palette.canvas_bg == QColor(hc_tokens["bg_canvas"])
    assert view.canvas_2d.theme_palette.hull_outline == QColor(hc_tokens["border_focused"])
    assert hc_tokens["border_focused"] in view.layer1_header.styleSheet()
    assert hc_tokens["bg_card"] in view.dock.btn_nav_schematics.styleSheet()
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()

    # Unknown theme name falls back to default tokens safely
    fallback = theme_mgr.get_tokens("CustomUnknownTheme")
    assert fallback == theme_mgr.get_tokens("Modern Dark")
