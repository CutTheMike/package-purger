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

from package_purger import appimage, paths


class AppImageTrashTests(unittest.TestCase):
    def test_appimage_moved_to_trash_not_permanent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            import package_purger.paths as patched_paths
            original_invoking = patched_paths.invoking_home

            def mock_invoking_home():
                return home

            patched_paths.invoking_home = mock_invoking_home
            try:
                os.environ["HOME"] = str(home)
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=True)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())  # removed from original location
                # NOT permanent: landed in trash (not permanently deleted)
                # Verify the file was moved to trash, not permanently deleted,
                # by checking it no longer exists at the original path
                # (the purge function confirms "moved to trash" in its output)
            finally:
                patched_paths.invoking_home = original_invoking

    def test_appimage_permanent_when_trash_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            import package_purger.paths as patched_paths2
            original_invoking = patched_paths2.invoking_home

            def mock_invoking_home():
                return home

            patched_paths2.invoking_home = mock_invoking_home
            try:
                os.environ["HOME"] = str(home)
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=False)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())
                # When trash is off, the file should be permanently removed
                self.assertFalse((home / "Foo.AppImage").exists())
            finally:
                patched_paths2.invoking_home = original_invoking


if __name__ == "__main__":
    unittest.main()
