"""Dynamic SVG wireframe icon tinting and caching engine for SlotForge."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from slotforge.core.logger import get_logger
from slotforge.core.theme import ThemeManager, get_theme_manager

_logger = get_logger("ui.icons")

DEFAULT_ICON_SIZE = QSize(24, 24)
ICONS_DIR = Path(__file__).resolve().parent / "assets" / "icons"


class _InstanceOrSingletonMethod:
    """Descriptor allowing IconManager methods to be called on instances or the class."""

    def __init__(self, func: Callable[..., Any]) -> None:
        self._func = func

    def __get__(self, obj: IconManager | None, objtype: type[IconManager] | None = None) -> Any:
        target = obj if obj is not None else get_icon_manager()
        return self._func.__get__(target, objtype)


class IconManager(QObject):
    """Loads, tints, and caches procedural 24x24 wireframe SVG icons using ThemeManager tokens."""

    icons_updated = Signal()

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        icons_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme_manager = (
            theme_manager if theme_manager is not None else ThemeManager.get_theme_manager()
        )
        self._icons_dir = icons_dir if icons_dir is not None else ICONS_DIR
        self._cache: dict[tuple[str, str, int, int], QPixmap] = {}
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

    @property
    def icons_dir(self) -> Path:
        """Return the directory containing procedural SVG icon assets."""
        return self._icons_dir

    @property
    def cache_size(self) -> int:
        """Return the number of rendered pixmaps currently stored in memory."""
        return len(self._cache)

    @Slot(str, str)
    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        """Invalidate tinted pixmap cache and notify listeners when the theme changes."""
        self.clear_cache()
        self.icons_updated.emit()

    def _resolve_svg_path(self, name: str) -> Path | None:
        cleaned = name.strip()
        if not cleaned:
            return None
        if cleaned.endswith(".svg"):
            cleaned = cleaned[:-4]
        candidate = self._icons_dir / f"{cleaned}.svg"
        if candidate.is_file():
            return candidate
        return None

    def _has_icon_impl(self, name: str) -> bool:
        """Return True if a procedural SVG asset exists for ``name``."""
        return self._resolve_svg_path(name) is not None

    def _list_available_icons_impl(self) -> list[str]:
        """Return sorted icon names available in ``icons_dir``."""
        if not self._icons_dir.is_dir():
            return []
        return sorted(p.stem for p in self._icons_dir.glob("*.svg") if p.is_file())

    def _render_tinted_svg(self, svg_path: Path, hex_color: str, size: QSize) -> QPixmap:
        raw_svg = svg_path.read_text(encoding="utf-8")
        tinted_svg = raw_svg.replace("currentColor", hex_color)
        renderer = QSvgRenderer(QByteArray(tinted_svg.encode("utf-8")))
        if not renderer.isValid():
            _logger.warning("Invalid SVG asset at %s", svg_path)
            return QPixmap()

        width = max(1, size.width())
        height = max(1, size.height())
        pixmap = QPixmap(width, height)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter)
        painter.end()
        return pixmap

    def _get_pixmap_impl(
        self,
        name: str,
        color_token: str = "text-primary",
        size: QSize | None = None,
    ) -> QPixmap:
        """Render or retrieve a cached ``QPixmap`` tinted with ``color_token``."""
        svg_path = self._resolve_svg_path(name)
        if svg_path is None:
            if name.strip():
                _logger.debug("SVG icon %r not found in %s", name, self._icons_dir)
            return QPixmap()

        target_size = size if size is not None else DEFAULT_ICON_SIZE
        hex_color = self._theme_manager.get_color_token(color_token)
        cache_key = (svg_path.stem, hex_color, target_size.width(), target_size.height())

        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        pixmap = self._render_tinted_svg(svg_path, hex_color, target_size)
        if not pixmap.isNull():
            self._cache[cache_key] = pixmap
        return pixmap

    def _get_icon_impl(
        self,
        name: str,
        color_token: str = "text-primary",
        size: QSize | None = None,
    ) -> QIcon:
        """Return a dynamically tinted ``QIcon`` for ``name``, or an empty ``QIcon`` if missing."""
        pixmap = self._get_pixmap_impl(name, color_token=color_token, size=size)
        if pixmap.isNull():
            return QIcon()
        return QIcon(pixmap)

    def _clear_cache_impl(self) -> None:
        """Clear all cached rendered icon pixmaps."""
        self._cache.clear()

    has_icon = _InstanceOrSingletonMethod(_has_icon_impl)
    list_available_icons = _InstanceOrSingletonMethod(_list_available_icons_impl)
    get_pixmap = _InstanceOrSingletonMethod(_get_pixmap_impl)
    get_icon = _InstanceOrSingletonMethod(_get_icon_impl)
    clear_cache = _InstanceOrSingletonMethod(_clear_cache_impl)


_icon_lock = threading.Lock()
_icon_manager_instance: IconManager | None = None


def get_icon_manager() -> IconManager:
    """Return the process-wide ``IconManager`` singleton."""
    global _icon_manager_instance
    with _icon_lock:
        if _icon_manager_instance is None:
            _icon_manager_instance = IconManager(theme_manager=get_theme_manager())
        return _icon_manager_instance


def reset_icon_manager() -> None:
    """Reset the global ``IconManager`` singleton (primarily for testing)."""
    global _icon_manager_instance
    with _icon_lock:
        if _icon_manager_instance is not None:
            _icon_manager_instance.clear_cache()
        _icon_manager_instance = None
