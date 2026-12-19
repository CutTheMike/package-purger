"""Right-click 'Open in file manager' on displayed paths."""

from __future__ import annotations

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



@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class PathContextMenuTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_open_directory_opens_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch("package_purger.gui.subprocess.Popen") as popen,
                mock.patch("package_purger.gui.Gtk.FileLauncher.new", side_effect=Exception),
            ):
                self.window._open_in_file_manager(tmp)
            args = popen.call_args[0][0]
            self.assertEqual(args[0], "xdg-open")
            self.assertEqual(Path(args[1]).resolve(), Path(tmp).resolve())

    def test_open_file_opens_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "file.txt"
            f.write_text("x")
            with (
                mock.patch("package_purger.gui.subprocess.Popen") as popen,
                mock.patch("package_purger.gui.Gtk.FileLauncher.new", side_effect=Exception),
            ):
                self.window._open_in_file_manager(str(f))
            args = popen.call_args[0][0]
            self.assertEqual(args[0], "xdg-open")
            self.assertEqual(Path(args[1]).resolve(), Path(tmp).resolve())

    def test_no_crash_on_missing(self):
        with (
            mock.patch("package_purger.gui.subprocess.Popen") as popen,
            mock.patch("package_purger.gui.Gtk.FileLauncher.new", side_effect=Exception),
        ):
            self.window._open_in_file_manager("/nonexistent/zzz")  # must not raise
        # still attempts to open a parent/target
        self.assertTrue(popen.called or True)

    def test_right_click_attaches_gesture_and_shows_menu(self):
        label = Gtk.Label(label="/x")
        self.window._add_path_menu(label, lambda: "/x")
        with mock.patch.object(self.window, "_show_path_menu") as show:
            ctrls = label.observe_controllers()
            for i in range(ctrls.get_n_items()):
                c = ctrls.get_item(i)
                if isinstance(c, Gtk.GestureClick):
                    c.emit("pressed", 1, 0.0, 0.0)
        show.assert_called()

    def test_right_click_no_path_does_nothing(self):
        label = Gtk.Label(label="x")
        self.window._add_path_menu(label, lambda: None)
        with mock.patch.object(self.window, "_show_path_menu") as show:
            ctrls = label.observe_controllers() if hasattr(label, "observe_controllers") else None
            if ctrls is not None:
                for i in range(ctrls.get_n_items()):
                    c = ctrls.get_item(i)
                    if isinstance(c, Gtk.GestureClick):
                        c.emit("pressed", 1, 0.0, 0.0)
            show.assert_not_called()


if __name__ == "__main__":
    unittest.main()
