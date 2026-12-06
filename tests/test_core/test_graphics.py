"""Unit tests for moduslot.core.graphics (OpenGL capability probing and safe fallback)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication

from moduslot.core import graphics
from moduslot.core.config import ConfigManager


@pytest.fixture(autouse=True)
def _clear_probe_cache() -> None:
    graphics.reset_opengl_probe_cache()


def test_is_opengl_available_respects_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Environment overrides disable OpenGL immediately without probing GPU drivers."""
    with patch.object(graphics, "_probe_opengl_context") as mock_probe:
        monkeypatch.delenv("MODUSLOT_NO_OPENGL", raising=False)
        monkeypatch.delenv("QT_OPENGL", raising=False)
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
        assert graphics.is_opengl_available(samples=4) is False

        monkeypatch.setenv("QT_QPA_PLATFORM", "minimal")
        assert graphics.is_opengl_available(samples=0) is False

        monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
        monkeypatch.setenv("QT_OPENGL", "software")
        assert graphics.is_opengl_available(samples=0) is False

        monkeypatch.delenv("QT_OPENGL", raising=False)
        monkeypatch.setenv("MODUSLOT_NO_OPENGL", "1")
        assert graphics.is_opengl_available(samples=0) is False

        mock_probe.assert_not_called()


def test_probe_opengl_context_handles_failures_and_exceptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed surface/context creation or raised exceptions return False cleanly."""
    monkeypatch.delenv("MODUSLOT_NO_OPENGL", raising=False)
    monkeypatch.delenv("QT_OPENGL", raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")

    # 1. Invalid surface
    bad_surface = MagicMock()
    bad_surface.isValid.return_value = False
    with patch.object(graphics, "QOffscreenSurface", return_value=bad_surface):
        assert graphics.is_opengl_available(samples=0) is False
    bad_surface.destroy.assert_called_once()

    graphics.reset_opengl_probe_cache()

    # 2. QOpenGLContext.create() returns False
    good_surface = MagicMock()
    good_surface.isValid.return_value = True
    bad_ctx = MagicMock()
    bad_ctx.create.return_value = False
    with (
        patch.object(graphics, "QOffscreenSurface", return_value=good_surface),
        patch.object(graphics, "QOpenGLContext", return_value=bad_ctx),
    ):
        assert graphics.is_opengl_available(samples=4) is False

    graphics.reset_opengl_probe_cache()

    # 3. QOpenGLContext.makeCurrent() returns False
    bad_current_ctx = MagicMock()
    bad_current_ctx.create.return_value = True
    bad_current_ctx.isValid.return_value = True
    bad_current_ctx.makeCurrent.return_value = False
    with (
        patch.object(graphics, "QOffscreenSurface", return_value=good_surface),
        patch.object(graphics, "QOpenGLContext", return_value=bad_current_ctx),
    ):
        assert graphics.is_opengl_available(samples=0) is False

    graphics.reset_opengl_probe_cache()

    # 4. Exception during context creation
    with patch.object(graphics, "QOffscreenSurface", side_effect=RuntimeError("EGL init failed")):
        assert graphics.is_opengl_available(samples=0) is False


def test_probe_opengl_context_success_is_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Successful OpenGL probe returns True and caches the result per sample count."""
    monkeypatch.delenv("MODUSLOT_NO_OPENGL", raising=False)
    monkeypatch.delenv("QT_OPENGL", raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")

    good_surface = MagicMock()
    good_surface.isValid.return_value = True
    good_ctx = MagicMock()
    good_ctx.create.return_value = True
    good_ctx.isValid.return_value = True
    good_ctx.makeCurrent.return_value = True

    with (
        patch.object(graphics, "QOffscreenSurface", return_value=good_surface),
        patch.object(graphics, "QOpenGLContext", return_value=good_ctx) as mock_ctx_cls,
    ):
        assert graphics.is_opengl_available(samples=4) is True
        assert graphics.is_opengl_available(samples=4) is True
        assert mock_ctx_cls.call_count == 1


def test_create_optimal_viewport_msaa_fallback_and_software_fallback(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """create_optimal_viewport falls back from 4x MSAA to 0x MSAA and to None on failure."""
    assert qapp is not None
    del isolated_runtime_root
    cfg = ConfigManager()

    # 1. prefer_opengl=False returns None
    assert graphics.create_optimal_viewport(prefer_opengl=False, config_manager=cfg) is None

    # 2. hardware_acceleration=False returns None
    cfg.set("general", "hardware_acceleration", False)
    assert graphics.create_optimal_viewport(prefer_opengl=True, config_manager=cfg) is None

    cfg.set("general", "hardware_acceleration", True)

    # 3. 4x MSAA supported -> returns 4x MSAA QOpenGLWidget with VSync
    with patch.object(graphics, "is_opengl_available", return_value=True):
        vp_msaa = graphics.create_optimal_viewport(samples=4, config_manager=cfg)
        assert isinstance(vp_msaa, QOpenGLWidget)
        assert vp_msaa.format().samples() == 4
        assert vp_msaa.format().swapInterval() == 1
        vp_msaa.deleteLater()

    # 4. 4x MSAA fails, 0x MSAA succeeds -> falls back to samples=0 QOpenGLWidget
    with patch.object(
        graphics,
        "is_opengl_available",
        side_effect=lambda samples=0: samples == 0,
    ):
        vp_plain = graphics.create_optimal_viewport(samples=4, config_manager=cfg)
        assert isinstance(vp_plain, QOpenGLWidget)
        assert vp_plain.format().samples() == 0
        assert vp_plain.format().swapInterval() == 1
        vp_plain.deleteLater()

    # 5. All OpenGL probes fail -> returns None (software fallback)
    with patch.object(graphics, "is_opengl_available", return_value=False):
        assert graphics.create_optimal_viewport(samples=4, config_manager=cfg) is None

    qapp.processEvents()
