"""Automated Help completeness, schema integrity, and cross-link guardrail tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

from moduslot.core.help import HelpRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULES_DIR = REPO_ROOT / "modules"
CORE_HELP_DIR = REPO_ROOT / "src" / "moduslot" / "docs" / "help"
_HELP_LINK_RE = re.compile(r"moduslot-help://([A-Za-z0-9_.-]+)")


def _discover_builtin_module_dirs() -> list[Path]:
    """Return every built-in module directory containing a ``module.json`` manifest."""
    return sorted(
        entry
        for entry in MODULES_DIR.iterdir()
        if entry.is_dir() and (entry / "module.json").is_file()
    )


def test_core_workbench_help_pages_complete() -> None:
    """Core help covers Getting Started, Menus & Shortcuts, Preferences, and CLI/Troubleshooting."""
    core_topics = HelpRegistry.discover_core_help(CORE_HELP_DIR)
    core_ids = {topic.id for topic in core_topics}

    required_core_ids = {
        "getting_started",
        "menus_and_shortcuts",
        "preferences_reference",
        "cli_and_troubleshooting",
    }
    missing = required_core_ids - core_ids
    assert not missing, f"Missing required core help pages: {sorted(missing)}"

    for topic in core_topics:
        assert topic.title.strip() != ""
        assert topic.content_path is not None
        assert topic.content_path.is_file()
        assert topic.content_path.stat().st_size > 100, (
            f"Core help file {topic.content_path} is too short (<= 100 bytes)"
        )


def test_every_builtin_module_has_valid_help_manual() -> None:
    """Every built-in module (including headless modules) has valid help.json and >100B Markdown."""
    module_dirs = _discover_builtin_module_dirs()
    assert module_dirs, "Expected built-in modules under modules/"

    for module_dir in module_dirs:
        manifest = json.loads((module_dir / "module.json").read_text(encoding="utf-8"))
        module_id = str(manifest["id"])

        help_json = module_dir / "docs" / "help.json"
        assert help_json.is_file(), f"Missing {help_json.relative_to(REPO_ROOT)}"

        raw = json.loads(help_json.read_text(encoding="utf-8"))
        assert isinstance(raw, dict) and isinstance(raw.get("topics"), list)
        assert raw["topics"], f"{help_json.relative_to(REPO_ROOT)} has no topics"

        for entry in raw["topics"]:
            assert str(entry.get("id", "")).strip(), f"Empty topic id in {help_json}"
            assert str(entry.get("title", "")).strip(), f"Empty topic title in {help_json}"
            rel_file = str(entry.get("file", "")).strip()
            assert rel_file, f"Missing 'file' for topic {entry!r} in {help_json}"
            md_path = (module_dir / "docs" / rel_file).resolve()
            assert md_path.is_file(), (
                f"Missing help Markdown file {md_path} referenced in {help_json}"
            )
            assert md_path.stat().st_size > 100, (
                f"Help Markdown file {md_path} is too short (<= 100 bytes)"
            )

        discovered = HelpRegistry.discover_module_help(module_dir, module_id)
        assert len(discovered) == len(raw["topics"]), (
            f"Not all topics in {help_json.relative_to(REPO_ROOT)} were discovered"
        )


def test_all_moduslot_help_links_resolve_to_registered_topics() -> None:
    """Every ``moduslot-help://<topic_id>`` link across core and module docs resolves cleanly."""
    registry = HelpRegistry()
    core_topics = HelpRegistry.discover_core_help(CORE_HELP_DIR)
    registry.register_core_topics(core_topics)

    all_topics = list(core_topics)
    for module_dir in _discover_builtin_module_dirs():
        manifest = json.loads((module_dir / "module.json").read_text(encoding="utf-8"))
        module_id = str(manifest["id"])
        module_name = str(manifest.get("name", module_id))
        topics = HelpRegistry.discover_module_help(module_dir, module_id)
        registry.register_module_topics(module_id, module_name, topics)
        all_topics.extend(topics)

    broken_links: list[str] = []
    for topic in all_topics:
        markdown = topic.load_markdown()
        for match in _HELP_LINK_RE.finditer(markdown):
            target_id = match.group(1)
            if registry.get_topic(target_id) is None:
                broken_links.append(f"{topic.id} -> moduslot-help://{target_id}")

    assert broken_links == [], "Broken moduslot-help:// links detected:\n" + "\n".join(broken_links)
