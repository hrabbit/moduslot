"""Unit and integration tests for moduslot.modules.loader."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from moduslot.core import paths
from moduslot.core.i18n import I18nManager
from moduslot.modules.base import ModuleState
from moduslot.modules.loader import (
    WORKSPACE_MODULES_DIR,
    ModuleManager,
    _parse_dependency,
    _parse_version,
    _resolve_entry_point,
    _version_satisfies,
    get_module_manager,
    reset_module_manager,
)
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

_VALID_PLUGIN_SOURCE = """
from PySide6.QtCore import QThread
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class PluginEngine(BaseEngine):
    def __init__(self):
        super().__init__()
        self.started_thread = None

    def start(self):
        self.started_thread = QThread.currentThread()
        super().start()


class PluginView(BaseView):
    pass


class PluginModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return PluginEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return PluginView(engine=engine)
"""


def _write_module(
    modules_root: Path,
    mod_id: str,
    *,
    version: str = "1.0.0",
    dependencies: dict[str, str] | list[str] | None = None,
    optional_dependencies: dict[str, str] | list[str] | None = None,
    python_dependencies: list[str] | None = None,
    requirements_txt: str | None = None,
    entry_point: str = "plugin:PluginModule",
    source: str = _VALID_PLUGIN_SOURCE,
    as_package: bool = False,
    i18n_en: dict[str, str] | None = None,
) -> Path:
    mod_dir = modules_root / mod_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {
        "id": mod_id,
        "name": f"Module {mod_id}",
        "version": version,
        "description": "Test module",
        "author": "Tester",
        "icon": "icon.svg",
        "entry_point": entry_point,
        "dependencies": dependencies or [],
    }
    if optional_dependencies is not None:
        manifest["optional_dependencies"] = optional_dependencies
    if python_dependencies is not None:
        manifest["python_dependencies"] = python_dependencies
    (mod_dir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")

    if requirements_txt is not None:
        (mod_dir / "requirements.txt").write_text(requirements_txt, encoding="utf-8")

    if as_package:
        pkg_dir = mod_dir / "plugin"
        pkg_dir.mkdir(exist_ok=True)
        (pkg_dir / "__init__.py").write_text(source, encoding="utf-8")
    else:
        (mod_dir / "plugin.py").write_text(source, encoding="utf-8")

    if i18n_en is not None:
        i18n_dir = mod_dir / "i18n"
        i18n_dir.mkdir(exist_ok=True)
        (i18n_dir / "en.json").write_text(json.dumps(i18n_en), encoding="utf-8")

    return mod_dir


def test_semver_helpers_and_dependency_parsing() -> None:
    """SemVer parsing and comparison helpers evaluate constraints accurately."""
    assert _parse_version("1.2.3") == (1, 2, 3)
    assert _version_satisfies("1.2.0", ">=", "1.2") is True
    assert _version_satisfies("1.2.0", "==", "1.2.0") is True
    assert _version_satisfies("1.2.0", "!=", "2.0.0") is True
    assert _version_satisfies("1.2.0", "<=", "1.2.0") is True
    assert _version_satisfies("1.3.0", ">", "1.2.0") is True
    assert _version_satisfies("1.1.0", "<", "1.2.0") is True
    assert _parse_dependency("telemetry>=1.0.0") == ("telemetry", ">=", "1.0.0")
    assert _parse_dependency("dashboard") == ("dashboard", None, None)

    with pytest.raises(ValueError, match="Invalid SemVer"):
        _parse_version("not-a-version")
    with pytest.raises(ValueError, match="Invalid dependency specifier"):
        _parse_dependency("bad spec !!!")


def test_discover_load_i18n_qthread_and_unload(
    qapp: QApplication,
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """ModuleManager discovers modules, loads dependencies, runs worker QThread, and unloads."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)

    _write_module(
        modules_dir,
        "core_dep",
        version="1.2.0",
        as_package=True,
        i18n_en={"dep.hello": "Hello from dep"},
    )
    _write_module(
        modules_dir,
        "race_app",
        version="0.5.0",
        dependencies=["core_dep>=1.0.0"],
    )
    # Non-module files and directories without module.json are ignored cleanly
    (modules_dir / "README.txt").write_text("ignore", encoding="utf-8")
    (modules_dir / "empty_folder").mkdir()

    i18n = I18nManager()
    bus = EventBus()
    db_mgr = DatabaseManager()
    manager = ModuleManager(
        event_bus=bus,
        db_manager=db_mgr,
        i18n=i18n,
        search_dirs=[modules_dir],
    )

    discovered_ids: list[str] = []
    loaded_ids: list[str] = []
    unloaded_ids: list[str] = []
    manager.module_discovered.connect(discovered_ids.append)
    manager.module_loaded.connect(loaded_ids.append)
    manager.module_unloaded.connect(unloaded_ids.append)

    discovered = manager.discover_modules()
    assert {m.id for m in discovered} == {"core_dep", "race_app"}
    assert set(discovered_ids) == {"core_dep", "race_app"}
    assert manager.resolve_load_order() == ["core_dep", "race_app"]

    # Loading race_app automatically loads core_dep first
    assert manager.load_module("race_app") is True
    assert manager.load_module("race_app") is True  # idempotent
    assert loaded_ids == ["core_dep", "race_app"]
    assert i18n.t("dep.hello") == "Hello from dep"

    engine = manager.get_engine("race_app")
    view = manager.get_view("race_app")
    module = manager.get_module("race_app")
    assert engine is not None
    assert view is not None
    assert module is not None
    assert view.engine is engine
    assert module.state is ModuleState.ENABLED
    assert set(manager.get_all_modules().keys()) == {"core_dep", "race_app"}

    qtbot.waitUntil(lambda: engine.is_running, timeout=2000)
    assert engine.thread() is not QApplication.instance().thread()

    assert manager.unload_module("unknown") is False
    manager.teardown_all()
    assert unloaded_ids == ["race_app", "core_dep"]
    assert manager.get_module("race_app") is None
    assert manager.get_view("race_app") is None
    assert manager.get_engine("race_app") is None
    db_mgr.close_all()


