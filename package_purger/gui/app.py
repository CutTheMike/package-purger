"""Application/window wiring."""

from __future__ import annotations


from typing import TYPE_CHECKING, Any

from gi.repository import Adw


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
        try:
            GLib.idle_add(win._schedule_startup_update_check)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "on_activate", _exc)


if TYPE_CHECKING:
    GLib: Any = None
    Gio: Any = None
    Gtk: Any = None
    PackagePurgerWindow: Any = None
    app_icons: Any = None
    get_logger: Any = None
    install_icons: Any = None
    install_wm_class: Any = None
