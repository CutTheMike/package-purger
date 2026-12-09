"""GTK4/libadwaita GUI for Package Purger."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, GLib, Gio, Gtk, Gdk, Pango

from . import __version__
from . import appimage, candidates, operations, os_detect, pacman, paths, scanner, snapshots, trash, journal
from . import text as ui_text
from . import flatpak
from . import config as app_config
from . import mtp
from .privilege import privileged, child_env
from .log_setup import setup_logging, get_logger, install_excepthook, get_log_dir, get_log_file


THEME_SYSTEM = "system"
THEME_SYSTEM_LABEL = "Auto (System)"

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


def _mib_label(size: str) -> str:
    """Return a compact MiB label for sizes emitted by `paths.format_size`."""
    text = str(size or "").strip()
    match = _SIZE_RE.match(text)
    if match is None:
        return text
    try:
        value = float(match.group(1))
    except ValueError:
        return text
    mib = value * _SIZE_TO_MIB.get(match.group(2).lower(), 1.0)
    return f"{mib:.1f} MiB{match.group(3) or ''}"


def _clean_theme_name(name: str) -> str:
    """Normalize a theme name for matching: strip emoji + trim."""
    if name is None:
        return ""
    return _THEME_EMOJI_RE.sub("", str(name)).strip(" -_").strip()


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


def _is_concrete_value(value) -> bool:
    """A concrete, non-referential CSS value (not var(), not @named, not keyword)."""
    if value is None:
        return False
    v = str(value).strip()
    if not v:
        return False
    low = v.lower()
    if low.startswith("var("):
        return False
    if v.startswith("@"):
        # named-color reference; avoids circular `--accent-bg-color:@accent_bg_color`
        return False
    if low in ("inherit", "initial", "unset", "revert", "revert-layer", "currentcolor"):
        return False
    return True


def _concrete_color_value(value):
    """Return a concrete color value, or None for var()/named/circular/empty."""
    if not _is_concrete_value(value):
        return None
    return str(value).strip()


# libadwaita accent named colors handled separately (with accent fallback).
_ACCENT_NAMES = {"accent_bg_color", "accent_color", "accent_fg_color"}


def _named_color_defines(css: str) -> str:
    """Emit @define-color for concrete (non-var()) values found in css.

    Accent: emit `accent_bg_color` + `accent_color` from concrete
    `--accent-bg-color`, else concrete `--accent-color`, else concrete
    `--blue-3`; `accent_fg_color` from concrete `--accent-fg-color`.
    Avoids circular `--accent-bg-color:@accent_bg_color`. Custom accent
    (PRIORITY_USER + 1) still override these; `Auto (System)` uses system accent.
    """
    if not isinstance(css, str):
        return ""
    out = []
    for var_name, named in NAMED_COLOR_MAP:
        if named in _ACCENT_NAMES:
            continue  # accent handled below with fallback
        value = _extract_css_var(css, var_name)
        if _is_concrete_value(value):
            out.append("@define-color " + named + " " + str(value).strip() + ";")

    accent_bg = _concrete_color_value(_extract_css_var(css, "--accent-bg-color"))
    accent_color = _concrete_color_value(_extract_css_var(css, "--accent-color"))
    blue3 = _concrete_color_value(_extract_css_var(css, "--blue-3"))
    accent = accent_bg or accent_color or blue3
    if accent:
        out.append("@define-color accent_bg_color " + accent + ";")
        out.append("@define-color accent_color " + accent + ";")
    accent_fg = _concrete_color_value(_extract_css_var(css, "--accent-fg-color"))
    if accent_fg:
        out.append("@define-color accent_fg_color " + accent_fg + ";")
    return "\n".join(out)


TEXT_SCALE_SYSTEM_LABEL = "System (default)"
TEXT_SCALE_VALUES = (100, 110, 125, 150)


def _coerce_text_scale(value):
    """Return integer percent scale, or None for system/invalid values."""
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in ("", "system", TEXT_SCALE_SYSTEM_LABEL.lower()):
        return None
    try:
        scale = int(value)
    except (TypeError, ValueError):
        return None
    if scale not in TEXT_SCALE_VALUES:
        return None
    return scale


def _is_system_theme(name) -> bool:
    return _clean_theme_name(name).lower() in ("", THEME_SYSTEM, THEME_SYSTEM_LABEL.lower())


def _extract_css_var(css: str, name: str):
    m = re.search(re.escape(name) + r"\s*:\s*([^;}]+)", css)
    return m.group(1).strip() if m else None


def _parse_color(value: str):
    v = value.strip().lower()
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3:
            try:
                return tuple(int(c * 2, 16) for c in h)
            except ValueError:
                return None
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                return None
        return None
    named = {
        "black": (0, 0, 0),
        "white": (255, 255, 255),
        "red": (255, 0, 0),
        "green": (0, 128, 0),
        "blue": (0, 0, 255),
        "yellow": (255, 255, 0),
        "gray": (128, 128, 128),
        "grey": (128, 128, 128),
        "orange": (255, 165, 0),
        "purple": (128, 0, 128),
        "pink": (255, 192, 203),
    }
    return named.get(v)


def _parse_accent(value):
    """Parse a user color to (r,g,b) 0-255, or None. Uses Gdk.RGBA; safe."""
    if value is None:
        return None
    rgba = Gdk.RGBA()
    try:
        if not rgba.parse(str(value).strip()):
            return None
    except Exception:
        return None
    return (
        max(0, min(255, round(rgba.red * 255))),
        max(0, min(255, round(rgba.green * 255))),
        max(0, min(255, round(rgba.blue * 255))),
    )


def _luminance(rgb):
    def chan(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (chan(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(fg, bg):
    l1 = _luminance(fg)
    l2 = _luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = Path(__file__).resolve().parent / "data" / "icons"

# per-package icon resolution cache (key -> resolved name/path or None)
_ICON_RESOLVE_CACHE: dict = {}


def _is_supported_image_file(path: str) -> bool:
    try:
        return os.path.isfile(path) and path.lower().endswith(
            (".png", ".svg", ".svgz", ".xpm", ".jpg", ".jpeg", ".webp")
        )
    except OSError:
        return False


def _texture_from_file_at_scale(path: str, px: int):
    """Gdk.Texture scaled to px (aspect preserved). None on failure."""
    try:
        from gi.repository import Gdk, GdkPixbuf

        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, px, px, True)
        return Gdk.Texture.new_from_pixbuf(pb)
    except Exception:
        return None


import gettext

from . import icons as app_icons
from . import pkg_icons

PKG_ICON_SIZE = 24

WM_CLASS = app_icons.WM_CLASS
APP_ID = app_icons.APP_ID
ICON_NAME = app_icons.ICON_NAME

PACKAGE_GITHUB_URL = "https://github.com/CutTheMike/package-purger"

gettext.bindtextdomain("package-purger", str(Path(__file__).resolve().parent / "locale"))
gettext.textdomain("package-purger")
_ = gettext.gettext


def install_icons() -> None:
    """Put the bundled hicolor icons ahead of system themes.

    Idempotent; safe to call before/after display; never raises. Uses packaged
    package_purger/data/icons so app logo resolves regardless of install prefix."""
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return
        theme = Gtk.IconTheme.get_for_display(display)
        extra = app_icons.icon_theme_dirs()
        existing = [p for p in (theme.get_search_path() or []) if p not in extra]
        # always keep bundled dir first, plus XDG/system dirs already present
        theme.set_search_path([*extra, *existing])
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "install_icons", _exc)
def install_wm_class() -> None:
    """Set WM_CLASS on X11 so desktops match the window to its .desktop entry."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    if "x11" not in type(display).__name__.lower():
        return
    try:
        import ctypes

        cap = display.__gpointer__
        get_ptr = ctypes.pythonapi.PyCapsule_GetPointer
        get_ptr.restype = ctypes.c_void_p
        get_ptr.argtypes = [ctypes.py_object, ctypes.c_char_p]
        ptr = get_ptr(ctypes.py_object(cap), None)
        if not ptr:
            return
        lib = ctypes.CDLL("libgtk-4.so.1")
        func = lib.gdk_x11_display_set_program_class
        func.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        func.restype = None
        func(ptr, WM_CLASS.encode())
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "install_wm_class", _exc)
class PackagePurgerApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=app_icons.APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        try:
            GLib.set_prgname(app_icons.WM_INSTANCE)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        app_icons.set_process_name(app_icons.WM_INSTANCE)
        # Automatic icon setup; best-effort, never blocks startup.
        try:
            app_icons.ensure_user_install()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        install_icons()
        install_wm_class()
        Gtk.Window.set_default_icon_name(app_icons.ICON_NAME)
        self.connect("startup", self._on_startup)
        self.connect("activate", self.on_activate)

    def _on_startup(self, app):
        # display exists by startup; (re)apply bundled icons + icon name.
        install_icons()
        install_wm_class()
        Gtk.Window.set_default_icon_name(app_icons.ICON_NAME)

    def on_activate(self, app):
        install_icons()
        win = PackagePurgerWindow(application=app)
        try:
            win.set_icon_name(app_icons.ICON_NAME)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "on_activate", _exc)
        win.present()


def _purge_tree_obj(row):
    """Unwrap Gtk.TreeListRow -> model object (PurgeGroup / PurgeRowItem)."""
    if row is None:
        return None
    if isinstance(row, Gtk.TreeListRow):
        return row.get_item()
    return row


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


def _parse_size_bytes(label) -> float:
    s = str(label or "").strip().rstrip("+").strip()
    if not s:
        return 0.0
    m = re.match(r"^([\d,]*\.?\d+)\s*([A-Za-z]+)?$", s)
    if not m:
        return 0.0
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0
    unit = (m.group(2) or "B").upper()
    return num * _SIZE_UNITS.get(unit, 1)


# ---------- GObject items ----------

from gi.repository import GObject


class PurgeRowItem(GObject.Object):
    __gtype_name__ = "PurgeRowItem"
    # kind ∈ {package, leftover, dependency}; kind=dependency is provenance-only
    # data recorded in Stage 0 (not emitted into purge_store until Stage 1).
    selected = GObject.Property(type=bool, default=True)
    kind = GObject.Property(type=str, default="")
    label = GObject.Property(type=str, default="")
    value = GObject.Property(type=str, default="")
    size = GObject.Property(type=str, default="")  # kind=package: pacman -Qi Installed Size
    owner = GObject.Property(type=str, default="")
    tooltip = GObject.Property(type=str, default="")
    system_crucial = GObject.Property(type=bool, default=False)  # kind=package
    source_pkg = GObject.Property(type=str, default="")  # kind=leftover/kind=dependency: parent package
    # kind=package subtype: "" = system package; "appimage"; "orphan"
    package_type = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    # source file (e.g. AppImage path) for icon discovery; "" if none
    source_path = GObject.Property(type=str, default="")


class PurgeGroup(GObject.Object):
    """Grouped model (Stage 1) + Stage 2 tree node: a package +
    kind=package / kind=dependency / kind=leftover children.
    ``package==""`` is the ungrouped leftovers group.
    """

    __gtype_name__ = "PurgeGroup"
    package = GObject.Property(type=str, default="")
    package_item = GObject.Property(type=object, default=None)  # kind=package child
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")

    def __init__(self, package="", package_item=None, dependencies=None, leftovers=None, icon=""):
        super().__init__()
        self.package = package
        self.package_item = package_item
        self.dependencies = list(dependencies or [])  # kind=dependency children
        self.leftovers = list(leftovers or [])  # kind=leftover children
        self.icon = icon or ""

    @property
    def kind_package(self) -> PurgeRowItem | None:
        return self.package_item

    @property
    def children(self) -> list[PurgeRowItem]:
        kids: list[PurgeRowItem] = []
        if self.package_item is not None:
            kids.append(self.package_item)
        kids.extend(self.dependencies)
        kids.extend(self.leftovers)
        return kids


class InstalledRowItem(GObject.Object):
    __gtype_name__ = "InstalledRowItem"
    selected = GObject.Property(type=bool, default=False)
    name = GObject.Property(type=str, default="")
    version = GObject.Property(type=str, default="")
    install_date = GObject.Property(type=str, default="")
    reason = GObject.Property(type=str, default="")
    system = GObject.Property(type=str, default="")
    group = GObject.Property(type=str, default="")
    is_orphan = GObject.Property(type=bool, default=False)
    package_type = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    source_path = GObject.Property(type=str, default="")


class AppImageRowItem(GObject.Object):
    __gtype_name__ = "AppImageRowItem"
    selected = GObject.Property(type=bool, default=False)
    name = GObject.Property(type=str, default="")
    version = GObject.Property(type=str, default="")
    install_date = GObject.Property(type=str, default="")
    path = GObject.Property(type=str, default="")
    # optional explicit icon (theme name or absolute file path); "" -> auto-resolve
    icon = GObject.Property(type=str, default="")
    source_path = GObject.Property(type=str, default="")


class LeftoverRowItem(GObject.Object):
    __gtype_name__ = "LeftoverRowItem"
    selected = GObject.Property(type=bool, default=False)
    kind = GObject.Property(type=str, default="")
    source = GObject.Property(type=str, default="")
    path = GObject.Property(type=str, default="")
    size = GObject.Property(type=str, default="")
    owner = GObject.Property(type=str, default="")


class RecoveryEntryItem(GObject.Object):
    __gtype_name__ = "RecoveryEntryItem"
    timestamp = GObject.Property(type=str, default="")
    mode = GObject.Property(type=str, default="")
    packages = GObject.Property(type=str, default="")
    snapshot = GObject.Property(type=str, default="")
    path_count = GObject.Property(type=int, default=0)
    entry_data = GObject.Property(type=object, default=None)


class RecoveryPathItem(GObject.Object):
    __gtype_name__ = "RecoveryPathItem"
    path = GObject.Property(type=str, default="")
    kind = GObject.Property(type=str, default="")
    size = GObject.Property(type=int, default=0)
    selected = GObject.Property(type=bool, default=True)
    restorable = GObject.Property(type=str, default="")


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


def _apply_about_header_css() -> None:
    """Render no-box groups (About logo / support) without a boxed card."""
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_string(_ABOUT_HEADER_CSS)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_apply_about_header_css", _exc)
def _asset_path(name: str):
    """Find a bundled asset (packaged data first, then repo assets)."""
    return app_icons.asset_path(name)


def _open_uri(url, parent=None) -> bool:
    """Open a URI; return True if a launcher was invoked, False if none.

    Prefer `xdg-open` FIRST. Fallbacks GTK->GIO->UriLauncher. xdg-open
    Popen success cannot prove a handler exists; returns True when spawned.
    """
    # 1. xdg-open (no gio-launch-desktop needed).
    try:
        subprocess.Popen(["xdg-open", url])
        return True
    except (OSError, ValueError):
        pass
    # 2. GTK: open in default browser.
    try:
        Gtk.show_uri(parent, url, Gdk.CURRENT_TIME)
        return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    # 3. GIO: launch default handler for the URI scheme.
    try:
        if Gio.AppInfo.launch_default_for_uri(url, None):
            return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    # 4. GTK async URI launcher.
    try:
        launcher = Gtk.UriLauncher.new(url)
        launcher.launch(parent, None, None)
        return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_open_uri", _exc)
    return False


def _open_first_existing(candidates) -> bool:
    """xdg-open first existing; fall back to first; return True if spawned."""
    for c in candidates:
        try:
            if Path(str(c)).exists():
                subprocess.Popen(["xdg-open", str(c)])
                return True
        except (OSError, ValueError):
            continue
    try:
        subprocess.Popen(["xdg-open", str(candidates[0])])
        return True
    except (OSError, ValueError, IndexError):
        return False


class PackagePurgerWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("Package Purger")
        try:
            self.gui_settings = app_config.gui_settings()
        except Exception:
            self.gui_settings = dict(app_config.DEFAULT_GUI_SETTINGS)
        try:
            paths.set_extra_protected_paths(self.gui_settings.get("extra_protected_paths", []))
            paths.set_relax_systemd_units(bool(self.gui_settings.get("relax_systemd_units", False)))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        self.set_default_size(
            int(self.gui_settings.get("window_width", 1180)),
            int(self.gui_settings.get("window_height", 760)),
        )

        self.running = False
        self._rescan_pending = False
        # Stage 0 provenance: {name: {found, dependencies, size, system_crucial}}
        # plus {"leftover_source": {path: source_pkg}}; empty when flat.
        self.purge_provenance: dict = {}
        # Stage 1 grouped model built alongside flat purge_store (widget unchanged).
        self.purge_groups: list = []
        self._deep_ack = {"purge": False, "leftovers": False}
        self._stop_event = threading.Event()
        self._active_scan_btn = None
        self._output_has_content = False
        self.mtp = mtp.MTPController()
        self._mtp_toggling = False
        self.run_buttons: list[Gtk.Button] = []

        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)
        self.connect("close-request", self._on_close)

        self.banner = Adw.Banner()
        self.banner.set_title("Ready")
        self.banner.set_revealed(False)
        # Global activity log (operation output); appended via _append/_append_main.
        self._output_buffer = Gtk.TextBuffer()
        self._output_view = None

        toolbar = Adw.ToolbarView()
        toolbar.set_vexpand(True)

        self.stack = Adw.ViewStack()
        toolbar.set_content(self.stack)

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu = Gio.Menu()
        menu.append("About", "win.preferences")
        menu_button.set_menu_model(menu)
        header.pack_start(menu_button)
        self.settings_button = menu_button

        self._pulse_id = None

        action = Gio.SimpleAction(name="preferences")
        action.connect("activate", lambda *_: self._open_preferences())
        self.add_action(action)

        toolbar.add_top_bar(header)

        self._build_purge_page()
        self._build_installed_page()
        self._build_appimage_page()
        self._build_leftovers_page()
        self._build_recovery_page()
        self._build_settings_page()

        # layout: banner + toolbar + collapsible activity log
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_vexpand(True)
        outer.append(self.banner)
        outer.append(toolbar)
        outer.append(self._build_output_panel())
        self.toast_overlay.set_child(outer)

        self.stack.connect("notify::visible-child-name", self._on_tab_changed)
        try:
            self._apply_theme()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        try:
            Adw.StyleManager.get_default().connect(
                "notify::dark",
                lambda *_: (
                    self._apply_theme()
                    if getattr(self, "gui_settings", {}).get("theme_mode", "auto") == "auto"
                    else None
                ),
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
        self._wire_entry_shortcuts()
        self._wire_gui_settings()
        self._apply_gui_settings_to_ui()
        # P1-G2: apply trash retention once at launch, not on every settings apply.
        self._apply_trash_retention()
        self._wire_window_state()

        self.purge_store = Gio.ListStore.new(PurgeRowItem)
        self._setup_purge_list()
        self.installed_store = Gio.ListStore.new(InstalledRowItem)
        if getattr(self, "_installed_supported", True):
            self._setup_installed_list()
        else:
            if not hasattr(self, "installed_store"):
                self.installed_store = Gio.ListStore.new(InstalledRowItem)
            self.installed_filter_model = None
            self.installed_sort_model = None
        self.appimage_store = Gio.ListStore.new(AppImageRowItem)
        self._setup_appimage_list()
        self.leftovers_store = Gio.ListStore.new(LeftoverRowItem)
        self._setup_leftovers_list()
        # restore remembered tabs only after lists are built.
        try:
            self._apply_remembered_tab()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "__init__", _exc)
    # ---------- helpers ----------

    def _build_output_panel(self):
        """Collapsible global activity log for operation output."""
        expander = Gtk.Expander(label="Activity log")
        expander.set_margin_top(6)
        expander.set_margin_bottom(6)
        expander.set_margin_start(12)
        expander.set_margin_end(12)
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(False)
        scroll.set_min_content_height(120)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_buffer(self._output_buffer)
        view.set_margin_top(4)
        view.set_margin_bottom(4)
        view.set_margin_start(4)
        view.set_margin_end(4)
        scroll.set_child(view)
        self._output_view = view
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(scroll)
        self._global_cancel_btn = Gtk.Button(label="Cancel operation")
        self._global_cancel_btn.add_css_class("destructive-action")
        self._global_cancel_btn.set_halign(Gtk.Align.END)
        self._global_cancel_btn.set_visible(False)
        self._global_cancel_btn.connect("clicked", self._on_request_cancel)
        box.append(self._global_cancel_btn)
        expander.set_child(box)
        return expander

    def _add_path_menu(self, widget, path_getter):
        """Right-click -> 'Open in file manager' for any widget showing a path."""
        gesture = Gtk.GestureClick()
        gesture.set_button(3)  # right mouse button

        def on_pressed(gesture, n_press, x, y):
            try:
                path = path_getter()
            except Exception:
                path = None
            if not path:
                return
            self._show_path_menu(widget, str(path), x, y)

        gesture.connect("pressed", on_pressed)
        widget.add_controller(gesture)

    def _show_path_menu(self, widget, path, x, y):
        popover = Gtk.Popover()
        popover.set_has_arrow(True)
        popover.set_autohide(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        btn = Gtk.Button(label="Open in file manager")

        def do_open(*_a):
            popover.popdown()
            self._open_in_file_manager(path)

        btn.connect("clicked", do_open)
        box.append(btn)
        popover.set_child(box)
        popover.set_parent(widget)
        try:
            rect = Gdk.Rectangle()
            rect.x = int(x)
            rect.y = int(y)
            rect.width = 1
            rect.height = 1
            popover.set_pointing_to(rect)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "do_open", _exc)
        widget._path_popover = popover  # keep reference
        popover.popup()

    def _open_in_file_manager(self, path):
        """Open *path* in the user's default file manager.

        Directories open directly; files open in their containing folder.
        """
        try:
            p = Path(str(path)).expanduser()
            if not p.is_absolute():
                p = p.resolve(strict=False)
            target = p if p.is_dir() else p.parent
            if not target.exists():
                target = p.parent if p.parent.exists() else p
            # prefer GTK launcher when available
            try:
                launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(p)))
                launcher.open_containing_folder(self, None, None)
                return
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_open_in_file_manager", _exc)
            subprocess.Popen(
                ["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
            )
        except Exception as exc:
            try:
                self._append(f"Open in file manager failed: {exc}\n")
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_open_in_file_manager", _exc)
    def _set_button_icon(self, button, icon_name):
        """Prepend a symbolic icon to a button with a label."""
        label_text = button.get_label() or ""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=label_text))
        button.set_child(box)

    # Uniform per-package icon size (list rows, purge tree). Pixels; HiDPI-scaled by GTK.
    PKG_ICON_SIZE = 24
    # size inside dense tree rows
    PKG_ICON_SIZE_PURGE = 24

    def _icon_image_for(
        self, name="", package_type="", source_path=None, size=None, icon=None, include_owned=True
    ) -> Gtk.Image:
        """Gtk.Image for an app's own icon; empty image when nothing found (nothing shown).

        Uniform pixel size + no expand; never raises. Rendered blank (space reserved)
        when no icon candidate resolves against the icon theme / disk.
        """
        px = int(size or self.PKG_ICON_SIZE)
        img = Gtk.Image()
        try:
            img.set_pixel_size(px)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_icon_image_for", _exc)
        try:
            img.set_size_request(px, px)
            img.set_hexpand(False)
            img.set_vexpand(False)
            img.set_halign(Gtk.Align.CENTER)
            img.set_valign(Gtk.Align.CENTER)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_icon_image_for", _exc)
        try:
            resolved = icon or self._resolve_package_icon(name, package_type, source_path, include_owned=include_owned)
            if resolved:
                self._set_image_icon(img, resolved, px)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_icon_image_for", _exc)
        return img

    def _set_image_icon(self, img: Gtk.Image, resolved: str, px: int) -> None:
        """Set icon from theme name or absolute file path, scaled to px. Never raises."""
        if os.path.isabs(resolved):
            # raw file: scale via pixbuf/texture to guarantee exact size + aspect
            tex = _texture_from_file_at_scale(resolved, px)
            if tex is not None:
                try:
                    img.set_from_paintable(tex)
                    return
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "_set_image_icon", _exc)
            try:
                img.set_from_file(resolved)
                return
            except Exception:
                return
        img.set_from_icon_name(resolved)

    def _resolve_package_icon(self, name="", package_type="", source_path=None, include_owned=True):
        """First resolvable icon candidate (theme name or existing file), or None. Never raises."""
        key = (str(name or ""), str(package_type or ""), str(source_path or ""), bool(include_owned))
        cached = _ICON_RESOLVE_CACHE.get(key)
        if cached is not None or key in _ICON_RESOLVE_CACHE:
            return cached
        result = None
        try:
            candidates = pkg_icons.package_icon_candidates(key[0], key[1], key[2], key[3])
            theme = None
            try:
                display = self.get_display()
                if display is not None:
                    theme = Gtk.IconTheme.get_for_display(display)
            except Exception:
                theme = None
            for cand in candidates:
                if not cand:
                    continue
                if os.path.isabs(cand):
                    try:
                        if os.path.isfile(cand):
                            result = cand
                            break
                    except OSError:
                        continue
                else:
                    ok = False
                    if theme is not None:
                        try:
                            ok = bool(theme.has_icon(cand))
                        except Exception:
                            ok = False
                    if ok:
                        result = cand
                        break
            # last resort: raw icon file lookup by name
            if result is None:
                for cand in candidates:
                    if cand and not os.path.isabs(cand):
                        raw = pkg_icons._find_raw_icon_file(cand)
                        if raw:
                            result = raw
                            break
        except Exception:
            result = None
        _ICON_RESOLVE_CACHE[key] = result
        return result

    def _set_expander_arrow(self, expander, icon_name="disclose-arrow-down-symbolic"):
        """Replace Adw.ExpanderRow's default arrow with a simpler symbol."""

        def _find_arrow(widget):
            if isinstance(widget, Gtk.Image) and widget.has_css_class("expander-row-arrow"):
                return widget
            child = widget.get_first_child()
            while child is not None:
                found = _find_arrow(child)
                if found is not None:
                    return found
                child = child.get_next_sibling()
            return None

        arrow = _find_arrow(expander)
        if arrow is not None:
            try:
                arrow.set_from_icon_name(icon_name)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_find_arrow", _exc)
    def _add_switch(self, group, attr_name, title, subtitle=None, active=False):
        row = Adw.SwitchRow(title=title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_active(active)
        setattr(self, attr_name, row)
        add = getattr(group, "add_row", None) or group.add
        add(row)
        return row

    def _split(self, text: str) -> list[str]:
        if not isinstance(text, str):
            try:
                text = text.get_text()
            except Exception:
                text = str(text)
        parts = []
        for chunk in text.replace("\n", ",").split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            # An existing path stays one token even when it contains spaces.
            candidate = Path(chunk).expanduser()
            if candidate.exists():
                parts.append(str(candidate))
                continue
            parts.extend(chunk.split())
        return parts

    def _entry_text(self, entry):
        try:
            return entry.get_text()
        except Exception:
            return entry.get_property("text")

    def _append(self, text: str):
        # GTK-safe: marshal to main thread when called from a restore worker
        try:
            if threading.current_thread() is not threading.main_thread():
                GLib.idle_add(self._append_main, text)
                return
        except (AttributeError, RuntimeError):
            pass
        self._append_main(text)

    def _append_main(self, text: str):
        stripped = text.strip()
        lowered = stripped.lower()
        space_match = re.search(r"(Total freed space|Moved to trash):\s*([^\n]+)", stripped, re.IGNORECASE)
        if space_match is not None:
            action = "moved to trash" if space_match.group(1).lower() == "moved to trash" else "freed"
            self._purge_space_summary = f"{_mib_label(space_match.group(2).strip())} {action}"
        # append output to the activity log; non-destructive, never raises
        try:
            self._append_output(text)
        except (AttributeError, RuntimeError, ValueError):
            pass
        # `is_error` substring->spurious toasts; use word boundaries.
        is_error = re.search(r"\b(error|failed|refusing|could not)\b", lowered) is not None
        if is_error and stripped and "\n" not in stripped and len(stripped) <= 120:
            self._on_error(stripped)
            return

    def _append_output(self, text: str) -> None:
        """Append raw output to the global activity-log buffer + auto-scroll."""
        buf = getattr(self, "_output_buffer", None)
        if buf is None or not text:
            return
        try:
            end = buf.get_end_iter()
            buf.insert(end, text if text.endswith("\n") else text + "\n")
            self._output_has_content = True
        except (AttributeError, RuntimeError, ValueError):
            return
        try:
            view = getattr(self, "_output_view", None)
            if view is not None:
                # scroll to end on next idle to avoid layout thrash
                GLib.idle_add(self._scroll_output_end)
        except (AttributeError, RuntimeError):
            pass

    def _scroll_output_end(self):
        try:
            buf = self._output_buffer
            view = self._output_view
            adj = view.get_vadjustment() if hasattr(view, "get_vadjustment") else None
            end = buf.get_end_iter()
            view.scroll_to_iter(end, 0.0, False, 0.0, 1.0)
            if adj is not None:
                adj.set_value(adj.get_upper())
        except (AttributeError, RuntimeError, ValueError):
            pass
        return False

    def _toast(self, message, timeout=None):
        if timeout is None:
            try:
                duration = app_config.gui_settings().get("toast_duration", "short")
                timeout = 8 if duration == "long" else 3
            except Exception:
                timeout = 3
        toast = Adw.Toast.new(str(message))
        toast.set_timeout(timeout)
        if hasattr(self, "toast_overlay"):
            try:
                if threading.current_thread() is not threading.main_thread():
                    GLib.idle_add(self.toast_overlay.add_toast, toast)
                    return
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_toast", _exc)
            self.toast_overlay.add_toast(toast)
        return toast

    def _on_error(self, message):
        """Apply Notifications policy for user-visible errors."""
        settings = app_config.gui_settings()
        text = str(message)
        if settings.get("toast_on_error", True):
            self._toast(text)
        if settings.get("show_output_on_error", True):
            # The output panel was removed; the banner is the app-wide output.
            self._show_banner(text)
        return text

    def _notify_finished(self, message="Operation finished."):
        """Desktop notification only when enabled and window is not focused."""
        try:
            if not app_config.gui_settings().get("notify_on_finish", True):
                return False
            if self.is_active():
                return False
            notification = Gio.Notification.new("Package Purger")
            notification.set_body(str(message))
            app = self.get_application()
            if app is not None:
                app.send_notification("operation-finished", notification)
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_notify_finished", _exc)
        return False

    def _show_banner(self, message, banner_type="error"):
        # GTK-safe: marshal to main thread when called from a worker.
        try:
            if threading.current_thread() is not threading.main_thread():
                GLib.idle_add(self._show_banner_main, str(message), banner_type)
                return None
        except (AttributeError, RuntimeError):
            pass
        return self._show_banner_main(message, banner_type)

    def _show_banner_main(self, message, banner_type="error"):
        banner = getattr(self, "banner", None)
        if banner is not None:
            try:
                banner.set_title(str(message))
                banner.set_revealed(True)
                # apply a style class per banner type
                for cls in ("error", "warning", "info", "success"):
                    banner.remove_css_class(cls)
                banner.add_css_class(str(banner_type or "error"))
            except (AttributeError, RuntimeError):
                pass
        return banner

    def _hide_banner(self):
        if hasattr(self, "banner"):
            self.banner.set_revealed(False)

    def _confirm(self, message: str, callback):
        dialog = Adw.AlertDialog(heading="Confirm", body=message)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("confirm", "Continue")
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda d, r: callback(r == "confirm"))
        dialog.present(self)

    def _deep_warning(self, callback):
        dialog = Adw.AlertDialog(
            heading="Deep search warning",
            body="Deep search is for advanced users. It can match folders that belong "
            "to another app. Review every result before deleting.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("understand", "I understand")
        dialog.set_response_appearance("understand", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda d, r: callback(r == "understand"),
        )
        dialog.present(self)

    def _force_warning(self, callback):
        try:
            warn = app_config.gui_settings().get("warn_critical_packages", True)
        except Exception:
            warn = True
        if not warn:
            callback(True)
            return
        dialog = Adw.AlertDialog(
            heading="Force system warning",
            body="Force system allows deleting critical packages. The system may stop "
            "working. Only continue if you know what you are doing.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("understand", "I understand")
        dialog.set_response_appearance("understand", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda d, r: callback(r == "understand"),
        )
        dialog.present(self)

    def _wire_force_switch(self, row):
        def on_active(*_args):
            if getattr(self, "_loading_settings", False):
                return
            if not row.get_active():
                return

            def done(ok):
                if not ok:
                    row.set_active(False)

            self._force_warning(done)

        row.connect("notify::active", on_active)

    def _wire_deep_switch(self, row, key):
        def on_active(*_args):
            if getattr(self, "_loading_settings", False):
                return
            if not row.get_active():
                self._deep_ack[key] = False
                return
            if self._deep_ack[key]:
                return

            def done(ok):
                self._deep_ack[key] = ok
                if not ok:
                    row.set_active(False)

            self._deep_warning(done)

        row.connect("notify::active", on_active)

    def _snapshot_choice(self, callback):
        if not self._snapshot_capable():
            dialog = Adw.AlertDialog(
                heading="Purge files?",
                body="You are about to delete files. Verify the selection before continuing.\n"
                "No backup is created automatically before deletion.",
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("delete", "Delete")
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda d, r: callback(r))
            dialog.present(self)
            return

        dialog = Adw.AlertDialog(
            heading="Backup before deleting?",
            body="Create a system snapshot first? A snapshot can restore system files if something breaks.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete without snapshot")
        dialog.add_response("snapshot", "Create snapshot and delete")
        dialog.set_response_appearance("snapshot", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_enabled("snapshot", True)
        dialog.connect("response", lambda d, r: callback(r))
        dialog.present(self)

    def _snapshot_capable(self) -> bool:
        """True when this system can create snapshots; app may ask for privileges."""
        try:
            cap = snapshots.snapshot_support()
        except Exception:
            return False
        return self._snapshot_capability_available(cap)

    def _snapshot_capability_available(self, cap) -> bool:
        if cap.create_would_succeed:
            return True
        if not cap.manager_available:
            return False
        if cap.fs_snapshots == "no":
            return False
        if cap.configured is False:
            return False
        # `privileged` means currently non-interactive; this app can re-collect
        # credentials and `_run_root` can escalate. Do not grey out on that alone.
        return bool(cap.snapshot_fs or cap.manager == "timeshift")

    def _snapshot_requested(self) -> bool:
        """True only when snapshot creation is both requested and available."""
        row = getattr(self, "purge_snapshot", None)
        return bool(row is not None and row.get_active() and self._snapshot_capable())

    def _apply_snapshot_sensitivity(self) -> bool:
        """Grey out snapshot-creation controls when system snapshot support is unavailable."""
        capable = self._snapshot_capable()
        for attr in (
            "purge_snapshot",
            "settings_snapshot_row",
            "settings_snapshot_policy_row",
            "settings_snapshot_manager_row",
            "settings_snapshot_button_row",
            "settings_snapshot_button",
        ):
            widget = getattr(self, attr, None)
            if widget is not None:
                widget.set_sensitive(capable)
        return capable

    def _apply_snapshot_policy(self, policy, on_continue, on_abort=None):
        """Apply snapshot_failure_policy; unknown policies fail closed."""
        if str(policy).lower() == "continue":
            on_continue()
            return "continue"
        if on_abort is not None:
            on_abort()
        return "abort"

    def _snapshot_failed(self, on_delete_without, on_abort=None):
        """Honor snapshot_failure_policy instead of always asking.

        ``abort`` (safe default) does not delete. ``continue`` retries without a
        snapshot. The retry re-collects privilege credentials; none are captured.
        """
        policy = app_config.gui_settings().get("snapshot_failure_policy", "abort")
        self._apply_snapshot_policy(policy, on_delete_without, on_abort)
        return False  # GLib idle callbacks must not repeat.

    def _confirm_threadsafe(self, message: str) -> bool:
        """Ask on the GTK main thread and block the worker until answered."""
        result = {"ok": False}
        done = threading.Event()

        def ask():
            def answer(ok):
                result["ok"] = ok
                done.set()

            self._confirm(message, answer)
            return False

        if threading.current_thread() is threading.main_thread():
            # On the main thread, pump a nested main loop instead of blocking it.
            ask()
            while not done.is_set():
                try:
                    GLib.main_iteration_do(True)
                except Exception:
                    break
            return result["ok"]
        GLib.idle_add(ask)
        done.wait(timeout=300)  # never block a worker forever
        return result["ok"]

    def _pulse_progress(self):
        if self.running:
            active_tab = self.stack.get_visible_child_name() if hasattr(self, "stack") else None
            pb = getattr(self, f"{active_tab}_progress_bar", None) if active_tab else None
            if pb is not None:
                pb.pulse()
            return True
        return False

    def _set_running(self, running: bool):
        self.running = running
        for b in self.run_buttons:
            b.set_sensitive(not running)
        if running and self._active_scan_btn is not None:
            self._active_scan_btn.set_sensitive(True)
        # Show progress on the active tab; remember it to hide on finish.
        active_tab = self.stack.get_visible_child_name() if hasattr(self, "stack") else None
        pb = getattr(self, f"{active_tab}_progress_bar", None) if active_tab else None
        if running:
            self._progress_tab = active_tab
            if pb is not None:
                pb.set_visible(True)
            if self._pulse_id is None:
                self._pulse_id = GLib.timeout_add(100, self._pulse_progress)
        else:
            # hide on the tab it was shown, not just current
            shown_tab = getattr(self, "_progress_tab", None)
            hide_targets = {active_tab, shown_tab}
            for tab in hide_targets:
                target_pb = getattr(self, f"{tab}_progress_bar", None) if tab else None
                if target_pb is not None:
                    target_pb.set_visible(False)
            self._progress_tab = None
            if self._pulse_id is not None:
                GLib.source_remove(self._pulse_id)
                self._pulse_id = None
        # global cancellation control
        cancel_btn = getattr(self, "_global_cancel_btn", None)
        if cancel_btn is not None:
            cancel_btn.set_visible(bool(running))
            cancel_btn.set_sensitive(bool(running))

    def _launch(self, target, scan_btn=None):
        self._stop_event.clear()
        self._hide_banner()
        self._active_scan_btn = scan_btn
        if scan_btn is not None:
            self._update_scan_button(scan_btn, True)
        self._set_running(True)
        threading.Thread(target=self._thread_wrapper, args=(target,), daemon=True).start()

    def _make_scan_button(self, label, handler):
        btn = Gtk.Button()
        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.NONE)
        stack.add_named(Gtk.Label(label=label), "idle")
        stack.add_named(Gtk.Label(label="Cancel"), "cancel")
        btn.set_child(stack)
        btn.connect("clicked", lambda *_: self._on_scan_button(btn, handler))
        btn._scan_stack = stack
        btn._scan_label = label
        self._update_scan_button(btn, False)
        self.run_buttons.append(btn)
        return btn

    def _update_scan_button(self, btn, scanning: bool):
        btn._scan_stack.set_visible_child_name("cancel" if scanning else "idle")
        label = "Cancel" if scanning else btn._scan_label
        btn.update_property([Gtk.AccessibleProperty.LABEL], [label])
        btn.remove_css_class("destructive-action" if not scanning else "suggested-action")
        btn.add_css_class("destructive-action" if scanning else "suggested-action")

    def _on_request_cancel(self, *_args):
        """Request cancellation of any running operation (checkpoint-stopped)."""
        try:
            self._stop_event.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            rc = getattr(self, "_restore_cancel", None)
            if rc is not None:
                rc.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            btn = getattr(self, "_global_cancel_btn", None)
            if btn is not None:
                btn.set_sensitive(False)
        except (AttributeError, RuntimeError):
            pass
        self._append("Stopping after the current step…\n")
        return True

    def _on_scan_button(self, btn, handler):
        if not self.running:
            handler()
            return
        if btn is not self._active_scan_btn or self._stop_event.is_set():
            return
        self._stop_event.set()
        btn.set_sensitive(False)
        self._append("Stopping after the current step…\n")

    def _thread_wrapper(self, target):
        try:
            target()
        except Exception as e:
            self._append(f"\nERROR: {e}\n")
            self._show_banner(f"Error: {e}")
            try:
                get_logger("gui").exception("GUI worker failed: %s", e)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_thread_wrapper", _exc)
        finally:
            GLib.idle_add(self._finish)

    def _finish(self):
        if self._active_scan_btn is not None:
            self._update_scan_button(self._active_scan_btn, False)
            self._active_scan_btn = None
        self._set_running(False)
        # re-scan if items were added while a scan was running
        if getattr(self, "_rescan_pending", False):
            self._rescan_pending = False
            self._auto_scan_purge()
        return False

    def _scrolled_page(self, child):
        """Wrap a tab page in its own scroll region.

        Each tab scrolls independently; no outer scroll wraps the whole
        view stack (which would scroll sidebars/titles along with content).
        """
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(False)
        scroll.set_propagate_natural_width(False)
        scroll.set_child(child)
        return scroll

    def _restore_scroll_pos(self, adj, pos):
        try:
            adj.set_value(pos)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_scroll_pos", _exc)
        return False

    def _restore_installed_scroll(self):
        try:
            adj = self.installed_scroll.get_vadjustment()
            adj.set_value(getattr(self, "_installed_scroll_pos", adj.get_value()))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_installed_scroll", _exc)
        return False

    def _restore_appimage_scroll(self):
        try:
            adj = self.appimage_scroll.get_vadjustment()
            adj.set_value(getattr(self, "_appimage_scroll_pos", adj.get_value()))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_appimage_scroll", _exc)
        return False

    def _ask_password(self, callback):
        dialog = Adw.AlertDialog(heading="Authentication required", body="Enter your sudo password to continue.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("ok", "Continue")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.set_close_response("cancel")

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_property("placeholder-text", "sudo password")
        dialog.set_extra_child(entry)

        def on_response(dlg, response):
            pwd = entry.get_text() if response == "ok" else None
            try:
                entry.set_text("")  # do not leave sudo password in the widget
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "on_response", _exc)
            callback(pwd)

        dialog.connect("response", on_response)
        dialog.present(self)

    def _run_privileged(self, start, dry):
        if os.geteuid() == 0 or dry:
            start(None)
        else:
            self._ask_password(lambda pwd: start(pwd) if pwd is not None else None)

    # ---------- Purge page ----------

    def _build_purge_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label="Purge")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label="Type package names (comma or space separated), scan, review what will be deleted.")
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Buttons at top, same layout logic as other tabs
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button("Scan", self._on_purge_scan)
        self.purge_scan_btn = scan_btn
        top.append(scan_btn)

        self.purge_select_all_btn = Gtk.Button(label="Select all")
        self.purge_select_all_btn.connect("clicked", self._purge_select_toggle)
        top.append(self.purge_select_all_btn)

        clear_purge_btn = Gtk.Button(label="Clear results")
        clear_purge_btn.connect("clicked", self._clear_purge_results)
        top.append(clear_purge_btn)

        self.purge_delete_btn = Gtk.Button(label="Purge selected")
        self.purge_delete_btn.add_css_class("destructive-action")
        self.purge_delete_btn.connect("clicked", self._on_purge_delete_selected)
        self.purge_delete_btn.set_sensitive(False)
        self._set_button_icon(self.purge_delete_btn, "user-trash-symbolic")
        top.append(self.purge_delete_btn)

        page.append(top)

        entry_group = Adw.PreferencesGroup(title="Packages")
        self.purge_entry = Adw.EntryRow(title="Package names")
        entry_group.add(self.purge_entry)
        page.append(entry_group)

        # Collapsible Options (Adwaita ExpanderRow)
        options = Adw.ExpanderRow(title="Options")
        self._add_switch(options, "purge_dry", "Dry run", "Print actions without changing anything")
        self._add_switch(options, "purge_user", "User only", "Limit to user roots")
        self._add_switch(options, "purge_deep", "Deep search", "Search more thoroughly")
        self._wire_deep_switch(self.purge_deep, "purge")
        self._add_switch(options, "purge_force", "Force system", "Allow critical system packages")
        self._wire_force_switch(self.purge_force)
        self._add_switch(
            options,
            "purge_trash",
            "Move leftovers + AppImages to trash",
            "Recoverable leftovers + .AppImage only; package uninstall permanent; "
            "Flatpak `flatpak uninstall -y --delete-data` permanent",
            active=True,
        )
        self._add_switch(
            options,
            "purge_orphans",
            "Remove orphans + unused runtimes",
            "Also remove unchecked orphans; pacman uses -Rns; Flatpak runs flatpak uninstall -y --unused",
            active=True,
        )
        manager = snapshots.default_manager()
        snap_sub = f"Using {manager}" if manager else "No snapshot manager found (timeshift/snapper)."
        self._add_switch(options, "purge_snapshot", "Create snapshot before deleting", snap_sub)
        self._apply_snapshot_sensitivity()
        options_group = Adw.PreferencesGroup()
        options_group.add(options)
        self._set_expander_arrow(options)
        page.append(options_group)

        # Advanced scan limits live in Settings > Scanning.
        self.purge_progress_bar = Gtk.ProgressBar()
        self.purge_progress_bar.set_visible(False)
        self.purge_progress_bar.set_show_text(False)
        page.append(self.purge_progress_bar)

        self.purge_status = Gtk.Label(label="")
        self.purge_status.set_halign(Gtk.Align.START)
        page.append(self.purge_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.purge_list = Gtk.ListView()
        scroll.set_child(self.purge_list)

        self.purge_empty = Adw.StatusPage(
            title="No items to review",
            description="Run a scan to populate the review list.",
        )
        self.purge_empty_page = self.purge_empty
        self.purge_empty_state = self.purge_empty
        self.purge_stack = Gtk.Stack()
        self.purge_stack.add_named(scroll, "list")
        self.purge_stack.add_named(self.purge_empty, "empty")
        self.purge_stack.set_visible_child_name("empty")
        page.append(self.purge_stack)

        self.stack.add_titled_with_icon(self._scrolled_page(page), "purge", "Purge", "user-trash-symbolic")

    def _setup_purge_list(self):
        # Stage 2: grouped tree (Gtk.TreeListModel) over PurgeGroup; per-group
        # header check + per-child check; dropdown expand/collapse.
        # flat purge_store kept synced (unchanged _selected_purge_items).
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._purge_setup)
        factory.connect("bind", self._purge_bind)
        factory.connect("unbind", self._purge_unbind)
        self.purge_list.set_factory(factory)
        self._rebuild_purge_tree()

    def _tree_create_children(self, item, _data=None):
        kids = item.children if isinstance(item, PurgeGroup) else None
        if not kids:
            return None
        store = Gio.ListStore.new(GObject.Object)
        for k in kids:
            store.append(k)
        return store

    _rebuild_scheduled = False

    def _rebuild_purge_tree(self, deleted=None):
        # Phase 3: coalesce bursts of toggles into one idle rebuild.
        if getattr(self, "_rebuilding_tree", False):
            return False
        """(Re)build Gtk.TreeListModel root from purge_groups.

        ``deleted`` (set of values) filters out removed kind=package /
        kind=leftover / kind=dependency children; empty groups dropped; also
        pruned from source ``purge_groups`` so selection stays consistent.

        Re-entrancy guard: ``set_model`` re-binds checks -> ``toggled`` ->
        ``_purge_toggle``; must not rebuild recursively (would loop/OOM).
        """
        deleted = set(deleted or [])
        self._rebuilding_tree = True
        try:
            root = Gio.ListStore.new(PurgeGroup)
            kept_groups = []
            for g in getattr(self, "purge_groups", None) or []:
                package_item = g.package_item
                if package_item is not None and package_item.value in deleted:
                    package_item = None
                deps = [d for d in g.dependencies if d.value not in deleted]
                leftovers = [lft for lft in g.leftovers if lft.value not in deleted]
                # prune source group in place when items were deleted/cleared
                if deleted:
                    g.package_item = package_item
                    g.dependencies = deps
                    g.leftovers = leftovers
                node = PurgeGroup(
                    package=g.package,
                    package_item=package_item,
                    dependencies=deps,
                    leftovers=leftovers,
                    icon=getattr(g, "icon", "") or "",
                )
                if not node.children:
                    continue  # drop empty groups
                kept_groups.append(g)
                root.append(node)
            if deleted:
                self.purge_groups = kept_groups
            tree = Gtk.TreeListModel.new(root, False, True, self._tree_create_children)
            self.purge_list.set_model(Gtk.NoSelection.new(tree))
        finally:
            self._rebuilding_tree = False
        return False

    def _schedule_purge_rebuild(self):
        """Coalesce bursts of toggles into one idle rebuild."""
        if getattr(self, "_rebuild_scheduled", False):
            return
        self._rebuild_scheduled = True
        GLib.idle_add(self._rebuild_purge_tree_scheduled)

    def _rebuild_purge_tree_scheduled(self):
        self._rebuild_scheduled = False
        return self._rebuild_purge_tree()

    def _purge_setup(self, factory, list_item):
        expander = Gtk.TreeExpander()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        check = Gtk.CheckButton()
        box.append(check)
        px = self.PKG_ICON_SIZE_PURGE
        img = Gtk.Image()
        img.set_pixel_size(px)
        img.set_size_request(px, px)
        img.set_hexpand(False)
        img.set_vexpand(False)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        box.append(img)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        label.set_xalign(0.0)
        box.append(label)
        expander.set_child(box)
        list_item.set_child(expander)
        list_item.expander = expander
        list_item.check = check
        list_item.label = label
        list_item.pkg_icon = img

        def _purge_path_getter(li=list_item):
            obj = _purge_tree_obj(li.get_item())
            if obj is None or isinstance(obj, PurgeGroup):
                return None
            v = getattr(obj, "value", "") or ""
            if not v:
                return None
            if getattr(obj, "kind", "") == "leftover" or Path(v).is_absolute():
                return v
            return None

        self._add_path_menu(label, _purge_path_getter)
        check.connect("toggled", self._purge_toggle, list_item)

    def _purge_bind(self, factory, list_item):
        row = list_item.get_item()  # Gtk.TreeListRow
        obj = _purge_tree_obj(row)
        check = list_item.check
        label = list_item.label
        img = list_item.pkg_icon
        list_item.expander.set_list_row(row if isinstance(row, Gtk.TreeListRow) else None)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_selectable(True)
        if obj is None:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_purge_bind", _exc)
            return
        if isinstance(obj, PurgeGroup):
            # per-group header check + dropdown header
            # Name (System Package - N dependency - M leftover - <aggregate size>)
            title = self._purge_group_header(obj)
            label.set_text(title)
            label.set_tooltip_text(title)
            check.set_active(self._purge_group_selected(obj))
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select group {title}"])
            self._set_purge_row_icon(img, obj)
        else:
            check.set_active(bool(obj.selected))
            # no icon on rows under the expander; header carries it
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_purge_bind", _exc)
            label.set_text(obj.label)
            label.set_tooltip_text(getattr(obj, "tooltip", "") or obj.label)
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {obj.label}"])
            # keep check in sync with selected on external changes (select-all etc.)
            list_item.binding = obj.bind_property(
                "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
            )

    def _set_purge_row_icon(self, img, obj) -> None:
        """Set per-row app icon; empty (nothing shown) when nothing resolves. Never raises."""
        if img is None:
            return
        px = self.PKG_ICON_SIZE_PURGE
        try:
            img.set_pixel_size(px)
            img.set_size_request(px, px)
            try:
                img.set_from_paintable(None)  # clear recycled cell
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_set_purge_row_icon", _exc)
            resolved = self._purge_row_icon(obj)
            if resolved:
                self._set_image_icon(img, resolved, px)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_set_purge_row_icon", _exc)
    def _purge_row_icon(self, obj):
        """Resolve icon for a PurgeGroup header or PurgeRowItem. Never raises."""
        try:
            if isinstance(obj, PurgeGroup):
                explicit = getattr(obj, "icon", "") or ""
                if explicit:
                    return explicit
                pkg = obj.package_item
                if pkg is not None:
                    return self._purge_row_icon(pkg)
                # ungrouped leftovers group: nothing app-specific
                if obj.package and obj.package_item is None:
                    return None
                if obj.package:
                    return self._resolve_package_icon(obj.package, "", None)
                return None
            kind = getattr(obj, "kind", "") or ""
            ptype = getattr(obj, "package_type", "") or ""
            explicit = getattr(obj, "icon", "") or ""
            src = getattr(obj, "source_path", "") or ""
            if explicit:
                return explicit
            if kind != "package":
                # leftovers / dependencies: no app icon -> nothing shown
                return None
            name = getattr(obj, "value", "") or getattr(obj, "label", "") or ""
            if ptype == "appimage":
                # value is name/stem; source_path (AppImage file) preferred
                return self._resolve_package_icon(name, "appimage", src or None)
            return self._resolve_package_icon(name, ptype, src or None)
        except Exception:
            return None

    def _purge_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None
        list_item.expander.set_list_row(None)

    @staticmethod
    def _purge_group_selected(group):
        kids = group.children
        return bool(kids) and all(bool(c.selected) for c in kids)

    @staticmethod
    def _group_selected_size(group):
        """Aggregate size = sum of sizes of SELECTED sub-items (kind=package +
        kind=dependency + kind=leftover), recomputed on any toggle.

        Phase 3: single pass; `_parse_size_bytes` once per child; no re-scan.
        """
        children = [c for c in group.children if getattr(c, "selected", False)]
        total = sum(_parse_size_bytes(getattr(c, "size", "") or "") for c in children)
        return paths.format_size(int(round(total)))

    def _purge_group_header(self, group):
        """Name (System Package - N dependency - M leftover - <aggregate size>)."""
        name = group.package or "Leftovers"
        bits = []
        if group.package_item is not None and group.package_item.kind == "package":
            ptype = getattr(group.package_item, "package_type", "") or ""
            if ptype == "appimage":
                bits.append(ui_text.APPIMAGE)  # AppImage, not "System Package"
            elif ptype == "orphan":
                bits.append(ui_text.ORPHAN)  # orphan extra labeling (+ kind=package)
            elif ptype == "flatpak":
                bits.append(ui_text.FLATPAK)
            else:
                bits.append(ui_text.SYSTEM_PACKAGE)  # kind=package -> "System Package"
        n_dep = len(group.dependencies)
        n_left = len(group.leftovers)
        bits.append(ui_text.count(n_dep, ui_text.DEPENDENCY))
        bits.append(ui_text.count(n_left, "leftover"))
        bits.append(self._group_selected_size(group))
        return f"{name} ({' - '.join(bits)})"

    def _purge_toggle(self, check, list_item):
        if getattr(self, "_rebuilding_tree", False):
            return  # re-entrant toggle during tree rebuild; ignore
        obj = _purge_tree_obj(list_item.get_item())
        if obj is None:
            return
        active = check.get_active()
        if isinstance(obj, PurgeGroup):
            # per-group header check toggles all children
            for child in obj.children:
                child.selected = active
        else:
            obj.selected = active
        self._purge_update_select_button()
        # aggregate size recomputed on any toggle -> rebuild headers (deferred;
        # can't reset model inside the toggled handler); coalesced.
        self._schedule_purge_rebuild()
        try:
            self.purge_list.queue_draw()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_toggle", _exc)
    def _purge_complete_message(self) -> str:
        message = "Purge complete"
        space_summary = getattr(self, "_purge_space_summary", "")
        if space_summary:
            message += f" - {space_summary}"
        return message

    def _purge_clear_deleted(self, deleted):
        # Flatpak install state may have changed; drop cached `flatpak info`
        self._clear_flatpak_cache()
        if not app_config.gui_settings().get("auto_refresh_after_delete", True):
            summary = self._purge_complete_message()
            self._toast(summary)
            self._notify_finished(summary)
            return False
        deleted_set = {str(value) for value in (deleted or [])}
        i = self.purge_store.get_n_items() - 1
        while i >= 0:
            it = self.purge_store.get_item(i)
            if getattr(it, "value", None) in deleted_set:
                self.purge_store.remove(i)
            i -= 1
        i = self.leftovers_store.get_n_items() - 1
        while i >= 0:
            it = self.leftovers_store.get_item(i)
            if getattr(it, "path", None) in deleted_set:
                self.leftovers_store.remove(i)
            i -= 1
        installed_store = getattr(self, "installed_store", None)
        if installed_store is not None:
            i = installed_store.get_n_items() - 1
            while i >= 0:
                it = installed_store.get_item(i)
                if str(getattr(it, "name", "")) in deleted_set:
                    installed_store.remove(i)
                i -= 1
        appimage_store = getattr(self, "appimage_store", None)
        if appimage_store is not None:
            i = appimage_store.get_n_items() - 1
            while i >= 0:
                it = appimage_store.get_item(i)
                name = str(getattr(it, "name", "") or "")
                path = str(getattr(it, "path", "") or getattr(it, "source_path", "") or "")
                source_path = str(getattr(it, "source_path", "") or "")
                name_stem = os.path.splitext(name)[0]
                path_stem = os.path.splitext(os.path.basename(path))[0] if path else ""
                if (
                    name in deleted_set
                    or name_stem in deleted_set
                    or path in deleted_set
                    or path_stem in deleted_set
                    or source_path in deleted_set
                ):
                    appimage_store.remove(i)
                i -= 1
        self._rebuild_purge_tree(deleted_set)
        self._purge_update_select_button()
        try:
            self._leftovers_update_select_button()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            self._installed_update_select_button()
            self._installed_filter_changed()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            self._appimage_update_select_button()
            self._appimage_filter_changed()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        try:
            if hasattr(self, "leftovers_status"):
                self.leftovers_status.set_text(ui_text.found_line(self.leftovers_store.get_n_items(), "leftover"))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_purge_clear_deleted", _exc)
        n = self.purge_store.get_n_items()
        self.purge_status.set_text(ui_text.sentence(f"{ui_text.count(n, 'item')} to review") if n else "")
        self._update_empty_state("purge")
        self._update_empty_state("installed")
        self._update_empty_state("appimage")
        self._update_empty_state("leftovers")
        summary = self._purge_complete_message()
        self._toast(summary)
        self._notify_finished(summary)
        return False

    def _purge_select_all(self, value):
        for i in range(self.purge_store.get_n_items()):
            self.purge_store.get_item(i).selected = value
        for g in getattr(self, "purge_groups", None) or []:
            for child in g.children:
                child.selected = value
        self.purge_list.queue_draw()
        self._purge_update_select_button()
        self._rebuild_purge_tree()  # recompute aggregate sizes

    def _purge_select_toggle(self, *_args):
        if self._purge_any_selected():
            self._purge_select_all(False)
        else:
            self._purge_select_all(True)

    def _purge_any_selected(self):
        pkgs, leftovers = self._selected_purge_items()
        return bool(pkgs or leftovers)

    def _purge_update_select_button(self):
        btn = getattr(self, "purge_select_all_btn", None)
        if btn is None:
            return
        btn.set_label("Deselect selected" if self._purge_any_selected() else "Select all")
        del_btn = getattr(self, "purge_delete_btn", None)
        if del_btn is not None:
            del_btn.set_sensitive(self._purge_any_selected())

    @staticmethod
    def _purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect=False):
        """kind=package row tagged with Stage 0 provenance (size + system-crucial)."""
        prov = prov_packages.get(pkg, {})
        prev = prev_tags.get(("package", pkg))
        it = PurgeRowItem()
        it.selected = prev_selected.get(("package", pkg), preselect)
        it.kind = "package"
        it.value = pkg
        it.size = prov.get("size") or getattr(prev, "size", "") or ""
        if "system_crucial" in prov:
            it.system_crucial = bool(prov.get("system_crucial"))
        else:
            it.system_crucial = bool(getattr(prev, "system_crucial", False))
        # subtype: appimage / orphan vs system package; preserve prev + provenance
        if "package_type" in prov:
            it.package_type = str(prov.get("package_type") or "")
        else:
            it.package_type = getattr(prev, "package_type", "") or ""
        # AppImages marked "AppImage", not System Package / [package]; orphans extra-labeled;
        # preserve icon discovery hints across rescans
        it.source_path = prov.get("source_path") or getattr(prev, "source_path", "") or ""
        it.icon = prov.get("icon") or getattr(prev, "icon", "") or ""
        # Flatpak apps marked [Flatpak] and routed to `flatpak uninstall`, not pacman.
        if it.package_type == "appimage":
            it.label = f"{ui_text.TAG_APPIMAGE} {pkg}"
            it.tooltip = "AppImage to remove."
        elif it.package_type == "orphan":
            it.label = f"{ui_text.TAG_ORPHAN} {pkg}"
            it.tooltip = f"Orphaned package to remove: {pkg}"
        elif it.package_type == "flatpak":
            it.label = f"{ui_text.TAG_FLATPAK} {pkg}"
            it.tooltip = f"Flatpak app to remove: flatpak uninstall -y --delete-data {pkg}"
        else:
            it.label = f"{ui_text.TAG_PACKAGE} {pkg}"
            it.tooltip = "Selected package to remove."
        return it

    def _purge_populate(
        self, packages, leftovers, cancelled=False, truncated=False, extra_leftovers=None, provenance=None
    ):
        # non-destructive merge: snapshot current state before rebuilding
        n0 = self.purge_store.get_n_items()
        prev_selected: dict = {}
        prev_leftovers: list = []
        prev_packages: list = []
        prev_dependencies: list = []
        prev_tags: dict = {}
        prev_leftover_source: dict = {}
        scanned_pkgs = set(packages)
        for i in range(n0):
            cur = self.purge_store.get_item(i)
            prev_selected[(cur.kind, cur.value)] = cur.selected
            prev_tags[(cur.kind, cur.value)] = cur
            if cur.kind == "leftover":
                prev_leftovers.append(cur.value)
                prev_leftover_source[cur.value] = getattr(cur, "source_pkg", "") or ""
            elif cur.kind == "package" and cur.value not in scanned_pkgs:
                prev_packages.append(cur.value)
            elif cur.kind == "dependency":
                prev_dependencies.append(cur)
        # kind=dependency now lives in the grouped model, not flat purge_store;
        # reconcile selection + templates from previous groups too.
        for g in getattr(self, "purge_groups", None) or []:
            for d in g.dependencies:
                prev_dependencies.append(d)
                prev_selected.setdefault(("dependency", d.value), d.selected)

        # Stage 0 provenance (optional; flat fallback when None)
        if provenance is not None:
            self.purge_provenance = provenance
        prov_packages = (provenance or {}).get("packages", {})
        prov_leftover_source = (provenance or {}).get("leftover_source", {})

        # ---- Stage 1 grouped model ----
        # kind=package groups; kind=dependency + kind=leftover children attached.
        # Flat `_items` (kind=package + kind=leftover only) still feeds the
        # untouched widget + `_selected_purge_items` (output identical).
        _items = []
        groups: list = []
        groups_by_pkg: dict = {}
        _ungrouped: list = [None]  # lazily created "" leftovers group

        def _new_group(pkg):
            g = PurgeGroup(package=pkg)
            groups.append(g)
            groups_by_pkg[pkg] = g
            return g

        def _ungrouped_group():
            if _ungrouped[0] is None:
                _ungrouped[0] = _new_group("")
            return _ungrouped[0]

        def _group_for(pkg):
            return groups_by_pkg.get(pkg) or _ungrouped_group()

        # P1-G4: honor persisted `preselect_packages` instead of hardcoded selection.
        try:
            preselect = bool(app_config.gui_settings().get("preselect_packages", False))
        except Exception:
            preselect = False
        # kind=package groups (scanned + kept)
        pkg_items = [
            self._purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect) for pkg in packages
        ]
        # kind=package present before but not in this scan's result: keep
        pkg_items += [
            self._purge_package_item(pkg, prev_selected, prev_tags, prov_packages, preselect)
            for pkg in prev_packages
            if pkg not in scanned_pkgs
        ]
        for it in pkg_items:
            if it.value in groups_by_pkg:
                groups_by_pkg[it.value].package_item = it
                continue
            _items.append(it)
            _new_group(it.value).package_item = it

        # kind=dependency children (pacman-only; [] elsewhere) + reconcile prev
        seen_dep = set()  # (source_pkg, value)
        prev_dep_templates = {}
        for prev in prev_dependencies:
            src = getattr(prev, "source_pkg", "") or ""
            prev_dep_templates[(src, prev.value)] = prev

        def _add_dependency(source, value, template=None):
            source = source or ""
            value = str(value or "").strip()
            if not value:
                return
            key = (source, value)
            if key in seen_dep:
                return
            seen_dep.add(key)
            it = PurgeRowItem()
            it.kind = "dependency"
            it.value = value
            it.source_pkg = source
            it.label = f"{ui_text.TAG_DEPENDENCY} {value}"
            it.tooltip = (
                f"Orphaned dependency to remove with {source or 'package'}."
                if source
                else "Orphaned dependency to remove."
            )
            tmpl = template if template is not None else prev_dep_templates.get(key)
            if tmpl is not None:
                it.size = tmpl.size
                it.owner = tmpl.owner
                if tmpl.tooltip:
                    it.tooltip = tmpl.tooltip
                if tmpl.label:
                    it.label = tmpl.label
            # kind=dependency size (pacman -Qi Installed Size; "" elsewhere)
            if not it.size:
                try:
                    it.size = (pacman.package_info(value) or {}).get("Installed Size", "") or ""
                except Exception:
                    it.size = ""
            it.selected = prev_selected.get(("dependency", value), tmpl.selected if tmpl is not None else True)
            _group_for(source).dependencies.append(it)

        for pkg in list(scanned_pkgs):
            for dep in prov_packages.get(pkg, {}).get("dependencies", []) or []:
                _add_dependency(pkg, dep)
        for prev in prev_dependencies:
            src = getattr(prev, "source_pkg", "") or ""
            _add_dependency(src, prev.value, template=prev)

        seen_leftovers = {it.value for it in _items if it.kind == "leftover"}
        # scanned leftovers
        leftover_sources = list(leftovers) + list(extra_leftovers or []) + prev_leftovers
        for p in leftover_sources:
            p = str(p)
            if p in seen_leftovers:
                continue
            seen_leftovers.add(p)
            it = PurgeRowItem()
            it.selected = prev_selected.get(("leftover", p), preselect)
            it.kind = "leftover"
            size = paths.size_label(Path(p))
            owner = pacman.other_owner(str(p)) or "none"
            it.size = size
            it.owner = owner
            it.label = f"{ui_text.TAG_LEFTOVER} {p}  ({size}, owner: {owner})"
            it.value = p
            it.tooltip = f"Matched because {p} is a leftover (owner: {owner}, size: {size})."
            # group leftover under its package (source_pkg); "" = ungrouped
            source = prov_leftover_source.get(p)
            if source is None:
                source = prev_leftover_source.get(p, "")
            it.source_pkg = source or ""
            _items.append(it)
            _group_for(it.source_pkg).leftovers.append(it)

        self.purge_store.splice(0, self.purge_store.get_n_items(), _items)
        self.purge_groups = groups
        self._rebuild_purge_tree()
        n = self.purge_store.get_n_items()
        if cancelled:
            self.purge_status.set_text(ui_text.scan_cancelled(n, "item"))
        elif truncated:
            self.purge_status.set_text(ui_text.sentence(f"{ui_text.count(n, 'item')} to review (limit reached)"))
        else:
            self.purge_status.set_text(ui_text.sentence(f"{ui_text.count(n, 'item')} to review"))
        self._purge_update_select_button()
        self._update_empty_state("purge")

    def _package_exists(self, name):
        """Always True: purge accepts installed, AppImage, or uninstalled-leftover names.

        Kept for call-site compatibility; rejection is intentionally not performed.
        """
        try:
            if pacman.is_installed(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        try:
            if self._flatpak_installed(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        # `purge` supports uninstalled packages (leftovers) + AppImages.
        try:
            if appimage.find_appimages(name):
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_package_exists", _exc)
        # not rejected: purge can target uninstalled names for leftover cleanup
        return True

    def _on_purge_scan(self, *_args):
        if self.running:
            return
        # re-query `flatpak info` live; don't reuse stale cached results
        self._clear_flatpak_cache()
        # single source of truth: purge_store kind=package.
        # typed entry names are ADDED to the store (deduped); nonexistent
        # names are still allowed for leftover cleanup; scan reports nothing.
        typed = self._split(self._entry_text(self.purge_entry))
        existing = {
            self.purge_store.get_item(i).value
            for i in range(self.purge_store.get_n_items())
            if self.purge_store.get_item(i).kind == "package"
        }
        for name in typed:
            if name in existing:
                continue
            # _package_exists never rejects: purge can target uninstalled
            # names for leftover cleanup. Accept any non-empty token; scan
            # reports if nothing is found.
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.label = f"{ui_text.TAG_PACKAGE} {name}"
            pr.value = name
            pr.tooltip = "Selected package to remove."
            self.purge_store.append(pr)
            existing.add(name)
            self._toast(f"Package '{name}' added to review list.")
        pkgs = sorted(existing)
        if not pkgs:
            self._append("No package names provided.\n")
            self._toast("No package names provided.")
            return
        if self.purge_deep.get_active() and not self._deep_ack["purge"]:
            self._deep_warning(lambda ok: ok and self._start_purge_scan(pkgs))
            return
        self._start_purge_scan(pkgs)

    def _start_purge_scan(self, pkgs, extra_leftovers=None):
        # `_package_exists` caches per name; reset so scan re-queries live
        self._clear_flatpak_cache()
        deep = self.purge_deep.get_active()
        user_only = self.purge_user.get_active()
        force = self.purge_force.get_active()
        scan_settings = app_config.gui_settings()
        max_results = int(scan_settings.get("max_results", 200))
        max_depth = int(scan_settings.get("max_depth", 3))
        extra_leftovers = list(extra_leftovers or [])

        def target():
            stop = self._stop_event.is_set
            roots = paths.all_roots(not user_only)
            packages = []
            leftovers = []
            truncated = False
            # Stage 0 per-package provenance:
            #   name -> {found, dependencies, size, system_crucial}
            # plus leftover_source: str(path) -> source package name.
            prov_packages: dict = {}
            leftover_source: dict = {}

            def prov_entry(name):
                return prov_packages.setdefault(
                    name, {"found": [], "dependencies": [], "size": "", "system_crucial": False}
                )

            def record_package_meta(entry, name):
                # kind=package tagging: pacman -Qi installed size + system-crucial;
                # would-be orphan dependency children (kind=dependency), pacman-only [] elsewhere.
                try:
                    entry["system_crucial"] = name in pacman.CRITICAL_PACKAGES
                except Exception:
                    entry["system_crucial"] = False
                if entry.get("package_type") == "flatpak":
                    # pacman size/orphan queries don't apply to Flatpak apps
                    entry["size"] = ""
                    entry["dependencies"] = []
                    return
                try:
                    info = pacman.package_info(name) or {}
                    entry["size"] = info.get("Installed Size", "") or ""
                except Exception:
                    entry["size"] = ""
                try:
                    entry["dependencies"] = list(pacman.orphaned_by_removing(name))
                except Exception:
                    entry["dependencies"] = []

            for name in pkgs:
                if stop():
                    break
                if name in pacman.CRITICAL_PACKAGES and not force and pacman.is_installed(name):
                    self._append(f"Refusing to purge critical package {name!r}; enable Force system to override\n")
                    continue
                entry = prov_entry(name)
                # appimage?
                p = Path(name)
                appimage_found = (
                    not pacman.is_installed(name)
                    and not self._flatpak_installed(name)
                    and (appimage.is_appimage_file(p) if p.exists() else bool(appimage.find_appimages(name)))
                )
                if appimage_found:
                    stem = p.stem if p.exists() and p.is_file() else name
                    cands = appimage.find_candidates(stem, deep=deep)
                    leftovers.extend(cands)
                    for c in cands:
                        leftover_source.setdefault(str(c), name)
                    entry["package_type"] = "appimage"  # AppImage, not System Package / [package]
                    continue
                if pacman.is_installed(name) or self._flatpak_installed(name):
                    packages.append(name)
                    if pacman.is_installed(name):
                        cands = candidates.candidates_for_package(name)
                    else:
                        # Flatpak app (not a distro package); mark for UI + routing
                        cands = candidates.simple_candidates(name) | {name}
                        entry["package_type"] = "flatpak"
                    found = scanner.find_leftovers(
                        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=stop
                    )
                    truncated = truncated or len(found) >= max_results
                    leftovers.extend(found)
                else:
                    cands = candidates.candidates_for_removed(name) | candidates.simple_candidates(name)
                    found = scanner.find_leftovers(
                        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=stop
                    )
                    truncated = truncated or len(found) >= max_results
                    leftovers.extend(found)
                for pth in found:
                    leftover_source.setdefault(str(pth), name)
                record_package_meta(entry, name)

            # filter leftovers by owners
            installed = pacman.installed_packages()
            filtered = []
            seen = set()
            for pth in leftovers:
                if stop():
                    break
                if str(pth) in seen:
                    continue
                seen.add(str(pth))
                owner = pacman.other_owner(str(pth))
                if owner is not None and owner in installed and owner not in pkgs:
                    continue
                filtered.append(pth)

            # provenance recorded post-filter so `found` matches what is shown
            for entry in prov_packages.values():
                entry["found"] = []
            filtered_source = {}
            for pth in filtered:
                key = str(pth)
                src = leftover_source.get(key, "")
                filtered_source[key] = src
                if src in prov_packages:
                    prov_packages[src]["found"].append(key)
            provenance = {"packages": prov_packages, "leftover_source": filtered_source}

            GLib.idle_add(
                self._purge_populate,
                packages,
                [str(x) for x in filtered],
                stop(),
                truncated,
                extra_leftovers,
                provenance,
            )

        self._launch(target, self.purge_scan_btn)

    def _auto_scan_purge(self):
        """Automatically (re)scan Purge after items are added from other tabs."""
        if self.running:
            # scan in progress; defer re-scan until it finishes
            self._rescan_pending = True
            return
        pkgs = []
        extra_leftovers = []
        n = self.purge_store.get_n_items()
        for i in range(n):
            it = self.purge_store.get_item(i)
            if it.kind == "package":
                pkgs.append(it.value)
            elif it.kind == "leftover":
                extra_leftovers.append(it.value)
        if not pkgs and not extra_leftovers:
            return
        self._start_purge_scan(pkgs, extra_leftovers=extra_leftovers)

    def _flatpak_installed(self, app_id):
        cache = getattr(self, "_flatpak_info_cache", None)
        if cache is None:
            cache = {}
            self._flatpak_info_cache = cache
        if app_id in cache:
            return cache[app_id]
        try:
            cp = subprocess.run(
                ["flatpak", "info", "--show-ref", app_id], check=False, capture_output=True, text=True, env=child_env()
            )
            ref = (cp.stdout or "").strip().splitlines()[0].strip() if (cp.stdout or "").strip() else ""
            result = cp.returncode == 0 and ref.startswith("app/")
        except FileNotFoundError:
            result = False
        # only cache positive results; re-query live when not installed
        if result:
            cache[app_id] = result
        return result

    def _clear_flatpak_cache(self):
        """Drop cached `flatpak info` results; re-query live next time."""
        self._flatpak_info_cache = {}

    def _selected_purge_items(self):
        """Stage 3: walk purge_groups emitting kind=package/kind=dependency ->
        pkgs, kind=leftover -> leftover paths; dedup. Flat fallback when no
        groups. kind=dependency->pkgs (pacman -Rns double-remove risk: Stage 4)."""
        pkgs = []
        leftovers = []
        seen_pkg = set()
        seen_leftover = set()

        def add_pkg(v):
            if v not in seen_pkg:
                seen_pkg.add(v)
                pkgs.append(v)

        def add_leftover(v):
            if v not in seen_leftover:
                seen_leftover.add(v)
                leftovers.append(Path(v))

        groups = getattr(self, "purge_groups", None) or []
        if groups:
            for g in groups:
                for it in g.children:
                    if not it.selected:
                        continue
                    if it.kind in ("package", "dependency"):
                        add_pkg(it.value)
                    elif it.kind == "leftover":
                        add_leftover(it.value)
        else:
            for i in range(self.purge_store.get_n_items()):
                it = self.purge_store.get_item(i)
                if not it.selected:
                    continue
                if it.kind in ("package", "dependency"):
                    add_pkg(it.value)
                elif it.kind == "leftover":
                    add_leftover(it.value)
        return pkgs, leftovers

    def _selected_purge_pkgs_kinds(self):
        """kind=package (explicit) vs kind=dependency (auto-orphan); order-preserving dedup."""
        out = []
        seen = set()
        for g in getattr(self, "purge_groups", None) or []:
            for it in g.children:
                if not it.selected or it.kind not in ("package", "dependency"):
                    continue
                if it.value in seen:
                    continue
                seen.add(it.value)
                out.append((it.value, it.kind))
        return out

    @staticmethod
    def _ordered_remove_pkgs(pkgs, kind_of=None, remove_orphans=False):
        """Stage 4 safety: order-preserving dedup + explicit kind=package
        before kind=dependency; `-Rns` (remove_orphans) vs `-Rn`.
        `pacman.is_installed` filtering + per-pkg recheck + final
        `pacman.orphans()` handled in operations.remove_packages; `kind=
        dependency` orphan + `-Rns`/`pacman.orphans()` re-query avoids `-Rns`
        double-remove."""
        kind_of = kind_of or {}
        seen = set()
        explicit = []
        auto = []
        for p in pkgs:
            if p in seen:
                continue
            seen.add(p)
            (auto if kind_of.get(p) == "dependency" else explicit).append(p)
        return explicit + auto

    def _purge_options(self):
        scan_settings = app_config.gui_settings()
        # read persisted safety keys (synced with purge-page widgets); fall
        # back to widgets when unset. Single persisted source of truth.
        def saved(key, widget_value, default):
            val = scan_settings.get(key, _UNSET)
            if val is _UNSET:
                return widget_value
            return val
        return {
            "dry": saved("purge_dry", self.purge_dry.get_active(), False),
            "include_system": saved("include_system_roots", not self.purge_user.get_active(), True),
            "deep": saved("deep_search", self.purge_deep.get_active(), False),
            "force": saved("purge_force", self.purge_force.get_active(), False),
            "trash": saved("trash_mode", self.purge_trash.get_active(), True),
            "orphans": saved("purge_orphans", self.purge_orphans.get_active(), True),
            "max_results": int(scan_settings.get("max_results", 200)),
            "max_depth": int(scan_settings.get("max_depth", 3)),
        }

    def _on_purge_delete_selected(self, *_args):
        if self.running:
            return
        pkgs, leftovers = self._selected_purge_items()
        if not pkgs and not leftovers:
            self._toast("Nothing selected.")
            return
        opts = self._purge_options()
        # Stage 4 safety: dedup + explicit kind=package before kind=dependency
        kind_of = dict(self._selected_purge_pkgs_kinds())
        pkgs = self._ordered_remove_pkgs(pkgs, kind_of, remove_orphans=opts["orphans"])
        if opts["dry"]:
            self._start_purge_delete(pkgs, leftovers, opts, None, snapshot=False)
            return
        # `ask_before_delete` no longer skips confirmation/snapshot choice;
        # always `_confirm` + `_snapshot_choice` before destructive delete.
        if not pkgs and opts["trash"]:
            # Trash is recoverable; no snapshot prompt needed.
            self._confirm_delete(pkgs, leftovers, opts, snapshot=False)
            return
        if self._snapshot_requested():
            self._confirm_delete(pkgs, leftovers, opts, snapshot=True)
            return

        def choice(response):
            if response == "snapshot" and self._snapshot_capable():
                self._confirm_delete(pkgs, leftovers, opts, snapshot=True)
            elif response == "delete":
                self._confirm_delete(pkgs, leftovers, opts, snapshot=False)

        self._snapshot_choice(choice)

    def _confirm_delete(self, pkgs, leftovers, opts, snapshot):
        msg = ui_text.purge_summary(len(pkgs), len(leftovers))
        if opts["trash"] and leftovers:
            msg += "\nLeftover files + AppImages move to trash."
        if snapshot:
            msg += "\nA system snapshot is created first."
        if opts.get("orphans"):
            msg += "\nRemove orphaned distro packages + Flatpak unused runtimes (flatpak uninstall -y --unused)."
        try:
            flatpak_names = sorted(name for name in pkgs if self._flatpak_installed(name))
        except Exception:
            flatpak_names = []
        if flatpak_names:
            msg += (
                "\nFlatpak apps: flatpak uninstall -y --delete-data "
                + ", ".join(flatpak_names)
                + "; app data removed by Flatpak."
            )
            if opts.get("trash"):
                msg += "\nFlatpak uninstall is permanent; trash applies to leftovers only."
            if snapshot:
                msg += "\nSystem snapshot does not restore `flatpak uninstall --delete-data`."
        try:
            if app_config.gui_settings().get("warn_critical_packages", True):
                critical = sorted(name for name in pkgs if name in pacman.CRITICAL_PACKAGES)
                if critical:
                    msg += "\nCritical packages selected: " + ", ".join(critical)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_confirm_delete", _exc)
        def start(password):
            self._start_purge_delete(pkgs, leftovers, opts, password, snapshot)

        self._confirm(msg, lambda ok: ok and self._run_privileged(start, opts["dry"]))

    def _start_purge_delete(self, pkgs, leftovers, opts, password, snapshot):
        dry = opts["dry"]

        def target():
            rc = 0
            snapshot_journal = None
            self._purge_space_summary = ""
            if snapshot:
                with privileged(password):
                    snap_result = snapshots.create_snapshot(
                        ", ".join(pkgs) or "leftovers", manager=self._selected_snapshot_manager()
                    )
                if not snap_result:
                    self._append("Snapshot failed; nothing deleted.\n")
                    if not dry:
                        # Do not capture `password`; re-collect it for retry.
                        GLib.idle_add(
                            self._snapshot_failed,
                            lambda: self._run_privileged(
                                lambda pwd: self._start_purge_delete(pkgs, leftovers, opts, pwd, False), False
                            ),
                        )
                    return
                self._toast("Snapshot created.")
                snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))

            def progress(current, total, label=None):
                if total:
                    GLib.idle_add(self._set_progress, current / total, label)

            if pkgs:
                rc = operations.remove_packages(
                    pkgs,
                    include_system=opts["include_system"],
                    dry_run=dry,
                    yes=True,
                    remove_orphans=opts["orphans"],
                    deep=opts["deep"],
                    force_system=opts["force"],
                    sudo_password=password,
                    confirm=self._confirm_threadsafe,
                    log=self._append,
                    trash=opts["trash"],
                    should_stop=self._stop_event.is_set,
                    max_results=opts["max_results"],
                    max_depth=opts["max_depth"],
                    leftover_paths=leftovers,
                    progress=progress,
                    snapshot=snapshot_journal,
                )
            elif leftovers:
                rc = operations.delete_paths(
                    leftovers,
                    dry_run=dry,
                    trash=opts["trash"],
                    sudo_password=password,
                    owner_pkg=None,
                    confirm=self._confirm_threadsafe,
                    yes=True,
                    log=self._append,
                    progress=progress,
                    snapshot=snapshot_journal,
                )
            self._append(f"\n[exit {rc}]\n")
            if dry:
                summary = "Dry run complete" + ("" if rc == 0 else f" (exit {rc})")
                try:
                    self._toast(summary)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "progress", _exc)
                try:
                    self._notify_finished(summary)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "progress", _exc)
            if not dry and rc == 0:
                deleted = [str(p) for p in leftovers] + list(pkgs)
                GLib.idle_add(self._purge_clear_deleted, deleted)

        self._launch(target)

    # ---------- Installed page ----------

    def _build_installed_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)
        try:
            from . import os_detect as _os_detect

            pm = _os_detect.detect_package_manager()
        except Exception:
            pm = "unknown"
        try:
            flatpak_available = flatpak.available()
        except Exception:
            flatpak_available = False
        # C21: multi-distro Installed page (not pacman-only).
        native_supported = pm in ("pacman", "apt", "dnf", "yum", "zypper", "apk")
        self._installed_pacman_supported = native_supported
        if not native_supported and not flatpak_available:
            page.append(
                Adw.StatusPage(
                    title="Installed packages unavailable",
                    description="The Installed page supports native package managers and/or Flatpak.",
                )
            )
            self.installed_list = Gtk.ColumnView()
            self.installed_store = Gio.ListStore.new(InstalledRowItem)
            self.installed_search = Gtk.SearchEntry()
            self._installed_supported = False
            self.stack.add_titled_with_icon(
                self._scrolled_page(page), "installed", "Installed", "system-software-install-symbolic"
            )
            return
        self._installed_supported = True

        title = Gtk.Label(label="Installed")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label="Scan installed distro packages and Flatpak apps. Select and add to Purge tab.")
        desc.set_halign(Gtk.Align.START)
        page.append(desc)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button("Scan installed", self._on_installed_scan)
        self.installed_scan_btn = scan_btn
        top.append(scan_btn)

        self.installed_search = Gtk.SearchEntry()
        self.installed_search.set_placeholder_text("Filter by name")
        self.installed_search.connect("changed", lambda *_: self._installed_filter_changed())
        top.append(self.installed_search)

        add_btn = Gtk.Button(label="Add selected to Purge")
        add_btn.connect("clicked", self._on_installed_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_installed_btn = Gtk.Button(label="Clear results")
        clear_installed_btn.connect("clicked", self._clear_installed_results)
        top.append(clear_installed_btn)

        self.installed_select_all_btn = Gtk.Button(label="Select all")
        self.installed_select_all_btn.connect("clicked", self._installed_select_toggle)
        top.append(self.installed_select_all_btn)
        page.append(top)

        self.installed_progress_bar = Gtk.ProgressBar()
        self.installed_progress_bar.set_visible(False)
        self.installed_progress_bar.set_show_text(False)
        page.append(self.installed_progress_bar)

        self.installed_status = Gtk.Label(label="")
        self.installed_status.set_halign(Gtk.Align.START)
        page.append(self.installed_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.installed_scroll = scroll
        self.installed_list = Gtk.ColumnView()
        scroll.set_child(self.installed_list)
        self.installed_empty = Adw.StatusPage(
            title="No packages scanned",
            description="Scan installed packages to review them here.",
        )
        self.installed_empty_page = self.installed_empty
        self.installed_empty_state = self.installed_empty
        self.installed_stack = Gtk.Stack()
        self.installed_stack.add_named(scroll, "list")
        self.installed_stack.add_named(self.installed_empty, "empty")
        self.installed_stack.set_visible_child_name("empty")
        page.append(self.installed_stack)

        self.stack.add_titled_with_icon(
            self._scrolled_page(page), "installed", "Installed", "system-software-install-symbolic"
        )

    def _setup_installed_list(self):
        # filter + sort
        self.installed_filter = Gtk.CustomFilter.new(self._installed_filter_func)
        self.installed_sorter = self.installed_list.get_sorter()

        def _save_installed_scroll(*_a):
            adj = self.installed_scroll.get_vadjustment()
            self._installed_scroll_pos = adj.get_value()
            GLib.idle_add(self._restore_installed_scroll)

        self.installed_sorter.connect("changed", _save_installed_scroll)
        self._reason_mode = "all"
        self._group_mode = "all"
        self._applying_installed_cycle = False
        self.installed_sorter.connect("changed", self._cycle_reason_group)

        self.installed_filter_model = Gtk.FilterListModel.new(self.installed_store, self.installed_filter)
        self.installed_sort_model = Gtk.SortListModel.new(self.installed_filter_model, self.installed_sorter)
        self.installed_list.set_model(Gtk.NoSelection.new(self.installed_sort_model))

        # columns
        # checkbox column (sortable by selected)
        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._installed_cb_setup)
        cb_factory.connect("bind", self._installed_cb_bind)
        cb_factory.connect("unbind", self._installed_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new("Selected", cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.installed_list.append_column(cb_col)

        def make_col(title, prop, sortable=True):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._installed_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._installed_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            if sortable:
                e = Gtk.PropertyExpression.new(InstalledRowItem, None, prop)
                s = Gtk.StringSorter.new(e)
                col.set_sorter(s)
            return col

        # Name column: app icon + name
        name_factory = Gtk.SignalListItemFactory()
        name_factory.connect("setup", self._installed_name_setup)
        name_factory.connect("bind", self._installed_name_bind)
        name_col = Gtk.ColumnViewColumn.new("Name", name_factory)
        name_col.set_resizable(True)
        name_col.set_sorter(Gtk.StringSorter.new(Gtk.PropertyExpression.new(InstalledRowItem, None, "name")))
        self.installed_list.append_column(name_col)

        for title, prop in [
            ("Version", "version"),
            ("Install Date", "install_date"),
            ("Reason", "reason"),
            ("System crucial", "system"),
            ("Group", "group"),
        ]:
            col = make_col(title, prop)
            if prop == "reason":
                self._reason_col = col
                self._reason_sorter = Gtk.CustomSorter.new(self._installed_reason_cmp)
                col.set_sorter(self._reason_sorter)
            elif prop == "group":
                self._group_col = col
                self._group_sorter = Gtk.CustomSorter.new(self._installed_group_cmp)
                col.set_sorter(self._group_sorter)
            self.installed_list.append_column(col)

        # Orphan column: show Yes/No, sort orphans first
        orphan_factory = Gtk.SignalListItemFactory()
        orphan_factory.connect("setup", self._installed_text_setup)
        orphan_factory.connect("bind", self._installed_orphan_bind)
        orphan_col = Gtk.ColumnViewColumn.new("Orphan", orphan_factory)
        orphan_col.set_resizable(True)

        def _orphan_cmp(a, b, _=None):
            ka = 0 if getattr(a, "is_orphan", False) else 1
            kb = 0 if getattr(b, "is_orphan", False) else 1
            return (ka > kb) - (ka < kb)

        orphan_col.set_sorter(Gtk.CustomSorter.new(_orphan_cmp))
        self.installed_list.append_column(orphan_col)

        for col in self.installed_list.get_columns():
            title = col.get_title()
            if title in ("Name", "Path", "Source"):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == "Selected":
                col.set_resizable(True)
            if title == "Orphan":
                # original behavior: orphans first; click header to flip
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)

        self.installed_list.connect("activate", lambda *a: None)

    def _installed_filter_func(self, item):
        q = self.installed_search.get_text().strip().lower() if hasattr(self, "installed_search") else ""
        if not q:
            return True
        return q in item.name.lower()

    def _installed_filter_changed(self):
        if hasattr(self, "installed_filter"):
            self.installed_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "installed_status"):
            total = self.installed_store.get_n_items()
            filtered = self.installed_sort_model.get_n_items() if hasattr(self, "installed_sort_model") else total
            orphans = sum(1 for i in range(total) if self.installed_store.get_item(i).is_orphan)
            query = self.installed_search.get_text().strip() if hasattr(self, "installed_search") else ""
            if query:
                self.installed_status.set_text(
                    ui_text.found_line(
                        filtered, ui_text.PACKAGE, extra=orphans, shown_of_total=(filtered, total), verb="shown"
                    )
                )
            else:
                self.installed_status.set_text(ui_text.found_line(total, ui_text.PACKAGE, extra=orphans))

    def _installed_setup(self, factory, list_item):
        # not used for text columns? We'll use per-column setups instead.
        pass

    def _installed_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _installed_name_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        img = Gtk.Image()
        px = self.PKG_ICON_SIZE
        img.set_pixel_size(px)
        img.set_size_request(px, px)
        img.set_hexpand(False)
        img.set_vexpand(False)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(img)
        box.append(label)
        list_item.set_child(box)
        list_item.pkg_icon = img
        list_item.pkg_label = label

    def _installed_name_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.pkg_label
        img = list_item.pkg_icon
        name = "" if item is None else str(getattr(item, "name", "") or "")
        text = name
        label.set_text(text)
        label.set_tooltip_text(text)
        ptype = "" if item is None else str(getattr(item, "package_type", "") or "")
        explicit = "" if item is None else str(getattr(item, "icon", "") or "")
        src = "" if item is None else str(getattr(item, "source_path", "") or "")
        try:
            img.set_pixel_size(self.PKG_ICON_SIZE)
            img.set_size_request(self.PKG_ICON_SIZE, self.PKG_ICON_SIZE)
            resolved = explicit or self._resolve_package_icon(name, ptype, src or None, include_owned=False)
            # clear previous (cells are recycled)
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_installed_name_bind", _exc)
            if resolved:
                self._set_image_icon(img, resolved, self.PKG_ICON_SIZE)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_installed_name_bind", _exc)
    def _installed_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        raw = getattr(item, prop)
        raw_str = "" if raw is None else str(raw)
        if raw_str.strip():
            text = raw_str
        elif prop == "install_date":
            text = "Not available"
        else:
            text = ""
        label.set_text(text)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(text)

    def _installed_reason_key(self, item):
        """Stable, useful Reason ordering (not just raw ascending/descending text)."""
        package_type = (getattr(item, "package_type", "") or "").strip().lower()
        reason = (getattr(item, "reason", "") or "").strip().lower()
        name = (getattr(item, "name", "") or "").lower()
        is_orphan = bool(getattr(item, "is_orphan", False))
        if package_type == "flatpak" or reason == "flatpak":
            category = 2
        elif is_orphan or "orphan" in reason:
            category = 4
        elif "explicit" in reason or reason in ("explicitly installed", "user", "manual"):
            category = 0
        elif "dependency" in reason or reason in ("installed as a dependency", "dependency"):
            category = 1
        elif not reason:
            category = 3
        else:
            category = 3
        return (category, reason, name)

    def _reason_label(self, item):
        reason = (getattr(item, "reason", "") or "").strip()
        if getattr(item, "package_type", "") == "flatpak":
            return "Flatpak"
        if getattr(item, "is_orphan", False) or "orphan" in reason.lower():
            return "Orphaned"
        return reason or "Unknown"

    def _reason_modes(self):
        labels = sorted({self._reason_label(i) for i in self.installed_store}, key=str.casefold)
        return ["all", *labels]

    def _reason_order_key(self, item):
        base = self._installed_reason_key(item)
        name = (getattr(item, "name", "") or "").casefold()
        if self._reason_mode == "all":
            return (0, base, name)
        wanted = self._reason_mode.casefold()
        return (0 if self._reason_label(item).casefold() == wanted else 1, base, name)

    def _installed_reason_cmp(self, a, b, _=None):
        ka = self._reason_order_key(a)
        kb = self._reason_order_key(b)
        return (ka > kb) - (ka < kb)

    def _installed_group_key(self, item):
        """Group ordering: grouped values together, empties last; Reason/name tiebreak."""
        group = (getattr(item, "group", "") or "").strip()
        name = (getattr(item, "name", "") or "").casefold()
        return (not bool(group), group.casefold(), group, self._installed_reason_key(item), name)

    def _group_label(self, item):
        return (getattr(item, "group", "") or "").strip() or "Ungrouped"

    def _group_modes(self):
        labels = sorted({self._group_label(i) for i in self.installed_store}, key=str.casefold)
        return ["all", *labels]

    def _group_order_key(self, item):
        base = self._installed_group_key(item)
        if self._group_mode == "all":
            return (0, base)
        wanted = self._group_mode.casefold()
        return (0 if self._group_label(item).casefold() == wanted else 1, base)

    def _installed_group_cmp(self, a, b, _=None):
        ka = self._group_order_key(a)
        kb = self._group_order_key(b)
        return (ka > kb) - (ka < kb)

    def _cycle_reason_group(self, sorter, *_args):
        if self._applying_installed_cycle:
            return
        col = sorter.get_primary_sort_column() if hasattr(sorter, "get_primary_sort_column") else None
        if col is None:
            return
        # Reason/Group cycling is label cycling, not Gtk.SortType ASCENDING/DESCENDING.
        # Reset native sort order so custom comparator fully controls ordering.
        self._applying_installed_cycle = True
        try:
            if col == getattr(self, "_reason_col", None):
                modes = self._reason_modes()
                idx = modes.index(self._reason_mode) if self._reason_mode in modes else -1
                self._reason_mode = modes[(idx + 1) % len(modes)]
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)
                self._reason_sorter.changed(Gtk.SorterChange.DIFFERENT)
            elif col == getattr(self, "_group_col", None):
                modes = self._group_modes()
                idx = modes.index(self._group_mode) if self._group_mode in modes else -1
                self._group_mode = modes[(idx + 1) % len(modes)]
                self.installed_list.sort_by_column(col, Gtk.SortType.ASCENDING)
                self._group_sorter.changed(Gtk.SorterChange.DIFFERENT)
        finally:
            self._applying_installed_cycle = False

    def _installed_orphan_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text("Yes" if item.is_orphan else "No")
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(
            "Orphan: installed as a dependency, nothing requires it now"
            if item.is_orphan
            else "Required by other packages or explicitly installed"
        )

    def _installed_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _installed_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {item.name}"])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._installed_toggle, list_item)
            list_item._connected = True

    def _installed_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _installed_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._installed_update_select_button()

    def _installed_select_all(self, value):
        for i in range(self.installed_store.get_n_items()):
            self.installed_store.get_item(i).selected = value
        self._installed_update_select_button()

    def _installed_select_toggle(self, *_args):
        if self._installed_any_selected():
            self._installed_select_all(False)
        else:
            self._installed_select_all(True)

    def _installed_any_selected(self):
        return any(self.installed_store.get_item(i).selected for i in range(self.installed_store.get_n_items()))

    def _installed_update_select_button(self):
        btn = getattr(self, "installed_select_all_btn", None)
        if btn is None:
            return
        btn.set_label("Deselect selected" if self._installed_any_selected() else "Select all")

    def _on_installed_scan(self, *_args):
        if self.running:
            return
        # re-query `flatpak info`/`flatpak list` live
        self._clear_flatpak_cache()

        def target():
            details = []
            if getattr(self, "_installed_pacman_supported", False):
                try:
                    details.extend(pacman.installed_details(should_stop=self._stop_event.is_set))
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "target", _exc)
            # Flatpak apps reuse same Installed -> Purge workflow; app-id is name.
            try:
                details.extend(flatpak.installed_details(should_stop=self._stop_event.is_set))
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "target", _exc)
            try:
                orphans = set(pacman.orphans())
            except Exception:
                orphans = set()
            GLib.idle_add(self._installed_populate, details, self._stop_event.is_set(), orphans)

        self._launch(target, self.installed_scan_btn)

    def _installed_populate(self, details, cancelled=False, orphans=None):
        orphan_names = set(orphans or [])
        _items = []
        for d in details:
            it = InstalledRowItem()
            it.selected = False
            it.name = d["name"]
            it.version = d.get("version", "")
            raw_date = d.get("install_date", "")
            parts = raw_date.split()
            it.install_date = " ".join(parts[1:4]) if len(parts) >= 4 else raw_date
            it.reason = d.get("reason", "")
            it.system = "Yes" if d.get("system_crucial") else "No"
            it.group = d.get("groups", d.get("group", ""))
            it.is_orphan = d["name"] in orphan_names and d.get("package_type", "") != "flatpak"
            it.package_type = d.get("package_type", "")
            _items.append(it)
        self.installed_store.splice(0, self.installed_store.get_n_items(), _items)
        n = self.installed_store.get_n_items()
        if cancelled:
            self.installed_status.set_text(ui_text.scan_cancelled(n, ui_text.PACKAGE))
        else:
            self.installed_status.set_text(ui_text.found_line(n, ui_text.PACKAGE))
        self._installed_update_select_button()
        self._update_empty_state("installed")
        self._installed_filter_changed()

    def _on_installed_add_selected(self, *_args):
        names = []
        selected_types = {}
        for i in range(self.installed_store.get_n_items()):
            it = self.installed_store.get_item(i)
            if it.selected:
                names.append(it.name)
                selected_types[it.name] = getattr(it, "package_type", "")
        if not names:
            self._toast("No packages selected.")
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        existing_entry = set(self._split(self._entry_text(self.purge_entry)))
        added = []
        for name in names:
            if name in existing_values or name in existing_entry:
                continue
            # Flatpak scanning reuses Purge scan/routing; no direct flatpak uninstall.
            try:
                is_flatpak = selected_types.get(name) == "flatpak" or self._flatpak_installed(name)
            except Exception:
                is_flatpak = selected_types.get(name) == "flatpak"
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.package_type = "flatpak" if is_flatpak else ""
            pr.label = f"{ui_text.TAG_FLATPAK} {name}" if is_flatpak else f"{ui_text.TAG_PACKAGE} {name}"
            pr.value = name
            pr.tooltip = (
                f"Flatpak app to remove: flatpak uninstall -y --delete-data {name}"
                if is_flatpak
                else "Selected package to remove."
            )
            self.purge_store.append(pr)
            existing_values.add(name)
            existing_entry.add(name)
            added.append(name)
        if added:
            # purge_store is the single source; no purge_entry merge
            self.stack.set_visible_child_name("purge")
            self._toast(
                ui_text.sentence(f"Added {ui_text.count(len(added), ui_text.PACKAGE)} to {ui_text.PURGE_TAB} tab")
            )
        else:
            self._toast("Selected packages already in Purge tab.")
        for i in range(self.installed_store.get_n_items()):
            self.installed_store.get_item(i).selected = False
        self._installed_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()

    # ---------- AppImage page ----------

    def _build_appimage_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label="AppImages")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(label="Scan for AppImage files. Select and add to Purge tab.")
        desc.set_halign(Gtk.Align.START)
        page.append(desc)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button("Scan AppImages", self._on_appimage_scan)
        self.appimage_scan_btn = scan_btn
        top.append(scan_btn)

        self.appimage_search = Gtk.SearchEntry()
        self.appimage_search.set_placeholder_text("Filter by name")
        self.appimage_search.connect("changed", lambda *_: self._appimage_filter_changed())
        top.append(self.appimage_search)

        add_btn = Gtk.Button(label="Add selected to Purge")
        add_btn.connect("clicked", self._on_appimage_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_appimage_btn = Gtk.Button(label="Clear results")
        clear_appimage_btn.connect("clicked", self._clear_appimage_results)
        top.append(clear_appimage_btn)

        self.appimage_select_all_btn = Gtk.Button(label="Select all")
        self.appimage_select_all_btn.connect("clicked", self._appimage_select_toggle)
        top.append(self.appimage_select_all_btn)
        page.append(top)

        self.appimage_progress_bar = Gtk.ProgressBar()
        self.appimage_progress_bar.set_visible(False)
        self.appimage_progress_bar.set_show_text(False)
        page.append(self.appimage_progress_bar)

        self.appimage_status = Gtk.Label(label="")
        self.appimage_status.set_halign(Gtk.Align.START)
        page.append(self.appimage_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.appimage_scroll = scroll
        self.appimage_list = Gtk.ColumnView()
        scroll.set_child(self.appimage_list)

        self.appimage_empty = Adw.StatusPage(
            title="No AppImages found",
            description="Scan for AppImage files to review them.",
        )
        self.appimage_empty_page = self.appimage_empty
        self.appimage_empty_state = self.appimage_empty
        self.appimage_stack = Gtk.Stack()
        self.appimage_stack.add_named(scroll, "list")
        self.appimage_stack.add_named(self.appimage_empty, "empty")
        self.appimage_stack.set_visible_child_name("empty")
        page.append(self.appimage_stack)

        self.stack.add_titled_with_icon(
            self._scrolled_page(page), "appimage", "AppImages", "application-x-executable-symbolic"
        )

    def _build_leftovers_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label="Leftovers")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(
            label="Scan for leftover files of packages or AppImages no longer installed. Select and add to Purge tab."
        )
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Buttons at top, same layout logic as other tabs
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scan_btn = self._make_scan_button("Scan leftovers", self._on_leftovers_scan)
        self.leftovers_scan_btn = scan_btn
        top.append(scan_btn)

        self.leftovers_search = Gtk.SearchEntry()
        self.leftovers_search.set_placeholder_text("Filter by source or path")
        self.leftovers_search.connect("changed", lambda *_: self._leftovers_filter_changed())
        top.append(self.leftovers_search)

        add_btn = Gtk.Button(label="Add selected to Purge")
        add_btn.connect("clicked", self._on_leftovers_add_selected)
        self._set_button_icon(add_btn, "list-add-symbolic")
        top.append(add_btn)

        clear_leftovers_btn = Gtk.Button(label="Clear results")
        clear_leftovers_btn.connect("clicked", self._clear_leftovers_results)
        top.append(clear_leftovers_btn)

        self.leftovers_select_all_btn = Gtk.Button(label="Select all")
        self.leftovers_select_all_btn.connect("clicked", self._leftovers_select_toggle)
        top.append(self.leftovers_select_all_btn)
        page.append(top)

        # Collapsible Options (Adwaita ExpanderRow)
        options = Adw.ExpanderRow(title="Options")
        self._add_switch(options, "leftovers_user_only", "User only", "Limit to user roots")
        self._add_switch(options, "leftovers_deep", "Deep search", "Search more thoroughly")
        self._wire_deep_switch(self.leftovers_deep, "leftovers")
        self._add_switch(options, "leftovers_unknown", "Show unknown", "Also show unmatched entries")
        self._add_switch(
            options,
            "leftovers_dead_desktop",
            "Find dead .desktop files",
            "Find launchers with unavailable executables or broken symlinks",
        )
        self._add_switch(
            options,
            "leftovers_orphans",
            "Scan orphans",
            "Also list orphaned packages (installed as dependencies, nothing requires them)",
            active=True,
        )
        options_group = Adw.PreferencesGroup()
        options_group.add(options)
        self._set_expander_arrow(options)
        page.append(options_group)

        self.leftovers_progress_bar = Gtk.ProgressBar()
        self.leftovers_progress_bar.set_visible(False)
        self.leftovers_progress_bar.set_show_text(False)
        page.append(self.leftovers_progress_bar)

        self.leftovers_status = Gtk.Label(label="")
        self.leftovers_status.set_halign(Gtk.Align.START)
        page.append(self.leftovers_status)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.leftovers_scroll = scroll
        self.leftovers_list = Gtk.ColumnView()
        scroll.set_child(self.leftovers_list)

        self.leftovers_empty = Adw.StatusPage(
            title="No leftovers found",
            description="Scan for leftover files to review them.",
        )
        self.leftovers_empty_page = self.leftovers_empty
        self.leftovers_empty_state = self.leftovers_empty
        self.leftovers_stack = Gtk.Stack()
        self.leftovers_stack.add_named(scroll, "list")
        self.leftovers_stack.add_named(self.leftovers_empty, "empty")
        self.leftovers_stack.set_visible_child_name("empty")
        page.append(self.leftovers_stack)

        self.stack.add_titled_with_icon(self._scrolled_page(page), "leftovers", "Leftovers", "edit-find-symbolic")

    def _build_recovery_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)

        title = Gtk.Label(label="Recovery")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)

        desc = Gtk.Label(
            label="Restore files deleted by Package Purger, either from the deletion journal or from a system snapshot."
        )
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        # Buttons at top, same layout logic as other tabs
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.recovery_refresh_btn = Gtk.Button(label="Refresh")
        self.recovery_refresh_btn.connect("clicked", self._on_recovery_refresh)
        top.append(self.recovery_refresh_btn)

        self.recovery_restore_btn = Gtk.Button(label="Restore selected")
        self.recovery_restore_btn.set_sensitive(False)
        self.recovery_restore_btn.connect("clicked", self._on_recovery_restore_selected)
        top.append(self.recovery_restore_btn)

        self.recovery_restore_all_btn = Gtk.Button(label="Restore all")
        self.recovery_restore_all_btn.set_sensitive(False)
        self.recovery_restore_all_btn.connect("clicked", self._on_recovery_restore_all)
        top.append(self.recovery_restore_all_btn)

        self.recovery_preview_btn = Gtk.Button(label="Dry-run preview")
        self.recovery_preview_btn.set_sensitive(False)
        self.recovery_preview_btn.connect("clicked", self._on_recovery_preview_selected)
        top.append(self.recovery_preview_btn)

        self.recovery_capability = Gtk.Label(label="")
        self.recovery_capability.set_halign(Gtk.Align.START)
        self.recovery_capability.set_wrap(True)
        self.recovery_capability.add_css_class("caption")

        self.recovery_cancel_btn = Gtk.Button(label="Cancel")
        self.recovery_cancel_btn.set_sensitive(False)
        self.recovery_cancel_btn.connect("clicked", self._on_recovery_cancel)
        top.append(self.recovery_cancel_btn)

        self.recovery_copy_btn = Gtk.Button(label="Copy paths")
        self.recovery_copy_btn.set_sensitive(False)
        self.recovery_copy_btn.connect("clicked", self._on_recovery_copy_paths)
        top.append(self.recovery_copy_btn)

        page.append(top)
        page.append(self.recovery_capability)

        # search/filter
        recovery_search = Gtk.SearchEntry(placeholder_text="Filter recovery")
        recovery_search.connect("search-changed", self._on_recovery_filter_changed)
        page.append(recovery_search)

        # Journal entries list
        self.recovery_store = Gio.ListStore.new(RecoveryEntryItem)
        self.recovery_filter = Gtk.CustomFilter.new(self._recovery_filter_func)
        self.recovery_sort_model = Gtk.SortListModel.new(
            Gtk.FilterListModel.new(self.recovery_store, self.recovery_filter),
            None,
        )

        entries_scroll = Gtk.ScrolledWindow()
        entries_scroll.set_vexpand(True)
        entries_scroll.set_min_content_height(200)
        self.recovery_entries = Gtk.ColumnView()
        entries_scroll.set_child(self.recovery_entries)

        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._recovery_cb_setup)
        cb_factory.connect("bind", self._recovery_cb_bind)
        cb_col = Gtk.ColumnViewColumn.new("Entry", cb_factory)
        cb_col.set_expand(True)
        self.recovery_entries.append_column(cb_col)
        self.recovery_selection = Gtk.SingleSelection.new(self.recovery_sort_model)
        self.recovery_selection.connect("notify::selected", self._on_recovery_entry_selected)
        self.recovery_entries.set_model(self.recovery_selection)
        page.append(entries_scroll)

        # Paths for selected entry
        self.recovery_paths_store = Gio.ListStore.new(RecoveryPathItem)
        self.recovery_paths_list = Gtk.ColumnView()
        paths_scroll = Gtk.ScrolledWindow()
        paths_scroll.set_vexpand(True)
        paths_scroll.set_min_content_height(150)
        paths_scroll.set_child(self.recovery_paths_list)

        p_factory = Gtk.SignalListItemFactory()
        p_factory.connect("setup", self._recovery_paths_cb_setup)
        p_factory.connect("bind", self._recovery_paths_cb_bind)
        p_col = Gtk.ColumnViewColumn.new("Path", p_factory)
        p_col.set_expand(True)
        self.recovery_paths_list.append_column(p_col)
        r_factory = Gtk.SignalListItemFactory()
        r_factory.connect("setup", self._recovery_restorable_cb_setup)
        r_factory.connect("bind", self._recovery_restorable_cb_bind)
        r_col = Gtk.ColumnViewColumn.new("Restorable", r_factory)
        self.recovery_paths_list.append_column(r_col)
        self.recovery_paths_list.set_model(Gtk.NoSelection.new(self.recovery_paths_store))
        page.append(paths_scroll)

        self.recovery_progress_bar = Gtk.ProgressBar()
        self.recovery_progress_bar.set_visible(False)
        self.recovery_progress_bar.set_show_text(False)
        page.append(self.recovery_progress_bar)

        self.recovery_status = Gtk.Label(label="No deletion history.")
        self.recovery_status.set_halign(Gtk.Align.START)
        page.append(self.recovery_status)

        self.recovery_empty = Adw.StatusPage(
            title="No deletion history",
            description="Delete files first, then restore them here.",
        )
        self.recovery_stack = Gtk.Stack()
        self.recovery_stack.add_named(page, "list")
        self.recovery_stack.add_named(self.recovery_empty, "empty")
        self.recovery_stack.set_visible_child_name("empty")

        self.stack.add_titled_with_icon(
            self._scrolled_page(self.recovery_stack), "recovery", "Recovery", "document-revert-symbolic"
        )

        self._recovery_selected_entry = None
        self._refresh_recovery()

    def _entry_item_from_journal(self, e: dict) -> RecoveryEntryItem:
        item = RecoveryEntryItem()
        item.timestamp = e.get("timestamp", "")
        item.mode = e.get("mode", "permanent")
        item.packages = ", ".join(e.get("packages", [])) or "-"
        snapshot = e.get("snapshot") or {}
        if snapshot.get("id"):
            item.snapshot = f"{snapshot.get('manager', '')} {snapshot.get('id', '')}"
        else:
            item.snapshot = "No snapshot"
        item.path_count = len(e.get("paths", []))
        item.entry_data = e
        return item

    def _path_item_from_info(self, info: dict, e: dict | None = None) -> RecoveryPathItem:
        item = RecoveryPathItem()
        item.path = info.get("path", "")
        item.kind = info.get("kind", "file")
        item.size = info.get("size", 0)
        item.selected = True
        item.restorable = self._restorable(e or {}, info)
        return item

    def _refresh_recovery(self):
        # only deletion entries are recoverable; skip restore / remove-package
        # journal records (they carry no paths and render as empty rows)
        entries = [e for e in journal.read_entries() if e.get("action", "delete") == "delete"]
        self.recovery_store.remove_all()
        for e in entries:
            self.recovery_store.append(self._entry_item_from_journal(e))
        n = len(entries)
        if n == 0:
            self.recovery_stack.set_visible_child_name("empty")
            self.recovery_status.set_text("No deletion history.")
        else:
            self.recovery_stack.set_visible_child_name("list")
            self.recovery_status.set_text(ui_text.sentence(ui_text.count(n, "deletion entry")))
        self.recovery_paths_store.remove_all()
        self._apply_recovery_sensitivity(self._recovery_selected_entry)
        self._update_recovery_capability()

    def _recovery_filter_func(self, item):
        q = (getattr(self, "_recovery_filter_query", "") or "").strip().lower()
        if not q:
            return True
        try:
            hay = " ".join(
                [
                    getattr(item, "timestamp", ""),
                    getattr(item, "mode", ""),
                    getattr(item, "packages", ""),
                    getattr(item, "snapshot", ""),
                ]
            ).lower()
            return q in hay
        except Exception:
            return True

    def _recovery_cb_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(8)
        box.set_margin_end(8)
        list_item.set_child(box)
        list_item.box = box

    def _recovery_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        box = list_item.box
        # GTK4: no Gtk.Box.get_children(); clear via get_first_child
        while box.get_first_child() is not None:
            box.remove(box.get_first_child())
        top = Gtk.Label(label=f"{item.timestamp}  [{item.mode}]  {item.packages}")
        top.set_halign(Gtk.Align.START)
        top.set_xalign(0.0)
        bottom = Gtk.Label(label=f"snapshot: {item.snapshot}   paths: {item.path_count}")
        bottom.set_halign(Gtk.Align.START)
        bottom.set_xalign(0.0)
        bottom.add_css_class("caption")
        box.append(top)
        box.append(bottom)

    def _recovery_paths_cb_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cb = Gtk.CheckButton()
        cb.connect("toggled", self._on_recovery_path_toggled)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        box.append(cb)
        box.append(label)
        list_item.set_child(box)
        self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))

    def _recovery_paths_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        box = list_item.get_child()
        cb = box.get_first_child()
        label = cb.get_next_sibling()
        if cb is not None:
            cb.set_active(bool(item.selected))
            cb._item = item
        if label is not None:
            label.set_text(f"{item.path}  ({item.kind}, {item.size} B)")

    def _on_recovery_path_toggled(self, cb):
        try:
            cb.get_parent().get_parent()  # noop
            item = getattr(cb, "_item", None)
            if item is not None:
                item.selected = bool(cb.get_active())
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_recovery_path_toggled", _exc)
    def _recovery_restorable_cb_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        list_item.set_child(label)

    def _recovery_restorable_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        list_item.get_child().set_text(item.restorable or "")

    def _on_recovery_refresh(self, *_args):
        self._refresh_recovery()

    def _restorable(self, e: dict, info: dict) -> str:
        """Per-path restorability preview. No-raise; informational."""
        p = info.get("path", "")
        try:
            tp = Path(p)
            if paths.is_protected(tp):
                return "protected"
            if not paths.is_within_allowed(tp, paths.all_roots(True)):
                return "outside-allowed"
            if not app_config.gui_settings().get("restore_system_paths", False) and not self._is_user_path(tp):
                return "not-in-scope(system)"
            exists = os.path.lexists(p)
            snap = e.get("snapshot") or {}
            if snap.get("id"):
                try:
                    snap_obj = snapshots.Snapshot(
                        manager=snap.get("manager", ""),
                        id=snap.get("id", ""),
                        timestamp=snap.get("timestamp", ""),
                        config=snap.get("config"),
                        root=snap.get("root"),
                        base=snap.get("base", "/"),
                        includes_home=bool(snap.get("includes_home", False)),
                    )
                    root = snapshots.snapshot_root(snap_obj)
                    if root is None:
                        return "snapshot-root-unavailable"
                    base = Path(snapshots.snapshot_base(snap_obj))
                    src = snapshots._locate_source(Path(root), base, tp.resolve())
                    if src is None:
                        return "not-in-snapshot"
                except Exception:
                    return "not-in-snapshot"
            elif e.get("mode") == "trash":
                try:
                    if (
                        trash.find_trashed(
                            p,
                            location=((e.get("trash") or {}).get("location")),
                            op_id=((e.get("trash") or {}).get("op_id")),
                            kind=((e.get("trash") or {}).get("kind")),
                        )
                        is None
                    ):
                        return "trash-missing"
                except Exception:
                    return "trash-missing"
            else:
                return "no-snapshot"
            return "exists->overwrite" if exists else "will-restore"
        except Exception:
            return "unknown"

    def _is_user_path(self, p) -> bool:
        try:
            return paths.is_user_root(Path(str(p)))
        except Exception:
            return False

    def _restore_overwrite_policy(self) -> str:
        try:
            v = app_config.gui_settings().get("restore_overwrite", "ask")
            return v if v in ("ask", "never", "always") else "ask"
        except Exception:
            return "ask"

    def _restore_replace_policy(self) -> bool:
        # C20 + UX: only `always` overwrites silently; `ask`/`never` no.
        return self._restore_overwrite_policy() == "always"

    def _restore_paths_for_entry(self, e) -> list[str]:
        paths = [p["path"] for p in e.get("paths", [])]
        # per-path selection in recovery_paths_store (for the selected entry)
        try:
            if self._recovery_selected_entry is not None and self._recovery_selected_entry.entry_data is e:
                chosen = {it.path for it in self.recovery_paths_store if it.selected}
                # P1-G1: empty per-path selection restores NOTHING, not everything.
                paths = [p for p in paths if p in chosen]
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_paths_for_entry", _exc)
        # C20: honor persisted restore_system_paths; default user-paths only.
        if not app_config.gui_settings().get("restore_system_paths", False):
            paths = [p for p in paths if self._is_user_path(p)]
        return paths

    def _restore_entry(self, e, dry_run: bool = False) -> None:
        snapshot = e.get("snapshot") or {}
        paths = self._restore_paths_for_entry(e)
        policy = self._restore_overwrite_policy()
        replace = policy == "always"
        mode = e.get("mode", "permanent")
        if not paths:
            self._append("Nothing to restore (no paths in scope).\n")
            return
        try:
            GLib.idle_add(self.recovery_progress_bar.set_visible, True)
            GLib.idle_add(self.recovery_progress_bar.pulse)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        if snapshot and snapshot.get("id"):
            # snapshot restore takes precedence (C17/C20)
            snap_obj = snapshots.Snapshot(
                manager=snapshot.get("manager", ""),
                id=snapshot.get("id", ""),
                timestamp=snapshot.get("timestamp", ""),
                config=snapshot.get("config"),
                root=snapshot.get("root"),
                base=snapshot.get("base", "/") or "/",
                includes_home=bool(snapshot.get("includes_home", False)),
            )
            results = []
            for p in paths:
                if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                    break
                if policy == "ask" and os.path.lexists(p) and not dry_run:
                    replace_p = self._confirm_threadsafe(f"Overwrite existing {p}?")
                else:
                    replace_p = replace
                r = snapshots.restore_paths(
                    snap_obj, [p], dry_run=dry_run, replace=replace_p,
                    should_stop=lambda: (
                        (getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set())
                        or (getattr(self, "_stop_event", None) is not None and self._stop_event.is_set())
                    ),
                )
                results.extend(r)
        elif mode == "trash":
            # C20: restore from trash (journal trash entries, snapshot=null)
            results = []
            for p in paths:
                if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                    break
                if policy == "ask" and os.path.lexists(p) and not dry_run:
                    replace_p = self._confirm_threadsafe(f"Overwrite existing {p}?")
                else:
                    replace_p = replace
                ok, msg = trash.restore_trashed(
                    p, replace=replace_p, dry_run=dry_run,
                    should_stop=lambda: (
                        (getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set())
                        or (getattr(self, "_stop_event", None) is not None and self._stop_event.is_set())
                    ),
                )
                results.append((p, ok, msg))
        else:
            results = [(p, False, "No snapshot recorded.") for p in paths]
        for p, ok, msg in results:
            self._append(f"Restore {p}: {msg}\n")
            if getattr(self, "_restore_cancel", None) is not None and self._restore_cancel.is_set():
                break
        if not dry_run:
            try:
                src = (
                    f"snapshot {snapshot.get('manager', '')} {snapshot.get('id', '')}"
                    if snapshot.get("id")
                    else (mode if mode == "trash" else "none")
                )
                journal.record_restore(
                    src, [p for p, _, _ in results], mode, all(ok for _, ok, _ in results), "gui restore"
                )
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        if not dry_run:
            try:
                self._toast(
                    "Restore complete." if (results and all(ok for _, ok, _ in results)) else "Restore had failures."
                )
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
        try:
            GLib.idle_add(self.recovery_progress_bar.set_visible, False)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_entry", _exc)
    def _on_recovery_restore_selected(self, *_args):
        item = self._recovery_selected_entry
        if item is None:
            return
        e = item.entry_data
        n = len(self._restore_paths_for_entry(e))
        msg = f"Restore {ui_text.count(n, ui_text.PATH)} from this deletion entry?\n" + (
            "Snapshot-linked."
            if (e.get("snapshot") or {}).get("id")
            else ("From trash." if e.get("mode") == "trash" else "No snapshot; cannot restore.")
        )
        self._confirm_restore(msg, lambda: self._restore_entry(e))

    def _confirm_restore(self, msg: str, callback):
        # never restore without explicit confirmation; restore on a worker thread
        self._confirm(msg, lambda ok: ok and self._restore_async(callback))

    def _restore_async(self, callback):
        if getattr(self, "_restore_thread", None) and self._restore_thread.is_alive():
            self._toast("Restore already running.")
            return
        self._restore_cancel = threading.Event()
        try:
            self._stop_event.clear()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_async", _exc)
        try:
            self.recovery_progress_bar.set_visible(True)
            self.recovery_cancel_btn.set_sensitive(True)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restore_async", _exc)
        def worker():
            try:
                callback()
            except Exception as exc:
                self._append(f"Restore failed: {exc}\n")
            finally:

                def done():
                    try:
                        self.recovery_progress_bar.set_visible(False)
                        self.recovery_cancel_btn.set_sensitive(False)
                        self._refresh_recovery()
                    except Exception as _exc:
                        get_logger(__name__).debug("%s: %s", "done", _exc)
                    return False

                GLib.idle_add(done)

        self._restore_thread = threading.Thread(target=worker, daemon=True)
        self._restore_thread.start()

    def _on_recovery_cancel(self, *_args):
        try:
            self._restore_cancel.set()
        except (AttributeError, RuntimeError):
            pass
        try:
            self._stop_event.set()  # honor stop in any in-step operations
        except (AttributeError, RuntimeError):
            pass
        try:
            self._toast("Cancelling restore…")
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_recovery_cancel", _exc)
    def _on_recovery_restore_all(self, *_args):
        # C20 + UX: restore every (filtered) entry, after confirmation + preview.
        items = [self.recovery_store.get_item(i) for i in range(self.recovery_store.get_n_items())]
        items = [it for it in items if it is not None and self._recovery_filter_func(it)]
        n = sum(len(self._restore_paths_for_entry(it.entry_data)) for it in items)
        if not items:
            self._toast("Nothing to restore.")
            return
        msg = f"Restore all {ui_text.count(len(items), ui_text.ENTRY)} ({ui_text.count(n, ui_text.PATH)})?"
        self._confirm_restore(msg, lambda: self._restore_all(items))

    def _restore_all(self, items):
        for it in items:
            if getattr(self, "_restore_cancel", None) and self._restore_cancel.is_set():
                self._append("Restore cancelled.\n")
                break
            self._restore_entry(it.entry_data)

    def _on_recovery_preview_selected(self, *_args):
        item = self._recovery_selected_entry
        if item is None:
            return
        self._append("--- dry-run preview ---\n")
        self._restore_entry(item.entry_data, dry_run=True)
        self._append("--- end preview (no changes made) ---\n")

    def _on_recovery_filter_changed(self, entry, *_args):
        try:
            self._recovery_filter_query = entry.get_text()
            self.recovery_filter.changed(Gtk.FilterChange.DIFFERENT)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_recovery_filter_changed", _exc)
    def _update_recovery_capability(self):
        try:
            cap = snapshots.snapshot_support()
            if cap.manager_available:
                txt = (
                    f"Snapshot: {cap.manager}; fs={cap.fs_type or '?'}; "
                    f"configured={cap.configured}; privileged={cap.privileged}; "
                    f"create={'ready' if cap.create_would_succeed else 'not ready'}; "
                    f"restore={'ready' if cap.restore_ready else 'not ready'}"
                )
            else:
                txt = "No snapshot manager found (timeshift/snapper); trash + journal still recoverable."
            self.recovery_capability.set_text(txt)
        except Exception as exc:
            self.recovery_capability.set_text(f"Snapshot capability unknown: {exc}")
            self._apply_snapshot_sensitivity()
        else:
            self._apply_snapshot_sensitivity()

    def _on_recovery_copy_paths(self, *_args):
        item = self._recovery_selected_entry
        if item is None:
            return
        e = item.entry_data
        paths = [p["path"] for p in e.get("paths", [])]
        clipboard = self.get_clipboard()
        clipboard.set_text("\n".join(paths), -1)
        self._toast(ui_text.sentence(f"Copied {ui_text.count(len(paths), ui_text.PATH)}"))

    def _apply_recovery_sensitivity(self, item):
        has_entry = item is not None
        # Restore-all operates on every filtered entry, not just selection.
        try:
            any_entries = self.recovery_store.get_n_items() > 0
        except Exception:
            any_entries = has_entry
        self.recovery_restore_btn.set_sensitive(has_entry)
        self.recovery_restore_all_btn.set_sensitive(any_entries)
        self.recovery_copy_btn.set_sensitive(has_entry)
        self.recovery_preview_btn.set_sensitive(has_entry)

    def _on_recovery_entry_selected(self, selection, *args):
        model = selection.get_model()
        pos = selection.get_selected()  # Gtk.SingleSelection: no get_position()
        item = model.get_item(pos) if pos != Gtk.INVALID_LIST_POSITION and pos >= 0 else None
        self._recovery_selected_entry = item
        if item is None:
            self._apply_recovery_sensitivity(None)
            self.recovery_paths_store.remove_all()
            return
        self._apply_recovery_sensitivity(item)
        self.recovery_paths_store.remove_all()
        e = item.entry_data
        for p in e.get("paths", []):
            self.recovery_paths_store.append(self._path_item_from_info(p, e))

    def _build_settings_page(self):
        """Recreated Settings tab (clean).

        Layout: header + [ vertical scrollable sidebar | independent scrollable content ].
        Two SEPARATE scroll regions. No outer app scroll wraps this page;
        body expands + inner content scroll is constrained.
        """
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(12)
        page.set_margin_end(12)
        page.set_vexpand(True)
        page.set_hexpand(True)

        title = Gtk.Label(label="Settings")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)
        desc = Gtk.Label(label="Application and system settings.")
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        self.settings_box = page
        settings = getattr(self, "gui_settings", app_config.gui_settings())

        view_stack = Gtk.Stack()
        view_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        view_stack.set_hhomogeneous(False)
        view_stack.set_vhomogeneous(False)
        view_stack.set_hexpand(True)
        view_stack.set_vexpand(True)
        self.settings_view_stack = view_stack
        self._build_preferences_pages(settings, view_stack)
        view_stack.connect("notify::visible-child-name", self._on_settings_tab_changed)
        # NOTE: MTP `_build_mtp_group` -> Remote Control inside `_build_preferences_pages`.

        # LEFT: vertical sidebar, scrolls only if groups don't fit
        switcher = Gtk.StackSidebar()
        switcher.add_css_class("settings-view-sidebar")
        settings_sidebar_css = Gtk.CssProvider()
        settings_sidebar_css.load_from_string(
            ".settings-view-sidebar.sidebar:not(separator):dir(ltr) { border-right: none; }\n"
            ".settings-view-sidebar.sidebar:not(separator):dir(rtl) { border-left: none; }"
        )
        switcher.get_style_context().add_provider(settings_sidebar_css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self._settings_sidebar_css_provider = settings_sidebar_css
        switcher.set_stack(view_stack)
        self.settings_view_switcher = switcher
        settings_search = Gtk.SearchEntry(placeholder_text="Search settings")
        settings_search.connect("search-changed", self._filter_settings)
        self.settings_search = settings_search
        sidebar = Gtk.ScrolledWindow()
        sidebar.set_child(switcher)
        sidebar.set_vexpand(True)
        sidebar.set_hexpand(False)
        sidebar.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sidebar.set_propagate_natural_height(False)
        sidebar.set_propagate_natural_width(False)

        # LEFT side menu: search box lives inside the side menu (not over it).
        sidebar_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar_panel.set_hexpand(False)
        sidebar_panel.set_vexpand(True)
        sidebar_panel.append(settings_search)  # search not full-width over side menu
        sidebar_panel.append(sidebar)

        # RIGHT: independent scrollable content
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(view_stack)
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(False)
        scroll.set_propagate_natural_width(False)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        body.set_vexpand(True)
        body.set_hexpand(True)
        body.append(sidebar_panel)
        body.append(scroll)
        page.append(body)
        self._apply_snapshot_sensitivity()

        self.stack.add_titled_with_icon(page, "settings", "Settings", "preferences-system-symbolic")
        self.settings_page = page

    def _build_system_info_group(self):
        """Build System Info group separately for embedding in Settings."""
        page = self._build_system_info_page()
        group = self.system_info_group
        try:
            page.remove(group)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_build_system_info_group", _exc)
        return group

    def _build_system_info_page(self):
        # Shared by Settings -> System Info and the explicit About dialog.
        page = Adw.PreferencesPage(title="System Info")
        try:
            info = os_detect.detect_os()
        except Exception:
            info = None

        group = Adw.PreferencesGroup(title="")
        page.add(group)
        self.system_info_group = group
        try:
            self.system_info = (
                info.to_dict() if hasattr(info, "to_dict") else (dict(info) if isinstance(info, dict) else {})
            )
        except Exception:
            self.system_info = {}
        self.system_info_data = self.system_info

        try:
            icon_name = self._resolve_distro_icon(info)
        except Exception:
            icon_name = "computer-symbolic"
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(64)
        self.distro_icon_image = img
        self.system_info_icon = img

        name = ""
        if info is not None:
            try:
                name = info.get("name") if hasattr(info, "get") else info["name"]
            except Exception:
                name = str(info)
        header_row = Adw.ActionRow(title=name or "Unknown")
        header_row.add_prefix(img)
        group.add(header_row)
        self.system_info_title_row = header_row

        rows = []
        os_release = self.system_info.get("os_release", {})
        if not isinstance(os_release, dict):
            os_release = {}
        if info is not None:
            distro_id = info.get("id") if hasattr(info, "get") else getattr(info, "id", "")
            family = info.get("family") if hasattr(info, "get") else getattr(info, "family", "")
            package_manager = (
                info.get("package_manager") if hasattr(info, "get") else getattr(info, "package_manager", "")
            )
            supported = info.get("supported") if hasattr(info, "get") else getattr(info, "supported", False)
            rows.append(("Distro ID", distro_id))
            rows.append(("Family", family))
            rows.append(("Package manager", package_manager))
            rows.append(("Package Purger support", "Yes" if supported else "No"))
            version_id = os_release.get("VERSION_ID")
            if version_id:
                rows.append(("Version ID", version_id))
        rows.append(("Kernel", platform.release()))
        rows.append(("Architecture", platform.machine()))

        snap_cap = None
        try:
            snap_cap = snapshots.snapshot_support()
            snapshot_supported = self._snapshot_capability_available(snap_cap)
        except Exception:
            snapshot_supported = False
        rows.append(("Snapshot supported", "Yes" if snapshot_supported else "No"))
        if snapshot_supported and snap_cap is not None:
            if snap_cap.manager:
                rows.append(("Snapshot manager", snap_cap.manager))
            if snap_cap.fs_snapshots:
                rows.append(("Snapshot type", snap_cap.fs_snapshots))

        for label, value in rows:
            if value is None or str(value).strip() == "":
                continue
            r = Adw.ActionRow(title=label)
            r.set_subtitle(str(value))
            group.add(r)

        self.system_info_page = page
        self.system_info_box = page
        return page

    def _build_mtp_group(self, page):
        settings = app_config.mtp_settings()
        group = Adw.PreferencesGroup(
            title="Remote Control (MTP)",
            description="Local HTTP API for scripts and tools. Listens on 127.0.0.1 only.",
        )
        if hasattr(page, "add"):
            page.add(group)
        else:
            page.append(group)

        self.mtp_enable = Adw.SwitchRow(title="Enable server", subtitle="Requires the username and password below")
        self.mtp_enable.connect("notify::active", self._on_mtp_toggle)
        group.add(self.mtp_enable)

        adjustment = Gtk.Adjustment(
            value=settings["port"],
            lower=1024,
            upper=65535,
            step_increment=1,
            page_increment=10,
        )
        self.mtp_port = Adw.SpinRow(title="Port", adjustment=adjustment, digits=0)
        group.add(self.mtp_port)
        self.mtp_port.connect("notify::value", self._on_mtp_port_changed)

        self.mtp_user = Adw.EntryRow(title="Username")
        self.mtp_user.set_text(settings["username"])
        self.mtp_user.connect("notify::text", self._on_mtp_user_changed)
        group.add(self.mtp_user)

        self.mtp_password = Gtk.PasswordEntry()
        self.mtp_password.set_show_peek_icon(True)
        self.mtp_password.set_hexpand(True)
        self.mtp_password.set_property("placeholder-text", "Leave blank to keep current")
        password_row = Adw.ActionRow(title="Password")
        password_row.add_suffix(self.mtp_password)
        self.mtp_password.connect("activate", self._on_mtp_password)
        group.add(password_row)

        self.mtp_status = Adw.ActionRow(title="Status", subtitle="Stopped")
        group.add(self.mtp_status)

        curl_row = Adw.ActionRow(title="Example request")
        curl_row.set_subtitle("curl -u user:pass http://127.0.0.1:8080/list_tasks")
        self.mtp_curl_row = curl_row
        group.add(curl_row)
        curl_button = Gtk.Button(label="Copy curl example")
        curl_button.connect("clicked", self._copy_curl_example)
        curl_row.add_suffix(curl_button)
        self._refresh_mtp_curl()

        gui = app_config.gui_settings()
        start_row = Adw.SwitchRow(title="Start on launch", subtitle="Requires stored credentials")
        start_row.set_active(bool(gui.get("mtp_start_on_launch", False)))
        start_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("mtp_start_on_launch", row.get_active())
        )
        group.add(start_row)
        self.mtp_start_row = start_row

        destructive_row = Adw.SwitchRow(title="Allow destructive tasks", subtitle="Read-only tasks always allowed")
        destructive_row.set_active(bool(gui.get("mtp_allow_destructive", False)))
        destructive_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("mtp_allow_destructive", row.get_active())
        )
        group.add(destructive_row)
        self.mtp_allow_destructive_row = destructive_row

        log_size_adjustment = Gtk.Adjustment(
            value=int(gui.get("mtp_log_size", 50)), lower=10, upper=500, step_increment=10, page_increment=50
        )
        log_size_row = Adw.SpinRow(title="Request log size", adjustment=log_size_adjustment, digits=0)
        log_size_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("mtp_log_size", int(row.get_value()))
        )
        group.add(log_size_row)
        self.mtp_log_size_row = log_size_row
        self._add_settings_group_reset(
            group, "Remote Control", ("mtp_start_on_launch", "mtp_allow_destructive", "mtp_log_size")
        )

    def _apply_mtp(self, start_on_launch=None):
        """Synchronize MTP widgets and apply start-on-launch safely."""
        if not hasattr(self, "mtp"):
            return
        settings = app_config.mtp_settings()
        gui = app_config.gui_settings()
        self._mtp_syncing = True
        try:
            if hasattr(self, "mtp_port"):
                self.mtp_port.set_value(settings["port"])
            if hasattr(self, "mtp_user"):
                self.mtp_user.set_text(settings["username"])
            if hasattr(self, "mtp_enable") and self.mtp_enable.get_active() != self.mtp.running:
                self._set_mtp_switch(self.mtp.running)
            self._refresh_mtp_curl()
        finally:
            self._mtp_syncing = False
        if start_on_launch is None:
            start_on_launch = bool(gui.get("mtp_start_on_launch", False))
        if start_on_launch and not self.mtp.running:
            # Never start without stored credentials.
            if settings.get("username") and settings.get("password_hash"):
                try:
                    bound = self.mtp.start(int(settings["port"]))
                    if hasattr(self, "mtp_enable"):
                        self._set_mtp_switch(True)
                    self._set_mtp_status(f"Listening on http://127.0.0.1:{bound}")
                    self._start_mtp_watchdog()
                except Exception as exc:
                    if hasattr(self, "mtp_enable"):
                        self._set_mtp_switch(False)
                    self._set_mtp_status(f"Stopped: {exc}")
            else:
                self._set_mtp_status("Stopped: configure username and password first")
        elif hasattr(self, "mtp_status"):
            self._set_mtp_status(f"Listening on http://127.0.0.1:{self.mtp.port}" if self.mtp.running else "Stopped")

    def _refresh_mtp_curl(self):
        if not hasattr(self, "mtp_curl_row"):
            return
        try:
            settings = app_config.mtp_settings()
            port = int(self.mtp_port.get_value()) if hasattr(self, "mtp_port") else settings["port"]
            username = self.mtp_user.get_text() if hasattr(self, "mtp_user") else settings["username"]
        except Exception:
            port, username = app_config.DEFAULT_MTP_PORT, app_config.DEFAULT_MTP_USER
        self.mtp_curl_row.set_subtitle(
            f'curl -u {username or "user"}:"$MTP_PASSWORD" http://127.0.0.1:{port}/list_tasks'
        )

    def _copy_curl_example(self, *_args):
        self._refresh_mtp_curl()
        text = self.mtp_curl_row.get_subtitle()
        try:
            self.get_clipboard().set_text(text, -1)
        except Exception:
            display = Gdk.Display.get_default()
            if display is not None:
                display.get_clipboard().set_text(text, -1)
        self._toast("Curl example copied.")

    def _on_mtp_user_changed(self, row, _pspec=None):
        if getattr(self, "_mtp_syncing", False) or getattr(self, "_mtp_toggling", False):
            return
        try:
            app_config.save_mtp_settings(int(self.mtp_port.get_value()), row.get_text().strip(), None)
        except Exception:
            return
        self._refresh_mtp_curl()

    def _on_mtp_password(self, row):
        if getattr(self, "_mtp_syncing", False):
            return
        password = row.get_text()
        if not password:
            return  # blank keeps current hash
        try:
            settings = app_config.mtp_settings()
            app_config.save_mtp_settings(settings["port"], settings["username"], password)
        except Exception:
            return
        # don't leave plaintext password in the field; blank keeps current hash
        try:
            row.set_text("")
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_mtp_password", _exc)
        self._refresh_mtp_curl()

    def _set_mtp_status(self, text):
        self.mtp_status.set_subtitle(text)

    def _set_mtp_switch(self, active):
        # The notify signal can arrive after this call; keep the guard set
        # until the main loop has processed it.
        self._mtp_toggling = True
        self.mtp_enable.set_active(active)
        GLib.idle_add(self._clear_mtp_toggling)

    def _clear_mtp_toggling(self):
        self._mtp_toggling = False
        return False

    def _on_mtp_toggle(self, row, _pspec):
        if self._mtp_toggling:
            return
        if not row.get_active():
            self.mtp.stop()
            self._stop_mtp_watchdog()
            self._set_mtp_status("Stopped")
            return
        try:
            port = int(self.mtp_port.get_value())
            username = self.mtp_user.get_text().strip()
            password = self.mtp_password.get_text()
            if not username:
                raise ValueError("username is required")
            if not password and not app_config.mtp_settings()["password_hash"]:
                raise ValueError("set a password first")
            app_config.save_mtp_settings(port, username, password or None)
            self.mtp_password.set_text("")
            bound_port = self.mtp.start(port)
        except Exception as exc:
            self._set_mtp_switch(False)
            self._set_mtp_status(f"Stopped: {exc}")
            self.mtp_password.set_text("")
            return
        self._set_mtp_status(f"Listening on http://127.0.0.1:{bound_port}")
        self._start_mtp_watchdog()

    def _on_mtp_port_changed(self, row, _pspec):
        if self._mtp_toggling or getattr(self, "_mtp_syncing", False) or not self.mtp_enable.get_active():
            return
        port = int(row.get_value())
        self.mtp.stop()
        try:
            bound_port = self.mtp.start(port)
        except Exception as exc:
            self._set_mtp_switch(False)
            self._set_mtp_status(f"Stopped: {exc}")
            self.mtp_password.set_text("")
            return
        # persist port (and keep stored credentials) so it survives restart
        try:
            settings = app_config.mtp_settings()
            app_config.save_mtp_settings(bound_port, settings["username"], None)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_mtp_port_changed", _exc)
        self._set_mtp_status(f"Listening on http://127.0.0.1:{bound_port}")
        self._start_mtp_watchdog()
        self._refresh_mtp_curl()

    def _start_mtp_watchdog(self):
        if getattr(self, "_mtp_watchdog_id", None) is not None:
            return
        self._mtp_watchdog_id = GLib.timeout_add_seconds(2, self._mtp_watchdog_tick)

    def _stop_mtp_watchdog(self):
        if getattr(self, "_mtp_watchdog_id", None) is not None:
            try:
                GLib.source_remove(self._mtp_watchdog_id)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_stop_mtp_watchdog", _exc)
            self._mtp_watchdog_id = None

    def _mtp_watchdog_tick(self):
        if self._mtp_toggling or not self.mtp_enable.get_active():
            self._stop_mtp_watchdog()
            return False
        if not self.mtp.watchdog():
            self._set_mtp_switch(False)
            self._set_mtp_status("Stopped: server thread exited")
            self._stop_mtp_watchdog()
            return False
        return True

    def _on_close(self, *_args):
        if self.running:
            dialog = Adw.AlertDialog(
                heading="An operation is running",
                body="Wait for it to finish, or cancel the scan first.",
            )
            dialog.add_response("ok", "OK")
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present(self)
            return True
        self.mtp.stop()
        return False

    def _resolve_distro_icon(self, info=None):
        candidates = []
        try:
            from . import os_detect as _os_detect

            if info is None:
                info = _os_detect.detect_os()
            os_release = {}
            if hasattr(info, "get"):
                os_release = info.get("os_release", {}) or {}
            elif isinstance(info, dict):
                os_release = info.get("os_release", {}) or {}
            logo = os_release.get("LOGO") if isinstance(os_release, dict) else None
            if not logo and isinstance(os_release, dict):
                # fallback env? no
                pass
            if logo:
                candidates.append(str(logo))
            distro_id = ""
            if hasattr(info, "get"):
                distro_id = str(info.get("id", "") or "")
            elif isinstance(info, dict):
                distro_id = str(info.get("id", "") or "")
            if distro_id:
                for n in (f"distributor-logo-{distro_id}", f"start-here-{distro_id}", f"{distro_id}-logo", distro_id):
                    candidates.append(n)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_resolve_distro_icon", _exc)
        if not candidates:
            candidates = ["computer-symbolic"]
        # resolve against icon theme if possible
        try:
            theme = Gtk.IconTheme.get_for_display(self.get_display())
            for c in candidates:
                if theme.has_icon(c):
                    return c
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_resolve_distro_icon", _exc)
        return candidates[0]

    def _setup_appimage_list(self):
        # filter + sort
        self.appimage_filter = Gtk.CustomFilter.new(self._appimage_filter_func)
        self.appimage_sorter = self.appimage_list.get_sorter()

        def _save_appimage_scroll(*_a):
            adj = self.appimage_scroll.get_vadjustment()
            self._appimage_scroll_pos = adj.get_value()
            GLib.idle_add(self._restore_appimage_scroll)

        self.appimage_sorter.connect("changed", _save_appimage_scroll)

        self.appimage_filter_model = Gtk.FilterListModel.new(self.appimage_store, self.appimage_filter)
        self.appimage_sort_model = Gtk.SortListModel.new(self.appimage_filter_model, self.appimage_sorter)
        self.appimage_list.set_model(Gtk.NoSelection.new(self.appimage_sort_model))

        # checkbox column (sortable by selected)
        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._appimage_cb_setup)
        cb_factory.connect("bind", self._appimage_cb_bind)
        cb_factory.connect("unbind", self._appimage_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new("Selected", cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.appimage_list.append_column(cb_col)

        def make_col(title, prop):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._appimage_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._appimage_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            e = Gtk.PropertyExpression.new(AppImageRowItem, None, prop)
            s = Gtk.StringSorter.new(e)
            col.set_sorter(s)
            return col

        # Name column: app icon + name
        name_factory = Gtk.SignalListItemFactory()
        name_factory.connect("setup", self._appimage_name_setup)
        name_factory.connect("bind", self._appimage_name_bind)
        name_col = Gtk.ColumnViewColumn.new("Name", name_factory)
        name_col.set_resizable(True)
        name_col.set_sorter(Gtk.StringSorter.new(Gtk.PropertyExpression.new(AppImageRowItem, None, "name")))
        self.appimage_list.append_column(name_col)

        for title, prop in [("Version", "version"), ("Install Date", "install_date"), ("Path", "path")]:
            self.appimage_list.append_column(make_col(title, prop))

        for col in self.appimage_list.get_columns():
            title = col.get_title()
            if title in ("Name", "Path", "Source"):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == "Selected":
                col.set_resizable(True)
            if title == "Name":
                self.appimage_list.sort_by_column(col, Gtk.SortType.ASCENDING)

    def _appimage_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        check = Gtk.CheckButton()
        box.append(check)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_hexpand(True)
        label.set_xalign(0.0)
        box.append(label)
        list_item.set_child(box)
        list_item.check = check
        list_item.label = label

    def _appimage_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        label = list_item.label
        check.set_active(item.selected)
        label.set_text(f"{item.name}  —  {item.path}")
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._appimage_toggle, list_item)
            list_item._connected = True

    def _appimage_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _appimage_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {item.name}"])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._appimage_toggle, list_item)
            list_item._connected = True

    def _appimage_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _appimage_name_setup(self, factory, list_item):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        img = Gtk.Image()
        px = self.PKG_ICON_SIZE
        img.set_pixel_size(px)
        img.set_size_request(px, px)
        img.set_hexpand(False)
        img.set_vexpand(False)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(img)
        box.append(label)
        list_item.set_child(box)
        list_item.pkg_icon = img
        list_item.pkg_label = label

    def _appimage_name_bind(self, factory, list_item):
        item = list_item.get_item()
        label = list_item.pkg_label
        img = list_item.pkg_icon
        name = "" if item is None else str(getattr(item, "name", "") or "")
        label.set_text(name)
        label.set_tooltip_text(name)
        src = "" if item is None else str(getattr(item, "path", "") or getattr(item, "source_path", "") or "")
        explicit = "" if item is None else str(getattr(item, "icon", "") or "")
        try:
            px = self.PKG_ICON_SIZE
            img.set_pixel_size(px)
            img.set_size_request(px, px)
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_appimage_name_bind", _exc)
            resolved = explicit or self._resolve_package_icon(name, "appimage", src or None, include_owned=False)
            if not resolved and src:
                resolved = src if _is_supported_image_file(src) else resolved
            if resolved:
                self._set_image_icon(img, resolved, px)
        except Exception:
            try:
                img.set_from_paintable(None)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_appimage_name_bind", _exc)
    def _appimage_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _appimage_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text(getattr(item, prop))
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(str(getattr(item, prop)))
        if prop == "path" and not getattr(label, "_path_menu_attached", False):
            label._path_menu_attached = True
            self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))

    def _appimage_filter_func(self, item):
        q = self.appimage_search.get_text().strip().lower() if hasattr(self, "appimage_search") else ""
        if not q:
            return True
        return q in item.name.lower()

    def _appimage_filter_changed(self):
        if hasattr(self, "appimage_filter"):
            self.appimage_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "appimage_status"):
            total = self.appimage_store.get_n_items()
            filtered = self.appimage_sort_model.get_n_items() if hasattr(self, "appimage_sort_model") else total
            query = self.appimage_search.get_text().strip() if hasattr(self, "appimage_search") else ""
            if query:
                self.appimage_status.set_text(
                    ui_text.found_line(filtered, ui_text.APPIMAGE, shown_of_total=(filtered, total), verb="shown")
                )
            else:
                self.appimage_status.set_text(ui_text.found_line(total, ui_text.APPIMAGE))

    def _appimage_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._appimage_update_select_button()

    def _appimage_select_all(self, value):
        for i in range(self.appimage_store.get_n_items()):
            self.appimage_store.get_item(i).selected = value
        self._appimage_update_select_button()

    def _appimage_select_toggle(self, *_args):
        if self._appimage_any_selected():
            self._appimage_select_all(False)
        else:
            self._appimage_select_all(True)

    def _appimage_any_selected(self):
        return any(self.appimage_store.get_item(i).selected for i in range(self.appimage_store.get_n_items()))

    def _appimage_update_select_button(self):
        btn = getattr(self, "appimage_select_all_btn", None)
        if btn is None:
            return
        btn.set_label("Deselect selected" if self._appimage_any_selected() else "Select all")

    def _on_appimage_scan(self, *_args):
        if self.running:
            return

        def target():
            apps = appimage.scan_all_appimages(should_stop=self._stop_event.is_set)
            # pure icon discovery off the main thread (sibling files, .DirIcon extraction, ...)
            try:
                pkg_icons.appimage_icon_candidates.cache_clear()
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "target", _exc)
            icons = {}
            for p in apps:
                try:
                    cands = pkg_icons.appimage_icon_candidates(str(p))
                    icons[str(p)] = cands
                except Exception:
                    icons[str(p)] = []
            GLib.idle_add(self._appimage_populate, apps, {}, self._stop_event.is_set(), icons)

        self._launch(target, self.appimage_scan_btn)

    def _appimage_populate(self, apps, versions=None, cancelled=False, icons=None):
        versions = versions or {}
        icons = icons or {}
        _items = []
        for p in apps:
            it = AppImageRowItem()
            it.selected = False
            it.name = p.name
            try:
                import re

                m = re.search(r"v?(\d+(?:\.\d+){1,3})", p.stem)
                if m:
                    it.version = m.group(1)
                elif p in versions:
                    it.version = versions[p]
                else:
                    it.version = "Unknown"
            except Exception:
                it.version = "Unknown"
            try:
                from datetime import datetime

                it.install_date = datetime.fromtimestamp(p.stat().st_mtime).strftime("%d %b %Y")
            except Exception:
                it.install_date = "Unknown"
            it.path = str(p)
            it.source_path = str(p)
            cands = icons.get(str(p)) or []
            concrete = next((c for c in cands if os.path.isabs(c) and os.path.isfile(c)), "")
            it.icon = concrete or ""
            _items.append(it)
        self.appimage_store.splice(0, self.appimage_store.get_n_items(), _items)
        n = self.appimage_store.get_n_items()
        if cancelled:
            self.appimage_status.set_text(ui_text.scan_cancelled(n, ui_text.APPIMAGE))
        else:
            self.appimage_status.set_text(ui_text.found_line(n, ui_text.APPIMAGE))
        self._appimage_update_select_button()
        self._update_empty_state("appimage")

    def _on_appimage_add_selected(self, *_args):
        names = []
        for i in range(self.appimage_store.get_n_items()):
            it = self.appimage_store.get_item(i)
            if it.selected:
                names.append(Path(it.path).stem)
        if not names:
            self._toast("No AppImages selected.")
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        existing_entry = set(self._split(self._entry_text(self.purge_entry)))
        added = []
        # name -> AppImage file path (for icon discovery + removal)
        paths_by_name = {}
        for i in range(self.appimage_store.get_n_items()):
            it = self.appimage_store.get_item(i)
            if it.selected:
                paths_by_name.setdefault(Path(it.path).stem, str(it.path))
        for name in names:
            if name in existing_values or name in existing_entry:
                continue
            pr = PurgeRowItem()
            pr.selected = True
            pr.kind = "package"
            pr.label = f"{ui_text.TAG_APPIMAGE} {name}"  # AppImage, not "System Package" / [package]
            pr.value = name
            pr.tooltip = "Selected AppImage to remove."
            pr.package_type = "appimage"
            src_path = paths_by_name.get(name, "")
            pr.source_path = src_path  # AppImage file path for icon + removal
            try:
                _cands = pkg_icons.appimage_icon_candidates(src_path) if src_path else ()
                pr.icon = next((c for c in _cands if os.path.isabs(c) and os.path.isfile(c)), "")
            except Exception:
                pr.icon = ""
            self.purge_store.append(pr)
            existing_values.add(name)
            existing_entry.add(name)
            added.append(name)
        if added:
            # purge_store is the single source; no purge_entry merge
            self.stack.set_visible_child_name("purge")
            self._toast(
                ui_text.sentence(f"Added {ui_text.count(len(added), ui_text.APPIMAGE)} to {ui_text.PURGE_TAB} tab")
            )
        else:
            self._toast("Selected AppImages already in Purge tab.")
        for i in range(self.appimage_store.get_n_items()):
            self.appimage_store.get_item(i).selected = False
        self._appimage_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()

    def _setup_leftovers_list(self):
        self.leftovers_filter = Gtk.CustomFilter.new(self._leftovers_filter_func)
        self.leftovers_sorter = self.leftovers_list.get_sorter()

        self.leftovers_filter_model = Gtk.FilterListModel.new(self.leftovers_store, self.leftovers_filter)
        self.leftovers_sort_model = Gtk.SortListModel.new(self.leftovers_filter_model, self.leftovers_sorter)
        self.leftovers_list.set_model(Gtk.NoSelection.new(self.leftovers_sort_model))

        cb_factory = Gtk.SignalListItemFactory()
        cb_factory.connect("setup", self._leftovers_cb_setup)
        cb_factory.connect("bind", self._leftovers_cb_bind)
        cb_factory.connect("unbind", self._leftovers_cb_unbind)
        cb_col = Gtk.ColumnViewColumn.new("Selected", cb_factory)

        def _sel_cmp(a, b, _=None):
            ka = 0 if getattr(a, "selected", False) else 1
            kb = 0 if getattr(b, "selected", False) else 1
            return (ka > kb) - (ka < kb)

        cb_col.set_sorter(Gtk.CustomSorter.new(_sel_cmp))
        cb_col.set_resizable(True)
        self.leftovers_list.append_column(cb_col)

        def make_col(title, prop):
            f = Gtk.SignalListItemFactory()
            f.connect("setup", self._leftovers_text_setup)
            f.connect("bind", lambda factory, li, p=prop: self._leftovers_text_bind(factory, li, p))
            col = Gtk.ColumnViewColumn.new(title, f)
            col.set_resizable(True)
            e = Gtk.PropertyExpression.new(LeftoverRowItem, None, prop)
            s = Gtk.StringSorter.new(e)
            col.set_sorter(s)
            return col

        for title, prop in [("Source", "source"), ("Path", "path")]:
            self.leftovers_list.append_column(make_col(title, prop))

        for col in self.leftovers_list.get_columns():
            title = col.get_title()
            if title in ("Name", "Path", "Source"):
                col.set_expand(True)
            else:
                col.set_expand(False)
            if title == "Selected":
                col.set_resizable(True)
            if title == "Source":
                self.leftovers_list.sort_by_column(col, Gtk.SortType.ASCENDING)

    def _leftovers_filter_func(self, item):
        q = self.leftovers_search.get_text().strip().lower() if hasattr(self, "leftovers_search") else ""
        if not q:
            return True
        return q in item.source.lower() or q in item.path.lower()

    def _leftovers_filter_changed(self):
        if hasattr(self, "leftovers_filter"):
            self.leftovers_filter.changed(Gtk.FilterChange.DIFFERENT)
        if hasattr(self, "leftovers_status"):
            total = self.leftovers_store.get_n_items()
            filtered = self.leftovers_sort_model.get_n_items() if hasattr(self, "leftovers_sort_model") else total
            query = self.leftovers_search.get_text().strip() if hasattr(self, "leftovers_search") else ""
            if query:
                self.leftovers_status.set_text(
                    ui_text.found_line(filtered, "leftover", shown_of_total=(filtered, total), verb="shown")
                )
            else:
                self.leftovers_status.set_text(ui_text.found_line(total, "leftover"))

    def _leftovers_cb_setup(self, factory, list_item):
        check = Gtk.CheckButton()
        list_item.set_child(check)
        list_item.check = check

    def _leftovers_cb_bind(self, factory, list_item):
        item = list_item.get_item()
        check = list_item.check
        check.set_active(item.selected)
        check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {item.path}"])
        list_item.binding = item.bind_property(
            "selected", check, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
        )
        if not getattr(list_item, "_connected", False):
            check.connect("toggled", self._leftovers_toggle, list_item)
            list_item._connected = True

    def _leftovers_cb_unbind(self, factory, list_item):
        binding = getattr(list_item, "binding", None)
        if binding is not None:
            binding.unbind()
            list_item.binding = None

    def _leftovers_text_setup(self, factory, list_item):
        label = Gtk.Label()
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0.0)
        list_item.set_child(label)

    def _leftovers_text_bind(self, factory, list_item, prop):
        item = list_item.get_item()
        label = list_item.get_child()
        label.set_text(getattr(item, prop))
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_tooltip_text(str(getattr(item, prop)))
        if prop == "path":
            label.set_selectable(True)
            if not getattr(label, "_path_menu_attached", False):
                label._path_menu_attached = True
                self._add_path_menu(label, lambda li=list_item: getattr(li.get_item(), "path", None))

    def _leftovers_toggle(self, check, list_item):
        item = list_item.get_item()
        if item is not None:
            item.selected = check.get_active()
        self._leftovers_update_select_button()

    def _leftovers_select_all(self, value):
        for i in range(self.leftovers_store.get_n_items()):
            self.leftovers_store.get_item(i).selected = value
        self._leftovers_update_select_button()

    def _leftovers_select_toggle(self, *_args):
        if self._leftovers_any_selected():
            self._leftovers_select_all(False)
        else:
            self._leftovers_select_all(True)

    def _leftovers_any_selected(self):
        return any(self.leftovers_store.get_item(i).selected for i in range(self.leftovers_store.get_n_items()))

    def _leftovers_update_select_button(self):
        btn = getattr(self, "leftovers_select_all_btn", None)
        if btn is None:
            return
        btn.set_label("Deselect selected" if self._leftovers_any_selected() else "Select all")

    def _on_leftovers_scan(self, *_args):
        if self.running:
            return
        if self.leftovers_deep.get_active() and not self._deep_ack["leftovers"]:
            self._deep_warning(lambda ok: ok and self._start_leftovers_scan())
            return
        self._start_leftovers_scan()

    def _start_leftovers_scan(self):
        include_system = not self.leftovers_user_only.get_active()
        deep = self.leftovers_deep.get_active()
        show_unknown = self.leftovers_unknown.get_active()
        scan_dead_desktop = self.leftovers_dead_desktop.get_active()
        scan_orphans = self.leftovers_orphans.get_active()

        def target():
            stop = self._stop_event.is_set
            rows = []
            removed = scanner.scan_removed(include_system=include_system, deep=deep, should_stop=stop)
            for name, pths in removed.items():
                for p in pths:
                    rows.append(("package", str(name), str(p)))
            if not stop():
                try:
                    app_removed = scanner.scan_removed_appimages(include_system=include_system, should_stop=stop)
                    for name, pths in app_removed.items():
                        for p in pths:
                            rows.append(("appimage", str(name), str(p)))
                except Exception as e:
                    self._append(f"AppImage leftover scan failed: {e}\n")
            if show_unknown and not stop():
                unknown = scanner.scan_unknown(include_system=include_system, should_stop=stop)
                for root, entries in unknown.items():
                    for e in entries:
                        rows.append(("unknown", f"unknown ({Path(root).name or root})", str(e)))
            if scan_dead_desktop and not stop():
                try:
                    dead_desktop = scanner.scan_dead_desktop_files(include_system=include_system, should_stop=stop)
                    rows.extend(("dead-desktop", "Dead", str(path)) for path in dead_desktop)
                except Exception as e:
                    self._append(f"Dead .desktop scan failed: {e}\n")
            if scan_orphans and not stop():
                try:
                    orphan_names = pacman.orphans()
                    for name in orphan_names:
                        if stop():
                            break
                        rows.append(("orphan", f"{name} (Orphan)", name))
                except Exception as e:
                    self._append(f"Orphan scan failed: {e}\n")
            seen = set()
            uniq = []
            for kind, source, path in rows:
                if path in seen:
                    continue
                seen.add(path)
                uniq.append((kind, source, path))
            GLib.idle_add(self._leftovers_populate, uniq, stop())

        self._launch(target, self.leftovers_scan_btn)

    def _leftovers_populate(self, rows, cancelled=False):
        _items = []
        for kind, source, path in rows:
            it = LeftoverRowItem()
            it.selected = False
            it.kind = kind
            it.source = source
            it.path = path
            if kind != "orphan" and path.lower().endswith(".desktop"):
                it.source = f"{Path(path).stem} (.desktop)"
            try:
                it.size = paths.size_label(Path(path))
            except Exception:
                it.size = ""
            try:
                it.owner = pacman.other_owner(str(path)) or ""
            except Exception:
                it.owner = ""
            _items.append(it)
        self.leftovers_store.splice(0, self.leftovers_store.get_n_items(), _items)
        n = self.leftovers_store.get_n_items()
        if cancelled:
            self.leftovers_status.set_text(ui_text.scan_cancelled(n, "leftover"))
        else:
            self.leftovers_status.set_text(ui_text.found_line(n, "leftover"))
        self._leftovers_update_select_button()
        self._update_empty_state("leftovers")

    def _clear_purge_results(self, *_args):
        self.purge_store.remove_all()
        self.purge_groups = []
        self.purge_provenance = {}
        self.purge_status.set_text("")
        self._rebuild_purge_tree(set())
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._toast("Cleared purge results.")

    def _clear_installed_results(self, *_args):
        self.installed_store.remove_all()
        self.installed_status.set_text("")
        self._update_empty_state("installed")
        self._toast("Cleared installed results.")

    def _clear_appimage_results(self, *_args):
        self.appimage_store.remove_all()
        self.appimage_status.set_text("")
        self._update_empty_state("appimage")
        self._toast("Cleared AppImage results.")

    def _clear_leftovers_results(self, *_args):
        self.leftovers_store.remove_all()
        self.leftovers_status.set_text("")
        self._update_empty_state("leftovers")
        self._toast("Cleared leftovers.")

    def _update_empty_state(self, name):
        store = getattr(self, f"{name}_store", None)
        stack = getattr(self, f"{name}_stack", None)
        if store is None or stack is None:
            return
        stack.set_visible_child_name("empty" if store.get_n_items() == 0 else "list")

    def _empty_state(self, title, description):
        return Adw.StatusPage(title=title, description=description)

    def _set_progress(self, fraction=None, text=None):
        # Show progress on the currently active tab's progress bar
        active_tab = self.stack.get_visible_child_name() if hasattr(self, "stack") else None
        pb = getattr(self, f"{active_tab}_progress_bar", None) if active_tab else None
        if fraction is None:
            if pb is not None:
                pb.set_visible(True)
            if self._pulse_id is None:
                self._pulse_id = GLib.timeout_add(100, self._pulse_progress)
            return
        if self._pulse_id is not None:
            try:
                GLib.source_remove(self._pulse_id)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_set_progress", _exc)
            self._pulse_id = None
        if pb is not None:
            pb.set_visible(True)
            pb.set_fraction(max(0.0, min(1.0, float(fraction))))
            if text is not None:
                pb.set_show_text(True)
                pb.set_text(str(text))

    _update_progress = _set_progress
    _set_progress_bar = _set_progress

    def _on_leftovers_add_selected(self, *_args):
        items = []
        for i in range(self.leftovers_store.get_n_items()):
            it = self.leftovers_store.get_item(i)
            if it.selected:
                items.append(it)
        if not items:
            self._toast("No leftovers selected.")
            return
        existing_values = {self.purge_store.get_item(i).value for i in range(self.purge_store.get_n_items())}
        added = []
        for it in items:
            if it.path in existing_values:
                continue
            pr = PurgeRowItem()
            pr.selected = True
            if it.kind == "orphan":
                # orphaned package - add as a package to remove, not a leftover path
                pr.kind = "package"
                pr.label = f"{ui_text.TAG_ORPHAN} {it.path}"
                pr.value = it.path
                pr.tooltip = f"Orphaned package to remove: {it.path}"
                pr.package_type = "orphan"  # orphan extra labeling (kind=package)
            else:
                pr.kind = "leftover"
                pr.label = f"{ui_text.TAG_LEFTOVER} {it.path}"
                pr.value = it.path
                pr.tooltip = f"Leftover path to review: {it.path}"
            self.purge_store.append(pr)
            existing_values.add(it.path)
            added.append(it)
        if added:
            self.stack.set_visible_child_name("purge")
            self._toast(ui_text.sentence(f"Added {ui_text.count(len(added), 'leftover')} to {ui_text.PURGE_TAB} tab"))
        else:
            self._toast("Selected leftovers already in Purge tab.")
        for it in items:
            it.selected = False
        self._leftovers_update_select_button()
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._auto_scan_purge()

    def _wire_entry_shortcuts(self):
        # Enter in the package-names box acts like pressing Scan.
        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_purge_entry_key)
        self.purge_entry.add_controller(key)
        # Also handle Adw.EntryRow's activate signal (emitted on Enter).
        self.purge_entry.connect("activate", self._on_purge_scan)

        for entry in (self.installed_search, self.appimage_search, self.leftovers_search):
            ec = Gtk.EventControllerKey()
            ec.connect("key-pressed", self._clear_search_on_escape, entry)
            entry.add_controller(ec)

        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.GLOBAL)
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>q"), Gtk.CallbackAction.new(self._shortcut_quit)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>r"), Gtk.CallbackAction.new(self._shortcut_refresh)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string("<Control>f"), Gtk.CallbackAction.new(self._shortcut_find)
            )
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("F5"), Gtk.CallbackAction.new(self._shortcut_refresh))
        )
        controller.add_shortcut(
            Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("F11"), Gtk.CallbackAction.new(self._shortcut_fullscreen))
        )
        self.add_controller(controller)

    def _on_purge_entry_key(self, controller, keyval, keycode, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._on_purge_scan()
            return True
        return False

    def _clear_search_on_escape(self, controller, keyval, keycode, state, entry):
        if keyval == Gdk.KEY_Escape:
            entry.set_text("")
            return True
        return False

    def _shortcut_quit(self, widget, args):
        self.close()
        return True

    def _shortcut_refresh(self, widget, args):
        name = self.stack.get_visible_child_name()
        if name == "purge":
            self._on_purge_scan()
        elif name == "installed":
            self._on_installed_scan()
        elif name == "appimage":
            self._on_appimage_scan()
        elif name == "leftovers":
            self._on_leftovers_scan()
        return True

    def _shortcut_find(self, widget, args):
        name = self.stack.get_visible_child_name()
        mapping = {
            "installed": getattr(self, "installed_search", None),
            "appimage": getattr(self, "appimage_search", None),
            "leftovers": getattr(self, "leftovers_search", None),
            "purge": getattr(self, "purge_entry", None),
        }
        target = mapping.get(name)
        if target is not None:
            target.grab_focus()
        return True

    def _shortcut_fullscreen(self, widget, args):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()
        return True

    def _filter_settings(self, *_args):
        """Filter Settings subtabs by title, group, row title/subtitle and text."""
        stack = getattr(self, "settings_view_stack", None)
        if stack is None:
            return
        query = ""
        try:
            query = self.settings_search.get_text().strip().lower()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_filter_settings", _exc)
        names = (
            "appearance",
            "behavior",
            "scanning",
            "safety",
            "backup",
            "remote",
            "notifications",
            "diagnostics",
            "system-info",
            "about",
        )
        for name in names:
            child = stack.get_child_by_name(name)
            if child is None:
                continue
            title = name
            try:
                page = stack.get_page(child)
                title = page.get_title() or name
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_filter_settings", _exc)
            haystack = " ".join((name, str(title), self._settings_widget_text(child))).lower()
            child.set_visible(not query or query in haystack)

    def _settings_widget_text(self, widget):
        parts = []
        for method_name in ("get_label", "get_text", "get_title", "get_subtitle", "get_description"):
            try:
                value = getattr(widget, method_name)()
                if value:
                    parts.append(str(value))
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_settings_widget_text", _exc)
        child = widget.get_first_child() if widget is not None else None
        while child is not None:
            parts.append(self._settings_widget_text(child))
            child = child.get_next_sibling()
        return " ".join(parts)

    @staticmethod
    def _add_settings_subtab(stack, child, name, title, icon=None):
        """Add a subtab to the Settings stack (or append if not a stack).

        ``icon`` = symbolic icon name shown on the subtab.
        """
        if hasattr(stack, "add_titled"):
            # Gtk.Stack/Adw.ViewStack page titles are plain text, not Pango markup.
            stack.add_titled(child, name, str(title))
        elif hasattr(stack, "add"):
            stack.add(child, name, title)
        else:
            stack.append(child)
            return
        if icon:
            try:
                pg = stack.get_page(child)
                if pg is not None and hasattr(pg, "set_icon_name"):
                    pg.set_icon_name(icon)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_add_settings_subtab", _exc)
    def _build_preferences_pages(self, settings, container):
        """Organized Settings tab; ordered groups per docs/gui-settings-draft.md:

        Appearance, Behavior, Scanning, Safety, Backup & Recovery,
        Remote Control, Notifications, Diagnostics, System Info, About.
        """
        _save = self._save_gui_setting

        # 1. Appearance
        appearance = Adw.PreferencesPage(title="Appearance")
        theme_group = Adw.PreferencesGroup(title="Theme")
        mode_row = Adw.ComboRow(title="Color mode")
        mode_row.set_model(Gtk.StringList.new(["Auto", "Light", "Dark"]))
        theme_group.add(mode_row)
        # single theme option; applies the light or dark variant per color mode
        theme_row = Adw.ComboRow(title="Theme")
        theme_row.set_model(Gtk.StringList.new(self._theme_names()))
        theme_group.add(theme_row)
        # Custom accent color, applied over the theme's own accent.
        # Order: [COLOR PICKER] [TOGGLE SWITCHER]. Picker stays visible but
        # grayed-out until toggle on. Auto (System) uses system accent.
        custom_accent_row = Adw.ActionRow(title="Custom accent color", subtitle="Override the theme accent; app-only")
        custom_accent_row.set_activatable(False)
        accent_color_btn = None
        try:
            accent_color_btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog.new())
            rgba = Gdk.RGBA()
            if not rgba.parse(settings.get("custom_accent_color", "#3584e4") or "#3584e4"):
                rgba.parse("#3584e4")
            accent_color_btn.set_rgba(rgba)
            accent_color_btn.set_valign(Gtk.Align.CENTER)
            accent_color_btn.set_hexpand(False)
            accent_color_btn.set_vexpand(False)
            accent_color_btn.set_sensitive(bool(settings.get("custom_accent", False)))  # grayed-out until on
            accent_color_btn.connect(
                "notify::rgba",
                lambda btn, pspec: (
                    self._save_gui_setting("custom_accent_color", btn.get_rgba().to_string()),
                    self._apply_theme(),
                ),
            )
            custom_accent_row.add_suffix(accent_color_btn)  # picker first, left of switch
        except Exception:
            accent_color_btn = None
        custom_accent_switch = Gtk.Switch()
        custom_accent_switch.set_active(bool(settings.get("custom_accent", False)))
        custom_accent_switch.set_valign(Gtk.Align.CENTER)
        custom_accent_switch.set_hexpand(False)
        custom_accent_switch.set_vexpand(False)
        custom_accent_row.add_suffix(custom_accent_switch)  # switch last; stays put

        def _on_custom_accent_changed(row, pspec):
            active = row.get_active()
            if accent_color_btn is not None:
                accent_color_btn.set_sensitive(active)  # grayed-out until on
            if getattr(self, "_loading_settings", False):
                return
            self._save_gui_setting("custom_accent", active)
            self._apply_theme()

        custom_accent_switch.connect("notify::active", _on_custom_accent_changed)
        theme_group.add(custom_accent_row)
        self.settings_custom_accent_row = custom_accent_row
        self.settings_custom_accent_switch = custom_accent_switch
        self.settings_accent_color_btn = accent_color_btn
        self._add_settings_group_reset(
            theme_group,
            "Appearance",
            (
                "theme_mode",
                "theme",
                "light_theme",
                "dark_theme",
                "custom_accent",
                "custom_accent_color",
                "compact",
                "reduce_motion",
                "text_scale",
            ),
        )
        appearance.add(theme_group)
        window_group = Adw.PreferencesGroup(title="Window")
        remember_row = Adw.SwitchRow(title="Remember window size")
        remember_row.set_active(bool(settings.get("remember_window", True)))
        remember_row.connect("notify::active", lambda row, pspec: self._on_remember_window(row.get_active()))
        self.settings_remember_row = remember_row
        window_group.add(remember_row)

        remember_tab_row = Adw.SwitchRow(title="Remember last tab")
        remember_tab_row.set_active(bool(settings.get("remember_last_tab", True)))
        remember_tab_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("remember_last_tab", row.get_active())
        )
        window_group.add(remember_tab_row)
        self.settings_remember_last_tab_row = remember_tab_row

        remember_settings_row = Adw.SwitchRow(title="Remember last Settings subtab")
        remember_settings_row.set_active(bool(settings.get("remember_last_settings_tab", True)))
        remember_settings_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("remember_last_settings_tab", row.get_active())
        )
        window_group.add(remember_settings_row)

        appearance.add(window_group)

        accessibility_group = Adw.PreferencesGroup(title="Accessibility")
        compact_row = Adw.SwitchRow(title="Compact density")
        compact_row.set_active(bool(settings.get("compact", False)))
        compact_row.connect(
            "notify::active",
            lambda row, pspec: (self._save_gui_setting("compact", row.get_active()), self._apply_theme()),
        )
        accessibility_group.add(compact_row)

        motion_row = Adw.ComboRow(title="Reduce motion")
        motion_row.set_model(Gtk.StringList.new(["system", "on", "off"]))
        motion_model = motion_row.get_model()
        motion_values = [motion_model.get_string(i) for i in range(motion_model.get_n_items())]
        motion_row.set_selected(
            motion_values.index(settings.get("reduce_motion", "system"))
            if settings.get("reduce_motion", "system") in motion_values
            else 0
        )
        motion_row.connect("notify::selected", self._on_reduce_motion_changed)
        accessibility_group.add(motion_row)

        scale_row = Adw.ComboRow(title="Text scale")
        scale_values = [TEXT_SCALE_SYSTEM_LABEL, "100", "110", "125", "150"]
        scale_row.set_model(Gtk.StringList.new(scale_values))
        raw_scale = settings.get("text_scale", "system")
        coerced = _coerce_text_scale(raw_scale)
        selected_label = TEXT_SCALE_SYSTEM_LABEL if coerced is None else str(coerced)
        scale_row.set_selected(scale_values.index(selected_label) if selected_label in scale_values else 0)
        scale_row.connect("notify::selected", self._on_text_scale_changed)
        accessibility_group.add(scale_row)
        appearance.add(accessibility_group)

        self._add_settings_subtab(
            container, appearance, "appearance", "Appearance", "preferences-desktop-appearance-symbolic"
        )

        # 2. Behavior
        behavior = Adw.PreferencesPage(title="Behavior")
        behavior_group = Adw.PreferencesGroup(title="Behavior")
        trash_row = Adw.SwitchRow(
            title="Move leftovers + AppImages to trash",
            subtitle="Leftovers + AppImages only; package uninstall permanent; Flatpak `--delete-data` permanent",
        )
        trash_row.set_active(bool(settings.get("trash_mode", True)))
        behavior_group.add(trash_row)
        snapshot_row = Adw.SwitchRow(title="Create snapshot before deleting")
        snapshot_row.set_active(bool(settings.get("snapshot_before_delete", False)))
        behavior_group.add(snapshot_row)
        self.settings_snapshot_row = snapshot_row
        ask_row = Adw.SwitchRow(title="Ask before deleting")
        ask_row.set_active(bool(settings.get("ask_before_delete", True)))
        ask_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("ask_before_delete", row.get_active())
        )
        behavior_group.add(ask_row)
        system_row = Adw.SwitchRow(title="Include system roots")
        system_row.set_active(bool(settings.get("include_system_roots", True)))
        behavior_group.add(system_row)
        deep_row = Adw.SwitchRow(title="Default deep search")
        deep_row.set_active(bool(settings.get("deep_search", False)))
        behavior_group.add(deep_row)
        unknown_row = Adw.SwitchRow(title="Show unknown entries")
        unknown_row.set_active(bool(settings.get("show_unknown", False)))
        behavior_group.add(unknown_row)
        preselect_row = Adw.SwitchRow(title="Preselect scan results")
        preselect_row.set_active(bool(settings.get("preselect_packages", False)))
        behavior_group.add(preselect_row)
        auto_refresh_row = Adw.SwitchRow(title="Auto-refresh lists after delete")
        auto_refresh_row.set_active(bool(settings.get("auto_refresh_after_delete", True)))
        behavior_group.add(auto_refresh_row)
        warn_row = Adw.SwitchRow(title="Warn about critical packages")
        warn_row.set_active(bool(settings.get("warn_critical_packages", True)))
        warn_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("warn_critical_packages", row.get_active())
        )
        behavior_group.add(warn_row)
        self.settings_warn_critical_row = warn_row
        self._add_settings_group_reset(
            behavior_group,
            "Behavior",
            (
                "trash_mode",
                "snapshot_before_delete",
                "ask_before_delete",
                "warn_critical_packages",
                "include_system_roots",
                "deep_search",
                "show_unknown",
                "preselect_packages",
                "auto_refresh_after_delete",
            ),
        )
        behavior.add(behavior_group)
        self._add_settings_subtab(container, behavior, "behavior", "Behavior", "preferences-system-symbolic")

        # 3. Scanning
        scanning = Adw.PreferencesPage(title="Scanning")
        scanning_group = Adw.PreferencesGroup(title="Scanning")
        max_results_row = Adw.SpinRow.new_with_range(20, 2000, 10)
        max_results_row.set_title(ui_text.MAX_RESULTS)
        max_results_row.set_subtitle(
            "Per package; caps leftovers found, not packages removed; scan shows limit reached"
        )
        max_results_row.set_value(int(settings.get("max_results", 200)))
        scanning_group.add(max_results_row)
        max_depth_row = Adw.SpinRow.new_with_range(1, 10, 1)
        max_depth_row.set_title(ui_text.MAX_DEPTH)
        max_depth_row.set_subtitle("Deep-search recursion depth per user root; no effect unless Deep search is on")
        max_depth_row.set_value(int(settings.get("max_depth", 3)))
        scanning_group.add(max_depth_row)
        self._add_settings_group_reset(scanning_group, "Scanning", ("max_results", "max_depth"))
        scanning.add(scanning_group)
        self._add_settings_subtab(container, scanning, "scanning", "Scanning", "system-search-symbolic")

        # 4. Safety
        safety = Adw.PreferencesPage(title="Safety")
        safety_group = Adw.PreferencesGroup(title="Safety")

        policy_row = Adw.ComboRow(title="Snapshot failure policy")
        policy_values = ["abort", "continue"]
        policy_row.set_model(Gtk.StringList.new(policy_values))
        policy = settings.get("snapshot_failure_policy", "abort")
        policy_row.set_selected(policy_values.index(policy) if policy in policy_values else 0)
        policy_row.connect("notify::selected", self._on_snapshot_policy_changed)
        safety_group.add(policy_row)
        self.settings_snapshot_policy_row = policy_row

        retention_adjustment = Gtk.Adjustment(
            value=int(settings.get("journal_retention", 200)),
            lower=50,
            upper=1000,
            step_increment=10,
            page_increment=50,
        )
        retention_row = Adw.SpinRow(title="Journal retention", adjustment=retention_adjustment, digits=0)
        retention_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("journal_retention", int(row.get_value()))
        )
        safety_group.add(retention_row)

        critical_row = Adw.SwitchRow(title="Warn about critical packages")
        critical_row.set_active(bool(settings.get("warn_critical_packages", True)))
        critical_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("warn_critical_packages", row.get_active())
        )
        safety_group.add(critical_row)

        # Relax systemd unit cleanup (off by default; risk popup when enabling).
        systemd_row = Adw.SwitchRow(
            title="Relax systemd unit cleanup",
            subtitle="Allow purging orphaned unit files in /etc/systemd/system; "
            "systemd roots, *.wants/*.requires/*.masked and *.d stay protected.",
        )
        systemd_row.set_active(bool(settings.get("relax_systemd_units", False)))
        systemd_row.connect("notify::active", self._on_relax_systemd_toggled)
        safety_group.add(systemd_row)
        self._add_settings_group_reset(
            safety_group,
            "Safety",
            (
                "snapshot_failure_policy",
                "journal_retention",
                "warn_critical_packages",
                "extra_protected_paths",
                "relax_systemd_units",
            ),
        )

        safety.add(safety_group)

        # User-added protected paths: never deleted, including everything inside.
        user_protected_group = Adw.PreferencesGroup(
            title="Your protected paths",
            description="Paths you add here are never deleted, together with everything inside them.",
        )
        self._user_protected_group = user_protected_group
        self._user_protected_rows = []
        add_row = Adw.EntryRow(title="Add a protected path")
        add_row.set_input_purpose(Gtk.InputPurpose.FREE_FORM)
        add_row.connect("entry-activated", lambda row: self._add_user_protected_path(row.get_text()))
        add_button = Gtk.Button(label="Add", valign=Gtk.Align.CENTER)
        add_button.connect("clicked", lambda _b: self._add_user_protected_path(add_row.get_text()))
        add_row.add_suffix(add_button)
        browse_button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER)
        browse_button.add_css_class("flat")
        browse_button.set_tooltip_text("Choose a folder")
        browse_button.connect("clicked", lambda _b: self._browse_protected_path(add_row))
        add_row.add_suffix(browse_button)
        user_protected_group.add(add_row)
        self._user_protected_add_row = add_row
        safety.add(user_protected_group)
        self._refresh_user_protected_rows()

        protected = list(paths.PROTECTED_ROOTS) + list(paths.PROTECTED_SUBTREES)
        protected_group = Adw.PreferencesGroup(title="Protected paths", description="Built-in; always protected")
        for protected_path in protected:
            protected_group.add(Adw.ActionRow(title=str(protected_path)))
        safety.add(protected_group)
        self._add_settings_subtab(container, safety, "safety", "Safety", "security-high-symbolic")

        # 5. Backup & Recovery
        backup = Adw.PreferencesPage(title=ui_text.BACKUP_RECOVERY_MARKUP)
        backup_group = Adw.PreferencesGroup(title=ui_text.BACKUP_RECOVERY_MARKUP)

        managers = ["auto"] + snapshots.available_managers()
        manager_row = Adw.ComboRow(title="Snapshot manager")
        manager_row.set_model(Gtk.StringList.new(managers))
        manager = settings.get("snapshot_manager", "auto")
        manager_row.set_selected(managers.index(manager) if manager in managers else 0)
        manager_row.connect("notify::selected", self._on_snapshot_manager_changed)
        backup_group.add(manager_row)
        self.settings_snapshot_manager_row = manager_row

        snapshot_button_row = Adw.ActionRow(
            title="Create snapshot now", subtitle="Uses selected manager; requires system snapshot support"
        )
        snapshot_button = Gtk.Button(label="Create")
        snapshot_button.connect("clicked", self._create_snapshot_now)
        snapshot_button_row.add_suffix(snapshot_button)
        backup_group.add(snapshot_button_row)
        self.settings_snapshot_button_row = snapshot_button_row
        self.settings_snapshot_button = snapshot_button

        overwrite_row = Adw.ComboRow(title="Restore overwrite policy")
        overwrite_values = ["ask", "never", "always"]
        overwrite_row.set_model(Gtk.StringList.new(overwrite_values))
        overwrite = settings.get("restore_overwrite", "ask")
        overwrite_row.set_selected(overwrite_values.index(overwrite) if overwrite in overwrite_values else 0)
        overwrite_row.connect("notify::selected", self._on_restore_overwrite_changed)
        backup_group.add(overwrite_row)

        restore_system_row = Adw.SwitchRow(title="Show system paths in restore")
        restore_system_row.set_active(bool(settings.get("restore_system_paths", False)))
        restore_system_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("restore_system_paths", row.get_active())
        )
        backup_group.add(restore_system_row)

        trash_days_adjustment = Gtk.Adjustment(
            value=int(settings.get("trash_auto_empty_days", 0)), lower=0, upper=90, step_increment=1, page_increment=7
        )
        trash_days_row = Adw.SpinRow(
            title="Auto-empty trash after (days; 0 off)", adjustment=trash_days_adjustment, digits=0
        )
        trash_days_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("trash_auto_empty_days", int(row.get_value()))
        )
        backup_group.add(trash_days_row)

        trash_row = Adw.ActionRow(title="Open trash folder", subtitle="User trash only")
        trash_button = Gtk.Button(label="Open")
        trash_button.connect("clicked", self._open_trash_folder)
        trash_row.add_suffix(trash_button)
        backup_group.add(trash_row)

        journal_row = Adw.ActionRow(title="Open journal", subtitle=str(journal.journal_path()))
        journal_button = Gtk.Button(label="Open")
        journal_button.connect("clicked", self._open_journal_folder)
        journal_row.add_suffix(journal_button)
        backup_group.add(journal_row)

        clear_journal_row = Adw.ActionRow(title="Clear journal", subtitle="Destructive; confirmation required")
        clear_journal_button = Gtk.Button(label="Clear")
        clear_journal_button.connect("clicked", self._clear_journal)
        clear_journal_row.add_suffix(clear_journal_button)
        backup_group.add(clear_journal_row)
        self._add_settings_group_reset(
            backup_group,
            ui_text.BACKUP_RECOVERY,
            ("snapshot_manager", "restore_overwrite", "restore_system_paths", "trash_auto_empty_days"),
        )
        backup.add(backup_group)
        self._add_settings_subtab(container, backup, "backup", ui_text.BACKUP_RECOVERY, "document-save-symbolic")

        # 6. Remote Control (MTP is on this Settings subtab)
        remote = Adw.PreferencesPage(title="Remote Control")
        remote_group = Adw.PreferencesGroup(title="Remote Control", description="MTP server configured below.")
        remote.add(remote_group)
        self._add_settings_subtab(container, remote, "remote", "Remote Control", "network-server-symbolic")
        self._build_mtp_group(remote)  # Remote Control (MTP) on Settings subtab

        # 7. Notifications
        notifications = Adw.PreferencesPage(title="Notifications")
        notifications_group = Adw.PreferencesGroup(title="Notifications")
        finish_row = Adw.SwitchRow(
            title="Notify when an operation finishes", subtitle="Desktop notification when unfocused"
        )
        finish_row.set_active(bool(settings.get("notify_on_finish", True)))
        finish_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("notify_on_finish", row.get_active())
        )
        notifications_group.add(finish_row)
        self.settings_notify_finish_row = finish_row

        duration_row = Adw.ComboRow(title="Toast duration")
        duration_values = ["short", "long"]
        duration_row.set_model(Gtk.StringList.new(duration_values))
        duration = settings.get("toast_duration", "short")
        duration_row.set_selected(duration_values.index(duration) if duration in duration_values else 0)
        duration_row.connect("notify::selected", self._on_toast_duration_changed)
        notifications_group.add(duration_row)
        self.settings_toast_duration_row = duration_row

        toast_row = Adw.SwitchRow(title="Show toasts on error")
        toast_row.set_active(bool(settings.get("toast_on_error", True)))
        notifications_group.add(toast_row)
        output_row = Adw.SwitchRow(title="Show output on error")
        output_row.set_active(bool(settings.get("show_output_on_error", True)))
        notifications_group.add(output_row)
        self._add_settings_group_reset(
            notifications_group,
            "Notifications",
            ("notify_on_finish", "toast_duration", "toast_on_error", "show_output_on_error"),
        )
        notifications.add(notifications_group)
        self._add_settings_subtab(container, notifications, "notifications", "Notifications", "notifications-symbolic")

        # 8. Diagnostics
        diagnostics = Adw.PreferencesPage(title="Diagnostics")
        diagnostics_group = Adw.PreferencesGroup(title="Diagnostics")

        log_level_row = Adw.ComboRow(title="Log level")
        log_levels = ["debug", "info", "warning", "error"]
        log_level_row.set_model(Gtk.StringList.new(log_levels))
        log_level = settings.get("log_level", "info")
        log_level_row.set_selected(log_levels.index(log_level) if log_level in log_levels else 1)
        log_level_row.connect("notify::selected", self._on_log_level_changed)
        diagnostics_group.add(log_level_row)
        self.settings_log_level_row = log_level_row

        open_log_row = Adw.ActionRow(title="Open log file", subtitle=str(get_log_file()))
        open_log_button = Gtk.Button(label="Open")
        open_log_button.connect("clicked", self._open_log_file)
        open_log_row.add_suffix(open_log_button)
        diagnostics_group.add(open_log_row)

        reset_row = Adw.ActionRow(title="Reset all settings", subtitle="Keeps MTP password")
        reset_button = Gtk.Button(label="Reset")
        reset_button.connect("clicked", self._reset_settings)
        reset_row.add_suffix(reset_button)
        diagnostics_group.add(reset_row)

        copy_row = Adw.ActionRow(title="Copy diagnostics")
        copy_button = Gtk.Button(label="Copy")
        copy_button.connect("clicked", self._copy_diagnostics)
        copy_row.add_suffix(copy_button)
        diagnostics_group.add(copy_row)

        log_row = Adw.ActionRow(title="Open log folder")
        log_button = Gtk.Button(label="Open")
        log_button.connect("clicked", self._open_log_folder)
        log_row.add_suffix(log_button)
        diagnostics_group.add(log_row)

        config_row = Adw.ActionRow(title="Config path", subtitle=str(app_config.config_path()))
        config_button = Gtk.Button(label="Open folder")
        config_button.connect("clicked", self._open_config_folder)
        config_row.add_suffix(config_button)
        copy_config_button = Gtk.Button(label="Copy path")
        copy_config_button.connect("clicked", self._copy_config_path)
        config_row.add_suffix(copy_config_button)
        diagnostics_group.add(config_row)

        export_row = Adw.ActionRow(title="Export settings", subtitle="JSON; no secrets")
        export_button = Gtk.Button(label="Export")
        export_button.connect("clicked", self._export_settings)
        export_row.add_suffix(export_button)
        diagnostics_group.add(export_row)

        import_row = Adw.ActionRow(title="Import settings", subtitle="Validate before applying")
        import_button = Gtk.Button(label="Import")
        import_button.connect("clicked", self._import_settings)
        import_row.add_suffix(import_button)
        diagnostics_group.add(import_row)
        self._add_settings_group_reset(diagnostics_group, "Diagnostics", ("log_level",))
        diagnostics.add(diagnostics_group)
        self._add_settings_subtab(
            container, diagnostics, "diagnostics", "Diagnostics", "applications-utilities-symbolic"
        )

        # 9. System Info
        system_info_page = Adw.PreferencesPage(title="System Info")
        try:
            system_info_page.add(self._build_system_info_group())
        except Exception:
            # System info must not make Settings unusable on unusual platforms.
            get_logger(__name__).debug("settings system-info group build failed", exc_info=True)
        self._add_settings_subtab(container, system_info_page, "system-info", "System Info", "computer-symbolic")

        # 10. About
        about = Adw.PreferencesPage(title="About")

        # Header: logo only; no boxed card, no extra titles. Clicking opens GitHub.
        about_header = Adw.PreferencesGroup()
        about_header.add_css_class("no-box")
        logo_path = _asset_path("package-purger-logo.svg")
        if logo_path is not None:
            try:
                logo_row = Gtk.ListBoxRow()
                logo_row.set_activatable(False)
                logo_row.set_selectable(False)
                logo = Gtk.Picture.new_for_filename(str(logo_path))
                logo.set_content_fit(Gtk.ContentFit.CONTAIN)
                logo.set_can_shrink(True)
                logo.set_size_request(360, 105)  # logo is 2200x640 (~3.4:1)
                logo.set_hexpand(False)
                logo_button = Gtk.Button()
                logo_button.add_css_class("flat")
                logo_button.set_tooltip_text("Package Purger on GitHub")
                logo_button.set_halign(Gtk.Align.CENTER)
                logo_button.set_child(logo)
                logo_button.connect("clicked", lambda *_: self._open_link(PACKAGE_GITHUB_URL))
                logo_row.set_child(logo_button)
                about_header.add(logo_row)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_on_custom_accent_changed", _exc)
        about.add(about_header)
        _apply_about_header_css()

        # Application info.
        about_group = Adw.PreferencesGroup(title="Application")
        about_group.add(Adw.ActionRow(title="Version", subtitle=__version__))
        try:
            from .install_method import detect_install_method

            install_info = detect_install_method()
            install_subtitle = install_info.get("method") or "Unknown"
            if install_info.get("detail"):
                install_subtitle = f"{install_subtitle} ({install_info['detail']})"
            about_group.add(Adw.ActionRow(title="Installed via", subtitle=install_subtitle))
        except Exception:
            # Install-method detection must not make About unusable.
            get_logger(__name__).debug("about install-method detection failed", exc_info=True)
        # Local project links; no invented remote project URL.
        license_row = Adw.ActionRow(title="License", subtitle="GPL-2.0-only")
        license_button = Gtk.Button(label="Open LICENSE")
        license_button.connect(
            "clicked",
            lambda *_: self._open_paths_or_notify(
                [
                    str(Path(__file__).resolve().parent.parent / "LICENSE"),
                    "/usr/share/doc/package-purger/LICENSE",
                    "/usr/share/licenses/package-purger/LICENSE",
                ]
            ),
        )
        license_row.add_suffix(license_button)
        about_group.add(license_row)
        about.add(about_group)

        # Runtime environment.
        env_group = Adw.PreferencesGroup(title="Environment")
        env_group.add(Adw.ActionRow(title="GTK", subtitle=f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}"))
        env_group.add(
            Adw.ActionRow(title="libadwaita", subtitle=f"{Adw.get_major_version()}.{Adw.get_minor_version()}")
        )
        about.add(env_group)

        # Support button at the end, same Ko-fi button as on the README; no boxed card.
        support_group = Adw.PreferencesGroup()
        support_group.add_css_class("no-box")
        kofi_button = self._build_kofi_button()
        kofi_button.set_halign(Gtk.Align.CENTER)
        kofi_row = Gtk.ListBoxRow()
        kofi_row.set_activatable(False)
        kofi_row.set_selectable(False)
        kofi_row.set_child(kofi_button)
        support_group.add(kofi_row)
        about.add(support_group)

        # Uninstall Package Purger itself; very end of the About page.
        try:
            about.add(self._build_uninstall_group())
        except Exception:
            # Self-uninstall UI must not make About unusable.
            get_logger(__name__).debug("about uninstall-group build failed", exc_info=True)

        self._add_settings_subtab(container, about, "about", "About", "help-about-symbolic")

        def _save_and_sync(key, attr):
            def handler(row, pspec):
                _save(key, row.get_active())
                target = getattr(self, attr, None)
                if target is not None and target.get_active() != row.get_active():
                    self._loading_settings = True
                    try:
                        target.set_active(row.get_active())
                    finally:
                        self._loading_settings = False
            return handler

        trash_row.connect("notify::active", _save_and_sync("trash_mode", "purge_trash"))
        snapshot_row.connect("notify::active", _save_and_sync("snapshot_before_delete", "purge_snapshot"))
        ask_row.connect("notify::active", lambda row, pspec: _save("ask_before_delete", row.get_active()))
        def _sync_include_system(row, pspec):
            _save("include_system_roots", row.get_active())
            target = getattr(self, "purge_user", None)
            if target is not None and target.get_active() == row.get_active():
                self._loading_settings = True
                try:
                    target.set_active(not row.get_active())
                finally:
                    self._loading_settings = False
        system_row.connect("notify::active", _sync_include_system)
        deep_row.connect("notify::active", lambda row, pspec: _save("deep_search", row.get_active()))
        unknown_row.connect("notify::active", _save_and_sync("show_unknown", "leftovers_unknown"))
        preselect_row.connect("notify::active", lambda row, pspec: _save("preselect_packages", row.get_active()))
        auto_refresh_row.connect(
            "notify::active", lambda row, pspec: _save("auto_refresh_after_delete", row.get_active())
        )
        toast_row.connect("notify::active", lambda row, pspec: _save("toast_on_error", row.get_active()))
        output_row.connect("notify::active", lambda row, pspec: _save("show_output_on_error", row.get_active()))
        max_results_row.connect("notify::value", lambda row, pspec: _save("max_results", int(row.get_value())))
        max_depth_row.connect("notify::value", lambda row, pspec: _save("max_depth", int(row.get_value())))

        modes = ["auto", "light", "dark"]

        def _theme_changed(*_args):
            if getattr(self, "_loading_settings", False):
                return
            mode_index = mode_row.get_selected()
            mode = modes[mode_index] if 0 <= mode_index < len(modes) else "auto"
            theme = self._combo_row_string(theme_row, "system")
            self._save_gui_setting("theme_mode", mode)
            self._save_gui_setting("theme", theme)
            self._apply_theme()

        mode_row.connect("notify::selected", _theme_changed)
        theme_row.connect("notify::selected", _theme_changed)
        self.settings_mode_row = mode_row
        self.settings_theme_row = theme_row
        self._theme_changed = _theme_changed

        trash_row.connect(
            "notify::active",
            lambda row, pspec: self.purge_trash.set_active(row.get_active()) if hasattr(self, "purge_trash") else None,
        )
        snapshot_row.connect(
            "notify::active",
            lambda row, pspec: (
                self.purge_snapshot.set_active(row.get_active()) if hasattr(self, "purge_snapshot") else None
            ),
        )
        deep_row.connect(
            "notify::active",
            lambda row, pspec: (
                self.purge_deep.set_active(row.get_active()) if hasattr(self, "purge_deep") else None,
                self.leftovers_deep.set_active(row.get_active()) if hasattr(self, "leftovers_deep") else None,
            ),
        )
        system_row.connect(
            "notify::active",
            lambda row, pspec: (
                self.purge_user.set_active(not row.get_active()) if hasattr(self, "purge_user") else None,
                self.leftovers_user_only.set_active(not row.get_active())
                if hasattr(self, "leftovers_user_only")
                else None,
            ),
        )
        unknown_row.connect(
            "notify::active",
            lambda row, pspec: (
                self.leftovers_unknown.set_active(row.get_active()) if hasattr(self, "leftovers_unknown") else None
            ),
        )

    KOFI_URL = "https://ko-fi.com/cut984029"

    def _build_kofi_button(self):
        """Ko-fi support button, same as on the README."""
        button = Gtk.Button()
        button.add_css_class("flat")
        button.set_tooltip_text("Support me on Ko-fi")
        try:
            button.update_property([Gtk.AccessibleProperty.LABEL], ["Support me on Ko-fi"])
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_build_kofi_button", _exc)
        kofi_path = _asset_path("ko-fi-button.svg")
        if kofi_path is not None:
            try:
                picture = Gtk.Picture.new_for_filename(str(kofi_path))
                picture.set_content_fit(Gtk.ContentFit.CONTAIN)
                picture.set_size_request(223, 30)  # README uses width=223 height=30
                picture.set_can_shrink(True)
                button.set_child(picture)
            except Exception:
                button.set_label("Support me on Ko-fi")
        else:
            button.set_label("Support me on Ko-fi")
        button.connect("clicked", self._open_kofi)
        return button

    def _open_kofi(self, *_args):
        """Open the Ko-fi page in the user's default browser."""
        self._open_link(self.KOFI_URL)

    def _open_link(self, url):
        parent = self if isinstance(self, Gtk.Window) else None
        if not _open_uri(url, parent):
            self._append(f"Could not open {url}\n")
            self._toast(f"Could not open {url}")
            return False
        return True

    def _open_paths_or_notify(self, candidates):
        if not _open_first_existing(candidates):
            self._append("Could not open file\n")
            self._toast("Could not open file")
            return False
        return True

    def _open_preferences(self):
        # Keep explicit swapped Settings + About window. This separate About
        # dialog contains System Info; Settings -> System Info is independent.
        if getattr(self, "preferences_dialog", None) is None:
            dialog = Adw.PreferencesDialog()
            dialog.set_title("About")
            page = self._build_system_info_page()
            dialog.add(page)
            self.preferences_dialog = dialog
            self.about_dialog = dialog
        self.preferences_dialog.present(self)

    def _save_gui_setting(self, key, value):
        if getattr(self, "_loading_settings", False):
            return getattr(self, "gui_settings", app_config.gui_settings())
        self.gui_settings = app_config.save_gui_settings({key: value})
        return self.gui_settings

    def _user_protected_paths(self, settings=None):
        """User-added protected paths from settings (strings, deduplicated)."""
        if settings is None:
            try:
                settings = app_config.gui_settings()
            except Exception:
                settings = getattr(self, "gui_settings", {}) or {}
        raw = settings.get("extra_protected_paths", []) if isinstance(settings, dict) else []
        if isinstance(raw, str):
            raw = [raw]
        result = []
        seen = set()
        for item in raw or []:
            text = str(item).strip() if item is not None else ""
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(text)
        return result

    def _sync_extra_protected_paths(self):
        """Apply persisted user protected paths to the safety checks."""
        try:
            paths.set_extra_protected_paths(self._user_protected_paths())
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_sync_extra_protected_paths", _exc)
    def _sync_relax_systemd(self):
        """Apply persisted systemd relaxation to the safety checks."""
        try:
            paths.set_relax_systemd_units(bool(app_config.gui_settings().get("relax_systemd_units", False)))
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_sync_relax_systemd", _exc)
    def _apply_relax_systemd(self, enabled):
        """Persist systemd relaxation and apply it to the safety checks."""
        enabled = bool(enabled)
        self.gui_settings = app_config.save_gui_settings({"relax_systemd_units": enabled})
        paths.set_relax_systemd_units(enabled)

    def _on_relax_systemd_toggled(self, row, _pspec):
        if getattr(self, "_loading_settings", False):
            return
        if not row.get_active():
            self._apply_relax_systemd(False)
            return
        # Enabling relaxes a safety protection; require explicit OK/Cancel.
        dialog = Adw.AlertDialog(
            heading="Relax systemd unit cleanup?",
            body=(
                "Allows purging orphaned unit files in `/etc/systemd/system`. "
                "`/etc/systemd`, `/etc/systemd/system`, `*.wants`, `*.requires`, "
                "`*.masked`, and `*.d` stay protected. May require "
                "`systemctl daemon-reload`. No snapshot is guaranteed."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("ok", "OK")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def respond(_dialog, response):
            if response == "ok":
                self._apply_relax_systemd(True)
            else:
                self._loading_settings = True
                try:
                    row.set_active(False)
                finally:
                    self._loading_settings = False

        dialog.connect("response", respond)
        dialog.present(self)

    def _apply_extra_protected_paths(self, values):
        """Persist user protected paths and apply them to the safety checks."""
        cleaned = []
        seen = set()
        for value in values or []:
            text = str(value).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            cleaned.append(text)
        self.gui_settings = app_config.save_gui_settings({"extra_protected_paths": cleaned})
        try:
            paths.set_extra_protected_paths(cleaned)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_apply_extra_protected_paths", _exc)
        return cleaned

    def _add_user_protected_path(self, raw):
        text = (raw or "").strip()
        if not text:
            return
        try:
            p = Path(text).expanduser()
        except (OSError, RuntimeError):
            p = Path(text)
        try:
            p = p.resolve(strict=False)
        except OSError:
            pass
        normalized = str(p)
        current = self._user_protected_paths()
        if normalized in current or text in current:
            return
        self._apply_extra_protected_paths(current + [normalized])
        add_row = getattr(self, "_user_protected_add_row", None)
        if add_row is not None:
            try:
                add_row.set_text("")
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_add_user_protected_path", _exc)
        self._refresh_user_protected_rows()
        self._toast(f"Protected: {normalized}")

    def _remove_user_protected_path(self, value):
        current = [p for p in self._user_protected_paths() if p != value]
        self._apply_extra_protected_paths(current)
        self._refresh_user_protected_rows()
        self._toast("Removed protected path.")

    def _refresh_user_protected_rows(self):
        """Rebuild only the user-protected rows; keep page, tab, and scroll."""
        group = getattr(self, "_user_protected_group", None)
        if group is None:
            return
        for row in getattr(self, "_user_protected_rows", []):
            try:
                group.remove(row)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_refresh_user_protected_rows", _exc)
        self._user_protected_rows = []
        add_row = getattr(self, "_user_protected_add_row", None)
        if add_row is not None:
            try:
                group.remove(add_row)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_refresh_user_protected_rows", _exc)
        user_paths = self._user_protected_paths()
        if user_paths:
            for user_path in user_paths:
                row = Adw.ActionRow(title=user_path)
                remove_button = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                remove_button.add_css_class("flat")
                remove_button.set_tooltip_text("Remove from protected paths")
                remove_button.connect("clicked", lambda _b, value=user_path: self._remove_user_protected_path(value))
                row.add_suffix(remove_button)
                group.add(row)
                self._user_protected_rows.append(row)
        else:
            row = Adw.ActionRow(title="No extra protected paths", subtitle="Add a folder or file below.")
            group.add(row)
            self._user_protected_rows.append(row)
        if add_row is not None:
            group.add(add_row)

    def _browse_protected_path(self, entry):
        """Open a folder chooser and fill *entry* with the chosen folder."""
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Choose a folder to protect")

            def chosen(dlg, result):
                try:
                    folder = dlg.select_folder_finish(result)
                    if folder is not None:
                        folder_path = folder.get_path()
                        if folder_path:
                            entry.set_text(folder_path)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "chosen", _exc)
            dialog.select_folder(self, None, chosen)
        except Exception:
            # Fallback for GTK builds without FileDialog and for headless tests.
            get_logger(__name__).debug("folder picker fallback used", exc_info=True)

    def _apply_trash_retention(self, _confirmed: bool = False):
        """Apply explicit nonzero trash auto-empty policy (off by default).

        Irreversible; require confirmation + notify (not silent).
        """
        try:
            days = int(app_config.gui_settings().get("trash_auto_empty_days", 0))
        except (TypeError, ValueError):
            return
        if days <= 0:
            return
        if not _confirmed:
            self._confirm(
                f"Auto-empty trash older than {days} days? This permanently deletes trashed items.",
                lambda ok: ok and self._apply_trash_retention(True),
            )
            return
        try:
            ok, msg = trash.empty_trash_older_than(days)
            self._append(f"Auto-empty trash older than {days} days: {msg}\n")
            try:
                self._toast(f"Trash auto-emptied (>{days} days).")
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_apply_trash_retention", _exc)
        except (OSError, RuntimeError, ValueError):
            pass

    def _apply_logging(self):
        """Apply persisted log level without rebuilding the app."""
        try:
            level = app_config.gui_settings().get("log_level", "info")
            setup_logging(level=level, force=True)
        except Exception:
            # Logging must never make Settings unusable.
            get_logger(__name__).debug("applying log level failed", exc_info=True)

    def _theme_search_paths(self):
        """Return existing theme roots; env/user setting entries may be colon-separated."""
        candidates = []
        env = os.environ.get("PACKAGE_PURGER_THEMES")
        if env:
            candidates.extend(Path(part).expanduser() for part in env.split(os.pathsep) if part)
        settings = getattr(self, "gui_settings", {}) or {}
        configured = settings.get("theme_folder", "")
        if configured:
            candidates.extend(Path(part).expanduser() for part in str(configured).split(os.pathsep) if part)
        # custom themes: local data + config folders (no UI needed)
        data_home = os.environ.get("XDG_DATA_HOME")
        data_root = Path(data_home).expanduser() if data_home else Path.home() / ".local" / "share"
        candidates.append(data_root / "package-purger" / "themes")
        candidates.append(app_config.config_path().parent / "themes")  # e.g. ~/.config/package-purger/themes
        candidates.append(Path(__file__).resolve().parent / "data" / "themes")
        candidates.append(Path(__file__).resolve().parent.parent / "themes")
        out = []
        seen = set()
        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=False)
            except OSError:
                resolved = candidate.absolute()
            if not candidate.exists() or resolved in seen:
                continue
            seen.add(resolved)
            out.append(candidate)
        return out

    def _theme_names(self):
        """Single combined, de-duplicated list of theme names + system.

        Built-ins are paired; custom themes may provide one variant only.
        """
        names = [THEME_SYSTEM_LABEL]
        for name in self._available_theme_names():
            if name not in names:
                names.append(name)
        return names

    def _available_theme_names(self):
        """Cleaned names available in either light or dark variant."""
        available = self._available_themes()
        names = set()
        for variant in ("light", "dark"):
            for name in available.get(variant, []):
                if name == THEME_SYSTEM:
                    continue
                names.add(_clean_theme_name(name))
        return names

    def _available_themes(self):
        """Return themes. Built-ins are paired; customs may be single-variant.

        Returns {"light": ["system", *names], "dark": ["system", *names]}.
        """
        found = {"light": [], "dark": []}
        for root in self._theme_search_paths():
            for variant in ("light", "dark"):
                directory = root / variant
                if not directory.is_dir():
                    continue
                for child in sorted(directory.iterdir()):
                    # Layout A: <name>/gtk.css directory. Layout B: <name>.css
                    # file. Symlinks to either are followed; broken skipped.
                    if child.is_dir() or (child / "gtk.css").is_file():
                        name = child.name
                    elif child.is_file() and child.suffix.lower() == ".css":
                        name = child.stem
                    else:
                        continue
                    if name != THEME_SYSTEM and name not in found[variant]:
                        found[variant].append(name)
            # custom theme folder layout: <name>/light.css + <name>/dark.css
            try:
                children = sorted(root.iterdir())
            except OSError:
                children = []
            for child in children:
                if not child.is_dir() or child.name in ("light", "dark"):
                    continue
                name = child.name
                if name == THEME_SYSTEM:
                    continue
                for variant in ("light", "dark"):
                    if (child / (variant + ".css")).is_file() or (child / variant / "gtk.css").is_file():
                        if name not in found[variant]:
                            found[variant].append(name)
        # Built-ins are generated paired. Custom CSS themes may provide only
        # one variant; keep it and apply it to either mode. system always avail.
        return {"light": ["system", *found["light"]], "dark": ["system", *found["dark"]]}

    def _resolve_theme_css(self, root, variant, name):
        """Return the CSS file for a theme, or None.

        Supports <root>/<variant>/<name>/gtk.css and
        <root>/<variant>/<name>.css layouts.
        """
        base = Path(root) / variant
        # Exact match first.
        dir_css = base / name / "gtk.css"
        if dir_css.is_file():
            return dir_css
        file_css = base / (name + ".css")
        if file_css.is_file():
            return file_css
        # custom theme folder layout: <root>/<name>/<variant>.css or
        # <root>/<name>/<variant>/gtk.css
        custom = Path(root) / name
        for candidate in (custom / (variant + ".css"), custom / variant / "gtk.css"):
            if candidate.is_file():
                return candidate
        # Normalized fallback: ignore decorative emoji + case. Lets a stale
        # saved name (e.g. "Catppuccin Mocha 🌿") still match "Catppuccin Mocha".
        wanted = _clean_theme_name(name).lower()
        if wanted and base.is_dir():
            try:
                children = list(base.iterdir())
            except OSError:
                children = []
            for child in children:
                try:
                    if child.is_dir():
                        candidate = child / "gtk.css"
                        if candidate.is_file() and _clean_theme_name(child.name).lower() == wanted:
                            return candidate
                    elif child.is_file() and child.suffix.lower() == ".css":
                        if _clean_theme_name(child.stem).lower() == wanted:
                            return child
                except OSError:
                    continue
        return None

    def _validate_theme_css(self, css):
        if not isinstance(css, str):
            return False
        if len(css.encode("utf-8")) > 256 * 1024:
            return False
        lowered = css.lower()
        if "@import" in lowered:
            return False
        # reject remote url(...) schemes; local url(...) is allowed
        if _REMOTE_URL_RE.search(lowered):
            return False
        # require the two contrast variables
        if "--window-bg-color" not in lowered:
            return False
        if "--window-fg-color" not in lowered:
            return False
        return True

    def _theme_contrast_ratio(self, css):
        """WCAG contrast ratio of --window-fg-color on --window-bg-color.

        Returns None when colors can't be parsed. Warning-only; not blocking.
        """
        if not isinstance(css, str):
            return None
        fg = _extract_css_var(css, "--window-fg-color")
        bg = _extract_css_var(css, "--window-bg-color")
        if fg is None or bg is None:
            return None
        fg_rgb = _parse_color(fg)
        bg_rgb = _parse_color(bg)
        if fg_rgb is None or bg_rgb is None:
            return None
        return _contrast_ratio(fg_rgb, bg_rgb)

    def _theme_contrast_warning(self, css, minimum=4.5):
        ratio = self._theme_contrast_ratio(css)
        if ratio is not None and ratio < minimum:
            return f"low contrast ({ratio:.2f}:1 < {minimum}:1)"
        return None

    def _apply_theme(self, mode=None):
        settings = getattr(self, "gui_settings", app_config.gui_settings())
        mode = mode or settings.get("theme_mode", "auto")
        style_manager = Adw.StyleManager.get_default()
        # Determine light/dark explicitly from mode; don't rely on
        # style_manager.get_dark() updating synchronously after
        # set_color_scheme. "auto" still follows the system/style manager.
        if mode == "light":
            style_manager.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
            dark = False
        elif mode == "dark":
            style_manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            dark = True
        else:
            style_manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
            dark = bool(style_manager.get_dark())

        display = self.get_display() if hasattr(self, "get_display") else Gdk.Display.get_default()
        provider = getattr(self, "_css_provider", None)
        if provider is not None and display is not None:
            try:
                Gtk.StyleContext.remove_provider_for_display(display, provider)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_apply_theme", _exc)
        self._css_provider = None
        # single theme name; variant chosen by color mode (dark/light).
        # 'theme' wins; fall back to legacy dark_theme/light_theme keys.
        theme_name = settings.get("theme")
        if _is_system_theme(theme_name):
            theme_name = settings.get("dark_theme" if dark else "light_theme", "system")
        system_accent = _is_system_theme(theme_name)
        available_names = {n.lower() for n in self._available_theme_names()}
        if not system_accent and _clean_theme_name(theme_name).lower() not in available_names:
            theme_name = THEME_SYSTEM
            system_accent = True
        if not system_accent:
            variant = "dark" if dark else "light"
            other = "light" if variant == "dark" else "dark"
            for root in self._theme_search_paths():
                # built-ins are paired; custom one-variant themes fall back to
                # their only provided variant.
                css_path = self._resolve_theme_css(root, variant, theme_name)
                if css_path is None:
                    css_path = self._resolve_theme_css(root, other, theme_name)
                if css_path is not None:
                    try:
                        css = css_path.read_text(encoding="utf-8")
                    except OSError:
                        css = ""
                    if self._validate_theme_css(css):
                        provider = Gtk.CssProvider()
                        provider.load_from_string(css + "\n" + _named_color_defines(css))
                        if display is not None:
                            Gtk.StyleContext.add_provider_for_display(
                                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
                            )
                        self._css_provider = provider
                    break
        self._apply_accessibility(settings, style_manager, display, system_accent=system_accent)
        return True

    def _apply_accessibility(self, settings, style_manager, display, system_accent=None):
        """Apply app-only accessibility CSS and per-process GTK settings.

        Accent precedence: custom accent wins; else `Auto (System)`
        (`system_accent`) applies system accent; else theme accent.
        """
        css = []
        scale = _coerce_text_scale(settings.get("text_scale", "system"))
        if scale is not None and scale != 100:
            # Root-only scaling: `*` would compound font-size down the tree.
            css.append(f":root {{ font-size: {scale}%; }}")
        if settings.get("compact", False):
            css.append(".compact { padding: 2px; }")
            self.add_css_class("compact")
        else:
            self.remove_css_class("compact")

        # Accent override, app-only, applied over the theme's own accent.
        # custom accent wins; else Auto (System) uses system accent. Do NOT
        # inject Adw.StyleManager.get_accent_color_rgba() for Auto (System):
        # it can be libadwaita's fallback `rgb(53,132,228)`, overriding real
        # system/GTK accent (`@define-color accent_bg_color`, user gtk.css, or
        # system accent). Let libadwaita/system CSS provide accent; only add an
        # app-only provider when custom accent needs overriding.
        if system_accent is None:
            system_accent = _is_system_theme(settings.get("theme"))
        custom_rgb = (
            _parse_accent(settings.get("custom_accent_color", "")) if settings.get("custom_accent", False) else None
        )
        if custom_rgb is not None:
            accent = "rgb(%d, %d, %d)" % custom_rgb
            fg = "black" if _luminance(custom_rgb) > 0.5 else "white"
            css.append(f"@define-color accent_bg_color {accent};")
            css.append(f"@define-color accent_color {accent};")
            css.append(f"@define-color accent_fg_color {fg};")
            css.append(f":root {{ --accent-bg-color: {accent}; --accent-color: {accent}; --accent-fg-color: {fg}; }}")

        old_provider = getattr(self, "_settings_css_provider", None)
        if old_provider is not None and display is not None:
            try:
                Gtk.StyleContext.remove_provider_for_display(display, old_provider)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_apply_accessibility", _exc)
        self._settings_css_provider = None
        if display is not None and css:
            provider = Gtk.CssProvider()
            provider.load_from_string("\n".join(css))
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
            self._settings_css_provider = provider

        # Reduce motion for this process only; restore original for system mode.
        try:
            gtk_settings = Gtk.Settings.get_default()
            if gtk_settings is not None:
                if not hasattr(self, "_original_animations"):
                    self._original_animations = bool(gtk_settings.get_property("gtk-enable-animations"))
                reduce_motion = settings.get("reduce_motion", "system")
                if reduce_motion == "on":
                    gtk_settings.set_property("gtk-enable-animations", False)
                elif reduce_motion == "off":
                    gtk_settings.set_property("gtk-enable-animations", True)
                else:
                    gtk_settings.set_property("gtk-enable-animations", self._original_animations)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_apply_accessibility", _exc)
    def _clear_settings_container(self, container):
        child = container.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            container.remove(child)
            child = next_child

    def _rebuild_settings_subtabs(self):
        """Rebuild all Settings pages from persisted defaults/current values."""
        stack = getattr(self, "settings_view_stack", None)
        if stack is None:
            return
        self._clear_settings_container(stack)
        self._build_preferences_pages(app_config.gui_settings(), stack)
        self._apply_gui_settings_to_ui()

    def _add_settings_group_reset(self, group, name, keys):
        row = Adw.ActionRow(title="Reset group")
        button = Gtk.Button(label="Reset")
        button.connect("clicked", lambda *_: self._reset_settings_group(name, keys))
        row.add_suffix(button)
        group.add(row)

    def _reset_settings_group(self, group, keys):
        """Reset one group; keep MTP secrets and unrelated settings."""
        defaults = {key: app_config.DEFAULT_GUI_SETTINGS[key] for key in keys if key in app_config.DEFAULT_GUI_SETTINGS}
        self.gui_settings = app_config.save_gui_settings(defaults)
        self._rebuild_settings_subtabs()
        self._apply_theme()
        self._apply_mtp(start_on_launch=False)
        self._apply_logging()
        self._sync_extra_protected_paths()
        self._sync_relax_systemd()
        self._toast(f"Reset {group}.")

    def _reset_settings(self, *_args):
        """Reset all GUI defaults, rebuild Settings, reapply effects, keep MTP password."""
        app_config.save_gui_settings(dict(app_config.DEFAULT_GUI_SETTINGS))
        # Reset non-secret MTP settings; retain stored password hash.
        app_config.save_mtp_settings(app_config.DEFAULT_MTP_PORT, app_config.DEFAULT_MTP_USER, None)
        if hasattr(self, "mtp"):
            self.mtp.stop()
            self._stop_mtp_watchdog()
        self.gui_settings = app_config.gui_settings()
        self._rebuild_settings_subtabs()
        self._apply_theme()
        self._apply_mtp(start_on_launch=False)
        self._apply_logging()
        self._sync_extra_protected_paths()
        self._sync_relax_systemd()
        self._toast("Settings reset. MTP password kept.")
        # Do not close Settings or About; preserve explicit windows.

    def _copy_diagnostics(self, *_args):
        settings = app_config.gui_settings()
        try:
            info = os_detect.detect_os()
            distro = info.name
            package_manager = info.package_manager
        except Exception:
            info = getattr(self, "system_info", {}) or {}
            distro = info.get("name", "unknown")
            package_manager = info.get("package_manager", "unknown")
        active_theme = settings.get("theme") or settings.get(
            "dark_theme" if Adw.StyleManager.get_default().get_dark() else "light_theme", "system"
        )
        text = (
            f"Package Purger {__version__}\n"
            f"OS: {distro}\n"
            f"Package manager: {package_manager}\n"
            f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}\n"
            f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}\n"
            f"Theme mode: {settings.get('theme_mode', 'auto')}\n"
            f"Active theme: {active_theme}\n"
            f"Log level: {settings.get('log_level', 'info')}\n"
            f"config: {app_config.config_path()}\n"
        )
        clipboard = self.get_clipboard()
        if clipboard is None:
            display = Gdk.Display.get_default()
            clipboard = display.get_clipboard() if display is not None else None
        if clipboard is not None:
            clipboard.set_text(text, -1)
        self._toast("Diagnostics copied.")

    def _on_log_level_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "info"
        self._save_gui_setting("log_level", value if value in ("debug", "info", "warning", "error") else "info")
        self._apply_logging()

    def _open_log_file(self, *_args):
        path = get_log_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch()
        subprocess.Popen(["xdg-open", str(path)])

    def _copy_config_path(self, *_args):
        text = str(app_config.config_path())
        try:
            self.get_clipboard().set_text(text, -1)
        except Exception:
            display = Gdk.Display.get_default()
            if display is not None:
                display.get_clipboard().set_text(text, -1)
        self._toast("Config path copied.")

    def _export_settings_payload(self):
        settings = app_config.gui_settings()

        # Never export secrets, including unknown secret-like keys.
        def clean(value):
            if isinstance(value, dict):
                return {
                    key: clean(item)
                    for key, item in value.items()
                    if not any(word in str(key).lower() for word in ("password", "secret", "token", "password_hash"))
                }
            if isinstance(value, list):
                return [clean(item) for item in value]
            return value

        return {"gui": clean(settings)}

    def _write_settings_export(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        import json

        path.write_text(json.dumps(self._export_settings_payload(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self._toast("Settings exported without secrets.")

    def _export_settings(self, *_args, path=None):
        if path is not None:
            self._write_settings_export(path)
            return
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Export settings")
            dialog.set_initial_name("package-purger-settings.json")

            def saved(dlg, result):
                try:
                    file = dlg.save_finish(result)
                    target = file.get_path() if file is not None else None
                    if target:
                        self._write_settings_export(target)
                except Exception as exc:
                    self._on_error(f"Export failed: {exc}")

            dialog.save(self, None, saved)
        except Exception:
            # Fallback for GTK builds without FileDialog and for headless tests.
            self._write_settings_export(app_config.config_path().parent / "package-purger-settings.json")

    def _read_settings_import(self, path):
        import json

        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("settings JSON must be an object")
        gui = data.get("gui", data)
        if not isinstance(gui, dict):
            raise ValueError("gui settings must be an object")

        # Validate before applying; reject secrets recursively.
        def reject_secrets(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if any(word in str(key).lower() for word in ("password", "secret", "token", "password_hash")):
                        raise ValueError("secret fields are not allowed in settings import")
                    reject_secrets(item)
            elif isinstance(value, list):
                for item in value:
                    reject_secrets(item)

        reject_secrets(gui)
        return gui

    def _apply_settings_import(self, path):
        gui = self._read_settings_import(path)
        self.gui_settings = app_config.save_gui_settings(gui)
        self._rebuild_settings_subtabs()
        self._apply_theme()
        self._apply_mtp(start_on_launch=False)
        self._apply_logging()
        self._sync_extra_protected_paths()
        self._sync_relax_systemd()
        self._toast("Settings imported.")

    def _import_settings(self, *_args, path=None):
        if path is not None:
            try:
                self._apply_settings_import(path)
            except Exception as exc:
                self._on_error(f"Import failed: {exc}")
            return
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Import settings")

            def chosen(dlg, result):
                try:
                    file = dlg.open_finish(result)
                    target = file.get_path() if file is not None else None
                    if target:
                        self._apply_settings_import(target)
                except Exception as exc:
                    self._on_error(f"Import failed: {exc}")

            dialog.open(self, None, chosen)
        except Exception as exc:
            self._on_error(f"Import failed: {exc}")

    def _open_log_folder(self, *_args):
        path = get_log_dir()
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _open_config_folder(self, *_args):
        path = app_config.config_path().parent
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _(self, message):
        return message

    def _combo_row_string(self, row, default=""):
        """Read selected string from ComboRow's model (ComboRow has no get_string)."""
        try:
            model = row.get_model()
            selected = row.get_selected()
            if model is not None and selected >= 0:
                value = model.get_string(selected) or default
                if value == THEME_SYSTEM_LABEL:
                    return THEME_SYSTEM
                return value
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_combo_row_string", _exc)
        return default

    def _set_combo_row_string(self, row, value):
        """Select a string in a ComboRow without triggering persistence."""
        if row is None:
            return
        model = row.get_model()
        count = model.get_n_items() if model is not None else 0
        wanted = str(value)
        wanted_clean = _clean_theme_name(wanted).lower()
        if wanted in (THEME_SYSTEM, THEME_SYSTEM_LABEL, ""):
            wanted = THEME_SYSTEM
            wanted_clean = THEME_SYSTEM
        for index in range(count):
            try:
                candidate = model.get_string(index)
            except Exception:
                candidate = None
            if (
                candidate == wanted
                or candidate == THEME_SYSTEM_LABEL
                and wanted == THEME_SYSTEM
                or (candidate is not None and _clean_theme_name(candidate).lower() == wanted_clean)
            ):
                row.set_selected(index)
                return
        if count:
            row.set_selected(0)

    def _apply_gui_settings_to_ui(self):
        self._loading_settings = True
        try:
            settings = app_config.gui_settings()
            self.gui_settings = settings
            if hasattr(self, "purge_trash"):
                self.purge_trash.set_active(bool(settings.get("trash_mode", True)))
            if hasattr(self, "purge_snapshot"):
                self.purge_snapshot.set_active(bool(settings.get("snapshot_before_delete", False)))
            if hasattr(self, "purge_orphans"):
                self.purge_orphans.set_active(bool(settings.get("purge_orphans", True)))
            if hasattr(self, "purge_dry"):
                self.purge_dry.set_active(bool(settings.get("purge_dry", False)))
            if hasattr(self, "purge_deep"):
                self.purge_deep.set_active(bool(settings.get("deep_search", False)))
            if hasattr(self, "purge_user"):
                self.purge_user.set_active(not bool(settings.get("include_system_roots", True)))
            if hasattr(self, "leftovers_deep"):
                self.leftovers_deep.set_active(bool(settings.get("deep_search", False)))
            if hasattr(self, "leftovers_unknown"):
                self.leftovers_unknown.set_active(bool(settings.get("show_unknown", False)))
            if hasattr(self, "leftovers_dead_desktop"):
                self.leftovers_dead_desktop.set_active(bool(settings.get("scan_dead_desktop", False)))
            if hasattr(self, "leftovers_user_only"):
                self.leftovers_user_only.set_active(not bool(settings.get("include_system_roots", True)))

            # Settings-tab controls (safe when called before the tab is built).
            mode_row = getattr(self, "settings_mode_row", None)
            theme_row = getattr(self, "settings_theme_row", None)
            modes = {"auto": 0, "light": 1, "dark": 2}
            if mode_row is not None:
                mode_row.set_selected(modes.get(settings.get("theme_mode", "auto"), 0))
            # single theme; restore from 'theme', fall back to legacy keys
            saved_theme = settings.get("theme") or settings.get("dark_theme") or settings.get("light_theme") or "system"
            self._set_combo_row_string(theme_row, saved_theme)
            # custom accent row + picker visibility
            custom_accent_switch = getattr(self, "settings_custom_accent_switch", None)
            accent_color_btn = getattr(self, "settings_accent_color_btn", None)
            custom_active = bool(settings.get("custom_accent", False))
            if custom_accent_switch is not None:
                custom_accent_switch.set_active(custom_active)
            if accent_color_btn is not None:
                accent_color_btn.set_sensitive(custom_active)  # grayed-out until on
                try:
                    rgba = Gdk.RGBA()
                    if not rgba.parse(settings.get("custom_accent_color", "#3584e4") or "#3584e4"):
                        rgba.parse("#3584e4")
                    accent_color_btn.set_rgba(rgba)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "_apply_gui_settings_to_ui", _exc)
            remember_row = getattr(self, "settings_remember_row", None)
            if remember_row is not None:
                remember_row.set_active(bool(settings.get("remember_window", True)))
            # Mirror simple Settings switches without rebuilding every page.
            simple = {
                "settings_warn_critical_row": ("warn_critical_packages", True),
                "settings_snapshot_policy_row": ("snapshot_failure_policy", "abort"),
                "settings_log_level_row": ("log_level", "info"),
                "settings_notify_finish_row": ("notify_on_finish", True),
                "settings_toast_duration_row": ("toast_duration", "short"),
                "settings_remember_last_tab_row": ("remember_last_tab", True),
            }
            for attr, (key, default) in simple.items():
                row = getattr(self, attr, None)
                if row is None:
                    continue
                value = settings.get(key, default)
                if hasattr(row, "set_active") and isinstance(value, bool):
                    row.set_active(value)
                elif hasattr(row, "set_selected"):
                    self._set_combo_row_string(row, value)
        finally:
            self._loading_settings = False

        # Apply side effects after releasing the re-entrancy guard.
        try:
            self._apply_theme()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_apply_gui_settings_to_ui", _exc)
        try:
            self._apply_mtp()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_apply_gui_settings_to_ui", _exc)
        self._apply_logging()
        self._apply_snapshot_sensitivity()

    def _on_tab_changed(self, stack, _pspec=None):
        if getattr(self, "_loading_settings", False):
            return
        settings = app_config.gui_settings()
        if settings.get("remember_last_tab", True):
            name = stack.get_visible_child_name()
            if name and settings.get("last_tab") != name:
                self._save_gui_setting("last_tab", name)

    def _on_settings_tab_changed(self, stack, _pspec=None):
        if getattr(self, "_loading_settings", False):
            return
        settings = app_config.gui_settings()
        if settings.get("remember_last_settings_tab", True):
            name = stack.get_visible_child_name()
            if name and settings.get("last_settings_tab") != name:
                self._save_gui_setting("last_settings_tab", name)

    def _on_toast_duration_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "short"
        self._save_gui_setting("toast_duration", value if value in ("short", "long") else "short")

    def _on_snapshot_policy_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "abort"
        self._save_gui_setting("snapshot_failure_policy", value if value in ("abort", "continue") else "abort")

    def _on_snapshot_manager_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "auto"
        self._save_gui_setting("snapshot_manager", value if value in ("auto", "timeshift", "snapper") else "auto")
        self._apply_snapshot_sensitivity()

    def _on_restore_overwrite_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "ask"
        self._save_gui_setting("restore_overwrite", value if value in ("ask", "never", "always") else "ask")

    def _selected_snapshot_manager(self):
        manager = app_config.gui_settings().get("snapshot_manager", "auto")
        return None if manager == "auto" else manager

    def _create_snapshot_now(self, *_args):
        manager = self._selected_snapshot_manager()

        def start(password):
            try:
                with privileged(password):
                    result = snapshots.create_snapshot("manual", manager=manager, log=lambda _message: None)
                if result:
                    self._toast("Snapshot created.")
                else:
                    self._on_error(f"Snapshot failed: {getattr(result, 'message', 'unknown error')}")
            except Exception as exc:
                self._on_error(f"Snapshot failed: {exc}")

        self._run_privileged(start, False)

    def _open_trash_folder(self, *_args):
        path = trash.user_trash_files()
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _open_journal_folder(self, *_args):
        path = journal.journal_path().parent
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _clear_journal(self, *_args):
        def clear(ok):
            if not ok:
                return
            try:
                journal.clear()
                self._toast("Journal cleared.")
                try:
                    self._refresh_recovery()
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "clear", _exc)
            except Exception as exc:
                self._on_error(f"Could not clear journal: {exc}")

        self._confirm("Clear journal? This cannot be undone.", clear)

    def _on_reduce_motion_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        value = model.get_string(selected) if model is not None and selected >= 0 else "system"
        self._save_gui_setting("reduce_motion", value)
        self._apply_theme()

    def _on_text_scale_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        label = model.get_string(selected) if model is not None and selected >= 0 else TEXT_SCALE_SYSTEM_LABEL
        if label == TEXT_SCALE_SYSTEM_LABEL:
            value = "system"
        else:
            value = _coerce_text_scale(label)
        self._save_gui_setting("text_scale", value)
        self._apply_theme()

    def _apply_remembered_tab(self):
        settings = app_config.gui_settings()
        if settings.get("remember_last_tab", True):
            name = settings.get("last_tab")
            if name and hasattr(self, "stack") and self.stack.get_child_by_name(name) is not None:
                self.stack.set_visible_child_name(name)
        stack = getattr(self, "settings_view_stack", None)
        if settings.get("remember_last_settings_tab", True) and stack is not None:
            name = settings.get("last_settings_tab")
            if name and stack.get_child_by_name(name) is not None:
                stack.set_visible_child_name(name)

    def _wire_gui_settings(self):
        def save(key, value):
            # P1-G3: don't re-save while programmatically applying saved state.
            if getattr(self, "_loading_settings", False):
                return
            self._save_gui_setting(key, value)

        def connect(attr, key, transform=lambda v: v):
            if hasattr(self, attr):
                getattr(self, attr).connect("notify::active", lambda row, pspec: save(key, transform(row.get_active())))

        connect("purge_trash", "trash_mode")
        connect("purge_snapshot", "snapshot_before_delete")
        connect("purge_orphans", "purge_orphans")
        connect("purge_dry", "purge_dry")
        # P1-G3 `purge_force`: persist the choice, but never restore it ACTIVE
        # without re-confirmation (_wire_force_switch `_force_warning`); safe.
        connect("purge_force", "purge_force")
        connect("purge_user", "include_system_roots", lambda v: not v)
        # Scanning-limit persistence is wired in Settings > Scanning; `deep_search`
        # `deep_search` persisted via Settings deep_row; `_wire_deep_switch` handles ack.
        connect("leftovers_unknown", "show_unknown")
        connect("leftovers_dead_desktop", "scan_dead_desktop")
        connect("leftovers_user_only", "include_system_roots", lambda v: not v)

    def _wire_window_state(self):
        """Apply saved window size and persist changes on close."""
        self.connect("notify::is-maximized", lambda *_: self._save_window_state())
        self.connect("notify::is-fullscreen", lambda *_: self._save_window_state())
        self.connect("destroy", lambda *_: self._save_window_state())

    def _save_window_state(self):
        if not bool(self.gui_settings.get("remember_window", True)):
            return
        settings = {}
        if self.is_maximized():
            settings["window_maximized"] = True
        else:
            settings["window_maximized"] = False
            w, h = self.get_width(), self.get_height()
            if w > 0 and h > 0:
                settings["window_width"] = w
                settings["window_height"] = h
        try:
            self.gui_settings = app_config.save_gui_settings(settings)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_save_window_state", _exc)
    def _on_remember_window(self, remember: bool):
        remember = bool(remember)
        self.gui_settings = app_config.save_gui_settings({"remember_window": remember})

    # ---------- Self-uninstall (Settings -> About -> very end) ----------

    def _build_uninstall_group(self):
        """Danger-zone group at the very end of Settings -> About."""
        group = Adw.PreferencesGroup(
            title="Danger zone",
            description="Purge the Purger!",
        )
        row = Adw.ActionRow(
            title="Uninstall Package Purger",
            subtitle="Uninstall app-owned data; optional app-owned scanner leftovers; close.",
        )
        row.set_activatable(False)
        button = Gtk.Button(label="Uninstall\u2026")
        button.add_css_class("destructive-action")
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text("Irreversible; confirmation required")
        button.connect("clicked", self._on_self_uninstall_clicked)
        row.add_suffix(button)
        group.add(row)
        return group

    def _on_self_uninstall_clicked(self, *_args):
        """Step 1: explicit irreversible confirmation."""
        from . import self_uninstall

        try:
            install = self_uninstall.detect_install()
            kind = install.kind
            detail = f"\n\nDetected installation: {kind}" + (f" ({install.detail})" if install.detail else "")
            if install.packages:
                detail += "\nPackages: " + ", ".join(install.packages)
            if kind == "appimage":
                detail += "\n\nThe AppImage file itself is kept unless you agree to delete it."
            elif kind == "source":
                detail += "\n\nSource checkout: no package removal; app-owned data + optional leftovers only."
            elif kind in ("pip", "pipx", "snap"):
                pass
        except Exception:
            detail = ""
        dialog = Adw.AlertDialog(
            heading="Uninstall Package Purger?",
            body=(
                "This is irreversible. Package Purger will uninstall the app, "
                "remove its app-owned configuration and data, then close. "
                "Optional scanner leftovers are separate; app-owned data is always removed." + detail
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("confirm", "Uninstall")
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_self_uninstall_confirmed)
        dialog.present(self)

    def _on_self_uninstall_confirmed(self, _dialog, response):
        """Step 2: ask separately whether to delete app-owned scanner leftovers."""
        if response != "confirm":
            return
        dialog = Adw.AlertDialog(
            heading="Also delete all app-owned scanner leftovers?",
            body=(
                "Use Package Purger's own scanner to find and delete exact "
                "app-owned leftover names (user/system roots; protected paths, "
                "app-owned data, and files owned by other packages are excluded). "
                "Choose 'Uninstall only' to keep scanner leftovers."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("leftovers", "Uninstall + remove scanner leftovers")
        dialog.add_response("apponly", "Uninstall only")
        dialog.set_response_appearance("leftovers", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("apponly")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_self_uninstall_leftovers_choice)
        dialog.present(self)

    def _on_self_uninstall_leftovers_choice(self, _dialog, response):
        """Step 3 (AppImage only): ask separately about deleting the AppImage file(s)."""
        if response == "cancel":
            return
        remove_leftovers = response == "leftovers"
        from . import self_uninstall

        try:
            install = self_uninstall.detect_install()
        except Exception:
            install = None
        if install is not None and install.kind == "appimage":
            imgs = [str(p) for p in install.appimage_files]
            if install.appimage_path and str(install.appimage_path) not in imgs:
                imgs.append(str(install.appimage_path))
            listing = "\n".join(f"  {p}" for p in imgs) or "  (unknown AppImage path)"
            dialog = Adw.AlertDialog(
                heading="Also delete the AppImage file(s)?",
                body=(
                    "By default the AppImage file itself is NOT deleted. "
                    "Choose 'Delete AppImage too' to remove it:\n" + listing
                ),
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("keep", "Keep AppImage file")
            dialog.add_response("delete", "Delete AppImage too")
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("keep")
            dialog.set_close_response("cancel")
            dialog.connect(
                "response",
                lambda d, r: self._on_self_uninstall_appimage_choice(r, remove_leftovers),
            )
            dialog.present(self)
            return
        self._start_self_uninstall(remove_leftovers=remove_leftovers, delete_appimage=False)

    def _on_self_uninstall_appimage_choice(self, response, remove_leftovers):
        if response == "cancel":
            return
        self._start_self_uninstall(
            remove_leftovers=remove_leftovers,
            delete_appimage=(response == "delete"),
        )

    def _start_self_uninstall(self, *, remove_leftovers: bool, delete_appimage: bool):
        """Run on a worker thread; privileged like other destructive ops."""
        from . import self_uninstall

        settings = app_config.gui_settings()
        include_system = bool(settings.get("include_system_roots", True))
        trash_mode = bool(settings.get("trash_mode", True))
        want_snapshot = bool(settings.get("snapshot_before_delete", False))

        def start(password):
            def worker():
                lines: list[str] = []

                def log(msg):
                    lines.append(str(msg))
                    self._append(str(msg) + "\n")

                result = self_uninstall.run_self_uninstall(
                    remove_leftovers=remove_leftovers,
                    delete_appimage=delete_appimage,
                    include_system=include_system,
                    trash=trash_mode,
                    snapshot=want_snapshot,
                    snapshot_manager=self._selected_snapshot_manager(),
                    sudo_password=password,
                    dry_run=False,
                    max_results=int(settings.get("max_results", 200)),
                    max_depth=int(settings.get("max_depth", 3)),
                    should_stop=self._stop_event.is_set,
                    log=log,
                    logger=get_logger("self_uninstall"),
                )
                GLib.idle_add(self._on_self_uninstall_finished, result)

            self._launch(worker)

        # Native/snap package removal + scanner leftovers + system app data
        # may need privileges. Prompt once for sudo when not root.
        try:
            euid = os.geteuid()
        except (AttributeError, OSError):
            euid = 1
        if euid != 0:
            self._run_privileged(start, False)
        else:
            start(None)

    def _on_self_uninstall_finished(self, result):
        """Success only closes; failure keeps app open + reports."""
        try:
            self._set_running(False)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_self_uninstall_finished", _exc)
        if not result.ok:
            msg = "Uninstall did not fully complete. See output.\n" + "\n".join(result.errors[:10])
            self._on_error(msg)
            self._append("\nUninstall errors:\n" + "\n".join(result.errors) + "\n")
            return False  # keep app open
        # success confirmation popup, then close
        try:
            self.mtp.stop()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_self_uninstall_finished", _exc)
        dialog = Adw.AlertDialog(
            heading="Uninstall complete",
            body=(
                f"Package Purger was uninstalled ({result.kind}). "
                f"Removed {len(result.removed_packages)} package(s), "
                f"{len(result.removed_leftovers)} leftover path(s), "
                f"{len(result.removed_app_data)} app-data path(s). Closing."
            ),
        )
        dialog.add_response("close", "Close")
        dialog.set_default_response("close")
        dialog.set_close_response("close")
        dialog.connect("response", lambda *_: self._quit_after_self_uninstall())
        dialog.present(self)
        return False

    def _quit_after_self_uninstall(self):
        try:
            self.mtp.stop()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
        # `PackagePurgerWindow` has no `quit`; quit the Gtk application.
        app = None
        try:
            app = self.get_application()
        except Exception:
            app = None
        try:
            if app is not None:
                app.quit()
                return
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
        try:
            self.close()  # fallback
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
def _show_unsupported(app):
    # Unsupported distros still get correct app icon (no silent icon loss).
    try:
        app_icons.ensure_user_install()
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_show_unsupported", _exc)
    install_icons()
    install_wm_class()
    Gtk.Window.set_default_icon_name(app_icons.ICON_NAME)
    win = Adw.ApplicationWindow(application=app)
    try:
        win.set_icon_name(app_icons.ICON_NAME)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_show_unsupported", _exc)
    win.set_title("Package Purger")
    win.set_default_size(560, 360)
    page = Adw.StatusPage(
        icon_name="dialog-warning-symbolic",
        title="Unsupported operating system",
        description=(
            "Package Purger supports Arch (pacman), Debian/Ubuntu (apt), "
            "Fedora/RHEL (dnf), openSUSE (zypper), and Alpine (apk)."
        ),
    )
    win.set_content(page)
    win.present()


def main(argv=None) -> int:
    install_excepthook()
    setup_logging()
    try:
        from gi.repository import GLib

        GLib.set_prgname(app_icons.WM_INSTANCE)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "main", _exc)
    # process name `python3` -> `package-purger` (GNOME System Monitor Processes/Resources)
    app_icons.set_process_name(app_icons.WM_INSTANCE)
    if not os_detect.is_supported():
        get_logger("gui").warning("unsupported operating system")
        app = Adw.Application(application_id=app_icons.APP_ID)
        app.connect("activate", _show_unsupported)
        app.run([])
        return 1
    get_logger("gui").info("starting GUI")
    app = PackagePurgerApp()
    return app.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
