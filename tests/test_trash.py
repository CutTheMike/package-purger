"""Trash: XDG .trashinfo, name collisions, symlink, cross-fs->quarantine,
manifest, restore, empty-after-confirm, list/restore."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import trash


class TrashTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-trash-")
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.old_home = os.environ.get("HOME")
        self.old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")
        self.files = trash.user_trash_files()
        self.info = trash.user_trash_info()

    def tearDown(self):
        self.tmp.cleanup()
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        if self.old_xdg is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = self.old_xdg

    def _mkuser(self, name, content="x"):
        p = self.home / ".config" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return p

    def test_xdg_trashinfo_content_and_roundtrip(self):
        src = self._mkuser("report.txt", "hello")
        ok, _ = trash.move_one(src)
        self.assertTrue(ok)
        self.assertFalse(src.exists())
        self.assertTrue((self.files / "report.txt").exists())
        info = (self.info / "report.txt.trashinfo").read_text()
        self.assertIn("[Trash Info]", info)
        self.assertIn(f"Path={trash.quote(str(src), safe='/')}", info)
        self.assertIn("DeletionDate=", info)

    def test_name_collisions_keep_both(self):
        a = self._mkuser("dup", "1")
        ok1, _ = trash.move_one(a)
        self.assertTrue(ok1)
        b = self._mkuser("dup", "2")
        ok2, _ = trash.move_one(b)
        self.assertTrue(ok2)
        names = sorted(p.name for p in self.files.iterdir())
        self.assertEqual(names, ["dup", "dup.1"])

    def test_symlink_moved_as_link_not_followed(self):
        target = self._mkuser("target", "data")
        link = self.home / ".config" / "link"
        os.symlink(target, link)
        ok, _ = trash.move_one(link)
        self.assertTrue(ok)
        moved = self.files / "link"
        self.assertTrue(moved.is_symlink())
        self.assertTrue(target.exists())  # target untouched
        self.assertEqual(os.readlink(moved), str(target))

    def test_dry_run_changes_nothing(self):
        src = self._mkuser("keep", "x")
        ok, msg = trash.move_one(src, dry_run=True)
        self.assertTrue(ok)
        self.assertTrue(src.exists())
        self.assertIn("dry-run", msg)

    def test_cross_filesystem_fallback_to_quarantine(self):
        src = self._mkuser("xdev", "x")
        qroot = Path(self.tmp.name) / "quarantine"
        with (
            mock.patch("package_purger.trash._same_device", return_value=False),
            mock.patch("package_purger.trash._trash_dirs", return_value=None),
            mock.patch("package_purger.trash.quarantine_root", return_value=qroot),
        ):
            ok, msg = trash.move_one(src)
        self.assertTrue(ok)
        self.assertIn("quarantine", msg)
        self.assertFalse(src.exists())

    def test_quarantine_manifest_roundtrip(self):
        src = self._mkuser("secret", "x")
        qroot = Path(self.tmp.name) / "quarantine"
        with (
            mock.patch("package_purger.trash.quarantine_root", return_value=qroot),
            mock.patch("package_purger.trash._same_device", return_value=False),
            mock.patch("package_purger.trash._trash_dirs", return_value=None),
        ):
            ok, _ = trash.move_one(src, op_id="op123")
        self.assertTrue(ok)
        manifest = qroot / "op123" / "manifest.json"
        self.assertTrue(manifest.exists())
        data = json.loads(manifest.read_text())
        self.assertTrue(any(e["path"] == str(src) for e in data))

    def test_protected_path_refused(self):
        ok, msg = trash.move_one(Path("/etc/passwd"))
        self.assertFalse(ok)
        self.assertIn("refused", msg.lower())

    def test_list_trash_and_restore(self):
        src = self._mkuser("restoreme", "data")
        trash.move_one(src)
        listed = trash.list_trash()
        self.assertTrue(any(e["original"] == str(src) for e in listed))
        ok, msg = trash.restore_trashed(str(src))
        self.assertTrue(ok)
        self.assertTrue(src.exists())
        self.assertEqual(src.read_text(), "data")
        # trash entry removed after restore
        self.assertFalse(any(e["original"] == str(src) for e in trash.list_trash()))

    def test_restore_refuses_occupied_unless_replace(self):
        src = self._mkuser("occ", "orig")
        trash.move_one(src)
        src.write_text("new occupant")  # re-occupy original path
        ok, msg = trash.restore_trashed(str(src), replace=False)
        self.assertFalse(ok)
        self.assertIn("refused", msg.lower())
        ok, msg = trash.restore_trashed(str(src), replace=True)
        self.assertTrue(ok)

    def test_empty_trash_destructive(self):
        src = self._mkuser("emptyme", "x")
        trash.move_one(src)
        n_before = len(trash.list_trash())
        self.assertGreaterEqual(n_before, 1)
        ok, msg = trash.empty_trash(dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(trash.list_trash(), [])

    def test_empty_trash_dry_run(self):
        src = self._mkuser("emptyme", "x")
        trash.move_one(src)
        ok, _ = trash.empty_trash(dry_run=True)
        self.assertTrue(ok)
        self.assertNotEqual(trash.list_trash(), [])


if __name__ == "__main__":
    unittest.main()
