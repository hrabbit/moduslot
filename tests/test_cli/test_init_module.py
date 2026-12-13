"""Unit and integration tests for the headless ``init-module`` CLI scaffolder."""

from __future__ import annotations

import ast
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from moduslot.__main__ import main
from moduslot.cli import (
    derive_class_prefix,
    derive_display_name,
    scaffold_module,
    validate_module_id,
)
from moduslot.cli import scaffold as scaffold_mod
from moduslot.core.help import HelpRegistry
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

HANDBOOK_DOC = "ModuSlot_Module_Developer_Handbook.md"
GUIDE_DOC = "ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md"
IO_CONTRACT_DOC = "ModuSlot_IO_Discovery_Contract.md"


def test_validation_and_name_derivation() -> None:
    """Module ID validation accepts snake_case and rejects invalid identifiers."""
    assert validate_module_id("lap_analytics") == "lap_analytics"
    assert derive_class_prefix("lap_analytics") == "LapAnalytics"
    assert derive_display_name("lap_analytics") == "LapAnalytics" or (
        derive_display_name("lap_analytics") == "Lap Analytics"
    )
    assert derive_display_name("lap_analytics") == "Lap Analytics"

    for bad_id in ("My-Plugin", "123bad", "", "bad.name", "_leading", "UpperCase"):
        with pytest.raises(ValueError, match="Invalid module_id"):
            validate_module_id(bad_id)


