"""Application entry point and window wiring."""

from __future__ import annotations

from .. import config as app_config
from .. import i18n
from .. import icons as app_icons
from .. import os_detect
from ..i18n import _
from ..log_setup import get_logger, install_excepthook, setup_logging
from .gtk import Adw, Gio, GLib, Gtk
from .icons import install_icons, install_wm_class
from .window import PackagePurgerWindow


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
    win.set_title(_("Package Purger"))
    win.set_default_size(560, 360)
    page = Adw.StatusPage(
        icon_name="dialog-warning-symbolic",
        title=_("Unsupported operating system"),
        description=(
            _("Package Purger supports Arch (pacman), Debian/Ubuntu (apt), "
            "Fedora/RHEL (dnf), openSUSE (zypper), and Alpine (apk).")
        ),
    )
    win.set_content(page)
    win.present()


def main(argv=None) -> int:
    install_excepthook()
    setup_logging()
    try:
        i18n.init(app_config.gui_settings().get("language", "auto"))
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "i18n.init", _exc)
    try:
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
