"""Application configuration and MTP credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any

APP_DIR = "package-purger"
CONFIG_FILENAME = "config.json"
DEFAULT_MTP_PORT = 8080
DEFAULT_MTP_USER = "admin"
PBKDF2_ITERATIONS = 200_000

DEFAULT_GUI_SETTINGS = {
    "window_width": 1180,
    "window_height": 760,
    "window_maximized": False,
    "remember_window": True,
    "trash_mode": True,
    "snapshot_before_delete": False,
    "ask_before_delete": True,
    "warn_critical_packages": True,
    "include_system_roots": True,
    "deep_search": False,
    "show_unknown": False,
    "scan_dead_desktop": False,
    "preselect_packages": False,
    "auto_refresh_after_delete": True,
    "max_results": 200,
    "max_depth": 3,
    "snapshot_failure_policy": "abort",
    "extra_protected_paths": [],
    "relax_systemd_units": False,
    "journal_retention": 200,
    "snapshot_manager": "auto",
    "restore_overwrite": "ask",
    "restore_system_paths": False,
    "trash_auto_empty_days": 0,
    "theme_mode": "auto",
    "theme": "system",
    "light_theme": "system",
    "dark_theme": "system",
    "custom_accent": False,
    "custom_accent_color": "#3584e4",
    "compact": False,
    "reduce_motion": "system",
    "text_scale": "system",
    "language": "auto",
    "remember_last_tab": True,
    "remember_last_settings_tab": True,
    "last_tab": "purge",
    "last_settings_tab": "appearance",
    "theme_folder": "",
    "toast_on_error": True,
    "show_output_on_error": True,
    "notify_on_finish": True,
    "toast_duration": "short",
    "log_level": "info",
    "mtp_start_on_launch": False,
    "mtp_allow_destructive": False,
    "mtp_log_size": 50,
    "check_updates": True,
    "update_dismissed_version": "",
}

# Canonical storage is flat for backwards compatibility; readable aliases are
# also written under these nested groups. Loading accepts either form.
GUI_SETTING_GROUPS = {
    "appearance": {
        "mode": "theme_mode",
        "theme_mode": "theme_mode",
        "theme": "theme",
        "light_theme": "light_theme",
        "dark_theme": "dark_theme",
        "custom_accent": "custom_accent",
        "custom_accent_color": "custom_accent_color",
        "compact": "compact",
        "reduce_motion": "reduce_motion",
        "text_scale": "text_scale",
        "language": "language",
        "remember_window": "remember_window",
        "remember_last_tab": "remember_last_tab",
        "remember_last_settings_tab": "remember_last_settings_tab",
        "last_tab": "last_tab",
        "last_settings_tab": "last_settings_tab",
        "theme_folder": "theme_folder",
    },
    "behavior": {
        "trash": "trash_mode",
        "trash_mode": "trash_mode",
        "snapshot": "snapshot_before_delete",
        "snapshot_before_delete": "snapshot_before_delete",
        "ask_before_delete": "ask_before_delete",
        "warn_critical_packages": "warn_critical_packages",
        "include_system": "include_system_roots",
        "include_system_roots": "include_system_roots",
        "deep": "deep_search",
        "deep_search": "deep_search",
        "show_unknown": "show_unknown",
        "scan_dead_desktop": "scan_dead_desktop",
        "preselect_results": "preselect_packages",
        "preselect_packages": "preselect_packages",
        "auto_refresh": "auto_refresh_after_delete",
        "auto_refresh_after_delete": "auto_refresh_after_delete",
    },
    "scanning": {
        "max_results": "max_results",
        "max_depth": "max_depth",
    },
    "safety": {
        "snapshot_failure": "snapshot_failure_policy",
        "snapshot_failure_policy": "snapshot_failure_policy",
        "journal_retention": "journal_retention",
        "warn_critical_packages": "warn_critical_packages",
        "relax_systemd_units": "relax_systemd_units",
        "protected_paths": "extra_protected_paths",
        "extra_protected_paths": "extra_protected_paths",
    },
    "backup": {
        "manager": "snapshot_manager",
        "snapshot_manager": "snapshot_manager",
        "restore_overwrite": "restore_overwrite",
        "restore_system_paths": "restore_system_paths",
        "trash_auto_empty_days": "trash_auto_empty_days",
    },
    "mtp": {
        "start_on_launch": "mtp_start_on_launch",
        "mtp_start_on_launch": "mtp_start_on_launch",
        "allow_destructive": "mtp_allow_destructive",
        "mtp_allow_destructive": "mtp_allow_destructive",
        "log_size": "mtp_log_size",
        "mtp_log_size": "mtp_log_size",
    },
    "notifications": {
        "on_finish": "notify_on_finish",
        "notify_on_finish": "notify_on_finish",
        "toast_duration": "toast_duration",
        "output_on_error": "show_output_on_error",
        "show_output_on_error": "show_output_on_error",
        "toast_on_error": "toast_on_error",
    },
    "diagnostics": {
        "log_level": "log_level",
    },
    "updates": {
        "check_updates": "check_updates",
        "update_dismissed_version": "update_dismissed_version",
    },
}


def config_path() -> Path:
    """Return the config file path, honoring test overrides."""
    override = os.environ.get("PACKAGE_PURGER_CONFIG")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / APP_DIR / CONFIG_FILENAME


_config_cache: tuple[tuple, dict[str, Any]] | None = None


def _config_cache_key(path: Path):
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), None, None)


def load_config() -> dict[str, Any]:
    # Phase 3: mtime-keyed cache; invalidated on `save_config`.
    global _config_cache
    path = config_path()
    key = _config_cache_key(path)
    if _config_cache is not None and _config_cache[0] == key:
        return json.loads(json.dumps(_config_cache[1]))  # deep copy
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _config_cache = (key, {})
        return {}
    if not isinstance(data, dict):
        data = {}
    _config_cache = (key, dict(data))
    return json.loads(json.dumps(data))


def save_config(data: dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Harden config dir perms where possible.
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    # Create tmp exclusively with 0600 BEFORE writing any bytes (no umask window).
    try:
        os.remove(tmp)
    except FileNotFoundError:
        pass
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, path)
    globals()["_config_cache"] = None
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _mtp_section(data: dict[str, Any] | None = None) -> dict[str, Any]:
    source = data if data is not None else load_config()
    section = source.get("mtp")
    gui = source.get("gui")
    nested = gui.get("mtp") if isinstance(gui, dict) else None
    merged = dict(nested) if isinstance(nested, dict) else {}
    if isinstance(section, dict):
        merged.update(section)  # explicit top-level mtp wins on conflicts
    return merged


def mtp_settings(data: dict[str, Any] | None = None) -> dict[str, Any]:
    section = _mtp_section(data)
    try:
        port = int(section.get("port", DEFAULT_MTP_PORT))
    except (TypeError, ValueError):
        port = DEFAULT_MTP_PORT
    if not 1024 <= port <= 65535:
        port = DEFAULT_MTP_PORT
    username = str(section.get("username") or DEFAULT_MTP_USER)
    return {
        "port": port,
        "username": username,
        "password_hash": str(section.get("password_hash") or ""),
    }


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    except (ValueError, TypeError, OverflowError):
        return False
    return hmac.compare_digest(digest, expected)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _normalize_gui_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Flatten supported nested aliases without discarding unknown keys."""
    source = settings or {}
    out = dict(source)
    for group, aliases in GUI_SETTING_GROUPS.items():
        nested = source.get(group)
        if not isinstance(nested, dict):
            continue
        for alias, canonical in aliases.items():
            if alias in nested:
                out[canonical] = nested[alias]
    log_level = out.get("log_level")
    if isinstance(log_level, str):
        out["log_level"] = log_level.strip().lower()
    return out