def test_invalid_manifests_rejected_with_module_error(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """Malformed JSON, bad dependency types, and missing entry points emit module_error."""
    assert qapp is not None
    modules_dir = tmp_path / "modules"
    modules_dir.mkdir()

    # 1. Non-dict JSON
    (modules_dir / "bad_json").mkdir()
    (modules_dir / "bad_json" / "module.json").write_text('["not-a-dict"]', encoding="utf-8")

    # 2. Invalid dependencies field type
    (modules_dir / "bad_deps").mkdir()
    (modules_dir / "bad_deps" / "module.json").write_text(
        json.dumps(
            {
                "id": "bad_deps",
                "name": "Bad Deps",
                "version": "1.0.0",
                "entry_point": "plugin:Cls",
                "dependencies": "not-a-list",
            }
        ),
        encoding="utf-8",
    )

    # 3. Missing colon in entry_point
    (modules_dir / "bad_ep_format").mkdir()
    (modules_dir / "bad_ep_format" / "module.json").write_text(
        json.dumps(
            {
                "id": "bad_ep_format",
                "name": "Bad EP",
                "version": "1.0.0",
                "entry_point": "no_colon_here",
            }
        ),
        encoding="utf-8",
    )

    # 4. Empty class name in entry_point
    (modules_dir / "empty_ep_cls").mkdir()
    (modules_dir / "empty_ep_cls" / "module.json").write_text(
        json.dumps(
            {
                "id": "empty_ep_cls",
                "name": "Empty EP",
                "version": "1.0.0",
                "entry_point": "plugin:",
            }
        ),
        encoding="utf-8",
    )

    # 5. Missing entry point .py file
    (modules_dir / "missing_file").mkdir()
    (modules_dir / "missing_file" / "module.json").write_text(
        json.dumps(
            {
                "id": "missing_file",
                "name": "Missing File",
                "version": "1.0.0",
                "entry_point": "missing:PluginModule",
            }
        ),
        encoding="utf-8",
    )

    manager = ModuleManager(search_dirs=[modules_dir])
    errors: list[tuple[str, str]] = []
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))

    discovered = manager.discover_modules()
    assert discovered == []
    assert len(errors) == 5


