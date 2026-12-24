"""GUI control tests for Phase 1: scan button, cancellation, input splitting."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import appimage, scanner

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger import gui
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



@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class SplitInputTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_existing_path_with_spaces_is_one_token(self):
        with tempfile.TemporaryDirectory(prefix="pp split ") as tmp:
            path = Path(tmp) / "My App"
            path.mkdir()
            self.assertEqual(self.window._split(str(path)), [str(path)])

    def test_commas_and_newlines_split(self):
        self.assertEqual(self.window._split("a, b\nc"), ["a", "b", "c"])

    def test_missing_path_with_spaces_splits(self):
        self.assertEqual(self.window._split("/no such path"), ["/no", "such", "path"])

    def test_home_path_with_spaces_expands(self):
        with tempfile.TemporaryDirectory(prefix="pp-home-") as tmp:
            target = Path(tmp) / "My App.AppImage"
            target.write_text("")
            with mock.patch.dict("os.environ", {"HOME": tmp}):
                self.assertEqual(self.window._split("~/My App.AppImage, firefox"), [str(target), "firefox"])


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class PreselectTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_packages_preselected_leftovers_not(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["firefox"], ["/tmp/leftover"])
        self.assertTrue(self.window.purge_store.get_item(0).selected)
        self.assertTrue(self.window.purge_store.get_item(1).selected)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ScanButtonTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_idle_click_runs_handler(self):
        handler = mock.Mock()
        btn = self.window._make_scan_button("Scan", handler)
        self.window._on_scan_button(btn, handler)
        handler.assert_called_once()

    def test_button_becomes_cancel_and_restores(self):
        btn = self.window._make_scan_button("Scan leftovers", lambda: None)
        self.window._launch(lambda: None, btn)
        self.assertEqual(btn._scan_stack.get_visible_child_name(), "cancel")
        self.assertTrue(btn.has_css_class("destructive-action"))
        self.assertTrue(btn.get_sensitive())
        self.window._finish()
        self.assertEqual(btn._scan_stack.get_visible_child_name(), "idle")
        self.assertTrue(btn.has_css_class("suggested-action"))

    def test_click_while_scanning_requests_stop(self):
        handler = mock.Mock()
        btn = self.window._make_scan_button("Scan", handler)
        self.window._launch(lambda: None, btn)
        self.window._on_scan_button(btn, handler)
        self.assertTrue(self.window._stop_event.is_set())
        self.assertFalse(btn.get_sensitive())
        handler.assert_not_called()

    def test_second_click_after_stop_is_ignored(self):
        btn = self.window._make_scan_button("Scan", lambda: None)
        self.window._launch(lambda: None, btn)
        with mock.patch.object(self.window, "_append") as append:
            self.window._on_scan_button(btn, lambda: None)
            self.window._on_scan_button(btn, lambda: None)
        append.assert_called_once()
        self.assertTrue(self.window._stop_event.is_set())


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class CancelledScanTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_purge_status_reports_cancelled(self):
        self.window._purge_populate(["firefox"], ["/tmp/leftover"], True)
        self.assertEqual(self.window.purge_status.get_text(), "Scan cancelled: 2 items found.")

    def test_leftovers_status_reports_cancelled(self):
        self.window._leftovers_populate([("package", "firefox", "/tmp/leftover")], True)
        self.assertEqual(self.window.leftovers_status.get_text(), "Scan cancelled: 1 leftover found.")

    def test_installed_scan_passes_stop_check(self):
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch("package_purger.gui.pacman.installed_details", return_value=[]) as details,
        ):
            self.window._on_installed_scan()
            target = launch.call_args[0][0]
            target()
        self.assertTrue(callable(details.call_args.kwargs["should_stop"]))

    def test_leftovers_options_read_before_worker(self):
        self.window.leftovers_user_only.set_active(False)
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch("package_purger.gui.scanner.scan_removed", return_value={}) as removed,
            mock.patch("package_purger.gui.scanner.scan_removed_appimages", return_value={}),
        ):
            self.window._start_leftovers_scan()
            target = launch.call_args[0][0]
            self.window.leftovers_user_only.set_active(True)
            target()
        self.assertTrue(removed.call_args.kwargs["include_system"])


class ScanCancellationTests(unittest.TestCase):
    def test_find_leftovers_stops(self):
        with tempfile.TemporaryDirectory(prefix="pp-cancel-") as tmp:
            root = Path(tmp)
            (root / "firefox").mkdir()
            self.assertEqual(scanner.find_leftovers({"firefox"}, [root], should_stop=lambda: True), [])
            self.assertEqual(len(scanner.find_leftovers({"firefox"}, [root])), 1)

    def test_scan_all_appimages_stops(self):
        self.assertEqual(appimage.scan_all_appimages(should_stop=lambda: True), [])


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class UnsupportedOSTests(unittest.TestCase):
    def test_unsupported_window_uses_status_page(self):
        with (
            mock.patch("package_purger.gui.Adw.ApplicationWindow") as win_cls,
            mock.patch("package_purger.gui.Adw.StatusPage") as page_cls,
        ):
            gui._show_unsupported(mock.Mock())
        page_cls.assert_called_once()
        self.assertIn("Unsupported", page_cls.call_args.kwargs["title"])
        win_cls.return_value.set_content.assert_called_once_with(page_cls.return_value)
        win_cls.return_value.present.assert_called_once()

    def test_main_exits_one_and_runs_app(self):
        with (
            mock.patch("package_purger.gui.os_detect.is_supported", return_value=False),
            mock.patch("package_purger.gui.Adw.Application") as app_cls,
            mock.patch("package_purger.gui.app.setup_logging"),
            mock.patch("package_purger.gui.app.install_excepthook"),
        ):
            rc = gui.main([])
        self.assertEqual(rc, 1)
        app_cls.return_value.connect.assert_called_once_with("activate", gui._show_unsupported)
        app_cls.return_value.run.assert_called_once_with([])


if __name__ == "__main__":
    unittest.main()
