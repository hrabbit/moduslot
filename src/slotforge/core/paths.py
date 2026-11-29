"""Cross-platform runtime path resolution and directory bootstrapping."""

from __future__ import annotations

from pathlib import Path

_runtime_root_override: Path | None = None


def set_runtime_root(custom_path: Path | None) -> Path:
    """Configure or reset the active SlotForge runtime root directory.

    Passing ``None`` clears any override and reverts to ``Path.home() / ".slotforge"``.
    """
    global _runtime_root_override
    if custom_path is None:
        _runtime_root_override = None
    else:
        _runtime_root_override = Path(custom_path).expanduser().resolve()
    return get_runtime_root()


def get_runtime_root() -> Path:
    """Return the active SlotForge runtime root directory."""
    if _runtime_root_override is not None:
        return _runtime_root_override
    return Path.home() / ".slotforge"


def get_user_dir() -> Path:
    """Alias for ``get_runtime_root()`` returning the user SlotForge directory."""
    return get_runtime_root()


def get_venv_dir() -> Path:
    """Return the directory for the runtime plugin virtual environment."""
    return get_runtime_root() / "venv"


def get_config_path() -> Path:
    """Return the path to the global ``config.json`` file."""
    return get_runtime_root() / "config.json"


def get_data_dir() -> Path:
    """Return the directory for isolated per-module SQLite databases."""
    return get_runtime_root() / "data"


def get_documents_dir() -> Path:
    """Return the directory for user project workspaces and documents."""
    return get_runtime_root() / "documents"


def get_catalog_dir() -> Path:
    """Return the user catalog overlay root directory (``~/.slotforge/catalog/``)."""
    return get_user_dir() / "catalog"


def get_spaces_dir() -> Path:
    """Return ``~/.slotforge/documents/spaces/``, creating it if missing."""
    spaces_dir = get_documents_dir() / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    return spaces_dir


def get_tracks_dir() -> Path:
    """Return ``~/.slotforge/documents/tracks/``, creating it if missing."""
    tracks_dir = get_documents_dir() / "tracks"
    tracks_dir.mkdir(parents=True, exist_ok=True)
    return tracks_dir


def get_modules_dir() -> Path:
    """Return the directory for user-installed SlotForge modules."""
    return get_runtime_root() / "modules"


def get_bundled_modules_dir() -> Path:
    """Return the workspace directory containing bundled SlotForge modules."""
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


def ensure_runtime_directories() -> None:
    """Ensure the active runtime root and all standard subdirectories exist."""
    directories = (
        get_runtime_root(),
        get_data_dir(),
        get_documents_dir(),
        get_tracks_dir(),
        get_modules_dir(),
        get_languages_dir(),
        get_themes_dir(),
        get_logs_dir(),
    )
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