def test_circular_missing_and_incompatible_dependencies(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """Circular, missing, and incompatible version dependencies are rejected cleanly."""
    assert qapp is not None
    modules_dir = tmp_path / "modules"
    modules_dir.mkdir()

    _write_module(modules_dir, "cycle_a", dependencies=["cycle_b"])
    _write_module(modules_dir, "cycle_b", dependencies=["cycle_a"])
    _write_module(modules_dir, "needs_missing", dependencies=["ghost_mod"])
    _write_module(modules_dir, "old_lib", version="0.9.0")
    _write_module(modules_dir, "needs_new", dependencies=["old_lib>=2.0.0"])

    manager = ModuleManager(search_dirs=[modules_dir])
    errors: list[tuple[str, str]] = []
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))
    manager.discover_modules()

    assert manager.load_module("cycle_a") is False
    assert manager.load_module("needs_missing") is False
    assert manager.load_module("needs_new") is False
    assert manager.load_module("not_discovered") is False

    error_texts = [err for _, err in errors]
    assert any("Circular dependency" in text for text in error_texts)
    assert any("Missing required dependency" in text for text in error_texts)
    assert any("does not satisfy" in text for text in error_texts)
    assert any("has not been discovered" in text for text in error_texts)


def test_runtime_load_failures_and_dependency_failure_propagation(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Non-BaseModule entry points, broken deps, and spec failures emit module_error safely."""
    assert qapp is not None
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    modules_dir = tmp_path / "modules"
    modules_dir.mkdir()

    _write_module(modules_dir, "not_a_module", source="class PluginModule:\n    pass\n")
    _write_module(modules_dir, "depends_on_bad", dependencies=["not_a_module"])
    _write_module(modules_dir, "spec_fail")
    _write_module(
        modules_dir,
        "view_boom",
        source=(
            "from moduslot.modules.base import BaseEngine, BaseModule\n"
            "class PluginModule(BaseModule):\n"
            "    def create_engine(self): return BaseEngine()\n"
            "    def create_view(self, engine): raise RuntimeError('boom')\n"
        ),
    )

    manager = ModuleManager(search_dirs=[modules_dir])
    errors: list[tuple[str, str]] = []
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))
    manager.discover_modules()

    assert manager.load_module("depends_on_bad") is False
    assert manager.load_module("view_boom") is False

    with patch(
        "moduslot.modules.loader.importlib.util.spec_from_file_location",
        return_value=None,
    ):
        assert manager.load_module("spec_fail") is False

    assert any("not a BaseModule subclass" in err for _, err in errors)
    assert any("Failed to load dependency" in err for _, err in errors)
    assert any("boom" in err for _, err in errors)
    assert any("Unable to create import spec" in err for _, err in errors)


def test_module_manager_singleton_and_reset(qapp: QApplication) -> None:
    """get_module_manager returns a singleton until reset_module_manager is called."""
    assert qapp is not None
    first = get_module_manager()
    second = get_module_manager()
    assert first is second

    reset_module_manager()
    third = get_module_manager()
    assert third is not first


def test_load_all_uses_topological_order_and_isolates_broken_modules(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """ModuleManager.load_all loads modules in topological order and disables failed ones."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)

    _write_module(modules_dir, "z_app", version="1.0.0", dependencies=["m_mid>=1.0.0, <2.0.0"])
    _write_module(modules_dir, "m_mid", version="1.2.0", dependencies=["a_core ^1.0.0"])
    _write_module(modules_dir, "a_core", version="1.5.0")
    _write_module(modules_dir, "broken_mod", version="1.0.0", dependencies=["missing_dep"])

    db_mgr = DatabaseManager()
    manager = ModuleManager(db_manager=db_mgr, search_dirs=[modules_dir])

    loaded_events: list[str] = []
    errors: list[tuple[str, str]] = []
    manager.module_loaded.connect(loaded_events.append)
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))

    manager.discover_modules()
    loaded_order = manager.load_all()

    assert loaded_order == ["a_core", "m_mid", "z_app"]
    assert loaded_events == ["a_core", "m_mid", "z_app"]
    assert manager.is_disabled("broken_mod") is True
    assert "broken_mod" in manager.get_disabled_modules()
    assert any(mid == "broken_mod" and "Missing required dependency" in err for mid, err in errors)

    manager.teardown_all()
    db_mgr.close_all()


