"""Tests for config.gui_settings defaults, merge, clamping, unknown keys, reset."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from package_purger import config


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-settings-")
        self.old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")

    def tearDown(self):
        self.tmp.cleanup()
        if self.old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self.old

    def test_defaults_merge_when_no_config(self):
        s = config.gui_settings()
        for key, default in config.DEFAULT_GUI_SETTINGS.items():
            self.assertEqual(s[key], default, key)

    def test_unknown_keys_kept(self):
        p = config.config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"gui": {"unknown_key": "x", "theme_mode": "dark"}}))
        s = config.gui_settings()
        self.assertEqual(s["unknown_key"], "x")
        self.assertEqual(s["theme_mode"], "dark")

    def test_clamping_ranges(self):
        p = config.config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "gui": {
                        "window_width": 1,
                        "window_height": 99999,
                        "max_results": 5,
                        "max_depth": 999,
                        "journal_retention": 1,
                    }
                }
            )
        )
        s = config.gui_settings()
        self.assertEqual(s["window_width"], 640)
        self.assertEqual(s["window_height"], 4096)
        self.assertEqual(s["max_results"], 20)
        self.assertEqual(s["max_depth"], 10)
        self.assertEqual(s["journal_retention"], 50)

    def test_invalid_enum_falls_back(self):
        p = config.config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"gui": {"theme_mode": "rainbow", "snapshot_failure_policy": "x"}}))
        s = config.gui_settings()
        self.assertEqual(s["theme_mode"], "auto")
        self.assertEqual(s["snapshot_failure_policy"], "abort")

    def test_bool_clamping(self):
        p = config.config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"gui": {"trash_mode": "nope", "remember_window": 0}}))
        s = config.gui_settings()
        self.assertIsInstance(s["trash_mode"], bool)
        self.assertIsInstance(s["remember_window"], bool)

    def test_save_merges_and_writes(self):
        out = config.save_gui_settings({"theme_mode": "dark", "max_results": 50})
        self.assertEqual(out["theme_mode"], "dark")
        self.assertEqual(out["max_results"], 50)
        # persisted
        s = config.gui_settings()
        self.assertEqual(s["theme_mode"], "dark")
        self.assertEqual(s["max_results"], 50)
        # file mode 0600
        mode = config.config_path().stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_reset_to_defaults(self):
        config.save_gui_settings({"theme_mode": "dark"})
        config.save_gui_settings(dict(config.DEFAULT_GUI_SETTINGS))
        s = config.gui_settings()
        self.assertEqual(s["theme_mode"], "auto")

    def test_snapshot_failure_policy_default(self):
        self.assertEqual(config.gui_settings()["snapshot_failure_policy"], "abort")
        self.assertEqual(config.gui_settings()["journal_retention"], 200)


if __name__ == "__main__":
    unittest.main()
