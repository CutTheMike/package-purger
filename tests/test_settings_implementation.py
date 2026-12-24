"""Regression tests for Settings audit implementation."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk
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
        with mock.patch("package_purger.gui.tabs.settings.setup_logging") as setup:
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
        self.assertTrue(switcher.has_css_class("settings-view-sidebar"))
        provider = self.window._settings_sidebar_css_provider
        self.assertIsInstance(provider, Gtk.CssProvider)
        css = provider.to_string()
        self.assertIn("settings-view-sidebar", css)
        self.assertIn("border-right-style: none", css)
        self.assertIn("border-left-style: none", css)
        self.assertIsNotNone(self.window._settings_sidebar_css_display)

    def test_settings_export_has_no_secrets(self):
        config.save_mtp_settings(8099, "user", "secret")
        payload = self.window._export_settings_payload()
        encoded = json.dumps(payload)
        self.assertNotIn("secret", encoded)
        self.assertNotIn("password_hash", encoded)

    def _settings_pages(self):
        stack = self.window.settings_view_stack
        pages = stack.get_pages()
        return [pages.get_item(index) for index in range(pages.get_n_items())]

    def test_settings_search_iterates_stack_pages_and_shows_no_match(self):
        self.assertEqual(self.window.settings_no_match_label.get_label(), "No settings match")
        self.assertFalse(self.window.settings_no_match_label.get_visible())
        extra = Gtk.Label(label="Unique zebra configuration text")
        self.window._add_settings_subtab(
            self.window.settings_view_stack, extra, "extra-zebra", "Zebra Test Page"
        )
        self.assertIn("extra-zebra", [page.get_name() for page in self._settings_pages()])

        self.window.settings_search.set_text("zebra")
        self.window._filter_settings()
        visible = [page.get_name() for page in self._settings_pages() if page.get_visible()]
        self.assertEqual(visible, ["extra-zebra"])
        self.assertFalse(self.window.settings_no_match_label.get_visible())

        self.window.settings_search.set_text("no-such-setting-zzz")
        self.window._filter_settings()
        self.assertTrue(all(not page.get_visible() for page in self._settings_pages()))
        self.assertTrue(self.window.settings_no_match_label.get_visible())

        self.window.settings_search.set_text("")
        self.window._filter_settings()
        self.assertFalse(self.window.settings_no_match_label.get_visible())
        self.assertTrue(all(page.get_visible() for page in self._settings_pages()))

    def test_settings_rebuild_cleans_old_css_provider_without_deprecations(self):
        old_provider = self.window._settings_sidebar_css_provider
        old_display = self.window._settings_sidebar_css_display
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with (
                mock.patch.object(
                    Gtk.StyleContext,
                    "remove_provider_for_display",
                    wraps=Gtk.StyleContext.remove_provider_for_display,
                ) as remove,
                mock.patch.object(self.window.stack, "add_titled_with_icon"),
            ):
                self.window._build_settings_page()
            self.window._filter_settings()
        remove.assert_any_call(old_display, old_provider)
        self.assertIsNot(self.window._settings_sidebar_css_provider, old_provider)
        deprecations = [
            f"{warning.category.__name__}: {warning.message}"
            for warning in caught
            if issubclass(warning.category, DeprecationWarning)
        ]
        self.assertEqual(deprecations, [])


if __name__ == "__main__":
    unittest.main()