def test_python_dependency_provisioning_success_and_failure_disables_module(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """VenvManager provisions user module Python deps and disables on failure."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)

    _write_module(
        modules_dir,
        "ok_py_deps",
        python_dependencies=["example-pkg>=1.0"],
        requirements_txt="another-pkg==2.0\n",
    )
    _write_module(
        modules_dir,
        "fail_py_deps",
        python_dependencies=["broken-pkg==9.9.9"],
    )
    _write_module(
        modules_dir,
        "fail_req_file",
        requirements_txt="bad-req==0.0.0\n",
    )

    mock_venv = MagicMock()
    mock_venv.mount_site_packages.return_value = True
    mock_venv.install_requirements.side_effect = lambda reqs: "broken-pkg==9.9.9" not in reqs
    mock_venv.install_requirements_file.side_effect = lambda req_file: (
        req_file.parent.name != "fail_req_file"
    )

    db_mgr = DatabaseManager()
    manager = ModuleManager(
        db_manager=db_mgr,
        search_dirs=[modules_dir],
        venv_manager=mock_venv,
    )
    errors: list[tuple[str, str]] = []
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))

    manager.discover_modules()
    assert mock_venv.mount_site_packages.call_count >= 1

    loaded = manager.load_all()
    assert loaded == ["ok_py_deps"]
    assert manager.is_disabled("ok_py_deps") is False
    assert manager.is_disabled("fail_py_deps") is True
    assert manager.is_disabled("fail_req_file") is True
    assert any(mid == "fail_py_deps" and "python_dependencies" in err for mid, err in errors)
    assert any(mid == "fail_req_file" and "requirements.txt" in err for mid, err in errors)

    manager.teardown_all()
    db_mgr.close_all()


def test_resolve_entry_point_supports_all_notations(tmp_path: Path) -> None:
    """_resolve_entry_point resolves dotted, relative, colon-only, and direct .py formats."""
    mod_dir = tmp_path / "test_mod"
    mod_dir.mkdir()
    target_file = mod_dir / "module.py"
    target_file.write_text("class TestMod: pass\n", encoding="utf-8")

    for entry_point in (
        "modules.test_mod.module:TestMod",
        "test_mod.module:TestMod",
        "module:TestMod",
        ":TestMod",
        "module.py:TestMod",
    ):
        resolved_path, cls_name = _resolve_entry_point(mod_dir, entry_point, module_id="test_mod")
        assert resolved_path == target_file
        assert cls_name == "TestMod"

    with pytest.raises(FileNotFoundError, match="Entry point file not found"):
        _resolve_entry_point(mod_dir, "nonexistent.py:TestMod", module_id="test_mod")


def test_discover_all_workspace_modules_without_sys_path(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both core workspace modules discover cleanly even when repo root is absent from sys.path."""
    assert qapp is not None
    repo_root = str(WORKSPACE_MODULES_DIR.parent.resolve())
    filtered_sys_path = [p for p in sys.path if str(Path(p).resolve()) != repo_root]
    monkeypatch.setattr("sys.path", filtered_sys_path)

    manager = ModuleManager(search_dirs=[WORKSPACE_MODULES_DIR])
    errors: list[tuple[str, str]] = []
    manager.module_error.connect(lambda mid, err: errors.append((mid, err)))

    discovered = manager.discover_modules()
    discovered_ids = {meta.id for meta in discovered}

    assert errors == []
    expected_ids = {
        "carrera_digital",
        "dashboard",
        "esp32_relay",
        "inventory",
        "iosimulator",
        "parts_manager",
        "scalextric_arc_pro",
        "sketcher",
        "spaces",
        "track_designer",
    }
    assert discovered_ids == expected_ids

    load_order = manager.resolve_load_order()
    assert set(load_order) == expected_ids
    assert load_order.index("parts_manager") < load_order.index("inventory")
    assert load_order.index("parts_manager") < load_order.index("track_designer")
    assert load_order.index("parts_manager") < load_order.index("sketcher")
    assert load_order.index("spaces") < load_order.index("sketcher")


_DIRTY_PLUGIN_SOURCE = """
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class DirtyEngine(BaseEngine):
    pass


class DirtyView(BaseView):
    def __init__(self, engine=None):
        super().__init__(engine=engine)
        self.dirty = False
        self.prompt_result = True
        self.prompt_calls = 0

    def is_dirty(self) -> bool:
        return self.dirty

    def prompt_save_dialog(self) -> bool:
        self.prompt_calls += 1
        return self.prompt_result


class DirtyModule(BaseModule):
    def __init__(self, metadata):
        super().__init__(metadata)
        self.teardown_calls = 0

    def create_engine(self) -> BaseEngine:
        return DirtyEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        return DirtyView(engine=engine)

    def teardown(self) -> None:
        self.teardown_calls += 1
        super().teardown()
"""


def test_set_module_enabled_dirty_guard_clean_save_cancel_and_force(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Disabling checks is_dirty()/prompt_save_dialog(), aborts on Cancel, and supports force."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    _write_module(
        modules_dir,
        "editor_mod",
        version="1.0.0",
        entry_point="plugin:DirtyModule",
        source=_DIRTY_PLUGIN_SOURCE,
    )

    bus = EventBus()
    db_mgr = DatabaseManager()
    manager = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[modules_dir])
    try:
        manager.discover_modules()
        assert manager.load_all() == ["editor_mod"]
        mod = manager.get_module("editor_mod")
        assert mod is not None
        view = mod.get_view()
        assert view is not None

        # 1. Clean deactivation proceeds directly without prompting.
        assert manager.set_module_enabled("editor_mod", False) is True
        assert mod.state == ModuleState.DISABLED
        assert mod.teardown_calls == 1
        assert view.prompt_calls == 0

        # Re-enable for dirty tests.
        assert manager.set_module_enabled("editor_mod", True) is True
        assert mod.state == ModuleState.ENABLED
        view = mod.get_view()
        assert view is not None

        # 2. Dirty + Cancel aborts deactivation and preserves ENABLED state.
        view.dirty = True
        view.prompt_result = False
        assert manager.set_module_enabled("editor_mod", False) is False
        assert mod.state == ModuleState.ENABLED
        assert mod.teardown_calls == 1
        assert view.prompt_calls == 1

        # 3. Dirty + Save/Discard proceeds to teardown and DISABLED.
        view.prompt_result = True
        assert manager.set_module_enabled("editor_mod", False) is True
        assert mod.state == ModuleState.DISABLED
        assert mod.teardown_calls == 2
        assert view.prompt_calls == 2

        # 4. Re-enable and verify force=True bypasses dirty prompt.
        assert manager.set_module_enabled("editor_mod", True) is True
        view = mod.get_view()
        assert view is not None
        view.dirty = True
        view.prompt_result = False
        assert manager.set_module_enabled("editor_mod", False, force=True) is True
        assert mod.state == ModuleState.DISABLED
        assert view.prompt_calls == 0
    finally:
        manager.teardown_all()
        db_mgr.close_all()
        qapp.processEvents()


