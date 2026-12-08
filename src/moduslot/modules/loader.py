"""Dynamic module discovery, dependency resolution, and QThread lifecycle loader."""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from moduslot.core import paths
from moduslot.core.help import HelpRegistry, get_help_registry
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.logger import get_logger
from moduslot.core.resolver import (
    DependencyResolver,
    normalize_dependency_map,
    parse_version,
    version_satisfies,
)
from moduslot.core.update_checker import sanitize_project_url, sanitize_update_url
from moduslot.core.venv_manager import VenvManager, get_venv_manager
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata, ModuleState
from moduslot.services.db import DatabaseManager, get_db_manager
from moduslot.services.event_bus import EventBus, get_event_bus

_logger = get_logger("modules.loader")

MANIFEST_FILENAME = "module.json"
BUNDLED_MODULES_DIR = Path(__file__).resolve().parent / "bundled"
WORKSPACE_MODULES_DIR = Path(__file__).resolve().parents[3] / "modules"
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
    view: BaseView | None
    thread: QThread


def _parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a dot-separated numeric SemVer string into an integer tuple."""
    return parse_version(version_str)


def _version_satisfies(actual: str, operator: str, expected: str) -> bool:
    """Evaluate a simple SemVer comparison."""
    return version_satisfies(actual, f"{operator}{expected}")


def _parse_dependency(spec: str) -> tuple[str, str | None, str | None]:
    """Parse ``'mod_id'`` or ``'mod_id>=1.0.0'`` into ``(module_id, operator, version)``."""
    match = _DEP_PATTERN.match(spec.strip())
    if match is None:
        msg = f"Invalid dependency specifier: {spec!r}"
        raise ValueError(msg)
    return match.group(1), match.group(2), match.group(3)


def _resolve_entry_point(
    module_dir: Path,
    entry_point: str,
    module_id: str | None = None,
) -> tuple[Path, str]:
    """Resolve an entry point string inside ``module_dir`` to ``(file_path, class_name)``.

    Supports dotted package notation (``'modules.dashboard.module:DashboardModule'``),
    relative module notation (``'dashboard.module:DashboardModule'``,
    ``'module:DashboardModule'``, ``':DashboardModule'``), and direct file notation
    (``'module.py:DashboardModule'``).
    """
    if ":" not in entry_point:
        msg = f"Invalid entry_point {entry_point!r}; expected 'module:ClassName'."
        raise ValueError(msg)

    module_str, class_name = (part.strip() for part in entry_point.split(":", maxsplit=1))
    if not class_name:
        msg = f"Invalid entry_point {entry_point!r}; class name is required."
        raise ValueError(msg)

    mod_id = (module_id or module_dir.name).strip()

    if module_str.endswith(".py"):
        direct_candidate = module_dir / module_str
        if direct_candidate.is_file():
            return direct_candidate, class_name
        msg = f"Entry point file not found for {entry_point!r} in {module_dir}"
        raise FileNotFoundError(msg)

    submodule = module_str
    for prefix in (f"modules.{mod_id}.", f"{mod_id}."):
        if submodule.startswith(prefix):
            submodule = submodule[len(prefix) :]
            break

    candidates: list[Path] = []
    if submodule:
        sub_parts = submodule.split(".")
        candidates.append(module_dir.joinpath(*sub_parts).with_suffix(".py"))
        candidates.append(module_dir.joinpath(*sub_parts) / "__init__.py")
    if module_str and module_str != submodule:
        raw_parts = module_str.split(".")
        candidates.append(module_dir.joinpath(*raw_parts).with_suffix(".py"))
        candidates.append(module_dir.joinpath(*raw_parts) / "__init__.py")
    candidates.append(module_dir / "module.py")
    candidates.append(module_dir / "__init__.py")

    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.is_file():
            return candidate, class_name

    if module_str:
        try:
            spec = importlib.util.find_spec(module_str)
        except (ImportError, ModuleNotFoundError, ValueError):
            spec = None
        if spec is not None and spec.origin is not None:
            origin_path = Path(spec.origin)
            if origin_path.is_file():
                return origin_path, class_name

    msg = f"Entry point file not found for {entry_point!r} in {module_dir}"
    raise FileNotFoundError(msg)


def _is_bundled_dir(module_dir: Path) -> bool:
    """Return True if ``module_dir`` resides inside a bundled modules directory."""
    resolved = module_dir.resolve()
    for bundled_root in (BUNDLED_MODULES_DIR, WORKSPACE_MODULES_DIR):
        try:
            resolved.relative_to(bundled_root.resolve())
            return True
        except ValueError:
            continue
    return False


class ModuleManager(QObject):
    """Discovers, validates, resolves, and manages the lifecycle of ModuSlot modules."""

    module_discovered = Signal(str)
    module_loaded = Signal(str)
    module_unloaded = Signal(str)
    module_state_changed = Signal(str, object)
    module_error = Signal(str, str)

    def __init__(
        self,
        event_bus: EventBus | None = None,
        db_manager: DatabaseManager | None = None,
        i18n: I18nManager | None = None,
        search_dirs: list[Path] | None = None,
        venv_manager: VenvManager | None = None,
        resolver: DependencyResolver | None = None,
        help_registry: HelpRegistry | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._db_manager = db_manager if db_manager is not None else get_db_manager()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._venv_manager = venv_manager if venv_manager is not None else get_venv_manager()
        self._resolver = resolver if resolver is not None else DependencyResolver()
        self._help_registry = help_registry if help_registry is not None else get_help_registry()
        self._custom_search_dirs = search_dirs
        self._discovered: dict[str, _DiscoveredEntry] = {}
        self._loaded: dict[str, _LoadedEntry] = {}
        self._disabled: dict[str, str] = {}

    @property
    def help_registry(self) -> HelpRegistry:
        """Return the ``HelpRegistry`` managed alongside loaded modules."""
        return self._help_registry

    def _get_search_dirs(self) -> list[Path]:
        if self._custom_search_dirs is not None:
            return list(self._custom_search_dirs)
        return [BUNDLED_MODULES_DIR, WORKSPACE_MODULES_DIR, paths.get_modules_dir()]

    def discover_modules(self) -> list[ModuleMetadata]:
        """Mount the user venv site-packages and scan module directories for manifests."""
        self._venv_manager.mount_site_packages()
        self._discovered.clear()
        self._disabled.clear()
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

            dependencies = normalize_dependency_map(
                raw.get("dependencies"),
                module_id=fallback_id,
                field_name="dependencies",
                warn_on_list=True,
            )

            soft_deps = normalize_dependency_map(
                raw.get("soft_dependencies"),
                module_id=fallback_id,
                field_name="soft_dependencies",
                warn_on_list=True,
            )
            opt_deps = normalize_dependency_map(
                raw.get("optional_dependencies"),
                module_id=fallback_id,
                field_name="optional_dependencies",
                warn_on_list=True,
            )
            merged_soft_deps = {**opt_deps, **soft_deps}

            raw_py_deps = raw.get("python_dependencies", [])
            if not isinstance(raw_py_deps, list) or not all(
                isinstance(d, str) for d in raw_py_deps
            ):
                msg = "Manifest 'python_dependencies' must be a list of strings."
                raise ValueError(msg)

            entry_point = str(raw.get("entry_point", "")).strip()
            entry_file, class_name = _resolve_entry_point(
                module_dir,
                entry_point,
                module_id=module_id or None,
            )

            has_view = bool(raw.get("has_view", True))
            raw_api_version = raw.get("api_version", "1.0.0")
            if not isinstance(raw_api_version, str) or not raw_api_version.strip():
                msg = "Manifest 'api_version' must be a non-empty SemVer string."
                raise ValueError(msg)
            api_version = raw_api_version.strip()
            parse_version(api_version)

            project_url = sanitize_project_url(raw.get("url"), module_id=fallback_id)
            update_url = sanitize_update_url(raw.get("update_url"), module_id=fallback_id)

            metadata = ModuleMetadata(
                id=module_id,
                name=str(raw.get("name", "")),
                version=str(raw.get("version", "")),
                description=str(raw.get("description", "")),
                author=str(raw.get("author", "")),
                icon=str(raw.get("icon", "")),
                entry_point=entry_point,
                dependencies=dependencies,
                soft_dependencies=merged_soft_deps,
                python_dependencies=list(raw_py_deps),
                has_view=has_view,
                api_version=api_version,
                url=project_url,
                update_url=update_url,
            )
            parse_version(metadata.version)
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

    def _build_manifest_dicts(self) -> list[dict[str, Any]]:
        return [
            {
                "id": entry.metadata.id,
                "version": entry.metadata.version,
                "dependencies": dict(entry.metadata.dependencies),
                "soft_dependencies": dict(entry.metadata.soft_dependencies),
            }
            for entry in self._discovered.values()
        ]

    def _collect_reachable_ids(self, seeds: list[str]) -> set[str]:
        """Collect all module IDs transitively reachable from ``seeds``."""
        reachable: set[str] = set()
        stack = list(seeds)
        while stack:
            current = stack.pop()
            if current in reachable:
                continue
            reachable.add(current)
            entry = self._discovered.get(current)
            if entry is None:
                continue
            for dep_id in [
                *entry.metadata.dependencies.keys(),
                *entry.metadata.soft_dependencies.keys(),
            ]:
                if dep_id in self._discovered and dep_id not in reachable:
                    stack.append(dep_id)
        return reachable

    def resolve_load_order(self, module_ids: list[str] | None = None) -> list[str]:
        """Topologically sort ``module_ids`` (or all discovered modules) validating dependencies."""
        if module_ids is not None:
            for mod_id in module_ids:
                if mod_id not in self._discovered:
                    msg = f"Module {mod_id!r} has not been discovered."
                    raise ValueError(msg)

        load_order, failed = self._resolver.resolve_dependencies(self._build_manifest_dicts())

        if module_ids is None:
            if failed:
                raise ValueError("; ".join(failed))
            return load_order

        resolved_set = set(load_order)
        for mod_id in module_ids:
            if mod_id not in resolved_set:
                matching = [msg for msg in failed if repr(mod_id) in msg]
                reason = matching[0] if matching else "; ".join(failed)
                raise ValueError(reason)

        reachable = self._collect_reachable_ids(module_ids)
        return [mod_id for mod_id in load_order if mod_id in reachable]

    def bootstrap_module_dependencies(self) -> None:
        """Provision missing ``python_dependencies`` for discovered modules before load."""
        self._venv_manager.mount_site_packages()

        missing_deps: list[str] = []
        for mod_id, entry in self._discovered.items():
            if mod_id in self._disabled or not getattr(entry.metadata, "enabled", True):
                continue
            for req in entry.metadata.python_dependencies:
                if not self._venv_manager.is_package_installed(req) and req not in missing_deps:
                    missing_deps.append(req)

        if not missing_deps:
            return

        _logger.info("Automatically provisioning missing module dependencies: %s", missing_deps)
        self._venv_manager.ensure_venv()
        success = self._venv_manager.install_requirements(missing_deps)
        if success:
            self._venv_manager.mount_site_packages()
            importlib.invalidate_caches()
        else:
            _logger.error("Failed to auto-provision module dependencies: %s", missing_deps)

    def _provision_python_dependencies(self, entry: _DiscoveredEntry) -> bool:
        """Install declared Python dependencies for third-party modules via ``VenvManager``."""
        if _is_bundled_dir(entry.directory):
            return True

        mod_id = entry.metadata.id
        if entry.metadata.python_dependencies and not self._venv_manager.install_requirements(
            entry.metadata.python_dependencies
        ):
            reason = (
                f"Failed to install python_dependencies for module {mod_id!r}: "
                f"{entry.metadata.python_dependencies}"
            )
            _logger.error(reason)
            self._disabled[mod_id] = reason
            self.module_error.emit(mod_id, reason)
            return False

        req_file = entry.directory / "requirements.txt"
        if req_file.is_file() and not self._venv_manager.install_requirements_file(req_file):
            reason = f"Failed to install requirements.txt for module {mod_id!r}: {req_file}"
            _logger.error(reason)
            self._disabled[mod_id] = reason
            self.module_error.emit(mod_id, reason)
            return False

        return True

    def _register_module_i18n(
        self,
        entry: _DiscoveredEntry,
        module: BaseModule | None = None,
    ) -> None:
        for i18n_dir in (entry.directory / "i18n", entry.directory / "assets" / "i18n"):
            if not i18n_dir.is_dir():
                continue
            for lang_file in sorted(i18n_dir.glob("*.json")):
                if lang_file.is_file():
                    self._i18n.register_module_dictionary(
                        entry.metadata.id,
                        lang_file.stem,
                        lang_file,
                    )

        if module is not None:
            locales = {self._i18n.current_language, "en"}
            for locale in sorted(locales):
                dynamic_translations = module.get_translations(locale)
                if dynamic_translations:
                    self._i18n.register_module_dictionary(
                        entry.metadata.id,
                        locale,
                        dynamic_translations,
                    )

    def _register_module_help(
        self,
        entry: _DiscoveredEntry,
        module: BaseModule,
    ) -> None:
        """Register programmatic or declarative help topics for ``module``."""
        get_topics = getattr(module, "get_help_topics", None)
        topics = list(get_topics()) if callable(get_topics) else []
        if not topics:
            topics = HelpRegistry.discover_module_help(entry.directory, entry.metadata.id)
        if topics:
            self._help_registry.register_module_topics(
                entry.metadata.id,
                entry.metadata.name,
                topics,
                icon=entry.metadata.icon or "puzzle",
            )

    def _ensure_package_import_root(self, entry: _DiscoveredEntry) -> None:
        """Ensure the module's import root is on ``sys.path`` for bundled and external modules."""
        parent_dir = entry.directory.parent
        if (parent_dir / "__init__.py").is_file():
            package_root = str(parent_dir.parent.resolve())
            if package_root not in sys.path:
                sys.path.insert(0, package_root)
                importlib.invalidate_caches()
                _logger.debug(
                    "Added package import root %r to sys.path for module %r",
                    package_root,
                    entry.metadata.id,
                )
        else:
            import_root = str(parent_dir.resolve())
            if import_root not in sys.path:
                sys.path.append(import_root)
                importlib.invalidate_caches()
                _logger.debug(
                    "Added external module search path %r to sys.path for module %r",
                    import_root,
                    entry.metadata.id,
                )

    def _instantiate_module(self, entry: _DiscoveredEntry) -> BaseModule:
        self._ensure_package_import_root(entry)

        module_str = entry.metadata.entry_point.split(":", maxsplit=1)[0].strip()
        py_module = None
        if module_str and not module_str.endswith(".py"):
            try:
                found_spec = importlib.util.find_spec(module_str)
            except (ImportError, ModuleNotFoundError, ValueError):
                found_spec = None

            if (
                found_spec is not None
                and found_spec.origin is not None
                and Path(found_spec.origin).resolve() == entry.entry_file.resolve()
            ):
                py_module = importlib.import_module(module_str)

        if py_module is None:
            submodule = entry.entry_file.stem
            synthetic_name = f"modules.{entry.metadata.id}.{submodule}"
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

    def load_all(self) -> list[str]:
        """Resolve all discovered modules and load them in topological order."""
        self._venv_manager.mount_site_packages()
        load_order, failed_messages = self._resolver.resolve_dependencies(
            self._build_manifest_dicts()
        )
        resolved_set = set(load_order)

        for mod_id in self._discovered:
            if mod_id not in resolved_set:
                matching = [msg for msg in failed_messages if repr(mod_id) in msg]
                reason = matching[0] if matching else "; ".join(failed_messages)
                _logger.error("Disabling module %r due to dependency error: %s", mod_id, reason)
                self._disabled[mod_id] = reason
                self.module_error.emit(mod_id, reason)

        loaded_order: list[str] = []
        for mod_id in load_order:
            if mod_id in self._loaded or self._load_single(mod_id):
                loaded_order.append(mod_id)

        return loaded_order

    def load_module(self, module_id: str) -> bool:
        """Resolve dependencies, dynamically load ``module_id``, and start its worker thread."""
        if module_id in self._loaded:
            return True

        try:
            load_chain = self.resolve_load_order([module_id])
        except ValueError as exc:
            _logger.error("Dependency resolution failed for %r: %s", module_id, exc)
            self._disabled[module_id] = str(exc)
            self.module_error.emit(module_id, str(exc))
            return False

        for dep_id in load_chain:
            if dep_id == module_id:
                continue
            if dep_id not in self._loaded and not self._load_single(dep_id):
                msg = f"Failed to load dependency {dep_id!r} for module {module_id!r}."
                self._disabled[module_id] = msg
                self.module_error.emit(module_id, msg)
                return False

        return self._load_single(module_id)

    def _load_single(self, module_id: str) -> bool:
        entry = self._discovered[module_id]
        if not self._provision_python_dependencies(entry):
            return False

        thread: QThread | None = None
        engine: BaseEngine | None = None
        try:
            module = self._instantiate_module(entry)
            module.set_module_manager(self)
            self._register_module_i18n(entry, module=module)

            module.initialize(event_bus=self._event_bus, db_manager=self._db_manager)
            engine = module.engine
            view = module.get_view()
            if engine is None or (module.metadata.has_view and view is None):
                msg = f"Module {module_id!r} did not initialize both engine and view."
                raise RuntimeError(msg)

            thread = QThread()
            engine.moveToThread(thread)
            thread.started.connect(engine.start)

            module.state = ModuleState.ENABLED

            thread.start()
            self._loaded[module_id] = _LoadedEntry(
                module=module,
                engine=engine,
                view=view,
                thread=thread,
            )
            self._register_module_help(entry, module)
            self._disabled.pop(module_id, None)
            self.module_loaded.emit(module_id)
            return True
        except Exception as exc:
            _logger.error("Failed to load module %r: %s", module_id, exc)
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(2000)
            if engine is not None:
                engine.teardown()
            self._disabled[module_id] = str(exc)
            self.module_error.emit(module_id, str(exc))
            return False

    def unload_module(self, module_id: str) -> bool:
        """Cleanly stop the worker thread and unload ``module_id``."""
        loaded = self._loaded.pop(module_id, None)
        if loaded is None:
            return False

        try:
            if loaded.engine.is_running:
                loaded.engine.stop()
        except Exception:
            _logger.exception("Error stopping engine for module %r", module_id)

        try:
            if loaded.thread.isRunning():
                loaded.thread.quit()
                loaded.thread.wait(2000)
        except Exception:
            _logger.exception("Error stopping worker thread for module %r", module_id)

        try:
            loaded.module.teardown()
        except Exception:
            _logger.exception("Error tearing down module %r", module_id)

        try:
            loaded.engine.teardown()
        except Exception:
            _logger.exception("Error tearing down engine for module %r", module_id)

        loaded.module.state = ModuleState.UNLOADED
        self._i18n.unregister_module_dictionary(module_id)
        self._help_registry.unregister_module_topics(module_id)
        self.module_unloaded.emit(module_id)
        return True

    def get_enabled_module_ids(self) -> list[str]:
        """Return module IDs currently in the ``ModuleState.ENABLED`` state."""
        return [
            mod_id
            for mod_id, entry in self._loaded.items()
            if entry.module.state == ModuleState.ENABLED
        ]

    def _collect_enabled_dependents(self, module_id: str) -> list[str]:
        """Return currently enabled modules that transitively depend on ``module_id``.

        Ordered dependents-first so downstream modules are deactivated before the
        dependency they rely on.
        """
        reverse_deps: dict[str, list[str]] = {}
        for mod_id, entry in self._loaded.items():
            if entry.module.state != ModuleState.ENABLED:
                continue
            for dep_id in entry.module.metadata.dependencies:
                reverse_deps.setdefault(dep_id, []).append(mod_id)

        visited: set[str] = set()
        post_order: list[str] = []

        def dfs(current_id: str) -> None:
            for dependent_id in reverse_deps.get(current_id, []):
                if dependent_id in visited or dependent_id == module_id:
                    continue
                visited.add(dependent_id)
                dfs(dependent_id)
                post_order.append(dependent_id)

        dfs(module_id)
        return post_order

    def _deactivate_loaded_module(self, module_id: str) -> None:
        """Stop worker thread, deactivate/teardown, and mark a loaded module DISABLED."""
        loaded = self._loaded[module_id]
        module = loaded.module
        if loaded.engine.is_running:
            loaded.engine.stop()
        if loaded.thread.isRunning():
            loaded.thread.quit()
            loaded.thread.wait(2000)
        deactivate_fn = getattr(module, "deactivate", None)
        if callable(deactivate_fn):
            deactivate_fn()
            if module.state != ModuleState.UNLOADED:
                module.teardown()
        else:
            module.teardown()
        module.state = ModuleState.DISABLED
        self._help_registry.unregister_module_topics(module_id)
        self._disabled[module_id] = "Disabled by user"
        self.module_state_changed.emit(module_id, ModuleState.DISABLED)

    def set_module_enabled(
        self,
        module_id: str,
        enabled: bool,
        *,
        force: bool = False,
    ) -> bool:
        """Transition a loaded module between ``ENABLED`` and ``DISABLED`` states.

        When disabling an ``ENABLED`` module (unless ``force=True``), checks
        ``is_dirty()`` and invokes ``prompt_save_dialog()`` across ``module_id``
        and any enabled dependent modules before tearing down any of them.
        """
        loaded = self._loaded.get(module_id)
        if loaded is None:
            return False

        module = loaded.module
        if not enabled:
            if module.state != ModuleState.ENABLED:
                return False

            affected_ids = [*self._collect_enabled_dependents(module_id), module_id]
            if not force:
                for target_id in affected_ids:
                    target_loaded = self._loaded.get(target_id)
                    if target_loaded is None:
                        continue
                    target_module = target_loaded.module
                    if hasattr(target_module, "is_dirty") and target_module.is_dirty():
                        can_close = True
                        prompt_fn = getattr(target_module, "prompt_save_dialog", None)
                        if callable(prompt_fn):
                            can_close = bool(prompt_fn())
                        if not can_close:
                            return False

            for target_id in affected_ids:
                target_loaded = self._loaded.get(target_id)
                if target_loaded is not None and target_loaded.module.state == ModuleState.ENABLED:
                    self._deactivate_loaded_module(target_id)
            return True

        if module.state != ModuleState.DISABLED:
            return False

        thread: QThread | None = None
        engine: BaseEngine | None = None
        try:
            entry = self._discovered.get(module_id)
            if entry is not None:
                self._ensure_package_import_root(entry)
            module.initialize(event_bus=self._event_bus, db_manager=self._db_manager)
            engine = module.engine
            view = module.get_view()
            if engine is None or (module.metadata.has_view and view is None):
                msg = f"Module {module_id!r} did not initialize both engine and view."
                raise RuntimeError(msg)

            thread = QThread()
            engine.moveToThread(thread)
            thread.started.connect(engine.start)
            module.state = ModuleState.ENABLED
            thread.start()

            loaded.engine = engine
            loaded.view = view
            loaded.thread = thread
            if entry is not None:
                self._register_module_help(entry, module)
            self._disabled.pop(module_id, None)
            self.module_state_changed.emit(module_id, ModuleState.ENABLED)
            return True
        except Exception as exc:
            _logger.error("Failed to re-enable module %r: %s", module_id, exc)
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(2000)
            if engine is not None:
                engine.teardown()
            module.state = ModuleState.DISABLED
            self._disabled[module_id] = str(exc)
            self.module_error.emit(module_id, str(exc))
            return False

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

    def get_worker_threads(self) -> dict[str, QThread]:
        """Return a mapping of loaded module IDs to their worker ``QThread`` instances."""
        return {mod_id: entry.thread for mod_id, entry in self._loaded.items()}

    def get_all_modules(self) -> dict[str, BaseModule]:
        """Return a mapping of all currently loaded module IDs to their ``BaseModule``."""
        return {mod_id: entry.module for mod_id, entry in self._loaded.items()}

    def get_discovered_modules(self) -> dict[str, ModuleMetadata]:
        """Return a mapping of all discovered module IDs to their ``ModuleMetadata``."""
        return {mod_id: entry.metadata for mod_id, entry in self._discovered.items()}

    def get_disabled_modules(self) -> dict[str, str]:
        """Return a mapping of disabled module IDs to their failure reasons."""
        return dict(self._disabled)

    def is_disabled(self, module_id: str) -> bool:
        """Return True if ``module_id`` has been disabled due to a load or dependency error."""
        return module_id in self._disabled

    def teardown_all(self) -> None:
        """Unload all active modules in reverse load order, isolating teardown errors."""
        for module_id in list(reversed(list(self._loaded.keys()))):
            try:
                self.unload_module(module_id)
            except Exception:
                _logger.exception("Unhandled error unloading module %r during teardown", module_id)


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
