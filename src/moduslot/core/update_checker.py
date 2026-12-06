"""Non-blocking SemVer update checker and manifest URL sanitization."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from moduslot.core.logger import get_logger
from moduslot.core.resolver import parse_version
from moduslot.modules.base import ModuleManifest

_logger = get_logger("core.update_checker")

MAX_UPDATE_PAYLOAD_BYTES = 64 * 1024
_USER_AGENT = "ModuSlot/1.0"
_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1"})


def sanitize_project_url(raw_url: Any, *, module_id: str | None = None) -> str | None:
    """Validate and return a safe ``http://`` or ``https://`` project URL, or ``None``."""
    if raw_url is None:
        return None
    if not isinstance(raw_url, str):
        _logger.warning(
            "Module %r has non-string 'url' (%r); ignoring.",
            module_id or "<unknown>",
            raw_url,
        )
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc):
        return cleaned
    _logger.warning(
        "Module %r has unsafe or invalid 'url' (%r); only http:// and https:// are allowed.",
        module_id or "<unknown>",
        cleaned,
    )
    return None


def sanitize_update_url(raw_url: Any, *, module_id: str | None = None) -> str | None:
    """Validate and return a safe ``https://`` update URL (or local ``http://``), or ``None``."""
    if raw_url is None:
        return None
    if not isinstance(raw_url, str):
        _logger.warning(
            "Module %r has non-string 'update_url' (%r); ignoring.",
            module_id or "<unknown>",
            raw_url,
        )
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    parsed = urllib.parse.urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme == "https" and bool(parsed.netloc):
        return cleaned
    if scheme == "http" and (parsed.hostname or "").lower() in _LOCALHOST_HOSTS:
        return cleaned
    _logger.warning(
        "Module %r has unsafe or invalid 'update_url' (%r); "
        "only https:// (or localhost http://) is allowed.",
        module_id or "<unknown>",
        cleaned,
    )
    return None


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    """Structured result from checking a module's remote SemVer update endpoint."""

    module_id: str
    current_version: str
    latest_version: str | None = None
    update_available: bool = False
    release_url: str | None = None
    notes: str | None = None
    error: str | None = None


class ModuleUpdateChecker:
    """Fetches remote JSON version manifests and compares SemVer precedence safely."""

    def check_module_update(
        self,
        manifest: ModuleManifest,
        timeout_s: float = 5.0,
    ) -> UpdateCheckResult:
        """Check ``manifest.update_url`` for a newer SemVer release without raising."""
        if not manifest.update_url:
            return UpdateCheckResult(
                module_id=manifest.id,
                current_version=manifest.version,
                update_available=False,
                release_url=sanitize_project_url(manifest.url, module_id=manifest.id),
            )

        safe_update_url = sanitize_update_url(manifest.update_url, module_id=manifest.id)
        if safe_update_url is None:
            return UpdateCheckResult(
                module_id=manifest.id,
                current_version=manifest.version,
                update_available=False,
                release_url=sanitize_project_url(manifest.url, module_id=manifest.id),
                error="Invalid or unsafe update_url.",
            )

        req = urllib.request.Request(
            safe_update_url,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as response:
                raw_bytes = response.read(MAX_UPDATE_PAYLOAD_BYTES + 1)
            if len(raw_bytes) > MAX_UPDATE_PAYLOAD_BYTES:
                return UpdateCheckResult(
                    module_id=manifest.id,
                    current_version=manifest.version,
                    update_available=False,
                    release_url=sanitize_project_url(manifest.url, module_id=manifest.id),
                    error="Update payload exceeded 64 KB safety limit.",
                )

            data = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(data, dict):
                msg = "Remote update manifest must be a JSON object."
                raise ValueError(msg)

            raw_latest = data.get("version")
            if not isinstance(raw_latest, str) or not raw_latest.strip():
                msg = "Remote update manifest is missing a valid 'version' string."
                raise ValueError(msg)

            latest_version = raw_latest.strip()
            current_tuple = parse_version(manifest.version)
            latest_tuple = parse_version(latest_version)
            update_available = latest_tuple > current_tuple

            release_url = sanitize_project_url(
                data.get("release_url"), module_id=manifest.id
            ) or sanitize_project_url(manifest.url, module_id=manifest.id)
            raw_notes = data.get("notes")
            notes = raw_notes.strip() if isinstance(raw_notes, str) and raw_notes.strip() else None

            return UpdateCheckResult(
                module_id=manifest.id,
                current_version=manifest.version,
                latest_version=latest_version,
                update_available=update_available,
                release_url=release_url,
                notes=notes,
            )
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            ValueError,
        ) as exc:
            _logger.warning("Update check failed for module %r: %s", manifest.id, exc)
            return UpdateCheckResult(
                module_id=manifest.id,
                current_version=manifest.version,
                update_available=False,
                release_url=sanitize_project_url(manifest.url, module_id=manifest.id),
                error=str(exc),
            )


class UpdateCheckWorker(QThread):
    """Background worker thread running ``ModuleUpdateChecker`` off the Qt GUI thread."""

    finished_check = Signal(object)

    def __init__(
        self,
        manifest: ModuleManifest,
        *,
        checker: ModuleUpdateChecker | None = None,
        timeout_s: float = 5.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._manifest = manifest
        self._checker = checker if checker is not None else ModuleUpdateChecker()
        self._timeout_s = timeout_s

    def run(self) -> None:
        """Execute the update check on the worker thread and emit ``finished_check``."""
        result = self._checker.check_module_update(self._manifest, timeout_s=self._timeout_s)
        self.finished_check.emit(result)
