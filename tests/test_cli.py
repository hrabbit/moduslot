"""Unit tests for full CLI application bootstrapping in moduslot.__main__."""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from moduslot.__main__ import bootstrap_application, build_parser, main
from moduslot.core.logger import ROOT_LOGGER_NAME
from moduslot.core.theme import DEFAULT_COLOR_MODE, DEFAULT_STYLE, get_theme_manager
from moduslot.services.mqtt_service import get_mqtt_service


def test_parser_accepts_all_cli_flags(tmp_path: Path) -> None:
    """build_parser supports --config-dir, --debug, --theme, --no-mqtt, and --no-gui."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "--config-dir",
            str(tmp_path / "cfg"),
            "--debug",
            "--theme",
            "Modern Light",
            "--no-mqtt",
            "--no-gui",
        ]
    )
    assert args.config_dir == tmp_path / "cfg"
    assert args.debug is True
    assert args.theme == "Modern Light"
    assert args.no_mqtt is True
    assert args.no_gui is True


def test_bootstrap_application_initializes_services_theme_and_window(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """bootstrap_application wires core services, applies Modern Dark, and creates MainWindow."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".moduslot"

    app, window = bootstrap_application([], no_mqtt=True)
    assert app is qapp
    assert app.applicationName() == "ModuSlot"
    from moduslot import __version__

    assert app.applicationVersion() == __version__
    assert get_theme_manager().current_style == DEFAULT_STYLE
    assert get_theme_manager().current_color_mode == DEFAULT_COLOR_MODE
    assert app.styleSheet() != ""
    assert get_mqtt_service().status == "disconnected"
    window.close()


def test_bootstrap_application_respects_debug_and_theme_overrides(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """bootstrap_application applies --debug log level and --theme override with fallback."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".moduslot"

    _app, window = bootstrap_application(
        [],
        debug=True,
        theme="Modern Light",
        no_mqtt=True,
        search_dirs=[],
    )
    assert logging.getLogger(ROOT_LOGGER_NAME).level == logging.DEBUG
    assert get_theme_manager().current_theme == "Modern Light"
    window.close()

    # Unknown theme falls back cleanly to DEFAULT_STYLE / DEFAULT_COLOR_MODE
    _app2, window2 = bootstrap_application(
        [],
        theme="NonExistent Theme",
        no_mqtt=True,
        search_dirs=[],
    )
    assert get_theme_manager().current_style == DEFAULT_STYLE
    assert get_theme_manager().current_color_mode == DEFAULT_COLOR_MODE
    window2.close()


def test_main_launches_gui_and_returns_app_exec_code(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """main() bootstraps services, shows MainWindow, and returns QApplication.exec() status."""
    assert qapp is not None
    runtime_dir = tmp_path / "gui_runtime"

    with patch.object(QApplication, "exec", return_value=0) as mock_exec:
        exit_code = main(["--config-dir", str(runtime_dir), "--no-mqtt", "--debug"])

    assert exit_code == 0
    mock_exec.assert_called_once()
    assert (runtime_dir / "logs" / "moduslot.log").is_file()
    assert logging.getLogger(ROOT_LOGGER_NAME).level == logging.DEBUG


def test_bootstrap_creates_moduslot_application_when_none_exists(
    isolated_runtime_root: Path,
) -> None:
    """bootstrap_application instantiates ModuSlotApplication if no QApplication is active."""
    assert isolated_runtime_root.name == ".moduslot"
    real_app = QApplication.instance()
    assert isinstance(real_app, QApplication)

    with (
        patch("moduslot.__main__.QApplication.instance", return_value=None),
        patch("moduslot.__main__.ModuSlotApplication", return_value=real_app) as mock_app_cls,
    ):
        app, window = bootstrap_application(["moduslot"], no_mqtt=True, search_dirs=[])
        mock_app_cls.assert_called_once_with(["moduslot"])
        assert app is real_app
        window.close()
