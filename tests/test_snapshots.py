"""Tests for package_purger.snapshots (Phase 6 read API)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from package_purger import snapshots


class SnapshotListTests(unittest.TestCase):
    """list_snapshots parses fake timeshift/snapper output, newest first, never raises."""

    def test_timeshift_list_newest_first(self):
        timeshift_out = "rsync: 2024-01-02_12-00-00 @localhost\nrsync: 2024-01-01_08-00-00 @localhost\n"
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["timeshift"]),
            mock.patch("package_purger.snapshots._run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout=timeshift_out)
            snaps = snapshots.list_snapshots(manager="timeshift")
        ids = [s.id for s in snaps]
        self.assertEqual(ids, ["2024-01-02_12-00-00", "2024-01-01_08-00-00"])
        self.assertTrue(all(s.manager == "timeshift" for s in snaps))

    def test_snapper_list_newest_first(self):
        csvout = (
            "id,timestamp,description,cleanup\n"
            '10,"2024-01-03 09:00:00","snap","number"\n'
            '5,"2024-01-02 09:00:00","old","number"\n'
        )
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["snapper"]),
            mock.patch("package_purger.snapshots._run") as run,
        ):

            def side_effect(cmd, capture=True):
                m = mock.Mock()
                m.returncode = 0
                if "list-configs" in cmd:
                    m.stdout = "root\n"
                else:
                    m.stdout = csvout
                return m

            run.side_effect = side_effect
            snaps = snapshots.list_snapshots(manager="snapper")
        ids = [s.id for s in snaps]
        self.assertEqual(ids, ["10", "5"])
        self.assertTrue(all(s.manager == "snapper" for s in snaps))

    def test_snapper_multiconfig_ids_not_dropped(self):
        # P1-C3: snapper multi-config ids collide; key dedup on (manager, config, id).
        csvout = (
            "id,timestamp,description,cleanup\n"
            '10,"2024-01-03 09:00:00","snap","number"\n'
            '5,"2024-01-02 09:00:00","old","number"\n'
        )
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["snapper"]),
            mock.patch("package_purger.snapshots._run") as run,
        ):

            def side_effect(cmd, capture=True):
                m = mock.Mock()
                m.returncode = 0
                if "list-configs" in cmd:
                    m.stdout = "root\nhome\n"
                else:
                    m.stdout = csvout
                return m

            run.side_effect = side_effect
            snaps = snapshots.list_snapshots(manager="snapper")
        ids = sorted(s.id for s in snaps)
        configs = sorted(s.config or "" for s in snaps)
        self.assertEqual(ids, ["10", "10", "5", "5"])
        self.assertEqual(configs, ["home", "home", "root", "root"])

    def test_list_snapshots_never_raises_on_bad_command(self):
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["timeshift"]),
            mock.patch("package_purger.snapshots._run", side_effect=OSError("no such binary")),
        ):
            snaps = snapshots.list_snapshots(manager="timeshift")
        self.assertEqual(snaps, [])

    def test_create_snapshot_result_truthy(self):
        with (
            mock.patch("package_purger.snapshots.default_manager", return_value="timeshift"),
            mock.patch("package_purger.snapshots._run") as run,
        ):
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            result = snapshots.create_snapshot("firefox", dry_run=False)
        self.assertTrue(result)
        self.assertIsInstance(result.snapshot, snapshots.Snapshot)
        self.assertEqual(result.snapshot.manager, "timeshift")

    def test_create_snapshot_dry_run(self):
        with (
            mock.patch("package_purger.snapshots.default_manager", return_value="snapper"),
            mock.patch("package_purger.snapshots._run") as run,
        ):
            result = snapshots.create_snapshot("demo", dry_run=True, log=lambda *a: None)
        self.assertTrue(result)
        run.assert_not_called()

    def test_create_snapshot_no_manager(self):
        with mock.patch("package_purger.snapshots.available_managers", return_value=[]):
            result = snapshots.create_snapshot("pkg")
        self.assertFalse(result)


class RestorePathsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = __import__("tempfile").TemporaryDirectory(prefix="pp-restore-")
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.old_home = os.environ.get("HOME")
        self.old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")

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

    def _snapshot_source(self, root: Path, target: str) -> Path:
        """Where restore_paths expects to find *target* inside *root*."""
        tp = Path(target)
        return root / Path(*tp.parts[1:])

    def _make_snap(self, root: Path):
        snap = snapshots.Snapshot(manager="timeshift", id="x", timestamp="x")
        snap.root = str(root)
        return snap

    def test_restore_protected_path_refused(self):
        root = Path(self.tmp.name) / "snapshot" / "localhost"
        root.mkdir(parents=True)
        (root / "etc" / "iwd").mkdir(parents=True)
        snap = self._make_snap(root)
        results = snapshots.restore_paths(snap, ["/etc/iwd"], dry_run=False)
        self.assertEqual(results[0][1], False)
        self.assertIn("refused", results[0][2])

    def test_restore_outside_allowed_refused(self):
        snap = self._make_snap(Path(self.tmp.name) / "snapshot")
        results = snapshots.restore_paths(snap, ["/tmp/outside"], dry_run=False)
        self.assertEqual(results[0][1], False)

    def test_restore_not_present_in_snapshot(self):
        snap = self._make_snap(Path(self.tmp.name) / "snapshot")
        target = str(self.home / ".config" / "missing")
        results = snapshots.restore_paths(snap, [target], dry_run=False)
        self.assertEqual(results[0][1], False)
        self.assertIn("not present", results[0][2])

    def test_restore_dry_run(self):
        root = Path(self.tmp.name) / "snapshot" / "localhost"
        root.mkdir(parents=True)
        target = str(self.home / ".config" / "pkg" / "file")
        src = self._snapshot_source(root, target)
        src.parent.mkdir(parents=True)
        src.write_text("data")
        snap = self._make_snap(root)
        results = snapshots.restore_paths(snap, [target], dry_run=True)
        self.assertEqual(results[0][1], True)
        self.assertIn("dry-run", results[0][2])
        self.assertFalse(Path(target).exists())

    def test_restore_replace_backup(self):
        root = Path(self.tmp.name) / "snapshot" / "localhost"
        root.mkdir(parents=True)
        target = str(self.home / ".config" / "pkg" / "file")
        src = self._snapshot_source(root, target)
        src.parent.mkdir(parents=True)
        src.write_text("new")
        snap = self._make_snap(root)
        Path(target).parent.mkdir(parents=True)
        Path(target).write_text("old")
        results = snapshots.restore_paths(snap, [target], dry_run=False, replace=True)
        self.assertEqual(results[0][1], True)
        self.assertEqual(Path(target).read_text(), "new")
        backup_dir = self.home / ".local" / "share" / "package-purger" / "restore-backup"
        self.assertTrue(
            any("restore-backup" in str(p) for p in backup_dir.rglob("*")) if backup_dir.exists() else False
        )


if __name__ == "__main__":
    unittest.main()
