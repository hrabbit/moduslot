#!/usr/bin/env python3
"""Verify that pyproject.toml SemVer and CHANGELOG.md are synchronized and bumped before push."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
CHANGELOG_HEADER_RE = re.compile(
    r"^##\s+\[(0|[1-9]\d*\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\]\s*-\s*(\d{4}-\d{2}-\d{2})\s*$"
)


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse strict ``MAJOR.MINOR.PATCH`` string into an integer 3-tuple."""
    match = SEMVER_RE.match(version.strip())
    if match is None:
        msg = f"Invalid SemVer version (expected MAJOR.MINOR.PATCH): {version!r}"
        raise ValueError(msg)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def read_pyproject_version(pyproject_path: Path) -> str:
    """Read and validate ``[project].version`` from ``pyproject.toml``."""
    if not pyproject_path.is_file():
        msg = f"Missing pyproject.toml at {pyproject_path}"
        raise FileNotFoundError(msg)
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("version"), str):
        msg = f"Missing [project].version in {pyproject_path}"
        raise ValueError(msg)
    version = project["version"].strip()
    parse_semver(version)
    return version


def parse_latest_changelog_release(changelog_path: Path) -> tuple[str, str, list[str]]:
    """Return ``(version, date, bullet_lines)`` for the latest released CHANGELOG section."""
    if not changelog_path.is_file():
        msg = f"Missing CHANGELOG.md at {changelog_path}"
        raise FileNotFoundError(msg)

    lines = changelog_path.read_text(encoding="utf-8").splitlines()
    found_version: str | None = None
    found_date: str | None = None
    bullets: list[str] = []

    for line in lines:
        stripped = line.strip()
        if found_version is None:
            header_match = CHANGELOG_HEADER_RE.match(stripped)
            if header_match:
                found_version = header_match.group(1)
                found_date = header_match.group(2)
            continue
        if stripped.startswith("## "):
            break
        if (stripped.startswith("- ") or stripped.startswith("* ")) and len(stripped) > 2:
            bullets.append(stripped[2:].strip())

    if found_version is None or found_date is None:
        msg = (
            "CHANGELOG.md must contain at least one released version header formatted as "
            "'## [X.Y.Z] - YYYY-MM-DD'."
        )
        raise ValueError(msg)
    return (found_version, found_date, bullets)


def check_version_and_changelog(repo_root: Path) -> tuple[bool, str]:
    """Validate that pyproject.toml version matches the latest CHANGELOG.md release with bullets."""
    try:
        pyproject_version = read_pyproject_version(repo_root / "pyproject.toml")
        changelog_version, release_date, bullets = parse_latest_changelog_release(
            repo_root / "CHANGELOG.md"
        )
    except (FileNotFoundError, ValueError, tomllib.TOMLDecodeError) as exc:
        return (False, str(exc))

    if changelog_version != pyproject_version:
        return (
            False,
            f"Version mismatch: pyproject.toml has {pyproject_version!r}, but latest "
            f"CHANGELOG.md release header is [{changelog_version}] - {release_date}. "
            "Update CHANGELOG.md or pyproject.toml so they match.",
        )

    if not bullets:
        return (
            False,
            f"CHANGELOG.md section [{changelog_version}] - {release_date} has no bullet entries. "
            "Add at least one human-readable bullet ('- ...') describing the changes.",
        )

    return (
        True,
        f"OK: pyproject.toml ({pyproject_version}) matches CHANGELOG.md "
        f"[{changelog_version}] - {release_date} ({len(bullets)} entries).",
    )


def _git_output(repo_root: Path, args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    return (proc.returncode, proc.stdout.strip())


def check_bump_against_remote(
    repo_root: Path,
    *,
    remote_ref: str | None = None,
) -> tuple[bool, str]:
    """Verify version was bumped strictly higher than ``remote_ref`` when changes exist."""
    ref = remote_ref
    if ref is None:
        rc, branch = _git_output(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
        if rc != 0 or not branch or branch == "HEAD":
            return (True, "Detached HEAD; skipping remote bump comparison.")
        ref = f"origin/{branch}"

    rc, _ = _git_output(repo_root, ["rev-parse", "--verify", "--quiet", ref])
    if rc != 0:
        return (True, f"Remote ref '{ref}' does not exist yet; skipping bump comparison.")

    rc, diff_names = _git_output(repo_root, ["diff", "--name-only", f"{ref}..HEAD"])
    if rc != 0 or not diff_names.strip():
        return (True, f"No local commits ahead of '{ref}'.")

    changed_files = [line.strip() for line in diff_names.splitlines() if line.strip()]

    rc, remote_pyproject_raw = _git_output(repo_root, ["show", f"{ref}:pyproject.toml"])
    if rc != 0 or not remote_pyproject_raw:
        return (True, f"No pyproject.toml found at '{ref}'; skipping bump comparison.")

    try:
        remote_data = tomllib.loads(remote_pyproject_raw)
        remote_version = str(remote_data.get("project", {}).get("version", "")).strip()
        remote_tuple = parse_semver(remote_version)
        local_version = read_pyproject_version(repo_root / "pyproject.toml")
        local_tuple = parse_semver(local_version)
    except (ValueError, FileNotFoundError, tomllib.TOMLDecodeError) as exc:
        return (False, f"Unable to compare versions against '{ref}': {exc}")

    if local_tuple <= remote_tuple:
        return (
            False,
            f"Version not bumped: local pyproject.toml is {local_version} which is not higher "
            f"than {ref} ({remote_version}). Bump PATCH/MINOR/MAJOR in pyproject.toml and "
            "update CHANGELOG.md before pushing.",
        )

    if "CHANGELOG.md" not in changed_files:
        return (
            False,
            f"CHANGELOG.md was not updated relative to '{ref}' for version {local_version}. "
            "Add a human-readable release section in CHANGELOG.md before pushing.",
        )

    return (
        True,
        f"OK: version bumped {remote_version} -> {local_version} vs '{ref}' with CHANGELOG.md.",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Verify pyproject.toml SemVer and CHANGELOG.md synchronization."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Path to the repository root.",
    )
    parser.add_argument(
        "--check-bump",
        action="store_true",
        default=False,
        help="Also verify version is bumped strictly higher than origin/<branch>.",
    )
    parser.add_argument(
        "--remote-ref",
        default=None,
        help="Explicit remote ref to compare against when --check-bump is set.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    ok, message = check_version_and_changelog(args.repo_root)
    if not ok:
        print(f"ERROR: {message}", file=sys.stderr)
        return 1
    print(message)

    if args.check_bump:
        bump_ok, bump_msg = check_bump_against_remote(
            args.repo_root,
            remote_ref=args.remote_ref,
        )
        if not bump_ok:
            print(f"ERROR: {bump_msg}", file=sys.stderr)
            return 1
        print(bump_msg)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
