"""AppImage + orphan labeling for purge grouped review.

- AppImage kind=package -> [AppImage] + header "AppImage", NOT "System Package"/[package]
- orphan kind=package -> [orphan] + header "Orphan" extra labeling
"""

from __future__ import annotations

import sys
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
    from package_purger.gui import PackagePurgerWindow, PurgeGroup, LeftoverRowItem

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
class LabelTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_appimage_not_system_package(self):
        it = self.window._purge_package_item(
            "Foo",
            {("package", "Foo"): True},
            {},
            {"Foo": {"found": [], "dependencies": [], "size": "", "system_crucial": False, "package_type": "appimage"}},
        )
        self.assertEqual(it.kind, "package")
        self.assertEqual(it.package_type, "appimage")
        self.assertEqual(it.label, "[AppImage] Foo")  # not "System Package" / [package]
        g = PurgeGroup(package="Foo", package_item=it)
        header = self.window._purge_group_header(g)
        self.assertIn("AppImage", header)
        self.assertNotIn("System Package", header)

    def test_appimage_via_scan(self):
        with (
            mock.patch("package_purger.gui.pacman.is_installed", return_value=False),
            mock.patch.object(self.window, "_flatpak_installed", return_value=False),
            mock.patch("package_purger.gui.appimage.find_appimages", return_value=[Path("/x/Foo.AppImage")]),
            mock.patch("package_purger.gui.appimage.is_appimage_file", return_value=True),
            mock.patch("package_purger.gui.appimage.find_candidates", return_value=[]),
            mock.patch("package_purger.gui.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.gui.pacman.orphaned_by_removing", return_value=[]),
            mock.patch("package_purger.gui.pacman.other_owner", return_value=None),
            mock.patch("package_purger.gui.pacman.package_info", return_value={}),
            mock.patch("package_purger.gui.GLib.idle_add", lambda *a, **k: None),
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
        ):
            captured = {}

            def _capture(*a):
                captured["a"] = a
                return None

            with mock.patch("package_purger.gui.GLib.idle_add", _capture):
                self.window._start_purge_scan(["Foo"])
                launch.call_args[0][0]()
            provenance = captured["a"][-1]
            self.assertEqual(provenance["packages"]["Foo"]["package_type"], "appimage")

    def test_orphan_extra_labeling(self):
        it = self.window._purge_package_item(
            "bar",
            {("package", "bar"): True},
            {("package", "bar"): type("P", (), {"package_type": "orphan", "size": "", "system_crucial": False})()},
            {},
        )
        self.assertEqual(it.kind, "package")
        self.assertEqual(it.package_type, "orphan")
        self.assertEqual(it.label, "[orphan] bar")
        g = PurgeGroup(package="bar", package_item=it)
        header = self.window._purge_group_header(g)
        self.assertIn("Orphan", header)  # orphan extra labeling

    def test_on_leftovers_add_selected_orphan(self):
        with (
            mock.patch.object(self.window, "_auto_scan_purge"),
            mock.patch.object(self.window, "_append"),
            mock.patch.object(self.window, "_toast"),
            mock.patch.object(self.window, "_leftovers_update_select_button"),
            mock.patch.object(self.window, "_update_empty_state"),
            mock.patch.object(self.window, "_purge_update_select_button"),
        ):
            self.window.leftovers_store.remove_all()
            leftover = LeftoverRowItem()
            leftover.kind = "orphan"
            leftover.path = "orphanpkg"
            leftover.selected = True
            self.window.leftovers_store.append(leftover)
            self.window._on_leftovers_add_selected()
        self.window.purge_store.get_n_items()
        pr = self.window.purge_store.get_item(0)
        self.assertEqual(pr.kind, "package")
        self.assertEqual(pr.package_type, "orphan")
        self.assertEqual(pr.label, "[orphan] orphanpkg")


if __name__ == "__main__":
    unittest.main()
