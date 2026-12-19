"""Per-package icons in Installed / AppImages / Purge lists (GTK, guarded)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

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


# uniform icon size used across lists
EXPECTED_SIZE = 24


def _collect_images(widget, sized_only=True):
    out = []
    if isinstance(widget, Gtk.Image):
        if not sized_only or widget.get_size_request() == (EXPECTED_SIZE, EXPECTED_SIZE):
            out.append(widget)
    child = widget.get_first_child()
    while child is not None:
        out.extend(_collect_images(child, sized_only))
        child = child.get_next_sibling()
    return out


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class PkgIconTests(unittest.TestCase):
    _app = None

    @classmethod
    def setUpClass(cls):
        from gi.repository import Gio

        cls._app = Gtk.Application(application_id="test.pkgicons", flags=Gio.ApplicationFlags.NON_UNIQUE)
        cls._app.register(None)

    def setUp(self):
        import os

        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            self.skipTest("no display")
        self.app = self._app
        self.win = PackagePurgerWindow(application=self.app)

    def test_uniform_size_constant(self):
        self.assertEqual(self.win.PKG_ICON_SIZE, EXPECTED_SIZE)
        self.assertEqual(self.win.PKG_ICON_SIZE_PURGE, EXPECTED_SIZE)

    def test_icon_image_for_unknown_shows_nothing(self):
        img = self.win._icon_image_for("definitely-not-a-real-package-xyz", "native", None)
        self.assertIsInstance(img, Gtk.Image)
        self.assertEqual(img.get_size_request(), (EXPECTED_SIZE, EXPECTED_SIZE))
        self.assertEqual(img.get_pixel_size(), EXPECTED_SIZE)
        # empty: nothing shown
        self.assertIn(img.get_storage_type(), (Gtk.ImageType.EMPTY, getattr(Gtk, "ImageType").EMPTY))

    def test_icon_image_for_explicit_file(self):
        art = ROOT / "package_purger" / "data" / "package-purger-icon.svg"
        img = self.win._icon_image_for("x", "native", None, icon=str(art))
        self.assertEqual(img.get_size_request(), (EXPECTED_SIZE, EXPECTED_SIZE))
        self.assertEqual(img.get_pixel_size(), EXPECTED_SIZE)

    def test_purge_row_icon_kinds(self):
        from package_purger.gui import PurgeRowItem, PurgeGroup

        pkg = PurgeRowItem()
        pkg.kind = "package"
        pkg.value = "definitely-not-a-real-package-xyz"
        self.assertIsNone(self.win._purge_row_icon(pkg))
        left = PurgeRowItem()
        left.kind = "leftover"
        left.value = "/tmp/whatever"
        self.assertIsNone(self.win._purge_row_icon(left))
        dep = PurgeRowItem()
        dep.kind = "dependency"
        dep.value = "x"
        self.assertIsNone(self.win._purge_row_icon(dep))
        group = PurgeGroup(package="definitely-not-a-real-package-xyz", package_item=pkg)
        self.assertIsNone(self.win._purge_row_icon(group))
        ungrouped = PurgeGroup(package="", package_item=None)
        self.assertIsNone(self.win._purge_row_icon(ungrouped))


if __name__ == "__main__":
    unittest.main()
