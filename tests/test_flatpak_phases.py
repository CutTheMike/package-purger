"""Flatpak Phase 2/3/4/5 regression tests."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import flatpak, operations, scanner

try:
    from package_purger.gui import PackagePurgerWindow

    GTK_AVAILABLE = True
except (Exception, SystemExit):  # no GTK/PyGObject or old runtime: skip GUI tests cleanly
    PackagePurgerWindow = None
    GTK_AVAILABLE = False


def _touch(p: Path):
    p.mkdir(parents=True, exist_ok=True)


class FlatpakScannerTests(unittest.TestCase):
    def test_non_deep_includes_var_app_app_id_case_insensitive(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            app = home / ".var" / "app" / "Org.Example.App"
            _touch(app)
            _touch(app / "data")
            roots = [home / ".var"]
            with mock.patch("package_purger.paths.invoking_home", return_value=home):
                found = scanner.find_leftovers({"org.example.app"}, roots, deep=False)
            self.assertIn(app, found)
            # never descend into live Flatpak data
            self.assertNotIn(app / "data", found)

    def test_deep_matches_app_id_never_descends_live_data(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            app = home / ".var" / "app" / "org.example.App"
            _touch(app / "config" / "nested")
            roots = [home / ".var"]
            with mock.patch("package_purger.paths.invoking_home", return_value=home):
                found = scanner.find_leftovers({"org.example.App"}, roots, deep=True, max_depth=5)
            self.assertIn(app, found)
            self.assertNotIn(app / "config", found)
            self.assertNotIn(app / "config" / "nested", found)


class FlatpakRemoveTests(unittest.TestCase):
    def test_flatpak_remove_applies_trash_to_remaining_app_data(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            app = home / ".var" / "app" / "org.example.App"
            _touch(app)
            with (
                mock.patch("package_purger.paths.invoking_home", return_value=home),
                mock.patch("package_purger.operations.subprocess.run") as run,
                mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "trashed")) as delete,
            ):
                run.return_value.returncode = 0
                ok, msg = operations._flatpak_remove("org.example.App", False, trash=True)
            self.assertTrue(ok)
            self.assertEqual(msg, "removed")
            self.assertEqual(run.call_args.args[0], ["flatpak", "uninstall", "-y", "--delete-data", "org.example.App"])
            self.assertTrue(delete.call_args.kwargs["trash"])
            self.assertEqual(delete.call_args.kwargs["owner_pkg"], "org.example.App")

    def test_flatpak_remove_finds_invoking_home_data_under_sudo(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "alice"
            app = home / ".var" / "app" / "org.example.App"
            _touch(app)
            pwd_entry = mock.Mock(pw_dir=str(home))
            with (
                mock.patch("os.geteuid", return_value=0),
                mock.patch("pwd.getpwuid", return_value=pwd_entry),
                mock.patch.dict(os.environ, {"HOME": "/root", "SUDO_UID": "4242"}, clear=False),
                mock.patch("package_purger.operations.subprocess.run") as run,
                mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "trashed")) as delete,
            ):
                run.return_value.returncode = 0
                ok, msg = operations._flatpak_remove("org.example.App", False, trash=True)
            self.assertTrue(ok, msg)
            self.assertEqual(delete.call_args.args[0], app)
            self.assertTrue(delete.call_args.kwargs["trash"])

    def test_flatpak_remove_timeout_fails(self):
        with mock.patch(
            "package_purger.operations.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["flatpak"], 1),
        ) as run:
            ok, msg = operations._flatpak_remove("org.example.App", False, trash=True)
        self.assertFalse(ok)
        self.assertIn("timed out", msg)
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_UNINSTALL_TIMEOUT)

    def test_flatpak_installed_timeout_returns_false(self):
        operations.clear_flatpak_cache()
        with mock.patch(
            "package_purger.operations.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["flatpak"], 1),
        ) as run:
            result = operations._flatpak_installed("org.example.Timeout")
        self.assertFalse(result)
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_QUERY_TIMEOUT)
        operations.clear_flatpak_cache()

    def test_flatpak_remove_missing_binary_fails(self):
        with mock.patch(
            "package_purger.operations.subprocess.run",
            side_effect=FileNotFoundError("flatpak"),
        ):
            ok, msg = operations._flatpak_remove("org.example.App", False, trash=True)
        self.assertFalse(ok)
        self.assertIn("flatpak", msg)

    def test_flatpak_remove_dry_run_no_subprocess_no_mutation(self):
        with mock.patch("package_purger.operations.subprocess.run") as run:
            ok, msg = operations._flatpak_remove("org.example.App", True, trash=True)
        self.assertTrue(ok)
        self.assertIn("dry-run: flatpak uninstall -y --delete-data org.example.App", msg)
        run.assert_not_called()

    def test_remove_packages_passes_trash_to_flatpak_remove(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.CRITICAL_PACKAGES", set()),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.pacman.other_owner", return_value=None),
            mock.patch("package_purger.operations._flatpak_installed", return_value=True),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=[]),
            mock.patch("package_purger.operations.scanner.find_leftovers", return_value=[]),
            mock.patch("package_purger.operations._flatpak_remove", return_value=(True, "removed")) as fp,
            mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "ok")),
            mock.patch("package_purger.operations.pacman.orphans", return_value=[]),
        ):
            rc = operations.remove_packages(
                ["org.example.App"], dry_run=False, yes=True, trash=True, log=lambda _: None
            )
        self.assertEqual(rc, 0)
        self.assertTrue(fp.call_args.kwargs["trash"])


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class FlatpakGuiPhaseTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_flatpak_package_type_label(self):
        item = self.window._purge_package_item(
            "org.example.App", {}, {}, {"org.example.App": {"package_type": "flatpak"}}
        )
        self.assertEqual(item.kind, "package")
        self.assertEqual(item.package_type, "flatpak")
        self.assertEqual(item.label, "[Flatpak] org.example.App")

    def test_confirm_delete_mentions_flatpak_delete_data_and_trash(self):
        captured = {}
        with (
            mock.patch.object(self.window, "_flatpak_installed", return_value=True),
            mock.patch.object(
                self.window, "_confirm", side_effect=lambda msg, cb, **kw: captured.setdefault("msg", msg)
            ),
            mock.patch.object(self.window, "_run_privileged"),
            mock.patch("package_purger.gui.app_config.gui_settings", return_value={"warn_critical_packages": True}),
        ):
            self.window._confirm_delete(["org.example.App"], [], {"trash": True, "dry": False}, snapshot=True)
        msg = captured["msg"]
        self.assertIn("flatpak uninstall -y --delete-data org.example.App", msg)
        self.assertIn("trash applies to leftovers only", msg)
        self.assertIn("System snapshot does not restore", msg)


if __name__ == "__main__":
    unittest.main()
