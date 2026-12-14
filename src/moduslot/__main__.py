"""Command-line entry point and full application bootstrap for ModuSlot."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QApplication

from moduslot.cli.scaffold import scaffold_module_detailed
from moduslot.core.app import (
    ModuSlotApplication,
    apply_configured_theme,
    configure_application_metadata,
)
from moduslot.core.config import get_config_manager
from moduslot.core.help import HelpRegistry, get_help_registry
from moduslot.core.i18n import get_i18n
from moduslot.core.io_discovery import get_io_registry
from moduslot.core.logger import get_logger, setup_logging
from moduslot.core.paths import (
    ENV_DEBUG,
    ENV_HEADLESS,
    ensure_runtime_directories,
    is_env_truthy,
    set_runtime_root,
)
from moduslot.core.theme import get_theme_manager
from moduslot.core.venv_manager import get_venv_manager
from moduslot.core.version import get_app_version
from moduslot.modules.loader import ModuleManager, get_module_manager
from moduslot.services.db import get_db_manager
from moduslot.services.event_bus import get_event_bus
from moduslot.services.mqtt_service import MqttConfig, get_mqtt_service
from moduslot.ui.main_window import MainWindow

_logger = get_logger("bootstrap")


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for ModuSlot."""
    parser = argparse.ArgumentParser(
        prog="moduslot",
        description="ModuSlot modular desktop slot car suite.",
    )
    parser.add_argument(
        "-c",
        "--config-dir",
        type=Path,
        default=None,
        help="Override the default ~/.moduslot runtime directory.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Enable DEBUG log level and verbose terminal logging.",
    )
    parser.add_argument(
        "--theme",
        type=str,
        default=None,
        help="Override the default UI theme at launch (e.g. 'Modern Dark').",
    )
    parser.add_argument(
        "--no-mqtt",
        action="store_true",
        default=False,
        help="Launch without starting the background MQTT hardware bridge.",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        default=False,
        help="Initialize runtime directories and core services without launching the GUI.",
    )
    parser.add_argument(
        "-v",
        "-V",
        "--version",
        action="version",
        version=f"ModuSlot {get_app_version()}",
    )

    subparsers = parser.add_subparsers(dest="command")
    init_parser = subparsers.add_parser(
        "init-module",
        help="Scaffold a standalone third-party ModuSlot module workspace.",
    )
    init_parser.add_argument(
        "module_id",
        type=str,
        help="Lowercase snake_case module identifier (e.g. lap_analytics).",
    )
    init_parser.add_argument(
        "--dir",
        dest="target_dir",
        type=Path,
        default=None,
        help="Target workspace directory (default: ./moduslot-<module-slug>).",
    )
    init_parser.add_argument(
        "--name",
        type=str,
        default=None,
        help="Human-readable module display name.",
    )
    init_parser.add_argument(
        "--author",
        type=str,
        default=None,
        help="Module author name.",
    )
    init_parser.add_argument(
        "--description",
        type=str,
        default=None,
        help="Short module description.",
    )
    init_parser.add_argument(
        "--url",
        type=str,
        default=None,
        help="Optional project homepage or repository URL.",
    )
    init_parser.add_argument(
        "--update-url",
        dest="update_url",
        type=str,
        default=None,
        help="Optional HTTPS manifest URL for update checks.",
    )
    init_parser.add_argument(
        "--icon",
        type=str,
        default=None,
        help="Optional icon name for module.json (default: puzzle).",
    )
    init_parser.add_argument(
        "--no-view",
        action="store_true",
        default=False,
        help="Generate a headless module (has_view=false, get_view() returns None).",
    )
    init_parser.add_argument(
        "--symlink",
        action="store_true",
        default=False,
        help="Create a symlink inside <moduslot-home>/modules/<module_id>.",
    )
    init_parser.add_argument(
        "--moduslot-home",
        dest="moduslot_home",
        type=Path,
        default=None,
        help="Override ~/.moduslot when creating a module symlink.",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Overwrite an existing non-empty target directory or existing symlink.",
    )
    return parser


