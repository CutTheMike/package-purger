"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import subprocess
from pathlib import Path

from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Gdk, Gio, Gtk


class MenusMixin:
    """Window methods for :mod:`package_purger.gui.widgets.menus`."""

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
        btn = Gtk.Button(label=_("Open in file manager"))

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
                self._append(_("Open in file manager failed: %(error)s\n") % {"error": exc})
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_open_in_file_manager", _exc)
