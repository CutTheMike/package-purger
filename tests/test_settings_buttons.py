"""WS-2 Settings option-row button redesign regression tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gtk
    from package_purger.gui import COMPACT_ACTION_CSS, PackagePurgerWindow, settings_action_button
    from package_purger.gui.tabs import settings as settings_tab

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


def _is_internal_control(widget):
    if type(widget).__name__ == "AdwGizmo":
        return True
    if (
        isinstance(widget, Gtk.Button)
        and widget.has_css_class("suggested-action")
        and widget.has_css_class("circular")
    ):
        return True
    spin_row = getattr(Adw, "SpinRow", None)
    if spin_row is not None and isinstance(widget, spin_row):
        return True
    color_button = getattr(Gtk, "ColorDialogButton", None)
    return color_button is not None and isinstance(widget, color_button)


def _walk(widget):
    yield widget
    if _is_internal_control(widget):
        return
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    while child is not None:
        yield from _walk(child)
        child = child.get_next_sibling()


def _settings_pages(window):
    stack = window.settings_view_stack
    model = stack.get_pages()
    pages = []
    for index in range(model.get_n_items()):
        name = model.get_item(index).get_name()
        child = stack.get_child_by_name(name)
        if child is not None:
            pages.append(child)
    return pages


def _row_titles(window):
    titles = []
    for page in _settings_pages(window):
        for widget in _walk(page):
            title = getattr(widget, "get_title", None)
            if callable(title):
                value = title()
                if value:
                    titles.append(value)
    return titles


def _find_row(window, title):
    for page in _settings_pages(window):
        for widget in _walk(page):
            if isinstance(widget, Adw.ActionRow):
                getter = getattr(widget, "get_title", None)
                if callable(getter) and getter() == title:
                    return widget
    return None


def _buttons_in(widget):
    return [
        item
        for item in _walk(widget)
        if isinstance(item, Gtk.Button) and not _is_internal_control(item)
    ]


def _action_row_buttons(window):
    buttons = []
    for page in _settings_pages(window):
        for widget in _walk(page):
            if isinstance(widget, (Adw.ActionRow, Adw.EntryRow)):
                buttons.extend(_buttons_in(widget))
    return buttons


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class SettingsButtonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-settings-buttons-")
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

    def test_compact_action_css_constant_and_provider(self):
        self.assertIn(".compact-action", COMPACT_ACTION_CSS)
        self.assertIn("min-height: 28px", COMPACT_ACTION_CSS)
        self.assertIn("padding: 2px 10px", COMPACT_ACTION_CSS)
        self.assertIn("font-size: 0.9em", COMPACT_ACTION_CSS)
        self.assertIsNotNone(getattr(self.window, "_compact_action_css_provider", None))

    def test_helper_builds_compact_text_button(self):
        clicked = []
        button = settings_action_button("Open", lambda _b: clicked.append(True))
        self.assertEqual(button.get_label(), "Open")
        self.assertTrue(button.has_css_class("compact-action"))
        self.assertFalse(button.has_css_class("destructive-action"))
        self.assertEqual(button.get_valign(), Gtk.Align.CENTER)
        button.emit("clicked")
        self.assertEqual(clicked, [True])

        destructive = settings_action_button("Clear…", None, destructive=True, tooltip="Confirm required")
        self.assertTrue(destructive.has_css_class("compact-action"))
        self.assertTrue(destructive.has_css_class("destructive-action"))
        self.assertEqual(destructive.get_tooltip_text(), "Confirm required")

    def test_every_option_row_action_button_is_compact(self):
        buttons = _action_row_buttons(self.window)
        self.assertTrue(buttons)
        for button in buttons:
            self.assertTrue(button.has_css_class("compact-action"), button.get_label() or button.get_tooltip_text())

    def test_no_reset_group_rows_or_helpers(self):
        self.assertNotIn("Reset group", _row_titles(self.window))
        self.assertFalse(hasattr(settings_tab, "_add_settings_group_reset"))
        self.assertFalse(hasattr(settings_tab, "_reset_settings_group"))
        self.assertFalse(hasattr(self.window, "_add_settings_group_reset"))
        self.assertFalse(hasattr(self.window, "_reset_settings_group"))

    def test_global_reset_all_settings_kept_in_diagnostics(self):
        row = _find_row(self.window, "Reset all settings")
        self.assertIsNotNone(row)
        buttons = _buttons_in(row)
        self.assertEqual(len(buttons), 1)
        button = buttons[0]
        self.assertEqual(button.get_label(), "Reset…")
        self.assertTrue(button.has_css_class("compact-action"))
        self.assertTrue(button.has_css_class("destructive-action"))

    def test_option_row_labels_preserved(self):
        labels = {button.get_label() for button in _action_row_buttons(self.window) if button.get_label()}
        for expected in (
            "Open",
            "Copy",
            "Reset…",
            "Clear…",
            "Export",
            "Import",
            "Open folder",
            "Copy path",
            "Create",
            "Add",
            "Copy curl example",
            "Open LICENSE",
            "Uninstall…",
        ):
            self.assertIn(expected, labels)

    def test_config_path_buttons_share_one_compact_row(self):
        row = _find_row(self.window, "Config path")
        self.assertIsNotNone(row)
        buttons = _buttons_in(row)
        self.assertEqual({button.get_label() for button in buttons}, {"Open folder", "Copy path"})
        self.assertEqual(len(buttons), 2)
        for button in buttons:
            self.assertTrue(button.has_css_class("compact-action"))
        self.assertIs(buttons[0].get_parent(), buttons[1].get_parent())
        parent = buttons[0].get_parent()
        self.assertIsInstance(parent, Gtk.Box)
        self.assertEqual(parent.get_orientation(), Gtk.Orientation.HORIZONTAL)

    def test_destructive_buttons_keep_confirmation(self):
        clear_row = _find_row(self.window, "Clear journal")
        self.assertIsNotNone(clear_row)
        clear_button = _buttons_in(clear_row)[0]
        self.assertTrue(clear_button.has_css_class("compact-action"))
        self.assertTrue(clear_button.has_css_class("destructive-action"))
        with mock.patch.object(self.window, "_confirm") as confirm:
            clear_button.emit("clicked")
        confirm.assert_called_once()

        reset_button = self.window.settings_reset_button
        with mock.patch.object(self.window, "_confirm") as confirm, mock.patch.object(
            self.window, "_reset_settings"
        ) as reset:
            reset_button.emit("clicked")
            confirm.assert_called_once()
            reset.assert_not_called()
            callback = confirm.call_args.args[1]
            callback(True)
            reset.assert_called_once()

    def test_every_button_has_label_or_tooltip(self):
        for page in _settings_pages(self.window):
            for widget in _walk(page):
                if not isinstance(widget, Gtk.Button):
                    continue
                name = widget.get_label() or widget.get_tooltip_text()
                self.assertTrue(name, "button without label or tooltip")


if __name__ == "__main__":
    unittest.main()
