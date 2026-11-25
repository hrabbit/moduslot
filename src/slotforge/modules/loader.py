"""Dynamic module discovery, dependency resolution, and QThread lifecycle loader."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from slotforge.core import paths
from slotforge.core.i18n import I18nManager, get_i18n
from slotforge.core.logger import get_logger
from slotforge.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from slotforge.services.db import DatabaseManager, get_db_manager
from slotforge.services.event_bus import EventBus, get_event_bus

_logger = get_logger("modules.loader")

MANIFEST_FILENAME = "module.json"
BUNDLED_MODULES_DIR = Path(__file__).resolve().parent / "bundled"
_DEP_PATTERN = re.compile(r"^([A-Za-z0-9_.-]+)\s*(?:(>=|<=|==|!=|>|<)\s*([0-9]+(?:\.[0-9]+)*))?$")


@dataclass(slots=True)
class _DiscoveredEntry:
    metadata: ModuleMetadata
    directory: Path
    entry_file: Path
    class_name: str


@dataclass(slots=True)
class _LoadedEntry:
    module: BaseModule
    engine: BaseEngine
    view: BaseView
    thread: QThread


def _parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a dot-separated numeric SemVer string into an integer tuple."""
    parts = version_str.strip().split(".")
    if not parts or not all(part.isdigit() for part in parts):
        msg = f"Invalid SemVer version string: {version_str!r}"
        raise ValueError(msg)
    return tuple(int(part) for part in parts)


def _version_satisfies(actual: str, operator: str, expected: str) -> bool:
    """Evaluate a simple SemVer comparison."""
    lhs = _parse_version(actual)
    rhs = _parse_version(expected)
    max_len = max(len(lhs), len(rhs))
    lhs_padded = lhs + (0,) * (max_len - len(lhs))
    rhs_padded = rhs + (0,) * (max_len - len(rhs))

    comparisons = {
        "==": lhs_padded == rhs_padded,
        "!=": lhs_padded != rhs_padded,
        ">=": lhs_padded >= rhs_padded,
        "<=": lhs_padded <= rhs_padded,
        ">": lhs_padded > rhs_padded,
        "<": lhs_padded < rhs_padded,
    }
    return comparisons[operator]


def _parse_dependency(spec: str) -> tuple[str, str | None, str | None]:
    """Parse ``'mod_id'`` or ``'mod_id>=1.0.0'`` into ``(module_id, operator, version)``."""
    match = _DEP_PATTERN.match(spec.strip())
    if match is None:
        msg = f"Invalid dependency specifier: {spec!r}"
        raise ValueError(msg)
    return match.group(1), match.group(2), match.group(3)


def _resolve_entry_point(module_dir: Path, entry_point: str) -> tuple[Path, str]:
    """Resolve ``'rel_module:ClassName'`` inside ``module_dir`` to ``(file_path, class_name)``."""
    if ":" not in entry_point:
        msg = f"Invalid entry_point {entry_point!r}; expected 'module:ClassName'."
        raise ValueError(msg)

    rel_module, class_name = (part.strip() for part in entry_point.split(":", maxsplit=1))
    if not rel_module or not class_name:
        msg = f"Invalid entry_point {entry_point!r}; module and class name are required."
        raise ValueError(msg)

    rel_parts = rel_module.split(".")
    candidate_file = module_dir.joinpath(*rel_parts).with_suffix(".py")
    if candidate_file.is_file():
        return candidate_file, class_name

    candidate_pkg = module_dir.joinpath(*rel_parts) / "__init__.py"
    if candidate_pkg.is_file():
        return candidate_pkg, class_name

    msg = f"Entry point file not found for {entry_point!r} in {module_dir}"
    raise FileNotFoundError(msg)


