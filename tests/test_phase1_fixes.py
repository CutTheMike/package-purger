"""Phase 1 regression tests: correctness & safety (C1-C22 subset).

No distro containers; package-manager output is mocked.
"""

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

from package_purger import appimage, cli, operations, pkgman, purger, scanner, snapshots, trash, journal


def _cp(stdout="", returncode=0, stderr=""):
    return mock.Mock(stdout=stdout, returncode=returncode, stderr=stderr)


class TestC1DuplicatePackageInfo(unittest.TestCase):
    def test_single_definition(self):
        # pyflakes-clean: exactly one `def package_info` in pkgman source.
        src = (ROOT / "package_purger" / "pkgman.py").read_text()
        self.assertEqual(src.count("def package_info("), 1)

    def test_non_pacman_returns_multi_distro_info(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman.shutil, "which", return_value="apt-cache"),
            mock.patch.object(pkgman, "run", return_value=_cp("Package: foo\nProvides: bar\nName-x\n")),
        ):
            info = pkgman.package_info("foo")
        self.assertNotEqual(info, {})
        self.assertEqual(info.get("Name"), "foo")


class TestC2DebianIsInstalled(unittest.TestCase):
    def setUp(self):
        pkgman.clear_is_installed_cache()

    def test_not_installed_is_false(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman, "run", return_value=_cp("not-installed", 0)),
        ):
            self.assertFalse(pkgman.is_installed("foo"))

    def test_half_installed_is_false(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman, "run", return_value=_cp("half-installed", 0)),
        ):
            self.assertFalse(pkgman.is_installed("foo"))

    def test_installed_exact_true(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman, "run", return_value=_cp("installed", 0)),
        ):
            self.assertTrue(pkgman.is_installed("foo"))


class TestC3DebianInstalledPackages(unittest.TestCase):
    def test_status_filter(self):
        out = "a\tinstalled\nb\tnot-installed\nc\tconfig-files\nd\tinstalled\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman, "run", return_value=_cp(out)),
        ):
            pkgs = pkgman.installed_packages()
        self.assertEqual(pkgs, {"a", "d"})


class TestC4ZypperScanRemoved(unittest.TestCase):
    def test_zypp_history_parser(self):
        hist = (
            "# comment\n"
            "2024-01-01 10:00:00|install|foo|1.0|x86_64\n"
            "2024-01-02 10:00:00|remove|bar|1.0|x86_64\n"
            "2024-01-03 10:00:00|remove|baz|2.0|noarch\n"
        )
        with (
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=hist),
        ):
            names = pkgman._zypper_removed_names()
        self.assertEqual(names, ["bar", "baz"])

    def test_zypper_branch_uses_zypp_not_dnf(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="zypper"),
            mock.patch.object(pkgman, "_zypper_removed_names", return_value=["x"]),
        ):
            self.assertEqual(pkgman.removed_package_names(), ["x"])


class TestC5RpmRemovedName(unittest.TestCase):
    def test_extract_rpm_name(self):
        self.assertEqual(pkgman._extract_rpm_name("foo-1.2.3-4.x86_64"), "foo")
        self.assertEqual(pkgman._extract_rpm_name("python3-foo-1.0-1.noarch"), "python3-foo")
        self.assertEqual(pkgman._extract_rpm_name("foo"), "foo")

    def test_removed_applies_extract(self):
        log = "Removed: foo-1.2-3.x86_64\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=log),
        ):
            names = pkgman.removed_package_names()
        self.assertIn("foo", names)
        self.assertNotIn("foo-1.2-3.x86_64", names)


class TestC8CriticalGuard(unittest.TestCase):
    def test_remove_package_refuses_critical(self):
        with mock.patch.object(pkgman, "_pm", return_value="pacman"), mock.patch.object(pkgman, "run") as run:
            ok, msg = pkgman.remove_package("pacman", dry_run=False)
        self.assertFalse(ok)
        self.assertIn("critical", msg.lower())
        run.assert_not_called()

    def test_remove_package_force_system(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="pacman"),
            mock.patch.object(os, "geteuid", return_value=0),
            mock.patch.object(pkgman, "run", return_value=_cp("", 0)),
        ):
            ok, msg = pkgman.remove_package("pacman", dry_run=False, force_system=True)
        self.assertTrue(ok)

    def test_cmd_orphans_routes_through_operations(self):
        args = mock.Mock(dry_run=False, yes=True, force_system=False, trash=False)
        with (
            mock.patch.object(pkgman, "orphans", return_value=["o"]),
            mock.patch.object(operations.flatpak, "unused_runtimes", return_value=[]),
            mock.patch.object(operations, "remove_orphans", return_value=0) as ro,
            mock.patch.object(pkgman, "remove_package") as rp,
        ):
            rc = cli.cmd_orphans(args)
        self.assertEqual(rc, 0)
        ro.assert_called_once()
        rp.assert_not_called()  # no pacman bypass

    def test_orphans_cli_has_force_system_and_trash(self):
        p = cli.build_parser().parse_args(["orphans", "--force-system", "--trash"])
        self.assertTrue(p.force_system)
        self.assertTrue(p.trash)


