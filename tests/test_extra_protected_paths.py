"""User-added protected paths (Settings -> Safety -> Your protected paths)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config as app_config
from package_purger import paths


class TestExtraProtectedPaths(unittest.TestCase):
    def setUp(self):
        paths.set_extra_protected_paths([])

    def tearDown(self):
        paths.set_extra_protected_paths([])

    def test_added_path_is_protected_with_contents_and_ancestors(self):
        paths.set_extra_protected_paths(["/opt/keepme", "~/docs"])
        self.assertTrue(paths.is_protected(Path("/opt/keepme")))
        self.assertTrue(paths.is_protected(Path("/opt/keepme/nested/file")))
        self.assertTrue(paths.is_protected(Path("/opt")))  # ancestor
        home_docs = Path.home() / "docs"
        self.assertTrue(paths.is_protected(home_docs / "a.txt"))
        self.assertFalse(paths.is_protected(Path("/opt/other")))
        self.assertFalse(paths.is_protected(Path("/usr/lib/firefox")))

    def test_clearing_restores_defaults(self):
        paths.set_extra_protected_paths(["/usr/lib/firefox"])
        self.assertTrue(paths.is_protected(Path("/usr/lib/firefox")))
        paths.set_extra_protected_paths([])
        self.assertFalse(paths.is_protected(Path("/usr/lib/firefox")))

    def test_empty_and_invalid_entries_skipped(self):
        paths.set_extra_protected_paths(["", "   ", None, "/real/path"])
        self.assertEqual(paths.extra_protected_paths(), [Path("/real/path")])

    def test_config_default_and_clamp(self):
        self.assertEqual(app_config.DEFAULT_GUI_SETTINGS["extra_protected_paths"], [])
        merged = app_config._clamp_gui_settings(
            {
                "extra_protected_paths": ["/a", "/a", "  /b  ", "", 5, None],
            }
        )
        self.assertEqual(merged["extra_protected_paths"], ["/a", "/b", "5"])
        self.assertEqual(
            app_config._clamp_gui_settings({"extra_protected_paths": "nope"})["extra_protected_paths"], ["nope"]
        )
        self.assertEqual(app_config._clamp_gui_settings({"extra_protected_paths": 7})["extra_protected_paths"], [])

    def test_config_round_trip(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("XDG_CONFIG_HOME")
            os.environ["XDG_CONFIG_HOME"] = tmp
            app_config._config_cache = None
            try:
                saved = app_config.save_gui_settings({"extra_protected_paths": ["/x", "/y"]})
                self.assertEqual(saved["extra_protected_paths"], ["/x", "/y"])
                self.assertEqual(app_config.gui_settings().get("extra_protected_paths"), ["/x", "/y"])
            finally:
                if old is None:
                    os.environ.pop("XDG_CONFIG_HOME", None)
                else:
                    os.environ["XDG_CONFIG_HOME"] = old
                app_config._config_cache = None


if __name__ == "__main__":
    unittest.main()
