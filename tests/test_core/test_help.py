"""Unit and integration tests for HelpTopic, HelpRegistry, and ModuleManager help hooks."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from moduslot.core.help import (
    HelpRegistry,
    HelpTopic,
    get_help_registry,
    reset_help_registry,
)
from moduslot.modules.loader import ModuleManager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_help_topic_load_markdown_and_missing_file_fallback(tmp_path: Path) -> None:
    """HelpTopic reads UTF-8 files, falls back to inline Markdown, and handles missing files."""
    md_file = tmp_path / "guide.md"
    md_file.write_text("# Hello Help\n\nBody text.", encoding="utf-8")

    file_topic = HelpTopic(id="guide", title="Guide", content_path=md_file)
    assert "Hello Help" in file_topic.load_markdown()

    inline_topic = HelpTopic(id="inline", title="Inline", content_markdown="# Inline Doc")
    assert inline_topic.load_markdown() == "# Inline Doc"

    empty_topic = HelpTopic(id="empty", title="Empty")
    assert empty_topic.load_markdown() == ""

    missing_topic = HelpTopic(id="missing", title="Missing", content_path=tmp_path / "nope.md")
    loaded = missing_topic.load_markdown()
    assert "Missing" in loaded
    assert "could not be loaded" in loaded


def test_registry_core_and_module_registration_sorting_and_unregistration() -> None:
    """HelpRegistry namespaces module IDs, sorts by order/title, and unregisters cleanly."""
    registry = HelpRegistry()
    registry.register_core_topics(
        [
            HelpTopic(id="shortcuts", title="Shortcuts", content_markdown="# Shortcuts", order=30),
            HelpTopic(id="start", title="Getting Started", content_markdown="# Start", order=10),
            HelpTopic(
                id="sub_start",
                title="First Steps",
                content_markdown="# First Steps",
                order=20,
                parent_id="start",
            ),
        ]
    )

    core = registry.get_core_topics()
    assert [t.id for t in core] == ["start", "sub_start", "shortcuts"]
    assert core[1].parent_id == "start"

    registry.register_module_topics(
        "alpha_mod",
        "Alpha Module",
        [
            HelpTopic(
                id="details",
                title="Details",
                content_markdown="Details body",
                order=20,
                parent_id="overview",
            ),
            HelpTopic(
                id="overview",
                title="Overview",
                content_markdown="Overview body",
                order=10,
                keywords=["intro"],
            ),
        ],
        icon="cpu",
    )
    registry.register_module_topics(
        "beta_mod",
        "Beta Module",
        [HelpTopic(id="beta_mod.home", title="Beta Home", content_markdown="Beta", order=5)],
    )

    assert registry.get_topic("alpha_mod.overview") is not None
    details = registry.get_topic("alpha_mod.details")
    assert details is not None
    assert details.parent_id == "alpha_mod.overview"
    assert details.module_id == "alpha_mod"

    default_alpha = registry.get_default_topic_for_module("alpha_mod")
    assert default_alpha is not None
    assert default_alpha.id == "alpha_mod.overview"
    assert registry.get_default_topic_for_module("unknown") is None

    sections = registry.get_module_sections()
    assert [s.module_id for s in sections] == ["alpha_mod", "beta_mod"]
    assert sections[0].icon == "cpu"

    registry.unregister_module_topics("alpha_mod")
    assert registry.get_topic("alpha_mod.overview") is None
    assert [s.module_id for s in registry.get_module_sections()] == ["beta_mod"]

    registry.clear()
    assert registry.get_core_topics() == []
    assert registry.get_module_sections() == []


def test_discover_module_help_json_traversal_guard_and_md_fallback(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """discover_module_help loads help.json, blocks traversal, and falls back to docs/help/*.md."""
    # 1. Valid help.json + traversal attempt
    mod_a = tmp_path / "mod_a"
    help_dir = mod_a / "docs" / "help"
    help_dir.mkdir(parents=True)
    (help_dir / "intro.md").write_text("# Intro\n\nWelcome to Mod A.", encoding="utf-8")
    (tmp_path / "secret.md").write_text("TOP SECRET", encoding="utf-8")

    (mod_a / "docs" / "help.json").write_text(
        json.dumps(
            {
                "topics": [
                    {
                        "id": "intro",
                        "title": "Introduction",
                        "file": "help/intro.md",
                        "order": 10,
                        "keywords": ["basics"],
                    },
                    {
                        "id": "escape",
                        "title": "Escape Attempt",
                        "file": "../../secret.md",
                        "order": 20,
                    },
                    {
                        "id": "abs_escape",
                        "title": "Absolute Path",
                        "file": str(tmp_path / "secret.md"),
                        "order": 30,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        topics_a = HelpRegistry.discover_module_help(mod_a, "mod_a")
    assert [t.id for t in topics_a] == ["mod_a.intro"]
    assert topics_a[0].keywords == ["basics"]
    assert any("escaping docs root" in r.message for r in caplog.records)

    # 2. Fallback to docs/help/*.md when help.json is absent
    mod_b = tmp_path / "mod_b"
    mod_b_help = mod_b / "docs" / "help"
    mod_b_help.mkdir(parents=True)
    (mod_b_help / "01_quick_start.md").write_text(
        "# Quick Start Guide\n\nStep 1.",
        encoding="utf-8",
    )
    (mod_b_help / "02_advanced_tips.md").write_text("No heading line here.", encoding="utf-8")

    topics_b = HelpRegistry.discover_module_help(mod_b, "mod_b")
    assert len(topics_b) == 2
    assert topics_b[0].id == "mod_b.quick_start"
    assert topics_b[0].title == "Quick Start Guide"
    assert topics_b[1].id == "mod_b.advanced_tips"
    assert topics_b[1].title == "Advanced Tips"

    # 3. Malformed help.json returns empty list safely
    mod_c = tmp_path / "mod_c"
    (mod_c / "docs").mkdir(parents=True)
    (mod_c / "docs" / "help.json").write_text("{not valid json", encoding="utf-8")
    assert HelpRegistry.discover_module_help(mod_c, "mod_c") == []


def test_search_matches_titles_keywords_and_body_with_ranking() -> None:
    """search() ranks title > keyword > body matches and returns non-empty snippets."""
    registry = HelpRegistry()
    registry.register_core_topics(
        [
            HelpTopic(
                id="body_hit",
                title="General Guide",
                content_markdown="Use the magnetic snapping feature for precision.",
                order=10,
            ),
            HelpTopic(
                id="kw_hit",
                title="Placement Tools",
                content_markdown="Align pieces cleanly.",
                keywords=["snapping", "ports"],
                order=20,
            ),
            HelpTopic(
                id="title_hit",
                title="Snapping Reference",
                content_markdown="Details on tolerances.",
                order=30,
            ),
        ]
    )

    assert registry.search("   ") == []
    hits = registry.search("snapping")
    assert [h.topic.id for h in hits] == ["title_hit", "kw_hit", "body_hit"]
    assert "snapping" in hits[2].snippet.lower()


def test_core_and_builtin_module_help_docs_discover_cleanly() -> None:
    """Bundled core help pages and built-in module docs/help.json files load cleanly."""
    core_topics = HelpRegistry.discover_core_help()
    assert len(core_topics) >= 3
    for topic in core_topics:
        assert topic.load_markdown().strip() != ""

    for mod_id in ("parts_manager", "spaces", "track_designer"):
        topics = HelpRegistry.discover_module_help(REPO_ROOT / "modules" / mod_id, mod_id)
        assert topics, f"Expected help topics for built-in module {mod_id}"
        assert topics[0].load_markdown().strip() != ""

    reset_help_registry()
    reg_a = get_help_registry()
    reg_b = get_help_registry()
    assert reg_a is reg_b
    reset_help_registry()


def test_module_manager_programmatic_and_declarative_help_lifecycle(
    qapp: QApplication,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """ModuleManager registers programmatic/declarative help and unregisters on disable/unload."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".moduslot"

    plugins_dir = tmp_path / "plugins"

    # Programmatic help module
    prog_dir = plugins_dir / "prog_help_mod"
    prog_dir.mkdir(parents=True)
    (prog_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "prog_help_mod",
                "name": "Programmatic Help",
                "version": "1.0.0",
                "entry_point": "module.py:ProgHelpModule",
                "has_view": False,
            }
        ),
        encoding="utf-8",
    )
    (prog_dir / "module.py").write_text(
        """
from __future__ import annotations

from moduslot.core.help import HelpTopic
from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class ProgEngine(BaseEngine):
    pass


class ProgHelpModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return ProgEngine()

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        del engine
        return None

    def get_help_topics(self) -> list[HelpTopic]:
        return [
            HelpTopic(
                id="custom_topic",
                title="Custom Programmatic Topic",
                content_markdown="# Programmatic Help",
                order=10,
            )
        ]

    def get_active_help_topic_id(self) -> str | None:
        return "prog_help_mod.custom_topic"
""".lstrip(),
        encoding="utf-8",
    )

    # Declarative help.json module
    decl_dir = plugins_dir / "decl_help_mod"
    (decl_dir / "docs" / "help").mkdir(parents=True)
    (decl_dir / "docs" / "help" / "overview.md").write_text(
        "# Declarative Overview\n\nAuto-discovered help.",
        encoding="utf-8",
    )
    (decl_dir / "docs" / "help.json").write_text(
        json.dumps(
            {
                "topics": [
                    {
                        "id": "overview",
                        "title": "Declarative Overview",
                        "file": "help/overview.md",
                        "order": 10,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (decl_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "decl_help_mod",
                "name": "Declarative Help",
                "version": "1.0.0",
                "entry_point": "module.py:DeclHelpModule",
                "has_view": False,
            }
        ),
        encoding="utf-8",
    )
    (decl_dir / "module.py").write_text(
        """
from __future__ import annotations

from moduslot.modules.base import BaseEngine, BaseModule, BaseView


class DeclEngine(BaseEngine):
    pass


class DeclHelpModule(BaseModule):
    def create_engine(self) -> BaseEngine:
        return DeclEngine()

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        del engine
        return None
""".lstrip(),
        encoding="utf-8",
    )

    registry = HelpRegistry()
    db_manager = DatabaseManager()
    manager = ModuleManager(
        event_bus=EventBus(),
        db_manager=db_manager,
        search_dirs=[plugins_dir],
        help_registry=registry,
    )
    try:
        manager.discover_modules()
        loaded = manager.load_all()
        assert set(loaded) == {"prog_help_mod", "decl_help_mod"}

        assert registry.get_topic("prog_help_mod.custom_topic") is not None
        assert registry.get_topic("decl_help_mod.overview") is not None

        # Disabling unregisters module help; re-enabling re-registers it
        assert manager.set_module_enabled("decl_help_mod", False, force=True) is True
        assert registry.get_topic("decl_help_mod.overview") is None

        assert manager.set_module_enabled("decl_help_mod", True) is True
        assert registry.get_topic("decl_help_mod.overview") is not None

        # Unloading unregisters module help
        assert manager.unload_module("prog_help_mod") is True
        assert registry.get_topic("prog_help_mod.custom_topic") is None
    finally:
        manager.teardown_all()
        db_manager.close_all()
