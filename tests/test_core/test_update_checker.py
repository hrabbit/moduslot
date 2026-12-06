"""Unit tests for manifest URL sanitization and ModuleUpdateChecker."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pytestqt.qtbot import QtBot

from moduslot.core.update_checker import (
    MAX_UPDATE_PAYLOAD_BYTES,
    ModuleUpdateChecker,
    UpdateCheckResult,
    UpdateCheckWorker,
    sanitize_project_url,
    sanitize_update_url,
)
from moduslot.modules.base import ModuleManifest
from moduslot.modules.loader import ModuleManager


def _mock_http_response(payload: bytes) -> MagicMock:
    resp = MagicMock()
    resp.read.side_effect = lambda limit=-1: payload if limit < 0 else payload[:limit]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def test_url_sanitization_accepts_safe_and_rejects_unsafe_schemes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Project url accepts http/https; update_url accepts https or localhost http."""
    assert sanitize_project_url("https://github.com/moduslot/demo") == (
        "https://github.com/moduslot/demo"
    )
    assert sanitize_project_url("http://example.com/docs") == "http://example.com/docs"
    assert sanitize_project_url("") is None
    assert sanitize_project_url(None) is None

    assert sanitize_update_url("https://example.com/latest.json") == (
        "https://example.com/latest.json"
    )
    assert sanitize_update_url("http://localhost:8000/version.json") == (
        "http://localhost:8000/version.json"
    )
    assert sanitize_update_url("http://127.0.0.1:9000/version.json") == (
        "http://127.0.0.1:9000/version.json"
    )
    assert sanitize_update_url("") is None
    assert sanitize_update_url(None) is None

    with caplog.at_level("WARNING", logger="moduslot.core.update_checker"):
        assert sanitize_project_url("javascript:alert(1)", module_id="evil") is None
        assert sanitize_project_url("file:///etc/passwd", module_id="evil") is None
        assert sanitize_project_url(123, module_id="evil") is None
        assert sanitize_update_url("http://example.com/latest.json", module_id="evil") is None
        assert sanitize_update_url("file:///tmp/v.json", module_id="evil") is None
        assert sanitize_update_url(456, module_id="evil") is None

    assert len(caplog.records) >= 6


def test_module_manager_parses_and_sanitizes_manifest_urls(
    isolated_runtime_root: Path,
) -> None:
    """ModuleManager loads valid url/update_url and clears unsafe schemes to None."""
    modules_dir = isolated_runtime_root / "modules"
    safe_dir = modules_dir / "safe_mod"
    unsafe_dir = modules_dir / "unsafe_mod"
    safe_dir.mkdir(parents=True)
    unsafe_dir.mkdir(parents=True)

    plugin_src = (
        "from moduslot.modules.base import BaseEngine, BaseModule, BaseView\n"
        "class E(BaseEngine): pass\n"
        "class V(BaseView): pass\n"
        "class M(BaseModule):\n"
        "    def create_engine(self): return E()\n"
        "    def create_view(self, e): return V(engine=e)\n"
    )
    (safe_dir / "plugin.py").write_text(plugin_src, encoding="utf-8")
    (unsafe_dir / "plugin.py").write_text(plugin_src, encoding="utf-8")

    (safe_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "safe_mod",
                "name": "Safe Mod",
                "version": "1.0.0",
                "entry_point": "plugin:M",
                "dependencies": {},
                "url": "https://github.com/moduslot/safe_mod",
                "update_url": "https://api.example.com/safe_mod/version.json",
            }
        ),
        encoding="utf-8",
    )
    (unsafe_dir / "module.json").write_text(
        json.dumps(
            {
                "id": "unsafe_mod",
                "name": "Unsafe Mod",
                "version": "1.0.0",
                "entry_point": "plugin:M",
                "dependencies": {},
                "url": "javascript:alert(1)",
                "update_url": "file:///etc/passwd",
            }
        ),
        encoding="utf-8",
    )

    manager = ModuleManager(search_dirs=[modules_dir])
    discovered = {meta.id: meta for meta in manager.discover_modules()}

    assert discovered["safe_mod"].url == "https://github.com/moduslot/safe_mod"
    assert discovered["safe_mod"].update_url == "https://api.example.com/safe_mod/version.json"
    assert discovered["unsafe_mod"].url is None
    assert discovered["unsafe_mod"].update_url is None


