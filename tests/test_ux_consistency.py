"""UX consistency regressions: setting labels follow "Auto (System)" and sentence case."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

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
            "gi is importable but the GUI import failed; ignoring this would silently "
            "skip GUI tests (B9 strict mode) " + repr(_exc)
        ) from _exc


from package_purger import config


def _strings(row):
    model = row.get_model()
    return [model.get_string(i) for i in range(model.get_n_items())]


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class UxConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-ux-consistency-")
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

    def test_system_settings_use_auto_system_label(self):
        self.assertEqual(_strings(self.window.settings_mode_row)[0], "Auto (System)")
        self.assertEqual(_strings(self.window.settings_theme_row)[0], "Auto (System)")
        self.assertEqual(_strings(self.window.settings_motion_row)[0], "Auto (System)")
        self.assertEqual(_strings(self.window.settings_text_scale_row)[0], "Auto (System)")

    def test_combo_labels_are_capitalized(self):
        self.assertEqual(_strings(self.window.settings_motion_row), ["Auto (System)", "On", "Off"])
        self.assertEqual(_strings(self.window.settings_snapshot_policy_row), ["Abort", "Continue"])
        self.assertEqual(_strings(self.window.settings_overwrite_row), ["Ask", "Never", "Always"])
        self.assertEqual(_strings(self.window.settings_toast_duration_row), ["Short", "Long"])
        self.assertEqual(_strings(self.window.settings_log_level_row), ["Debug", "Info", "Warning", "Error"])

    def test_display_labels_persist_raw_values(self):
        self.window.settings_motion_row.set_selected(1)
        self.assertEqual(config.gui_settings()["reduce_motion"], "on")
        self.window.settings_motion_row.set_selected(0)
        self.assertEqual(config.gui_settings()["reduce_motion"], "system")

        self.window.settings_snapshot_policy_row.set_selected(1)
        self.assertEqual(config.gui_settings()["snapshot_failure_policy"], "continue")

        self.window.settings_overwrite_row.set_selected(1)
        self.assertEqual(config.gui_settings()["restore_overwrite"], "never")

        self.window.settings_toast_duration_row.set_selected(1)
        self.assertEqual(config.gui_settings()["toast_duration"], "long")

        self.window.settings_log_level_row.set_selected(2)
        self.assertEqual(config.gui_settings()["log_level"], "warning")

    def test_saved_values_restore_selected_labels(self):
        self.window._set_combo_row_string(self.window.settings_motion_row, "system")
        self.assertEqual(self.window.settings_motion_row.get_selected(), 0)
        self.window._set_combo_row_string(self.window.settings_motion_row, "off")
        self.assertEqual(self.window.settings_motion_row.get_selected(), 2)
        self.window._set_combo_row_string(self.window.settings_overwrite_row, "always")
        self.assertEqual(self.window.settings_overwrite_row.get_selected(), 2)
        self.window._set_combo_row_string(self.window.settings_log_level_row, "error")
        self.assertEqual(self.window.settings_log_level_row.get_selected(), 3)
        self.window._set_combo_row_string(self.window.settings_text_scale_row, "system")
        self.assertEqual(self.window.settings_text_scale_row.get_selected(), 0)

    def test_critical_packages_warning_shown_once(self):
        titles = []
        stack = self.window.settings_view_stack
        for name in ("behavior", "safety"):
            page = stack.get_child_by_name(name)
            titles.extend(self._row_titles(page))
        self.assertEqual(titles.count("Warn about critical packages"), 1)

    def _row_titles(self, widget):
        found = []
        title = getattr(widget, "get_title", None)
        if callable(title):
            value = title()
            if value:
                found.append(value)
        child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
        while child is not None:
            found.extend(self._row_titles(child))
            child = child.get_next_sibling()
        return found


if __name__ == "__main__":
    unittest.main()
