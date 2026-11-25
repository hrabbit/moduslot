"""Unit tests for full CLI application bootstrapping in slotforge.__main__."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from slotforge.__main__ import bootstrap_application, main
from slotforge.core.theme import DEFAULT_THEME, get_theme_manager


def test_bootstrap_application_initializes_services_theme_and_window(
    qapp: QApplication,
    isolated_runtime_root: Path,
) -> None:
    """bootstrap_application wires core services, applies Modern Dark, and creates MainWindow."""
    assert qapp is not None
    assert isolated_runtime_root.name == ".slotforge"

    app, window = bootstrap_application([])
    assert app is qapp
    assert get_theme_manager().current_theme == DEFAULT_THEME
    assert "#0B0F19" in app.styleSheet()
    window.close()


def test_main_launches_gui_and_returns_app_exec_code(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """main() bootstraps services, shows MainWindow, and returns QApplication.exec() status."""
    assert qapp is not None
    runtime_dir = tmp_path / "gui_runtime"

    with patch.object(QApplication, "exec", return_value=0) as mock_exec:
        exit_code = main(["--config-dir", str(runtime_dir)])

    assert exit_code == 0
    mock_exec.assert_called_once()
    assert (runtime_dir / "logs" / "slotforge.log").is_file()


def test_bootstrap_creates_qapplication_when_none_exists(
    isolated_runtime_root: Path,
) -> None:
    """bootstrap_application instantiates QApplication if no instance is active."""
    assert isolated_runtime_root.name == ".slotforge"
    real_app = QApplication.instance()
    assert isinstance(real_app, QApplication)

    with patch("slotforge.__main__.QApplication", return_value=real_app) as mock_qapp_cls:
        mock_qapp_cls.instance.return_value = None
        app, window = bootstrap_application(["slotforge"])
        mock_qapp_cls.assert_called_once_with(["slotforge"])
        assert app is real_app
        window.close()
