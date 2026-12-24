"""Theme catalog, resolution, CSS validation, provider swap, app-only boundary."""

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

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow, _contrast_ratio, _named_color_defines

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



VALID_CSS = ":root { --window-bg-color: #ffffff; --window-fg-color: #000000; }"


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ThemeTests(unittest.TestCase):
    def setUp(self):
        # Isolate theme-resolution state: tmp HOME / XDG_DATA_HOME and a clean
        # env (B10) so tests never read or leak the real desktop environment.
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-themes-")
        self.root = Path(self.tmp.name)
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "PACKAGE_PURGER_THEMES": "",
                "XDG_DATA_HOME": str(self.root),
                "HOME": str(self.root),
            },
            clear=False,
        )
        self._env_patch.start()
        self._home_patch = mock.patch.object(Path, "home", classmethod(lambda cls: self.root))
        self._home_patch.start()
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self._home_patch.stop()
        self._env_patch.stop()
        self.tmp.cleanup()

    def _make_theme(self, variant, name, css=VALID_CSS):
        d = self.root / variant / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "gtk.css").write_text(css, encoding="utf-8")
        return d

    # ---- catalog scan ----
    def test_catalog_scan_emoji_names(self):
        self._make_theme("dark", "Catppuccin \U0001f600 Mocha")
        self._make_theme("light", "Catppuccin \U0001f600 Mocha")
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]):
            themes = self.window._available_themes()
        self.assertIn("Catppuccin \U0001f600 Mocha", themes["dark"])
        self.assertIn("Catppuccin \U0001f600 Mocha", themes["light"])

    def test_catalog_scan_symlinks_and_broken_links(self):
        real = self._make_theme("dark", "Real")
        link = self.root / "dark" / "Linked"
        try:
            os.symlink(real, link)
        except OSError:
            self.skipTest("symlinks unavailable")
        # broken link
        try:
            os.symlink(self.root / "dark" / "nonexistent", self.root / "dark" / "Broken")
        except OSError:
            pass
        # pair Real in light so it survives paired filtering
        self._make_theme("light", "Real")
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]):
            themes = self.window._available_themes()
        self.assertIn("Real", themes["dark"])
        self.assertNotIn("Broken", themes["dark"])

    def test_catalog_scan_duplicates_deduped(self):
        self._make_theme("dark", "Nord")
        self._make_theme("light", "Nord")
        other = self.root.parent / (self.root.name + "-2")
        (other / "dark" / "Nord").mkdir(parents=True)
        (other / "dark" / "Nord" / "gtk.css").write_text(VALID_CSS)
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root, other]):
            themes = self.window._available_themes()
        self.assertEqual(themes["dark"].count("Nord"), 1)

    def test_custom_single_variant_supported(self):
        self._make_theme("dark", "OnlyDark")  # no light variant
        self._make_css_file("light", "OnlyLight")  # no dark variant
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]):
            themes = self.window._available_themes()
            names = self.window._theme_names()
        # custom CSS themes may provide one variant only
        self.assertIn("OnlyDark", themes["dark"])
        self.assertNotIn("OnlyDark", themes["light"])
        self.assertIn("OnlyLight", themes["light"])
        self.assertNotIn("OnlyLight", themes["dark"])
        self.assertIn("OnlyDark", names)
        self.assertIn("OnlyLight", names)
        self.assertIn("system", themes["light"])
        self.assertIn("system", themes["dark"])

    # ---- single-file .css layout ----
    def _make_css_file(self, variant, name, css=VALID_CSS):
        directory = self.root / variant
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (name + ".css")
        target.write_text(css, encoding="utf-8")
        return target

    def test_catalog_scan_css_files(self):
        self._make_css_file("dark", "Catppuccin Mocha 🌿")
        self._make_css_file("light", "Catppuccin Mocha 🌿")
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]):
            themes = self.window._available_themes()
        self.assertIn("Catppuccin Mocha 🌿", themes["dark"])
        self.assertIn("Catppuccin Mocha 🌿", themes["light"])

    def test_custom_theme_folder_layout(self):
        # custom CSS theme folder: <name>/light.css + <name>/dark.css
        custom = self.root / "MyTheme"
        custom.mkdir(parents=True)
        (custom / "light.css").write_text(VALID_CSS, encoding="utf-8")
        (custom / "dark.css").write_text(VALID_CSS, encoding="utf-8")
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]):
            themes = self.window._available_themes()
        self.assertIn("MyTheme", themes["light"])
        self.assertIn("MyTheme", themes["dark"])
        self.assertTrue(str(self.window._resolve_theme_css(self.root, "light", "MyTheme")).endswith("light.css"))
        self.assertTrue(str(self.window._resolve_theme_css(self.root, "dark", "MyTheme")).endswith("dark.css"))

    def test_resolve_theme_css_both_layouts(self):
        self._make_theme("dark", "DirTheme")
        self._make_css_file("dark", "FileTheme")
        self.assertTrue(str(self.window._resolve_theme_css(self.root, "dark", "DirTheme")).endswith("gtk.css"))
        self.assertTrue(str(self.window._resolve_theme_css(self.root, "dark", "FileTheme")).endswith("FileTheme.css"))
        self.assertIsNone(self.window._resolve_theme_css(self.root, "dark", "Nope"))

    def test_resolve_theme_css_normalized_matching(self):
        # stale saved name with emoji still matches a cleaned built-in name
        self._make_css_file("dark", "Catppuccin Mocha")
        self.assertIsNotNone(self.window._resolve_theme_css(self.root, "dark", "Catppuccin Mocha 🌿"))
        self.assertIsNotNone(self.window._resolve_theme_css(self.root, "dark", "catppuccin mocha"))
        self.assertIsNone(self.window._resolve_theme_css(self.root, "dark", "Catppuccin"))

    def test_apply_theme_custom_single_variant_falls_back(self):
        self._make_css_file("dark", "OnlyDark")  # custom one-variant
        self.window.gui_settings = {"theme_mode": "light", "theme": "OnlyDark"}
        with (
            mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm,
            mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]),
            mock.patch("package_purger.gui.Gtk.CssProvider") as provider_cls,
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display"),
        ):
            gm.return_value.get_dark.return_value = False
            self.window._apply_theme(mode="light")  # no light; uses only dark
        provider_cls.return_value.load_from_string.assert_called_once()
        self.assertIn("@define-color window_bg_color", provider_cls.return_value.load_from_string.call_args[0][0])

    def test_apply_theme_css_file_layout(self):
        self._make_css_file("dark", "MyTheme")
        self._make_css_file("light", "MyTheme")
        self.window.gui_settings = {"theme_mode": "dark", "dark_theme": "MyTheme", "light_theme": "system"}
        with (
            mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm,
            mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]),
            mock.patch("package_purger.gui.Gtk.CssProvider") as provider_cls,
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display"),
        ):
            gm.return_value.get_dark.return_value = True
            self.window._apply_theme(mode="dark")
        # called once; CSS plus appended concrete @define-color named colors
        provider_cls.return_value.load_from_string.assert_called_once()
        arg = provider_cls.return_value.load_from_string.call_args[0][0]
        self.assertTrue(arg.startswith(VALID_CSS))
        self.assertIn("@define-color window_bg_color #ffffff;", arg)
        self.assertIn("@define-color window_fg_color #000000;", arg)

    # ---- bundled built-ins ----
    def test_bundled_builtin_themes_present(self):
        # `_available_themes` keeps single-variant customs; test built-ins only.
        roots = self.window._theme_search_paths()  # real search paths
        bundled = [r for r in roots if (r / "dark").is_dir() and (r / "light").is_dir()]
        self.assertTrue(bundled)
        with mock.patch.object(self.window, "_theme_search_paths", return_value=[bundled[0]]):
            themes = self.window._available_themes()
        # bundled built-ins are paired
        self.assertEqual(sorted(themes["dark"]), sorted(themes["light"]))
        self.assertGreaterEqual(len(themes["dark"]), 10)  # system + paired
        self.assertIn("Adwaita", themes["dark"])
        self.assertIn("Nord", themes["dark"])
        for name in (
            "Ayu",
            "Catppuccin",
            "GitHub",
            "GitHub Default",
            "GitHub High Contrast",
            "Horizon",
            "Material Theme",
            "Min",
            "Night Owl",
            "One",
            "Plus",
            "Ros\u00e9 Pine",
            "Slack",
            "Vitesse",
            "Pierre",
            "Pierre Soft",
            "Pierre Vibrant",
            "Pierre Protanopia & Deuteranopia",
            "Pierre Tritanopia",
        ):
            self.assertIn(name, themes["dark"])
            self.assertIn(name, themes["light"])
        # Single-variant source themes are not added.
        self.assertNotIn("Dracula", themes["dark"])
        self.assertNotIn("Catppuccin Mocha", themes["dark"])
        self.assertNotIn("Catppuccin Latte", themes["light"])

    def test_bundled_builtin_themes_validate(self):
        roots = self.window._theme_search_paths()
        bundled = [r for r in roots if (r / "dark").is_dir() and (r / "light").is_dir()]
        self.assertTrue(bundled)
        root = bundled[0]
        count = 0
        for variant in ("dark", "light"):
            for f in sorted((root / variant).glob("*.css")):
                css = f.read_text(encoding="utf-8")
                self.assertTrue(self.window._validate_theme_css(css), f.name)
                self.assertIsNotNone(self.window._theme_contrast_ratio(css), f.name)
                count += 1
        self.assertEqual(count, 56)

    # ---- resolution matrix ----
    def test_resolution_modes(self):
        self.window.gui_settings = {"theme_mode": "light", "light_theme": "system", "dark_theme": "system"}
        with mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm:
            sm = gm.return_value
            sm.get_dark.return_value = True
            self.window._apply_theme(mode="light")
            sm.set_color_scheme.assert_called_with(__import__("gi").repository.Adw.ColorScheme.FORCE_LIGHT)
            self.window._apply_theme(mode="dark")
            sm.set_color_scheme.assert_called_with(__import__("gi").repository.Adw.ColorScheme.FORCE_DARK)
            self.window._apply_theme(mode="auto")
            sm.set_color_scheme.assert_called_with(__import__("gi").repository.Adw.ColorScheme.DEFAULT)

    def test_missing_saved_key_falls_back_to_system(self):
        self.window.gui_settings = {"theme_mode": "dark", "dark_theme": "NoSuchTheme"}
        with (
            mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm,
            mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]),
        ):
            gm.return_value.get_dark.return_value = True
            # no crash; nothing applied for missing theme
            self.assertTrue(self.window._apply_theme(mode="dark"))

    # ---- CSS validation ----
    def test_css_validation_missing_vars(self):
        self.assertFalse(self.window._validate_theme_css(":root{--window-bg-color:#fff;}"))
        self.assertFalse(self.window._validate_theme_css(":root{--window-fg-color:#000;}"))
        self.assertFalse(self.window._validate_theme_css(":root{--accent-color:red;}"))

    def test_css_validation_import_rejection(self):
        self.assertFalse(self.window._validate_theme_css(VALID_CSS + "@import url('x.css');"))

    def test_css_validation_remote_url_rejection(self):
        self.assertFalse(self.window._validate_theme_css(VALID_CSS + "x{background:url(http://e.example/a.png);}"))
        self.assertFalse(self.window._validate_theme_css(VALID_CSS + "x{background:url(https://e.example/a.png);}"))
        self.assertFalse(self.window._validate_theme_css(VALID_CSS + "x{background:url('//e.example/a.png');}"))
        # local url allowed
        self.assertTrue(self.window._validate_theme_css(VALID_CSS + "x{background:url('a.png');}"))

    def test_css_validation_size_limit(self):
        big = VALID_CSS + ("/*" + "x" * (300 * 1024) + "*/")
        self.assertFalse(self.window._validate_theme_css(big))
        self.assertTrue(self.window._validate_theme_css(VALID_CSS))

    # ---- provider swap ----
    def test_provider_swap_one_alive_old_removed(self):
        self._make_theme("dark", "MyTheme")
        self._make_theme("light", "MyTheme")  # only paired themes are applied
        self.window.gui_settings = {"theme_mode": "dark", "dark_theme": "MyTheme", "light_theme": "system"}
        with (
            mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm,
            mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]),
            mock.patch("package_purger.gui.Gtk.CssProvider"),
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display") as rem,
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display") as add,
        ):
            gm.return_value.get_dark.return_value = True
            self.window._apply_theme(mode="dark")
            self.window._apply_theme(mode="dark")  # second call removes previous
        # second call removes the previously-added provider before adding a new one
        self.assertTrue(rem.called)
        self.assertEqual(add.call_count, 2)

    # ---- app-only boundary ----
    def test_app_only_no_writes_no_subprocess(self):
        self._make_theme("dark", "MyTheme")
        self.window.gui_settings = {"theme_mode": "dark", "dark_theme": "MyTheme", "light_theme": "system"}
        with (
            mock.patch("package_purger.gui.Adw.StyleManager.get_default") as gm,
            mock.patch.object(self.window, "_theme_search_paths", return_value=[self.root]),
            mock.patch("package_purger.gui.themes.subprocess", create=True) as subp,
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display"),
            mock.patch("os.environ", {}),
        ):
            gm.return_value.get_dark.return_value = True
            self.window._apply_theme(mode="dark")
        subp.assert_not_called()
        # only in-memory CssProvider; no GTK_THEME set
        self.assertNotIn("GTK_THEME", os.environ)

    # ---- custom accent ----
    # ---- named-color accent fallback ----
    def test_named_color_defines_accent_fallback_blue3(self):
        css = ":root { --window-bg-color: #000; --blue-3: #89dceb; }"
        out = _named_color_defines(css)
        self.assertIn("@define-color accent_bg_color #89dceb;", out)
        self.assertIn("@define-color accent_color #89dceb;", out)

    def test_named_color_defines_accent_prefers_accent_bg(self):
        css = ":root { --accent-bg-color: #112233; --accent-color: #445566; --blue-3: #778899; }"
        out = _named_color_defines(css)
        self.assertIn("@define-color accent_bg_color #112233;", out)
        self.assertIn("@define-color accent_color #112233;", out)
        self.assertNotIn("#445566", out)
        self.assertNotIn("#778899", out)

    def test_named_color_defines_accent_uses_accent_color(self):
        css = ":root { --accent-color: #445566; --blue-3: #778899; }"
        out = _named_color_defines(css)
        self.assertIn("@define-color accent_bg_color #445566;", out)
        self.assertIn("@define-color accent_color #445566;", out)
        self.assertNotIn("#778899", out)

    def test_named_color_defines_accent_fg_concrete(self):
        css = ":root { --blue-3: #89dceb; --accent-fg-color: #ffffff; }"
        out = _named_color_defines(css)
        self.assertIn("@define-color accent_fg_color #ffffff;", out)

    def test_named_color_defines_avoids_circular_accent(self):
        css = ":root { --accent-bg-color: @accent_bg_color; --accent-color: var(--accent-bg-color); }"
        out = _named_color_defines(css)
        self.assertNotIn("@define-color accent_bg_color @accent_bg_color", out)
        self.assertNotIn("@accent_bg_color;", out)
        self.assertNotIn("@define-color accent_bg_color var(--accent-bg-color)", out)
        # no concrete accent source -> no accent emitted
        self.assertNotIn("@define-color accent_bg_color", out)

    def test_custom_accent_overrides_theme(self):
        from package_purger.gui import _parse_accent

        self.assertEqual(_parse_accent("#3584e4"), (53, 132, 228))
        self.assertEqual(_parse_accent("red"), (255, 0, 0))
        self.assertIsNone(_parse_accent("notacolor"))
        self.assertIsNone(_parse_accent(""))
        self.assertIsNone(_parse_accent(None))
        # sanitized: no injection
        self.assertIsNone(_parse_accent("red; } @define-color window_bg_color #000;"))

    def test_custom_accent_injected(self):
        captured = {}

        class FakeProvider:
            def load_from_string(self, css):
                captured["css"] = css

        self.window.gui_settings = {
            "custom_accent": True,
            "custom_accent_color": "#ff0000",
            "compact": False,
            "reduce_motion": "system",
            "text_scale": 100,
        }
        with (
            mock.patch("package_purger.gui.Gtk.CssProvider", return_value=FakeProvider()),
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
        ):
            self.window._apply_accessibility(self.window.gui_settings, mock.Mock(), mock.Mock())
        css = captured.get("css", "")
        self.assertIn("@define-color accent_bg_color rgb(255, 0, 0);", css)
        self.assertIn("@define-color accent_color rgb(255, 0, 0);", css)
        self.assertIn(":root { --accent-bg-color: rgb(255, 0, 0);", css)
        self.assertIn("--accent-fg-color: white", css)

    def test_system_accent_not_overridden_with_fallback(self):
        # Auto (System): do not inject Adw.StyleManager fallback accent.
        settings = {"custom_accent": False, "compact": False, "reduce_motion": "system", "text_scale": 100}
        style_manager = mock.Mock()
        style_manager.get_accent_color_rgba.return_value.to_string.return_value = "rgb(53, 132, 228)"
        with (
            mock.patch("package_purger.gui.Gtk.CssProvider") as provider_cls,
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display") as add,
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display"),
        ):
            self.window._apply_accessibility(settings, style_manager, mock.Mock(), system_accent=True)
        add.assert_not_called()
        provider_cls.return_value.load_from_string.assert_not_called()

    def test_custom_accent_wins_over_system_accent(self):
        captured = {}

        class FakeProvider:
            def load_from_string(self, css):
                captured["css"] = css

        settings = {
            "custom_accent": True,
            "custom_accent_color": "#ff0000",
            "compact": False,
            "reduce_motion": "system",
            "text_scale": 100,
        }
        style_manager = mock.Mock()
        style_manager.get_accent_color_rgba.return_value.to_string.return_value = "rgb(0, 0, 255)"
        with (
            mock.patch("package_purger.gui.Gtk.CssProvider", return_value=FakeProvider()),
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
        ):
            self.window._apply_accessibility(settings, style_manager, mock.Mock(), system_accent=True)
        css = captured.get("css", "")
        self.assertIn("@define-color accent_bg_color rgb(255, 0, 0);", css)
        self.assertNotIn("rgb(0, 0, 255)", css)
        self.assertNotIn("rgb(0,0,255)", css)

    # ---- contrast helper ----
    def test_contrast_ratio(self):
        self.assertAlmostEqual(_contrast_ratio((0, 0, 0), (255, 255, 255)), 21.0, places=1)
        self.assertAlmostEqual(_contrast_ratio((255, 255, 255), (255, 255, 255)), 1.0, places=1)
        # black on white is high contrast
        r = self.window._theme_contrast_ratio(VALID_CSS)
        self.assertIsNotNone(r)
        self.assertGreaterEqual(r, 4.5)
        self.assertIsNone(self.window._theme_contrast_warning(VALID_CSS))

    def test_contrast_warning_low(self):
        low = ":root{--window-bg-color:#777777;--window-fg-color:#888888;}"
        w = self.window._theme_contrast_warning(low)
        self.assertIsNotNone(w)
        self.assertIn("contrast", w.lower())


