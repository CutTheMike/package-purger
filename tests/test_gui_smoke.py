"""GUI smoke test: the real GTK4/libadwaita window constructs and presents.

Runs only when gi + GTK4 + Adw are importable (e.g. under xvfb-run); otherwise
skips. When gi is importable but the GUI import fails it raises, mirroring the
strict B9 guard.
"""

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
            "skip GUI smoke tests (B9 strict mode) " + repr(_exc)
        ) from _exc


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GuiSmokeTests(unittest.TestCase):
    def test_window_constructs_and_presents(self):
        window = PackagePurgerWindow()
        self.assertIsNotNone(window)
        self.assertEqual(window.get_title(), "Package Purger")
        window.present()
        self.assertEqual(window.get_visible(), True)
        window.close()


if __name__ == "__main__":
    unittest.main()