class TestC9PurgeNamesSymmetry(unittest.TestCase):
    def test_uninstalled_critical_not_blocked(self):
        with (
            mock.patch.object(operations.pacman, "CRITICAL_PACKAGES", {"bash"}),
            mock.patch.object(operations.pacman, "is_installed", return_value=False),
            mock.patch.object(operations.pacman, "orphans", return_value=[]),
            mock.patch.object(operations, "_confirm_force_system", return_value=True),
            mock.patch.object(operations.scanner, "find_leftovers", return_value=[]),
            mock.patch.object(operations.candidates, "candidates_for_removed", return_value=set()),
            mock.patch.object(operations.pacman, "installed_packages", return_value=set()),
            mock.patch.object(operations.pacman, "other_owner", return_value=None),
            mock.patch.object(operations.paths, "all_roots", return_value=[]),
            mock.patch.object(operations.purger, "delete_path", return_value=(True, "ok")),
            mock.patch.object(operations.appimage, "find_appimages", return_value=[]),
            mock.patch.object(operations, "privileged", lambda *_a, **_k: _nullctx()),
        ):
            rc = operations.purge_names(["bash"], dry_run=True, yes=True, log=lambda *_: None)
        self.assertEqual(rc, 0)


class _nullctx:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestC10AppImageTrash(unittest.TestCase):
    def test_cmd_remove_forwards_trash(self):
        args = mock.Mock(
            packages=["Foo.AppImage"],
            dry_run=False,
            yes=True,
            appimage=True,
            snapshot=False,
            no_snapshot=True,
            deep=False,
            trash=True,
            user_only=False,
            remove_orphans=False,
            force_system=False,
            max_results=10,
            max_depth=1,
        )
        with (
            mock.patch.object(appimage, "find_appimages", return_value=[Path("/x/Foo.AppImage")]),
            mock.patch.object(appimage, "purge", return_value=0) as purge,
            mock.patch.object(pkgman, "is_installed", return_value=False),
            mock.patch.object(cli, "_flatpak_installed", return_value=False),
        ):
            cli.cmd_remove(args)
        self.assertTrue(purge.call_args.kwargs.get("trash"))


