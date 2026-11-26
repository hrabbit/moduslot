"""Thread-safe configuration persistence manager for SlotForge."""

from __future__ import annotations

import contextlib
import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from slotforge.core import paths
from slotforge.core.logger import get_logger

_logger = get_logger("core.config")

DEFAULT_RIBBON_STYLE = "icon_text"
VALID_RIBBON_STYLES: tuple[str, ...] = ("icon_text", "icon_only", "text_only")

DEFAULT_CONFIG: dict[str, Any] = {
    "general": {
        "units": "metric",
        "language": "en",
    },
    "appearance": {
        "style": "Modern",
        "color_mode": "System",
    },
    "ui": {
        "ribbon_style": DEFAULT_RIBBON_STYLE,
        "toolbar_visible": True,
        "dock_visible": True,
    },
    "mqtt": {
        "enabled": True,
        "auto_start": True,
        "host": "127.0.0.1",
        "port": 1883,
        "bind_interface": "Localhost (127.0.0.1)",
        "custom_ip": "",
    },
    "modules": {
        "enabled_order": ["dashboard", "parts_manager"],
        "disabled": [],
    },
    "module_settings": {},
}


def _merge_with_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge ``raw`` configuration data onto ``DEFAULT_CONFIG``."""
    merged = copy.deepcopy(DEFAULT_CONFIG)
    for section, value in raw.items():
        if isinstance(value, dict) and isinstance(merged.get(section), dict):
            merged[section].update(copy.deepcopy(value))
        else:
            merged[section] = copy.deepcopy(value)
    return merged


class ConfigManager:
    """Manages persistent application configuration stored in ``config.json``."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._explicit_path = config_path
        self._config: dict[str, Any] | None = None

    @property
    def config_path(self) -> Path:
        """Return the resolved path to ``config.json``."""
        if self._explicit_path is not None:
            return self._explicit_path
        return paths.get_config_path()

    def load_config(self) -> dict[str, Any]:
        """Load configuration from disk, generating or falling back to defaults as needed."""
        with self._lock:
            target = self.config_path
            if not target.is_file():
                defaults = copy.deepcopy(DEFAULT_CONFIG)
                self._config = defaults
                self.save_config(defaults)
                return copy.deepcopy(self._config)

            try:
                raw_text = target.read_text(encoding="utf-8")
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    msg = f"Configuration root must be a JSON object: {target}"
                    raise ValueError(msg)
                self._config = _merge_with_defaults(parsed)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                _logger.warning(
                    "Invalid or unreadable config at %s (%s); falling back to defaults.",
                    target,
                    exc,
                )
                self._config = copy.deepcopy(DEFAULT_CONFIG)

            return copy.deepcopy(self._config)

    def save_config(self, config_data: dict[str, Any]) -> bool:
        """Atomically persist ``config_data`` to ``config.json`` via temp-file swap."""
        with self._lock:
            merged = _merge_with_defaults(config_data)
            target = self.config_path
            tmp_path: Path | None = None
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=target.parent,
                    prefix=".config_",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_path = Path(tmp_file.name)
                    json.dump(merged, tmp_file, indent=2, sort_keys=False)
                    tmp_file.write("\n")
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_path, target)
                self._config = merged
                return True
            except OSError as exc:
                _logger.error("Failed to save configuration to %s: %s", target, exc)
                if tmp_path is not None and tmp_path.exists():
                    with contextlib.suppress(OSError):
                        tmp_path.unlink()
                return False

    def get(self, section: str, key: str, default: Any = None) -> Any:
        """Return the value for ``(section, key)`` or ``default`` if absent."""
        with self._lock:
            if self._config is None:
                self.load_config()
            assert self._config is not None
            section_data = self._config.get(section)
            if isinstance(section_data, dict) and key in section_data:
                return copy.deepcopy(section_data[key])
            return default

    def set(self, section: str, key: str, value: Any) -> None:
        """Update an in-memory configuration value under ``(section, key)``."""
        with self._lock:
            if self._config is None:
                self.load_config()
            assert self._config is not None
            section_data = self._config.get(section)
            if not isinstance(section_data, dict):
                section_data = {}
                self._config[section] = section_data
            section_data[key] = copy.deepcopy(value)

    def get_all(self) -> dict[str, Any]:
        """Return a deep copy of the entire active configuration dictionary."""
        with self._lock:
            if self._config is None:
                self.load_config()
            assert self._config is not None
            return copy.deepcopy(self._config)


_config_lock = threading.Lock()
_config_manager_instance: ConfigManager | None = None


def get_config_manager() -> ConfigManager:
    """Return the process-wide thread-safe ``ConfigManager`` singleton."""
    global _config_manager_instance
    with _config_lock:
        if _config_manager_instance is None:
            _config_manager_instance = ConfigManager()
        return _config_manager_instance


def reset_config_manager() -> None:
    """Reset the global ``ConfigManager`` singleton (primarily for testing)."""
    global _config_manager_instance
    with _config_lock:
        _config_manager_instance = None
