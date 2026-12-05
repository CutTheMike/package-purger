"""Tests for Phase 6 CLI parity: snapshots, trash, recover, journal integration."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import cli, journal, snapshots, trash, purger


def run_cli(argv):
    buf = io.StringIO()
    with mock.patch("sys.stdout", buf), mock.patch("sys.stderr", buf):
        try:
            rc = cli.main(argv)
        except SystemExit as exc:
            rc = exc.code if exc.code is not None else 0
    return rc, buf.getvalue()


class SnapshotCLITests(unittest.TestCase):
    def test_snapshots_list_empty(self):
        with mock.patch("package_purger.snapshots.list_snapshots", return_value=[]):
            rc, out = run_cli(["snapshots", "list"])
        self.assertEqual(rc, 0)
        self.assertIn("No snapshots found.", out)

    def test_snapshots_create_dry_run(self):
        with mock.patch("package_purger.snapshots.create_snapshot") as cs:
            cs.return_value = snapshots.SnapshotResult(True, None, "dry-run snapshot via timeshift")
            rc, out = run_cli(["snapshots", "create", "firefox", "--dry-run", "--manager", "timeshift"])
        self.assertEqual(rc, 0)
        self.assertIn("dry-run snapshot via timeshift", out)
        cs.assert_called_once_with("firefox", dry_run=True, manager="timeshift", log=mock.ANY)


class TrashCLITests(unittest.TestCase):
    def test_trash_list_empty(self):
        with mock.patch("package_purger.trash.list_trash", return_value=[]):
            rc, out = run_cli(["trash", "list"])
        self.assertEqual(rc, 0)
        self.assertIn("Trash is empty.", out)

    def test_restore_no_entry(self):
        with mock.patch("package_purger.trash.find_trashed", return_value=None):
            rc, out = run_cli(["trash", "restore", "/home/user/.config/foo"])
        self.assertEqual(rc, 1)
        self.assertIn("no trash entry", out)

    def test_trash_empty_empty(self):
        with (
            mock.patch("package_purger.trash.list_trash", return_value=[]),
            mock.patch("package_purger.trash.empty_trash", return_value=(True, "trash is empty")),
        ):
            rc, out = run_cli(["trash", "empty", "--yes"])
        self.assertEqual(rc, 0)
        self.assertIn("trash is empty", out)


class RecoverCLITests(unittest.TestCase):
    def test_recover_list_empty(self):
        with mock.patch("package_purger.journal.read_entries", return_value=[]):
            rc, out = run_cli(["recover", "--list"])
        self.assertEqual(rc, 0)
        self.assertIn("No deletion journal entries.", out)

    def test_recover_last_no_journal(self):
        with mock.patch("package_purger.journal.read_entries", return_value=[]):
            rc, out = run_cli(["recover", "--last"])
        self.assertEqual(rc, 0)
        self.assertIn("No deletion journal entries.", out)


class JournalIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-jint-")
        self.old_home = os.environ.get("HOME")
        self.old_xdg = os.environ.get("XDG_DATA_HOME")
        fake_home = str(Path(self.tmp.name) / "home")
        os.environ["HOME"] = fake_home
        os.environ["XDG_DATA_HOME"] = str(Path(fake_home) / ".local" / "share")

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

    def test_delete_path_journals_trash(self):
        tgt = Path(os.environ["HOME"]) / ".config" / "journal-test.txt"
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tgt.write_text("data")
        ok, msg = purger.delete_path(tgt, dry_run=False, trash=True)
        self.assertTrue(ok)
        entries = journal.read_entries()
        self.assertGreaterEqual(len(entries), 1)
        self.assertEqual(entries[0]["mode"], "trash")
        self.assertEqual(entries[0]["paths"][0]["path"], str(tgt))
        # cleanup: restore
        trash.restore_trashed(str(tgt))


if __name__ == "__main__":
    unittest.main()
