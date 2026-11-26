"""Unit tests for slotforge.core.logger."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from slotforge.core import paths
from slotforge.core.logger import (
    BACKUP_COUNT,
    LOG_FILENAME,
    LOG_FORMAT,
    MAX_LOG_BYTES,
    get_logger,
    setup_logging,
)


def test_setup_logging_creates_file_and_handlers(
    isolated_runtime_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """setup_logging creates slotforge.log with rotating file and stream handlers."""
    logger = setup_logging(logging.DEBUG)

    log_file = isolated_runtime_root / "logs" / LOG_FILENAME
    assert log_file.is_file()
    assert logger.level == logging.DEBUG
    assert logger.propagate is False

    file_handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
    stream_handlers = [
        h
        for h in logger.handlers
        if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
    ]
    assert len(file_handlers) == 1
    assert len(stream_handlers) == 1

    file_handler = file_handlers[0]
    assert file_handler.maxBytes == MAX_LOG_BYTES
    assert file_handler.backupCount == BACKUP_COUNT
    assert file_handler.encoding == "utf-8"
    assert file_handler.formatter is not None
    assert file_handler.formatter._fmt == LOG_FORMAT

    child_logger = get_logger("core.test_component")
    child_logger.info("hello slotforge")
    for handler in logger.handlers:
        handler.flush()

    file_contents = log_file.read_text(encoding="utf-8")
    assert "[INFO] slotforge.core.test_component: hello slotforge" in file_contents

    stderr_output = capsys.readouterr().err
    assert "[INFO] slotforge.core.test_component: hello slotforge" in stderr_output


def test_setup_logging_replaces_existing_handlers_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Repeated setup_logging calls replace handlers without duplicating them."""
    logs_dir = tmp_path / "custom_logs"
    monkeypatch.setattr(paths, "get_logs_dir", lambda: logs_dir)

    first = setup_logging(logging.INFO)
    second = setup_logging(logging.WARNING)

    assert first is second
    assert len(second.handlers) == 2
    assert second.level == logging.WARNING


def test_setup_logging_repeated_calls_do_not_duplicate_log_entries(
    isolated_runtime_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Repeated setup_logging() calls emit each log record once without root propagation."""
    python_root = logging.getLogger()
    root_records: list[logging.LogRecord] = []

    class _RootSpyHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            root_records.append(record)

    spy = _RootSpyHandler()
    python_root.addHandler(spy)
    try:
        setup_logging(logging.INFO)
        setup_logging(logging.INFO)
        setup_logging(logging.INFO)

        test_logger = get_logger("core.dedup_test")
        marker = "unique-dedup-log-marker-33"
        test_logger.info(marker)

        slotforge_logger = logging.getLogger("slotforge")
        for handler in slotforge_logger.handlers:
            handler.flush()

        stderr_text = capsys.readouterr().err
        assert stderr_text.count(marker) == 1

        log_text = (isolated_runtime_root / "logs" / LOG_FILENAME).read_text(encoding="utf-8")
        assert log_text.count(marker) == 1
        assert all(marker not in rec.getMessage() for rec in root_records)
    finally:
        python_root.removeHandler(spy)


def test_rotating_file_handler_rolls_over(isolated_runtime_root: Path) -> None:
    """RotatingFileHandler rotates log files when maxBytes is exceeded."""
    logger = setup_logging(logging.INFO)
    file_handler = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
    file_handler.maxBytes = 128

    child = get_logger("modules.telemetry")
    for idx in range(10):
        child.info("payload-%s-%s", idx, "x" * 40)

    log_dir = isolated_runtime_root / "logs"
    assert (log_dir / LOG_FILENAME).is_file()
    assert (log_dir / f"{LOG_FILENAME}.1").is_file()


def test_get_logger_enforces_slotforge_hierarchy() -> None:
    """get_logger prefixes non-slotforge names and preserves slotforge.* names."""
    assert get_logger("slotforge").name == "slotforge"
    assert get_logger("slotforge.core.paths").name == "slotforge.core.paths"
    assert get_logger("core.paths").name == "slotforge.core.paths"
    assert get_logger("modules.dashboard").name == "slotforge.modules.dashboard"


@pytest.mark.parametrize("invalid_name", ["", "   "])
def test_get_logger_rejects_empty_name(invalid_name: str) -> None:
    """get_logger raises ValueError when given an empty or whitespace-only name."""
    with pytest.raises(ValueError, match="non-empty"):
        get_logger(invalid_name)
