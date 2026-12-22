"""Compact Settings action button helper."""

from __future__ import annotations

from typing import Any

from gi.repository import Gtk


def settings_action_button(label: str, callback: Any, destructive: bool = False, tooltip: str | None = None):
    """Build a compact text action button for a Settings option row."""
    button = Gtk.Button(label=label)
    button.add_css_class("compact-action")
    button.set_valign(Gtk.Align.CENTER)
    if destructive:
        button.add_css_class("destructive-action")
    if tooltip:
        button.set_tooltip_text(tooltip)
    if callback is not None:
        button.connect("clicked", callback)
    return button
