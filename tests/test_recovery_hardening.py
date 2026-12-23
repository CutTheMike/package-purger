"""Recovery hardening regression tests (audit findings A1-A17, B2-B9, C4-C5, D1).

Covers exact restore, symlink safety, source confinement, snapper schema,
snapshot capability, CLI recover trash/operation/config, journal linkage,
AppImage journaling, orphans snapshot, trash disambiguation/backup.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import snapshots, trash, journal, cli, purger


def _mk_snap(root: Path) -> snapshots.Snapshot:
    return snapshots.Snapshot(manager="fake", id="1", timestamp="x", root=str(root))


class _HomeTmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-rec-")
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.old_home = os.environ.get("HOME")
        self.old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")
        self.snap = Path(self.tmp.name) / "snap"
        self.snap.mkdir()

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

    def _src(self, tp: Path, kind="file", content="X", link="/x"):
        srct = self.snap / Path(*tp.parts[1:])
        srct.parent.mkdir(parents=True, exist_ok=True)
        if kind == "file":
            srct.write_text(content)
        elif kind == "dir":
            srct.mkdir(parents=True, exist_ok=True)
        elif kind == "symlink":
            os.symlink(link, srct)
        return srct


class RestoreCorrectnessTests(_HomeTmp):
    def test_symlink_over_existing_restored_exactly(self):  # A4
        tp = self.home / ".config" / "app" / "link"
        tp.parent.mkdir(parents=True)
        tp.write_text("LIVE")
        self._src(tp, "symlink", link="/somewhere")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True)
        self.assertTrue(r[0][1], r)
        self.assertTrue(tp.is_symlink())
        self.assertEqual(os.readlink(tp), "/somewhere")

    def test_broken_symlink_target_no_write_through(self):  # A4
        tp = self.home / ".config" / "app" / "a.txt"
        tp.parent.mkdir(parents=True)
        os.symlink(str(tp.parent / "nope"), tp)
        self._src(tp, "file", "AAA")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True)
        self.assertTrue(r[0][1], r)
        self.assertFalse(tp.is_symlink())
        self.assertEqual(tp.read_text(), "AAA")
        self.assertFalse((tp.parent / "nope").exists())

    def test_file_onto_existing_dir_exact(self):  # A5
        tp = self.home / ".config" / "app" / "thing"
        tp.mkdir(parents=True)
        (tp / "inner.txt").write_text("x")
        self._src(tp, "file", "FILE")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True)
        self.assertTrue(r[0][1], r)
        self.assertTrue(tp.is_file())
        self.assertEqual(tp.read_text(), "FILE")
        self.assertFalse((tp / "thing").exists())
        self.assertFalse((tp / "inner.txt").exists())

    def test_dir_exact_restore_removes_extra(self):  # A5
        tp = self.home / ".config" / "app" / "dir"
        tp.mkdir(parents=True)
        (tp / "extra.txt").write_text("EXTRA")
        self._src(tp, "dir")
        (self.snap / Path(*tp.parts[1:]) / "a.txt").write_text("AAA")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True)
        self.assertTrue(r[0][1], r)
        self.assertFalse((tp / "extra.txt").exists())
        self.assertTrue((tp / "a.txt").exists())

    def test_dir_merge_opt_in_keeps_extra(self):  # A5 merge
        tp = self.home / ".config" / "app" / "dir"
        tp.mkdir(parents=True)
        (tp / "extra.txt").write_text("EXTRA")
        self._src(tp, "dir")
        (self.snap / Path(*tp.parts[1:]) / "a.txt").write_text("AAA")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True, merge=True)
        self.assertTrue(r[0][1], r)
        self.assertTrue((tp / "extra.txt").exists())
        self.assertTrue((tp / "a.txt").exists())

    def test_source_dotdot_escape_refused(self):  # A6
        (self.home / ".config").mkdir(parents=True)
        secret = Path(self.tmp.name) / "secret.txt"
        secret.write_text("SECRET")
        target = (
            self.home
            / ".config"
            / "a"
            / ".."
            / ".."
            / ".."
            / ".."
            / ".."
            / ".."
            / ".."
            / Path(self.tmp.name).name
            / "secret.txt"
        )
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(target)], dry_run=False, replace=True)
        self.assertFalse(r[0][1])

    def test_snapshot_symlink_read_through_refused(self):  # A6
        tp = self.home / ".config" / "got" / "esc" / "secret.txt"
        # snapshot contains symlink `esc` -> outside root at .../got/esc
        linkdir = self.snap / Path(*(self.home / ".config" / "got").parts[1:])
        linkdir.mkdir(parents=True)
        os.symlink(self.tmp.name, linkdir / "esc")
        secret = Path(self.tmp.name) / "secret.txt"
        secret.write_text("SECRET")
        r = snapshots.restore_paths(_mk_snap(self.snap), [str(tp)], dry_run=False, replace=True)
        self.assertFalse(r[0][1])


class SnapperSchemaTests(unittest.TestCase):
    def _patch(self, list_out, list_configs="root,/\n"):
        def fake(cmd, capture=True, **kw):
            m = mock.Mock(returncode=0)
            " ".join(cmd)
            if "list-configs" in cmd:
                m.stdout = list_configs
            else:
                m.stdout = list_out
            return m

        return mock.patch("package_purger.snapshots._run", side_effect=fake)

    def test_snapper_date_column_and_numeric_sort(self):  # B3
        out = (
            "id,type,pre-number,date,user,cleanup,description,userdata\n"
            '10,single,,2024-01-03 09:00:00,root,number,"snap",\n'
            '5,single,,2024-01-02 09:00:00,root,number,"old",\n'
        )
        with self._patch(out):
            snaps = snapshots.list_snapshots(manager="snapper")
        ids = [s.id for s in snaps]
        self.assertEqual(ids, ["10", "5"])
        self.assertEqual(snaps[0].timestamp, "2024-01-03 09:00:00")

    def test_snapper_quoted_csv_with_commas(self):  # B4
        out = (
            "id,type,pre-number,date,user,cleanup,description,userdata\n"
            '7,single,,2024-01-01 00:00:00,root,number,"hello, world",\n'
        )
        with self._patch(out):
            snaps = snapshots.list_snapshots(manager="snapper")
        self.assertEqual(len(snaps), 1)
        self.assertIn("hello, world", snaps[0].description)

    def test_snapper_id0_current_filtered(self):  # B4
        out = (
            "id,type,pre-number,date,user,cleanup,description,userdata\n"
            "0,single,,,root,,current,\n"
            "3,single,,2024-01-01 00:00:00,root,number,x,\n"
        )
        with self._patch(out):
            snaps = snapshots.list_snapshots(manager="snapper")
        self.assertEqual([s.id for s in snaps], ["3"])


class TimeshiftListingTests(unittest.TestCase):
    def test_skips_admin_error_and_headers(self):  # B2
        def fake(cmd, capture=True, **kw):
            return mock.Mock(
                returncode=1, stdout="Application needs admin access.\nPlease run the application as admin\n", stderr=""
            )

        with mock.patch("package_purger.snapshots._run", side_effect=fake):
            self.assertEqual(snapshots.list_snapshots(manager="timeshift"), [])

    def test_only_accepts_timestamp_lines(self):  # B4
        def fake(cmd, capture=True, **kw):
            out = (
                "Num Name Tags Description\n"
                "----\n"
                "rsync: 2024-01-02_12-00-00 @localhost\n"
                "Application needs admin access.\n"
                "rsync: 2024-01-01_08-00-00 @localhost\n"
            )
            return mock.Mock(returncode=0, stdout=out, stderr="")

        with mock.patch("package_purger.snapshots._run", side_effect=fake):
            snaps = snapshots.list_snapshots(manager="timeshift")
        self.assertEqual([s.id for s in snaps], ["2024-01-02_12-00-00", "2024-01-01_08-00-00"])


class CapabilityTests(unittest.TestCase):
    def test_snapshot_support_never_raises(self):  # B1
        cap = snapshots.snapshot_support()
        self.assertIsInstance(cap, snapshots.SnapshotCapability)
        self.assertIsInstance(cap.reasons, list)
        self.assertIn("manager_available", cap.__dataclass_fields__)

    def test_no_manager_reports_reason(self):  # B1
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=[]),
            mock.patch("package_purger.snapshots._configured_manager", return_value=None),
        ):
            cap = snapshots.snapshot_support()
        self.assertFalse(cap.manager_available)
        self.assertFalse(cap.create_would_succeed)
        self.assertTrue(any("no snapshot manager" in r for r in cap.reasons))

    def test_fs_snapshots_kind(self):  # B1
        self.assertEqual(snapshots._fs_snapshots_kind("btrfs"), "native")
        self.assertEqual(snapshots._fs_snapshots_kind("zfs"), "native")
        self.assertEqual(snapshots._fs_snapshots_kind("ext4"), "rsync-only")
        self.assertEqual(snapshots._fs_snapshots_kind("xfs"), "rsync-only")
        self.assertEqual(snapshots._fs_snapshots_kind("ntfs"), "rsync-only")

    def test_snapshot_manager_config_respected(self):  # B7
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["timeshift", "snapper"]),
            mock.patch("package_purger.config.gui_settings", return_value={"snapshot_manager": "snapper"}),
        ):
            self.assertEqual(snapshots._configured_manager(), "snapper")
        with (
            mock.patch("package_purger.snapshots.available_managers", return_value=["timeshift"]),
            mock.patch("package_purger.config.gui_settings", return_value={"snapshot_manager": "snapper"}),
        ):
            self.assertIsNone(snapshots._configured_manager())


class CliRecoverTests(_HomeTmp):
    def _run_cli(self, argv):
        import io

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf), mock.patch("sys.stderr", buf):
            rc = cli.main(argv)
        return rc, buf.getvalue()

    def test_recover_last_restores_trash_mode(self):  # A1
        d = self.home / ".config" / "myapp"
        d.mkdir(parents=True)
        t = d / "a.txt"
        t.write_text("AAA")
        purger.delete_path(t, dry_run=False, trash=True)
        rc, out = self._run_cli(["recover", "--last", "--yes"])
        self.assertEqual(rc, 0, out)
        self.assertTrue(t.exists())
        self.assertEqual(t.read_text(), "AAA")

    def test_recover_last_whole_operation(self):  # A2
        d = self.home / ".config" / "myapp"
        d.mkdir(parents=True)
        a = d / "a.txt"
        b = d / "b.txt"
        a.write_text("AAA")
        b.write_text("BBB")
        op = journal._op_id()
        purger.delete_path(a, dry_run=False, trash=True, operation_id=op)
        purger.delete_path(b, dry_run=False, trash=True, operation_id=op)
        rc, out = self._run_cli(["recover", "--last", "--yes"])
        self.assertEqual(rc, 0, out)
        self.assertTrue(a.exists() and b.exists())

    def test_recover_operation_id(self):  # A2
        d = self.home / ".config" / "myapp"
        d.mkdir(parents=True)
        t = d / "a.txt"
        t.write_text("AAA")
        op = journal._op_id()
        purger.delete_path(t, dry_run=False, trash=True, operation_id=op)
        rc, out = self._run_cli(["recover", "--operation", op, "--yes"])
        self.assertEqual(rc, 0, out)
        self.assertTrue(t.exists())

    def test_snapshot_from_journal_propagates_config(self):  # A3
        snap = cli._snapshot_from_journal(
            {"manager": "snapper", "id": "5", "timestamp": "x", "config": "home", "base": "/home", "root": "/x"}
        )
        self.assertEqual(snap.config, "home")
        self.assertEqual(snap.base, "/home")
        self.assertEqual(snap.root, "/x")

    def test_find_snapshot_by_id_supports_config_namespace(self):  # A3
        fake = snapshots.Snapshot(manager="snapper", id="5", timestamp="", config="home")
        with mock.patch("package_purger.snapshots.list_snapshots", return_value=[fake]):
            self.assertIsNotNone(cli._find_snapshot_by_id("home:5"))
            self.assertIsNone(cli._find_snapshot_by_id("root:5"))
            self.assertIsNotNone(cli._find_snapshot_by_id("5"))

    def test_restore_system_paths_scope(self):  # A13
        self.assertEqual(
            cli._restore_paths_filtered(["/etc/x", str(self.home / ".config" / "y")], False),
            [str(self.home / ".config" / "y")],
        )
        self.assertEqual(cli._restore_paths_filtered(["/etc/x"], True), ["/etc/x"])


class JournalLinkageTests(_HomeTmp):
    def test_operation_id_and_trash_info_and_restored(self):  # A9 D1
        d = self.home / ".config" / "myapp"
        d.mkdir(parents=True)
        t = d / "a.txt"
        t.write_text("AAA")
        op = "opX"
        purger.delete_path(t, dry_run=False, trash=True, operation_id=op)
        e = journal.read_entries(limit=1)[0]
        self.assertEqual(e["operation_id"], op)
        self.assertEqual(e["mode"], "trash")
        self.assertIsNotNone(e["trash"])
        self.assertIn("location", e["trash"])
        self.assertFalse(e["restored"])
        journal.record_restore("trash", [str(t)], "trash", True, "restored", operation_id=op)
        restores = [x for x in journal.read_entries() if x.get("action") == "restore"]
        self.assertTrue(restores)
        self.assertTrue(restores[0]["restored"])

    def test_record_package_removal(self):  # A10
        journal.record_package_removal("foo", kind="package")
        e = journal.read_entries(limit=1)[0]
        self.assertEqual(e["action"], "remove-package")
        self.assertEqual(e["package"], "foo")
        self.assertEqual(e["paths"], [])

    def test_appimage_journaled(self):  # A11
        d = self.home / ".config"
        d.mkdir(parents=True)
        ai = self.home / "Foo.AppImage"
        ai.write_bytes(b"#!x")
        ai.chmod(0o755)
        from package_purger import appimage, paths

        import package_purger.paths as patched_paths2
        original_invoking = patched_paths2.invoking_home

        def mock_invoking_home():
            return self.home

        patched_paths2.invoking_home = mock_invoking_home
        try:
            appimage.purge("Foo", dry_run=False, yes=True, trash=False)
        finally:
            patched_paths2.invoking_home = original_invoking
        entries = [e for e in journal.read_entries() if e.get("action") == "delete"]
        self.assertTrue(any(str(ai) in [p["path"] for p in e.get("paths", [])] for e in entries))


class OrphansSnapshotTests(unittest.TestCase):
    def test_orphans_has_snapshot_flags(self):  # A12
        p = cli.build_parser().parse_args(["orphans", "--snapshot"])
        self.assertTrue(p.snapshot)
        p2 = cli.build_parser().parse_args(["orphans", "--no-snapshot"])
        self.assertTrue(p2.no_snapshot)

    def test_remove_orphans_accepts_snapshot(self):  # A12
        import inspect
        from package_purger import operations

        self.assertIn("snapshot", inspect.signature(operations.remove_orphans).parameters)


class TrashHardeningTests(_HomeTmp):
    def test_find_trashed_disambiguation(self):  # A8
        d = self.home / ".config"
        d.mkdir(parents=True)
        src = d / "dup"
        src.write_text("1")
        trash.move_one(src)
        src.write_text("2")
        trash.move_one(src)
        all_entries = [e for e in trash.list_trash() if e["original"] == str(src)]
        self.assertEqual(len(all_entries), 2)
        # default first; can disambiguate by location
        self.assertIsNotNone(trash.find_trashed(str(src), location=all_entries[1]["location"]))

    def test_restore_replace_makes_backup(self):  # A7
        d = self.home / ".config"
        d.mkdir(parents=True)
        src = d / "x"
        src.write_text("orig")
        trash.move_one(src)
        src.write_text("new occupant")
        ok, msg = trash.restore_trashed(str(src), replace=True)
        self.assertTrue(ok, msg)
        self.assertEqual(src.read_text(), "orig")
        bd = self.home / ".local" / "share" / "package-purger" / "restore-backup"
        self.assertTrue(bd.exists())
        self.assertTrue(any(bd.rglob("*")))

    def test_symlink_restore_no_write_through(self):  # A4
        d = self.home / ".config"
        d.mkdir(parents=True)
        target = d / "t"
        target.write_text("ORIG")
        link = d / "link"
        os.symlink(target, link)
        trash.move_one(link)
        ok, msg = trash.restore_trashed(str(link))
        self.assertTrue(ok, msg)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_text(), "ORIG")


class CapabilityCliTests(unittest.TestCase):
    def test_snapshots_status_subcommand(self):
        p = cli.build_parser().parse_args(["snapshots", "status", "--json"])
        self.assertEqual(p.snapshots_action, "status")

    def test_recover_new_flags(self):
        p = cli.build_parser().parse_args(
            ["recover", "--last", "--yes", "--merge", "--restore-system-paths", "--operation", "x"]
        )
        self.assertTrue(p.yes)
        self.assertTrue(p.merge)
        self.assertTrue(p.restore_system_paths)
        self.assertEqual(p.operation, "x")


if __name__ == "__main__":
    unittest.main()


class AskAndSafetyTests(_HomeTmp):
    def test_recover_replace_for_target_ask_never_always(self):  # A15
        args = mock.Mock(yes=True, json=False)
        tp = self.home / ".config" / "x"
        tp.parent.mkdir(parents=True)
        tp.write_text("z")
        self.assertTrue(cli._recover_replace_for_target(str(tp), False, "always", False, args))
        self.assertFalse(cli._recover_replace_for_target(str(tp), True, "never", False, args))
        # ask + yes non-interactive + not replace -> no overwrite
        self.assertFalse(cli._recover_replace_for_target(str(tp), False, "ask", False, args))
        # ask + nonexistent -> no
        self.assertFalse(cli._recover_replace_for_target(str(tp / "nope"), False, "ask", False, args))

    def test_trash_is_within_allowed_rechecked(self):  # A7
        d = self.home / ".config"
        d.mkdir(parents=True)
        src = d / "x"
        src.write_text("o")
        trash.move_one(src)
        ok, msg = trash.restore_trashed(str(src))
        self.assertTrue(ok, msg)

    def test_o_nofollow_safe_copy(self):  # C4
        d = self.home / ".config"
        d.mkdir(parents=True)
        src = d / "s"
        src.write_text("DATA")
        dst = d / "dst"
        snapshots._safe_copy2(src, dst)
        self.assertEqual(dst.read_text(), "DATA")
        # refuse overwrite
        with self.assertRaises(Exception):
            snapshots._safe_copy2(src, dst)


class PrivilegePolicyTests(unittest.TestCase):
    def _rc(self, code, stdout="", stderr=""):
        return mock.Mock(returncode=code, stdout=stdout, stderr=stderr)

    def test_no_silent_escalation_by_default(self):
        with (
            mock.patch("package_purger.snapshots._privileged", return_value=False),
            mock.patch("os.geteuid", return_value=1000),
            mock.patch("package_purger.snapshots._run", return_value=self._rc(1)) as run,
            mock.patch("package_purger.snapshots._sudo", side_effect=lambda c: ["sudo"] + c) as sudo,
            mock.patch("package_purger.snapshots._which", return_value=True),
        ):
            cp = snapshots._run_root(["x"])
        self.assertEqual(cp.returncode, 1)
        sudo.assert_not_called()
        # only unprivileged `_run` once
        self.assertEqual(run.call_count, 1)

    def test_escalate_only_when_allowed_and_ask(self):
        def fake_run(cmd, capture=True, **kw):
            if cmd and cmd[0] in ("sudo", "pkexec"):
                return self._rc(0)
            return self._rc(1)

        with (
            mock.patch("package_purger.snapshots._privileged", return_value=False),
            mock.patch("os.geteuid", return_value=1000),
            mock.patch("package_purger.snapshots._run", side_effect=fake_run),
            mock.patch("package_purger.snapshots._sudo", side_effect=lambda c: ["sudo"] + c),
            mock.patch("package_purger.snapshots._which", return_value=True),
        ):
            # allow but `ask` says no -> no escalation
            cp = snapshots._run_root(["x"], allow_privileged=True, ask=lambda cmd: False)
            self.assertEqual(cp.returncode, 1)
            # allow + ask yes -> escalate
            cp2 = snapshots._run_root(["x"], allow_privileged=True, ask=lambda cmd: True)
            self.assertEqual(cp2.returncode, 0)

    def test_create_snapshot_explicit_privileged(self):
        with (
            mock.patch("package_purger.snapshots.default_manager", return_value="snapper"),
            mock.patch("package_purger.snapshots._run_root", return_value=self._rc(0)) as rr,
            mock.patch("package_purger.snapshots.list_snapshots", return_value=[]),
        ):
            snapshots.create_snapshot("pkg", manager="snapper", log=lambda *a: None)
        self.assertEqual(rr.call_args.kwargs.get("allow_privileged"), True)

    def test_readonly_listing_no_privileged(self):
        with mock.patch("package_purger.snapshots._run_root", return_value=self._rc(1)) as rr:
            snapshots._timeshift_list()
        self.assertNotIn(
            "allow_privileged", {k: v for k, v in rr.call_args.kwargs.items()} if rr.call_args.kwargs else {}
        )
        self.assertEqual(rr.call_args.kwargs.get("allow_privileged", False), False)


if __name__ == "__main__":
    unittest.main()
