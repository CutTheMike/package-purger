"""Central GTK/libadwaita imports with pinned API versions."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

__all__ = ["Adw", "Gdk", "Gio", "GLib", "GObject", "Gtk", "Pango"]
