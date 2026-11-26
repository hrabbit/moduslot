"""Three-tier internationalization (i18n) subsystem for SlotForge."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from slotforge.core import paths
from slotforge.core.logger import get_logger

_logger = get_logger("core.i18n")

DEFAULT_LANGUAGE = "en"
OVERRIDES_FILENAME = "overrides.json"
CORE_FALLBACK_PATH = Path(__file__).resolve().parent.parent / "assets" / "i18n" / "en.json"


def _load_json_dict(file_path: Path) -> dict[str, str]:
    """Load a flat string-to-string JSON dictionary from ``file_path``."""
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        msg = f"Translation file must contain a JSON object: {file_path}"
        raise ValueError(msg)
    return {str(k): str(v) for k, v in raw.items()}


class I18nManager:
    """Thread-safe 3-tier translation manager.

    Resolution order:
    1. User local overrides: ``paths.get_languages_dir() / <lang> / "overrides.json"``
    2. Active module dictionaries registered for ``<lang>``
    3. Core English fallback: bundled ``src/slotforge/assets/i18n/en.json``
    4. Provided ``default`` value or raw ``key`` string
    """

    def __init__(self, fallback_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._current_lang: str = DEFAULT_LANGUAGE
        self._fallback_path = fallback_path or CORE_FALLBACK_PATH
        self._core_fallback: dict[str, str] = self._load_core_fallback()
        self._module_dicts: dict[str, dict[str, dict[str, str]]] = {}

    @property
    def current_language(self) -> str:
        """Return the currently active language code."""
        with self._lock:
            return self._current_lang

    def _load_core_fallback(self) -> dict[str, str]:
        """Load the bundled core English fallback dictionary if available."""
        if not self._fallback_path.is_file():
            _logger.warning("Core fallback i18n file not found: %s", self._fallback_path)
            return {}
        try:
            return _load_json_dict(self._fallback_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            _logger.warning(
                "Failed to load core fallback i18n file %s: %s",
                self._fallback_path,
                exc,
            )
            return {}

    def _load_user_overrides(self, lang_code: str) -> dict[str, str]:
        """Load user-local overrides for ``lang_code`` if present."""
        override_path = paths.get_languages_dir() / lang_code / OVERRIDES_FILENAME
        if not override_path.is_file():
            return {}
        try:
            return _load_json_dict(override_path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            _logger.warning("Failed to load user i18n overrides %s: %s", override_path, exc)
            return {}

    def set_language(self, lang_code: str) -> None:
        """Switch the active language code."""
        cleaned = lang_code.strip()
        if not cleaned:
            msg = "Language code must be a non-empty string."
            raise ValueError(msg)
        with self._lock:
            self._current_lang = cleaned

    def register_module_dictionary(
        self,
        module_id: str,
        lang_code: str,
        dict_data: dict[str, str] | Path,
    ) -> None:
        """Register translations for ``module_id`` and ``lang_code`` from a dict or JSON file."""
        cleaned_module = module_id.strip()
        cleaned_lang = lang_code.strip()
        if not cleaned_module or not cleaned_lang:
            msg = "module_id and lang_code must be non-empty strings."
            raise ValueError(msg)

        if isinstance(dict_data, Path):
            translations = _load_json_dict(dict_data)
        else:
            translations = {str(k): str(v) for k, v in dict_data.items()}

        with self._lock:
            lang_bucket = self._module_dicts.setdefault(cleaned_lang, {})
            existing = lang_bucket.get(cleaned_module)
            if existing is not None:
                existing.update(translations)
            else:
                lang_bucket[cleaned_module] = translations

    def unregister_module_dictionary(self, module_id: str) -> None:
        """Remove all registered translation dictionaries for ``module_id``."""
        cleaned_module = module_id.strip()
        if not cleaned_module:
            return
        with self._lock:
            for lang_bucket in self._module_dicts.values():
                lang_bucket.pop(cleaned_module, None)

    def t(self, key: str, default: str | None = None, **kwargs: Any) -> str:
        """Translate ``key`` across the 3-tier hierarchy with optional formatting."""
        with self._lock:
            lang = self._current_lang
            template: str | None = None

            # Tier 1: User local overrides
            user_overrides = self._load_user_overrides(lang)
            if key in user_overrides:
                template = user_overrides[key]

            # Tier 2: Registered module dictionaries (preferring module-prefixed match)
            if template is None:
                lang_modules = self._module_dicts.get(lang, {})
                if "." in key:
                    prefix = key.split(".", 1)[0]
                    prefixed_dict = lang_modules.get(prefix)
                    if prefixed_dict is not None and key in prefixed_dict:
                        template = prefixed_dict[key]
                    elif lang != DEFAULT_LANGUAGE:
                        fallback_mod_dict = self._module_dicts.get(DEFAULT_LANGUAGE, {}).get(prefix)
                        if fallback_mod_dict is not None and key in fallback_mod_dict:
                            template = fallback_mod_dict[key]

                if template is None:
                    for module_translations in lang_modules.values():
                        if key in module_translations:
                            template = module_translations[key]
                            break

            # Tier 3: Core English fallback
            if template is None and key in self._core_fallback:
                template = self._core_fallback[key]

            # Tier 4: Explicit default or raw key
            if template is None:
                template = default if default is not None else key

        if kwargs:
            try:
                return template.format(**kwargs)
            except (KeyError, ValueError, IndexError):
                _logger.warning("Failed to format translation key %r with %r", key, kwargs)
                return template
        return template

    def tr(self, key: str, default: str | None = None, **kwargs: Any) -> str:
        """Translate ``key`` delegating to active module catalogs or core shell fallback."""
        return self.t(key, default=default, **kwargs)


_i18n_lock = threading.Lock()
_i18n_instance: I18nManager | None = None


def get_i18n() -> I18nManager:
    """Return the process-wide thread-safe ``I18nManager`` singleton."""
    global _i18n_instance
    with _i18n_lock:
        if _i18n_instance is None:
            _i18n_instance = I18nManager()
        return _i18n_instance


def reset_i18n() -> None:
    """Reset the global ``I18nManager`` singleton (primarily for testing)."""
    global _i18n_instance
    with _i18n_lock:
        _i18n_instance = None
