"""Phase 5 GUI and settings tests for package-purger."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config
from package_purger import config as app_config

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



class ConfigGUITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-phase5-")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")

    def tearDown(self):
        os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        self._tmp.cleanup()

    def test_defaults_are_available(self):
        settings = config.gui_settings()
        self.assertEqual(settings["theme_mode"], "auto")
        self.assertTrue(settings["trash_mode"])
        self.assertEqual(settings["max_results"], 200)

    def test_save_merges_and_clamps(self):
        saved = config.save_gui_settings({"max_results": 99999, "theme_mode": "dark"})
        self.assertEqual(saved["max_results"], 2000)
        self.assertEqual(saved["theme_mode"], "dark")
        self.assertEqual(config.gui_settings()["theme_mode"], "dark")

    def test_app_config_alias(self):
        self.assertIs(app_config.gui_settings, config.gui_settings)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GUISettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-phase5-gui-")
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        (self.home / ".config").mkdir()
        os.environ["HOME"] = str(self.home)
        os.environ["PACKAGE_PURGER_CONFIG"] = str(self.home / ".config" / "package-purger" / "config.json")

    def tearDown(self):
        os.environ.pop("HOME", None)
        os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        self._tmp.cleanup()

    def test_window_constructs_with_preferences(self):
        window = PackagePurgerWindow()
        self.assertIsNotNone(window.settings_button)
        window._open_preferences()
        self.assertIsNotNone(window.preferences_dialog)

    def test_theme_validation(self):
        window = PackagePurgerWindow()
        self.assertFalse(window._validate_theme_css("@import url('x');"))
        self.assertFalse(window._validate_theme_css("x" * (300 * 1024)))
        # required contrast variables
        self.assertFalse(window._validate_theme_css(":root { --accent-color: red; }"))
        # remote url() rejected; local url() allowed
        self.assertFalse(
            window._validate_theme_css(
                ":root{--window-bg-color:#fff;--window-fg-color:#000;}x{background:url(http://evil.example/x.png);}"
            )
        )
        self.assertFalse(
            window._validate_theme_css(
                ":root{--window-bg-color:#fff;--window-fg-color:#000;}x{background:url(https://evil.example/x.png);}"
            )
        )
        self.assertTrue(
            window._validate_theme_css(
                ":root{--window-bg-color:#fff;--window-fg-color:#000;}x{background:url('local-bg.png');}"
            )
        )
        # valid minimal theme with required vars
        self.assertTrue(window._validate_theme_css(":root { --window-bg-color: #ffffff; --window-fg-color: #000000; }"))

    def test_theme_apply_does_not_subprocess(self):
        window = PackagePurgerWindow()
        with mock.patch("subprocess.Popen") as popen, mock.patch("subprocess.run") as run:
            window._apply_theme()
        popen.assert_not_called()
        run.assert_not_called()

    def test_flatpak_cache(self):
        window = PackagePurgerWindow()
        with mock.patch("package_purger.gui.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(window._flatpak_installed("org.example.App"))
            self.assertTrue(window._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_count, 1)

    def test_installed_page_hidden_on_unsupported(self):
        # C21: apt is now supported; use a genuinely unsupported manager.
        with (
            mock.patch("package_purger.os_detect.detect_package_manager", return_value="unknown"),
            mock.patch("package_purger.gui.flatpak.available", return_value=False),
        ):
            window = PackagePurgerWindow()
        self.assertFalse(getattr(window, "_installed_supported", True))
        window = PackagePurgerWindow()
        window._open_preferences()
        first = window.preferences_dialog
        window._open_preferences()
        self.assertIs(window.preferences_dialog, first)

    def test_owner_cache(self):
        with mock.patch("package_purger.pkgman.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "/tmp/x is owned by foo 1.0"
            with mock.patch("package_purger.pkgman._pm", return_value="pacman"):
                from package_purger import pkgman

                pkgman.clear_owner_cache()
                self.assertEqual(pkgman.other_owner("/tmp/x"), "foo")
                self.assertEqual(pkgman.other_owner("/tmp/x"), "foo")
        self.assertEqual(run.call_count, 1)

    def test_mtp_watchdog(self):
        from package_purger.mtp import MTPController

        controller = MTPController()
        self.assertTrue(controller.watchdog())


if __name__ == "__main__":
    unittest.main()
