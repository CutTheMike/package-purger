"""Shared GUI constants and process-wide caches."""

from __future__ import annotations

import re
from pathlib import Path

from .. import icons as app_icons
from .. import text as ui_text

THEME_SYSTEM = "system"
THEME_SYSTEM_LABEL = ui_text.AUTO_SYSTEM_LABEL
TEXT_SCALE_SYSTEM_LABEL = ui_text.AUTO_SYSTEM_LABEL
TEXT_SCALE_VALUES = (100, 110, 125, 150)

_UNSET = object()

_REMOTE_URL_RE = re.compile(r"url\(\s*['\"]?(https?:|//|data:|file:|ftp:)", re.IGNORECASE)

_THEME_EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f1e6-\U0001f1ff\ufe0f\u200d\u2190-\u21ff\u2b00-\u2bff]+"
)

_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(B|KiB|MiB|GiB|TiB)(\+)?$", re.IGNORECASE)
_SIZE_TO_MIB = {
    "b": 1.0 / (1024.0 * 1024.0),
    "kib": 1.0 / 1024.0,
    "mib": 1.0,
    "gib": 1024.0,
    "tib": 1024.0 * 1024.0,
}

# Map CSS custom properties -> GTK/libadwaita named colors (@define-color).
NAMED_COLOR_MAP = [
    ("--window-bg-color", "window_bg_color"),
    ("--window-fg-color", "window_fg_color"),
    ("--view-bg-color", "view_bg_color"),
    ("--view-fg-color", "view_fg_color"),
    ("--headerbar-bg-color", "headerbar_bg_color"),
    ("--headerbar-fg-color", "headerbar_fg_color"),
    ("--headerbar-backdrop-color", "headerbar_backdrop_color"),
    ("--headerbar-border-color", "headerbar_border_color"),
    ("--popover-bg-color", "popover_bg_color"),
    ("--popover-fg-color", "popover_fg_color"),
    ("--dialog-bg-color", "dialog_bg_color"),
    ("--dialog-fg-color", "dialog_fg_color"),
    ("--card-bg-color", "card_bg_color"),
    ("--card-fg-color", "card_fg_color"),
    ("--sidebar-bg-color", "sidebar_bg_color"),
    ("--sidebar-fg-color", "sidebar_fg_color"),
    ("--sidebar-backdrop-color", "sidebar_backdrop_color"),
    ("--sidebar-border-color", "sidebar_border_color"),
    ("--secondary-sidebar-bg-color", "secondary_sidebar_bg_color"),
    ("--secondary-sidebar-fg-color", "secondary_sidebar_fg_color"),
    ("--secondary-sidebar-backdrop-color", "secondary_sidebar_backdrop_color"),
    ("--secondary-sidebar-border-color", "secondary_sidebar_border_color"),
    ("--accent-bg-color", "accent_bg_color"),
    ("--accent-color", "accent_color"),
    ("--accent-fg-color", "accent_fg_color"),
    ("--destructive-bg-color", "destructive_bg_color"),
    ("--destructive-color", "destructive_color"),
    ("--destructive-fg-color", "destructive_fg_color"),
    ("--success-bg-color", "success_bg_color"),
    ("--success-color", "success_color"),
    ("--success-fg-color", "success_fg_color"),
    ("--warning-bg-color", "warning_bg_color"),
    ("--warning-color", "warning_color"),
    ("--warning-fg-color", "warning_fg_color"),
    ("--error-bg-color", "error_bg_color"),
    ("--error-color", "error_color"),
    ("--error-fg-color", "error_fg_color"),
    ("--active-toggle-bg-color", "active_toggle_bg_color"),
    ("--active-toggle-fg-color", "active_toggle_fg_color"),
]

# libadwaita accent named colors handled separately (with accent fallback).
_ACCENT_NAMES = {"accent_bg_color", "accent_color", "accent_fg_color"}

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ICON_DIR = Path(__file__).resolve().parents[1] / "data" / "icons"

# per-package icon resolution cache (key -> resolved name/path or None)
_ICON_RESOLVE_CACHE: dict = {}

PKG_ICON_SIZE = 24
PKG_ICON_SIZE_PURGE = 24

WM_CLASS = app_icons.WM_CLASS
APP_ID = app_icons.APP_ID
ICON_NAME = app_icons.ICON_NAME

PACKAGE_GITHUB_URL = "https://github.com/CutTheMike/package-purger"
KOFI_URL = "https://ko-fi.com/cut984029"

_ABOUT_HEADER_CSS = """
.no-box .boxed-list,
.no-box .boxed-list > row,
.no-box list,
.no-box list > row {
  background: transparent;
  border: none;
  box-shadow: none;
}
.no-box .boxed-list > row,
.no-box list > row {
  padding: 0;
  margin: 0;
}
"""

# human size -> bytes (pacman "1.23 MiB"; paths.format_size "X.X KiB[+]"; ...)
_SIZE_UNITS = {
    "B": 1,
    "KIB": 1024,
    "MIB": 1024**2,
    "GIB": 1024**3,
    "TIB": 1024**4,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "K": 1024,
    "M": 1024**2,
    "G": 1024**3,
    "T": 1024**4,
}
