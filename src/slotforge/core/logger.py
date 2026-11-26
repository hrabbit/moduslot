"""Centralized rotating file and console logging for SlotForge."""

from __future__ import annotations

import contextlib
import logging
from logging.handlers import RotatingFileHandler

from slotforge.core import paths

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_FILENAME = "slotforge.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3
ROOT_LOGGER_NAME = "slotforge"
QT_LOGGING_FILTER_RULES = "qt.qpa.theme.gnome.warning=false\nqt.qpa.theme.gnome.debug=false"


def _configure_qt_logging_filters() -> None:
    """Suppress noisy upstream Qt portal theme warnings when PySide6 is available."""
    with contextlib.suppress(Exception):
        from PySide6.QtCore import QLoggingCategory

        QLoggingCategory.setFilterRules(QT_LOGGING_FILTER_RULES)


def setup_logging(log_level: int = logging.INFO) -> logging.Logger:
    """Configure deduplicated rotating file and console handlers on the SlotForge logger."""
    _configure_qt_logging_filters()

    logs_dir = paths.get_logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / LOG_FILENAME

    slotforge_logger = logging.getLogger(ROOT_LOGGER_NAME)
    slotforge_logger.setLevel(log_level)
    slotforge_logger.propagate = False

    for existing_handler in list(slotforge_logger.handlers):
        slotforge_logger.removeHandler(existing_handler)
        existing_handler.close()

    formatter = logging.Formatter(LOG_FORMAT)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=MAX_LOG_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(log_level)
    stream_handler.setFormatter(formatter)

    slotforge_logger.addHandler(file_handler)
    slotforge_logger.addHandler(stream_handler)
    return slotforge_logger


def get_logger(name: str) -> logging.Logger:
    """Return a logger enforcing the ``slotforge.*`` naming hierarchy."""
    cleaned = name.strip()
    if not cleaned:
        msg = "Logger name must be a non-empty string."
        raise ValueError(msg)

    if cleaned == ROOT_LOGGER_NAME or cleaned.startswith(f"{ROOT_LOGGER_NAME}."):
        normalized = cleaned
    else:
        normalized = f"{ROOT_LOGGER_NAME}.{cleaned}"

    return logging.getLogger(normalized)
