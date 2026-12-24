"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .. import config as app_config
from .. import text as ui_text
from ..log_setup import get_logger
from .constants import (
    NAMED_COLOR_MAP,
    TEXT_SCALE_SYSTEM_LABEL,
    TEXT_SCALE_VALUES,
    THEME_SYSTEM,
    THEME_SYSTEM_LABEL,
    _ACCENT_NAMES,
    _REMOTE_URL_RE,
    _THEME_EMOJI_RE,
)
from .gtk import Adw, Gdk, Gtk

COMPACT_ACTION_CSS = ".compact-action { min-height: 28px; padding: 2px 10px; font-size: 0.9em; }"
























def _clean_theme_name(name: str) -> str:
    """Normalize a theme name for matching: strip emoji + trim."""
    if name is None:
        return ""
    return _THEME_EMOJI_RE.sub("", str(name)).strip(" -_").strip()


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


class ThemeMixin:
    """Window methods for :mod:`package_purger.gui.themes`."""

    def _apply_compact_action_css(self):
        """Install app CSS for compact Settings option-row action buttons."""
        try:
            display = self.get_display() if hasattr(self, "get_display") else Gdk.Display.get_default()
            if display is None:
                display = Gdk.Display.get_default()
            if display is None:
                return
            old_provider = getattr(self, "_compact_action_css_provider", None)
            if old_provider is not None:
                try:
                    Gtk.StyleContext.remove_provider_for_display(display, old_provider)
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "_apply_compact_action_css", _exc)
            provider = Gtk.CssProvider()
            provider.load_from_string(COMPACT_ACTION_CSS)
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
            self._compact_action_css_provider = provider
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_apply_compact_action_css", _exc)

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
        candidates.append(Path(__file__).resolve().parents[1] / "data" / "themes")
        candidates.append(Path(__file__).resolve().parents[2] / "themes")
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
        names = [ui_text.auto_system_label()]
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
