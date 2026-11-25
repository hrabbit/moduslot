"""Unit tests for slotforge.core.theme."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from slotforge.core import paths
from slotforge.core.theme import (
    DEFAULT_THEME,
    ThemeManager,
    get_theme_manager,
    reset_theme_manager,
)


def test_builtin_themes_listed_and_loadable(isolated_runtime_root: Path) -> None:
    """All three built-in themes are available and render expected design tokens."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()

    available = manager.get_available_themes()
    assert available == ["Modern Dark", "Modern Light", "High Contrast"]
    assert manager.current_theme == DEFAULT_THEME

    dark_qss = manager.load_theme_qss("Modern Dark")
    for token in (
        "#0B0F19",
        "#111827",
        "#1F2937",
        "#374151",
        "#38BDF8",
        "#F9FAFB",
        "#9CA3AF",
        "#0284C7",
        "#10B981",
        "#F59E0B",
        "#EF4444",
    ):
        assert token in dark_qss

    light_qss = manager.load_theme_qss("Modern Light")
    assert "#F8FAFC" in light_qss

    hc_qss = manager.load_theme_qss("High Contrast")
    assert "#000000" in hc_qss
    assert "#FFFFFF" in hc_qss
    assert "#00FFFF" in hc_qss


def test_custom_theme_discovery_and_loading(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """User-defined .qss files in themes_dir are discovered and loaded by stem."""
    themes_dir = tmp_path / "themes"
    themes_dir.mkdir(parents=True)
    custom_qss = "QWidget { background-color: #123456; color: #FAFAFA; }"
    (themes_dir / "custom_neon.qss").write_text(custom_qss, encoding="utf-8")
    (themes_dir / "ignored.txt").write_text("not a theme", encoding="utf-8")
    # Duplicate built-in name should not appear twice
    (themes_dir / "Modern Dark.qss").write_text("/* duplicate */", encoding="utf-8")

    monkeypatch.setattr(paths, "get_themes_dir", lambda: themes_dir)

    manager = ThemeManager()
    available = manager.get_available_themes()
    assert available == ["Modern Dark", "Modern Light", "High Contrast", "custom_neon"]
    assert manager.load_theme_qss("custom_neon") == custom_qss


def test_unknown_theme_raises_value_error(isolated_runtime_root: Path) -> None:
    """Requesting a non-existent theme raises ValueError."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    with pytest.raises(ValueError, match="Unknown theme"):
        manager.load_theme_qss("nonexistent_theme")


def test_apply_theme_updates_qapp_and_emits_signal(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """apply_theme sets the QApplication stylesheet and emits theme_changed."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    emitted: list[str] = []
    manager.theme_changed.connect(emitted.append)

    applied = manager.apply_theme("High Contrast", app=qapp)
    assert applied is True
    assert manager.current_theme == "High Contrast"
    assert emitted == ["High Contrast"]
    assert "#000000" in qapp.styleSheet()

    # Applying with app=None resolves QApplication.instance()
    applied_default = manager.apply_theme("Modern Dark")
    assert applied_default is True
    assert manager.current_theme == "Modern Dark"
    assert emitted == ["High Contrast", "Modern Dark"]
    assert "#0B0F19" in qapp.styleSheet()


def test_apply_theme_returns_false_on_unknown_or_missing_qapp(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
) -> None:
    """apply_theme returns False when theme is unknown or no QApplication exists."""
    manager = ThemeManager()
    assert manager.apply_theme("does_not_exist", app=qapp) is False

    monkeypatch.setattr(QApplication, "instance", staticmethod(lambda: None))
    assert manager.apply_theme("Modern Dark") is False


def test_get_theme_manager_singleton_and_reset(qapp: QApplication) -> None:
    """get_theme_manager returns a singleton instance until reset."""
    assert qapp is not None
    first = get_theme_manager()
    second = get_theme_manager()
    assert first is second

    reset_theme_manager()
    third = get_theme_manager()
    assert third is not first
