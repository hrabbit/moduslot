#!/usr/bin/env python3
"""Stage ModuSlot repository Markdown documentation into a flat GitHub Wiki directory.

Discovers core SDK/architecture docs (``docs/*.md``), core Workbench Help pages
(``src/moduslot/docs/help/*.md``), and module manuals/specifications/help pages
(``modules/*/docs/``), rewrites intra-doc and source links, and generates
``Home.md`` and ``_Sidebar.md`` without modifying any source files.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

SYNC_MARKER = "<!-- moduslot-wiki-sync -->"
IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
_IMAGE_LINK_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")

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


def _scope_for_page(page: WikiPage) -> str:
    if page.section == "help":
        return "core"
    if page.module_id:
        return page.module_id
    return "docs"


def rewrite_image_links(markdown_text: str, *, page: WikiPage) -> str:
    """Rewrite relative ``images/...`` Markdown image links to ``assets/<scope>/...``."""
    scope = _scope_for_page(page)

    def _replace_img(match: re.Match[str]) -> str:
        alt = match.group(1)
        raw_target = match.group(2).strip()
        if not raw_target or raw_target.startswith(("http://", "https://", "data:")):
            return match.group(0)
        cleaned = raw_target.lstrip("./")
        if cleaned.startswith("images/"):
            rel_img = cleaned[len("images/") :]
            return f"![{alt}](assets/{scope}/{rel_img})"
        return match.group(0)

    out_lines: list[str] = []
    in_fence = False
    for line in markdown_text.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        out_lines.append(line if in_fence else _IMAGE_LINK_RE.sub(_replace_img, line))
    return "".join(out_lines)


def mirror_help_images(repo_root: Path, output_dir: Path) -> list[Path]:
    """Copy ``help/images/*`` assets into ``<output_dir>/assets/<scope>/``."""
    root = repo_root.resolve()
    out = output_dir.resolve()
    copied: list[Path] = []

    sources: list[tuple[str, Path]] = [
        ("core", root / "src" / "moduslot" / "docs" / "help" / "images")
    ]
    modules_dir = root / "modules"
    if modules_dir.is_dir():
        for mod_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
            sources.append((mod_dir.name, mod_dir / "docs" / "help" / "images"))

    for scope, img_dir in sources:
        if not img_dir.is_dir():
            continue
        dest_dir = out / "assets" / scope
        for img_file in sorted(img_dir.rglob("*")):
            if not img_file.is_file() or img_file.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            rel = img_file.relative_to(img_dir)
            dest = dest_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(img_file, dest)
            copied.append(dest)
    return copied


def validate_help_images(repo_root: Path) -> list[str]:
    """Return a list of broken local image references across core and module help docs."""
    root = repo_root.resolve()
    errors: list[str] = []
    help_files: list[Path] = []

    core_help = root / "src" / "moduslot" / "docs" / "help"
    if core_help.is_dir():
        help_files.extend(sorted(core_help.glob("*.md")))

    modules_dir = root / "modules"
    if modules_dir.is_dir():
        for mod_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
            mod_help = mod_dir / "docs" / "help"
            if mod_help.is_dir():
                help_files.extend(sorted(mod_help.glob("*.md")))

    for md_file in help_files:
        text = md_file.read_text(encoding="utf-8")
        in_fence = False
        for line_no, line in enumerate(text.splitlines(), start=1):
            if line.lstrip().startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in _IMAGE_LINK_RE.finditer(line):
                raw_target = match.group(2).strip()
                if not raw_target or raw_target.startswith(("http://", "https://", "data:")):
                    continue
                target_path = raw_target.split("#", 1)[0].split("?", 1)[0].strip()
                resolved = (md_file.parent / target_path).resolve()
                if not resolved.is_file():
                    rel_md = md_file.relative_to(root).as_posix()
                    errors.append(f"{rel_md}:{line_no}: missing image '{raw_target}'")
    return errors


def build_home_markdown(pages: list[WikiPage]) -> str:
    """Generate the two-audience Wiki ``Home.md`` landing page."""
    help_pages = [p for p in pages if p.section == "help"]
    module_help = [p for p in pages if p.section == "module_help"]
    sdk_pages = [p for p in pages if p.section == "sdk"]
    module_manuals = [p for p in pages if p.section == "module_manual"]

    lines: list[str] = [
        SYNC_MARKER,
        "# ModuSlot Wiki",
        "",
        "Welcome to the **ModuSlot** documentation Wiki — organized into **End-User Guides** "
        "and **Developer & Technical Documentation**, automatically mirrored from the repository.",
        "",
        "## Using ModuSlot (End-User Guides)",
        "",
    ]

    if help_pages:
        lines.extend(["### Workbench Help", ""])
        for p in help_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if module_help:
        lines.extend(["### Module User Guides", ""])
        for p in module_help:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if sdk_pages or module_manuals:
        lines.extend(["## Extending ModuSlot (Developer & Technical Docs)", ""])

    if sdk_pages:
        lines.extend(["### SDK & Architecture Guides", ""])
        for p in sdk_pages:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    if module_manuals:
        lines.extend(["### Module File & Hardware Specifications", ""])
        for p in module_manuals:
            lines.append(f"- [{p.title}]({p.wiki_slug})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_sidebar_markdown(pages: list[WikiPage]) -> str:
    """Generate the two-audience Wiki ``_Sidebar.md`` navigation pane."""
    help_pages = [p for p in pages if p.section == "help"]
    module_help = [p for p in pages if p.section == "module_help"]
    sdk_pages = [p for p in pages if p.section == "sdk"]
    module_manuals = [p for p in pages if p.section == "module_manual"]

    lines: list[str] = [
        SYNC_MARKER,
        "### [Home](Home)",
        "",
        "### User Guides",
        "",
    ]

    if help_pages:
        lines.append("- **Workbench Help**")
        for p in help_pages:
            lines.append(f"  - [{p.title}]({p.wiki_slug})")

    if module_help:
        grouped_help: dict[str, list[WikiPage]] = {}
        for p in module_help:
            key = slugify_stem(p.module_id or "Other", strip_brand=False, strip_number=False)
            grouped_help.setdefault(key.replace("-", " "), []).append(p)
        for mod_label in sorted(grouped_help):
            lines.append(f"- **{mod_label}**")
            for p in grouped_help[mod_label]:
                lines.append(f"  - [{p.title}]({p.wiki_slug})")
    lines.append("")

    if sdk_pages or module_manuals:
        lines.extend(["### Developer Docs", ""])
        if sdk_pages:
            lines.append("- **SDK & Architecture**")
            for p in sdk_pages:
                lines.append(f"  - [{p.title}]({p.wiki_slug})")
        if module_manuals:
            lines.append("- **Technical Specifications**")
            for p in module_manuals:
                lines.append(f"  - [{p.title}]({p.wiki_slug})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _discover_registered_topic_ids(repo_root: Path) -> set[str]:
    """Collect all registered core and module HelpTopic IDs without importing Qt."""
    root = repo_root.resolve()
    topic_ids: set[str] = set()

    def _stem_to_id(md_file: Path) -> str:
        match = re.match(r"^\d+[_-]+(.+)$", md_file.stem)
        raw = match.group(1) if match else md_file.stem
        return raw.strip().lower().replace(" ", "_")

    core_help = root / "src" / "moduslot" / "docs" / "help"
    if core_help.is_dir():
        for md_file in sorted(core_help.glob("*.md")):
            if md_file.is_file():
                topic_ids.add(_stem_to_id(md_file))

    modules_dir = root / "modules"
    if modules_dir.is_dir():
        for mod_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
            mod_id = mod_dir.name
            docs_dir = mod_dir / "docs"
            help_json = docs_dir / "help.json"
            if help_json.is_file():
                try:
                    raw = json.loads(help_json.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    raw = {}
                for item in raw.get("topics", []) if isinstance(raw, dict) else []:
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        tid = item["id"].strip()
                        if tid:
                            full_id = tid if tid.startswith(f"{mod_id}.") else f"{mod_id}.{tid}"
                            topic_ids.add(full_id)
                continue

            help_md_dir = docs_dir / "help"
            if help_md_dir.is_dir():
                for md_file in sorted(help_md_dir.glob("*.md")):
                    if md_file.is_file():
                        raw_id = _stem_to_id(md_file)
                        full_id = (
                            raw_id if raw_id.startswith(f"{mod_id}.") else f"{mod_id}.{raw_id}"
                        )
                        topic_ids.add(full_id)

    return topic_ids


def _extract_declared_help_references(py_file: Path) -> list[tuple[int, str]]:
    """Return ``(lineno, topic_id)`` pairs from literal ``HelpLinkButton`` / ``help_requested``."""
    try:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
    except (OSError, SyntaxError):
        return []

    refs: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_help_btn = (isinstance(func, ast.Name) and func.id == "HelpLinkButton") or (
            isinstance(func, ast.Attribute) and func.attr == "HelpLinkButton"
        )
        if is_help_btn:
            target_node: ast.expr | None = node.args[0] if node.args else None
            if target_node is None:
                for kw in node.keywords:
                    if kw.arg == "topic_id":
                        target_node = kw.value
                        break
            if isinstance(target_node, ast.Constant) and isinstance(target_node.value, str):
                cleaned = target_node.value.split("#", 1)[0].strip()
                if cleaned:
                    refs.append((node.lineno, cleaned))
            continue

        if (
            isinstance(func, ast.Attribute)
            and func.attr == "emit"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "help_requested"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            cleaned = node.args[0].value.split("#", 1)[0].strip()
            if cleaned:
                refs.append((node.lineno, cleaned))

    return refs


def validate_help_topic_references(repo_root: Path) -> list[str]:
    """Validate that every declared ``HelpLinkButton`` / ``help_requested`` target exists.

    Legacy modules that do not declare any help links or ``docs/help/`` files are ignored
    and never cause errors or warnings.
    """
    root = repo_root.resolve()
    valid_topics = _discover_registered_topic_ids(root)
    errors: list[str] = []

    for scan_root in (root / "src", root / "modules"):
        if not scan_root.is_dir():
            continue
        for py_file in sorted(scan_root.rglob("*.py")):
            if "tests" in py_file.parts or "libs" in py_file.parts:
                continue
            for lineno, topic_id in _extract_declared_help_references(py_file):
                if topic_id not in valid_topics:
                    rel_src = py_file.relative_to(root).as_posix()
                    errors.append(
                        f"{rel_src}:{lineno}: unknown HelpTopic ID '{topic_id}' "
                        "(not found in core or module docs/help)"
                    )

    return errors


def stage_wiki(
    *,
    repo_root: Path,
    output_dir: Path,
    repo: str | None = None,
    server_url: str = "https://github.com",
    branch: str = "main",
) -> list[Path]:
    """Stage all Wiki Markdown files, ``assets/``, ``Home.md``, and ``_Sidebar.md``."""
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
        rewritten = rewrite_image_links(rewritten, page=page)
        content = f"{SYNC_MARKER}\n{rewritten.rstrip()}\n"
        dest = out / f"{page.wiki_slug}.md"
        dest.write_text(content, encoding="utf-8")
        written.append(dest)

    written.extend(mirror_help_images(root, out))

    home_path = out / "Home.md"
    home_path.write_text(build_home_markdown(pages), encoding="utf-8")
    written.append(home_path)

    sidebar_path = out / "_Sidebar.md"
    sidebar_path.write_text(build_sidebar_markdown(pages), encoding="utf-8")
    written.append(sidebar_path)

    return written


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Wiki staging and validation script."""
    parser = argparse.ArgumentParser(
        description="Stage ModuSlot Markdown docs into a flat GitHub Wiki directory."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Destination staging directory for generated Wiki Markdown files.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        default=False,
        help="Validate that all local image links in help Markdown files exist on disk.",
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
    if args.check:
        errors = validate_help_images(args.repo_root)
        errors.extend(validate_help_topic_references(args.repo_root))
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print("OK: all help Markdown image references and HelpLinkButton topic IDs resolve.")
        if args.output_dir is None:
            return 0

    if args.output_dir is None:
        print("ERROR: --output-dir is required unless --check is used alone.", file=sys.stderr)
        return 2

    written = stage_wiki(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        repo=args.repo,
        server_url=args.server_url,
        branch=args.branch,
    )
    print(f"Staged {len(written)} GitHub Wiki files into {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
