"""Standalone third-party ModuSlot module workspace scaffolder."""

from __future__ import annotations

import importlib.resources
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from moduslot.core.logger import get_logger

_logger = get_logger("cli.scaffold")

MODULE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
API_VERSION = "1.0.0"
DEFAULT_MODULE_VERSION = "0.1.0"
DEFAULT_AUTHOR = "Third-Party Developer"
DEFAULT_ICON = "puzzle"
DOCS_PACKAGE = "moduslot.docs"


@dataclass(frozen=True, slots=True)
class ScaffoldResult:
    """Summary of a completed module scaffolding operation."""

    module_id: str
    target_dir: Path
    module_dir: Path
    copied_docs: tuple[str, ...]
    symlink_path: Path | None = None


def validate_module_id(module_id: str) -> str:
    """Validate that ``module_id`` is lowercase ``snake_case`` (``^[a-z][a-z0-9_]*$``)."""
    cleaned = module_id.strip()
    if not MODULE_ID_PATTERN.match(cleaned):
        msg = (
            f"Invalid module_id {module_id!r}: must be lowercase snake_case "
            "matching '^[a-z][a-z0-9_]*$' (e.g. 'lap_analytics')."
        )
        raise ValueError(msg)
    return cleaned


def derive_class_prefix(module_id: str) -> str:
    """Convert a ``snake_case`` module identifier into a ``PascalCase`` class prefix."""
    validated = validate_module_id(module_id)
    return "".join(part.capitalize() for part in validated.split("_") if part)


def derive_display_name(module_id: str) -> str:
    """Convert a ``snake_case`` module identifier into a human-readable title."""
    validated = validate_module_id(module_id)
    return " ".join(part.capitalize() for part in validated.split("_") if part)


def _repo_docs_dir() -> Path:
    """Return the repository-level ``docs/`` fallback directory for source checkouts."""
    return Path(__file__).resolve().parents[3] / "docs"


SDK_DOC_FILENAMES: tuple[str, ...] = (
    "ModuSlot_Module_Developer_Handbook.md",
    "ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md",
    "ModuSlot_IO_Discovery_Contract.md",
)


