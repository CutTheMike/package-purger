"""Extracted Package Purger GUI tab."""
from __future__ import annotations

import os
from typing import Any

from ... import config as app_config
from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Adw, GLib
from ..widgets.buttons import settings_action_button


class UninstallTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.uninstall`."""

    _run_privileged: Any

    def _build_uninstall_group(self):
        """Danger-zone group at the very end of Settings -> About."""
        group = Adw.PreferencesGroup(
            title=_("Danger zone"),
            description=_("Purge the Purger!"),
        )
        row = Adw.ActionRow(
            title=_("Uninstall Package Purger"),
            subtitle=_("Uninstall app-owned data; optional app-owned scanner leftovers; close."),
        )
        row.set_activatable(False)
        button = settings_action_button(
            _("Uninstall\u2026"),
            self._on_self_uninstall_clicked,
            destructive=True,
            tooltip=_("Irreversible; confirmation required"),
        )
        row.add_suffix(button)
        group.add(row)
        return group

    def _on_self_uninstall_clicked(self, *_args):
        """Step 1: explicit irreversible confirmation."""
        from package_purger import self_uninstall

        try:
            install = self_uninstall.detect_install()
            kind = install.kind
            detail = _("\n\nDetected installation: %(kind)s") % {"kind": kind}
            if install.detail:
                detail += _(" (%(detail)s)") % {"detail": install.detail}
            if install.packages:
                detail += _("\nPackages: %(packages)s") % {"packages": ", ".join(install.packages)}
            if kind == "appimage":
                detail += _("\n\nThe AppImage file itself is kept unless you agree to delete it.")
            elif kind == "source":
                detail += _("\n\nSource checkout: no package removal; app-owned data + optional leftovers only.")
            elif kind in ("pip", "pipx", "snap"):
                pass
        except Exception:
            detail = ""
        dialog = Adw.AlertDialog(
            heading=_("Uninstall Package Purger?"),
            body=(
                _(
                    "This is irreversible. Package Purger will uninstall the app, "
                    "remove its app-owned configuration and data, then close. "
                    "Optional scanner leftovers are separate; app-owned data is always removed."
                )
                + detail
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", _("Uninstall"))
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_self_uninstall_confirmed)
        dialog.present(self)

    def _on_self_uninstall_confirmed(self, _dialog, response):
        """Step 2: ask separately whether to delete app-owned scanner leftovers."""
        if response != "confirm":
            return
        dialog = Adw.AlertDialog(
            heading=_("Also delete all app-owned scanner leftovers?"),
            body=(
                _("Use Package Purger's own scanner to find and delete exact "
                "app-owned leftover names (user/system roots; protected paths, "
                "app-owned data, and files owned by other packages are excluded). "
                "Choose 'Uninstall only' to keep scanner leftovers.")
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("leftovers", _("Uninstall + remove scanner leftovers"))
        dialog.add_response("apponly", _("Uninstall only"))
        dialog.set_response_appearance("leftovers", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("apponly")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_self_uninstall_leftovers_choice)
        dialog.present(self)

    def _on_self_uninstall_leftovers_choice(self, _dialog, response):
        """Step 3 (AppImage only): ask separately about deleting the AppImage file(s)."""
        if response == "cancel":
            return
        remove_leftovers = response == "leftovers"
        from package_purger import self_uninstall

        try:
            install = self_uninstall.detect_install()
        except Exception:
            install = None
        if install is not None and install.kind == "appimage":
            imgs = [str(p) for p in install.appimage_files]
            if install.appimage_path and str(install.appimage_path) not in imgs:
                imgs.append(str(install.appimage_path))
            listing = "\n".join(f"  {p}" for p in imgs) or _("  (unknown AppImage path)")
            dialog = Adw.AlertDialog(
                heading=_("Also delete the AppImage file(s)?"),
                body=(
                    _(
                        "By default the AppImage file itself is NOT deleted. "
                        "Choose 'Delete AppImage too' to remove it:\n"
                    )
                    + listing
                ),
            )
            dialog.add_response("cancel", _("Cancel"))
            dialog.add_response("keep", _("Keep AppImage file"))
            dialog.add_response("delete", _("Delete AppImage too"))
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("keep")
            dialog.set_close_response("cancel")
            dialog.connect(
                "response",
                lambda d, r: self._on_self_uninstall_appimage_choice(r, remove_leftovers),
            )
            dialog.present(self)
            return
        self._start_self_uninstall(remove_leftovers=remove_leftovers, delete_appimage=False)

    def _on_self_uninstall_appimage_choice(self, response, remove_leftovers):
        if response == "cancel":
            return
        self._start_self_uninstall(
            remove_leftovers=remove_leftovers,
            delete_appimage=(response == "delete"),
        )

    def _start_self_uninstall(self, *, remove_leftovers: bool, delete_appimage: bool):
        """Run on a worker thread; privileged like other destructive ops."""
        from package_purger import self_uninstall

        settings = app_config.gui_settings()
        include_system = bool(settings.get("include_system_roots", True))
        trash_mode = bool(settings.get("trash_mode", True))
        want_snapshot = bool(settings.get("snapshot_before_delete", False))

        def start(password):
            def worker():
                lines: list[str] = []

                def log(msg):
                    lines.append(str(msg))
                    self._append(str(msg) + "\n")

                result = self_uninstall.run_self_uninstall(
                    remove_leftovers=remove_leftovers,
                    delete_appimage=delete_appimage,
                    include_system=include_system,
                    trash=trash_mode,
                    snapshot=want_snapshot,
                    snapshot_manager=self._selected_snapshot_manager(),
                    sudo_password=password,
                    dry_run=False,
                    max_results=int(settings.get("max_results", 200)),
                    max_depth=int(settings.get("max_depth", 3)),
                    should_stop=self._stop_event.is_set,
                    log=log,
                    logger=get_logger("self_uninstall"),
                )
                GLib.idle_add(self._on_self_uninstall_finished, result)

            self._launch(worker)

        # Native/snap package removal + scanner leftovers + system app data
        # may need privileges. Prompt once for sudo when not root.
        try:
            euid = os.geteuid()
        except (AttributeError, OSError):
            euid = 1
        if euid != 0:
            self._run_privileged(start, False)
        else:
            start(None)

    def _on_self_uninstall_finished(self, result):
        """Success only closes; failure keeps app open + reports."""
        try:
            self._set_running(False)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_self_uninstall_finished", _exc)
        if not result.ok:
            msg = _("Uninstall did not fully complete. See output.\n") + "\n".join(result.errors[:10])
            self._on_error(msg)
            self._append(_("\nUninstall errors:\n") + "\n".join(result.errors) + "\n")
            return False  # keep app open
        # success confirmation popup, then close
        try:
            self.mtp.stop()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_on_self_uninstall_finished", _exc)
        dialog = Adw.AlertDialog(
            heading=_("Uninstall complete"),
            body=_(
                "Package Purger was uninstalled (%(kind)s). "
                "Removed %(packages)s package(s), "
                "%(leftovers)s leftover path(s), "
                "%(appdata)s app-data path(s). Closing."
            )
            % {
                "kind": result.kind,
                "packages": len(result.removed_packages),
                "leftovers": len(result.removed_leftovers),
                "appdata": len(result.removed_app_data),
            },
        )
        dialog.add_response("close", _("Close"))
        dialog.set_default_response("close")
        dialog.set_close_response("close")
        dialog.connect("response", lambda *_: self._quit_after_self_uninstall())
        dialog.present(self)
        return False

    def _quit_after_self_uninstall(self):
        try:
            self.mtp.stop()
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
        # `PackagePurgerWindow` has no `quit`; quit the Gtk application.
        app = None
        try:
            app = self.get_application()
        except Exception:
            app = None
        try:
            if app is not None:
                app.quit()
                return
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
        try:
            self.close()  # fallback
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_quit_after_self_uninstall", _exc)