def test_scaffold_generates_complete_workspace_and_bundled_docs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """scaffold_module creates the expected layout, valid manifest, valid Python, and SDK docs."""
    monkeypatch.chdir(tmp_path)
    target = scaffold_module(
        "lap_analytics",
        name="Lap Analytics",
        author="Track Lab",
        description="Real-time lap telemetry.",
        url="https://example.com/lap-analytics",
        update_url="https://example.com/lap-analytics/module.json",
        icon="activity",
    )

    assert target == (tmp_path / "moduslot-lap-analytics").resolve()

    expected_files = [
        target / "AGENTS.md",
        target / "README.md",
        target / "pyproject.toml",
        target / ".gitignore",
        target / "docs" / HANDBOOK_DOC,
        target / "docs" / GUIDE_DOC,
        target / "docs" / IO_CONTRACT_DOC,
        target / "lap_analytics" / "__init__.py",
        target / "lap_analytics" / "module.json",
        target / "lap_analytics" / "module.py",
        target / "lap_analytics" / "docs" / "README.md",
        target / "lap_analytics" / "docs" / "help.json",
        target / "lap_analytics" / "docs" / "help" / "overview.md",
        target / "lap_analytics" / "migrations" / "001_initial_schema.sql",
        target / "lap_analytics" / "i18n" / "en.json",
        target / "tests" / "__init__.py",
        target / "tests" / "test_contract.py",
    ]
    for path in expected_files:
        assert path.is_file(), f"Missing scaffolded file: {path}"

    manifest = json.loads((target / "lap_analytics" / "module.json").read_text(encoding="utf-8"))
    assert manifest == {
        "id": "lap_analytics",
        "name": "Lap Analytics",
        "version": "0.1.0",
        "api_version": "1.0.0",
        "description": "Real-time lap telemetry.",
        "author": "Track Lab",
        "url": "https://example.com/lap-analytics",
        "update_url": "https://example.com/lap-analytics/module.json",
        "icon": "activity",
        "entry_point": "lap_analytics.module:LapAnalyticsModule",
        "has_view": True,
        "dependencies": {},
        "soft_dependencies": {},
        "service_dependencies": [],
        "python_dependencies": [],
    }

    # Verify all generated Python files parse cleanly
    for py_file in (
        target / "lap_analytics" / "__init__.py",
        target / "lap_analytics" / "module.py",
        target / "tests" / "test_contract.py",
    ):
        ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

    # Strictly ONLY the 3 allowlisted host SDK docs are copied into <target_dir>/docs/
    assert sorted(p.name for p in (target / "docs").iterdir()) == sorted(
        scaffold_mod.SDK_DOC_FILENAMES
    )
    assert not (target / "docs" / "ModuSlot_Carrera_Digital_Manual.md").exists()
    assert not (target / "docs" / "ModuSlot_Scalextric_ARC_PRO_Manual.md").exists()
    # Core workbench help files must NOT leak into scaffolded <target_dir>/docs/
    assert not (target / "docs" / "help").exists()
    assert not (target / "docs" / "01_getting_started.md").exists()

    agents_md = (target / "AGENTS.md").read_text(encoding="utf-8")
    assert HANDBOOK_DOC in agents_md
    assert GUIDE_DOC in agents_md
    assert "_v1.0." not in agents_md
    assert "lap_analytics/docs/" in agents_md
    assert "help.json" in agents_md
    assert "v1.0.0" in agents_md
    assert "tmp_path" in agents_md

    module_docs_readme = (target / "lap_analytics" / "docs" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "lap_analytics/docs/" in module_docs_readme
    assert "docs/" in module_docs_readme

    discovered_help = HelpRegistry.discover_module_help(target / "lap_analytics", "lap_analytics")
    assert [t.id for t in discovered_help] == ["lap_analytics.overview"]
    assert "Lap Analytics" in discovered_help[0].load_markdown()


def test_docs_fallback_to_package_resources_and_empty_stub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Docs helper reads root docs/ first, falls back to package resources, then README.md stub."""
    # 1. Root docs/ missing -> falls back to importlib.resources.files("moduslot.docs")
    missing_repo_docs = tmp_path / "missing_repo_docs"
    wheel_docs = tmp_path / "wheel_docs"
    wheel_docs.mkdir()
    (wheel_docs / HANDBOOK_DOC).write_text("# Wheel Handbook\n", encoding="utf-8")
    (wheel_docs / "ModuSlot_Carrera_Digital_Manual.md").write_text("# Manual\n", encoding="utf-8")
    (wheel_docs / "help").mkdir()
    (wheel_docs / "help" / "01_getting_started.md").write_text("# Core Help\n", encoding="utf-8")

    monkeypatch.setattr(scaffold_mod, "_repo_docs_dir", lambda: missing_repo_docs)
    with patch("moduslot.cli.scaffold.importlib.resources.files", return_value=wheel_docs):
        target_fallback = scaffold_module("fallback_mod", target_dir=tmp_path / "fallback")
    assert sorted(p.name for p in (target_fallback / "docs").iterdir()) == [HANDBOOK_DOC]
    assert not (target_fallback / "docs" / "ModuSlot_Carrera_Digital_Manual.md").exists()
    assert not (target_fallback / "docs" / "help").exists()
    assert not (target_fallback / "docs" / "01_getting_started.md").exists()

    # 2. Both root docs/ and package resources missing -> logs warning & writes README.md stub
    empty_docs = tmp_path / "empty_docs"
    empty_docs.mkdir()
    monkeypatch.setattr(scaffold_mod, "_repo_docs_dir", lambda: empty_docs)
    with (
        caplog.at_level(logging.WARNING),
        patch(
            "moduslot.cli.scaffold.importlib.resources.files",
            side_effect=ModuleNotFoundError("no moduslot.docs"),
        ),
    ):
        target_stub = scaffold_module("stub_mod", target_dir=tmp_path / "stub")

    readme_stub = target_stub / "docs" / "README.md"
    assert readme_stub.is_file()
    assert "not found" in readme_stub.read_text(encoding="utf-8").lower()
    assert any(
        "No ModuSlot SDK markdown documentation found" in record.message
        for record in caplog.records
    )


def test_module_manager_discovers_and_loads_scaffolded_module(
    qapp: QApplication,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """ModuleManager discovers, validates, loads, and unloads a scaffolded module cleanly."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".moduslot"

    target = scaffold_module("pit_telemetry", target_dir=tmp_path / "pit_ws")
    db_manager = DatabaseManager()
    event_bus = EventBus()
    manager = ModuleManager(
        event_bus=event_bus,
        db_manager=db_manager,
        search_dirs=[target],
    )
    try:
        discovered = manager.discover_modules()
        assert [meta.id for meta in discovered] == ["pit_telemetry"]
        assert discovered[0].api_version == "1.0.0"
        assert discovered[0].has_view is True

        loaded = manager.load_all()
        assert loaded == ["pit_telemetry"]
        assert manager.help_registry.get_topic("pit_telemetry.overview") is not None

        mod = manager.get_module("pit_telemetry")
        assert mod is not None
        assert mod.get_id() == "pit_telemetry"
        assert mod.get_engine() is not None
        assert mod.get_view() is not None

        dock_title, dock_widget = mod.get_dock_panel()
        assert isinstance(dock_title, str)
        assert dock_widget is None

        prefs_a = mod.get_preferences_widget()
        prefs_b = mod.get_preferences_widget()
        assert prefs_a is not prefs_b
        assert callable(getattr(prefs_a, "save_settings", None))
        prefs_a.save_settings()

        assert mod.get_menu_actions() == {}
        assert mod.get_status_bar_widgets() == []
        assert mod.is_dirty() is False
        assert mod.prompt_save_dialog() is True

        # Migration table was created inside isolated_runtime_root
        conn = db_manager.get_connection("pit_telemetry")
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert "pit_telemetry_records" in tables

        assert manager.unload_module("pit_telemetry") is True
    finally:
        db_manager.close_all()


def test_no_view_flag_creates_headless_module(
    qapp: QApplication,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """--no-view sets has_view=false and get_view() returns None."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".moduslot"

    target = tmp_path / "headless_ws"
    exit_code = main(["init-module", "sensor_bridge", "--dir", str(target), "--no-view"])
    assert exit_code == 0

    manifest = json.loads((target / "sensor_bridge" / "module.json").read_text(encoding="utf-8"))
    assert manifest["has_view"] is False
    assert "url" not in manifest
    assert "update_url" not in manifest

    db_manager = DatabaseManager()
    manager = ModuleManager(
        event_bus=EventBus(),
        db_manager=db_manager,
        search_dirs=[target],
    )
    try:
        discovered = manager.discover_modules()
        assert len(discovered) == 1
        assert discovered[0].has_view is False
        assert manager.load_all() == ["sensor_bridge"]
        mod = manager.get_module("sensor_bridge")
        assert mod is not None
        assert mod.get_view() is None
        manager.unload_module("sensor_bridge")
    finally:
        db_manager.close_all()


def test_symlink_and_force_flags(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """--symlink --moduslot-home creates isolated symlink and respects --force."""
    target = tmp_path / "linked_ws"
    fake_home = tmp_path / "isolated_home"

    exit_code = main(
        [
            "init-module",
            "race_overlay",
            "--dir",
            str(target),
            "--symlink",
            "--moduslot-home",
            str(fake_home),
        ]
    )
    assert exit_code == 0
    out = capsys.readouterr().out
    assert str(target.resolve()) in out

    link_path = fake_home / "modules" / "race_overlay"
    assert link_path.is_symlink()
    assert link_path.resolve() == (target / "race_overlay").resolve()

    # Re-running without --force fails because target directory is non-empty
    exit_code_dup = main(
        [
            "init-module",
            "race_overlay",
            "--dir",
            str(target),
            "--symlink",
            "--moduslot-home",
            str(fake_home),
        ]
    )
    assert exit_code_dup != 0
    err = capsys.readouterr().err
    assert "already exists" in err

    # Re-running with --force succeeds and replaces symlink cleanly
    exit_code_force = main(
        [
            "init-module",
            "race_overlay",
            "--dir",
            str(target),
            "--symlink",
            "--moduslot-home",
            str(fake_home),
            "--force",
        ]
    )
    assert exit_code_force == 0
    assert link_path.is_symlink()

    # Non-symlink directory at symlink location raises FileExistsError even with --force
    blocking_home = tmp_path / "blocking_home"
    blocking_dir = blocking_home / "modules" / "race_overlay"
    blocking_dir.mkdir(parents=True)
    with pytest.raises(FileExistsError, match="Cannot replace non-symlink"):
        scaffold_module(
            "race_overlay",
            target_dir=tmp_path / "other_ws",
            symlink=True,
            moduslot_home=blocking_home,
            force=True,
        )

    # Existing symlink without --force raises FileExistsError
    with pytest.raises(FileExistsError, match="Symlink target already exists"):
        scaffold_module(
            "race_overlay",
            target_dir=tmp_path / "third_ws",
            symlink=True,
            moduslot_home=fake_home,
            force=False,
        )


def test_cli_rejects_invalid_module_id_and_file_target(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invalid module_id or non-directory target path exits non-zero with stderr message."""
    for bad_id in ("My-Plugin", "123bad"):
        code = main(["init-module", bad_id, "--dir", str(tmp_path / "out")])
        assert code == 1
        err = capsys.readouterr().err
        assert "Invalid module_id" in err

    file_target = tmp_path / "not_a_dir"
    file_target.write_text("occupied", encoding="utf-8")
    code = main(["init-module", "valid_mod", "--dir", str(file_target)])
    assert code == 1
    assert "not a directory" in capsys.readouterr().err


def test_init_module_has_zero_gui_and_mqtt_side_effects(tmp_path: Path) -> None:
    """Running init-module never instantiates QApplication or MqttService."""
    target = tmp_path / "headless_cli_ws"
    with (
        patch("moduslot.__main__.bootstrap_application") as mock_bootstrap,
        patch("moduslot.__main__.ModuSlotApplication") as mock_app,
        patch("moduslot.__main__.get_mqtt_service") as mock_mqtt,
    ):
        exit_code = main(["init-module", "zero_gui_mod", "--dir", str(target)])

    assert exit_code == 0
    mock_bootstrap.assert_not_called()
    mock_app.assert_not_called()
    mock_mqtt.assert_not_called()

    # Subprocess smoke test via python -m moduslot init-module
    sub_target = tmp_path / "subprocess_ws"
    proc = subprocess.run(
        [sys.executable, "-m", "moduslot", "init-module", "sub_mod", "--dir", str(sub_target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (sub_target / "sub_mod" / "module.json").is_file()
    assert (sub_target / "docs" / HANDBOOK_DOC).is_file()


def test_generated_workspace_contract_tests_and_ruff_pass(tmp_path: Path) -> None:
    """The scaffolded repository passes its own pytest contract suite and ruff out of the box."""
    target = scaffold_module("telemetry_hub", target_dir=tmp_path / "telemetry_hub_ws")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{target}{os.pathsep}{existing_py}" if existing_py else str(target)
    pytest_proc = subprocess.run(
        [sys.executable, "-m", "pytest"],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert pytest_proc.returncode == 0, f"{pytest_proc.stdout}\n{pytest_proc.stderr}"


@pytest.mark.parametrize("has_view", [True, False])
def test_scaffolded_workspace_passes_ruff_check_and_format(
    tmp_path: Path,
    has_view: bool,
) -> None:
    """Scaffolded workspaces pass ruff check and ruff format --check with zero manual fixes."""
    suffix = "view" if has_view else "headless"
    module_id = f"telemetry_{suffix}"
    target = scaffold_module(
        module_id,
        target_dir=tmp_path / f"{module_id}_ws",
        has_view=has_view,
    )

    venv_ruff = Path(sys.executable).parent / "ruff"
    ruff_bin = str(venv_ruff) if venv_ruff.is_file() else (shutil.which("ruff") or "ruff")

    check_proc = subprocess.run(
        [ruff_bin, "check", "."],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_proc.returncode == 0, f"{check_proc.stdout}\n{check_proc.stderr}"

    format_proc = subprocess.run(
        [ruff_bin, "format", "--check", "."],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
    )
    assert format_proc.returncode == 0, f"{format_proc.stdout}\n{format_proc.stderr}"


def test_sdk_docs_single_source_of_truth_in_root_docs() -> None:
    """Root docs/ is the sole source of truth for SDK docs; src/moduslot/docs/ has no duplicates."""
    repo_root = Path(__file__).resolve().parents[2]
    repo_docs = repo_root / "docs"
    pkg_docs = repo_root / "src" / "moduslot" / "docs"

    # Zero duplicate top-level *.md files under src/moduslot/docs/
    assert sorted(p.name for p in pkg_docs.glob("*.md")) == []
    # Core Help Browser pages remain intact under src/moduslot/docs/help/
    assert (pkg_docs / "help" / "01_getting_started.md").is_file()

    assert (repo_docs / IO_CONTRACT_DOC).is_file()
    for doc_name in (HANDBOOK_DOC, GUIDE_DOC):
        repo_text = (repo_docs / doc_name).read_text(encoding="utf-8")
        for required_token in (
            "ToolButtonIconOnly",
            "ToolButtonTextOnly",
            "ToolButtonTextBesideIcon",
            "i18n/en.json",
            "IconManager",
        ):
            assert required_token in repo_text


def test_scaffolded_agents_md_and_module_enforce_ui_and_i18n_standards(tmp_path: Path) -> None:
    """Generated AGENTS.md and starter module enforce sidebar icon, toolbar parity, and i18n."""
    target = scaffold_module("race_telemetry", target_dir=tmp_path / "race_telemetry_ws")

    agents_text = (target / "AGENTS.md").read_text(encoding="utf-8")
    for expected in (
        "Sidebar Icon",
        "has_view",
        "IconManager",
        "ToolButtonIconOnly",
        "ToolButtonTextOnly",
        "ToolButtonTextBesideIcon",
        "i18n/en.json",
        "i18n.t(",
    ):
        assert expected in agents_text

    en_json = json.loads(
        (target / "race_telemetry" / "i18n" / "en.json").read_text(encoding="utf-8")
    )
    module_py = (target / "race_telemetry" / "module.py").read_text(encoding="utf-8")
    for key in (
        "race_telemetry.title",
        "race_telemetry.dock_title",
        "race_telemetry.settings_title",
    ):
        assert key in en_json
        assert key in module_py
    assert "get_i18n().t(" in module_py
