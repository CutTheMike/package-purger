"""AppImage + leftovers move to trash when trash enabled (not permanent)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import appimage, paths, trash


class AppImageTrashTests(unittest.TestCase):
    def _env(self, home: Path):
        return mock.patch.dict(
            os.environ,
            {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share")},
            clear=False,
        )

    def test_appimage_moved_to_trash_not_permanent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with self._env(home), mock.patch.object(paths, "invoking_home", return_value=home):
                apps = home / "Applications"
                apps.mkdir()
                ai = apps / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=True)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())  # removed from original location
                trash_files = home / ".local" / "share" / "Trash" / "files" / "Foo.AppImage"
                trash_info = home / ".local" / "share" / "Trash" / "info" / "Foo.AppImage.trashinfo"
                self.assertTrue(trash_files.exists(), "appimage should be in trash files")
                self.assertTrue(trash_info.exists(), "appimage should have trashinfo")
                self.assertEqual(trash_files.read_bytes(), b"#!appimage")
                self.assertIn("Path=", trash_info.read_text(encoding="utf-8"))
                ok, msg = trash.restore_trashed(str(ai))
                self.assertTrue(ok, msg)
                self.assertEqual(ai.read_bytes(), b"#!appimage")

    def test_appimage_permanent_when_trash_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with self._env(home), mock.patch.object(paths, "invoking_home", return_value=home):
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!appimage")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=False)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())
                trash_files = home / ".local" / "share" / "Trash" / "files" / "Foo.AppImage"
                self.assertFalse(trash_files.exists(), "appimage permanently removed when trash off")


class AppImageRootsTests(unittest.TestCase):
    def test_search_roots_use_invoking_home_under_sudo(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "alice"
            home.mkdir()
            pwd_entry = mock.Mock(pw_dir=str(home))
            with (
                mock.patch("os.geteuid", return_value=0),
                mock.patch("pwd.getpwuid", return_value=pwd_entry),
                mock.patch.dict(
                    os.environ,
                    {"HOME": "/root", "SUDO_UID": "4242", "XDG_DATA_HOME": "/root/.local/share"},
                    clear=False,
                ),
            ):
                os.environ.pop("SUDO_USER", None)
                roots = appimage.search_roots()
                self.assertIn(home, roots)
                self.assertIn(home / "Applications", roots)
                self.assertIn(home / ".local" / "share", roots)
                self.assertNotIn(Path("/root"), roots)
                self.assertNotIn(Path("/root/.local/share"), roots)
                self.assertTrue(appimage._allowed_appimage_path(home / "Applications" / "Foo.AppImage"))

    def test_explicit_path_found_outside_normal_scan_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            hidden = home / ".hidden" / "Foo.AppImage"
            hidden.parent.mkdir(parents=True)
            hidden.write_bytes(b"#!x")
            hidden.chmod(0o755)
            with mock.patch.object(paths, "invoking_home", return_value=home):
                self.assertEqual(appimage.find_appimages(str(hidden)), [hidden])

    def test_search_roots_and_allowed_paths_with_xdg_root_under_sudo(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "alice"
            home.mkdir()
            with (
                mock.patch.object(paths, "invoking_home", return_value=home),
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/root/.local/share"}, clear=False),
            ):
                roots = appimage.search_roots()
                self.assertIn(home, roots)
                self.assertIn(home / ".local" / "share", roots)
                self.assertNotIn(Path("/root/.local/share"), roots)
                self.assertTrue(appimage._allowed_appimage_path(home / "Applications" / "Foo.AppImage"))

    def test_purge_and_restore_under_simulated_sudo(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "alice"
            apps = home / "Applications"
            apps.mkdir(parents=True)
            ai = apps / "Foo.AppImage"
            ai.write_bytes(b"#!appimage")
            ai.chmod(0o755)
            pwd_entry = mock.Mock(pw_dir=str(home))
            with (
                mock.patch("os.geteuid", return_value=0),
                mock.patch("pwd.getpwuid", return_value=pwd_entry),
                mock.patch.dict(
                    os.environ,
                    {"HOME": "/root", "SUDO_UID": "4242"},
                    clear=False,
                ),
            ):
                os.environ.pop("SUDO_USER", None)
                os.environ.pop("XDG_DATA_HOME", None)
                rc = appimage.purge("Foo", dry_run=False, yes=True, deep=False, trash=True)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())
                trashed = home / ".local" / "share" / "Trash" / "files" / "Foo.AppImage"
                self.assertTrue(trashed.exists())
                ok, msg = trash.restore_trashed(str(ai))
                self.assertTrue(ok, msg)
                self.assertEqual(ai.read_bytes(), b"#!appimage")

    def test_scans_skip_hidden_and_heavy_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for rel in (".cache/Foo.AppImage", ".hidden/Foo.AppImage", "node_modules/Foo.AppImage"):
                p = home / rel
                p.parent.mkdir(parents=True)
                p.write_bytes(b"#!x")
                p.chmod(0o755)
            visible = home / "Applications" / "Foo.AppImage"
            visible.parent.mkdir()
            visible.write_bytes(b"#!x")
            visible.chmod(0o755)
            with mock.patch.object(paths, "invoking_home", return_value=home):
                self.assertEqual(appimage.find_appimages("foo"), [visible])
                self.assertEqual(appimage.scan_all_appimages(), [visible])


if __name__ == "__main__":
    unittest.main()
