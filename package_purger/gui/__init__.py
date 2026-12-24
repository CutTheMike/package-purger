"""GTK GUI package with a backward-compatible ``package_purger.gui`` facade."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
from pathlib import Path

from ..runtime_guard import ensure_runtime as _ensure_runtime

_ensure_runtime()

from .. import __version__  # noqa: E402
from .. import appimage, candidates, flatpak, i18n, journal, operations, os_detect, pacman, paths, scanner, snapshots, trash, update_check  # noqa: E402
from .. import config as app_config  # noqa: E402
from .. import icons as app_icons  # noqa: E402
from .. import pkg_icons  # noqa: E402
from .. import text as ui_text  # noqa: E402
from ..i18n import _  # noqa: E402
from ..log_setup import get_log_dir, get_log_file, get_logger, install_excepthook, setup_logging  # noqa: E402
from ..privilege import child_env, privileged  # noqa: E402
from .app import PackagePurgerApp, _show_unsupported, main  # noqa: E402
from .constants import (  # noqa: E402
    APP_ID,
    ICON_DIR,
    ICON_NAME,
    KOFI_URL,
    NAMED_COLOR_MAP,
    PACKAGE_GITHUB_URL,
    PKG_ICON_SIZE,
    PKG_ICON_SIZE_PURGE,
    PROJECT_ROOT,
    TEXT_SCALE_SYSTEM_LABEL,
    TEXT_SCALE_VALUES,
    THEME_SYSTEM,
    THEME_SYSTEM_LABEL,
    WM_CLASS,
    _ABOUT_HEADER_CSS,
    _ACCENT_NAMES,
    _ICON_RESOLVE_CACHE,
    _REMOTE_URL_RE,
    _SIZE_RE,
    _SIZE_TO_MIB,
    _SIZE_UNITS,
    _THEME_EMOJI_RE,
    _UNSET,
)
from .gtk import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402
from .helpers import (  # noqa: E402
    _mib_label,
    _open_first_existing,
    _open_uri,
    _parse_size_bytes,
    _purge_tree_obj,
)
from .icons import (  # noqa: E402
    IconMixin,
    _asset_path,
    _is_supported_image_file,
    _texture_from_file_at_scale,
    install_icons,
    install_wm_class,
)
from .tabs.recovery import _RECOVERABLE_STATES, TERMINAL_RECOVERY_STATES  # noqa: E402
from .themes import (  # noqa: E402
    COMPACT_ACTION_CSS,
    ThemeMixin,
    _clean_theme_name,
    _coerce_text_scale,
    _concrete_color_value,
    _contrast_ratio,
    _extract_css_var,
    _is_concrete_value,
    _is_system_theme,
    _luminance,
    _named_color_defines,
    _parse_accent,
    _parse_color,
)
from .widgets import (  # noqa: E402
    AppImageRowItem,
    InstalledRowItem,
    LeftoverRowItem,
    PurgeGroup,
    PurgeRowItem,
    RecoveryEntryItem,
    RecoveryPathItem,
)
from .widgets.buttons import settings_action_button  # noqa: E402
from .widgets.menus import MenusMixin  # noqa: E402
from .widgets.output import OutputMixin  # noqa: E402
from .window import PackagePurgerWindow  # noqa: E402

__all__ = [
    "APP_ID",
    "Adw",
    "AppImageRowItem",
    "COMPACT_ACTION_CSS",
    "Gdk",
    "Gio",
    "GLib",
    "GObject",
    "Gtk",
    "ICON_DIR",
    "ICON_NAME",
    "IconMixin",
    "InstalledRowItem",
    "KOFI_URL",
    "LeftoverRowItem",
    "MenusMixin",
    "NAMED_COLOR_MAP",
    "OutputMixin",
    "PACKAGE_GITHUB_URL",
    "PKG_ICON_SIZE",
    "PKG_ICON_SIZE_PURGE",
    "PROJECT_ROOT",
    "PackagePurgerApp",
    "PackagePurgerWindow",
    "Pango",
    "Path",
    "PurgeGroup",
    "PurgeRowItem",
    "RecoveryEntryItem",
    "RecoveryPathItem",
    "TEXT_SCALE_SYSTEM_LABEL",
    "TEXT_SCALE_VALUES",
    "TERMINAL_RECOVERY_STATES",
    "THEME_SYSTEM",
    "THEME_SYSTEM_LABEL",
    "ThemeMixin",
    "WM_CLASS",
    "__version__",
    "_ABOUT_HEADER_CSS",
    "_ACCENT_NAMES",
    "_ICON_RESOLVE_CACHE",
    "_RECOVERABLE_STATES",
    "_REMOTE_URL_RE",
    "_SIZE_RE",
    "_SIZE_TO_MIB",
    "_SIZE_UNITS",
    "_THEME_EMOJI_RE",
    "_UNSET",
    "_",
    "_asset_path",
    "_clean_theme_name",
    "_coerce_text_scale",
    "_concrete_color_value",
    "_contrast_ratio",
    "_extract_css_var",
    "_is_concrete_value",
    "_is_supported_image_file",
    "_is_system_theme",
    "_luminance",
    "_mib_label",
    "_named_color_defines",
    "_open_first_existing",
    "_open_uri",
    "_parse_accent",
    "_parse_color",
    "_parse_size_bytes",
    "_purge_tree_obj",
    "_show_unsupported",
    "_texture_from_file_at_scale",
    "app_config",
    "app_icons",
    "appimage",
    "candidates",
    "child_env",
    "flatpak",
    "get_log_dir",
    "get_log_file",
    "get_logger",
    "i18n",
    "install_excepthook",
    "install_icons",
    "install_wm_class",
    "journal",
    "main",
    "operations",
    "os",
    "os_detect",
    "pacman",
    "paths",
    "pkg_icons",
    "platform",
    "privileged",
    "re",
    "scanner",
    "settings_action_button",
    "setup_logging",
    "snapshots",
    "subprocess",
    "threading",
    "trash",
    "ui_text",
    "update_check",
]
