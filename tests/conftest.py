"""Shared pytest fixtures for the SlotForge test suite."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from slotforge.core.i18n import reset_i18n
from slotforge.core.logger import ROOT_LOGGER_NAME
from slotforge.core.paths import set_runtime_root
from slotforge.core.theme import reset_theme_manager


@pytest.fixture(autouse=True)
def reset_core_state() -> Iterator[None]:
    """Ensure every test starts and ends with clean core singleton and path state."""
    set_runtime_root(None)
    reset_i18n()
    reset_theme_manager()
    yield
    root_logger = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()
    set_runtime_root(None)
    reset_i18n()
    reset_theme_manager()


@pytest.fixture
def isolated_runtime_root(tmp_path: Path) -> Path:
    """Configure an isolated temporary runtime root for a test."""
    return set_runtime_root(tmp_path / ".slotforge")