class ModuleManager(QObject):
    """Discovers, validates, resolves, and manages the lifecycle of SlotForge modules."""

    module_discovered = Signal(str)
    module_loaded = Signal(str)
    module_unloaded = Signal(str)
    module_error = Signal(str, str)

    def __init__(
        self,
        event_bus: EventBus | None = None,
        db_manager: DatabaseManager | None = None,
        i18n: I18nManager | None = None,
        search_dirs: list[Path] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._custom_search_dirs = search_dirs
        self._discovered: dict[str, _DiscoveredEntry] = {}
        self._loaded: dict[str, _LoadedEntry] = {}

    def _get_search_dirs(self) -> list[Path]:
        if self._custom_search_dirs is not None:
            return list(self._custom_search_dirs)
        return [BUNDLED_MODULES_DIR, paths.get_modules_dir()]

    def discover_modules(self) -> list[ModuleMetadata]:
        """Scan configured module directories for valid ``module.json`` manifests."""
        self._discovered.clear()
        discovered_list: list[ModuleMetadata] = []

        for base_dir in self._get_search_dirs():
            if not base_dir.is_dir():
                continue
            for module_dir in sorted(base_dir.iterdir()):
                if not module_dir.is_dir():
                    continue
                manifest_path = module_dir / MANIFEST_FILENAME
                if not manifest_path.is_file():
                    continue

                entry = self._parse_manifest(module_dir, manifest_path)
                if entry is not None:
                    self._discovered[entry.metadata.id] = entry
                    discovered_list.append(entry.metadata)
                    self.module_discovered.emit(entry.metadata.id)

        return discovered_list

    def _parse_manifest(self, module_dir: Path, manifest_path: Path) -> _DiscoveredEntry | None:
        fallback_id = module_dir.name
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                msg = f"Manifest must be a JSON object: {manifest_path}"
                raise ValueError(msg)

            module_id = str(raw.get("id", "")).strip()
            fallback_id = module_id or fallback_id
            raw_deps = raw.get("dependencies", [])
            if not isinstance(raw_deps, list) or not all(isinstance(d, str) for d in raw_deps):
                msg = "Manifest 'dependencies' must be a list of strings."
                raise ValueError(msg)

            entry_point = str(raw.get("entry_point", "")).strip()
            entry_file, class_name = _resolve_entry_point(module_dir, entry_point)

            metadata = ModuleMetadata(
                id=module_id,
                name=str(raw.get("name", "")),
                version=str(raw.get("version", "")),
                description=str(raw.get("description", "")),
                author=str(raw.get("author", "")),
                icon=str(raw.get("icon", "")),
                entry_point=entry_point,
                dependencies=list(raw_deps),
            )
            _parse_version(metadata.version)
            return _DiscoveredEntry(
                metadata=metadata,
                directory=module_dir,
                entry_file=entry_file,
                class_name=class_name,
            )
        except Exception as exc:
            _logger.warning("Skipping invalid module at %s: %s", module_dir, exc)
            self.module_error.emit(fallback_id, str(exc))
            return None

    def resolve_load_order(self, module_ids: list[str] | None = None) -> list[str]:
        """Topologically sort ``module_ids`` (or all discovered modules) validating dependencies."""
        targets = list(self._discovered.keys()) if module_ids is None else list(module_ids)
        order: list[str] = []
        state: dict[str, int] = {}  # 1 = visiting, 2 = visited

        def visit(mod_id: str) -> None:
            current = state.get(mod_id, 0)
            if current == 2:
                return
            if current == 1:
                msg = f"Circular dependency detected involving module {mod_id!r}."
                raise ValueError(msg)

            entry = self._discovered.get(mod_id)
            if entry is None:
                msg = f"Module {mod_id!r} has not been discovered."
                raise ValueError(msg)

            state[mod_id] = 1
            for dep_spec in entry.metadata.dependencies:
                dep_id, operator, expected_ver = _parse_dependency(dep_spec)
                dep_entry = self._discovered.get(dep_id)
                if dep_entry is None:
                    msg = f"Missing required dependency {dep_id!r} for module {mod_id!r}."
                    raise ValueError(msg)
                if (
                    operator is not None
                    and expected_ver is not None
                    and not _version_satisfies(dep_entry.metadata.version, operator, expected_ver)
                ):
                    msg = (
                        f"Dependency {dep_id!r} version {dep_entry.metadata.version} "
                        f"does not satisfy {dep_spec!r} required by {mod_id!r}."
                    )
                    raise ValueError(msg)
                visit(dep_id)

            state[mod_id] = 2
            order.append(mod_id)

        for target in targets:
            visit(target)

        return order

    def _register_module_i18n(self, entry: _DiscoveredEntry) -> None:
        i18n_dir = entry.directory / "i18n"
        if not i18n_dir.is_dir():
            return
        for lang_file in sorted(i18n_dir.glob("*.json")):
            if lang_file.is_file():
                self._i18n.register_module_dictionary(
                    entry.metadata.id,
                    lang_file.stem,
                    lang_file,
                )

    def _instantiate_module(self, entry: _DiscoveredEntry) -> BaseModule:
        synthetic_name = f"slotforge_ext_{entry.metadata.id}_{entry.entry_file.stem}"
        spec = importlib.util.spec_from_file_location(synthetic_name, entry.entry_file)
        if spec is None or spec.loader is None:
            msg = f"Unable to create import spec for {entry.entry_file}"
            raise ImportError(msg)

        py_module = importlib.util.module_from_spec(spec)
        sys.modules[synthetic_name] = py_module
        spec.loader.exec_module(py_module)

        module_cls = getattr(py_module, entry.class_name, None)
        if not isinstance(module_cls, type) or not issubclass(module_cls, BaseModule):
            msg = f"Entry point {entry.class_name!r} is not a BaseModule subclass."
            raise TypeError(msg)

        return module_cls(entry.metadata)

    def load_module(self, module_id: str) -> bool:
        """Resolve dependencies, dynamically load ``module_id``, and start its worker thread."""
        if module_id in self._loaded:
            return True

        try:
            load_chain = self.resolve_load_order([module_id])
        except ValueError as exc:
            _logger.error("Dependency resolution failed for %r: %s", module_id, exc)
            self.module_error.emit(module_id, str(exc))
            return False

        for dep_id in load_chain:
            if dep_id == module_id:
                continue
            if dep_id not in self._loaded and not self._load_single(dep_id):
                msg = f"Failed to load dependency {dep_id!r} for module {module_id!r}."
                self.module_error.emit(module_id, msg)
                return False

        return self._load_single(module_id)

    def _load_single(self, module_id: str) -> bool:
        entry = self._discovered[module_id]
        thread: QThread | None = None
        engine: BaseEngine | None = None
        try:
            module = self._instantiate_module(entry)
            self._register_module_i18n(entry)

            db_conn = self._db_manager.get_connection(module_id)
            engine = module.create_engine()
            engine.initialize(db_conn=db_conn, event_bus=self._event_bus)

            thread = QThread()
            engine.moveToThread(thread)
            thread.started.connect(engine.start)

            view = module.create_view(engine)
            module._engine = engine
            module._view = view
            module.state = ModuleState.ENABLED

            thread.start()
            self._loaded[module_id] = _LoadedEntry(
                module=module,
                engine=engine,
                view=view,
                thread=thread,
            )
            self.module_loaded.emit(module_id)
            return True
        except Exception as exc:
            _logger.error("Failed to load module %r: %s", module_id, exc)
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(2000)
            if engine is not None:
                engine.teardown()
            self.module_error.emit(module_id, str(exc))
            return False

    def unload_module(self, module_id: str) -> bool:
        """Cleanly stop the worker thread and unload ``module_id``."""
        loaded = self._loaded.pop(module_id, None)
        if loaded is None:
            return False

        if loaded.engine.is_running:
            loaded.engine.stop()

        loaded.thread.quit()
        loaded.thread.wait(2000)
        loaded.engine.teardown()
        loaded.module.state = ModuleState.UNLOADED
        self.module_unloaded.emit(module_id)
        return True

    def get_module(self, module_id: str) -> BaseModule | None:
        """Return the loaded ``BaseModule`` for ``module_id``, or ``None``."""
        loaded = self._loaded.get(module_id)
        return loaded.module if loaded is not None else None

    def get_view(self, module_id: str) -> BaseView | None:
        """Return the loaded ``BaseView`` for ``module_id``, or ``None``."""
        loaded = self._loaded.get(module_id)
        return loaded.view if loaded is not None else None

    def get_engine(self, module_id: str) -> BaseEngine | None:
        """Return the loaded ``BaseEngine`` for ``module_id``, or ``None``."""
        loaded = self._loaded.get(module_id)
        return loaded.engine if loaded is not None else None

    def get_all_modules(self) -> dict[str, BaseModule]:
        """Return a mapping of all currently loaded module IDs to their ``BaseModule``."""
        return {mod_id: entry.module for mod_id, entry in self._loaded.items()}

    def get_discovered_modules(self) -> dict[str, ModuleMetadata]:
        """Return a mapping of all discovered module IDs to their ``ModuleMetadata``."""
        return {mod_id: entry.metadata for mod_id, entry in self._discovered.items()}

    def teardown_all(self) -> None:
        """Unload all active modules in reverse load order."""
        for module_id in list(reversed(list(self._loaded.keys()))):
            self.unload_module(module_id)


_manager_lock = threading.Lock()
_module_manager_instance: ModuleManager | None = None


def get_module_manager() -> ModuleManager:
    """Return the process-wide ``ModuleManager`` singleton."""
    global _module_manager_instance
    with _manager_lock:
        if _module_manager_instance is None:
            _module_manager_instance = ModuleManager()
        return _module_manager_instance


def reset_module_manager() -> None:
    """Tear down and reset the global ``ModuleManager`` singleton."""
    global _module_manager_instance
    with _manager_lock:
        if _module_manager_instance is not None:
            _module_manager_instance.teardown_all()
            _module_manager_instance = None
