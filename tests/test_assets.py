"""Bundled icon and logo asset checks."""

from __future__ import annotations

import struct
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ICONS = ROOT / "package_purger" / "data" / "icons" / "hicolor"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512, 1024)


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", data[16:24])


class IconAssetTests(unittest.TestCase):
    def test_png_sizes(self):
        for size in SIZES:
            path = ICONS / f"{size}x{size}" / "apps" / "package-purger.png"
            self.assertTrue(path.is_file(), path)
            self.assertEqual(png_size(path), (size, size))

    def test_scalable_icon(self):
        path = ICONS / "scalable" / "apps" / "package-purger.svg"
        root = ET.parse(path).getroot()
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")

    def test_sources(self):
        for name in ("package-purger-icon.svg", "package-purger-logo.svg", "com.packagepurger.Gui.desktop"):
            self.assertTrue((ROOT / "assets" / name).is_file(), name)

    def test_desktop_entry(self):
        text = (ROOT / "assets" / "com.packagepurger.Gui.desktop").read_text()
        self.assertIn("StartupWMClass=com.packagepurger.Gui", text)
        self.assertIn("Icon=com.packagepurger.Gui", text)

    def test_install_wm_class(self):
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk

            from package_purger.gui import install_wm_class
        except (Exception, SystemExit) as exc:
            self.skipTest(f"GTK not available: {exc}")
        if Gdk.Display.get_default() is None:
            self.skipTest("no display")
        try:
            Gtk.init()
        except Exception:
            pass
        # Must not raise on any backend.
        install_wm_class()

    def test_logo_render(self):
        self.assertEqual(png_size(ROOT / "assets" / "package-purger-logo.png"), (2200, 640))

    def test_install_icons_prepends_bundled_dir(self):
        try:
            import gi

            gi.require_version("Gtk", "4.0")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gdk, Gtk

            from package_purger.gui import ICON_DIR, install_icons
        except (Exception, SystemExit) as exc:
            self.skipTest(f"GTK not available: {exc}")

        if Gdk.Display.get_default() is None:
            self.skipTest("no display")

        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        before = list(theme.get_search_path() or [])
        try:
            install_icons()
            self.assertEqual(theme.get_search_path()[0], str(ICON_DIR))
            install_icons()
            self.assertEqual(theme.get_search_path().count(str(ICON_DIR)), 1)
        finally:
            theme.set_search_path(before)


if __name__ == "__main__":
    unittest.main()
