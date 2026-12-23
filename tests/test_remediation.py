"""Regression tests for the dry-run remediation plan."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import appimage, candidates, operations, paths, purger, scanner, snapshots

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow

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
            'gi is importable but the GUI import failed; ignoring this would silently '
            'skip GUI tests (B9 strict mode) ' + repr(_exc)
        ) from _exc



class CandidatePrecisionTests(unittest.TestCase):
    def test_removed_candidates_skip_archive_noise(self):
        files = [
            "/usr/include/evolution/foo.h",
            "/usr/share/locale/da/LC_MESSAGES/evolution.mo",
            "/usr/share/locale/de/LC_MESSAGES/evolution.mo",
            "/usr/lib/extensions/foo.so",
            "/usr/share/licenses/evolution/COPYING",
            "/usr/share/doc/evolution/README",
            "/usr/bin/evolution",
            "/usr/share/applications/evolution.desktop",
        ]
        with (
            mock.patch(
                "package_purger.candidates.pacman.cached_package_files",
                return_value=files,
            ),
            mock.patch(
                "package_purger.candidates.desktop_aliases_from_files",
                return_value=set(),
            ),
        ):
            result = candidates.candidates_for_removed("evolution")

        self.assertIn("evolution", result)
        for noise in (
            "include",
            "licenses",
            "extensions",
            "doc",
            "da",
            "de",
            "evolution.mo",
            "foo.h",
            "foo.so",
            "README",
            "COPYING",
        ):
            self.assertNotIn(noise, result)

    def test_removed_candidates_keep_executables_and_desktop_names(self):
        files = ["/usr/bin/example-bin", "/usr/share/applications/example.desktop"]
        with (
            mock.patch(
                "package_purger.candidates.pacman.cached_package_files",
                return_value=files,
            ),
            mock.patch(
                "package_purger.candidates.desktop_aliases_from_files",
                return_value=set(),
            ),
        ):
            result = candidates.candidates_for_removed("example")
        self.assertIn("example-bin", result)
        self.assertIn("example", result)

    def test_short_package_name_is_kept(self):
        with mock.patch(
            "package_purger.candidates.pacman.cached_package_files",
            return_value=[],
        ):
            self.assertIn("go", candidates.candidates_for_removed("go"))

    def test_known_aliases_match_exact_package_name_only(self):
        self.assertEqual(candidates.known_aliases("firefox"), {"firefox"})
        self.assertEqual(candidates.known_aliases("thunderbird-gnome-theme-git"), set())

    def test_generic_prefix_stripping_is_filtered(self):
        self.assertNotIn("build", candidates.candidates_for_removed("python-build"))


class ScanPrecisionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-remediation-")
        self.home = Path(self._tmp.name) / "home"
        self.root = self.home / ".config"
        self.root.mkdir(parents=True)
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self._tmp.cleanup()

    def test_generic_directory_names_are_not_matched(self):
        for name in ("include", "extensions", "licenses", "user-dirs.dirs", "snapshot"):
            (self.root / name).mkdir()
        result = scanner.find_leftovers(
            {"include", "extensions", "licenses", "user", "snapshot"},
            [self.root],
        )
        self.assertEqual(result, [])

    def test_package_name_still_matches_exact_directory(self):
        (self.root / "evolution").mkdir()
        result = scanner.find_leftovers({"evolution"}, [self.root])
        self.assertEqual([p.name for p in result], ["evolution"])

    def test_protected_paths_are_skipped(self):
        target = self.root / "example"
        target.mkdir()
        with mock.patch(
            "package_purger.paths.is_protected",
            side_effect=lambda p: Path(p).name == "example",
        ):
            result = scanner.find_leftovers({"example"}, [self.root])
        self.assertEqual(result, [])

    def test_deep_scan_does_not_enter_flatpak_app_data(self):
        app_data = self.home / ".var" / "app" / "com.example.App" / "data"
        app_data.mkdir(parents=True)
        (app_data / "needle").mkdir()
        result = scanner.find_leftovers({"needle"}, [self.home / ".var"], deep=True, max_depth=5)
        self.assertEqual(result, [])


class AppImageDetectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-appimage-")
        self.home = Path(self._tmp.name) / "home"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        self.flatpak_data = self.home / ".var" / "app" / "com.example.App"
        (self.flatpak_data / "data").mkdir(parents=True)
        self.appimage = self.bin / "com.example.App.AppImage"
        self.appimage.write_text("fake")
        self.appimage.chmod(0o755)
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self._tmp.cleanup()

    def _candidates(self):
        with mock.patch.object(appimage, "search_roots", return_value=[self.home, self.bin]):
            return appimage.find_candidates("com.example.App")

    def test_find_candidates_includes_flatpak_app_data(self):
        result = {str(p) for p in self._candidates()}
        self.assertIn(str(self.appimage), result)
        self.assertIn(str(self.flatpak_data), result)

    def _run_cli(self, *args):
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        env["PACKAGE_PURGER_LOG_DIR"] = str(Path(self._tmp.name) / "logs")
        return subprocess.run(
            [sys.executable, "-m", "package_purger", *args],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
        )

    def test_auto_detected_dry_run_previews_without_yes(self):
        cp = self._run_cli("remove", "com.example.App", "--dry-run")
        output = cp.stdout + cp.stderr
        self.assertEqual(cp.returncode, 0, output)
        self.assertIn(str(self.appimage), output)
        self.assertIn(str(self.flatpak_data), output)
        self.assertIn("Total estimated space", output)
        self.assertTrue(self.appimage.exists())
        self.assertTrue(self.flatpak_data.exists())

    def test_real_auto_detected_purge_still_requires_yes(self):
        cp = self._run_cli("remove", "com.example.App")
        self.assertNotEqual(cp.returncode, 0)
        self.assertIn("--yes", cp.stdout + cp.stderr)
        self.assertTrue(self.appimage.exists())
        self.assertTrue(self.flatpak_data.exists())


class ProtectedPathTests(unittest.TestCase):
    def test_system_roots_and_home_are_protected(self):
        for path in ("/", "/home", "/etc", "/usr", "/var/lib", "/boot", str(Path.home())):
            self.assertTrue(paths.is_protected(Path(path)), path)

    def test_etc_children_are_protected(self):
        self.assertTrue(paths.is_protected(Path("/etc/iwd")))

    def test_critical_subtrees_are_protected(self):
        self.assertTrue(paths.is_protected(Path("/etc/pacman.d")))
        self.assertTrue(paths.is_protected(Path("/usr/lib/systemd/system")))

    def test_normal_leftover_is_not_protected(self):
        self.assertFalse(paths.is_protected(Path("/usr/lib/firefox")))

    def test_delete_path_refuses_protected_path(self):
        ok, msg = purger.delete_path(Path("/etc/iwd"), dry_run=True)
        self.assertFalse(ok)
        self.assertIn("protected", msg)


class SizeEstimateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-size-")
        self.root = Path(self._tmp.name) / "root"
        self.root.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_estimate_size_sums_nested_files(self):
        (self.root / "a").write_bytes(b"x" * 100)
        nested = self.root / "b" / "c"
        nested.mkdir(parents=True)
        (nested / "d").write_bytes(b"x" * 200)
        size, complete = paths.estimate_size(self.root)
        self.assertEqual(size, 300)
        self.assertTrue(complete)

    def test_estimate_size_skips_symlinks(self):
        (self.root / "file").write_bytes(b"x" * 10)
        outside = Path(self._tmp.name) / "outside"
        outside.write_bytes(b"x" * 1000)
        (self.root / "link").symlink_to(outside)
        size, complete = paths.estimate_size(self.root)
        self.assertEqual(size, 10)
        self.assertTrue(complete)

    def test_estimate_size_missing_path(self):
        self.assertEqual(paths.estimate_size(self.root / "missing"), (0, True))

    def test_format_size(self):
        self.assertEqual(paths.format_size(0), "0 B")
        self.assertEqual(paths.format_size(1024), "1.0 KiB")
        self.assertEqual(paths.format_size(1536), "1.5 KiB")


class SnapshotDryRunTests(unittest.TestCase):
    def test_dry_run_prints_message_without_subprocess(self):
        output = io.StringIO()
        with (
            mock.patch(
                "package_purger.snapshots._sudo",
                return_value=["timeshift", "--create"],
            ),
            mock.patch("package_purger.snapshots.subprocess.run") as run_mock,
            redirect_stdout(output),
        ):
            ok = snapshots.create_snapshot("example", dry_run=True, manager="timeshift")
        self.assertTrue(ok)
        run_mock.assert_not_called()
        self.assertIn("Creating snapshot (dry-run)", output.getvalue())


class DryRunTotalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-total-")
        self.home = Path(self._tmp.name) / "home"
        self.leftover = self.home / ".config" / "total-pkg"
        self.leftover.mkdir(parents=True)
        (self.leftover / "file").write_bytes(b"x" * 100)
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self._tmp.cleanup()

    def test_cli_dry_run_reports_total_and_keeps_files(self):
        env = dict(os.environ)
        env["PACKAGE_PURGER_LOG_DIR"] = str(Path(self._tmp.name) / "logs")
        cp = subprocess.run(
            [sys.executable, "-m", "package_purger", "purge", "--dry-run", "--yes", "--user-only", "total-pkg"],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
        )
        output = cp.stdout + cp.stderr
        self.assertEqual(cp.returncode, 0, output)
        self.assertIn("Total estimated space", output)
        self.assertIn("100 B", output)
        self.assertTrue((self.leftover / "file").exists())

    def test_cli_real_purge_reports_freed_space(self):
        env = dict(os.environ)
        env["PACKAGE_PURGER_LOG_DIR"] = str(Path(self._tmp.name) / "logs")
        cp = subprocess.run(
            [sys.executable, "-m", "package_purger", "purge", "--yes", "--user-only", "--permanent", "total-pkg"],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
        )
        output = cp.stdout + cp.stderr
        self.assertEqual(cp.returncode, 0, output)
        self.assertIn("Total freed space", output)
        self.assertFalse(self.leftover.exists())


class PurgeNamesExitCodeTests(unittest.TestCase):
    def test_appimage_failure_is_not_overwritten(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=["x"]),
            mock.patch("package_purger.operations.appimage.purge", return_value=1),
        ):
            rc = operations.purge_names(["x"], yes=True, log=lambda _: None)
        self.assertEqual(rc, 1)

    def test_later_appimage_success_keeps_earlier_failure(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=["x"]),
            mock.patch("package_purger.operations.appimage.purge", side_effect=[1, 0]),
        ):
            rc = operations.purge_names(["a", "b"], yes=True, log=lambda _: None)
        self.assertEqual(rc, 1)

    def test_remove_packages_keeps_earlier_appimage_failure(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations._flatpak_installed", return_value=False),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=["x"]),
            mock.patch("package_purger.operations.appimage.purge", side_effect=[1, 0]),
        ):
            rc = operations.remove_packages(["a", "b"], dry_run=True, yes=True, leftover_paths=[], log=lambda _: None)
        self.assertEqual(rc, 1)


class ForceSystemTests(unittest.TestCase):
    def test_operations_require_confirmation(self):
        calls = []
        rc = operations.remove_packages(
            ["example"],
            dry_run=True,
            yes=False,
            force_system=True,
            confirm=lambda prompt: calls.append(prompt) or False,
            log=lambda _: None,
        )
        self.assertEqual(rc, 1)
        self.assertTrue(calls)

    def test_operations_accept_confirmation(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=[]),
            mock.patch("package_purger.operations.candidates.candidates_for_removed", return_value={"example"}),
            mock.patch("package_purger.operations.scanner.find_leftovers", return_value=[]),
        ):
            rc = operations.purge_names(
                ["example"],
                dry_run=True,
                yes=False,
                force_system=True,
                confirm=lambda _: True,
                log=lambda _: None,
            )
        self.assertEqual(rc, 0)

    def _run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "package_purger", *args],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
        )

    def test_non_interactive_force_system_requires_yes(self):
        cp = self._run_cli("remove", "firefox", "--dry-run", "--force-system")
        output = cp.stdout + cp.stderr
        self.assertNotEqual(cp.returncode, 0)
        self.assertIn("force-system requires confirmation", output)

    def test_force_system_with_yes_does_not_prompt(self):
        cp = self._run_cli(
            "remove",
            "firefox",
            "--dry-run",
            "--force-system",
            "--yes",
        )
        output = cp.stdout + cp.stderr
        self.assertEqual(cp.returncode, 0, output)
        self.assertNotIn("force-system requires confirmation", output)
        self.assertIn("firefox", output)


class CLIEntrypointTests(unittest.TestCase):
    def test_direct_script_invocation(self):
        cp = subprocess.run(
            [sys.executable, str(ROOT / "package_purger" / "cli.py"), "--help"],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("usage:", cp.stdout)

    def test_wrapper_script_runs(self):
        cp = subprocess.run(
            [str(ROOT / "package-purger"), "--help"],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("usage:", cp.stdout)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class DeepScanWarningTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def _toggle(self, row):
        with mock.patch.object(self.window, "_deep_warning") as warning:
            row.set_active(True)
        warning.assert_called_once()
        return warning.call_args[0][0]

    def test_purge_toggle_shows_warning(self):
        self._toggle(self.window.purge_deep)
        self.assertTrue(self.window.purge_deep.get_active())

    def test_purge_cancel_turns_switch_off(self):
        done = self._toggle(self.window.purge_deep)
        done(False)
        self.assertFalse(self.window.purge_deep.get_active())
        self.assertFalse(self.window._deep_ack["purge"])

    def test_purge_acknowledge_keeps_switch_on(self):
        done = self._toggle(self.window.purge_deep)
        done(True)
        self.assertTrue(self.window.purge_deep.get_active())
        self.assertTrue(self.window._deep_ack["purge"])

    def test_purge_scan_after_acknowledgement_does_not_warn_again(self):
        done = self._toggle(self.window.purge_deep)
        done(True)
        self.window.purge_entry.set_text("firefox")
        with (
            mock.patch.object(self.window, "_deep_warning") as warning,
            mock.patch.object(self.window, "_launch") as launch,
        ):
            self.window._on_purge_scan()
        warning.assert_not_called()
        launch.assert_called_once()

    def test_purge_scan_without_acknowledgement_warns(self):
        self._toggle(self.window.purge_deep)
        self.window.purge_entry.set_text("firefox")
        with (
            mock.patch.object(self.window, "_deep_warning") as warning,
            mock.patch.object(self.window, "_launch") as launch,
        ):
            self.window._on_purge_scan()
        warning.assert_called_once()
        launch.assert_not_called()

    def test_purge_without_deep_starts_scan(self):
        self.window.purge_entry.set_text("firefox")
        with (
            mock.patch.object(self.window, "_deep_warning") as warning,
            mock.patch.object(self.window, "_launch") as launch,
        ):
            self.window._on_purge_scan()
        warning.assert_not_called()
        launch.assert_called_once()

    def test_leftovers_toggle_shows_warning(self):
        self._toggle(self.window.leftovers_deep)
        self.assertTrue(self.window.leftovers_deep.get_active())

    def test_leftovers_cancel_turns_switch_off(self):
        done = self._toggle(self.window.leftovers_deep)
        done(False)
        self.assertFalse(self.window.leftovers_deep.get_active())
        self.assertFalse(self.window._deep_ack["leftovers"])

    def test_warning_has_understand_button_and_callback(self):
        dialog = mock.MagicMock()
        callback = mock.Mock()
        with mock.patch(
            "package_purger.gui.Adw.AlertDialog",
            return_value=dialog,
        ):
            self.window._deep_warning(callback)
        dialog.add_response.assert_any_call("understand", "I understand")
        handler = dialog.connect.call_args[0][1]
        handler(dialog, "understand")
        callback.assert_called_once_with(True)
        callback.reset_mock()
        handler(dialog, "cancel")
        callback.assert_called_once_with(False)


class _FakeListItem:
    """Minimal stand-in for a Gtk.ListItem in a recycling test."""

    def __init__(self, item):
        self.item = item
        self.binding = None

    def get_item(self):
        return self.item

    def set_child(self, child):
        self.child = child


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class CheckboxRecyclingTests(unittest.TestCase):
    def setUp(self):
        from package_purger.gui import (
            AppImageRowItem,
            InstalledRowItem,
            LeftoverRowItem,
            PurgeRowItem,
        )

        self.window = PackagePurgerWindow()
        self.factories = [
            ("purge", self.window._purge_setup, self.window._purge_bind, self.window._purge_unbind, PurgeRowItem),
            (
                "installed",
                self.window._installed_cb_setup,
                self.window._installed_cb_bind,
                self.window._installed_cb_unbind,
                InstalledRowItem,
            ),
            (
                "appimage",
                self.window._appimage_cb_setup,
                self.window._appimage_cb_bind,
                self.window._appimage_cb_unbind,
                AppImageRowItem,
            ),
            (
                "leftovers",
                self.window._leftovers_cb_setup,
                self.window._leftovers_cb_bind,
                self.window._leftovers_cb_unbind,
                LeftoverRowItem,
            ),
        ]

    def test_rebind_does_not_touch_previous_item(self):
        for name, setup, bind, unbind, item_cls in self.factories:
            with self.subTest(factory=name):
                first = item_cls()
                first.selected = True
                second = item_cls()
                second.selected = True
                li = _FakeListItem(first)
                setup(None, li)
                bind(None, li)
                unbind(None, li)
                self.assertIsNone(li.binding)
                li.item = second
                bind(None, li)
                li.check.set_active(False)
                self.assertTrue(first.selected)
                self.assertFalse(second.selected)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class CloseWhileRunningTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_close_blocked_while_running(self):
        self.window.running = True
        with (
            mock.patch.object(self.window.mtp, "stop") as stop,
            mock.patch("package_purger.gui.Adw.AlertDialog") as dialog_cls,
        ):
            result = self.window._on_close()
        self.assertTrue(result)
        stop.assert_not_called()
        dialog_cls.return_value.present.assert_called_once_with(self.window)

    def test_close_allowed_when_idle(self):
        self.window.running = False
        with mock.patch.object(self.window.mtp, "stop") as stop:
            result = self.window._on_close()
        self.assertFalse(result)
        stop.assert_called_once()


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ConfirmDialogTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def _show(self, callback):
        dialog = mock.MagicMock()
        with mock.patch(
            "package_purger.gui.Adw.AlertDialog",
            return_value=dialog,
        ):
            self.window._confirm("Delete these paths?", callback)
        return dialog

    def test_default_response_is_cancel(self):
        dialog = self._show(mock.Mock())
        dialog.set_default_response.assert_called_once_with("cancel")
        dialog.add_response.assert_any_call("cancel", "Cancel")
        dialog.set_response_appearance.assert_called_once_with("confirm", mock.ANY)

    def test_cancel_response_denies(self):
        callback = mock.Mock()
        dialog = self._show(callback)
        handler = dialog.connect.call_args[0][1]
        handler(dialog, "cancel")
        callback.assert_called_once_with(False)

    def test_confirm_response_allows(self):
        callback = mock.Mock()
        dialog = self._show(callback)
        handler = dialog.connect.call_args[0][1]
        handler(dialog, "confirm")
        callback.assert_called_once_with(True)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ForceSystemWarningTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-force-warning-")
        self._old_config = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self.window.mtp.stop()
        if self._old_config is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old_config
        self._tmp.cleanup()

    def _toggle(self, row):
        with mock.patch.object(self.window, "_force_warning") as warning:
            row.set_active(True)
        warning.assert_called_once()
        return warning.call_args[0][0]

    def test_force_toggle_shows_warning(self):
        self._toggle(self.window.purge_force)
        self.assertTrue(self.window.purge_force.get_active())

    def test_force_cancel_turns_switch_off(self):
        done = self._toggle(self.window.purge_force)
        done(False)
        self.assertFalse(self.window.purge_force.get_active())

    def test_force_acknowledge_keeps_switch_on(self):
        done = self._toggle(self.window.purge_force)
        done(True)
        self.assertTrue(self.window.purge_force.get_active())

    def test_force_prompts_again_after_reenable(self):
        done = self._toggle(self.window.purge_force)
        done(True)
        self.window.purge_force.set_active(False)
        self._toggle(self.window.purge_force)

    def test_skip_confirmation_switch_is_gone(self):
        self.assertFalse(hasattr(self.window, "purge_skip_confirm"))

    def test_warning_defaults_to_cancel(self):
        dialog = mock.MagicMock()
        with mock.patch(
            "package_purger.gui.Adw.AlertDialog",
            return_value=dialog,
        ):
            self.window._force_warning(mock.Mock())
        dialog.add_response.assert_any_call("cancel", "Cancel")
        dialog.set_default_response.assert_called_once_with("cancel")
        dialog.set_response_appearance.assert_called_once_with("understand", mock.ANY)

    def test_non_dry_delete_always_confirms(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["firefox"], [])
        self.window.purge_dry.set_active(False)
        with (
            mock.patch.object(self.window, "_snapshot_choice") as choice,
            mock.patch.object(self.window, "_confirm") as confirm,
            mock.patch.object(self.window, "_run_privileged") as run,
        ):
            self.window._on_purge_delete_selected()
            choice.call_args[0][0]("delete")
        confirm.assert_called_once()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
