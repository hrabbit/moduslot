"""Recent track document history persistence for Track Designer."""

from __future__ import annotations

from pathlib import Path

from slotforge.core.config import ConfigManager, get_config_manager

RECENT_TRACKS_CONFIG_SECTION = "track_designer"
RECENT_TRACKS_CONFIG_KEY = "recent_tracks"
DEFAULT_MAX_RECENT_TRACKS = 8


def _normalize_path_str(file_path: Path | str) -> str:
    """Resolve ``file_path`` to an absolute, canonical path string."""
    return str(Path(file_path).resolve())


class RecentTracksManager:
    """Manages an MRU list of recently opened or saved track layout files."""

    def __init__(
        self,
        max_entries: int = DEFAULT_MAX_RECENT_TRACKS,
        config_manager: ConfigManager | None = None,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._config_manager = config_manager

    @property
    def max_entries(self) -> int:
        """Return the maximum number of recent track entries retained."""
        return self._max_entries

    def _cfg(self) -> ConfigManager:
        if self._config_manager is not None:
            return self._config_manager
        return get_config_manager()

    def _read_raw_entries(self) -> list[str]:
        cfg = self._cfg()
        section = cfg.get_section(
            RECENT_TRACKS_CONFIG_SECTION,
            defaults={RECENT_TRACKS_CONFIG_KEY: []},
        )
        raw = section.get(RECENT_TRACKS_CONFIG_KEY)
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, str) and item.strip()]

    def _write_raw_entries(self, entries: list[str]) -> None:
        cfg = self._cfg()
        section = cfg.get_section(
            RECENT_TRACKS_CONFIG_SECTION,
            defaults={RECENT_TRACKS_CONFIG_KEY: []},
        )
        section[RECENT_TRACKS_CONFIG_KEY] = list(entries)
        cfg.set_section(RECENT_TRACKS_CONFIG_SECTION, section)
        cfg.save_config(cfg.get_all())

    def get_recent_tracks(self) -> list[Path]:
        """Return existing recent track paths in MRU order, auto-pruning dead entries."""
        raw_entries = self._read_raw_entries()
        existing_paths: list[Path] = []
        pruned_strings: list[str] = []
        seen: set[str] = set()

        for entry in raw_entries:
            candidate = Path(entry)
            if not candidate.is_file():
                continue
            normalized = _normalize_path_str(candidate)
            if normalized in seen:
                continue
            seen.add(normalized)
            existing_paths.append(Path(normalized))
            pruned_strings.append(normalized)
            if len(existing_paths) >= self._max_entries:
                break

        if pruned_strings != raw_entries:
            self._write_raw_entries(pruned_strings)

        return existing_paths

    def add_recent_track(self, file_path: Path | str) -> list[Path]:
        """Prepend ``file_path`` to the MRU recent tracks list and persist."""
        resolved_str = _normalize_path_str(file_path)
        existing = self._read_raw_entries()
        updated = [resolved_str]
        seen: set[str] = {resolved_str}

        for entry in existing:
            normalized = _normalize_path_str(entry)
            if normalized in seen:
                continue
            seen.add(normalized)
            updated.append(normalized)
            if len(updated) >= self._max_entries:
                break

        self._write_raw_entries(updated)
        return [Path(p) for p in updated]

    def remove_recent_track(self, file_path: Path | str) -> None:
        """Remove ``file_path`` from the persisted recent tracks list if present."""
        raw_str = str(file_path)
        resolved_str = _normalize_path_str(file_path)
        existing = self._read_raw_entries()
        filtered = [
            entry
            for entry in existing
            if entry != raw_str and _normalize_path_str(entry) != resolved_str
        ]
        if filtered != existing:
            self._write_raw_entries(filtered)

    def clear_recent_tracks(self) -> None:
        """Clear all persisted recent track entries."""
        self._write_raw_entries([])


def get_recent_tracks(max_entries: int = DEFAULT_MAX_RECENT_TRACKS) -> list[Path]:
    """Return existing recent track document paths in MRU order."""
    return RecentTracksManager(max_entries=max_entries).get_recent_tracks()


def add_recent_track(
    file_path: Path | str,
    max_entries: int = DEFAULT_MAX_RECENT_TRACKS,
) -> list[Path]:
    """Record ``file_path`` at the front of the MRU recent tracks list."""
    return RecentTracksManager(max_entries=max_entries).add_recent_track(file_path)


def remove_recent_track(file_path: Path | str) -> None:
    """Remove a single path from the persisted recent tracks list."""
    RecentTracksManager().remove_recent_track(file_path)


def clear_recent_tracks() -> None:
    """Reset the persisted recent tracks list to empty."""
    RecentTracksManager().clear_recent_tracks()
