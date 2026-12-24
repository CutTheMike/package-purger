"""GUI icon resolution + cache."""
from __future__ import annotations

import os

from .. import icons as app_icons
from .. import pkg_icons
from ..log_setup import get_logger
from .constants import WM_CLASS, _ICON_RESOLVE_CACHE
from .gtk import Gdk, Gtk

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

def _asset_path(name: str):
    """Find a bundled asset (packaged data first, then repo assets)."""
    return app_icons.asset_path(name)


class IconMixin:
    """Window methods for :mod:`package_purger.gui.icons`."""

    PKG_ICON_SIZE: int

    def _set_button_icon(self, button, icon_name):
        """Prepend a symbolic icon to a button with a label."""
        label_text = button.get_label() or ""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=label_text))
        button.set_child(box)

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

    def _resolve_distro_icon(self, info=None):
        candidates = []
        try:
            from package_purger import os_detect as _os_detect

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
