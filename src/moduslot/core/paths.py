"""Cross-platform runtime path resolution, env overrides, and legacy migration."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

_logger = logging.getLogger("moduslot.core.paths")

_runtime_root_override: Path | None = None

DEFAULT_RUNTIME_DIR_NAME = ".moduslot"
LEGACY_RUNTIME_DIR_NAME = ".slotforge"

ENV_HOME = "MODUSLOT_HOME"
LEGACY_ENV_HOME = "SLOTFORGE_HOME"
ENV_CONFIG = "MODUSLOT_CONFIG"
LEGACY_ENV_CONFIG = "SLOTFORGE_CONFIG"
ENV_DEBUG = "MODUSLOT_DEBUG"
LEGACY_ENV_DEBUG = "SLOTFORGE_DEBUG"
ENV_HEADLESS = "MODUSLOT_HEADLESS"
LEGACY_ENV_HEADLESS = "SLOTFORGE_HEADLESS"

_TRUTHY_VALUES: frozenset[str] = frozenset({"1", "true", "yes", "on"})


def get_env(primary: str, legacy: str | None = None) -> str | None:
    """Resolve ``primary`` env var, falling back to ``legacy`` when unset or blank."""
    val = os.environ.get(primary)
    if val is not None and val.strip():
        return val.strip()
    if legacy is not None:
        legacy_val = os.environ.get(legacy)
        if legacy_val is not None and legacy_val.strip():
            return legacy_val.strip()
    return None


def is_env_truthy(primary: str, legacy: str | None = None) -> bool:
    """Return True if ``primary`` (or fallback ``legacy``) env var is set to a truthy value."""
    val = get_env(primary, legacy)
    return val is not None and val.lower() in _TRUTHY_VALUES


def set_runtime_root(custom_path: Path | None) -> Path:
    """Configure or reset the active ModuSlot runtime root directory.

    Passing ``None`` clears any override and reverts to ``MODUSLOT_HOME`` (or
    legacy ``SLOTFORGE_HOME``) or ``Path.home() / ".moduslot"``.
    """
    global _runtime_root_override
    if custom_path is None:
        _runtime_root_override = None
    else:
        _runtime_root_override = Path(custom_path).expanduser().resolve()
    return get_runtime_root()


def get_runtime_root() -> Path:
    """Return the active ModuSlot runtime root directory."""
    if _runtime_root_override is not None:
        return _runtime_root_override
    env_home = get_env(ENV_HOME, LEGACY_ENV_HOME)
    if env_home is not None:
        return Path(env_home).expanduser().resolve()
    return Path.home() / DEFAULT_RUNTIME_DIR_NAME


def get_user_dir() -> Path:
    """Alias for ``get_runtime_root()`` returning the user ModuSlot directory."""
    return get_runtime_root()


def get_venv_dir() -> Path:
    """Return the directory for the runtime plugin virtual environment."""
    return get_runtime_root() / "venv"


def get_config_path() -> Path:
    """Return the path to the global ``config.json`` file."""
    env_config = get_env(ENV_CONFIG, LEGACY_ENV_CONFIG)
    if env_config is not None and _runtime_root_override is None:
        return Path(env_config).expanduser().resolve()
    return get_runtime_root() / "config.json"


def get_data_dir() -> Path:
    """Return the directory for isolated per-module SQLite databases."""
    return get_runtime_root() / "data"


def get_documents_dir() -> Path:
    """Return the directory for user project workspaces and documents."""
    return get_runtime_root() / "documents"


def get_exports_dir() -> Path:
    """Return ``~/.moduslot/exports/``, creating it if missing."""
    exports_dir = get_runtime_root() / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    return exports_dir


def get_catalog_dir() -> Path:
    """Return the user catalog overlay root directory (``~/.moduslot/catalog/``)."""
    return get_user_dir() / "catalog"


def get_spaces_dir() -> Path:
    """Return ``~/.moduslot/documents/spaces/``, creating it if missing."""
    spaces_dir = get_documents_dir() / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    return spaces_dir


def get_tracks_dir() -> Path:
    """Return ``~/.moduslot/documents/tracks/``, creating it if missing."""
    tracks_dir = get_documents_dir() / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)
    return tracks_dir


def get_modules_dir() -> Path:
    """Return the directory for user-installed ModuSlot modules."""
    return get_runtime_root() / "modules"


def get_bundled_modules_dir() -> Path:
    """Return the workspace directory containing bundled ModuSlot modules."""
    return Path(__file__).resolve().parents[3] / "modules"


def get_languages_dir() -> Path:
    """Return the directory for user translation overrides."""
    return get_runtime_root() / "languages"


def get_themes_dir() -> Path:
    """Return the directory for custom QSS theme definitions."""
    return get_runtime_root() / "themes"


def get_logs_dir() -> Path:
    """Return the directory for rotating application logs."""
    return get_runtime_root() / "logs"


def get_module_db_path(module_id: str) -> Path:
    """Return the isolated SQLite database path for ``module_id``."""
    cleaned = module_id.strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or cleaned in {".", ".."}:
        msg = f"Invalid module_id for database path: {module_id!r}"
        raise ValueError(msg)
    return get_data_dir() / f"{cleaned}.db"


def migrate_legacy_runtime_dir(
    *,
    target_root: Path | None = None,
    legacy_root: Path | None = None,
) -> bool:
    """Copy legacy ``~/.slotforge`` config and documents into ``~/.moduslot`` when absent.

    Non-destructive: leaves the legacy directory untouched on disk.
    """
    if target_root is None:
        if _runtime_root_override is not None or get_env(ENV_HOME, LEGACY_ENV_HOME) is not None:
            return False
        target = Path.home() / DEFAULT_RUNTIME_DIR_NAME
    else:
        target = Path(target_root)

    legacy = Path(legacy_root) if legacy_root is not None else Path.home() / LEGACY_RUNTIME_DIR_NAME

    if target.exists() or not legacy.is_dir():
        return False

    target.mkdir(parents=True, exist_ok=True)

    legacy_config = legacy / "config.json"
    if legacy_config.is_file():
        shutil.copy2(legacy_config, target / "config.json")

    # Migrate nested documents/{spaces,tracks} as well as any legacy top-level spaces/ or tracks/
    folder_mappings: tuple[tuple[Path, Path], ...] = (
        (legacy / "documents" / "spaces", target / "documents" / "spaces"),
        (legacy / "documents" / "tracks", target / "documents" / "tracks"),
        (legacy / "spaces", target / "documents" / "spaces"),
        (legacy / "tracks", target / "documents" / "tracks"),
        (legacy / "catalog", target / "catalog"),
        (legacy / "data", target / "data"),
        (legacy / "themes", target / "themes"),
        (legacy / "languages", target / "languages"),
        (legacy / "modules", target / "modules"),
    )
    for src_dir, dst_dir in folder_mappings:
        if src_dir.is_dir():
            shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)

    _logger.info("[Core] Migrated legacy SlotForge configuration from ~/.slotforge to ~/.moduslot")
    return True


def ensure_runtime_directories() -> None:
    """Ensure the active runtime root and all standard subdirectories exist."""
    migrate_legacy_runtime_dir()
    directories = (
        get_runtime_root(),
        get_data_dir(),
        get_documents_dir(),
        get_spaces_dir(),
        get_tracks_dir(),
        get_exports_dir(),
        get_modules_dir(),
        get_languages_dir(),
        get_themes_dir(),
        get_logs_dir(),
    )
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
