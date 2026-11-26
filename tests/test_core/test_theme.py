"""Unit tests for slotforge.core.theme (dual style/palette engine & OS mode detection)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from slotforge.core import paths
from slotforge.core.theme import (
    DEFAULT_COLOR_MODE,
    DEFAULT_STYLE,
    ThemeManager,
    get_theme_manager,
    reset_theme_manager,
    resolve_system_color_mode,
)


def test_builtin_styles_palettes_and_decluttered_qss(isolated_runtime_root: Path) -> None:
    """Built-in Modern style and Dark/Light/High Contrast palettes compile with de-cluttered QSS."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()

    assert manager.get_available_styles() == [DEFAULT_STYLE]
    assert manager.get_available_color_modes() == [
        "System",
        "Dark",
        "Light",
        "High Contrast",
        "Nordic Frost",
        "Cyberpunk Neon",
    ]
    assert manager.current_style == DEFAULT_STYLE
    assert manager.current_color_mode == DEFAULT_COLOR_MODE

    dark_qss = manager.compile_qss("Modern", "Dark")
    for token in (
        "#0B0F19",
        "#111827",
        "#1F2937",
        "#38BDF8",
        "#F9FAFB",
        "#9CA3AF",
        "#0284C7",
        "#10B981",
        "#F59E0B",
        "#EF4444",
    ):
        assert token in dark_qss

    # Verify de-cluttered QSS rules (no 4-sided container wireframes, directional hairlines)
    assert "QWidget#NavSidebar {" in dark_qss
    assert "border-right: 1px solid #1F2937;" in dark_qss
    assert "QToolBar, QToolBar#SFButtonBar {" in dark_qss
    assert "border-bottom: 1px solid #1F2937;" in dark_qss
    assert "border-top: 1px solid #1F2937;" in dark_qss
    assert "border-left: 1px solid #1F2937;" in dark_qss
    assert "border: none;" in dark_qss
    assert "background: transparent;" in dark_qss
    assert "padding: 6px 10px;" in dark_qss
    assert "text-transform: uppercase;" in dark_qss

    light_qss = manager.compile_qss("Modern", "Light")
    assert "#F3F4F6" in light_qss
    assert "#FFFFFF" in light_qss
    assert "#E5E7EB" in light_qss
    assert "#111827" in light_qss

    hc_qss = manager.compile_qss("Modern", "High Contrast")
    assert "#000000" in hc_qss
    assert "#121212" in hc_qss
    assert "#FFFFFF" in hc_qss
    assert "#E0E0E0" in hc_qss
    assert "#00FFFF" in hc_qss


def test_resolve_system_color_mode_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """resolve_system_color_mode maps Qt.ColorScheme.Dark/Light and defaults to Dark."""
    monkeypatch.setattr(
        QGuiApplication,
        "styleHints",
        staticmethod(lambda: SimpleNamespace(colorScheme=lambda: Qt.ColorScheme.Light)),
    )
    assert resolve_system_color_mode() == "Light"

    monkeypatch.setattr(
        QGuiApplication,
        "styleHints",
        staticmethod(lambda: SimpleNamespace(colorScheme=lambda: Qt.ColorScheme.Dark)),
    )
    assert resolve_system_color_mode() == "Dark"

    monkeypatch.setattr(
        QGuiApplication,
        "styleHints",
        staticmethod(lambda: SimpleNamespace(colorScheme=lambda: Qt.ColorScheme.Unknown)),
    )
    assert resolve_system_color_mode() == "Dark"

    monkeypatch.setattr(QGuiApplication, "styleHints", staticmethod(lambda: None))
    assert resolve_system_color_mode() == "Dark"


