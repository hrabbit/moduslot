"""Persistent named configuration profiles with protected built-in Default profile."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from modules.sketcher.config import DEFAULT_SKETCHER_CONFIG
from moduslot.core import paths

PROFILES_FORMAT_VERSION = "1.0"
PROFILES_FILENAME = "sketcher_profiles.json"
DEFAULT_PROFILE_NAME = "Default"


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_profile_settings() -> dict[str, Any]:
    return {k: v for k, v in DEFAULT_SKETCHER_CONFIG.items() if k != "active_profile"}


class SketcherProfileManager:
    """JSON-backed CRUD manager for named Sketcher profiles with protected ``Default``."""

    def __init__(self, storage_path: Path | None = None) -> None:
        self._path = (
            Path(storage_path)
            if storage_path is not None
            else (paths.get_config_path().parent / PROFILES_FILENAME)
        )
        self._profiles: dict[str, dict[str, Any]] = {}
        self._load()

    @property
    def storage_path(self) -> Path:
        """Return the JSON file path backing this profile manager."""
        return self._path

    @staticmethod
    def is_protected(name: str) -> bool:
        """Return True if ``name`` refers to the built-in protected ``Default`` profile."""
        return name.strip().lower() == DEFAULT_PROFILE_NAME.lower()

    def _load(self) -> None:
        if not self._path.exists():
            self._profiles = {}
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._profiles = {}
            return
        profiles = raw.get("profiles") if isinstance(raw, dict) else None
        if not isinstance(profiles, dict):
            self._profiles = {}
            return
        cleaned: dict[str, dict[str, Any]] = {}
        for name, entry in profiles.items():
            if (
                isinstance(name, str)
                and name.strip()
                and not self.is_protected(name)
                and isinstance(entry, dict)
            ):
                settings = entry.get("settings")
                if isinstance(settings, dict):
                    cleaned[name.strip()] = {
                        "updated_at": str(entry.get("updated_at") or _utc_now_iso()),
                        "settings": copy.deepcopy(settings),
                    }
        self._profiles = cleaned

    def _persist(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format_version": PROFILES_FORMAT_VERSION,
            "profiles": self._profiles,
        }
        serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self._path.parent),
            prefix=".sketcher_profiles_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
            os.replace(tmp_name, self._path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def list_profiles(self) -> list[str]:
        """Return ``['Default']`` followed alphabetically by all saved user profile names."""
        return [DEFAULT_PROFILE_NAME, *sorted(self._profiles.keys(), key=str.lower)]

    def get_profile(self, name: str) -> dict[str, Any] | None:
        """Return a deep copy of the ``settings`` dict for ``name``, or ``None``."""
        key = name.strip()
        if self.is_protected(key):
            return _default_profile_settings()
        entry = self._profiles.get(key)
        if entry is None:
            return None
        return copy.deepcopy(entry["settings"])

    def get_updated_at(self, name: str) -> str | None:
        """Return the ISO-8601 UTC timestamp for a saved user profile, or ``None``."""
        entry = self._profiles.get(name.strip())
        return str(entry["updated_at"]) if entry is not None else None

    def save_profile(
        self,
        name: str,
        settings: dict[str, Any],
        *,
        overwrite: bool = False,
    ) -> None:
        """Save ``settings`` under ``name`` (atomic write); rejects ``Default``."""
        clean = name.strip()
        if not clean:
            msg = "Profile name must not be empty."
            raise ValueError(msg)
        if self.is_protected(clean):
            msg = "Cannot overwrite or save over the built-in Default profile."
            raise ValueError(msg)
        if clean in self._profiles and not overwrite:
            msg = f"Profile '{clean}' already exists."
            raise FileExistsError(msg)
        self._profiles[clean] = {
            "updated_at": _utc_now_iso(),
            "settings": copy.deepcopy(settings),
        }
        self._persist()

    def update_profile(self, name: str, settings: dict[str, Any]) -> None:
        """Update an existing user profile in-place; rejects ``Default``."""
        clean = name.strip()
        if self.is_protected(clean):
            msg = "Cannot update the built-in Default profile. Use Save As to clone it."
            raise ValueError(msg)
        if clean not in self._profiles:
            msg = f"Profile '{clean}' does not exist."
            raise KeyError(msg)
        self._profiles[clean] = {
            "updated_at": _utc_now_iso(),
            "settings": copy.deepcopy(settings),
        }
        self._persist()

    def delete_profile(self, name: str) -> bool:
        """Delete a saved user profile and persist; rejects ``Default``."""
        clean = name.strip()
        if self.is_protected(clean):
            msg = "Cannot delete the built-in Default profile."
            raise ValueError(msg)
        if clean not in self._profiles:
            return False
        del self._profiles[clean]
        self._persist()
        return True
