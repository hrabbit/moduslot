"""Command-line entry point for SlotForge."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from slotforge import __version__
from slotforge.core.paths import ensure_runtime_directories, set_runtime_root


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for SlotForge."""
    parser = argparse.ArgumentParser(
        prog="slotforge",
        description="SlotForge modular desktop application platform.",
    )
    parser.add_argument(
        "-c",
        "--config-dir",
        type=Path,
        default=None,
        help="Override the default ~/.slotforge runtime directory.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and initialize the SlotForge runtime environment."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.config_dir is not None:
        set_runtime_root(Path(args.config_dir))

    ensure_runtime_directories()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