def _run_init_module(args: argparse.Namespace) -> int:
    """Execute the headless ``init-module`` subcommand without starting Qt."""
    try:
        result = scaffold_module_detailed(
            args.module_id,
            target_dir=args.target_dir,
            name=args.name,
            author=args.author,
            description=args.description,
            url=args.url,
            update_url=args.update_url,
            icon=args.icon,
            has_view=not bool(args.no_view),
            symlink=bool(args.symlink),
            moduslot_home=args.moduslot_home,
            force=bool(args.force),
        )
    except (ValueError, FileExistsError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Created ModuSlot module workspace at: {result.target_dir}")
    if result.symlink_path is not None:
        print(f"Linked module into: {result.symlink_path}")
    print("Next steps:")
    print(f"  cd {result.target_dir}")
    print("  QT_QPA_PLATFORM=offscreen pytest")
    print("  ruff check . && ruff format --check .")
    return 0


def bootstrap_application(
    argv: Sequence[str] | None = None,
    *,
    debug: bool = False,
    theme: str | None = None,
    no_mqtt: bool = False,
    search_dirs: list[Path] | None = None,
) -> tuple[QApplication, MainWindow]:
    """Initialize core services, ModuSlotApplication, modules, theme, and MainWindow."""
    log_level = logging.DEBUG if debug else logging.INFO
    setup_logging(log_level=log_level)

    existing_app = QApplication.instance()
    if existing_app is None:
        app: QApplication = ModuSlotApplication(list(argv) if argv is not None else sys.argv)
    else:
        app = existing_app
        configure_application_metadata(app)
        if isinstance(app, ModuSlotApplication):
            app.reset_shutdown_state()

    config_manager = get_config_manager()
    config = config_manager.load_config()

    i18n = get_i18n()
    configured_lang = str(config.get("general", {}).get("language", "en"))
    i18n.set_language(configured_lang)

    event_bus = get_event_bus()
    db_manager = get_db_manager()
    mqtt_service = get_mqtt_service()
    theme_manager = get_theme_manager()
    venv_manager = get_venv_manager()
    venv_manager.mount_site_packages()
    help_registry = get_help_registry()
    help_registry.register_core_topics(HelpRegistry.discover_core_help())
    io_registry = get_io_registry()

    apply_configured_theme(
        app,
        config_manager=config_manager,
        theme_manager=theme_manager,
        theme_override=theme,
    )

    if search_dirs is not None:
        module_manager = ModuleManager(
            event_bus=event_bus,
            db_manager=db_manager,
            i18n=i18n,
            search_dirs=search_dirs,
            venv_manager=venv_manager,
            help_registry=help_registry,
        )
    else:
        module_manager = get_module_manager()

    module_manager.discover_modules()
    module_manager.bootstrap_module_dependencies()
    module_manager.load_all()

    bind_services = getattr(app, "bind_services", None)
    if callable(bind_services):
        bind_services(
            event_bus=event_bus,
            module_manager=module_manager,
            mqtt_service=mqtt_service,
            db_manager=db_manager,
            help_registry=help_registry,
            io_registry=io_registry,
        )

    window = MainWindow(
        event_bus=event_bus,
        db_manager=db_manager,
        mqtt_service=mqtt_service,
        module_manager=module_manager,
        theme_manager=theme_manager,
        config_manager=config_manager,
        i18n=i18n,
        help_registry=help_registry,
    )
    window.register_loaded_modules()

    mqtt_auto_start = bool(config_manager.get("mqtt", "auto_start", True))
    mqtt_host = str(config_manager.get("mqtt", "host", "127.0.0.1"))
    mqtt_port = int(config_manager.get("mqtt", "port", 1883))

    if not no_mqtt and mqtt_auto_start:
        _logger.info("Auto-starting MQTT service on %s:%s", mqtt_host, mqtt_port)
        try:
            success = mqtt_service.start(
                MqttConfig(
                    enabled=True,
                    host=mqtt_host,
                    port=mqtt_port,
                )
            )
        except Exception as exc:
            _logger.warning("MQTT auto-start encountered an unexpected error: %s", exc)
            success = False
        if not success:
            if mqtt_service.status == "offline":
                _logger.warning(
                    "MQTT broker not reachable at %s:%s — continuing offline.",
                    mqtt_host,
                    mqtt_port,
                )
            else:
                _logger.warning("MQTT auto-start failed to bind socket or connect.")
            event_bus.toast_requested.emit(
                "MQTT Warning",
                "Failed to auto-start MQTT service. Check Preferences.",
                "warning",
            )
    else:
        _logger.info(
            "MQTT auto-start skipped (auto_start=%s, no_mqtt=%s)",
            mqtt_auto_start,
            no_mqtt,
        )

    return app, window


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and launch the ModuSlot desktop application."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if getattr(args, "command", None) == "init-module":
        return _run_init_module(args)

    debug_enabled = bool(args.debug or is_env_truthy(ENV_DEBUG))
    headless_enabled = bool(args.no_gui or is_env_truthy(ENV_HEADLESS))

    if args.config_dir is not None:
        set_runtime_root(Path(args.config_dir))

    ensure_runtime_directories()
    if headless_enabled:
        setup_logging(log_level=logging.DEBUG if debug_enabled else logging.INFO)
        return 0

    app, window = bootstrap_application(
        argv,
        debug=debug_enabled,
        theme=args.theme,
        no_mqtt=args.no_mqtt,
    )
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