def _copy_reference_docs(docs_dir: Path) -> list[str]:
    """Copy allowlisted SDK markdown docs from root ``docs/`` first, with resource fallback."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    allowed = set(SDK_DOC_FILENAMES)

    repo_docs = _repo_docs_dir()
    if repo_docs.is_dir():
        for doc_name in sorted(SDK_DOC_FILENAMES):
            md_file = repo_docs / doc_name
            if md_file.is_file():
                shutil.copy2(md_file, docs_dir / md_file.name)
                copied.append(md_file.name)

    if not copied:
        try:
            pkg_docs = importlib.resources.files(DOCS_PACKAGE)
            md_entries = sorted(
                (
                    entry
                    for entry in pkg_docs.iterdir()
                    if entry.is_file() and entry.name in allowed
                ),
                key=lambda item: item.name,
            )
            for entry in md_entries:
                dest = docs_dir / entry.name
                dest.write_bytes(entry.read_bytes())
                copied.append(entry.name)
        except (ModuleNotFoundError, FileNotFoundError, NotADirectoryError, OSError) as exc:
            _logger.debug("Could not read bundled docs from %s: %s", DOCS_PACKAGE, exc)

    if not copied:
        _logger.warning(
            "No ModuSlot SDK markdown documentation found in '%s' or '%s'; "
            "writing docs/README.md stub.",
            repo_docs,
            DOCS_PACKAGE,
        )
        stub = (
            "# ModuSlot Module Documentation\n\n"
            "ModuSlot SDK documentation files were not found in this installation.\n"
            "Copy `ModuSlot_Module_Developer_Handbook.md`,\n"
            "`ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md`, and\n"
            "`ModuSlot_IO_Discovery_Contract.md` from the main ModuSlot repository's "
            "`docs/` folder into this directory.\n"
        )
        (docs_dir / "README.md").write_text(stub, encoding="utf-8")

    return copied


def _render_manifest(
    *,
    module_id: str,
    display_name: str,
    class_prefix: str,
    description: str,
    author: str,
    icon: str,
    has_view: bool,
    url: str | None,
    update_url: str | None,
) -> str:
    """Render ``<module_id>/module.json`` conforming to Module API v1.0.0."""
    manifest: dict[str, Any] = {
        "id": module_id,
        "name": display_name,
        "version": DEFAULT_MODULE_VERSION,
        "api_version": API_VERSION,
        "description": description,
        "author": author,
    }
    if url:
        manifest["url"] = url
    if update_url:
        manifest["update_url"] = update_url
    manifest.update(
        {
            "icon": icon,
            "entry_point": f"{module_id}.module:{class_prefix}Module",
            "has_view": has_view,
            "dependencies": {},
            "soft_dependencies": {},
            "service_dependencies": [],
            "python_dependencies": [],
        }
    )
    return json.dumps(manifest, indent=2) + "\n"


def _render_module_py(
    *,
    module_id: str,
    display_name: str,
    class_prefix: str,
    has_view: bool,
) -> str:
    """Render ``<module_id>/module.py`` implementing the ModuSlot BaseModule contract."""
    view_class_block = ""
    create_view_body = "        del engine\n        return None"
    base_imports = "BaseEngine, BaseModule, BaseView, ModuleMetadata"
    if has_view:
        view_class_block = f'''

class {class_prefix}View(BaseView):
    """Primary visual workspace canvas for the {display_name} module."""

    def __init__(
        self,
        engine: BaseEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        layout = QVBoxLayout(self)
        title_text = get_i18n().t(
            "{module_id}.title",
            default="{display_name}",
        )
        title = QLabel(title_text, self)
        layout.addWidget(title)
'''
        create_view_body = f"        return {class_prefix}View(engine=engine)"

    return f'''"""ModuSlot module implementation for {display_name}."""

from __future__ import annotations

from pathlib import Path

from moduslot.core.i18n import get_i18n
from moduslot.modules.base import {base_imports}
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class {class_prefix}Engine(BaseEngine):
    """Decoupled background computation engine for {display_name}."""


class {class_prefix}PreferencesWidget(QWidget):
    """Per-open preferences panel for {display_name}."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        settings_label = get_i18n().t(
            "{module_id}.settings_title",
            default="{display_name} settings",
        )
        layout.addWidget(QLabel(settings_label, self))

    def save_settings(self) -> None:
        """Persist modified preferences when the user confirms the dialog."""
{view_class_block}

class {class_prefix}Module(BaseModule):
    """Loadable ModuSlot microkernel module for {display_name}."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)

    def get_id(self) -> str:
        """Return the module identifier."""
        return self.metadata.id

    def create_engine(self) -> BaseEngine:
        """Create the decoupled background engine."""
        return {class_prefix}Engine()

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Create the main workspace view, or ``None`` for headless modules."""
{create_view_body}

    def get_engine(self) -> BaseEngine | None:
        """Return the active engine instance."""
        return self._engine

    def get_view(self) -> BaseView | None:
        """Return the active view instance, or ``None`` if headless."""
        return self._view

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Initialize the engine, apply SQLite migrations, and build the view."""
        super().initialize(event_bus, db_manager)
        migrations_dir = Path(__file__).resolve().parent / "migrations"
        if migrations_dir.is_dir():
            scripts = [
                sql_file.read_text(encoding="utf-8")
                for sql_file in sorted(migrations_dir.glob("*.sql"))
                if sql_file.is_file()
            ]
            if scripts:
                db_manager.run_migrations(self.metadata.id, scripts)

    def deactivate(self) -> None:
        """Deactivate the module and release runtime resources."""
        self.teardown()

    def teardown(self) -> None:
        """Halt background execution and release widget references."""
        super().teardown()

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return ``(title, widget)`` for the shell's right properties dock."""
        dock_title = get_i18n().t(
            "{module_id}.dock_title",
            default="{display_name} Properties",
        )
        return (dock_title, None)

    def get_preferences_widget(self, parent: QWidget | None = None) -> QWidget:
        """Return a fresh preferences widget instance on every call."""
        return {class_prefix}PreferencesWidget(parent=parent)

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Return optional top-level menu actions."""
        return {{}}

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return optional status bar widgets."""
        return []

    def is_dirty(self) -> bool:
        """Return True if the module has unsaved document changes."""
        return super().is_dirty()

    def prompt_save_dialog(self) -> bool:
        """Prompt to save unsaved changes; return True when safe to proceed."""
        return super().prompt_save_dialog()
