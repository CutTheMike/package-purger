"""Tests for package_purger.journal (Phase 6 deletion journal)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-journal-")
        self.old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = str(Path(self.tmp.name) / "xdg")

    def tearDown(self):
        self.tmp.cleanup()
        if self.old_xdg is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = self.old_xdg

    def test_append_and_read_entries(self):
        journal.append_entry(
            {
                "action": "delete",
                "mode": "permanent",
                "packages": ["firefox"],
                "snapshot": None,
                "dry_run": False,
                "paths": [],
            }
        )
        journal.append_entry(
            {
                "action": "delete",
                "mode": "trash",
                "packages": [],
                "snapshot": {"manager": "timeshift", "id": "1", "timestamp": "t"},
                "dry_run": False,
                "paths": [],
            }
        )
        entries = journal.read_entries()
        self.assertEqual(len(entries), 2)
        # newest first
        self.assertEqual(entries[0]["mode"], "trash")
        self.assertEqual(entries[0]["snapshot"]["id"], "1")
        self.assertEqual(entries[1]["mode"], "permanent")
        self.assertIsNone(entries[1]["snapshot"])
        # journal file is mode 0600
        mode = journal.journal_path().stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_read_entries_limit(self):
        for i in range(5):
            journal.append_entry(
                {
                    "action": "delete",
                    "mode": "permanent",
                    "packages": [],
                    "snapshot": None,
                    "dry_run": False,
                    "paths": [{"path": f"/p{i}"}],
                }
            )
        entries = journal.read_entries(limit=2)
        self.assertEqual(len(entries), 2)

    def test_clear(self):
        journal.append_entry(
            {"action": "delete", "mode": "permanent", "packages": [], "snapshot": None, "dry_run": False, "paths": []}
        )
        journal.clear()
        self.assertFalse(journal.journal_path().exists())
        self.assertEqual(journal.read_entries(), [])

    def test_retention_caps_entries(self):
        with mock.patch("package_purger.journal._retention", return_value=3):
            for i in range(5):
                journal.append_entry(
                    {
                        "action": "delete",
                        "mode": "permanent",
                        "packages": [],
                        "snapshot": None,
                        "dry_run": False,
                        "paths": [{"path": f"/p{i}"}],
                    }
                )
            entries = journal.read_entries()
        self.assertEqual(len(entries), 3)
        # newest 3 kept
        paths = [e["paths"][0]["path"] for e in entries]
        self.assertEqual(paths, ["/p4", "/p3", "/p2"])

    def test_path_info_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "file.txt"
            p.write_text("hello")
            info = journal.path_info(p)
            self.assertEqual(info["kind"], "file")
            self.assertEqual(info["size"], 5)
            self.assertEqual(info["path"], str(p))

    def test_path_info_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.txt"
            target.write_text("x")
            link = Path(tmp) / "link.txt"
            os.symlink(target, link)
            info = journal.path_info(link)
            self.assertEqual(info["kind"], "symlink")

    def test_record_delete_skips_dry_run(self):
        journal.record_delete([{"path": "/p", "kind": "file", "size": 1, "trash": None}], dry_run=True, trash=False)
        self.assertEqual(journal.read_entries(), [])


if __name__ == "__main__":
    unittest.main()
