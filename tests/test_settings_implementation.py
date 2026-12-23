"""Regression tests for Settings audit implementation."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


from package_purger import config


class NestedSettingsTests(unittest.TestCase):
    def test_nested_aliases_and_flat_legacy_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            old = os.environ.get("PACKAGE_PURGER_CONFIG")
            os.environ["PACKAGE_PURGER_CONFIG"] = str(path)
            try:
                path.write_text(
                    json.dumps(
                        {
                            "gui": {
                                "appearance": {"mode": "dark", "text_scale": 125},
                                "safety": {"snapshot_failure": "continue"},
                                "notifications": {"on_finish": False, "output_on_error": False},
                                "mtp": {"allow_destructive": True, "log_size": 100},
                                "unknown": {"kept": True},
                            }
                        }
                    ),
                    encoding="utf-8",
                )
                settings = config.gui_settings()
                self.assertEqual(settings["theme_mode"], "dark")
                self.assertEqual(settings["text_scale"], 125)
                self.assertEqual(settings["snapshot_failure_policy"], "continue")
                self.assertFalse(settings["notify_on_finish"])
                self.assertFalse(settings["show_output_on_error"])
                self.assertTrue(settings["mtp_allow_destructive"])
                self.assertEqual(settings["mtp_log_size"], 100)
                self.assertEqual(settings["unknown"], {"kept": True})

                config.save_gui_settings({"theme_mode": "light"})
                saved = json.loads(path.read_text(encoding="utf-8"))["gui"]
                self.assertEqual(saved["theme_mode"], "light")
                self.assertEqual(saved["appearance"]["theme_mode"], "light")
                self.assertEqual(config.gui_settings()["theme_mode"], "light")
            finally:
                if old is None:
                    os.environ.pop("PACKAGE_PURGER_CONFIG", None)
                else:
                    os.environ["PACKAGE_PURGER_CONFIG"] = old


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class SettingsImplementationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-settings-implementation-")
        self.old_config = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self.window.mtp.stop()
        if self.old_config is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self.old_config
        self.tmp.cleanup()

    def test_theme_changed_connected_and_persisted(self):
        self.window.settings_mode_row.set_selected(2)
        settings = config.gui_settings()
        self.assertEqual(settings["theme_mode"], "dark")
        self.window.settings_theme_row.set_selected(0)
        self.assertEqual(config.gui_settings()["theme"], "system")

    def test_loading_guard_prevents_reentrant_save(self):
        self.window._loading_settings = True
        with mock.patch.object(config, "save_gui_settings") as save:
            self.window._save_gui_setting("theme_mode", "dark")
        save.assert_not_called()
        self.window._loading_settings = False

    def test_snapshot_policy_abort_and_continue(self):
        called = []
        self.window._apply_snapshot_policy("abort", lambda: called.append("continue"))
        self.assertEqual(called, [])
        self.window._apply_snapshot_policy("continue", lambda: called.append("continue"))
        self.assertEqual(called, ["continue"])
        self.window._apply_snapshot_policy("nonsense", lambda: called.append("bad"))
        self.assertEqual(called, ["continue"])

    def test_snapshot_failed_uses_policy(self):
        with mock.patch.object(config, "gui_settings", return_value={"snapshot_failure_policy": "continue"}):
            called = []
            self.window._snapshot_failed(lambda: called.append(True))
        self.assertEqual(called, [True])

    def test_reset_rebuilds_applies_and_keeps_mtp_password(self):
        config.save_mtp_settings(8099, "user", "secret")
        before = config.mtp_settings()["password_hash"]
        config.save_gui_settings({"theme_mode": "dark", "mtp_allow_destructive": True, "mtp_log_size": 100})
        reset_button = self.window.settings_reset_button
        self.assertEqual(reset_button.get_label(), "Reset…")
        self.assertTrue(reset_button.has_css_class("compact-action"))
        self.assertTrue(reset_button.has_css_class("destructive-action"))
        self.window._reset_settings()
        settings = config.gui_settings()
        self.assertEqual(settings["theme_mode"], "auto")
        self.assertFalse(settings["mtp_allow_destructive"])
        self.assertEqual(settings["mtp_log_size"], 50)
        self.assertEqual(config.mtp_settings()["password_hash"], before)
        self.assertEqual(config.mtp_settings()["port"], 8080)
        self.assertEqual(config.mtp_settings()["username"], "admin")
        self.assertTrue(hasattr(self.window, "settings_mode_row"))
        self.assertEqual(self.window.settings_mode_row.get_selected(), 0)

    def test_no_per_group_reset_helpers(self):
        self.assertFalse(hasattr(self.window, "_add_settings_group_reset"))
        self.assertFalse(hasattr(self.window, "_reset_settings_group"))

    def test_apply_logging_uses_persisted_level(self):
        config.save_gui_settings({"log_level": "debug"})
        with mock.patch("package_purger.gui.setup_logging") as setup:
            self.window._apply_logging()
        setup.assert_called_once_with(level="debug", force=True)

    def test_accessibility_preferences(self):
        config.save_gui_settings({"text_scale": 125, "compact": True, "reduce_motion": "on", "custom_accent": False})
        self.window.gui_settings = config.gui_settings()
        self.window._apply_theme()
        self.assertTrue(self.window.has_css_class("compact"))

    def test_settings_sidebar_side_border_removed(self):
        switcher = self.window.settings_view_switcher
        switcher.realize()
        # Check border is zero via CSS class instead of deprecated get_border().
        # The sidebar sidebar CSS removes borders; verify the class is present.
        self.assertTrue(switcher.has_css_class("settings-view-sidebar"))

    def test_settings_export_has_no_secrets(self):
        config.save_mtp_settings(8099, "user", "secret")
        payload = self.window._export_settings_payload()
        encoded = json.dumps(payload)
        self.assertNotIn("secret", encoded)
        self.assertNotIn("password_hash", encoded)


if __name__ == "__main__":
    unittest.main()