def test_update_checker_newer_and_up_to_date_versions() -> None:
    """Mocked HTTP JSON compares SemVer precedence and resolves release_url/notes."""
    checker = ModuleUpdateChecker()
    manifest = ModuleManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        url="https://github.com/moduslot/demo",
        update_url="https://example.com/demo/version.json",
    )

    # Newer version available
    payload = json.dumps(
        {
            "version": "1.2.0",
            "release_url": "https://github.com/moduslot/demo/releases/tag/v1.2.0",
            "notes": "Bug fixes and improvements.",
        }
    ).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_mock_http_response(payload)):
        result = checker.check_module_update(manifest)

    assert result.error is None
    assert result.update_available is True
    assert result.latest_version == "1.2.0"
    assert result.release_url == "https://github.com/moduslot/demo/releases/tag/v1.2.0"
    assert result.notes == "Bug fixes and improvements."

    # Same version -> up to date, release_url falls back to manifest.url
    same_payload = json.dumps({"version": "1.0.0"}).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_mock_http_response(same_payload)):
        same_result = checker.check_module_update(manifest)

    assert same_result.error is None
    assert same_result.update_available is False
    assert same_result.latest_version == "1.0.0"
    assert same_result.release_url == "https://github.com/moduslot/demo"


def test_update_checker_no_url_and_error_handling() -> None:
    """Missing update_url returns immediately; network, JSON, and size errors return structured."""
    checker = ModuleUpdateChecker()

    no_url_manifest = ModuleManifest(id="local", name="Local", version="1.0.0")
    res = checker.check_module_update(no_url_manifest)
    assert res.update_available is False
    assert res.error is None

    unsafe_manifest = ModuleManifest(
        id="bad",
        name="Bad",
        version="1.0.0",
        update_url="ftp://example.com/v.json",
    )
    bad_res = checker.check_module_update(unsafe_manifest)
    assert bad_res.update_available is False
    assert bad_res.error is not None

    manifest = ModuleManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        update_url="https://example.com/v.json",
    )

    with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
        timeout_res = checker.check_module_update(manifest)
    assert timeout_res.update_available is False
    assert timeout_res.error is not None and "timed out" in timeout_res.error

    with patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("offline"),
    ):
        url_err_res = checker.check_module_update(manifest)
    assert url_err_res.error is not None

    with patch("urllib.request.urlopen", return_value=_mock_http_response(b"{not-json")):
        json_err_res = checker.check_module_update(manifest)
    assert json_err_res.error is not None

    with patch("urllib.request.urlopen", return_value=_mock_http_response(b"[]")):
        non_dict_res = checker.check_module_update(manifest)
    assert non_dict_res.error is not None

    with patch("urllib.request.urlopen", return_value=_mock_http_response(b'{"notes": "hi"}')):
        missing_ver_res = checker.check_module_update(manifest)
    assert missing_ver_res.error is not None

    oversized = b"x" * (MAX_UPDATE_PAYLOAD_BYTES + 10)
    with patch("urllib.request.urlopen", return_value=_mock_http_response(oversized)):
        size_res = checker.check_module_update(manifest)
    assert size_res.error is not None and "64 KB" in size_res.error


def test_update_check_worker_emits_result_on_background_thread(qtbot: QtBot) -> None:
    """UpdateCheckWorker executes ModuleUpdateChecker off-thread and emits UpdateCheckResult."""
    manifest = ModuleManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        update_url="https://example.com/v.json",
    )
    expected = UpdateCheckResult(
        module_id="demo",
        current_version="1.0.0",
        latest_version="1.1.0",
        update_available=True,
        release_url="https://example.com/releases/v1.1.0",
    )
    mock_checker = MagicMock(spec=ModuleUpdateChecker)
    mock_checker.check_module_update.return_value = expected

    worker = UpdateCheckWorker(manifest, checker=mock_checker)
    with qtbot.waitSignal(worker.finished_check, timeout=3000) as blocker:
        worker.start()
    worker.wait(2000)

    assert blocker.args == [expected]
