#!/usr/bin/env python3
"""Stage ModuSlot repository Markdown documentation into a flat GitHub Wiki directory.

Discovers core SDK/architecture docs (``docs/*.md``), core Workbench Help pages
(``src/moduslot/docs/help/*.md``), and module manuals/specifications/help pages
(``modules/*/docs/``), rewrites intra-doc and source links, and generates
``Home.md`` and ``_Sidebar.md`` without modifying any source files.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

SYNC_MARKER = "<!-- moduslot-wiki-sync -->"

_ACRONYMS: dict[str, str] = {
    "api": "API",
    "arc": "ARC",
    "ble": "BLE",
    "bom": "BOM",
    "cad": "CAD",
    "cli": "CLI",
    "csv": "CSV",
    "cu": "CU",
    "esp32": "ESP32",
    "gplv3": "GPLv3",
    "io": "IO",
    "json": "JSON",
    "mqtt": "MQTT",
    "pdf": "PDF",
    "pro": "PRO",
    "sdk": "SDK",
    "ui": "UI",
}

_SOURCE_ROOT_PREFIXES = (
    "src/",
    "modules/",
    "scripts/",
    "docs/",
    "tests/",
    "LICENSE",
    "COPYRIGHT",
    "README.md",
    "pyproject.toml",
)

_LINK_RE = re.compile(r"(?<!\!)\[([^\]]+)\]\(([^)]+)\)")
_LEADING_NUM_RE = re.compile(r"^\d+[_-]+")
_MODUSLOT_PREFIX_RE = re.compile(r"^moduslot[_-]+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class WikiPage:
    """Metadata describing a single Markdown page staged for the GitHub Wiki."""

    source_path: Path
    rel_source: str
    wiki_slug: str
    title: str
    section: str
    sort_key: str
    module_id: str | None = None
    topic_id: str | None = None


def _format_token(token: str) -> str:
    lower = token.lower()
    if lower in _ACRONYMS:
        return _ACRONYMS[lower]
    return token[:1].upper() + token[1:].lower() if token else ""


def slugify_stem(stem: str, *, strip_brand: bool = True, strip_number: bool = True) -> str:
    """Convert a filename stem into a clean hyphenated GitHub Wiki page slug."""
    cleaned = stem.strip()
    if strip_brand:
        cleaned = _MODUSLOT_PREFIX_RE.sub("", cleaned)
    if strip_number:
        cleaned = _LEADING_NUM_RE.sub("", cleaned)
    tokens = [tok for tok in re.split(r"[_\-\s]+", cleaned) if tok]
    if not tokens:
        return "Page"
    return "-".join(_format_token(tok) for tok in tokens)


def extract_title(markdown_text: str, fallback_slug: str) -> str:
    """Extract the first level-1 Markdown heading, falling back to a spaced slug."""
    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if line.startswith("# ") and len(line) > 2:
            return line[2:].strip()
    return fallback_slug.replace("-", " ")


def _is_trivial_readme(path: Path) -> bool:
    if path.name.lower() != "readme.md":
        return False
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return True
    return len(text) < 250


def discover_wiki_pages(repo_root: Path) -> list[WikiPage]:
    """Discover all repository Markdown docs to mirror into the GitHub Wiki."""
    root = repo_root.resolve()
    pages: list[WikiPage] = []
    used_slugs: set[str] = set()

    def _register(page: WikiPage) -> None:
        if page.wiki_slug in used_slugs:
            return
        used_slugs.add(page.wiki_slug)
        pages.append(page)

    # 1. Core Workbench Help (src/moduslot/docs/help/*.md)
    help_dir = root / "src" / "moduslot" / "docs" / "help"
    if help_dir.is_dir():
        for md_file in sorted(help_dir.glob("*.md")):
            if not md_file.is_file():
                continue
            slug = f"Help-{slugify_stem(md_file.stem)}"
            text = md_file.read_text(encoding="utf-8")
            _register(
                WikiPage(
                    source_path=md_file,
                    rel_source=md_file.relative_to(root).as_posix(),
                    wiki_slug=slug,
                    title=extract_title(text, slug),
                    section="help",
                    sort_key=md_file.name.lower(),
                    topic_id=f"core.{md_file.stem}",
                )
            )

    # 2. Framework & SDK Docs (docs/*.md)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md_file in sorted(docs_dir.glob("*.md")):
            if not md_file.is_file() or _is_trivial_readme(md_file):
                continue
            slug = slugify_stem(md_file.stem)
            text = md_file.read_text(encoding="utf-8")
            _register(
                WikiPage(
                    source_path=md_file,
                    rel_source=md_file.relative_to(root).as_posix(),
                    wiki_slug=slug,
                    title=extract_title(text, slug),
                    section="sdk",
                    sort_key=md_file.name.lower(),
                )
            )

    # 3. Module Manuals, Specifications & Help (modules/<module_id>/docs/)
    modules_dir = root / "modules"
    if modules_dir.is_dir():
        for mod_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
            mod_id = mod_dir.name
            mod_docs_dir = mod_dir / "docs"
            if not mod_docs_dir.is_dir():
                continue
            mod_prefix = slugify_stem(mod_id, strip_brand=False, strip_number=False)

            # Top-level manuals & specifications in modules/<id>/docs/*.md
            for md_file in sorted(mod_docs_dir.glob("*.md")):
                if not md_file.is_file() or _is_trivial_readme(md_file):
                    continue
                slug = slugify_stem(md_file.stem)
                text = md_file.read_text(encoding="utf-8")
                _register(
                    WikiPage(
                        source_path=md_file,
                        rel_source=md_file.relative_to(root).as_posix(),
                        wiki_slug=slug,
                        title=extract_title(text, slug),
                        section="module_manual",
                        sort_key=f"{mod_id}/{md_file.name.lower()}",
                        module_id=mod_id,
                    )
                )

            # Module help pages in modules/<id>/docs/help/*.md
            mod_help_dir = mod_docs_dir / "help"
            if mod_help_dir.is_dir():
                for md_file in sorted(mod_help_dir.glob("*.md")):
                    if not md_file.is_file():
                        continue
                    page_slug = slugify_stem(md_file.stem)
                    slug = f"{mod_prefix}-{page_slug}"
                    text = md_file.read_text(encoding="utf-8")
                    _register(
                        WikiPage(
                            source_path=md_file,
                            rel_source=md_file.relative_to(root).as_posix(),
                            wiki_slug=slug,
                            title=extract_title(text, slug),
                            section="module_help",
                            sort_key=f"{mod_id}/help/{md_file.name.lower()}",
                            module_id=mod_id,
                            topic_id=f"{mod_id}.{md_file.stem}",
                        )
                    )

    return pages


def _build_link_maps(
    pages: list[WikiPage],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    by_rel_path: dict[str, str] = {}
    by_filename_counts: dict[str, list[str]] = {}
    by_topic_id: dict[str, str] = {}

    for page in pages:
        by_rel_path[page.rel_source] = page.wiki_slug
        by_filename_counts.setdefault(page.source_path.name, []).append(page.wiki_slug)
        if page.topic_id:
            by_topic_id[page.topic_id] = page.wiki_slug

    by_unique_filename = {
        name: slugs[0] for name, slugs in by_filename_counts.items() if len(slugs) == 1
    }
    return by_rel_path, by_unique_filename, by_topic_id


def rewrite_links(
    markdown_text: str,
    *,
    page: WikiPage,
    repo_root: Path,
    by_rel_path: dict[str, str],
    by_unique_filename: dict[str, str],
    by_topic_id: dict[str, str],
    repo: str | None = None,
    server_url: str = "https://github.com",
    branch: str = "main",
) -> str:
    """Rewrite relative intra-doc, ``moduslot-help://``, and source-file links for Wiki."""
    root = repo_root.resolve()
    blob_base = f"{server_url.rstrip('/')}/{repo.strip('/')}/blob/{branch}" if repo else None

    def _replace_match(match: re.Match[str]) -> str:
        label = match.group(1)
        raw_target = match.group(2).strip()
        if (
            not raw_target
            or raw_target.startswith("#")
            or raw_target.startswith(("http://", "https://", "mailto:"))
        ):
            return match.group(0)

        if raw_target.startswith("moduslot-help://"):
            topic_spec = raw_target[len("moduslot-help://") :]
            topic_id, sep, anchor = topic_spec.partition("#")
            slug = by_topic_id.get(topic_id.strip())
            if slug:
                suffix = f"#{anchor}" if sep else ""
                return f"[{label}]({slug}{suffix})"
            return match.group(0)

        path_part, sep, anchor = raw_target.partition("#")
        suffix = f"#{anchor}" if sep else ""
        cleaned_path = path_part.strip()

        # 1. Try resolving relative to the current source document
        resolved_rel: str | None = None
        try:
            candidate = (page.source_path.parent / cleaned_path).resolve()
            resolved_rel = candidate.relative_to(root).as_posix()
        except (ValueError, OSError):
            resolved_rel = None

        if resolved_rel and resolved_rel in by_rel_path:
            return f"[{label}]({by_rel_path[resolved_rel]}{suffix})"

        # 2. Try matching a repo-root-relative path directly
        normalized_root_rel = cleaned_path.lstrip("./")
        if normalized_root_rel in by_rel_path:
            return f"[{label}]({by_rel_path[normalized_root_rel]}{suffix})"

        # 3. Try matching a unique mirrored markdown filename
        if cleaned_path in by_unique_filename:
            return f"[{label}]({by_unique_filename[cleaned_path]}{suffix})"

        # 4. Rewrite source-file links (src/..., modules/..., etc.) to GitHub blob URLs
        if blob_base is not None:
            if normalized_root_rel.startswith(_SOURCE_ROOT_PREFIXES):
                return f"[{label}]({blob_base}/{normalized_root_rel}{suffix})"
            if resolved_rel and resolved_rel.startswith(_SOURCE_ROOT_PREFIXES):
                return f"[{label}]({blob_base}/{resolved_rel}{suffix})"

        return match.group(0)

    out_lines: list[str] = []
    in_fence = False
    for line in markdown_text.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence:
            out_lines.append(line)
        else:
            out_lines.append(_LINK_RE.sub(_replace_match, line))
    return "".join(out_lines)


