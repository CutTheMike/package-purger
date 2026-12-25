"""WS-3 update flow GUI tests (no real network)."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger import config, update_check
    from package_purger.gui import PackagePurgerWindow
    from package_purger.gui.tabs import updates as updates_tab

    GUI_AVAILABLE = True
except (Exception, SystemExit) as _exc:
    try:
        import gi  # noqa: F401
        from package_purger.runtime_guard import check_runtime

        if not check_runtime()[0]:
            raise ImportError("unsupported GUI runtime")
    except Exception:
        GUI_AVAILABLE = False
    else:
        raise RuntimeError(
            "gi is importable but the GUI import failed; ignoring this would silently "
            "skip GUI tests (B9 strict mode) " + repr(_exc)
        ) from _exc


def _walk(widget):
    yield widget
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    while child is not None:
        yield from _walk(child)
        child = child.get_next_sibling()


def _row_titles(window):
    titles = []
    stack = window.settings_view_stack
    model = stack.get_pages()
    for index in range(model.get_n_items()):
        page = stack.get_child_by_name(model.get_item(index).get_name())
        if page is None:
            continue
        for widget in _walk(page):
            getter = getattr(widget, "get_title", None)
            if callable(getter):
                value = getter()
                if value:
                    titles.append(value)
    return titles


def _release(version="1.0.3", include_sums=True):
    assets = [
        update_check.Asset(
            f"package-purger-gui-{version}-1-any.pkg.tar.zst",
            f"https://github.com/CutTheMike/package-purger/releases/download/v{version}/arch.pkg.tar.zst",
            size=100,
        ),
        update_check.Asset(
            f"package-purger-gui-{version}-x86_64.AppImage",
            f"https://github.com/CutTheMike/package-purger/releases/download/v{version}/app.AppImage",
            size=123,
        ),
    ]
    if include_sums:
        assets.append(
            update_check.Asset(
                update_check.SUMS_ASSET_NAME,
                f"https://github.com/CutTheMike/package-purger/releases/download/v{version}/SHA256SUMS",
                size=50,
            )
        )
    return update_check.ReleaseInfo(
        version=version,
        tag=f"v{version}",
        html_url=f"https://github.com/CutTheMike/package-purger/releases/tag/v{version}",
        published_at="2026-12-20T00:00:00Z",
        assets=assets,
    )


def _result(available=True, method=None, asset=None, release=None, include_sums=True, **overrides):
    release = release if release is not None else _release(include_sums=include_sums)
    method = method or {"method": "Arch package", "detail": "1.0.2-1"}
    if asset is None and available:
        asset = release.asset_named("package-purger-gui-1.0.3-1-any.pkg.tar.zst")
    base = dict(
        ok=True,
        current="1.0.2",
        latest=release.version if available else "1.0.2",
        available=available,
        release=release,
        asset=asset,
        method=method,
        error=None,
        from_cache=False,
        checked_at="2026-12-22T12:00:00Z",
        message="",
    )
    base.update(overrides)
    return update_check.CheckResult(**base)


class ImmediateThread:
    def __init__(self, target=None, daemon=None, **_kwargs):
        self._target = target

    def start(self):
        if self._target is not None:
            self._target()


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class UpdateGuiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-update-gui-")
        self.old_config = os.environ.get("PACKAGE_PURGER_CONFIG")
        self.old_cache = os.environ.get("XDG_CACHE_HOME")
        self.old_no_network = os.environ.get("PACKAGE_PURGER_NO_NETWORK")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")
        os.environ["XDG_CACHE_HOME"] = str(Path(self.tmp.name) / "cache")
        os.environ["PACKAGE_PURGER_NO_NETWORK"] = "1"
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self.window.mtp.stop()
        for key, old in (
            ("PACKAGE_PURGER_CONFIG", self.old_config),
            ("XDG_CACHE_HOME", self.old_cache),
            ("PACKAGE_PURGER_NO_NETWORK", self.old_no_network),
        ):
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        self.tmp.cleanup()

    def _immediate_threading(self):
        return mock.patch.object(
            updates_tab,
            "threading",
            types.SimpleNamespace(Thread=ImmediateThread, Event=threading.Event),
        )

    def _eager_glib(self):
        return mock.patch.object(updates_tab.GLib, "idle_add", side_effect=lambda fn, *a, **k: fn(*a, **k))

    def _arch_os(self):
        return mock.patch.object(updates_tab.os_detect, "detect_os", return_value={"id": "arch"})

    def test_about_updates_group_rows_and_defaults(self):
        titles = _row_titles(self.window)
        for expected in (
            "Updates",
            "Check for updates automatically",
            "Check for updates",
            "Update status",
        ):
            self.assertIn(expected, titles)
        switch = self.window.settings_check_updates_switch
        self.assertTrue(switch.get_active())
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Not checked yet")
        self.assertEqual(self.window.settings_check_updates_button.get_label(), "Check now")

    def test_toggle_saves_check_updates_setting(self):
        self.window.settings_check_updates_switch.set_active(False)
        self.assertIs(config.gui_settings()["check_updates"], False)
        self.window.settings_check_updates_switch.set_active(True)
        self.assertIs(config.gui_settings()["check_updates"], True)

    def test_manual_check_runs_worker_updates_status_and_banner(self):
        result = _result()
        with mock.patch.object(update_check, "check_for_update", return_value=result) as check, self._immediate_threading(), self._eager_glib(), self._arch_os():
            self.window._on_check_updates_clicked()
        check.assert_called_once_with(force=True)
        self.assertTrue(self.window.settings_check_updates_button.get_sensitive())
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Update available: v1.0.3")
        self.assertTrue(self.window.update_banner_revealer.get_reveal_child())
        self.assertEqual(
            self.window.update_banner_label.get_text(),
            "Package Purger v1.0.3 is available.",
        )
        self.assertEqual(
            self.window.settings_update_command_row.get_subtitle(),
            f"sudo pacman -U {update_check.cache_dir() / 'updates' / '1.0.3' / 'package-purger-gui-1.0.3-1-any.pkg.tar.zst'}",
        )

    def test_background_failure_is_silent(self):
        failed = update_check.CheckResult(ok=False, current="1.0.2", error="network", method={"method": "Arch package"})
        with mock.patch.object(self.window, "_toast") as toast, mock.patch.object(self.window, "_on_error") as on_error:
            self.window._on_update_check_finished(failed, startup=True)
        toast.assert_not_called()
        on_error.assert_not_called()
        self.assertFalse(self.window.update_banner_revealer.get_reveal_child())
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Not checked yet")

    def test_dismiss_stores_version_and_hides_banner(self):
        release = _release()
        self.assertTrue(self.window._show_update_banner(release))
        with mock.patch.object(self.window, "_toast"):
            self.window._on_update_banner_dismiss()
        self.assertFalse(self.window.update_banner_revealer.get_reveal_child())
        self.assertEqual(config.gui_settings()["update_dismissed_version"], "1.0.3")
        self.assertEqual(update_check.load_cache()["dismissed_version"], "1.0.3")
        self.assertFalse(self.window._show_update_banner(release))
        self.assertFalse(self.window.update_banner_revealer.get_reveal_child())

    def test_startup_disabled_makes_no_network_call(self):
        config.save_gui_settings({"check_updates": False})
        with mock.patch.object(update_check, "check_for_update") as check:
            self.assertFalse(self.window._schedule_startup_update_check())
        check.assert_not_called()

    def test_startup_fresh_cache_shows_banner_without_network(self):
        now = datetime.now(timezone.utc)
        release = _release()
        update_check.save_cache(
            {
                "last_checked": update_check._iso(now - timedelta(hours=1)),
                "latest_version": release.version,
                "latest_tag": release.tag,
                "html_url": release.html_url,
                "release": release.to_dict(),
                "dismissed_version": "",
            }
        )
        with (
            mock.patch.object(update_check, "__version__", "1.0.2"),
            mock.patch.object(update_check, "check_for_update") as check,
            self._arch_os(),
        ):
            self.assertFalse(self.window._schedule_startup_update_check())
        check.assert_not_called()
        self.assertTrue(self.window.update_banner_revealer.get_reveal_child())
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Update available: v1.0.3")

    def test_startup_stale_cache_runs_background_check(self):
        result = _result(available=False, asset=None)
        with mock.patch.object(update_check, "check_for_update", return_value=result) as check, self._immediate_threading(), self._eager_glib(), self._arch_os():
            self.assertTrue(self.window._schedule_startup_update_check())
        check.assert_called_once_with(force=False)
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Up to date")
        self.assertFalse(self.window.update_banner_revealer.get_reveal_child())

    def test_up_to_date_manual_check(self):
        result = _result(available=False, asset=None)
        with self._arch_os():
            self.window._on_update_check_finished(result)
        self.assertEqual(self.window.settings_update_status_row.get_subtitle(), "Up to date")
        self.assertFalse(self.window.settings_update_actions_row.get_visible())

    def test_missing_sha256sums_blocks_download(self):
        result = _result(include_sums=False)
        result.release = _release(include_sums=False)
        self.window._update_result = result
        with mock.patch.object(self.window, "_on_error") as on_error:
            self.assertFalse(self.window._on_download_update_clicked())
        on_error.assert_called_once()
        self.assertIn("SHA256SUMS", on_error.call_args.args[0])

    def test_download_click_opens_confirmation_dialog(self):
        result = _result()
        self.window._update_result = result
        shown = []

        class FakeDialog:
            def __init__(self, heading="", body=""):
                self.heading = heading
                self.body = body
                shown.append(self)

            def add_response(self, *_a):
                pass

            def set_response_appearance(self, *_a):
                pass

            def set_default_response(self, *_a):
                pass

            def set_close_response(self, *_a):
                pass

            def connect(self, *_a):
                pass

            def present(self, *_a):
                pass

        fake_adw = types.SimpleNamespace(AlertDialog=FakeDialog, ResponseAppearance=types.SimpleNamespace(SUGGESTED=1))
        with mock.patch.object(updates_tab, "Adw", fake_adw), mock.patch.object(updates_tab.os_detect, "detect_os", return_value={"id": "arch"}):
            self.assertTrue(self.window._on_download_update_clicked())
        self.assertEqual(len(shown), 1)
        self.assertIn("Version: 1.0.3", shown[0].body)
        self.assertIn("package-purger-gui-1.0.3-1-any.pkg.tar.zst", shown[0].body)
        self.assertIn("https://github.com/", shown[0].body)

    def test_download_worker_native_flow_verifies_and_shows_command(self):
        result = _result()
        sums = update_check.BytesFetchResult(
            True,
            "ok",
            data=b"0" * 64 + b"  package-purger-gui-1.0.3-1-any.pkg.tar.zst\n",
        )
        dest_path = update_check.cache_dir() / "updates" / "1.0.3" / "package-purger-gui-1.0.3-1-any.pkg.tar.zst"

        def fake_download(asset, dest_dir, **kwargs):
            self.assertEqual(asset.name, "package-purger-gui-1.0.3-1-any.pkg.tar.zst")
            self.assertEqual(Path(dest_dir), update_check.cache_dir() / "updates" / "1.0.3")
            self.assertTrue(callable(kwargs["progress"]))
            self.assertTrue(callable(kwargs["cancel"]))
            verify = kwargs["verify"]
            verify_result = verify(dest_path)
            return update_check.DownloadResult(
                True,
                path=dest_path,
                size=100,
                verification=verify_result,
            )

        with mock.patch.object(update_check, "fetch_bytes", return_value=sums) as fetch, mock.patch.object(
            update_check, "download_asset", side_effect=fake_download
        ), mock.patch.object(update_check, "verify_download", return_value=update_check.VerifyResult(True, signature="unavailable")) as verify, mock.patch.object(
            self.window, "_toast"
        ), self._immediate_threading(), self._eager_glib():
            plan = update_check.update_plan(result.method, {"id": "arch"}, result.asset)
            self.assertTrue(self.window._start_update_download(result, plan))
        fetch.assert_called_once()
        verify.assert_called_once()
        self.assertFalse(self.window.settings_update_progress_row.get_visible())
        self.assertEqual(self.window.settings_update_verification_row.get_subtitle(), "Checksum verified (signature not checked)")
        self.assertTrue(self.window.settings_update_verification_row.get_visible())
        self.assertTrue(self.window.settings_update_command_row.get_visible())
        self.assertEqual(
            self.window.settings_update_command_row.get_subtitle(),
            f"sudo pacman -U {dest_path}",
        )
        self.assertTrue(self.window.settings_update_copy_button.get_visible())
        self.assertTrue(self.window.settings_update_folder_button.get_visible())

    def test_download_finished_native_verified_signature_and_copy(self):
        result = _result()
        path = Path(self.tmp.name) / "pkg.pkg.tar.zst"
        download_result = update_check.DownloadResult(
            True,
            path=path,
            verification=update_check.VerifyResult(True, signature="verified"),
        )
        plan = update_check.update_plan(result.method, {"id": "arch"}, result.asset)
        with mock.patch.object(self.window, "_toast") as toast:
            self.window._on_update_download_finished(download_result, result, plan)
        self.assertEqual(self.window.settings_update_verification_row.get_subtitle(), "Signature verified")
        self.assertEqual(self.window.settings_update_command_row.get_subtitle(), f"sudo pacman -U {path}")
        self.assertTrue(self.window.settings_update_copy_button.get_visible())
        toast.assert_called_with("Update downloaded.")
        with mock.patch.object(self.window, "_copy_to_clipboard", return_value=True) as copy, mock.patch.object(
            self.window, "_toast"
        ) as toast:
            self.assertTrue(self.window._on_copy_update_command_clicked())
        copy.assert_called_once_with(f"sudo pacman -U {path}")
        toast.assert_called_with("Command copied.")

    def test_download_failure_shows_error_and_no_ready_path(self):
        result = _result()
        download_result = update_check.DownloadResult(
            False,
            error="checksum_mismatch",
            message="SHA-256 mismatch",
        )
        plan = update_check.update_plan(result.method, {"id": "arch"}, result.asset)
        with mock.patch.object(self.window, "_on_error") as on_error:
            self.window._on_update_download_finished(download_result, result, plan)
        on_error.assert_called_once()
        self.assertIn("SHA-256 mismatch", on_error.call_args.args[0])
        self.assertEqual(self.window.settings_update_verification_row.get_subtitle(), "SHA-256 mismatch")
        self.assertIsNone(getattr(self.window, "_update_ready_path", None))
        self.assertFalse(self.window.settings_update_progress_row.get_visible())

    def test_download_cancelled_shows_toast_not_error(self):
        result = _result()
        download_result = update_check.DownloadResult(False, error="cancelled", message="Download cancelled")
        plan = update_check.update_plan(result.method, {"id": "arch"}, result.asset)
        with mock.patch.object(self.window, "_on_error") as on_error, mock.patch.object(self.window, "_toast") as toast:
            self.window._on_update_download_finished(download_result, result, plan)
        on_error.assert_not_called()
        toast.assert_called_once_with("Update download cancelled.")

    def test_appimage_download_finished_offers_restart(self):
        release = _release()
        result = _result(
            method={"method": "AppImage"},
            release=release,
            asset=release.asset_named("package-purger-gui-1.0.3-x86_64.AppImage"),
        )
        target = Path(self.tmp.name) / "PackagePurger.AppImage"
        plan = update_check.UpdatePlan(
            kind="self_replace",
            method="AppImage",
            target=target,
            writable=True,
            hint="",
            asset=result.asset,
        )
        download_result = update_check.DownloadResult(
            True,
            path=target,
            verification=update_check.VerifyResult(True, signature="unavailable"),
        )
        replace_result = update_check.ReplaceResult(True, target=target, backup=Path(str(target) + ".old"))
        with mock.patch.object(self.window, "_toast") as toast:
            self.window._on_update_download_finished(download_result, result, plan, replace_result)
        self.assertTrue(self.window.settings_update_restart_button.get_visible())
        self.assertTrue(self.window.settings_update_actions_row.get_visible())
        self.assertFalse(self.window.settings_update_download_button.get_visible())
        self.assertEqual(self.window._update_restart_target, target)
        toast.assert_called_with("Update installed. Restart to apply.")

    def test_appimage_replace_failure_reports_error(self):
        release = _release()
        result = _result(
            method={"method": "AppImage"},
            release=release,
            asset=release.asset_named("package-purger-gui-1.0.3-x86_64.AppImage"),
        )
        target = Path(self.tmp.name) / "PackagePurger.AppImage"
        plan = update_check.UpdatePlan(kind="self_replace", method="AppImage", target=target, writable=True, hint="", asset=result.asset)
        download_result = update_check.DownloadResult(True, path=target)
        replace_result = update_check.ReplaceResult(False, target=target, error="replace_failed", message="permission denied")
        with mock.patch.object(self.window, "_on_error") as on_error:
            self.window._on_update_download_finished(download_result, result, plan, replace_result)
        on_error.assert_called_once()
        self.assertIn("permission denied", on_error.call_args.args[0])
        self.assertFalse(self.window.settings_update_restart_button.get_visible())

    def test_restart_after_update_runs_target_and_closes(self):
        target = Path(self.tmp.name) / "PackagePurger.AppImage"
        self.window._update_restart_target = target
        with mock.patch.object(updates_tab.subprocess, "Popen") as popen, mock.patch.object(
            self.window, "close", create=True
        ) as close, mock.patch.object(self.window, "get_application", return_value=None):
            self.assertTrue(self.window._on_restart_after_update_clicked())
        popen.assert_called_once_with([str(target)], close_fds=True)
        close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
