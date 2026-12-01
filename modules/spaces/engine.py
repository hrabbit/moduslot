"""Decoupled background engine for the Spaces & Room Boundary Designer module."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.spaces.models import SpaceDocument
from moduslot.core import paths
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.modules.base import BaseEngine

MAX_RECENT_FILES = 5

DEFAULT_SPACES_CONFIG: dict[str, Any] = {
    "grid_spacing_mm": 100.0,
    "show_grid": True,
    "snap_to_grid": True,
    "fill_color": "#0284C7",
    "stroke_color": "#38BDF8",
    "recent_files": [],
}


class SpacesEngine(BaseEngine):
    """Background service managing space document storage, validation metrics, and settings."""

    settings_changed = Signal(dict)
    recent_files_changed = Signal(list)

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config_manager = config_manager

    @property
    def config_manager(self) -> ConfigManager:
        """Return the active ``ConfigManager`` instance."""
        if self._config_manager is not None:
            return self._config_manager
        return get_config_manager()

    def get_spaces_dir(self) -> Path:
        """Return ``~/.moduslot/documents/spaces/``, creating it if needed."""
        return paths.get_spaces_dir()

    def list_saved_spaces(self) -> list[Path]:
        """Return sorted saved space files (``.msspace``, ``.json``, legacy ``.sfspace``)."""
        spaces_dir = self.get_spaces_dir()
        supported_suffixes = {".msspace", ".json", ".sfspace"}
        return sorted(
            p
            for p in spaces_dir.iterdir()
            if p.is_file() and p.suffix.lower() in supported_suffixes
        )

    def get_settings(self) -> dict[str, Any]:
        """Load persisted ``spaces`` module settings merged over defaults."""
        return self.config_manager.get_section("spaces", defaults=DEFAULT_SPACES_CONFIG)

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Persist updated ``spaces`` settings and notify listeners."""
        current = self.get_settings()
        current.update(updates)
        self.config_manager.set_section("spaces", current)
        self.config_manager.save_config(self.config_manager.get_all())
        self.settings_changed.emit(dict(current))
        return current

    def get_recent_files(self) -> list[str]:
        """Return up to ``MAX_RECENT_FILES`` recently opened/saved space paths."""
        raw = self.get_settings().get("recent_files", [])
        if not isinstance(raw, list):
            return []
        return [str(p) for p in raw if isinstance(p, str) and p.strip()][:MAX_RECENT_FILES]

    def record_recent_file(self, path: Path) -> list[str]:
        """Prepend ``path`` to the MRU list (capped at 5) and persist."""
        resolved = str(path.resolve())
        recent = [p for p in self.get_recent_files() if p != resolved]
        recent.insert(0, resolved)
        recent = recent[:MAX_RECENT_FILES]
        self.update_settings({"recent_files": recent})
        self.recent_files_changed.emit(list(recent))
        return recent

    def compute_summary(self, document: SpaceDocument) -> dict[str, Any]:
        """Compute validation and area summary metrics and emit ``status_updated``."""
        valid_loops = [lp for lp in document.loops if lp.is_valid]
        invalid_loops = [lp for lp in document.loops if not lp.is_valid]
        summary: dict[str, Any] = {
            "name": document.name,
            "handle_count": len(document.handles),
            "segment_count": len(document.segments),
            "valid_loop_count": len(valid_loops),
            "invalid_loop_count": len(invalid_loops),
            "hole_count": sum(1 for lp in valid_loops if lp.is_hole),
            "gross_area_mm2": document.calculate_gross_area(),
            "hole_area_mm2": document.calculate_hole_area(),
            "net_area_mm2": document.calculate_net_area(),
            "net_area_m2": document.calculate_net_area_m2(),
            "net_area_sqft": document.calculate_net_area_sqft(),
        }
        self.status_updated.emit(summary)
        return summary
