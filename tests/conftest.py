"""Shared pytest fixtures for the SlotForge test suite."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from slotforge.core.app import SlotForgeApplication
from slotforge.core.config import reset_config_manager
from slotforge.core.i18n import reset_i18n
from slotforge.core.logger import ROOT_LOGGER_NAME
from slotforge.core.paths import set_runtime_root
from slotforge.core.theme import reset_theme_manager
from slotforge.core.venv_manager import reset_venv_manager
from slotforge.modules.loader import reset_module_manager
from slotforge.services.db import reset_db_manager
from slotforge.services.event_bus import reset_event_bus
from slotforge.services.mqtt_service import reset_mqtt_service
from slotforge.ui.icons import reset_icon_manager


@pytest.fixture(scope="session")
def qapp_cls() -> type[QApplication]:
    """Use SlotForgeApplication as the pytest-qt QApplication class."""
    return SlotForgeApplication


@pytest.fixture(autouse=True)
def reset_core_state() -> Iterator[None]:
    """Ensure every test starts and ends with clean singleton, DB, MQTT, and module state."""
    set_runtime_root(None)
    reset_config_manager()
    reset_venv_manager()
    reset_module_manager()
    reset_i18n()
    reset_icon_manager()
    reset_theme_manager()
    reset_mqtt_service()
    reset_event_bus()
    reset_db_manager()
    yield
    root_logger = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()
    reset_module_manager()
    reset_mqtt_service()
    reset_db_manager()
    reset_event_bus()
    reset_icon_manager()
    reset_theme_manager()
    reset_i18n()
    reset_venv_manager()
    reset_config_manager()
    set_runtime_root(None)


@pytest.fixture
def isolated_runtime_root(tmp_path: Path) -> Path:
    """Configure an isolated temporary runtime root for a test."""
    return set_runtime_root(tmp_path / ".slotforge")