def test_system_color_scheme_reactive_listener(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """ThemeManager re-applies stylesheet on OS colorSchemeChanged only in System mode."""
    assert isolated_runtime_root.name == ".slotforge"
    active_scheme = {"value": Qt.ColorScheme.Dark}

    monkeypatch.setattr(
        "slotforge.core.theme.resolve_system_color_mode",
        lambda: "Light" if active_scheme["value"] == Qt.ColorScheme.Light else "Dark",
    )

    manager = ThemeManager()
    emitted: list[tuple[str, str]] = []
    manager.theme_changed.connect(lambda style, mode: emitted.append((style, mode)))

    assert manager.apply_theme("Modern", "System", app=qapp) is True
    assert manager.effective_color_mode == "Dark"
    assert "#0B0F19" in qapp.styleSheet()

    # Simulate OS switch to Light while in System mode
    active_scheme["value"] = Qt.ColorScheme.Light
    manager._on_system_color_scheme_changed(Qt.ColorScheme.Light)
    assert manager.effective_color_mode == "Light"
    assert "#F3F4F6" in qapp.styleSheet()
    assert len(emitted) == 2

    # Switch explicitly to Dark; OS change should NOT re-apply
    assert manager.apply_theme("Modern", "Dark", app=qapp) is True
    count_before = len(emitted)
    manager._on_system_color_scheme_changed(Qt.ColorScheme.Light)
    assert len(emitted) == count_before
    assert manager.current_color_mode == "Dark"


def test_custom_qss_and_palette_discovery_and_overrides(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """User *.qss, *.theme.qss, *.palette.json, and *.colors.json are discovered and compiled."""
    themes_dir = tmp_path / "themes"
    themes_dir.mkdir(parents=True)

    # Custom full styles with token placeholders
    (themes_dir / "custom_neon.qss").write_text(
        "QWidget { background-color: {{bg_canvas}}; color: {{text-primary}}; }",
        encoding="utf-8",
    )
    (themes_dir / "compact.theme.qss").write_text(
        "/* {{style}} / {{color_mode}} */ QWidget { border: none; }",
        encoding="utf-8",
    )
    (themes_dir / "ignored.txt").write_text("not a theme", encoding="utf-8")

    # Custom palette with explicit name & kebab-case tokens
    (themes_dir / "nord.palette.json").write_text(
        json.dumps(
            {
                "name": "Nord",
                "tokens": {
                    "bg-canvas": "#2E3440",
                    "text-primary": "#ECEFF4",
                },
            }
        ),
        encoding="utf-8",
    )
    # Custom flat colors file (stem fallback)
    (themes_dir / "solarized.colors.json").write_text(
        json.dumps({"bg_canvas": "#002B36", "text_primary": "#839496"}),
        encoding="utf-8",
    )
    # Override built-in Dark palette token
    (themes_dir / "dark_override.palette.json").write_text(
        json.dumps({"name": "Dark", "tokens": {"accent-electric": "#00AEEF"}}),
        encoding="utf-8",
    )
    # Malformed / non-dict / empty JSON files should be safely skipped
    (themes_dir / "broken.palette.json").write_text("{not json", encoding="utf-8")
    (themes_dir / "list.palette.json").write_text("[1, 2, 3]", encoding="utf-8")
    (themes_dir / "empty.colors.json").write_text(json.dumps({"name": "Empty"}), encoding="utf-8")

    monkeypatch.setattr(paths, "get_themes_dir", lambda: themes_dir)

    manager = ThemeManager()
    styles = manager.get_available_styles()
    assert styles == ["Modern", "compact", "custom_neon"]

    color_modes = manager.get_available_color_modes()
    assert color_modes == [
        "System",
        "Dark",
        "Light",
        "High Contrast",
        "Nordic Frost",
        "Cyberpunk Neon",
        "Nord",
        "solarized",
    ]

    # Custom style + custom palette interpolation
    nord_neon_qss = manager.compile_qss("custom_neon", "Nord")
    assert "#2E3440" in nord_neon_qss
    assert "#ECEFF4" in nord_neon_qss

    # Custom .theme.qss metadata interpolation
    compact_qss = manager.compile_qss("compact", "solarized")
    assert "/* compact / solarized */" in compact_qss

    # Built-in Dark palette receives override token while preserving other defaults
    dark_tokens = manager.get_tokens("Dark")
    assert dark_tokens["accent_electric"] == "#00AEEF"
    assert dark_tokens["bg_canvas"] == "#0B0F19"

    # Legacy helpers still work cleanly
    assert "custom_neon" in manager.get_available_themes()
    assert "#2E3440" in manager.load_theme_qss("Nord")


def test_unknown_style_or_color_mode_raises_value_error(isolated_runtime_root: Path) -> None:
    """Requesting a non-existent style or color mode raises ValueError."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    with pytest.raises(ValueError, match="Unknown style"):
        manager.compile_qss("nonexistent_style", "Dark")
    with pytest.raises(ValueError, match="Unknown color mode"):
        manager.compile_qss("Modern", "nonexistent_palette")
    with pytest.raises(ValueError, match="Unknown theme"):
        manager.load_theme_qss("nonexistent_theme")


def test_apply_theme_updates_qapp_and_emits_signal(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """apply_theme sets QApplication stylesheet and emits theme_changed(style, color_mode)."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    emitted: list[tuple[str, str]] = []
    manager.theme_changed.connect(lambda style, mode: emitted.append((style, mode)))

    applied = manager.apply_theme("Modern", "High Contrast", app=qapp)
    assert applied is True
    assert manager.current_style == "Modern"
    assert manager.current_color_mode == "High Contrast"
    assert manager.current_theme == "High Contrast"
    assert emitted == [("Modern", "High Contrast")]
    assert "#000000" in qapp.styleSheet()

    # Legacy 1-arg call with app=None resolves QApplication.instance()
    applied_legacy = manager.apply_theme("Modern Dark")
    assert applied_legacy is True
    assert manager.current_style == "Modern"
    assert manager.current_color_mode == "Dark"
    assert manager.current_theme == "Modern Dark"
    assert emitted == [("Modern", "High Contrast"), ("Modern", "Dark")]
    assert "#0B0F19" in qapp.styleSheet()


def test_apply_theme_returns_false_on_unknown_or_missing_qapp(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
) -> None:
    """apply_theme returns False when style/mode is unknown or no QApplication exists."""
    manager = ThemeManager()
    assert manager.apply_theme("does_not_exist", app=qapp) is False
    assert manager.apply_theme("Modern", "does_not_exist", app=qapp) is False

    monkeypatch.setattr(QApplication, "instance", staticmethod(lambda: None))
    assert manager.apply_theme("Modern", "Dark") is False


def test_get_theme_manager_singleton_and_reset(qapp: QApplication) -> None:
    """get_theme_manager returns a singleton instance until reset."""
    assert qapp is not None
    first = get_theme_manager()
    second = get_theme_manager()
    assert first is second

    reset_theme_manager()
    third = get_theme_manager()
    assert third is not first


def test_showcase_themes_nordic_frost_and_cyberpunk_neon(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Nordic Frost and Cyberpunk Neon are registered built-in palettes and apply cleanly."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    modes = manager.get_available_color_modes()
    assert "Nordic Frost" in modes
    assert "Cyberpunk Neon" in modes

    assert manager.apply_theme("Modern", "Nordic Frost", app=qapp) is True
    assert manager.current_color_mode == "Nordic Frost"
    nordic_qss = qapp.styleSheet()
    for token in (
        "#242933",
        "#2E3440",
        "#3B4252",
        "#4C566A",
        "#88C0D0",
        "#ECEFF4",
        "#D8DEE9",
        "#81A1C1",
        "#A3BE8C",
        "#EBCB8B",
        "#BF616A",
    ):
        assert token in nordic_qss

    assert manager.apply_theme("Modern", "Cyberpunk Neon", app=qapp) is True
    assert manager.current_color_mode == "Cyberpunk Neon"
    cyber_qss = qapp.styleSheet()
    for token in (
        "#0A0A12",
        "#121124",
        "#1E1B38",
        "#2D2854",
        "#00F0FF",
        "#F0F0FF",
        "#9D98D1",
        "#FF007F",
        "#00FFA3",
        "#FFE600",
        "#FF2A6D",
    ):
        assert token in cyber_qss
