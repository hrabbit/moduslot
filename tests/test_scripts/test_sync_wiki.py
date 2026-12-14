"""Unit tests for the automated GitHub Wiki staging script (scripts/sync_wiki.py)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


def _load_sync_wiki_module() -> Any:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "sync_wiki.py"
    spec = importlib.util.spec_from_file_location("moduslot_sync_wiki", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _build_fixture_repo(root: Path) -> None:
    (root / "docs").mkdir(parents=True)
    (root / "src" / "moduslot" / "docs" / "help").mkdir(parents=True)
    (root / "modules" / "parts_manager" / "docs" / "help").mkdir(parents=True)
    (root / "modules" / "track_designer" / "docs" / "help").mkdir(parents=True)

    (root / "docs" / "ModuSlot_Module_Developer_Handbook.md").write_text(
        "# ModuSlot Module Developer Handbook\n\n"
        "See [I/O Contract](ModuSlot_IO_Discovery_Contract.md#topics) and "
        "[Loader](src/moduslot/modules/loader.py) and "
        "[External](https://example.com).\n\n"
        "```markdown\n[KeepInFence](ModuSlot_IO_Discovery_Contract.md)\n```\n",
        encoding="utf-8",
    )
    (root / "docs" / "ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md").write_text(
        "# Third-Party Module SDK & Scaffold Guide\n\nGuide body.\n",
        encoding="utf-8",
    )
    (root / "docs" / "ModuSlot_IO_Discovery_Contract.md").write_text(
        "# ModuSlot I/O Discovery Contract\n\nContract body.\n",
        encoding="utf-8",
    )

    (root / "src" / "moduslot" / "docs" / "help" / "images").mkdir(parents=True)
    (root / "src" / "moduslot" / "docs" / "help" / "images" / "workbench.png").write_bytes(
        b"\x89PNG\r\n\x1a\nfake-core-png"
    )
    (root / "src" / "moduslot" / "docs" / "help" / "01_getting_started.md").write_text(
        "# Getting Started\n\nStart here.\n\n![Workbench](images/workbench.png)\n",
        encoding="utf-8",
    )
    (root / "src" / "moduslot" / "docs" / "help" / "02_menus_and_shortcuts.md").write_text(
        "# Menus & Shortcuts\n\nShortcuts.\n",
        encoding="utf-8",
    )

    (
        root / "modules" / "parts_manager" / "docs" / "ModuSlot_Parts_Manager_Catalog_Manual.md"
    ).write_text(
        "# Parts Manager Catalog Manual\n\n"
        "Implementation: [Engine](modules/parts_manager/engine.py).\n",
        encoding="utf-8",
    )
    (root / "modules" / "parts_manager" / "docs" / "README.md").write_text(
        "# Stub\nShort boilerplate.\n",
        encoding="utf-8",
    )
    (root / "modules" / "parts_manager" / "docs" / "help" / "overview.md").write_text(
        "# Parts Manager Overview\n\n"
        "See [Track Overview](moduslot-help://track_designer.overview#intro).\n",
        encoding="utf-8",
    )
    (root / "modules" / "track_designer" / "docs" / "help" / "images").mkdir(parents=True)
    (root / "modules" / "track_designer" / "docs" / "help" / "images" / "sensors.png").write_bytes(
        b"\x89PNG\r\n\x1a\nfake-track-png"
    )
    (root / "modules" / "track_designer" / "docs" / "help" / "overview.md").write_text(
        "# Track Designer Overview\n\nDesign tracks.\n\n![Sensors](images/sensors.png)\n",
        encoding="utf-8",
    )


def test_sync_wiki_mapping_link_rewriting_and_idempotency(tmp_path: Path) -> None:
    """sync_wiki stages mapped pages, rewrites links, generates Home/_Sidebar, and is idempotent."""
    sync_wiki = _load_sync_wiki_module()
    repo_root = tmp_path / "repo"
    out_dir = tmp_path / "wiki_out"
    _build_fixture_repo(repo_root)

    exit_code = sync_wiki.main(
        [
            "--repo-root",
            str(repo_root),
            "--output-dir",
            str(out_dir),
            "--repo",
            "hrabbit/moduslot",
            "--server-url",
            "https://github.com",
            "--branch",
            "main",
        ]
    )
    assert exit_code == 0

    staged_names = sorted(p.name for p in out_dir.glob("*.md"))
    assert staged_names == [
        "Help-Getting-Started.md",
        "Help-Menus-And-Shortcuts.md",
        "Home.md",
        "IO-Discovery-Contract.md",
        "Module-Developer-Handbook.md",
        "Parts-Manager-Catalog-Manual.md",
        "Parts-Manager-Overview.md",
        "Third-Party-Module-SDK-Scaffold-Guide.md",
        "Track-Designer-Overview.md",
        "_Sidebar.md",
    ]
    # Trivial README.md stub was skipped
    assert not (out_dir / "README.md").exists()

    # Verify intra-doc, source blob, external, and fenced links
    handbook = (out_dir / "Module-Developer-Handbook.md").read_text(encoding="utf-8")
    assert handbook.startswith(sync_wiki.SYNC_MARKER)
    assert "[I/O Contract](IO-Discovery-Contract#topics)" in handbook
    assert (
        "[Loader](https://github.com/hrabbit/moduslot/blob/main/src/moduslot/modules/loader.py)"
        in handbook
    )
    assert "[External](https://example.com)" in handbook
    assert "[KeepInFence](ModuSlot_IO_Discovery_Contract.md)" in handbook

    manual = (out_dir / "Parts-Manager-Catalog-Manual.md").read_text(encoding="utf-8")
    assert (
        "[Engine](https://github.com/hrabbit/moduslot/blob/main/modules/parts_manager/engine.py)"
        in manual
    )

    parts_help = (out_dir / "Parts-Manager-Overview.md").read_text(encoding="utf-8")
    assert "[Track Overview](Track-Designer-Overview#intro)" in parts_help

    # Verify Home.md and _Sidebar.md two-audience structure, navigation links, and sort order
    home = (out_dir / "Home.md").read_text(encoding="utf-8")
    sidebar = (out_dir / "_Sidebar.md").read_text(encoding="utf-8")
    assert "## Using ModuSlot (End-User Guides)" in home
    assert "## Extending ModuSlot (Developer & Technical Docs)" in home
    assert "### User Guides" in sidebar
    assert "### Developer Docs" in sidebar
    assert "[Getting Started](Help-Getting-Started)" in home
    assert "[ModuSlot Module Developer Handbook](Module-Developer-Handbook)" in home
    assert sidebar.index("Help-Getting-Started") < sidebar.index("Help-Menus-And-Shortcuts")
    assert "[Parts Manager Catalog Manual](Parts-Manager-Catalog-Manual)" in sidebar
    assert "[Track Designer Overview](Track-Designer-Overview)" in sidebar

    # Verify relative images/ links rewritten to assets/<scope>/ and PNG files mirrored
    getting_started = (out_dir / "Help-Getting-Started.md").read_text(encoding="utf-8")
    track_overview = (out_dir / "Track-Designer-Overview.md").read_text(encoding="utf-8")
    assert "![Workbench](assets/core/workbench.png)" in getting_started
    assert "![Sensors](assets/track_designer/sensors.png)" in track_overview
    assert (out_dir / "assets" / "core" / "workbench.png").is_file()
    assert (out_dir / "assets" / "track_designer" / "sensors.png").is_file()

    # Verify --check passes on valid fixture repo
    assert sync_wiki.main(["--repo-root", str(repo_root), "--check"]) == 0

    # Verify idempotency (second run produces byte-for-byte identical output)
    snapshot_before = {p.name: p.read_bytes() for p in out_dir.glob("*.md")}
    sync_wiki.stage_wiki(
        repo_root=repo_root,
        output_dir=out_dir,
        repo="hrabbit/moduslot",
        server_url="https://github.com",
        branch="main",
    )
    snapshot_after = {p.name: p.read_bytes() for p in out_dir.glob("*.md")}
    assert snapshot_after == snapshot_before

    # Verify --check fails when a help markdown references a missing image
    root_missing = repo_root / "src" / "moduslot" / "docs" / "help" / "02_menus_and_shortcuts.md"
    root_missing.write_text(
        "# Menus & Shortcuts\n\n![Broken](images/missing.png)\n",
        encoding="utf-8",
    )
    assert sync_wiki.main(["--repo-root", str(repo_root), "--check"]) == 1


def test_sync_wiki_stages_real_repository_docs_cleanly(tmp_path: Path) -> None:
    """Running stage_wiki against the real ModuSlot repository succeeds cleanly."""
    sync_wiki = _load_sync_wiki_module()
    real_repo = Path(__file__).resolve().parents[2]
    out_dir = tmp_path / "real_wiki"

    written = sync_wiki.stage_wiki(
        repo_root=real_repo,
        output_dir=out_dir,
        repo="hrabbit/moduslot",
    )
    assert len(written) >= 15
    assert (out_dir / "Home.md").is_file()
    assert (out_dir / "_Sidebar.md").is_file()
    assert (out_dir / "Module-Developer-Handbook.md").is_file()
    assert (out_dir / "Third-Party-Module-SDK-Scaffold-Guide.md").is_file()
    assert (out_dir / "IO-Discovery-Contract.md").is_file()
    assert (out_dir / "Help-Getting-Started.md").is_file()
    assert (out_dir / "Carrera-Digital-Manual.md").is_file()
    assert (out_dir / "Scalextric-ARC-PRO-Manual.md").is_file()
    assert (out_dir / "assets" / "core" / "main-workbench.png").is_file()
    assert (out_dir / "assets" / "track_designer" / "track-properties-sensors.png").is_file()
    assert (out_dir / "assets" / "esp32_relay" / "preferences-esp32-relay.png").is_file()
    assert (out_dir / "assets" / "iosimulator" / "io-simulator.png").is_file()
    assert sync_wiki.main(["--repo-root", str(real_repo), "--check"]) == 0
