"""Localization helpers (stdlib gettext only).

Catalogs live inside the package at
``package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo`` so every
distribution format finds them without extra packaging paths.

Language resolution (D3):
- ``Auto (System)`` reads ``LANGUAGE`` (colon-separated priority list), then
  ``LC_ALL``, ``LC_MESSAGES``, ``LANG``.
- The locale is stripped of encoding/modifier and matched against available
  catalogs: exact code first, then the language prefix.
- ``C``, ``POSIX``, empty, and unknown values fall back to English (``en``).

Translations are GUI-only (D21). The CLI calls :func:`init_english` so command
output never loads a translated catalog. Logs, journal entries, exception
messages and machine-readable output are never translated (D4).
"""

from __future__ import annotations

import gettext
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

DOMAIN = "package-purger"
ENGLISH = "en"
AUTO_LANGUAGE = "auto"
PACKAGE_LOCALE_ENV = "PACKAGE_PURGER_LOCALE_DIR"
PACKAGE_LANG_ENV = "PACKAGE_PURGER_LANG"


@dataclass(frozen=True)
class Language:
    """A selectable UI language."""

    code: str
    name: str
    rtl: bool = False


# Endonym display names for known languages. Unknown catalogs fall back to
# their language code as the display name.
LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "de": "Deutsch",
    "es": "Español",
    "fr": "Français",
    "it": "Italiano",
    "nl": "Nederlands",
    "pl": "Polski",
    "pt": "Português",
    "pt_BR": "Português (Brasil)",
    "ru": "Русский",
    "uk": "Українська",
    "cs": "Čeština",
    "sv": "Svenska",
    "da": "Dansk",
    "fi": "Suomi",
    "nb": "Norsk bokmål",
    "el": "Ελληνικά",
    "tr": "Türkçe",
    "ja": "日本語",
    "ko": "한국어",
    "zh_CN": "简体中文",
    "zh_TW": "中文 (繁體)",
    "ar": "العربية",
    "he": "עברית",
    "fa": "فارسی",
    "hi": "हिन्दी",
}

RTL_LANGUAGES = frozenset({"ar", "he", "fa", "ur"})

_translation: gettext.NullTranslations = gettext.NullTranslations()
_current_language: str = ENGLISH


def locale_dir() -> Path:
    """Return the bundled catalog directory; env override for tests."""
    override = os.environ.get(PACKAGE_LOCALE_ENV)
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "locale"


def _catalog_path(lang: str) -> Path:
    return locale_dir() / lang / "LC_MESSAGES" / f"{DOMAIN}.mo"


def _catalog_codes() -> list[str]:
    """Language codes with a compiled catalog in ``locale_dir()``."""
    base = locale_dir()
    try:
        entries = list(base.iterdir())
    except OSError:
        return []
    codes: list[str] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        mo = entry / "LC_MESSAGES" / f"{DOMAIN}.mo"
        if mo.is_file():
            codes.append(entry.name)
    return sorted(codes)


def available_languages() -> list[Language]:
    """Return English plus every language with a compiled catalog."""
    result = [Language(ENGLISH, LANGUAGE_NAMES[ENGLISH])]
    for code in _catalog_codes():
        if code == ENGLISH:
            continue
        name = LANGUAGE_NAMES.get(code, code)
        result.append(Language(code, name, rtl=code.split("_")[0] in RTL_LANGUAGES))
    return result


def normalize_locale(value: str) -> str:
    """Strip encoding/modifier and canonicalize ``lang_REGION``."""
    raw = value.strip()
    if not raw:
        return ""
    raw = raw.split(".", 1)[0]
    raw = raw.split("@", 1)[0]
    raw = raw.replace("-", "_")
    parts = [part for part in raw.split("_") if part]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0].lower()
    return f"{parts[0].lower()}_{parts[1].upper()}"


def _match_language(token: str, codes: list[str]) -> str | None:
    """Match a normalized locale token against available catalog codes."""
    if not token:
        return None
    lowered = {code.lower(): code for code in codes}
    if token.lower() in lowered:
        return lowered[token.lower()]
    prefix = token.split("_", 1)[0].lower()
    if prefix in lowered:
        return lowered[prefix]
    # A base locale (``de``) can use a regional catalog (``de_DE``) when it is
    # the only one for that language.
    for code_lower, code in lowered.items():
        if code_lower.startswith(prefix + "_"):
            return code
    return None


