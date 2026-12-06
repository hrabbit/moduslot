"""Generic, extensible HelpTopic model and HelpRegistry for ModuSlot."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from moduslot.core.logger import get_logger

_logger = get_logger("core.help")

_LEADING_NUM_RE = re.compile(r"^(\d+)[_-]+(.+)$")
_HEADING_RE = re.compile(r"^\s*#\s+(.+?)\s*$")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(slots=True)
class HelpTopic:
    """A single navigable Markdown help topic."""

    id: str
    title: str
    content_path: Path | None = None
    content_markdown: str | None = None
    category: str = "General"
    order: int = 100
    keywords: list[str] = field(default_factory=list)
    parent_id: str | None = None
    module_id: str | None = None

    def load_markdown(self) -> str:
        """Load UTF-8 Markdown from ``content_path`` or fall back to ``content_markdown``."""
        if self.content_path is not None:
            try:
                return self.content_path.read_text(encoding="utf-8")
            except OSError as exc:
                _logger.warning(
                    "Unable to read help topic %r from %s: %s",
                    self.id,
                    self.content_path,
                    exc,
                )
                return (
                    f"# {self.title}\n\n"
                    f"*Help content could not be loaded from `{self.content_path.name}`.*"
                )
        return self.content_markdown or ""


@dataclass(frozen=True, slots=True)
class ModuleHelpSection:
    """A module's registered help section for display in the Help Browser."""

    module_id: str
    module_name: str
    icon: str
    topics: tuple[HelpTopic, ...]


@dataclass(frozen=True, slots=True)
class HelpSearchResult:
    """A ranked full-text search hit across registered help topics."""

    topic: HelpTopic
    section_label: str
    score: int
    snippet: str


def _normalize_topic_id(raw_id: str, module_id: str | None) -> str:
    """Normalize a topic identifier, prefixing with ``<module_id>.`` when needed."""
    cleaned = raw_id.strip()
    if not module_id:
        return cleaned
    prefix = f"{module_id}."
    if cleaned.startswith(prefix):
        return cleaned
    return f"{prefix}{cleaned}"


def _extract_heading_and_order(md_path: Path, default_order: int) -> tuple[str, str, int]:
    """Derive ``(topic_id, title, order)`` from a Markdown file and its filename stem."""
    stem = md_path.stem
    match = _LEADING_NUM_RE.match(stem)
    if match:
        order = int(match.group(1)) * 10
        raw_slug = match.group(2)
    else:
        order = default_order
        raw_slug = stem

    topic_id = re.sub(r"[^a-z0-9_]+", "_", raw_slug.lower()).strip("_") or "topic"
    fallback_title = " ".join(part.capitalize() for part in re.split(r"[_-]+", raw_slug) if part)
    title = fallback_title or stem

    try:
        for line in md_path.read_text(encoding="utf-8").splitlines():
            heading = _HEADING_RE.match(line)
            if heading:
                title = heading.group(1).strip()
                break
    except OSError:
        pass

    return topic_id, title, order


def _safe_resolve_under(base_dir: Path, relative_file: str) -> Path | None:
    """Resolve ``relative_file`` under ``base_dir``, returning ``None`` on path traversal."""
    if not relative_file or not relative_file.strip():
        return None
    raw_path = Path(relative_file)
    if raw_path.is_absolute():
        _logger.warning("Rejected absolute help file path: %r", relative_file)
        return None
    resolved_base = base_dir.resolve()
    resolved_target = (resolved_base / raw_path).resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError:
        _logger.warning(
            "Rejected help file path escaping docs root (%s): %r",
            resolved_base,
            relative_file,
        )
        return None
    return resolved_target


def _build_snippet(body: str, query_lower: str, max_len: int = 120) -> str:
    """Extract a concise plain-text snippet centered around the first match in ``body``."""
    compact = _WHITESPACE_RE.sub(" ", body).strip()
    if not compact:
        return ""
    idx = compact.lower().find(query_lower)
    if idx < 0:
        return compact[:max_len] + ("..." if len(compact) > max_len else "")
    start = max(0, idx - 35)
    end = min(len(compact), idx + len(query_lower) + 65)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{compact[start:end].strip()}{suffix}"


def _core_help_dir() -> Path:
    """Return the built-in core workbench help directory under ``moduslot/docs/help``."""
    return Path(__file__).resolve().parents[1] / "docs" / "help"


