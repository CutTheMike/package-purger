"""Main Package Purger application window and shared window helpers."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from .. import i18n, mtp, paths, snapshots
from .. import config as app_config
from ..i18n import _
from ..log_setup import get_logger
from .gtk import Adw, Gdk, Gio, GLib, Gtk
from .icons import IconMixin
from .tabs.appimages import AppImageTabMixin
from .tabs.installed import InstalledTabMixin
from .tabs.leftovers import LeftoversTabMixin
from .tabs.purge import PurgeTabMixin
from .tabs.recovery import RecoveryTabMixin
from .tabs.settings import SettingsTabMixin
from .tabs.uninstall import UninstallTabMixin
from .tabs.updates import UpdatesTabMixin
from .themes import ThemeMixin
from .widgets import AppImageRowItem, InstalledRowItem, LeftoverRowItem, PurgeRowItem
from .widgets.menus import MenusMixin
from .widgets.output import OutputMixin

class PackagePurgerWindow(
    PurgeTabMixin,
    InstalledTabMixin,
    AppImageTabMixin,
    LeftoversTabMixin,
    RecoveryTabMixin,
    SettingsTabMixin,
    UninstallTabMixin,
    UpdatesTabMixin,
    OutputMixin,
    MenusMixin,
    ThemeMixin,
    IconMixin,
    Adw.ApplicationWindow,
):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        try:
            self.gui_settings = app_config.gui_settings()
        except Exception:
            self.gui_settings = dict(app_config.DEFAULT_GUI_SETTINGS)
        try:
            i18n.init(self.gui_settings.get("language", "auto"))
            Gtk.Widget.set_default_direction(
                Gtk.TextDirection.RTL if i18n.is_rtl(i18n.current_language()) else Gtk.TextDirection.LTR
            )
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "i18n.init", _exc)
        self.set_title(_("Package Purger"))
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
        self.banner.set_title(_("Ready"))
        self.banner.set_revealed(False)
        if hasattr(self, "_build_update_banner"):
            self.update_banner_revealer = self._build_update_banner()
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
        menu.append(_("About"), "win.preferences")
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
        update_banner = getattr(self, "update_banner_revealer", None)
        if update_banner is not None:
            outer.append(update_banner)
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





    # Uniform per-package icon size (list rows, purge tree). Pixels; HiDPI-scaled by GTK.
    PKG_ICON_SIZE = 24
    # size inside dense tree rows
    PKG_ICON_SIZE_PURGE = 24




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

    def _notify_finished(self, message=None):
        """Desktop notification only when enabled and window is not focused."""
        try:
            if not app_config.gui_settings().get("notify_on_finish", True):
                return False
            if self.is_active():
                return False
            notification = Gio.Notification.new("Package Purger")
            notification.set_body(str(message) if message is not None else _("Operation finished."))
            app = self.get_application()
            if app is not None:
                app.send_notification("operation-finished", notification)
                return True
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_notify_finished", _exc)
        return False




    def _confirm(self, message: str, callback):
        dialog = Adw.AlertDialog(heading=_("Confirm"), body=message)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", _("Continue"))
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda d, r: callback(r == "confirm"))
        dialog.present(self)

    def _deep_warning(self, callback):
        dialog = Adw.AlertDialog(
            heading=_("Deep search warning"),
            body=_("Deep search is for advanced users. It can match folders that belong "
            "to another app. Review every result before deleting."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("understand", _("I understand"))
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
            heading=_("Force system warning"),
            body=_("Force system allows deleting critical packages. The system may stop "
            "working. Only continue if you know what you are doing."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("understand", _("I understand"))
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
                heading=_("Purge files?"),
                body=_("You are about to delete files. Verify the selection before continuing.\n"
                "No backup is created automatically before deletion."),
            )
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("delete", _("Delete"))
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda d, r: callback(r))
            dialog.present(self)
            return

        dialog = Adw.AlertDialog(
            heading=_("Backup before deleting?"),
            body=_("Create a system snapshot first? A snapshot can restore system files if something breaks."),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Delete without snapshot"))
        dialog.add_response("snapshot", _("Create snapshot and delete"))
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
        stack.add_named(Gtk.Label(label=_("Cancel")), "cancel")
        btn.set_child(stack)
        btn.connect("clicked", lambda *_: self._on_scan_button(btn, handler))
        btn._scan_stack = stack
        btn._scan_label = label
        self._update_scan_button(btn, False)
        self.run_buttons.append(btn)
        return btn

    def _update_scan_button(self, btn, scanning: bool):
        btn._scan_stack.set_visible_child_name("cancel" if scanning else "idle")
        label = _("Cancel") if scanning else btn._scan_label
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
        self._append(_("Stopping after the current step…\n"))
        return True

    def _on_scan_button(self, btn, handler):
        if not self.running:
            handler()
            return
        if btn is not self._active_scan_btn or self._stop_event.is_set():
            return
        self._stop_event.set()
        btn.set_sensitive(False)
        self._append(_("Stopping after the current step…\n"))

    def _thread_wrapper(self, target):
        try:
            target()
        except Exception as e:
            self._append(_("\nERROR: %(error)s\n") % {"error": e})
            self._show_banner(_("Error: %(error)s") % {"error": e})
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
        dialog = Adw.AlertDialog(heading=_("Authentication required"), body=_("Enter your sudo password to continue."))
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("ok", _("Continue"))
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.set_close_response("cancel")

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_property("placeholder-text", _("sudo password"))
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




    _rebuild_scheduled = False
































    # ---------- Installed page ----------
































    # ---------- AppImage page ----------














































    def _mtp_watchdog_tick(self):
        if self._mtp_toggling or not self.mtp_enable.get_active():
            self._stop_mtp_watchdog()
            return False
        if not self.mtp.watchdog():
            self._set_mtp_switch(False)
            self._set_mtp_status(_("Stopped: server thread exited"))
            self._stop_mtp_watchdog()
            return False
        return True

    def _on_close(self, *_args):
        if self.running:
            dialog = Adw.AlertDialog(
                heading=_("An operation is running"),
                body=_("Wait for it to finish, or cancel the scan first."),
            )
            dialog.add_response("ok", _("OK"))
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present(self)
            return True
        self.mtp.stop()
        return False





































    def _clear_purge_results(self, *_args):
        self.purge_store.remove_all()
        self.purge_groups = []
        self.purge_provenance = {}
        self.purge_status.set_text("")
        self._rebuild_purge_tree(set())
        self._update_empty_state("purge")
        self._purge_update_select_button()
        self._toast(_("Cleared purge results."))

    def _clear_installed_results(self, *_args):
        self.installed_store.remove_all()
        self.installed_status.set_text("")
        self._update_empty_state("installed")
        self._toast(_("Cleared installed results."))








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




    KOFI_URL = "https://ko-fi.com/cut984029"






























        # Do not close Settings or About; preserve explicit windows.


































    # ---------- Self-uninstall (Settings -> About -> very end) ----------