def detect_system_language(env: Mapping[str, str] | None = None) -> str:
    """Resolve the system locale to an available language code (or ``en``)."""
    source: Mapping[str, str] = os.environ if env is None else env
    codes = [ENGLISH] + _catalog_codes()
    candidates: list[str] = []
    language = source.get("LANGUAGE", "")
    if language:
        candidates.extend(part.strip() for part in language.split(":") if part.strip())
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = (source.get(key) or "").strip()
        if value:
            candidates.append(value)
    for candidate in candidates:
        normalized = normalize_locale(candidate)
        if candidate.upper() in ("C", "POSIX") or normalized.lower() in ("c", "posix"):
            # An explicit C/POSIX locale disables localization; lower-priority
            # variables (for example LANG=de_DE after LC_ALL=C) must not revive it.
            return ENGLISH
        matched = _match_language(normalized, codes)
        if matched:
            return matched
    return ENGLISH


def is_rtl(language: str) -> bool:
    """Return True when *language* is a right-to-left language."""
    return normalize_locale(language).split("_", 1)[0].lower() in RTL_LANGUAGES


def resolve_language(language: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Resolve setting/env to a concrete available language code."""
    source: Mapping[str, str] = os.environ if env is None else env
    override = (source.get(PACKAGE_LANG_ENV) or "").strip()
    if override:
        requested = override
    elif language is None or str(language).strip().lower() in ("", AUTO_LANGUAGE, "system"):
        return detect_system_language(source)
    else:
        requested = str(language).strip()
    codes = [ENGLISH] + _catalog_codes()
    normalized = normalize_locale(requested)
    if normalized.lower() == ENGLISH:
        return ENGLISH
    return _match_language(normalized, codes) or ENGLISH


def init_english() -> str:
    """Force English without resolving locale env or loading any catalog.

    Used by the CLI and non-GUI entry points (D21).
    """
    global _translation, _current_language
    _translation = gettext.NullTranslations()
    _current_language = ENGLISH
    return ENGLISH


def init(language: str | None = None) -> str:
    """Load the catalog for *language* and install translation helpers.

    Returns the effective language code. Never raises; missing catalogs fall
    back to English silently.
    """
    global _translation, _current_language
    effective = resolve_language(language)
    translation: gettext.NullTranslations
    try:
        if effective != ENGLISH and _catalog_path(effective).is_file():
            translation = gettext.translation(
                DOMAIN,
                localedir=str(locale_dir()),
                languages=[effective],
                fallback=True,
            )
            # fallback=True may yield NullTranslations when the catalog is
            # malformed or unreadable; report the honest effective language.
            if type(translation) is gettext.NullTranslations:
                effective = ENGLISH
        else:
            translation = gettext.NullTranslations()
            effective = ENGLISH
    except Exception:
        translation = gettext.NullTranslations()
        effective = ENGLISH
    _translation = translation
    _current_language = effective
    return effective


def current_language() -> str:
    """Return the language loaded by the last :func:`init` call."""
    return _current_language


def _(msg: str) -> str:
    """Translate a singular message (runtime lookup)."""
    return _translation.gettext(msg)


def ngettext(singular: str, plural: str, n: int) -> str:
    """Translate a plural message according to the catalog's plural forms."""
    return _translation.ngettext(singular, plural, n)


def pgettext(context: str, msg: str) -> str:
    """Translate a message with a disambiguation context."""
    getter = getattr(_translation, "pgettext", None)
    if callable(getter):
        return getter(context, msg)
    return _translation.gettext(msg)


def N_(msg: str) -> str:
    """Mark a string for extraction without translating it now."""
    return msg


__all__ = [
    "AUTO_LANGUAGE",
    "DOMAIN",
    "ENGLISH",
    "LANGUAGE_NAMES",
    "Language",
    "N_",
    "_",
    "available_languages",
    "current_language",
    "detect_system_language",
    "init",
    "init_english",
    "is_rtl",
    "locale_dir",
    "ngettext",
    "pgettext",
    "resolve_language",
]