def _with_nested_groups(settings: dict[str, Any]) -> dict[str, Any]:
    """Write canonical flat keys plus nested aliases for readability."""
    out = dict(settings)
    for group, aliases in GUI_SETTING_GROUPS.items():
        canonical_keys = set(aliases.values())
        nested = {key: out[key] for key in canonical_keys if key in out and key not in GUI_SETTING_GROUPS}
        existing = out.get(group)
        if isinstance(existing, dict):
            # Retain unknown nested keys; canonical values win.
            nested = _deep_merge(existing, nested)
        out[group] = nested
    return out


def _clamp_gui_settings(settings: dict[str, Any]) -> dict[str, Any]:
    out = _normalize_gui_settings(settings)
    try:
        out["window_width"] = max(640, min(4096, int(out.get("window_width", 1180))))
    except (TypeError, ValueError):
        out["window_width"] = 1180
    try:
        out["window_height"] = max(480, min(4096, int(out.get("window_height", 760))))
    except (TypeError, ValueError):
        out["window_height"] = 760
    out["window_maximized"] = bool(out.get("window_maximized", False))
    for key in (
        "trash_mode",
        "snapshot_before_delete",
        "ask_before_delete",
        "warn_critical_packages",
        "include_system_roots",
        "deep_search",
        "show_unknown",
        "preselect_packages",
        "auto_refresh_after_delete",
        "toast_on_error",
        "show_output_on_error",
        "mtp_start_on_launch",
        "mtp_allow_destructive",
        "remember_window",
        "remember_last_tab",
        "remember_last_settings_tab",
        "notify_on_finish",
        "compact",
        "restore_system_paths",
        "custom_accent",
        "relax_systemd_units",
        "check_updates",
    ):
        out[key] = bool(out.get(key, DEFAULT_GUI_SETTINGS[key]))
    raw_dismissed = out.get("update_dismissed_version", "")
    if isinstance(raw_dismissed, str):
        out["update_dismissed_version"] = raw_dismissed.strip().lstrip("vV")
    else:
        out["update_dismissed_version"] = ""
    for key, lo, hi in (
        ("max_results", 20, 2000),
        ("max_depth", 1, 10),
        ("journal_retention", 50, 1000),
        ("mtp_log_size", 10, 500),
        ("trash_auto_empty_days", 0, 36500),
    ):
        try:
            value = int(out.get(key, DEFAULT_GUI_SETTINGS[key]))
        except (TypeError, ValueError):
            default_value = DEFAULT_GUI_SETTINGS[key]
            value = int(default_value) if isinstance(default_value, (int, float, str)) else lo
        out[key] = max(lo, min(hi, value))
    # text_scale: "system" (follow system, default) or integer percent 100-150.
    raw_scale = out.get("text_scale", DEFAULT_GUI_SETTINGS["text_scale"])
    if isinstance(raw_scale, str) and raw_scale.strip().lower() == "system":
        out["text_scale"] = "system"
    else:
        try:
            scale_value = int(raw_scale)
        except (TypeError, ValueError):
            out["text_scale"] = "system"
        else:
            out["text_scale"] = max(100, min(150, scale_value))
    if out.get("snapshot_failure_policy") not in ("abort", "continue"):
        out["snapshot_failure_policy"] = "abort"
    if out.get("theme_mode") not in ("auto", "light", "dark"):
        out["theme_mode"] = "auto"
    if out.get("light_theme") not in ("system",) and not isinstance(out.get("light_theme"), str):
        out["light_theme"] = "system"
    if out.get("dark_theme") not in ("system",) and not isinstance(out.get("dark_theme"), str):
        out["dark_theme"] = "system"
    custom_accent_color = out.get("custom_accent_color")
    if not isinstance(custom_accent_color, str) or not custom_accent_color.strip():
        out["custom_accent_color"] = "#3584e4"
    if out.get("theme") not in ("system",) and not isinstance(out.get("theme"), str):
        out["theme"] = "system"
    if out.get("log_level") not in ("debug", "info", "warning", "error"):
        out["log_level"] = "info"
    raw_language = out.get("language", "auto")
    if not isinstance(raw_language, str) or not raw_language.strip():
        out["language"] = "auto"
    else:
        from . import i18n

        cleaned_language = raw_language.strip()
        if cleaned_language.lower() in ("auto", "system"):
            out["language"] = "auto"
        else:
            codes = {lang.code for lang in i18n.available_languages()} | set(i18n.LANGUAGE_NAMES)
            if cleaned_language in codes:
                out["language"] = cleaned_language
            else:
                normalized = i18n.normalize_locale(cleaned_language)
                out["language"] = normalized if normalized in codes else "auto"
    if out.get("reduce_motion") not in ("system", "on", "off"):
        out["reduce_motion"] = "system"
    if out.get("toast_duration") not in ("short", "long"):
        out["toast_duration"] = "short"
    if out.get("snapshot_manager") not in ("auto", "timeshift", "snapper"):
        out["snapshot_manager"] = "auto"
    # User-added protected paths: list of non-empty strings, deduplicated.
    raw_protected = out.get("extra_protected_paths", [])
    if isinstance(raw_protected, str):
        raw_protected = [raw_protected]
    if not isinstance(raw_protected, list):
        raw_protected = []
    cleaned_protected: list[str] = []
    seen_protected: set[str] = set()
    for item in raw_protected:
        text = str(item).strip() if item is not None else ""
        if not text or text in seen_protected:
            continue
        seen_protected.add(text)
        cleaned_protected.append(text)
    out["extra_protected_paths"] = cleaned_protected
    # Accept legacy boolean restore_overwrite while exposing the documented enum.
    restore_overwrite = out.get("restore_overwrite", "ask")
    if restore_overwrite is True:
        restore_overwrite = "always"
    elif restore_overwrite is False:
        restore_overwrite = "ask"
    if restore_overwrite not in ("ask", "never", "always"):
        restore_overwrite = "ask"
    out["restore_overwrite"] = restore_overwrite
    # Draft uses Off / 7 / 30 / 90 for auto-empty trash. Keep arbitrary clamped
    # days for forward compatibility; zero means never delete automatically.
    return out