def test_set_module_enabled_dependent_cascade_dirty_guard(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Disabling a dependency aborts all teardowns if any enabled dependent cancels save prompt."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    _write_module(
        modules_dir,
        "parts_manager",
        version="1.0.0",
        entry_point="plugin:DirtyModule",
        source=_DIRTY_PLUGIN_SOURCE,
    )
    _write_module(
        modules_dir,
        "track_designer",
        version="1.0.0",
        dependencies={"parts_manager": "^1.0.0"},
        entry_point="plugin:DirtyModule",
        source=_DIRTY_PLUGIN_SOURCE,
    )

    bus = EventBus()
    db_mgr = DatabaseManager()
    manager = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[modules_dir])
    try:
        manager.discover_modules()
        assert manager.load_all() == ["parts_manager", "track_designer"]

        parts_mod = manager.get_module("parts_manager")
        td_mod = manager.get_module("track_designer")
        assert parts_mod is not None and td_mod is not None
        td_view = td_mod.get_view()
        assert td_view is not None

        # Dependent track_designer is dirty and user clicks Cancel -> both stay ENABLED.
        td_view.dirty = True
        td_view.prompt_result = False
        assert manager.set_module_enabled("parts_manager", False) is False
        assert parts_mod.state == ModuleState.ENABLED
        assert td_mod.state == ModuleState.ENABLED
        assert parts_mod.teardown_calls == 0
        assert td_mod.teardown_calls == 0
        assert td_view.prompt_calls == 1

        # User accepts save/discard -> both deactivate cleanly (dependent first).
        deactivation_order: list[str] = []
        manager.module_state_changed.connect(
            lambda mid, st: deactivation_order.append(mid) if st == ModuleState.DISABLED else None
        )
        td_view.prompt_result = True
        assert manager.set_module_enabled("parts_manager", False) is True
        assert parts_mod.state == ModuleState.DISABLED
        assert td_mod.state == ModuleState.DISABLED
        assert deactivation_order == ["track_designer", "parts_manager"]
    finally:
        manager.teardown_all()
        db_mgr.close_all()
        qapp.processEvents()


