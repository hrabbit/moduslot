"""Unit tests for slotforge.core.i18n."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from slotforge.core import paths
from slotforge.core.i18n import I18nManager, get_i18n, reset_i18n


def test_three_tier_resolution_hierarchy(
    isolated_runtime_root: Path,
) -> None:
    """User overrides beat module dictionaries, which beat core English fallback."""
    manager = I18nManager()
    assert manager.current_language == "en"

    # Tier 3: Core English fallback
    assert manager.t("common.ok") == "OK"
    assert manager.t("status.modules_active", count=5) == "5 modules active"

    # Tier 2: Module dictionary overrides core fallback
    manager.register_module_dictionary(
        "demo_mod",
        "en",
        {"common.ok": "Confirm", "demo_mod.start": "Start Demo"},
    )
    assert manager.t("common.ok") == "Confirm"
    assert manager.tr("demo_mod.start") == "Start Demo"

    # Tier 1: User local overrides beat both module and core
    override_dir = isolated_runtime_root / "languages" / "en"
    override_dir.mkdir(parents=True, exist_ok=True)
    (override_dir / "overrides.json").write_text(
        json.dumps({"common.ok": "Aye", "demo_mod.start": "Go!"}),
        encoding="utf-8",
    )
    assert manager.t("common.ok") == "Aye"
    assert manager.tr("demo_mod.start") == "Go!"


def test_language_switching_and_file_registration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Switching language selects matching module/override files and falls back gracefully."""
    monkeypatch.setattr(paths, "get_languages_dir", lambda: tmp_path / "languages")

    module_i18n_file = tmp_path / "de.json"
    module_i18n_file.write_text(
        json.dumps({"demo_mod.items": "Noch {count} Elemente"}),
        encoding="utf-8",
    )

    manager = I18nManager()
    manager.register_module_dictionary("demo_mod", "en", {"demo_mod.only_en": "English Only"})
    manager.register_module_dictionary("demo_mod", "de", module_i18n_file)
    manager.set_language("de")

    assert manager.current_language == "de"
    assert manager.tr("demo_mod.items", count=3) == "Noch 3 Elemente"
    # Module-prefixed key missing in 'de' falls back to module's 'en' dictionary
    assert manager.tr("demo_mod.only_en") == "English Only"
    # Key not in de module falls back to core en.json
    assert manager.t("common.cancel") == "Cancel"
    # Key missing everywhere returns default or raw key
    assert manager.t("unknown.key") == "unknown.key"
    assert manager.t("unknown.key", default="Fallback") == "Fallback"

    # Unregistering removes all module translations
    manager.unregister_module_dictionary("demo_mod")
    manager.unregister_module_dictionary("   ")
    assert manager.tr("demo_mod.items") == "demo_mod.items"


def test_interpolation_handles_missing_format_arguments(isolated_runtime_root: Path) -> None:
    """Malformed or incomplete interpolation kwargs return the template without raising."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = I18nManager()
    assert manager.t("status.modules_active", wrong_arg=1) == "{count} modules active"


def test_corrupt_or_missing_files_handled_gracefully(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Corrupt override/fallback JSON files do not crash translation lookup."""
    missing_fallback = I18nManager(fallback_path=tmp_path / "does_not_exist.json")
    assert missing_fallback.t("common.ok") == "common.ok"

    bad_fallback_path = tmp_path / "bad_fallback.json"
    bad_fallback_path.write_text('["not", "a", "dict"]', encoding="utf-8")
    bad_fallback = I18nManager(fallback_path=bad_fallback_path)
    assert bad_fallback.t("common.ok") == "common.ok"

    override_dir = isolated_runtime_root / "languages" / "en"
    override_dir.mkdir(parents=True, exist_ok=True)
    (override_dir / "overrides.json").write_text("{not valid json", encoding="utf-8")
    manager = I18nManager()
    assert manager.t("common.ok") == "OK"


def test_validation_errors_on_empty_inputs() -> None:
    """Empty language codes or module IDs raise ValueError."""
    manager = I18nManager()
    with pytest.raises(ValueError, match="Language code"):
        manager.set_language("   ")
    with pytest.raises(ValueError, match="module_id and lang_code"):
        manager.register_module_dictionary("", "en", {"a": "b"})
    with pytest.raises(ValueError, match="module_id and lang_code"):
        manager.register_module_dictionary("mod", "  ", {"a": "b"})


def test_get_i18n_singleton_and_reset() -> None:
    """get_i18n returns a consistent singleton until reset_i18n is called."""
    first = get_i18n()
    second = get_i18n()
    assert first is second

    reset_i18n()
    third = get_i18n()
    assert third is not first
