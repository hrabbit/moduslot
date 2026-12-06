"""Safe OpenGL capability probing and QGraphicsView viewport factory."""

from __future__ import annotations

import contextlib
import os

from PySide6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QWidget

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.logger import get_logger

_logger = get_logger("core.graphics")

_OPENGL_CACHE: dict[int, bool] = {}
_HEADLESS_PLATFORMS: frozenset[str] = frozenset({"offscreen", "minimal"})
_TRUTHY_FLAGS: frozenset[str] = frozenset({"1", "true", "yes"})


def reset_opengl_probe_cache() -> None:
    """Clear cached OpenGL capability probe results (primarily for testing)."""
    _OPENGL_CACHE.clear()


def _is_opengl_disabled_by_env() -> str | None:
    """Return a diagnostic reason if environment variables disable hardware OpenGL."""
    if os.environ.get("MODUSLOT_NO_OPENGL", "").strip().lower() in _TRUTHY_FLAGS:
        return "MODUSLOT_NO_OPENGL is set"
    if os.environ.get("QT_OPENGL", "").strip().lower() == "software":
        return "QT_OPENGL=software"
    qpa = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
    if qpa in _HEADLESS_PLATFORMS:
        return f"QT_QPA_PLATFORM={qpa}"
    return None


def _probe_opengl_context(samples: int = 0) -> bool:
    """Attempt to create and bind a temporary ``QOpenGLContext`` on an offscreen surface."""
    surface: QOffscreenSurface | None = None
    context: QOpenGLContext | None = None
    try:
        fmt = QSurfaceFormat()
        if samples > 0:
            fmt.setSamples(samples)
        surface = QOffscreenSurface()
        surface.setFormat(fmt)
        surface.create()
        if not surface.isValid():
            return False

        context = QOpenGLContext()
        context.setFormat(fmt)
        if not context.create() or not context.isValid():
            return False

        if not context.makeCurrent(surface):
            return False

        context.doneCurrent()
        return True
    except Exception as exc:
        _logger.warning("OpenGL capability probe (samples=%d) raised %s", samples, exc)
        return False
    finally:
        if context is not None:
            with contextlib.suppress(Exception):
                context.doneCurrent()
        if surface is not None:
            with contextlib.suppress(Exception):
                surface.destroy()


def is_opengl_available(samples: int = 0) -> bool:
    """Return True if a usable OpenGL context can be created with ``samples`` MSAA."""
    env_reason = _is_opengl_disabled_by_env()
    if env_reason is not None:
        _logger.info(
            "Hardware OpenGL disabled (%s); using standard Qt software rendering.",
            env_reason,
        )
        return False

    if samples in _OPENGL_CACHE:
        return _OPENGL_CACHE[samples]

    available = _probe_opengl_context(samples=samples)
    _OPENGL_CACHE[samples] = available
    if not available:
        _logger.warning(
            "Hardware OpenGL context unavailable (samples=%d); falling back to software rendering.",
            samples,
        )
    return available


def _is_hardware_acceleration_enabled(config_manager: ConfigManager | None = None) -> bool:
    """Read ``general.hardware_acceleration`` preference safely (default ``True``)."""
    try:
        mgr = config_manager if config_manager is not None else get_config_manager()
        return bool(mgr.get("general", "hardware_acceleration", True))
    except Exception:
        return True


def _build_opengl_viewport(samples: int) -> QOpenGLWidget:
    """Create a VSync-enabled ``QOpenGLWidget`` configured with ``samples`` MSAA."""
    gl_format = QSurfaceFormat()
    gl_format.setSamples(max(0, samples))
    gl_format.setSwapInterval(1)
    gl_widget = QOpenGLWidget()
    gl_widget.setFormat(gl_format)
    return gl_widget


def create_optimal_viewport(
    prefer_opengl: bool = True,
    samples: int = 4,
    *,
    config_manager: ConfigManager | None = None,
) -> QWidget | None:
    """Return a safe ``QOpenGLWidget`` viewport when supported, or ``None`` for software Qt.

    Tries ``samples`` MSAA first, falls back to ``samples=0`` if MSAA is unsupported,
    and returns ``None`` if OpenGL is disabled or unavailable so ``QMainWindow`` never
    triggers ``QBackingStoreRhiSupport`` / ``QRhiGles2`` context failures.
    """
    if not prefer_opengl:
        return None

    if not _is_hardware_acceleration_enabled(config_manager=config_manager):
        _logger.info(
            "Hardware OpenGL acceleration disabled in user preferences; using software viewport."
        )
        return None

    if samples > 0 and is_opengl_available(samples=samples):
        return _build_opengl_viewport(samples=samples)

    if is_opengl_available(samples=0):
        if samples > 0:
            _logger.info(
                "Falling back from %dx MSAA to 0x MSAA OpenGL viewport.",
                samples,
            )
        return _build_opengl_viewport(samples=0)

    return None