class TestC11C12C13AppImage(unittest.TestCase):
    def test_protected_opt_len(self):
        self.assertFalse(appimage._protected(Path("/opt/Foo.AppImage")))  # C12
        self.assertTrue(appimage._protected(Path("/opt")))  # root itself

    def test_safe_remove_skipped_not_success(self):
        # C13
        with mock.patch.object(appimage, "_protected", return_value=True):
            self.assertFalse(appimage._safe_remove(Path("/tmp/x"), dry=False))

    def test_freed_snapshot_counts_removed(self):
        from package_purger import paths

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with (
                mock.patch.dict(
                    os.environ,
                    {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share")},
                    clear=False,
                ),
                mock.patch.object(paths, "invoking_home", return_value=home),
            ):
                ai = home / "Foo.AppImage"
                ai.write_bytes(b"#!x")
                ai.chmod(0o755)
                rc = appimage.purge("Foo", dry_run=False, yes=True, trash=False)
                self.assertEqual(rc, 0)
                self.assertFalse(ai.exists())


class TestC16TrashQuarantine(unittest.TestCase):
    def test_quarantine_location_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            qroot = Path(tmp) / "q"
            srcdir = Path(tmp) / "etc-thing"
            srcdir.mkdir()
            target = srcdir / "foo.conf"
            target.write_text("data")
            original = target.read_text()
            with mock.patch.object(trash, "quarantine_root", return_value=qroot):
                ok, _ = trash._move_to_quarantine(target, dry_run=False, op_id="op1")
                self.assertTrue(ok)
                self.assertFalse(target.exists())
                listed = trash.list_quarantine()
                self.assertTrue(listed)
                loc = listed[0]["location"]
                self.assertTrue(Path(loc).exists(), loc)  # actual trashed dest, not opdir
                self.assertNotEqual(Path(loc), qroot / "op1")
                ok, msg = trash.restore_trashed(str(target))
            self.assertTrue(ok, msg)
            self.assertEqual(target.read_text(), original)

    def test_restore_refuses_protected(self):
        ok, msg = trash.restore_trashed("/etc/passwd", replace=True)
        self.assertFalse(ok)


class TestC17SnapshotJournal(unittest.TestCase):
    def test_record_delete_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp}, clear=False):
                journal.append_entry  # noqa
                with mock.patch.object(journal, "journal_path", return_value=Path(tmp) / "j.jsonl"):
                    journal.record_delete(
                        [{"path": "/x", "kind": "file", "size": 1}],
                        dry_run=False,
                        trash=False,
                        packages=["foo"],
                        snapshot={"manager": "snapper", "id": "7", "timestamp": "t"},
                    )
                    entries = journal.read_entries(limit=1)
                snap = entries[0]["snapshot"]
                self.assertEqual(snap["manager"], "snapper")
                self.assertEqual(snap["id"], "7")

    def test_purger_forwards_snapshot(self):
        from package_purger import paths

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            tgt = home / ".config" / "foo"
            tgt.parent.mkdir(parents=True)
            tgt.write_text("x")
            with (
                mock.patch.dict(
                    os.environ,
                    {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share")},
                    clear=False,
                ),
                mock.patch.object(paths, "invoking_home", return_value=home),
                mock.patch.object(purger.pacman, "other_owner", return_value=None),
                mock.patch.object(journal, "journal_path", return_value=home / "j.jsonl"),
            ):
                purger.delete_path(tgt, dry_run=False, snapshot={"manager": "timeshift", "id": "T", "timestamp": "z"})
                entries = journal.read_entries(limit=1)
            self.assertEqual(entries[0]["snapshot"]["id"], "T")

    def test_snapshot_journal_dict(self):
        s = snapshots.Snapshot(manager="snapper", id="3", timestamp="t", config="root")
        d = snapshots.snapshot_journal_dict(s)
        self.assertEqual(d["id"], "3")
        self.assertEqual(d["config"], "root")
        self.assertIsNone(snapshots.snapshot_journal_dict(None))


class TestC22FlatpakApp(unittest.TestCase):
    def setUp(self):
        operations.clear_flatpak_cache()

    def test_flatpak_info_app(self):
        cp = _cp("app/org.example.App/x86_64/stable\n", 0)
        with mock.patch.object(operations.subprocess, "run", return_value=cp) as run:
            self.assertTrue(operations._flatpak_installed("org.example.App"))
        self.assertEqual(run.call_args.args[0], ["flatpak", "info", "--show-ref", "org.example.App"])
        self.assertNotIn("--app", run.call_args.args[0])

    def test_flatpak_info_rejects_runtime(self):
        cp = _cp("runtime/org.freedesktop.Platform/x86_64/50\n", 0)
        with mock.patch.object(operations.subprocess, "run", return_value=cp):
            self.assertFalse(operations._flatpak_installed("org.freedesktop.Platform/x86_64/50"))


class TestC21InstalledMultiDistro(unittest.TestCase):
    def test_apt_details(self):
        out = "a\t1.0\tinstalled\nb\t2.0\tnot-installed\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman, "run", return_value=_cp(out)),
        ):
            details = pkgman.installed_details()
        names = {d["name"] for d in details}
        self.assertIn("a", names)
        self.assertNotIn("b", names)


class TestScannerSingleInstalled(unittest.TestCase):
    def test_scan_removed_calls_installed_once(self):
        with (
            mock.patch.object(scanner.pacman, "installed_packages", return_value=set()) as ip,
            mock.patch.object(scanner.pacman, "removed_package_names", return_value=[]),
            mock.patch.object(scanner.pacman, "orphans", return_value=[]),
            mock.patch.object(scanner.paths, "all_roots", return_value=[]),
        ):
            scanner.scan_removed()
        self.assertEqual(ip.call_count, 1)


if __name__ == "__main__":
    unittest.main()
