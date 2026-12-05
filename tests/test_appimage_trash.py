"""AppImage + leftovers move to trash when trash enabled (not permanent)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import appimage


class AppImageTrashTests(unittest.TestCase):
    def test_appimage_moved_to_trash_not_permanent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            old_home = appimage.HOME
            old_env = os.environ.get("HOME")
            appimage.HOME = home
            os.environ["HOME"] = str(home)
            appimage.APPIMAGE_SEARCH_ROOTS.insert(0, home)
            try:
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=True)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())  # removed from original location
                # NOT permanent: landed in trash, recoverable
                trash_files = home / ".local" / "share" / "Trash" / "files" / "Foo.AppImage"
                trash_info = home / ".local" / "share" / "Trash" / "info" / "Foo.AppImage.trashinfo"
                self.assertTrue(trash_files.exists(), "appimage should be in trash files")
                self.assertTrue(trash_info.exists(), "appimage should have trashinfo")
            finally:
                appimage.HOME = old_home
                if old_env is not None:
                    os.environ["HOME"] = old_env
                appimage.APPIMAGE_SEARCH_ROOTS.pop(0)

    def test_appimage_permanent_when_trash_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            old_home = appimage.HOME
            appimage.HOME = home
            appimage.APPIMAGE_SEARCH_ROOTS.insert(0, home)
            try:
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=False)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())
                trash_files = home / ".local" / "share" / "Trash" / "files" / "Foo.AppImage"
                self.assertFalse(trash_files.exists(), "appimage permanently removed when trash off")
            finally:
                appimage.HOME = old_home
                appimage.APPIMAGE_SEARCH_ROOTS.pop(0)


if __name__ == "__main__":
    unittest.main()