def build_home_markdown(pages: list[WikiPage]) -> str:
    """Generate the Wiki ``Home.md`` landing page."""
    help_pages = [p for p in pages if p.section == "help"]
    sdk_pages = [p for p in pages if p.section == "sdk"]
    module_manuals = [p for p in pages if p.section == "module_manual"]
    module_help = [p for p in pages if p.section == "module_help"]

    lines: list[str] = [
        SYNC_MARKER,
        "# ModuSlot Wiki",
        "",
        "Welcome to the **ModuSlot** documentation Wiki. Pages in this Wiki are automatically "
        "mirrored from the main repository's `docs/`, `src/moduslot/docs/help/`, and "
        "`modules/*/docs/` directories.",
        "",
    ]

    if help_pages:
        lines.extend(["## User Guide (Workbench Help)", ""])
        for p in help_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if sdk_pages:
        lines.extend(["## Developer & SDK Guides", ""])
        for p in sdk_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if module_manuals or module_help:
        lines.extend(["## Module Manuals & Help", ""])
        for p in [*module_manuals, *module_help]:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_sidebar_markdown(pages: list[WikiPage]) -> str:
    """Generate the Wiki ``_Sidebar.md`` navigation pane."""
    help_pages = [p for p in pages if p.section == "help"]
    sdk_pages = [p for p in pages if p.section == "sdk"]
    module_pages = [p for p in pages if p.section in {"module_manual", "module_help"}]

    lines: list[str] = [
        SYNC_MARKER,
        "### [Home](Home)",
        "",
    ]

    if help_pages:
        lines.extend(["### User Guide (Workbench Help)", ""])
        for p in help_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if sdk_pages:
        lines.extend(["### Developer & SDK Guides", ""])
        for p in sdk_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if module_pages:
        lines.extend(["### Module Manuals & Specifications", ""])
        grouped: dict[str, list[WikiPage]] = {}
        for p in module_pages:
            key = slugify_stem(p.module_id or "Other", strip_brand=False, strip_number=False)
            grouped.setdefault(key.replace("-", " "), []).append(p)
        for mod_label in sorted(grouped):
            lines.append(f"- **{mod_label}**")
            for p in grouped[mod_label]:
                lines.append(f"  - [{p.title}]({p.wiki_slug})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def stage_wiki(
    *,
    repo_root: Path,
    output_dir: Path,
    repo: str | None = None,
    server_url: str = "https://github.com",
    branch: str = "main",
) -> list[Path]:
    """Stage all Wiki Markdown files, ``Home.md``, and ``_Sidebar.md`` into ``output_dir``."""
    root = repo_root.resolve()
    out = output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)

    pages = discover_wiki_pages(root)
    by_rel_path, by_unique_filename, by_topic_id = _build_link_maps(pages)

    written: list[Path] = []
    for page in pages:
        raw_text = page.source_path.read_text(encoding="utf-8")
        rewritten = rewrite_links(
            raw_text,
            page=page,
            repo_root=root,
            by_rel_path=by_rel_path,
            by_unique_filename=by_unique_filename,
            by_topic_id=by_topic_id,
            repo=repo,
            server_url=server_url,
            branch=branch,
        )
        content = f"{SYNC_MARKER}\n{rewritten.rstrip()}\n"
        dest = out / f"{page.wiki_slug}.md"
        dest.write_text(content, encoding="utf-8")
        written.append(dest)

    home_path = out / "Home.md"
    home_path.write_text(build_home_markdown(pages), encoding="utf-8")
    written.append(home_path)

    sidebar_path = out / "_Sidebar.md"
    sidebar_path.write_text(build_sidebar_markdown(pages), encoding="utf-8")
    written.append(sidebar_path)

    return written


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Wiki staging script."""
    parser = argparse.ArgumentParser(
        description="Stage ModuSlot Markdown docs into a flat GitHub Wiki directory."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Destination staging directory for generated Wiki Markdown files.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Path to the ModuSlot repository root (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="GitHub repository slug (e.g. 'owner/moduslot') for source-file blob links.",
    )
    parser.add_argument(
        "--server-url",
        default="https://github.com",
        help="GitHub server base URL (default: https://github.com).",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Target branch name for source-file blob links (default: main).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    written = stage_wiki(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        repo=args.repo,
        server_url=args.server_url,
        branch=args.branch,
    )
    print(f"Staged {len(written)} GitHub Wiki pages into {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