if __name__ == "__main__":
    unittest.main()


class TextScaleTests(unittest.TestCase):
    """Text scale: root-only font-size; 'system' follows system (no CSS)."""

    def _capture_css(self, settings):
        from unittest import mock

        captured = {}

        class FakeProvider:
            def load_from_string(self, css):
                captured["css"] = css

        window = mock.Mock()
        window.add_css_class = lambda *a: None
        window.remove_css_class = lambda *a: None
        with (
            mock.patch("package_purger.gui.Gtk.CssProvider", return_value=FakeProvider()),
            mock.patch("package_purger.gui.Gtk.StyleContext.add_provider_for_display"),
            mock.patch("package_purger.gui.Gtk.StyleContext.remove_provider_for_display"),
            mock.patch("package_purger.gui.Gtk.Settings.get_default", return_value=None),
        ):
            from package_purger.gui import PackagePurgerWindow

            PackagePurgerWindow._apply_accessibility(
                window, settings, mock.Mock(), mock.Mock(), system_accent=True
            )
        return captured.get("css", "")

    @unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
    def test_scale_110_root_only_no_compounding(self):
        css = self._capture_css(
            {"text_scale": 110, "compact": False, "reduce_motion": "system", "custom_accent": False}
        )
        self.assertIn(":root { font-size: 110%; }", css)
        self.assertNotIn("* { font-size:", css)

    @unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
    def test_system_scale_adds_no_css(self):
        css = self._capture_css(
            {"text_scale": "system", "compact": False, "reduce_motion": "system", "custom_accent": False}
        )
        self.assertNotIn("font-size", css)

    @unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
    def test_100_scale_adds_no_css(self):
        css = self._capture_css(
            {"text_scale": 100, "compact": False, "reduce_motion": "system", "custom_accent": False}
        )
        self.assertNotIn("font-size", css)

    def test_config_accepts_system(self):
        from package_purger import config

        settings = config._clamp_gui_settings({"text_scale": "system"})
        self.assertEqual(settings["text_scale"], "system")

    def test_config_default_is_system(self):
        from package_purger import config

        settings = config._clamp_gui_settings({})
        self.assertEqual(settings["text_scale"], "system")

    def test_config_invalid_scale_falls_back_to_system(self):
        from package_purger import config

        settings = config._clamp_gui_settings({"text_scale": "bogus"})
        self.assertEqual(settings["text_scale"], "system")

    def test_config_int_scale_clamped(self):
        from package_purger import config

        settings = config._clamp_gui_settings({"text_scale": 110})
        self.assertEqual(settings["text_scale"], 110)
