"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import platform
import subprocess
from pathlib import Path

from ... import __version__
from ... import config as app_config
from ... import i18n, journal, os_detect, paths, snapshots, trash
from ... import text as ui_text
from ...i18n import _
from typing import Any
from ...log_setup import get_log_dir, get_log_file, get_logger, setup_logging
from ...privilege import privileged
from ..constants import (
    PACKAGE_GITHUB_URL,
    TEXT_SCALE_SYSTEM_LABEL,
    THEME_SYSTEM,
    THEME_SYSTEM_LABEL,
    _ABOUT_HEADER_CSS,
)
from ..gtk import Adw, Gdk, GLib, Gtk
from ..helpers import _open_first_existing, _open_uri
from ..icons import _asset_path
from ..themes import _clean_theme_name, _coerce_text_scale
from ..widgets.buttons import settings_action_button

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


class SettingsTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.settings`."""

    _append: Any
    _confirm: Any
    _toast: Any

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

        title = Gtk.Label(label=_("Settings"))
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        page.append(title)
        desc = Gtk.Label(label=_("Application and system settings."))
        desc.set_halign(Gtk.Align.START)
        desc.set_wrap(True)
        page.append(desc)

        self.settings_box = page
        self._apply_compact_action_css()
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
        # Display-level provider to avoid Gtk.Widget.get_style_context deprecation (AUD-8).
        old_provider = getattr(self, "_settings_sidebar_css_provider", None)
        old_display = getattr(self, "_settings_sidebar_css_display", None)
        if old_provider is not None and old_display is not None:
            try:
                Gtk.StyleContext.remove_provider_for_display(old_display, old_provider)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_build_settings_page", _exc)
        display = switcher.get_display() or Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, settings_sidebar_css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            )
        self._settings_sidebar_css_provider = settings_sidebar_css
        self._settings_sidebar_css_display = display
        switcher.set_stack(view_stack)
        self.settings_view_switcher = switcher
        settings_search = Gtk.SearchEntry(placeholder_text=_("Search settings"))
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
        settings_content = Gtk.Overlay()
        settings_content.set_child(view_stack)
        no_match_label = Gtk.Label(label=_("No settings match"))
        no_match_label.add_css_class("dim-label")
        no_match_label.set_halign(Gtk.Align.CENTER)
        no_match_label.set_valign(Gtk.Align.CENTER)
        no_match_label.set_vexpand(True)
        no_match_label.set_hexpand(True)
        no_match_label.set_can_target(False)
        no_match_label.set_visible(False)
        settings_content.add_overlay(no_match_label)
        self.settings_no_match_label = no_match_label
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(settings_content)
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

        self.stack.add_titled_with_icon(page, "settings", _("Settings"), "preferences-system-symbolic")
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
        page = Adw.PreferencesPage(title=_("System Info"))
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
        header_row = Adw.ActionRow(title=name or _("Unknown"))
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
            rows.append((_("Distro ID"), distro_id))
            rows.append((_("Family"), family))
            rows.append((_("Package manager"), package_manager))
            rows.append((_("Package Purger support"), _("Yes") if supported else _("No")))
            version_id = os_release.get("VERSION_ID")
            if version_id:
                rows.append((_("Version ID"), version_id))
        rows.append((_("Kernel"), platform.release()))
        rows.append((_("Architecture"), platform.machine()))

        snap_cap = None
        try:
            snap_cap = snapshots.snapshot_support()
            snapshot_supported = self._snapshot_capability_available(snap_cap)
        except Exception:
            snapshot_supported = False
        rows.append((_("Snapshot supported"), _("Yes") if snapshot_supported else _("No")))
        if snapshot_supported and snap_cap is not None:
            if snap_cap.manager:
                rows.append((_("Snapshot manager"), snap_cap.manager))
            if snap_cap.fs_snapshots:
                rows.append((_("Snapshot type"), snap_cap.fs_snapshots))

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
            title=_("Remote Control (MTP)"),
            description=_("Local HTTP API for scripts and tools. Listens on 127.0.0.1 only."),
        )
        if hasattr(page, "add"):
            page.add(group)
        else:
            page.append(group)

        self.mtp_enable = Adw.SwitchRow(title=_("Enable server"), subtitle=_("Requires the username and password below"))
        self.mtp_enable.connect("notify::active", self._on_mtp_toggle)
        group.add(self.mtp_enable)

        adjustment = Gtk.Adjustment(
            value=settings["port"],
            lower=1024,
            upper=65535,
            step_increment=1,
            page_increment=10,
        )
        self.mtp_port = Adw.SpinRow(title=_("Port"), adjustment=adjustment, digits=0)
        group.add(self.mtp_port)
        self.mtp_port.connect("notify::value", self._on_mtp_port_changed)

        self.mtp_user = Adw.EntryRow(title=_("Username"))
        self.mtp_user.set_text(settings["username"])
        self.mtp_user.connect("notify::text", self._on_mtp_user_changed)
        group.add(self.mtp_user)

        self.mtp_password = Gtk.PasswordEntry()
        self.mtp_password.set_show_peek_icon(True)
        self.mtp_password.set_hexpand(True)
        self.mtp_password.set_property("placeholder-text", _("Leave blank to keep current"))
        password_row = Adw.ActionRow(title=_("Password"))
        password_row.add_suffix(self.mtp_password)
        self.mtp_password.connect("activate", self._on_mtp_password)
        group.add(password_row)

        self.mtp_status = Adw.ActionRow(title=_("Status"), subtitle=_("Stopped"))
        group.add(self.mtp_status)

        curl_row = Adw.ActionRow(title=_("Example request"))
        curl_row.set_subtitle(_("curl -u user:pass http://127.0.0.1:8080/list_tasks"))
        self.mtp_curl_row = curl_row
        group.add(curl_row)
        curl_button = settings_action_button(_("Copy curl example"), self._copy_curl_example)
        curl_row.add_suffix(curl_button)
        self._refresh_mtp_curl()

        gui = app_config.gui_settings()
        start_row = Adw.SwitchRow(title=_("Start on launch"), subtitle=_("Requires stored credentials"))
        start_row.set_active(bool(gui.get("mtp_start_on_launch", False)))
        start_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("mtp_start_on_launch", row.get_active())
        )
        group.add(start_row)
        self.mtp_start_row = start_row

        destructive_row = Adw.SwitchRow(title=_("Allow destructive tasks"), subtitle=_("Read-only tasks always allowed"))
        destructive_row.set_active(bool(gui.get("mtp_allow_destructive", False)))
        destructive_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("mtp_allow_destructive", row.get_active())
        )
        group.add(destructive_row)
        self.mtp_allow_destructive_row = destructive_row

        log_size_adjustment = Gtk.Adjustment(
            value=int(gui.get("mtp_log_size", 50)), lower=10, upper=500, step_increment=10, page_increment=50
        )
        log_size_row = Adw.SpinRow(title=_("Request log size"), adjustment=log_size_adjustment, digits=0)
        log_size_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("mtp_log_size", int(row.get_value()))
        )
        group.add(log_size_row)
        self.mtp_log_size_row = log_size_row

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
                    self._set_mtp_status(_("Listening on http://127.0.0.1:%(port)s") % {"port": bound})
                    self._start_mtp_watchdog()
                except Exception as exc:
                    if hasattr(self, "mtp_enable"):
                        self._set_mtp_switch(False)
                    self._set_mtp_status(_("Stopped: %(error)s") % {"error": exc})
            else:
                self._set_mtp_status(_("Stopped: configure username and password first"))
        elif hasattr(self, "mtp_status"):
            self._set_mtp_status(
                _("Listening on http://127.0.0.1:%(port)s") % {"port": self.mtp.port}
                if self.mtp.running
                else _("Stopped")
            )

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
        self._toast(_("Curl example copied."))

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
            self._set_mtp_status(_("Stopped"))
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
            self._set_mtp_status(_("Stopped: %(error)s") % {"error": exc})
            self.mtp_password.set_text("")
            return
        self._set_mtp_status(_("Listening on http://127.0.0.1:%(port)s") % {"port": bound_port})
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
            self._set_mtp_status(_("Stopped: %(error)s") % {"error": exc})
            self.mtp_password.set_text("")
            return
        # persist port (and keep stored credentials) so it survives restart
        try:
            settings = app_config.mtp_settings()
            app_config.save_mtp_settings(bound_port, settings["username"], None)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_mtp_port_changed", _exc)
        self._set_mtp_status(_("Listening on http://127.0.0.1:%(port)s") % {"port": bound_port})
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

    def _filter_settings(self, *_args):
        """Filter Settings subtabs by title, group, row title/subtitle and text.

        AUD-16: Iterate visible stack pages instead of hardcoded subtab tuple;
        add no-match placeholder when query yields no results.
        """
        stack = getattr(self, "settings_view_stack", None)
        if stack is None:
            return
        query = ""
        try:
            query = self.settings_search.get_text().strip().lower()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_filter_settings", _exc)
        matched = False
        try:
            pages = stack.get_pages()
            for index in range(pages.get_n_items()):
                page = pages.get_item(index)
                name = page.get_name() or ""
                title = page.get_title() or name
                child = page.get_child()
                haystack = " ".join((name, str(title), self._settings_widget_text(child))).lower()
                is_match = not query or query in haystack
                page.set_visible(is_match)
                if is_match:
                    matched = True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_filter_settings", _exc)
        placeholder = getattr(self, "settings_no_match_label", None)
        if placeholder is not None:
            placeholder.set_visible(bool(query) and not matched)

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

    def _build_preferences_pages(self, settings, container):
        """Organized Settings tab; ordered groups per docs/gui-guide.md:

        Appearance, Behavior, Scanning, Safety, Backup & Recovery,
        Remote Control, Notifications, Diagnostics, System Info, About.
        """
        _save = self._save_gui_setting

        # 1. Appearance
        appearance = Adw.PreferencesPage(title=_("Appearance"))
        theme_group = Adw.PreferencesGroup(title=_("Theme"))
        mode_row = Adw.ComboRow(title=_("Color mode"))
        mode_row.set_model(Gtk.StringList.new([ui_text.auto_system_label(), _("Light"), _("Dark")]))
        theme_group.add(mode_row)
        # single theme option; applies the light or dark variant per color mode
        theme_row = Adw.ComboRow(title=_("Theme"))
        theme_row.set_model(Gtk.StringList.new(self._theme_names()))
        theme_group.add(theme_row)
        # Custom accent color, applied over the theme's own accent.
        # Order: [COLOR PICKER] [TOGGLE SWITCHER]. Picker stays visible but
        # grayed-out until toggle on. Auto (System) uses system accent.
        custom_accent_row = Adw.ActionRow(title=_("Custom accent color"), subtitle=_("Override the theme accent; app-only"))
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
        appearance.add(theme_group)
        language_group = Adw.PreferencesGroup(title=_("Language"))
        language_row = Adw.ComboRow(title=_("Language"))
        language_entries = i18n.available_languages()
        self._language_codes = ["auto"] + [lang.code for lang in language_entries]
        language_labels = [ui_text.auto_system_label()] + [lang.name for lang in language_entries]
        language_row.set_model(Gtk.StringList.new(language_labels))
        saved_language = settings.get("language", "auto")
        language_row.set_selected(
            self._language_codes.index(saved_language) if saved_language in self._language_codes else 0
        )
        language_group.add(language_row)
        appearance.add(language_group)
        self.settings_language_row = language_row
        window_group = Adw.PreferencesGroup(title=_("Window"))
        remember_row = Adw.SwitchRow(title=_("Remember window size"))
        remember_row.set_active(bool(settings.get("remember_window", True)))
        remember_row.connect("notify::active", lambda row, pspec: self._on_remember_window(row.get_active()))
        self.settings_remember_row = remember_row
        window_group.add(remember_row)

        remember_tab_row = Adw.SwitchRow(title=_("Remember last tab"))
        remember_tab_row.set_active(bool(settings.get("remember_last_tab", True)))
        remember_tab_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("remember_last_tab", row.get_active())
        )
        window_group.add(remember_tab_row)
        self.settings_remember_last_tab_row = remember_tab_row

        remember_settings_row = Adw.SwitchRow(title=_("Remember last Settings subtab"))
        remember_settings_row.set_active(bool(settings.get("remember_last_settings_tab", True)))
        remember_settings_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("remember_last_settings_tab", row.get_active())
        )
        window_group.add(remember_settings_row)

        appearance.add(window_group)

        accessibility_group = Adw.PreferencesGroup(title=_("Accessibility"))
        compact_row = Adw.SwitchRow(title=_("Compact density"))
        compact_row.set_active(bool(settings.get("compact", False)))
        compact_row.connect(
            "notify::active",
            lambda row, pspec: (self._save_gui_setting("compact", row.get_active()), self._apply_theme()),
        )
        accessibility_group.add(compact_row)

        motion_row = Adw.ComboRow(title=_("Reduce motion"))
        motion_values = ["system", "on", "off"]
        motion_row.set_model(Gtk.StringList.new([ui_text.auto_system_label(), _("On"), _("Off")]))
        motion_row.set_selected(
            motion_values.index(settings.get("reduce_motion", "system"))
            if settings.get("reduce_motion", "system") in motion_values
            else 0
        )
        motion_row.connect("notify::selected", self._on_reduce_motion_changed)
        self.settings_motion_row = motion_row
        accessibility_group.add(motion_row)

        scale_row = Adw.ComboRow(title=_("Text scale"))
        scale_values = [ui_text.auto_system_label(), "100", "110", "125", "150"]
        scale_row.set_model(Gtk.StringList.new(scale_values))
        raw_scale = settings.get("text_scale", "system")
        coerced = _coerce_text_scale(raw_scale)
        selected_label = ui_text.auto_system_label() if coerced is None else str(coerced)
        scale_row.set_selected(scale_values.index(selected_label) if selected_label in scale_values else 0)
        scale_row.connect("notify::selected", self._on_text_scale_changed)
        self.settings_text_scale_row = scale_row
        accessibility_group.add(scale_row)
        appearance.add(accessibility_group)

        self._add_settings_subtab(
            container, appearance, "appearance", _("Appearance"), "preferences-desktop-appearance-symbolic"
        )

        # 2. Behavior
        behavior = Adw.PreferencesPage(title=_("Behavior"))
        behavior_group = Adw.PreferencesGroup(title=_("Behavior"))
        trash_row = Adw.SwitchRow(
            title=_("Move leftovers + AppImages to trash"),
            subtitle=_("Leftovers + AppImages only; package uninstall permanent; Flatpak `--delete-data` permanent"),
        )
        trash_row.set_active(bool(settings.get("trash_mode", True)))
        behavior_group.add(trash_row)
        snapshot_row = Adw.SwitchRow(title=_("Create snapshot before deleting"))
        snapshot_row.set_active(bool(settings.get("snapshot_before_delete", False)))
        behavior_group.add(snapshot_row)
        self.settings_snapshot_row = snapshot_row
        ask_row = Adw.SwitchRow(title=_("Ask before deleting"))
        ask_row.set_active(bool(settings.get("ask_before_delete", True)))
        ask_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("ask_before_delete", row.get_active())
        )
        behavior_group.add(ask_row)
        system_row = Adw.SwitchRow(title=_("Include system roots"))
        system_row.set_active(bool(settings.get("include_system_roots", True)))
        behavior_group.add(system_row)
        deep_row = Adw.SwitchRow(title=_("Default deep search"))
        deep_row.set_active(bool(settings.get("deep_search", False)))
        behavior_group.add(deep_row)
        unknown_row = Adw.SwitchRow(title=_("Show unknown entries"))
        unknown_row.set_active(bool(settings.get("show_unknown", False)))
        behavior_group.add(unknown_row)
        preselect_row = Adw.SwitchRow(title=_("Preselect scan results"))
        preselect_row.set_active(bool(settings.get("preselect_packages", False)))
        behavior_group.add(preselect_row)
        auto_refresh_row = Adw.SwitchRow(title=_("Auto-refresh lists after delete"))
        auto_refresh_row.set_active(bool(settings.get("auto_refresh_after_delete", True)))
        behavior_group.add(auto_refresh_row)
        behavior.add(behavior_group)
        self._add_settings_subtab(container, behavior, "behavior", _("Behavior"), "preferences-system-symbolic")

        # 3. Scanning
        scanning = Adw.PreferencesPage(title=_("Scanning"))
        scanning_group = Adw.PreferencesGroup(title=_("Scanning"))
        max_results_row = Adw.SpinRow.new_with_range(20, 2000, 10)
        max_results_row.set_title(_(ui_text.MAX_RESULTS))
        max_results_row.set_subtitle(
            _("Per package; caps leftovers found, not packages removed; scan shows limit reached")
        )
        max_results_row.set_value(int(settings.get("max_results", 200)))
        scanning_group.add(max_results_row)
        max_depth_row = Adw.SpinRow.new_with_range(1, 10, 1)
        max_depth_row.set_title(_(ui_text.MAX_DEPTH))
        max_depth_row.set_subtitle(_("Deep-search recursion depth per user root; no effect unless Deep search is on"))
        max_depth_row.set_value(int(settings.get("max_depth", 3)))
        scanning_group.add(max_depth_row)
        scanning.add(scanning_group)
        self._add_settings_subtab(container, scanning, "scanning", _("Scanning"), "system-search-symbolic")

        # 4. Safety
        safety = Adw.PreferencesPage(title=_("Safety"))
        safety_group = Adw.PreferencesGroup(title=_("Safety"))

        policy_row = Adw.ComboRow(title=_("Snapshot failure policy"))
        policy_values = ["abort", "continue"]
        policy_row.set_model(Gtk.StringList.new([_("Abort"), _("Continue")]))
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
        retention_row = Adw.SpinRow(title=_("Journal retention"), adjustment=retention_adjustment, digits=0)
        retention_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("journal_retention", int(row.get_value()))
        )
        safety_group.add(retention_row)

        critical_row = Adw.SwitchRow(title=_("Warn about critical packages"))
        critical_row.set_active(bool(settings.get("warn_critical_packages", True)))
        critical_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("warn_critical_packages", row.get_active())
        )
        safety_group.add(critical_row)
        self.settings_warn_critical_row = critical_row

        # Relax systemd unit cleanup (off by default; risk popup when enabling).
        systemd_row = Adw.SwitchRow(
            title=_("Relax systemd unit cleanup"),
            subtitle=_("Allow purging orphaned unit files in /etc/systemd/system; "
            "systemd roots, *.wants/*.requires/*.masked and *.d stay protected."),
        )
        systemd_row.set_active(bool(settings.get("relax_systemd_units", False)))
        systemd_row.connect("notify::active", self._on_relax_systemd_toggled)
        safety_group.add(systemd_row)

        safety.add(safety_group)

        # User-added protected paths: never deleted, including everything inside.
        user_protected_group = Adw.PreferencesGroup(
            title=_("Your protected paths"),
            description=_("Paths you add here are never deleted, together with everything inside them."),
        )
        self._user_protected_group = user_protected_group
        self._user_protected_rows = []
        add_row = Adw.EntryRow(title=_("Add a protected path"))
        add_row.set_input_purpose(Gtk.InputPurpose.FREE_FORM)
        add_row.connect("entry-activated", lambda row: self._add_user_protected_path(row.get_text()))
        add_button = settings_action_button(
            _("Add"), lambda _b: self._add_user_protected_path(add_row.get_text())
        )
        add_row.add_suffix(add_button)
        browse_button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER)
        browse_button.add_css_class("flat")
        browse_button.add_css_class("compact-action")
        browse_button.set_tooltip_text(_("Choose a folder"))
        browse_button.connect("clicked", lambda _b: self._browse_protected_path(add_row))
        add_row.add_suffix(browse_button)
        user_protected_group.add(add_row)
        self._user_protected_add_row = add_row
        safety.add(user_protected_group)
        self._refresh_user_protected_rows()

        protected = list(paths.PROTECTED_ROOTS) + list(paths.PROTECTED_SUBTREES)
        protected_group = Adw.PreferencesGroup(title=_("Protected paths"), description=_("Built-in; always protected"))
        for protected_path in protected:
            protected_group.add(Adw.ActionRow(title=str(protected_path)))
        safety.add(protected_group)
        self._add_settings_subtab(container, safety, "safety", _("Safety"), "security-high-symbolic")

        # 5. Backup & Recovery
        backup = Adw.PreferencesPage(title=ui_text.backup_recovery_markup())
        backup_group = Adw.PreferencesGroup(title=ui_text.backup_recovery_markup())

        managers = ["auto"] + snapshots.available_managers()
        manager_row = Adw.ComboRow(title=_("Snapshot manager"))
        manager_row.set_model(Gtk.StringList.new([_("Auto")] + [m[:1].upper() + m[1:] for m in managers[1:]]))
        manager = settings.get("snapshot_manager", "auto")
        manager_row.set_selected(managers.index(manager) if manager in managers else 0)
        manager_row.connect("notify::selected", self._on_snapshot_manager_changed)
        backup_group.add(manager_row)
        self.settings_snapshot_manager_row = manager_row

        snapshot_button_row = Adw.ActionRow(
            title=_("Create snapshot now"), subtitle=_("Uses selected manager; requires system snapshot support")
        )
        snapshot_button = settings_action_button(_("Create"), self._create_snapshot_now)
        snapshot_button_row.add_suffix(snapshot_button)
        backup_group.add(snapshot_button_row)
        self.settings_snapshot_button_row = snapshot_button_row
        self.settings_snapshot_button = snapshot_button

        overwrite_row = Adw.ComboRow(title=_("Restore overwrite policy"))
        overwrite_values = ["ask", "never", "always"]
        overwrite_row.set_model(Gtk.StringList.new([_("Ask"), _("Never"), _("Always")]))
        overwrite = settings.get("restore_overwrite", "ask")
        overwrite_row.set_selected(overwrite_values.index(overwrite) if overwrite in overwrite_values else 0)
        overwrite_row.connect("notify::selected", self._on_restore_overwrite_changed)
        self.settings_overwrite_row = overwrite_row
        backup_group.add(overwrite_row)

        restore_system_row = Adw.SwitchRow(title=_("Show system paths in restore"))
        restore_system_row.set_active(bool(settings.get("restore_system_paths", False)))
        restore_system_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("restore_system_paths", row.get_active())
        )
        backup_group.add(restore_system_row)

        trash_days_adjustment = Gtk.Adjustment(
            value=int(settings.get("trash_auto_empty_days", 0)), lower=0, upper=90, step_increment=1, page_increment=7
        )
        trash_days_row = Adw.SpinRow(
            title=_("Auto-empty trash after (days; 0 off)"), adjustment=trash_days_adjustment, digits=0
        )
        trash_days_row.connect(
            "notify::value", lambda row, pspec: self._save_gui_setting("trash_auto_empty_days", int(row.get_value()))
        )
        backup_group.add(trash_days_row)

        trash_row = Adw.ActionRow(title=_("Open trash folder"), subtitle=_("User trash only"))
        trash_button = settings_action_button(_("Open"), self._open_trash_folder)
        trash_row.add_suffix(trash_button)
        backup_group.add(trash_row)

        journal_row = Adw.ActionRow(title=_("Open journal"), subtitle=str(journal.journal_path()))
        journal_button = settings_action_button(_("Open"), self._open_journal_folder)
        journal_row.add_suffix(journal_button)
        backup_group.add(journal_row)

        clear_journal_row = Adw.ActionRow(title=_("Clear journal"), subtitle=_("Destructive; confirmation required"))
        clear_journal_button = settings_action_button(_("Clear…"), self._clear_journal, destructive=True)
        clear_journal_row.add_suffix(clear_journal_button)
        backup_group.add(clear_journal_row)
        backup.add(backup_group)
        self._add_settings_subtab(container, backup, "backup", _(ui_text.BACKUP_RECOVERY), "document-save-symbolic")

        # 6. Remote Control (MTP is on this Settings subtab)
        remote = Adw.PreferencesPage(title=_("Remote Control"))
        remote_group = Adw.PreferencesGroup(title=_("Remote Control"), description=_("MTP server configured below."))
        remote.add(remote_group)
        self._add_settings_subtab(container, remote, "remote", _("Remote Control"), "network-server-symbolic")
        self._build_mtp_group(remote)  # Remote Control (MTP) on Settings subtab

        # 7. Notifications
        notifications = Adw.PreferencesPage(title=_("Notifications"))
        notifications_group = Adw.PreferencesGroup(title=_("Notifications"))
        finish_row = Adw.SwitchRow(
            title=_("Notify when an operation finishes"), subtitle=_("Desktop notification when unfocused")
        )
        finish_row.set_active(bool(settings.get("notify_on_finish", True)))
        finish_row.connect(
            "notify::active", lambda row, pspec: self._save_gui_setting("notify_on_finish", row.get_active())
        )
        notifications_group.add(finish_row)
        self.settings_notify_finish_row = finish_row

        duration_row = Adw.ComboRow(title=_("Toast duration"))
        duration_values = ["short", "long"]
        duration_row.set_model(Gtk.StringList.new([_("Short"), _("Long")]))
        duration = settings.get("toast_duration", "short")
        duration_row.set_selected(duration_values.index(duration) if duration in duration_values else 0)
        duration_row.connect("notify::selected", self._on_toast_duration_changed)
        notifications_group.add(duration_row)
        self.settings_toast_duration_row = duration_row

        toast_row = Adw.SwitchRow(title=_("Show toasts on error"))
        toast_row.set_active(bool(settings.get("toast_on_error", True)))
        notifications_group.add(toast_row)
        output_row = Adw.SwitchRow(title=_("Show output on error"))
        output_row.set_active(bool(settings.get("show_output_on_error", True)))
        notifications_group.add(output_row)
        notifications.add(notifications_group)
        self._add_settings_subtab(container, notifications, "notifications", _("Notifications"), "notifications-symbolic")

        # 8. Diagnostics
        diagnostics = Adw.PreferencesPage(title=_("Diagnostics"))
        diagnostics_group = Adw.PreferencesGroup(title=_("Diagnostics"))

        log_level_row = Adw.ComboRow(title=_("Log level"))
        log_levels = ["debug", "info", "warning", "error"]
        log_level_row.set_model(Gtk.StringList.new([_("Debug"), _("Info"), _("Warning"), _("Error")]))
        log_level = settings.get("log_level", "info")
        log_level_row.set_selected(log_levels.index(log_level) if log_level in log_levels else 1)
        log_level_row.connect("notify::selected", self._on_log_level_changed)
        diagnostics_group.add(log_level_row)
        self.settings_log_level_row = log_level_row

        open_log_row = Adw.ActionRow(title=_("Open log file"), subtitle=str(get_log_file()))
        open_log_button = settings_action_button(_("Open"), self._open_log_file)
        open_log_row.add_suffix(open_log_button)
        diagnostics_group.add(open_log_row)

        reset_row = Adw.ActionRow(title=_("Reset all settings"), subtitle=_("Keeps MTP password"))
        reset_button = settings_action_button(
            _("Reset…"),
            lambda *_args: self._confirm(
                _("Reset all settings? This cannot be undone."),
                lambda ok: ok and self._reset_settings(),
            ),
            destructive=True,
        )
        reset_row.add_suffix(reset_button)
        diagnostics_group.add(reset_row)
        self.settings_reset_button = reset_button
        self.settings_reset_row = reset_row

        copy_row = Adw.ActionRow(title=_("Copy diagnostics"))
        copy_button = settings_action_button(_("Copy"), self._copy_diagnostics)
        copy_row.add_suffix(copy_button)
        diagnostics_group.add(copy_row)

        log_row = Adw.ActionRow(title=_("Open log folder"))
        log_button = settings_action_button(_("Open"), self._open_log_folder)
        log_row.add_suffix(log_button)
        diagnostics_group.add(log_row)

        config_row = Adw.ActionRow(title=_("Config path"), subtitle=str(app_config.config_path()))
        config_button = settings_action_button(_("Open folder"), self._open_config_folder)
        copy_config_button = settings_action_button(_("Copy path"), self._copy_config_path)
        config_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        config_actions.set_valign(Gtk.Align.CENTER)
        config_actions.append(config_button)
        config_actions.append(copy_config_button)
        config_row.add_suffix(config_actions)
        diagnostics_group.add(config_row)

        export_row = Adw.ActionRow(title=_("Export settings"), subtitle=_("JSON; no secrets"))
        export_button = settings_action_button(_("Export"), self._export_settings)
        export_row.add_suffix(export_button)
        diagnostics_group.add(export_row)

        import_row = Adw.ActionRow(title=_("Import settings"), subtitle=_("Validate before applying"))
        import_button = settings_action_button(_("Import"), self._import_settings)
        import_row.add_suffix(import_button)
        diagnostics_group.add(import_row)
        diagnostics.add(diagnostics_group)
        self._add_settings_subtab(
            container, diagnostics, "diagnostics", _("Diagnostics"), "applications-utilities-symbolic"
        )

        # 9. System Info
        system_info_page = Adw.PreferencesPage(title=_("System Info"))
        try:
            system_info_page.add(self._build_system_info_group())
        except Exception:
            # System info must not make Settings unusable on unusual platforms.
            get_logger(__name__).debug("settings system-info group build failed", exc_info=True)
        self._add_settings_subtab(container, system_info_page, "system-info", _("System Info"), "computer-symbolic")

        # 10. About
        about = Adw.PreferencesPage(title=_("About"))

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
                logo_button.set_tooltip_text(_("Package Purger on GitHub"))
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
        about_group = Adw.PreferencesGroup(title=_("Application"))
        about_group.add(Adw.ActionRow(title=_("Version"), subtitle=__version__))
        try:
            from package_purger.install_method import detect_install_method

            install_info = detect_install_method()
            install_subtitle = install_info.get("method") or _("Unknown")
            if install_info.get("detail"):
                install_subtitle = f"{install_subtitle} ({install_info['detail']})"
            about_group.add(Adw.ActionRow(title=_("Installed via"), subtitle=install_subtitle))
        except Exception:
            # Install-method detection must not make About unusable.
            get_logger(__name__).debug("about install-method detection failed", exc_info=True)
        # Local project links; no invented remote project URL.
        license_row = Adw.ActionRow(title=_("License"), subtitle=_("GPL-2.0-only"))
        license_button = settings_action_button(
            _("Open LICENSE"),
            lambda *_: self._open_paths_or_notify(
                [
                    str(Path(__file__).resolve().parents[2] / "LICENSE"),
                    "/usr/share/doc/package-purger/LICENSE",
                    "/usr/share/licenses/package-purger/LICENSE",
                ]
            ),
        )
        license_row.add_suffix(license_button)
        about_group.add(license_row)
        about.add(about_group)

        # Updates (WS-3).
        try:
            about.add(self._build_updates_group())
        except Exception:
            # Update UI must not make About unusable.
            get_logger(__name__).debug("about updates-group build failed", exc_info=True)

        # Runtime environment.
        env_group = Adw.PreferencesGroup(title=_("Environment"))
        env_group.add(Adw.ActionRow(title=_("GTK"), subtitle=f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}"))
        env_group.add(
            Adw.ActionRow(title=_("libadwaita"), subtitle=f"{Adw.get_major_version()}.{Adw.get_minor_version()}")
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

        self._add_settings_subtab(container, about, "about", _("About"), "help-about-symbolic")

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
        language_row.connect("notify::selected", self._on_language_changed)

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

    def _build_kofi_button(self):
        """Ko-fi support button, same as on the README."""
        button = Gtk.Button()
        button.add_css_class("flat")
        button.set_tooltip_text(_("Support me on Ko-fi"))
        try:
            button.update_property([Gtk.AccessibleProperty.LABEL], [_("Support me on Ko-fi")])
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
                button.set_label(_("Support me on Ko-fi"))
        else:
            button.set_label(_("Support me on Ko-fi"))
        button.connect("clicked", self._open_kofi)
        return button

    def _open_kofi(self, *_args):
        """Open the Ko-fi page in the user's default browser."""
        self._open_link(self.KOFI_URL)

    def _open_link(self, url):
        parent = self if isinstance(self, Gtk.Window) else None
        if not _open_uri(url, parent):
            self._append(_("Could not open %(url)s\n") % {"url": url})
            self._toast(_("Could not open %(url)s.") % {"url": url})
            return False
        return True

    def _open_paths_or_notify(self, candidates):
        if not _open_first_existing(candidates):
            self._append(_("Could not open file\n"))
            self._toast(_("Could not open file."))
            return False
        return True

    def _open_preferences(self):
        # Keep explicit swapped Settings + About window. This separate About
        # dialog contains System Info; Settings -> System Info is independent.
        if getattr(self, "preferences_dialog", None) is None:
            dialog = Adw.PreferencesDialog()
            dialog.set_title(_("About"))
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
            heading=_("Relax systemd unit cleanup?"),
            body=(
                _("Allows purging orphaned unit files in `/etc/systemd/system`. "
                "`/etc/systemd`, `/etc/systemd/system`, `*.wants`, `*.requires`, "
                "`*.masked`, and `*.d` stay protected. May require "
                "`systemctl daemon-reload`. No snapshot is guaranteed.")
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("ok", _("OK"))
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
        self._toast(_("Protected: %(path)s") % {"path": normalized})

    def _remove_user_protected_path(self, value):
        current = [p for p in self._user_protected_paths() if p != value]
        self._apply_extra_protected_paths(current)
        self._refresh_user_protected_rows()
        self._toast(_("Removed protected path."))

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
                remove_button.add_css_class("compact-action")
                remove_button.set_tooltip_text(_("Remove from protected paths"))
                remove_button.connect("clicked", lambda _b, value=user_path: self._remove_user_protected_path(value))
                row.add_suffix(remove_button)
                group.add(row)
                self._user_protected_rows.append(row)
        else:
            row = Adw.ActionRow(title=_("No extra protected paths"), subtitle=_("Add a folder or file below."))
            group.add(row)
            self._user_protected_rows.append(row)
        if add_row is not None:
            group.add(add_row)

    def _browse_protected_path(self, entry):
        """Open a folder chooser and fill *entry* with the chosen folder."""
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title(_("Choose a folder to protect"))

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
                _("Auto-empty trash older than %(days)s days? This permanently deletes trashed items.")
                % {"days": days},
                lambda ok: ok and self._apply_trash_retention(True),
            )
            return
        try:
            ok, msg = trash.empty_trash_older_than(days)
            self._append(_("Auto-empty trash older than %(days)s days: %(message)s\n") % {"days": days, "message": msg})
            try:
                self._toast(_("Trash auto-emptied (>%(days)s days).") % {"days": days})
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
        # GTK 4.14 (Ubuntu 24.04) segfaults in gtk_stack_remove when a
        # GtkStackSidebar is attached. Park the sidebar on a throwaway stack while
        # clearing/rebuilding, then reattach it.
        switcher = getattr(self, "settings_view_switcher", None)
        parked_stack = None
        if switcher is not None:
            parked_stack = getattr(self, "_settings_parked_stack", None)
            if parked_stack is None:
                parked_stack = Gtk.Stack()
                self._settings_parked_stack = parked_stack
            switcher.set_stack(parked_stack)
        try:
            self._clear_settings_container(stack)
            self._build_preferences_pages(app_config.gui_settings(), stack)
            self._apply_gui_settings_to_ui()
        finally:
            if switcher is not None and parked_stack is not None:
                switcher.set_stack(stack)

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
        self._toast(_("Settings reset. MTP password kept."))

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
        self._toast(_("Diagnostics copied."))

    def _on_log_level_changed(self, row, _pspec=None):
        values = ("debug", "info", "warning", "error")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "info"
        self._save_gui_setting("log_level", value)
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
        self._toast(_("Config path copied."))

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
        self._toast(_("Settings exported without secrets."))

    def _export_settings(self, *_args, path=None):
        if path is not None:
            self._write_settings_export(path)
            return
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title(_("Export settings"))
            dialog.set_initial_name("package-purger-settings.json")

            def saved(dlg, result):
                try:
                    file = dlg.save_finish(result)
                    target = file.get_path() if file is not None else None
                    if target:
                        self._write_settings_export(target)
                except Exception as exc:
                    self._on_error(_("Export failed: %(error)s") % {"error": exc})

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
        self._toast(_("Settings imported."))

    def _import_settings(self, *_args, path=None):
        if path is not None:
            try:
                self._apply_settings_import(path)
            except Exception as exc:
                self._on_error(_("Import failed: %(error)s") % {"error": exc})
            return
        try:
            dialog = Gtk.FileDialog.new()
            dialog.set_title(_("Import settings"))

            def chosen(dlg, result):
                try:
                    file = dlg.open_finish(result)
                    target = file.get_path() if file is not None else None
                    if target:
                        self._apply_settings_import(target)
                except Exception as exc:
                    self._on_error(_("Import failed: %(error)s") % {"error": exc})

            dialog.open(self, None, chosen)
        except Exception as exc:
            self._on_error(_("Import failed: %(error)s") % {"error": exc})

    def _open_log_folder(self, *_args):
        path = get_log_dir()
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _open_config_folder(self, *_args):
        path = app_config.config_path().parent
        path.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(path)])

    def _combo_row_string(self, row, default=""):
        """Read selected string from ComboRow's model (ComboRow has no get_string)."""
        try:
            model = row.get_model()
            selected = row.get_selected()
            if model is not None and selected >= 0:
                value = model.get_string(selected) or default
                if value in (THEME_SYSTEM_LABEL, ui_text.auto_system_label()):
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
        if wanted in (THEME_SYSTEM, THEME_SYSTEM_LABEL, ui_text.auto_system_label(), ""):
            wanted = THEME_SYSTEM
            wanted_clean = THEME_SYSTEM
        translated_wanted = _(wanted[:1].upper() + wanted[1:]) if wanted else wanted
        for index in range(count):
            try:
                candidate = model.get_string(index)
            except Exception:
                candidate = None
            if (
                candidate == wanted
                or candidate == translated_wanted
                or candidate in (THEME_SYSTEM_LABEL, ui_text.auto_system_label())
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
            language_row = getattr(self, "settings_language_row", None)
            if language_row is not None:
                codes = getattr(self, "_language_codes", ["auto"])
                saved_language = settings.get("language", "auto")
                language_row.set_selected(codes.index(saved_language) if saved_language in codes else 0)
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
                "settings_check_updates_switch": ("check_updates", True),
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
        values = ("short", "long")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "short"
        self._save_gui_setting("toast_duration", value)

    def _on_snapshot_policy_changed(self, row, _pspec=None):
        values = ("abort", "continue")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "abort"
        self._save_gui_setting("snapshot_failure_policy", value)

    def _on_snapshot_manager_changed(self, row, _pspec=None):
        values = ("auto", "timeshift", "snapper")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "auto"
        self._save_gui_setting("snapshot_manager", value)
        self._apply_snapshot_sensitivity()

    def _on_restore_overwrite_changed(self, row, _pspec=None):
        values = ("ask", "never", "always")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "ask"
        self._save_gui_setting("restore_overwrite", value)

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
                    self._toast(_("Snapshot created."))
                else:
                    self._on_error(_("Snapshot failed: %(error)s") % {"error": getattr(result, "message", "unknown error")})
            except Exception as exc:
                self._on_error(_("Snapshot failed: %(error)s") % {"error": exc})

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
                self._toast(_("Journal cleared."))
                try:
                    self._refresh_recovery()
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "clear", _exc)
            except Exception as exc:
                self._on_error(_("Could not clear journal: %(error)s") % {"error": exc})

        self._confirm(_("Clear journal? This cannot be undone."), clear)

    def _on_language_changed(self, row, _pspec=None):
        if getattr(self, "_loading_settings", False):
            return
        codes = getattr(self, "_language_codes", ["auto"])
        index = row.get_selected()
        code = codes[index] if 0 <= index < len(codes) else "auto"
        previous = (getattr(self, "gui_settings", {}) or {}).get("language", "auto")
        if code == previous:
            return
        self._save_gui_setting("language", code)
        self._show_restart_notice()

    def _show_restart_notice(self):
        message = _("Language changed. Restart to apply.")
        try:
            toast = Adw.Toast.new(message)
            toast.set_button_label(_("Restart now"))
            toast.set_timeout(0)
            toast.connect("button-clicked", lambda *_: self._restart_to_apply_language())
            self.toast_overlay.add_toast(toast)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_show_restart_notice", _exc)
            self._toast(message)

    def _restart_to_apply_language(self):
        import os
        import sys

        appimage = os.environ.get("APPIMAGE")
        if appimage and os.path.exists(appimage):
            argv = [appimage]
        elif sys.argv:
            argv = list(sys.argv)
        else:
            argv = [sys.executable, "-m", "package_purger.gui"]
        try:
            subprocess.Popen(argv, close_fds=True)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_restart_to_apply_language", _exc)
            self._toast(_("Could not restart automatically."))
            return False
        close = getattr(self, "close", None)
        if callable(close):
            try:
                close()
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restart_to_apply_language", _exc)
        app = self.get_application() if hasattr(self, "get_application") else None
        if app is not None:
            try:
                app.quit()
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "_restart_to_apply_language", _exc)
        return True

    def _on_reduce_motion_changed(self, row, _pspec=None):
        values = ("system", "on", "off")
        selected = row.get_selected()
        value = values[selected] if 0 <= selected < len(values) else "system"
        self._save_gui_setting("reduce_motion", value)
        self._apply_theme()

    def _on_text_scale_changed(self, row, _pspec=None):
        model = row.get_model()
        selected = row.get_selected()
        auto_label = ui_text.auto_system_label()
        label = model.get_string(selected) if model is not None and selected >= 0 else auto_label
        if label in (auto_label, TEXT_SCALE_SYSTEM_LABEL):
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

    _add_settings_subtab = staticmethod(_add_settings_subtab)
