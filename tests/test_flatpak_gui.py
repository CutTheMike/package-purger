"""Flatpak GUI workflow regression tests (Phase 1: detection + cache + env)."""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest import mock

from package_purger import flatpak

try:
    from package_purger.gui import PackagePurgerWindow

    GTK_AVAILABLE = True
except (Exception, SystemExit):  # no GTK/PyGObject or old runtime: skip GUI tests cleanly
    PackagePurgerWindow = None
    GTK_AVAILABLE = False


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class FlatpakCacheTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_cached_within_scan_calls_once(self):
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "app/org.example.App/x86_64/stable\n"
            self.assertTrue(self.window._flatpak_installed("org.example.App"))
            self.assertTrue(self.window._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_count, 1)

    def test_clear_flatpak_cache_forces_requery(self):
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "app/org.example.App/x86_64/stable\n"
            self.assertTrue(self.window._flatpak_installed("org.example.App"))
            self.window._clear_flatpak_cache()
            self.assertTrue(self.window._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_count, 2)

    def test_missing_flatpak_binary_is_not_installed(self):
        with mock.patch("package_purger.gui.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(self.window._flatpak_installed("org.example.App"))

    def test_flatpak_info_timeout_is_not_installed(self):
        with mock.patch(
            "package_purger.gui.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["flatpak"], 1),
        ) as run:
            self.assertFalse(self.window._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_QUERY_TIMEOUT)

    def test_negative_result_not_cached(self):
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 1
            self.assertFalse(self.window._flatpak_installed("org.example.App"))
            self.assertFalse(self.window._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_count, 2)

    def test_nonzero_returncode_is_not_installed(self):
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 1
            self.assertFalse(self.window._flatpak_installed("org.example.App"))

    def test_purge_clear_deleted_clears_flatpak_cache(self):
        self.window._flatpak_info_cache = {"org.example.App": True}
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"auto_refresh_after_delete": True}):
            self.window._purge_clear_deleted([])
        self.assertEqual(self.window._flatpak_info_cache, {})

    def test_on_purge_scan_clears_flatpak_cache(self):
        self.window._flatpak_info_cache = {"org.example.App": True}
        self.window.purge_entry.set_text("")
        with mock.patch.object(self.window, "_package_exists", return_value=False):
            self.window._on_purge_scan()
        self.assertEqual(self.window._flatpak_info_cache, {})

    def test_start_purge_scan_clears_flatpak_cache(self):
        self.window._flatpak_info_cache = {"org.example.App": True}
        with mock.patch.object(self.window, "_launch"):
            self.window._start_purge_scan(["org.example.App"])
        self.assertEqual(self.window._flatpak_info_cache, {})


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class FlatpakEnvTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_sudo_askpass_stripped_from_flatpak(self):
        prev = os.environ.get("SUDO_ASKPASS")
        os.environ["SUDO_ASKPASS"] = "/tmp/secret-askpass"
        try:
            with mock.patch("package_purger.gui.subprocess.run") as run:
                run.return_value.returncode = 0
                run.return_value.stdout = "app/org.example.App/x86_64/stable\n"
                self.window._flatpak_installed("org.example.App")
        finally:
            if prev is None:
                os.environ.pop("SUDO_ASKPASS", None)
            else:
                os.environ["SUDO_ASKPASS"] = prev
        kwargs = run.call_args.kwargs
        env = kwargs.get("env", {})
        self.assertNotIn("SUDO_ASKPASS", env)

    def test_flatpak_info_argv_no_shell(self):
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "app/org.example.App/x86_64/stable\n"
            self.window._flatpak_installed("org.example.App")
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["flatpak", "info", "--show-ref", "org.example.App"])
        self.assertNotIn("--app", args[0])
        self.assertFalse(kwargs.get("check", False))
        self.assertTrue(kwargs.get("capture_output"))
        self.assertTrue(kwargs.get("text"))
        self.assertEqual(kwargs.get("timeout"), flatpak.FLATPAK_QUERY_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
