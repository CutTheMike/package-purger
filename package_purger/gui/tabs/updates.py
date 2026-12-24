"""Settings -> About -> Updates UI and update download/install flow."""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from ... import __version__
from ... import config as app_config
from ... import os_detect, paths, update_check
from ...i18n import _
from ...log_setup import get_logger
from ..gtk import Adw, Gdk, GLib, Gtk
from ..widgets.buttons import settings_action_button


class UpdatesTabMixin:
    """Window methods for :mod:`package_purger.gui.tabs.updates`."""

    def _build_update_banner(self):
        """Main-window update banner with View release and Dismiss actions."""
        revealer = Gtk.Revealer()
        revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        revealer.set_reveal_child(False)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(12)
        box.set_margin_end(12)
        label = Gtk.Label(label=_("Update available"))
        label.set_wrap(True)
        label.set_hexpand(True)
        label.set_xalign(0.0)
        box.append(label)
        view_button = settings_action_button(_("View release"), self._on_update_banner_view)
        dismiss_button = settings_action_button(_("Dismiss"), self._on_update_banner_dismiss)
        box.append(view_button)
        box.append(dismiss_button)
        revealer.set_child(box)
        self.update_banner_revealer = revealer
        self.update_banner_label = label
        self.update_banner_view_button = view_button
        self.update_banner_dismiss_button = dismiss_button
        self._update_banner_url = ""
        self._update_banner_version = ""
        return revealer

    def _format_checked_at(self, value):
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            from datetime import datetime

            raw = text[:-1] + "+00:00" if text.endswith("Z") else text
            parsed = datetime.fromisoformat(raw)
            return parsed.strftime("%Y-%m-%d %H:%M")
        except Exception:
            return text

    def _build_updates_group(self):
        """Updates group in Settings -> About."""
        settings = getattr(self, "gui_settings", None) or app_config.gui_settings()
        group = Adw.PreferencesGroup(
            title=_("Updates"),
            description=_(
                "Update checks contact api.github.com; downloads come from "
                "github.com/CutTheMike/package-purger/releases."
            ),
        )

        switch_row = Adw.SwitchRow(title=_("Check for updates automatically"))
        switch_row.set_active(bool(settings.get("check_updates", True)))
        switch_row.connect("notify::active", self._on_check_updates_toggled)
        group.add(switch_row)
        self.settings_check_updates_switch = switch_row

        check_row = Adw.ActionRow(title=_("Check for updates"))
        check_button = settings_action_button(_("Check now"), self._on_check_updates_clicked)
        check_button.set_tooltip_text(_("Check for updates"))
        check_row.add_suffix(check_button)
        group.add(check_row)
        self.settings_check_updates_button = check_button

        status_row = Adw.ActionRow(title=_("Update status"), subtitle=_("Not checked yet"))
        group.add(status_row)
        self.settings_update_status_row = status_row

        last_checked_row = Adw.ActionRow(title=_("Last checked"), subtitle="")
        last_checked_row.set_visible(False)
        group.add(last_checked_row)
        self.settings_update_last_checked_row = last_checked_row

        actions_row = Adw.ActionRow(title=_("Update actions"))
        actions_row.set_activatable(False)
        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions_box.set_valign(Gtk.Align.CENTER)
        view_button = settings_action_button(_("View release"), self._on_view_release_clicked)
        download_button = settings_action_button(_("Download update"), self._on_download_update_clicked)
        copy_button = settings_action_button(_("Copy command"), self._on_copy_update_command_clicked)
        folder_button = settings_action_button(_("Open folder"), self._on_open_update_folder_clicked)
        restart_button = settings_action_button(_("Restart now"), self._on_restart_after_update_clicked)
        for button in (view_button, download_button, copy_button, folder_button, restart_button):
            button.set_visible(False)
            actions_box.append(button)
        actions_row.add_suffix(actions_box)
        actions_row.set_visible(False)
        group.add(actions_row)
        self.settings_update_actions_row = actions_row
        self.settings_update_view_button = view_button
        self.settings_update_download_button = download_button
        self.settings_update_copy_button = copy_button
        self.settings_update_folder_button = folder_button
        self.settings_update_restart_button = restart_button

        verification_row = Adw.ActionRow(title=_("Verification"), subtitle="")
        verification_row.set_visible(False)
        group.add(verification_row)
        self.settings_update_verification_row = verification_row

        command_row = Adw.ActionRow(title=_("Package manager command"), subtitle="")
        command_row.set_visible(False)
        group.add(command_row)
        self.settings_update_command_row = command_row

        progress_row = Adw.ActionRow(title=_("Download progress"))
        progress_row.set_activatable(False)
        progress_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        progress_box.set_valign(Gtk.Align.CENTER)
        progress_box.set_hexpand(True)
        progress = Gtk.ProgressBar()
        progress.set_hexpand(True)
        progress.set_valign(Gtk.Align.CENTER)
        cancel_button = settings_action_button(_("Cancel"), self._on_cancel_update_download)
        progress_box.append(progress)
        progress_box.append(cancel_button)
        progress_row.add_suffix(progress_box)
        progress_row.set_visible(False)
        group.add(progress_row)
        self.settings_update_progress_row = progress_row
        self.settings_update_progress_bar = progress
        self.settings_update_cancel_button = cancel_button

        self._update_check_running = bool(getattr(self, "_update_check_running", False))
        self._update_download_running = bool(getattr(self, "_update_download_running", False))
        self._update_command_text = str(getattr(self, "_update_command_text", "") or "")
        self._update_ready_path = getattr(self, "_update_ready_path", None)
        self._update_restart_target = getattr(self, "_update_restart_target", None)

        if getattr(self, "_update_result", None) is None:
            try:
                cached = update_check.cached_result()
            except Exception:
                cached = None
            if cached is not None:
                self._update_result = cached
        self._refresh_updates_ui()
        return group

    def _update_plan_for_result(self, result):
        if result is None or not result.available or result.asset is None:
            return None
        try:
            os_info = os_detect.detect_os()
        except Exception:
            os_info = {}
        try:
            return update_check.update_plan(result.method, os_info, result.asset)
        except Exception:
            return None

    def _update_expected_native_path(self, result, plan):
        if plan is None or result is None or result.asset is None:
            return None
        if plan.kind != "command":
            return None
        try:
            return update_check.download_dir(result.latest) / result.asset.name
        except Exception:
            return None

    def _refresh_updates_ui(self, result=None):
        status_row = getattr(self, "settings_update_status_row", None)
        if status_row is None:
            return
        if result is None:
            result = getattr(self, "_update_result", None)
        if result is None:
            status_row.set_subtitle(_("Not checked yet"))
        elif not result.ok:
            status_row.set_subtitle(_("Could not check for updates"))
        elif result.available:
            status_row.set_subtitle(_("Update available: v%(version)s") % {"version": result.latest})
        else:
            status_row.set_subtitle(_("Up to date"))

        last_row = getattr(self, "settings_update_last_checked_row", None)
        if last_row is not None:
            formatted = self._format_checked_at(getattr(result, "checked_at", "")) if result is not None else ""
            if formatted:
                last_row.set_subtitle(formatted)
                last_row.set_visible(True)
            else:
                last_row.set_visible(False)

        actions_row = getattr(self, "settings_update_actions_row", None)
        view_button = getattr(self, "settings_update_view_button", None)
        download_button = getattr(self, "settings_update_download_button", None)
        copy_button = getattr(self, "settings_update_copy_button", None)
        folder_button = getattr(self, "settings_update_folder_button", None)
        restart_button = getattr(self, "settings_update_restart_button", None)
        available = bool(result is not None and result.ok and result.available)
        plan = self._update_plan_for_result(result) if available else None
        if actions_row is not None:
            actions_row.set_visible(bool(available or getattr(self, "_update_restart_target", None)))
        if view_button is not None:
            view_button.set_visible(bool(available and result is not None and result.release is not None))
        if download_button is not None:
            can_download = bool(
                available
                and plan is not None
                and plan.kind in ("self_replace", "command")
                and result is not None
                and result.asset is not None
                and result.release is not None
                and update_check.find_release_asset(result.release, update_check.SUMS_ASSET_NAME) is not None
            )
            download_button.set_visible(can_download)
            if can_download and not getattr(self, "_update_download_running", False):
                download_button.set_sensitive(True)
        self._update_plan = plan
        expected_path = self._update_expected_native_path(result, plan) if available else None
        if plan is not None and plan.kind == "command" and expected_path is not None:
            try:
                os_info = os_detect.detect_os()
            except Exception:
                os_info = {}
            try:
                command = update_check.native_command(result.method, os_info, expected_path)
            except Exception:
                command = plan.command
            if command:
                self._update_command_text = " ".join(command)
                self._update_expected_path = expected_path
        elif not available:
            self._update_command_text = ""
            self._update_expected_path = None
        command_row = getattr(self, "settings_update_command_row", None)
        if command_row is not None:
            show_command = bool(available and plan is not None and plan.kind == "command" and self._update_command_text)
            if show_command:
                command_row.set_subtitle(self._update_command_text)
            command_row.set_visible(show_command)
        if copy_button is not None:
            copy_button.set_visible(bool(available and plan is not None and plan.kind == "command" and self._update_command_text))
        if folder_button is not None:
            ready = getattr(self, "_update_ready_path", None)
            folder_button.set_visible(bool(ready is not None))
        if restart_button is not None:
            restart_button.set_visible(bool(getattr(self, "_update_restart_target", None)))

    def _on_check_updates_toggled(self, row, _pspec=None):
        if getattr(self, "_loading_settings", False):
            return
        self._save_gui_setting("check_updates", bool(row.get_active()))

    def _on_check_updates_clicked(self, *_args):
        self._start_update_check(force=True, startup=False)

    def _start_update_check(self, *, force=False, startup=False):
        if getattr(self, "_update_check_running", False):
            return None
        if startup:
            try:
                enabled = bool(app_config.gui_settings().get("check_updates", True))
            except Exception:
                enabled = True
            if not enabled:
                get_logger(__name__).debug("automatic update check disabled; skipping")
                return None
        self._update_check_running = True
        button = getattr(self, "settings_check_updates_button", None)
        if button is not None:
            try:
                button.set_sensitive(False)
            except Exception:
                pass
        status_row = getattr(self, "settings_update_status_row", None)
        if status_row is not None:
            try:
                status_row.set_subtitle(_("Checking…"))
            except Exception:
                pass

        def worker():
            try:
                result = update_check.check_for_update(force=force)
            except Exception as exc:
                get_logger(__name__).debug("update check failed: %s", exc)
                result = update_check.CheckResult(ok=False, current=__version__, error=str(exc) or "error")
            GLib.idle_add(self._on_update_check_finished, result, startup)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _on_update_check_finished(self, result, startup=False):
        self._update_check_running = False
        button = getattr(self, "settings_check_updates_button", None)
        if button is not None:
            try:
                button.set_sensitive(True)
            except Exception:
                pass
        if not getattr(result, "ok", False):
            if startup:
                # Automatic background checks never surface failures in the UI.
                get_logger(__name__).debug("automatic update check failed: %s", getattr(result, "error", "error"))
                return False
            self._update_result = result
            self._refresh_updates_ui(result)
            get_logger(__name__).debug("update check failed: %s", getattr(result, "error", "error"))
            return False
        self._update_result = result
        self._refresh_updates_ui(result)
        if getattr(result, "available", False) and getattr(result, "release", None) is not None:
            self._show_update_banner(result.release)
        return False

    def _show_update_banner(self, release):
        revealer = getattr(self, "update_banner_revealer", None)
        label = getattr(self, "update_banner_label", None)
        if revealer is None or label is None or release is None:
            return False
        try:
            settings = app_config.gui_settings()
        except Exception:
            settings = dict(app_config.DEFAULT_GUI_SETTINGS)
        dismissed = str(settings.get("update_dismissed_version", "") or "")
        if not dismissed:
            try:
                dismissed = str(update_check.load_cache().get("dismissed_version", "") or "")
            except Exception:
                dismissed = ""
        if dismissed and dismissed.lstrip("vV") == str(release.version):
            try:
                revealer.set_reveal_child(False)
            except Exception:
                pass
            return False
        self._update_banner_url = str(release.html_url or "")
        self._update_banner_version = str(release.version or "")
        label.set_text(_("Package Purger v%(version)s is available.") % {"version": release.version})
        revealer.set_reveal_child(True)
        return True

    def _on_update_banner_view(self, *_args):
        url = str(getattr(self, "_update_banner_url", "") or "")
        if not url:
            result = getattr(self, "_update_result", None)
            url = str(getattr(result, "url", "") or "")
        if url:
            return self._open_link(url)
        return False

    def _on_update_banner_dismiss(self, *_args):
        version = str(getattr(self, "_update_banner_version", "") or "")
        if not version:
            result = getattr(self, "_update_result", None)
            version = str(getattr(result, "latest", "") or "")
        revealer = getattr(self, "update_banner_revealer", None)
        if revealer is not None:
            try:
                revealer.set_reveal_child(False)
            except Exception:
                pass
        if version:
            try:
                self._save_gui_setting("update_dismissed_version", version)
            except Exception as exc:
                get_logger(__name__).debug("saving dismissed update version failed: %s", exc)
            try:
                update_check.set_dismissed_version(version)
            except Exception as exc:
                get_logger(__name__).debug("saving dismissed update cache failed: %s", exc)
        self._toast(_("Update notification dismissed."))
        return False

    def _schedule_startup_update_check(self):
        try:
            update_check.cleanup_old_backup()
        except Exception as exc:
            get_logger(__name__).debug("cleanup_old_backup failed: %s", exc)
        try:
            settings = app_config.gui_settings()
        except Exception:
            settings = dict(app_config.DEFAULT_GUI_SETTINGS)
        if not bool(settings.get("check_updates", True)):
            get_logger(__name__).debug("automatic update check disabled; skipping")
            return False
        try:
            cache = update_check.load_cache()
        except Exception:
            cache = {}
        try:
            cached = update_check.cached_result()
        except Exception:
            cached = None
        if cached is not None:
            self._update_result = cached
            self._refresh_updates_ui(cached)
        if not update_check.should_check(cache, force=False):
            if cached is not None and cached.ok and cached.available and cached.release is not None:
                self._show_update_banner(cached.release)
            return False
        return bool(self._start_update_check(force=False, startup=True))

    def _on_view_release_clicked(self, *_args):
        result = getattr(self, "_update_result", None)
        url = str(getattr(result, "url", "") or "") if result is not None else ""
        if not url:
            url = str(getattr(self, "_update_banner_url", "") or "")
        if url:
            return self._open_link(url)
        return False

    def _on_download_update_clicked(self, *_args):
        result = getattr(self, "_update_result", None)
        if result is None or not getattr(result, "ok", False) or not getattr(result, "available", False):
            self._toast(_("No update is available to download."))
            return False
        if result.asset is None or result.release is None:
            self._toast(_("No matching package asset; download from the release page."))
            return False
        if update_check.find_release_asset(result.release, update_check.SUMS_ASSET_NAME) is None:
            self._on_error(_("SHA256SUMS is missing for this release; download manually from the release page."))
            return False
        plan = self._update_plan_for_result(result)
        if plan is None or plan.kind not in ("self_replace", "command"):
            self._toast(_("Automatic download is not available for this install; use the release page."))
            return False
        if getattr(self, "_update_download_running", False):
            return False
        asset = result.asset
        try:
            size_text = paths.format_size(int(asset.size or 0))
        except Exception:
            size_text = str(asset.size or 0)
        body = _("Version: %(version)s\nAsset: %(asset)s\nSize: %(size)s\nSource: %(url)s") % {
            "version": result.latest,
            "asset": asset.name,
            "size": size_text,
            "url": asset.url,
        }
        if plan.note:
            method_text = str(getattr(plan, "method", "") or "").lower()
            if "alpine" in method_text or "apk" in method_text:
                note_text = _("If apk rejects the package signing key, check the Alpine keyring.")
            else:
                note_text = plan.note
            body = body + "\n\n" + _("Note: %(note)s") % {"note": note_text}
        dialog = Adw.AlertDialog(heading=_("Download update?"), body=body)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("download", _("Download"))
        dialog.set_response_appearance("download", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _dlg, response: self._start_update_download(result, plan) if response == "download" else None)
        dialog.present(self)
        return True

    def _start_update_download(self, result, plan):
        if getattr(self, "_update_download_running", False):
            return False
        cancel_event = threading.Event()
        self._update_download_cancel_event = cancel_event
        self._update_download_running = True
        progress_row = getattr(self, "settings_update_progress_row", None)
        progress_bar = getattr(self, "settings_update_progress_bar", None)
        cancel_button = getattr(self, "settings_update_cancel_button", None)
        download_button = getattr(self, "settings_update_download_button", None)
        if progress_row is not None:
            progress_row.set_visible(True)
        if progress_bar is not None:
            try:
                progress_bar.set_fraction(0.0)
                progress_bar.set_show_text(True)
                progress_bar.set_text("")
            except Exception:
                pass
        if cancel_button is not None:
            try:
                cancel_button.set_sensitive(True)
            except Exception:
                pass
        if download_button is not None:
            try:
                download_button.set_sensitive(False)
            except Exception:
                pass
        verification_row = getattr(self, "settings_update_verification_row", None)
        if verification_row is not None:
            verification_row.set_visible(False)

        if plan.kind == "self_replace" and plan.target is not None:
            dest_dir = plan.target.parent
        else:
            dest_dir = update_check.download_dir(result.latest)
        sums_asset = update_check.find_release_asset(result.release, update_check.SUMS_ASSET_NAME)
        sig_asset = update_check.find_release_asset(result.release, update_check.SIG_ASSET_NAME)
        asset = result.asset
        target = plan.target

        def finish(download_result, replace_result=None):
            GLib.idle_add(self._on_update_download_finished, download_result, result, plan, replace_result)

        def worker():
            try:
                if sums_asset is None:
                    finish(
                        update_check.DownloadResult(
                            False,
                            error="missing_sums",
                            message="SHA256SUMS is missing for this release.",
                        )
                    )
                    return
                sums_fetch = update_check.fetch_bytes(sums_asset.url, timeout=15, max_bytes=256 * 1024)
                if not sums_fetch.ok:
                    finish(
                        update_check.DownloadResult(
                            False,
                            error=sums_fetch.error or "network",
                            message="Could not download SHA256SUMS.",
                        )
                    )
                    return
                sums_text = sums_fetch.data.decode("utf-8", errors="replace")
                sig_text = None
                if sig_asset is not None:
                    sig_fetch = update_check.fetch_bytes(sig_asset.url, timeout=15, max_bytes=256 * 1024)
                    if sig_fetch.ok:
                        sig_text = sig_fetch.data

                def progress(done, total):
                    GLib.idle_add(self._on_update_download_progress, done, total)

                def verify(part_path):
                    return update_check.verify_download(
                        part_path,
                        sums_text,
                        asset.name,
                        sig_text=sig_text,
                    )

                download_result = update_check.download_asset(
                    asset,
                    dest_dir,
                    progress=progress,
                    cancel=cancel_event.is_set,
                    timeout=update_check.DOWNLOAD_TIMEOUT,
                    verify=verify,
                )
                if not download_result.ok or download_result.path is None:
                    finish(download_result)
                    return
                replace_result = None
                if plan.kind == "self_replace" and target is not None:
                    replace_result = update_check.replace_appimage(download_result.path, target)
                finish(download_result, replace_result)
            except Exception as exc:
                get_logger(__name__).debug("update download failed: %s", exc)
                finish(update_check.DownloadResult(False, error="error", message=str(exc) or "Update download failed"))

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _on_update_download_progress(self, done, total):
        bar = getattr(self, "settings_update_progress_bar", None)
        if bar is None:
            return False
        try:
            if total and total > 0:
                bar.set_fraction(max(0.0, min(1.0, float(done) / float(total))))
                bar.set_show_text(True)
                bar.set_text("%s / %s" % (paths.format_size(int(done)), paths.format_size(int(total))))
            else:
                bar.pulse()
                bar.set_show_text(True)
                bar.set_text(paths.format_size(int(done)))
        except Exception as exc:
            get_logger(__name__).debug("update progress failed: %s", exc)
        return False

    def _on_cancel_update_download(self, *_args):
        event = getattr(self, "_update_download_cancel_event", None)
        if event is not None:
            event.set()
        button = getattr(self, "settings_update_cancel_button", None)
        if button is not None:
            try:
                button.set_sensitive(False)
            except Exception:
                pass
        return True

    def _on_update_download_finished(self, download_result, result, plan, replace_result=None):
        self._update_download_running = False
        self._update_download_cancel_event = None
        progress_row = getattr(self, "settings_update_progress_row", None)
        if progress_row is not None:
            progress_row.set_visible(False)
        download_button = getattr(self, "settings_update_download_button", None)
        if download_button is not None:
            try:
                download_button.set_sensitive(True)
            except Exception:
                pass
        verification_row = getattr(self, "settings_update_verification_row", None)
        if not getattr(download_result, "ok", False):
            error = getattr(download_result, "error", None)
            message = getattr(download_result, "message", "") or str(error or "error")
            if error == "cancelled":
                if verification_row is not None:
                    verification_row.set_visible(False)
                self._toast(_("Update download cancelled."))
            else:
                if verification_row is not None:
                    verification_row.set_subtitle(message)
                    verification_row.set_visible(True)
                self._on_error(_("Update download failed: %(error)s") % {"error": message})
            return False
        verification = getattr(download_result, "verification", None)
        if verification is not None and getattr(verification, "signature", "") == "verified":
            verified_text = _("Signature verified")
        else:
            verified_text = _("Checksum verified (signature not checked)")
        if verification_row is not None:
            verification_row.set_subtitle(verified_text)
            verification_row.set_visible(True)
        path = getattr(download_result, "path", None)
        if plan is not None and plan.kind == "self_replace":
            if replace_result is None or not getattr(replace_result, "ok", False):
                detail = getattr(replace_result, "message", "") or getattr(replace_result, "error", "") or "replace failed"
                self._on_error(_("Could not replace AppImage: %(error)s") % {"error": detail})
                return False
            self._update_restart_target = getattr(replace_result, "target", None)
            reload_button = getattr(self, "settings_update_restart_button", None)
            if reload_button is not None:
                reload_button.set_visible(True)
            actions_row = getattr(self, "settings_update_actions_row", None)
            if actions_row is not None:
                actions_row.set_visible(True)
            load_download_button = getattr(self, "settings_update_download_button", None)
            if load_download_button is not None:
                load_download_button.set_visible(False)
            self._toast(_("Update installed. Restart to apply."))
            return False
        if plan is not None and plan.kind == "command" and path is not None:
            self._update_ready_path = path
            try:
                os_info = os_detect.detect_os()
            except Exception:
                os_info = {}
            command = update_check.native_command(result.method, os_info, path) or plan.command
            if command:
                self._update_command_text = " ".join(command)
            folder_button = getattr(self, "settings_update_folder_button", None)
            if folder_button is not None:
                folder_button.set_visible(True)
            copy_button = getattr(self, "settings_update_copy_button", None)
            if copy_button is not None:
                copy_button.set_visible(bool(self._update_command_text))
            command_row = getattr(self, "settings_update_command_row", None)
            if command_row is not None:
                if self._update_command_text:
                    command_row.set_subtitle(self._update_command_text)
                command_row.set_visible(bool(self._update_command_text))
            self._toast(_("Update downloaded."))
            return False
        if path is not None:
            self._update_ready_path = path
        self._toast(_("Update downloaded."))
        return False

    def _copy_to_clipboard(self, text):
        try:
            clipboard = self.get_clipboard() if hasattr(self, "get_clipboard") else None
            if clipboard is None:
                display = Gdk.Display.get_default()
                clipboard = display.get_clipboard() if display is not None else None
            if clipboard is not None:
                clipboard.set_text(str(text), -1)
                return True
        except Exception as exc:
            get_logger(__name__).debug("clipboard copy failed: %s", exc)
        return False

    def _on_copy_update_command_clicked(self, *_args):
        command = str(getattr(self, "_update_command_text", "") or "")
        if not command:
            self._toast(_("No update command available."))
            return False
        if self._copy_to_clipboard(command):
            self._toast(_("Command copied."))
        else:
            self._toast(_("Could not copy command."))
        return True

    def _on_open_update_folder_clicked(self, *_args):
        path = getattr(self, "_update_ready_path", None)
        if path is not None:
            folder = Path(path).parent
        else:
            folder = update_check.cache_dir() / "updates"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["xdg-open", str(folder)])
        except Exception as exc:
            get_logger(__name__).debug("opening update folder failed: %s", exc)
            self._toast(_("Could not open update folder."))
        return True

    def _on_restart_after_update_clicked(self, *_args):
        target = getattr(self, "_update_restart_target", None)
        if target is None:
            self._toast(_("No installed update to restart."))
            return False
        try:
            subprocess.Popen([str(target)], close_fds=True)
        except Exception as exc:
            get_logger(__name__).debug("restart after update failed: %s", exc)
            self._toast(_("Could not restart automatically."))
            return False
        close = getattr(self, "close", None)
        if callable(close):
            try:
                close()
            except Exception as exc:
                get_logger(__name__).debug("closing window after update failed: %s", exc)
        app = self.get_application() if hasattr(self, "get_application") else None
        if app is not None:
            try:
                app.quit()
            except Exception as exc:
                get_logger(__name__).debug("quitting app after update failed: %s", exc)
        return True