'''


def _render_migration_sql(module_id: str) -> str:
    """Render starter SQLite migration script."""
    return (
        f"CREATE TABLE IF NOT EXISTS {module_id}_records (\n"
        "    id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
        "    name TEXT NOT NULL,\n"
        "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP\n"
        ");\n"
    )


def _render_en_i18n(module_id: str, display_name: str) -> str:
    """Render starter English translation dictionary."""
    data = {
        f"{module_id}.title": display_name,
        f"{module_id}.dock_title": f"{display_name} Properties",
        f"{module_id}.settings_title": f"{display_name} settings",
    }
    return json.dumps(data, indent=2) + "\n"


def _render_pyproject(module_id: str, description: str) -> str:
    """Render ``pyproject.toml`` for the standalone plugin repository."""
    slug = module_id.replace("_", "-")
    escaped_desc = description.replace('"', '\\"')
    return (
        "[project]\n"
        f'name = "moduslot-{slug}"\n'
        f'version = "{DEFAULT_MODULE_VERSION}"\n'
        f'description = "{escaped_desc}"\n'
        'requires-python = ">=3.11"\n'
        "dependencies = []\n\n"
        "[project.optional-dependencies]\n"
        'dev = ["pytest>=8.0", "pytest-qt>=4.4", "pytest-cov>=5.0", "ruff>=0.6"]\n\n'
        "[tool.ruff]\n"
        "line-length = 100\n"
        'target-version = "py311"\n\n'
        "[tool.ruff.lint]\n"
        'select = ["E", "F", "I", "W"]\n\n'
        "[tool.ruff.lint.isort]\n"
        f'known-first-party = ["{module_id}"]\n\n'
        "[tool.pytest.ini_options]\n"
        'testpaths = ["tests"]\n'
        f'addopts = "--cov={module_id} --cov-report=term-missing --cov-fail-under=90"\n'
    )


def _render_agents_md(module_id: str, display_name: str) -> str:
    """Render scoped ``AGENTS.md`` instructions for AI coding agents."""
    return f"""# {display_name} (`{module_id}`) — Agent Directives

## 1. Required Reading
Before modifying any code, read both bundled reference documents in `docs/`:
- `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md`
- `docs/ModuSlot_Module_Developer_Handbook.md`

## 2. Repository Boundaries & Target API
- Stay strictly inside this standalone plugin repository; never edit installed `moduslot`
  packages in `site-packages`.
- Place module-specific specifications, user manuals, and Help Browser topics in
  `{module_id}/docs/` (via `docs/help.json` or `BaseModule.get_help_topics()`).
- Target **ModuSlot Module API `v1.0.0`** (`api_version = "1.0.0"` in `{module_id}/module.json`).
- Keep `BaseEngine` strictly decoupled from PySide6 widgets; all UI belongs in `BaseView`
  and Qt widgets on the main thread.
- Return a fresh `QWidget` instance on every `get_preferences_widget()` call
  (never cache destroyed Qt widgets).

## 3. Mandatory UI & i18n Standards
- **Sidebar Icon (`module.json`)**: Whenever `"has_view": true`, declare a valid `IconManager`
  `icon` token in `{module_id}/module.json` for the 56px sidebar and Preferences list.
- **Toolbar Icon + Text Parity**: Every `QAction` returned by `get_toolbar_actions()` (and any
  custom toolbar button) must provide **both** an `IconManager` icon **and** a translated text
  label so `ToolButtonIconOnly`, `ToolButtonTextOnly`, and `ToolButtonTextBesideIcon` modes all
  render cleanly.
- **Mandatory `i18n` Language Files**: All user-facing strings (menus, toolbar actions, dock
  panel titles, form labels, buttons, tooltips, dialogs, preferences, status badges, and dynamic
  help topic titles) must be defined in `{module_id}/i18n/en.json` and resolved via
  `get_i18n().t("{module_id}.<key>", default="...")` (or `self.context.i18n.t(...)`)—never
  hardcoded as raw string literals in UI code.

## 4. Test Isolation & Quality Gates
- Isolate all automated tests using `tmp_path` and `monkeypatch`; never read from or write
  to the user's real `~/.moduslot/` directory.
- Before committing any change, all three checks must pass cleanly:
  - `ruff check .`
  - `ruff format --check .`
  - `QT_QPA_PLATFORM=offscreen pytest`
"""


def _render_module_docs_readme(module_id: str, display_name: str) -> str:
    """Render ``<module_id>/docs/README.md`` explaining module-owned documentation."""
    return f"""# {display_name} Documentation

`{module_id}/docs/` is the standard home for module-specific specifications,
user manuals, architecture notes, and file format documentation for `{module_id}`
(mirroring `modules/<module_id>/docs/` in built-in ModuSlot modules).

Host framework reference guides (the ModuSlot Module Developer Handbook and
Third-Party Module SDK & Scaffold Guide) live in `docs/` at the workspace root.
"""


def _render_module_help_json(module_id: str, display_name: str) -> str:
    """Render starter ``<module_id>/docs/help.json`` for ModuSlot Help integration."""
    data = {
        "topics": [
            {
                "id": "overview",
                "title": f"{display_name} Overview",
                "file": "help/overview.md",
                "category": display_name,
                "order": 10,
                "keywords": [module_id, "overview"],
            }
        ]
    }
    return json.dumps(data, indent=2) + "\n"


def _render_module_help_overview(display_name: str, description: str) -> str:
    """Render starter ``<module_id>/docs/help/overview.md``."""
    return f"""# {display_name}

{description}

## Getting Started

Add user-facing guides and reference topics in this folder and register them in
`docs/help.json` (or override `BaseModule.get_help_topics()` in `module.py`).
"""


def _render_readme(display_name: str, description: str) -> str:
    """Render starter ``README.md`` for the plugin repository."""
    return f"""# {display_name}

{description}

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
QT_QPA_PLATFORM=offscreen pytest
ruff check .
ruff format --check .
```

## Documentation

See `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md` and
`docs/ModuSlot_Module_Developer_Handbook.md` for Module API `v1.0.0` guidance.
"""


def _render_gitignore() -> str:
    """Render standard Python/Qt plugin ``.gitignore``."""
    return (
        "__pycache__/\n"
        "*.py[cod]\n"
        ".venv/\n"
        ".pytest_cache/\n"
        ".ruff_cache/\n"
        ".coverage\n"
        "htmlcov/\n"
        "dist/\n"
        "build/\n"
        "*.egg-info/\n"
    )


def _render_contract_tests(
    *,
    module_id: str,
    class_prefix: str,
    has_view: bool,
) -> str:
    """Render ready-to-run ``tests/test_contract.py`` verifying Module API v1.0.0."""
    view_assertion = (
        "        assert mod.get_view() is not None"
        if has_view
        else "        assert mod.get_view() is None"
    )
    return f'''"""Contract tests for the {module_id} ModuSlot module."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

from moduslot.core import paths
from moduslot.modules.base import BaseModule, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from PySide6.QtWidgets import QWidget


def _load_manifest() -> dict[str, object]:
    manifest_path = Path(__file__).resolve().parents[1] / "{module_id}" / "module.json"
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def test_manifest_and_entry_point_valid() -> None:
    """module.json parses cleanly and entry_point resolves to a BaseModule subclass."""
    data = _load_manifest()
    assert data["id"] == "{module_id}"
    assert data["api_version"] == "1.0.0"
    assert data["entry_point"] == "{module_id}.module:{class_prefix}Module"

    module_path, class_name = str(data["entry_point"]).split(":", maxsplit=1)
    py_mod = importlib.import_module(module_path)
    cls = getattr(py_mod, class_name)
    assert isinstance(cls, type)
    assert issubclass(cls, BaseModule)


def test_lifecycle_and_contracts(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Module initializes migrations in tmp_path and satisfies all v1.0.0 contracts."""
    del qtbot
    runtime_root = tmp_path / ".moduslot"
    monkeypatch.setenv(paths.ENV_HOME, str(runtime_root))
    paths.set_runtime_root(runtime_root)
    paths.ensure_runtime_directories()

    data = _load_manifest()
    metadata = ModuleMetadata(
        id=str(data["id"]),
        name=str(data["name"]),
        version=str(data["version"]),
        description=str(data.get("description", "")),
        author=str(data.get("author", "")),
        icon=str(data.get("icon", "")),
        entry_point=str(data["entry_point"]),
        has_view=bool(data.get("has_view", True)),
        api_version=str(data.get("api_version", "1.0.0")),
    )

    from {module_id}.module import {class_prefix}Module

    db_manager = DatabaseManager()
    event_bus = EventBus()
    mod = {class_prefix}Module(metadata)
    try:
        mod.initialize(event_bus=event_bus, db_manager=db_manager)

        assert mod.get_id() == "{module_id}"
        assert mod.get_engine() is not None
{view_assertion}

        conn = db_manager.get_connection("{module_id}")
        tables = {{
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }}
        assert "{module_id}_records" in tables

        dock_title, dock_widget = mod.get_dock_panel()
        assert isinstance(dock_title, str)
        assert dock_widget is None or isinstance(dock_widget, QWidget)

        prefs_a = mod.get_preferences_widget()
        prefs_b = mod.get_preferences_widget()
        assert isinstance(prefs_a, QWidget)
        assert isinstance(prefs_b, QWidget)
        assert prefs_a is not prefs_b
        assert callable(getattr(prefs_a, "save_settings", None))
        prefs_a.save_settings()

        assert isinstance(mod.get_menu_actions(), dict)
        assert isinstance(mod.get_status_bar_widgets(), list)
        assert mod.is_dirty() is False
        assert mod.prompt_save_dialog() is True

        mod.deactivate()
        assert mod.get_engine() is None
        assert mod.get_view() is None
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)
'''


def _create_module_symlink(
    *,
    module_id: str,
    module_dir: Path,
    moduslot_home: Path | None,
    force: bool,
) -> Path:
    """Create ``<moduslot_home>/modules/<module_id>`` symlink pointing to ``module_dir``."""
    base_home = (
        moduslot_home.expanduser() if moduslot_home is not None else Path.home() / ".moduslot"
    )
    modules_dir = base_home / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    link_path = modules_dir / module_id

    if link_path.exists() or link_path.is_symlink():
        if not force:
            msg = (
                f"Symlink target already exists: {link_path}. "
                "Pass --force to replace an existing symlink."
            )
            raise FileExistsError(msg)
        if link_path.is_symlink():
            link_path.unlink()
        else:
            msg = f"Cannot replace non-symlink path at {link_path}."
            raise FileExistsError(msg)

    link_path.symlink_to(module_dir.resolve(), target_is_directory=True)
    return link_path


def scaffold_module(
    module_id: str,
    *,
    target_dir: Path | None = None,
    name: str | None = None,
    author: str | None = None,
    description: str | None = None,
    url: str | None = None,
    update_url: str | None = None,
    icon: str | None = None,
    has_view: bool = True,
    symlink: bool = False,
    moduslot_home: Path | None = None,
    force: bool = False,
) -> Path:
    """Generate a standalone, test-ready third-party ModuSlot module workspace.

    Returns the resolved target workspace directory.
    """
    result = scaffold_module_detailed(
        module_id,
        target_dir=target_dir,
        name=name,
        author=author,
        description=description,
        url=url,
        update_url=update_url,
        icon=icon,
        has_view=has_view,
        symlink=symlink,
        moduslot_home=moduslot_home,
        force=force,
    )
    return result.target_dir


def scaffold_module_detailed(
    module_id: str,
    *,
    target_dir: Path | None = None,
    name: str | None = None,
    author: str | None = None,
    description: str | None = None,
    url: str | None = None,
    update_url: str | None = None,
    icon: str | None = None,
    has_view: bool = True,
    symlink: bool = False,
    moduslot_home: Path | None = None,
    force: bool = False,
) -> ScaffoldResult:
    """Generate a standalone third-party module workspace and return detailed metadata."""
    validated_id = validate_module_id(module_id)
    class_prefix = derive_class_prefix(validated_id)
    display_name = (name.strip() if name else "") or derive_display_name(validated_id)
    resolved_author = (author.strip() if author else "") or DEFAULT_AUTHOR
    resolved_description = (
        description.strip() if description else ""
    ) or f"{display_name} third-party ModuSlot module."
    resolved_icon = (icon.strip() if icon else "") or DEFAULT_ICON
    resolved_url = url.strip() if url and url.strip() else None
    resolved_update_url = update_url.strip() if update_url and update_url.strip() else None

    destination = (
        target_dir.expanduser()
        if target_dir is not None
        else Path.cwd() / f"moduslot-{validated_id.replace('_', '-')}"
    )

    if destination.exists():
        if not destination.is_dir():
            msg = f"Target path exists and is not a directory: {destination}"
            raise FileExistsError(msg)
        if any(destination.iterdir()) and not force:
            msg = (
                f"Target directory {destination} already exists and is not empty. "
                "Pass --force to overwrite."
            )
            raise FileExistsError(msg)

    destination.mkdir(parents=True, exist_ok=True)
    module_dir = destination / validated_id
    module_docs_dir = module_dir / "docs"
    module_help_dir = module_docs_dir / "help"
    migrations_dir = module_dir / "migrations"
    i18n_dir = module_dir / "i18n"
    tests_dir = destination / "tests"
    docs_dir = destination / "docs"

    for directory in (
        module_dir,
        module_docs_dir,
        module_help_dir,
        migrations_dir,
        i18n_dir,
        tests_dir,
        docs_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    copied_docs = _copy_reference_docs(docs_dir)

    (destination / "AGENTS.md").write_text(
        _render_agents_md(validated_id, display_name),
        encoding="utf-8",
    )
    (destination / "README.md").write_text(
        _render_readme(display_name, resolved_description),
        encoding="utf-8",
    )
    (destination / "pyproject.toml").write_text(
        _render_pyproject(validated_id, resolved_description),
        encoding="utf-8",
    )
    (destination / ".gitignore").write_text(_render_gitignore(), encoding="utf-8")

    (module_dir / "__init__.py").write_text(
        f'"""ModuSlot third-party module: {display_name}."""\n',
        encoding="utf-8",
    )
    (module_dir / "module.json").write_text(
        _render_manifest(
            module_id=validated_id,
            display_name=display_name,
            class_prefix=class_prefix,
            description=resolved_description,
            author=resolved_author,
            icon=resolved_icon,
            has_view=has_view,
            url=resolved_url,
            update_url=resolved_update_url,
        ),
        encoding="utf-8",
    )
    (module_dir / "module.py").write_text(
        _render_module_py(
            module_id=validated_id,
            display_name=display_name,
            class_prefix=class_prefix,
            has_view=has_view,
        ),
        encoding="utf-8",
    )
    (module_docs_dir / "README.md").write_text(
        _render_module_docs_readme(validated_id, display_name),
        encoding="utf-8",
    )
    (module_docs_dir / "help.json").write_text(
        _render_module_help_json(validated_id, display_name),
        encoding="utf-8",
    )
    (module_help_dir / "overview.md").write_text(
        _render_module_help_overview(display_name, resolved_description),
        encoding="utf-8",
    )
    (migrations_dir / "001_initial_schema.sql").write_text(
        _render_migration_sql(validated_id),
        encoding="utf-8",
    )
    (i18n_dir / "en.json").write_text(
        _render_en_i18n(validated_id, display_name),
        encoding="utf-8",
    )

    (tests_dir / "__init__.py").write_text("", encoding="utf-8")
    (tests_dir / "test_contract.py").write_text(
        _render_contract_tests(
            module_id=validated_id,
            class_prefix=class_prefix,
            has_view=has_view,
        ),
        encoding="utf-8",
    )

    symlink_path: Path | None = None
    if symlink:
        symlink_path = _create_module_symlink(
            module_id=validated_id,
            module_dir=module_dir,
            moduslot_home=moduslot_home,
            force=force,
        )

    return ScaffoldResult(
        module_id=validated_id,
        target_dir=destination.resolve(),
        module_dir=module_dir.resolve(),
        copied_docs=tuple(copied_docs),
        symlink_path=symlink_path,
    )