class HelpRegistry:
    """Central registry for core workbench and module-contributed help topics."""

    def __init__(self) -> None:
        self._core_topics: dict[str, HelpTopic] = {}
        self._module_meta: dict[str, tuple[str, str]] = {}
        self._module_topics: dict[str, dict[str, HelpTopic]] = {}

    def register_core_topics(self, topics: Sequence[HelpTopic]) -> None:
        """Register one or more core workbench help topics."""
        for topic in topics:
            tid = _normalize_topic_id(topic.id, None)
            if not tid:
                continue
            parent = _normalize_topic_id(topic.parent_id, None) if topic.parent_id else None
            normalized = HelpTopic(
                id=tid,
                title=topic.title.strip() or tid,
                content_path=topic.content_path,
                content_markdown=topic.content_markdown,
                category=topic.category or "General",
                order=topic.order,
                keywords=list(topic.keywords),
                parent_id=parent,
                module_id=None,
            )
            self._core_topics[tid] = normalized

    def register_module_topics(
        self,
        module_id: str,
        module_name: str,
        topics: Sequence[HelpTopic],
        icon: str = "puzzle",
    ) -> None:
        """Register or replace all help topics belonging to ``module_id``."""
        mod_id = module_id.strip()
        if not mod_id:
            return
        if not topics:
            self.unregister_module_topics(mod_id)
            return

        normalized_map: dict[str, HelpTopic] = {}
        for topic in topics:
            tid = _normalize_topic_id(topic.id, mod_id)
            if not tid:
                continue
            parent = _normalize_topic_id(topic.parent_id, mod_id) if topic.parent_id else None
            normalized_map[tid] = HelpTopic(
                id=tid,
                title=topic.title.strip() or tid,
                content_path=topic.content_path,
                content_markdown=topic.content_markdown,
                category=topic.category or module_name or "General",
                order=topic.order,
                keywords=list(topic.keywords),
                parent_id=parent,
                module_id=mod_id,
            )

        if not normalized_map:
            self.unregister_module_topics(mod_id)
            return

        self._module_meta[mod_id] = (module_name.strip() or mod_id, icon or "puzzle")
        self._module_topics[mod_id] = normalized_map

    def unregister_module_topics(self, module_id: str) -> None:
        """Remove all registered help topics for ``module_id``."""
        self._module_meta.pop(module_id, None)
        self._module_topics.pop(module_id, None)

    def clear(self) -> None:
        """Clear all core and module help topics."""
        self._core_topics.clear()
        self._module_meta.clear()
        self._module_topics.clear()

    @staticmethod
    def discover_core_help(help_dir: Path | None = None) -> list[HelpTopic]:
        """Discover built-in core workbench help Markdown pages."""
        target_dir = help_dir if help_dir is not None else _core_help_dir()
        if not target_dir.is_dir():
            return []

        topics: list[HelpTopic] = []
        for idx, md_file in enumerate(sorted(target_dir.glob("*.md")), start=1):
            if not md_file.is_file():
                continue
            topic_id, title, order = _extract_heading_and_order(md_file, default_order=idx * 10)
            topics.append(
                HelpTopic(
                    id=topic_id,
                    title=title,
                    content_path=md_file,
                    category="ModuSlot Workbench",
                    order=order,
                    module_id=None,
                )
            )
        return sorted(topics, key=lambda t: (t.order, t.title.lower()))

    @staticmethod
    def discover_module_help(module_dir: Path, module_id: str) -> list[HelpTopic]:
        """Discover help topics from ``<module_dir>/docs/help.json`` or ``docs/help/*.md``."""
        docs_dir = module_dir / "docs"
        if not docs_dir.is_dir():
            return []

        help_json = docs_dir / "help.json"
        if help_json.is_file():
            return HelpRegistry._load_help_json(help_json, docs_dir, module_id)

        help_md_dir = docs_dir / "help"
        if not help_md_dir.is_dir():
            return []

        topics: list[HelpTopic] = []
        for idx, md_file in enumerate(sorted(help_md_dir.glob("*.md")), start=1):
            if not md_file.is_file():
                continue
            raw_id, title, order = _extract_heading_and_order(md_file, default_order=idx * 10)
            topics.append(
                HelpTopic(
                    id=_normalize_topic_id(raw_id, module_id),
                    title=title,
                    content_path=md_file,
                    order=order,
                    module_id=module_id,
                )
            )
        return sorted(topics, key=lambda t: (t.order, t.title.lower()))

    @staticmethod
    def _load_help_json(help_json: Path, docs_dir: Path, module_id: str) -> list[HelpTopic]:
        try:
            raw = json.loads(help_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _logger.warning("Failed to parse %s: %s", help_json, exc)
            return []

        if not isinstance(raw, dict) or not isinstance(raw.get("topics"), list):
            _logger.warning("Invalid help.json schema in %s: expected {'topics': [...]}", help_json)
            return []

        topics: list[HelpTopic] = []
        for idx, item in enumerate(raw["topics"]):
            if not isinstance(item, dict):
                continue
            raw_id = str(item.get("id", "")).strip()
            title = str(item.get("title", "")).strip()
            if not raw_id or not title:
                continue

            content_path: Path | None = None
            raw_file = item.get("file")
            if isinstance(raw_file, str) and raw_file.strip():
                resolved = _safe_resolve_under(docs_dir, raw_file.strip())
                if resolved is None:
                    continue
                content_path = resolved

            content_md = item.get("content_markdown")
            if content_path is None and not isinstance(content_md, str):
                continue

            raw_order = item.get("order", (idx + 1) * 10)
            order = int(raw_order) if isinstance(raw_order, int) else (idx + 1) * 10
            raw_keywords = item.get("keywords", [])
            keywords = (
                [str(k).strip() for k in raw_keywords if str(k).strip()]
                if isinstance(raw_keywords, list)
                else []
            )
            raw_parent = item.get("parent_id")
            parent_id = (
                _normalize_topic_id(str(raw_parent), module_id)
                if isinstance(raw_parent, str) and raw_parent.strip()
                else None
            )
            category = str(item.get("category", "General")).strip() or "General"

            topics.append(
                HelpTopic(
                    id=_normalize_topic_id(raw_id, module_id),
                    title=title,
                    content_path=content_path,
                    content_markdown=content_md if isinstance(content_md, str) else None,
                    category=category,
                    order=order,
                    keywords=keywords,
                    parent_id=parent_id,
                    module_id=module_id,
                )
            )
        return sorted(topics, key=lambda t: (t.order, t.title.lower()))

    def get_topic(self, topic_id: str) -> HelpTopic | None:
        """Look up a registered core or module topic by its full ID."""
        if topic_id in self._core_topics:
            return self._core_topics[topic_id]
        for topics in self._module_topics.values():
            if topic_id in topics:
                return topics[topic_id]
        return None

    def get_core_topics(self) -> list[HelpTopic]:
        """Return all registered core workbench topics sorted by ``(order, title)``."""
        return sorted(self._core_topics.values(), key=lambda t: (t.order, t.title.lower()))

    def get_module_sections(self) -> list[ModuleHelpSection]:
        """Return all registered module help sections in deterministic order."""
        sections: list[ModuleHelpSection] = []
        for mod_id, (mod_name, icon) in self._module_meta.items():
            topics = sorted(
                self._module_topics.get(mod_id, {}).values(),
                key=lambda t: (t.order, t.title.lower()),
            )
            if topics:
                sections.append(
                    ModuleHelpSection(
                        module_id=mod_id,
                        module_name=mod_name,
                        icon=icon,
                        topics=tuple(topics),
                    )
                )
        return sorted(sections, key=lambda s: (s.module_name.lower(), s.module_id))

    def get_default_topic_for_module(self, module_id: str) -> HelpTopic | None:
        """Return the lowest-``order`` help topic registered for ``module_id``, if any."""
        topics = self._module_topics.get(module_id)
        if not topics:
            return None
        return min(topics.values(), key=lambda t: (t.order, t.title.lower()))

    def get_section_label(self, topic: HelpTopic) -> str:
        """Return the human-readable section name for ``topic``."""
        if topic.module_id is None:
            return "ModuSlot Workbench"
        meta = self._module_meta.get(topic.module_id)
        return meta[0] if meta is not None else topic.module_id

    def resolve_relative_topic(self, current_topic: HelpTopic, href: str) -> HelpTopic | None:
        """Resolve a relative ``.md`` link from ``current_topic`` to a registered topic."""
        if current_topic.content_path is None:
            return None
        target = (current_topic.content_path.parent / href).resolve()
        all_topics: list[HelpTopic] = list(self._core_topics.values())
        for mod_topics in self._module_topics.values():
            all_topics.extend(mod_topics.values())
        for candidate in all_topics:
            if candidate.content_path is not None and candidate.content_path.resolve() == target:
                return candidate
        return None

    def search(self, query: str) -> list[HelpSearchResult]:
        """Case-insensitive full-text search across titles, keywords, and Markdown bodies."""
        cleaned = query.strip()
        if not cleaned:
            return []
        q_lower = cleaned.lower()

        candidates: list[tuple[HelpTopic, str]] = [
            (topic, "ModuSlot Workbench") for topic in self.get_core_topics()
        ]
        for section in self.get_module_sections():
            for topic in section.topics:
                candidates.append((topic, section.module_name))

        results: list[HelpSearchResult] = []
        for topic, section_label in candidates:
            score = 0
            title_lower = topic.title.lower()
            if q_lower == title_lower:
                score += 100
            elif q_lower in title_lower:
                score += 60

            if any(q_lower in kw.lower() for kw in topic.keywords):
                score += 40

            body = topic.load_markdown()
            body_lower = body.lower()
            if q_lower in body_lower:
                score += 20

            if score > 0:
                results.append(
                    HelpSearchResult(
                        topic=topic,
                        section_label=section_label,
                        score=score,
                        snippet=_build_snippet(body, q_lower),
                    )
                )

        return sorted(
            results,
            key=lambda r: (-r.score, r.topic.order, r.topic.title.lower()),
        )


_HELP_REGISTRY: HelpRegistry | None = None


def get_help_registry() -> HelpRegistry:
    """Return the process-wide ``HelpRegistry`` singleton."""
    global _HELP_REGISTRY
    if _HELP_REGISTRY is None:
        _HELP_REGISTRY = HelpRegistry()
    return _HELP_REGISTRY


def reset_help_registry() -> None:
    """Reset the process-wide ``HelpRegistry`` singleton (primarily for tests)."""
    global _HELP_REGISTRY
    _HELP_REGISTRY = None
