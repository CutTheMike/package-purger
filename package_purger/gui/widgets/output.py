"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import re
import threading
from typing import Any

from ... import config as app_config
from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Adw, GLib, Gtk
from ..helpers import _mib_label


class OutputMixin:
    """Window methods for :mod:`package_purger.gui.widgets.output`."""

    _on_error: Any

    def _build_output_panel(self):
        """Collapsible global activity log for operation output."""
        expander = Gtk.Expander(label=_("Activity log"))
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
        self._global_cancel_btn = Gtk.Button(label=_("Cancel operation"))
        self._global_cancel_btn.add_css_class("destructive-action")
        self._global_cancel_btn.set_halign(Gtk.Align.END)
        self._global_cancel_btn.set_visible(False)
        self._global_cancel_btn.connect("clicked", self._on_request_cancel)
        box.append(self._global_cancel_btn)
        expander.set_child(box)
        return expander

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
            action = _("moved to trash") if space_match.group(1).lower() == "moved to trash" else _("freed")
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
