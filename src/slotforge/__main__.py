"""Command-line entry point and full application bootstrap for SlotForge."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QApplication

from slotforge import __version__
from slotforge.core.i18n import get_i18n
from slotforge.core.logger import setup_logging
from slotforge.core.paths import ensure_runtime_directories, set_runtime_root
from slotforge.core.theme import DEFAULT_THEME, get_theme_manager
from slotforge.modules.loader import get_module_manager
from slotforge.services.db import get_db_manager
from slotforge.services.event_bus import get_event_bus
from slotforge.services.mqtt_service import get_mqtt_service
from slotforge.ui.main_window import MainWindow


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
        "--no-gui",
        action="store_true",
        default=False,
        help="Initialize runtime directories and core services without launching the GUI.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def bootstrap_application(argv: Sequence[str] | None = None) -> tuple[QApplication, MainWindow]:
    """Initialize core services, QApplication, theme, and MainWindow."""
    setup_logging()
    get_i18n()
    event_bus = get_event_bus()
    db_manager = get_db_manager()
    mqtt_service = get_mqtt_service()
    module_manager = get_module_manager()
    module_manager.discover_modules()

    existing_app = QApplication.instance()
    if existing_app is None:
        app = QApplication(list(argv) if argv is not None else sys.argv)
    else:
        app = existing_app

    theme_manager = get_theme_manager()
    theme_manager.apply_theme(DEFAULT_THEME, app=app)

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        mqtt_service=mqtt_service,
        module_manager=module_manager,
        theme_manager=theme_manager,
    )
    window.register_loaded_modules()
    return app, window


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and launch the SlotForge desktop application."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.config_dir is not None:
        set_runtime_root(Path(args.config_dir))

    ensure_runtime_directories()
    if args.no_gui:
        setup_logging()
        return 0

    app, window = bootstrap_application(argv)
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