def _write_external_package_module(
    pkg_dir: Path,
    mod_id: str,
    class_name: str,
    marker_value: str,
) -> None:
    """Create a third-party package-style module with intra-package imports."""
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "helper.py").write_text(
        f'MARKER = "{marker_value}"\n',
        encoding="utf-8",
    )
    manifest = {
        "id": mod_id,
        "name": f"External {mod_id}",
        "version": "1.0.0",
        "description": "External package test module",
        "author": "Tester",
        "icon": "puzzle",
        "entry_point": f"{mod_id}.module:{class_name}",
        "dependencies": {},
        "has_view": False,
    }
    (pkg_dir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pkg_dir / "module.py").write_text(
        f"""from {mod_id}.helper import MARKER
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class _ExtEngine(BaseEngine):
    def __init__(self) -> None:
        super().__init__()
        self.marker = MARKER


class {class_name}(BaseModule):
    def create_engine(self) -> BaseEngine:
        return _ExtEngine()

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        return None
""",
        encoding="utf-8",
    )


def test_symlinked_external_module_loads_via_sys_path(
    qapp: QApplication,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Symlinked external modules under ~/.moduslot/modules load without PYTHONPATH."""
    assert qapp is not None
    external_pkg = tmp_path / "external_repo" / "sample_ext"
    _write_external_package_module(
        external_pkg,
        mod_id="sample_ext",
        class_name="SampleExtModule",
        marker_value="from-symlink",
    )

    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    link_path = modules_dir / "sample_ext"
    try:
        os.symlink(external_pkg, link_path, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symlinks are not permitted on this platform: {exc}")

    resolved_root = str(modules_dir.resolve())
    original_sys_path = list(sys.path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    manager = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[modules_dir])
    try:
        assert resolved_root not in sys.path
        discovered = manager.discover_modules()
        assert [m.id for m in discovered] == ["sample_ext"]

        assert manager.load_all() == ["sample_ext"]
        assert resolved_root in sys.path
        mod = manager.get_module("sample_ext")
        assert mod is not None
        assert mod.state == ModuleState.ENABLED
        engine = manager.get_engine("sample_ext")
        assert engine is not None
        assert getattr(engine, "marker", None) == "from-symlink"

        # Disable and re-enable cleanly via the same import-root helper
        assert manager.set_module_enabled("sample_ext", False) is True
        assert mod.state == ModuleState.DISABLED
        assert manager.set_module_enabled("sample_ext", True) is True
        assert mod.state == ModuleState.ENABLED
    finally:
        manager.teardown_all()
        db_mgr.close_all()
        qapp.processEvents()
        sys.path[:] = original_sys_path
        for name in list(sys.modules):
            if name == "sample_ext" or name.startswith("sample_ext."):
                sys.modules.pop(name, None)


def test_regular_external_directory_module_loads_via_sys_path(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """Regular (non-symlinked) external modules under ~/.moduslot/modules load cleanly."""
    assert qapp is not None
    modules_dir = isolated_runtime_root / "modules"
    modules_dir.mkdir(parents=True, exist_ok=True)
    _write_external_package_module(
        modules_dir / "sample_dir",
        mod_id="sample_dir",
        class_name="SampleDirModule",
        marker_value="from-regular-dir",
    )

    resolved_root = str(modules_dir.resolve())
    original_sys_path = list(sys.path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    manager = ModuleManager(event_bus=bus, db_manager=db_mgr, search_dirs=[modules_dir])
    try:
        assert resolved_root not in sys.path
        discovered = manager.discover_modules()
        assert [m.id for m in discovered] == ["sample_dir"]

        assert manager.load_module("sample_dir") is True
        assert resolved_root in sys.path
        mod = manager.get_module("sample_dir")
        assert mod is not None
        assert mod.state == ModuleState.ENABLED
        engine = manager.get_engine("sample_dir")
        assert engine is not None
        assert getattr(engine, "marker", None) == "from-regular-dir"
    finally:
        manager.teardown_all()
        db_mgr.close_all()
        qapp.processEvents()
        sys.path[:] = original_sys_path
        for name in list(sys.modules):
            if name == "sample_dir" or name.startswith("sample_dir."):
                sys.modules.pop(name, None)