def gui_settings(data: dict[str, Any] | None = None) -> dict[str, Any]:
    section = (data if data is not None else load_config()).get("gui")
    if not isinstance(section, dict):
        section = {}
    merged = _deep_merge(DEFAULT_GUI_SETTINGS, _normalize_gui_settings(section))
    return _clamp_gui_settings(merged)


def save_gui_settings(settings: dict[str, Any]) -> dict[str, Any]:
    data = load_config()
    current = gui_settings(data)
    current = {key: value for key, value in current.items() if key not in GUI_SETTING_GROUPS}
    incoming = _normalize_gui_settings(settings or {})
    merged = _deep_merge(current, incoming)
    clamped = _clamp_gui_settings(merged)
    data["gui"] = _with_nested_groups(clamped)
    save_config(data)
    return clamped


def verify_credentials(username: str, password: str, data: dict[str, Any] | None = None) -> bool:
    settings = mtp_settings(data)
    if not settings["password_hash"]:
        return False
    user_ok = hmac.compare_digest(username.encode("utf-8"), settings["username"].encode("utf-8"))
    return user_ok and verify_password(password, settings["password_hash"])


def save_mtp_settings(
    port: int,
    username: str,
    password: str | None = None,
) -> dict[str, Any]:
    """Persist MTP settings. A blank password keeps the existing hash."""
    data = load_config()
    section = _mtp_section(data)
    section["port"] = int(port)
    section["username"] = username
    if password:
        section["password_hash"] = hash_password(password)
    data["mtp"] = section
    save_config(data)
    return mtp_settings(data)
