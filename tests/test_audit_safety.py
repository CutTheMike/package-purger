"""Regression tests for destructive confirmation gates and restore safety."""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import cli, operations, trash


class OperationsConfirmationTests(unittest.TestCase):
    def test_remove_packages_does_not_purge_appimage_before_confirm(self):
        with (
            mock.patch.object(operations.pacman, "is_installed", return_value=False),
            mock.patch.object(operations, "_flatpak_installed", return_value=False),
            mock.patch.object(operations.appimage, "find_appimages", return_value=["x"]),
            mock.patch.object(operations.appimage, "purge", return_value=0) as purge,
        ):
            rc = operations.remove_packages(
                ["x"],
                dry_run=False,
                yes=False,
                confirm=lambda _: False,
                log=lambda *_: None,
            )
        self.assertEqual(rc, 1)
        purge.assert_not_called()

    def test_purge_names_does_not_purge_appimage_before_confirm(self):
        with (
            mock.patch.object(operations.pacman, "is_installed", return_value=False),
            mock.patch.object(operations, "_flatpak_installed", return_value=False),
            mock.patch.object(operations.appimage, "find_appimages", return_value=["x"]),
            mock.patch.object(operations.appimage, "purge", return_value=0) as purge,
        ):
            rc = operations.purge_names(
                ["x"],
                dry_run=False,
                yes=False,
                confirm=lambda _: False,
                log=lambda *_: None,
            )
        self.assertEqual(rc, 1)
        purge.assert_not_called()

    def test_interactive_remove_packages_runs_orphan_and_unused_cleanup(self):
        with (
            mock.patch.object(operations.pacman, "is_installed", side_effect=lambda name: name == "demo"),
            mock.patch.object(operations.pacman, "CRITICAL_PACKAGES", set()),
            mock.patch.object(operations.pacman, "remove_package", return_value=(True, "removed")) as remove,
            mock.patch.object(operations.pacman, "orphans", return_value=["orphan"]),
            mock.patch.object(operations.pacman, "installed_packages", return_value=set()),
            mock.patch.object(operations.pacman, "other_owner", return_value=None),
            mock.patch.object(operations, "_flatpak_installed", return_value=False),
            mock.patch.object(operations.appimage, "find_appimages", return_value=[]),
            mock.patch.object(operations.flatpak, "unused_runtimes", return_value=["org.example.Runtime"]),
            mock.patch.object(operations.flatpak, "uninstall_unused", return_value=(True, "removed")) as unused,
            mock.patch.object(operations.journal, "record_package_removal"),
            mock.patch.object(operations, "privileged", lambda *_a, **_k: contextlib.nullcontext()),
        ):
            rc = operations.remove_packages(
                ["demo"],
                dry_run=False,
                yes=False,
                remove_orphans=True,
                confirm=lambda _: True,
                log=lambda *_: None,
                leftover_paths=[],
            )
        self.assertEqual(rc, 0)
        self.assertEqual([call.args[0] for call in remove.call_args_list], ["demo", "orphan"])
        unused.assert_called_once_with(False)


class CliConfirmationTests(unittest.TestCase):
    def _remove_args(self, *, appimage_flag: bool):
        return mock.Mock(
            packages=["Foo"],
            dry_run=False,
            yes=False,
            appimage=appimage_flag,
            snapshot=False,
            no_snapshot=True,
            deep=False,
            trash=False,
            user_only=False,
            remove_orphans=False,
            force_system=False,
            max_results=10,
            max_depth=1,
        )

    def _purge_args(self, *, appimage_flag: bool):
        return mock.Mock(
            names=["Foo"],
            dry_run=False,
            yes=False,
            appimage=appimage_flag,
            snapshot=False,
            no_snapshot=True,
            deep=False,
            trash=False,
            user_only=False,
            force_system=False,
            max_results=10,
            max_depth=1,
        )

    def test_remove_explicit_appimage_confirms_before_purge(self):
        args = self._remove_args(appimage_flag=True)
        with (
            mock.patch.object(cli.sys.stdin, "isatty", return_value=True),
            mock.patch("builtins.input", return_value="n") as prompt,
            mock.patch.object(cli.appimage, "find_appimages", return_value=[Path("/x/Foo.AppImage")]),
            mock.patch.object(cli.appimage, "purge", return_value=0) as purge,
        ):
            rc = cli.cmd_remove(args)
        self.assertEqual(rc, 0)
        prompt.assert_called_once()
        purge.assert_not_called()

    def test_purge_explicit_appimage_confirms_before_purge(self):
        args = self._purge_args(appimage_flag=True)
        with (
            mock.patch.object(cli.sys.stdin, "isatty", return_value=True),
            mock.patch("builtins.input", return_value="n") as prompt,
            mock.patch.object(cli.appimage, "find_appimages", return_value=[Path("/x/Foo.AppImage")]),
            mock.patch.object(cli.appimage, "purge", return_value=0) as purge,
        ):
            rc = cli.cmd_purge(args)
        self.assertEqual(rc, 0)
        prompt.assert_called_once()
        purge.assert_not_called()

    def test_declined_detected_appimage_is_not_purged_as_package(self):
        args = self._remove_args(appimage_flag=False)
        with (
            mock.patch.object(cli.sys.stdin, "isatty", return_value=True),
            mock.patch("builtins.input", return_value="n"),
            mock.patch.object(cli.pacman, "is_installed", return_value=False),
            mock.patch.object(cli, "_flatpak_installed", return_value=False),
            mock.patch.object(cli.appimage, "find_appimages", return_value=[Path("/x/Foo.AppImage")]),
            mock.patch.object(cli.appimage, "purge", return_value=0) as purge,
            mock.patch.object(cli.operations, "remove_packages", return_value=0) as remove,
        ):
            rc = cli.cmd_remove(args)
        self.assertEqual(rc, 0)
        purge.assert_not_called()
        remove.assert_not_called()

    def test_orphans_decline_unused_flatpak_cleanup(self):
        args = mock.Mock(dry_run=False, yes=False, force_system=False, trash=False, snapshot=False, no_snapshot=True)
        with (
            mock.patch.object(cli.pacman, "orphans", return_value=[]),
            mock.patch.object(operations.flatpak, "unused_runtimes", return_value=["org.example.Runtime"]),
            mock.patch.object(cli.sys.stdin, "isatty", return_value=True),
            mock.patch.object(cli, "confirm", return_value=False) as confirm,
            mock.patch.object(operations.flatpak, "uninstall_unused", return_value=(True, "removed")) as unused,
        ):
            rc = cli.cmd_orphans(args)
        self.assertEqual(rc, 0)
        confirm.assert_called_once()
        unused.assert_not_called()

    def test_orphans_confirm_unused_flatpak_cleanup(self):
        args = mock.Mock(dry_run=False, yes=False, force_system=False, trash=False, snapshot=False, no_snapshot=True)
        with (
            mock.patch.object(cli.pacman, "orphans", return_value=[]),
            mock.patch.object(operations.flatpak, "unused_runtimes", return_value=["org.example.Runtime"]),
            mock.patch.object(cli.sys.stdin, "isatty", return_value=True),
            mock.patch.object(cli, "confirm", return_value=True) as confirm,
            mock.patch.object(operations.flatpak, "uninstall_unused", return_value=(True, "removed")) as unused,
        ):
            rc = cli.cmd_orphans(args)
        self.assertEqual(rc, 0)
        confirm.assert_called_once()
        unused.assert_called_once_with(dry_run=False)


class TrashRestoreSafetyTests(unittest.TestCase):
    def _home(self):
        tmp = tempfile.TemporaryDirectory(prefix="pp-audit-")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / "home"
        home.mkdir()
        patcher = mock.patch.dict(
            os.environ,
            {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share")},
            clear=False,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return Path(tmp.name), home

    def test_forged_user_trash_target_outside_allowed_roots_refused(self):
        tmp, home = self._home()
        target = tmp / "outside" / "evil.txt"
        files = home / ".local" / "share" / "Trash" / "files"
        info = home / ".local" / "share" / "Trash" / "info"
        files.mkdir(parents=True)
        info.mkdir(parents=True)
        (files / "evil.txt").write_text("DATA")
        (info / "evil.txt.trashinfo").write_text(
            f"[Trash Info]\nPath={trash.quote(str(target), safe='/')}\nDeletionDate=2026-01-01T00:00:00\n"
        )
        ok, msg = trash.restore_trashed(str(target))
        self.assertFalse(ok, msg)
        self.assertIn("refused", msg)
        self.assertFalse(target.exists())

    def test_backup_failure_aborts_replace_restore(self):
        _tmp, home = self._home()
        src = home / ".config" / "x"
        src.parent.mkdir(parents=True)
        src.write_text("orig")
        ok, msg = trash.move_one(src)
        self.assertTrue(ok, msg)
        src.write_text("new occupant")
        with mock.patch.object(trash, "_copy_safe", side_effect=OSError("disk full")):
            ok, msg = trash.restore_trashed(str(src), replace=True)
        self.assertFalse(ok)
        self.assertIn("backup failed", msg)
        self.assertEqual(src.read_text(), "new occupant")

    def test_privileged_query_has_timeout(self):
        cp = mock.Mock(returncode=0, stdout="ok", stderr="")
        with mock.patch("subprocess.run", return_value=cp) as run:
            self.assertEqual(trash._run_privileged_out(["true"]), "ok")
        self.assertEqual(run.call_args.kwargs.get("timeout"), 15)

    def test_privileged_query_timeout_returns_empty(self):
        with mock.patch(
            "subprocess.run", side_effect=subprocess.TimeoutExpired(["true"], 15)
        ):
            self.assertEqual(trash._run_privileged_out(["true"]), "")


if __name__ == "__main__":
    unittest.main()


class GuiRecoveryTrashTests(unittest.TestCase):
    def _home(self):
        tmp = tempfile.TemporaryDirectory(prefix="pp-audit-gui-")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / "home"
        home.mkdir()
        patcher = mock.patch.dict(
            os.environ,
            {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share")},
            clear=False,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return home

    def test_restore_entry_uses_journaled_trash_location(self):
        from package_purger.gui.tabs.recovery import RecoveryTabMixin

        home = self._home()
        src = home / ".config" / "dup"
        src.parent.mkdir(parents=True)
        src.write_text("first")
        self.assertTrue(trash.move_one(src)[0])
        src.write_text("second")
        self.assertTrue(trash.move_one(src)[0])
        entries = [e for e in trash.list_user_trash() if e["original"] == str(src)]
        self.assertEqual(len(entries), 2)
        target = next(e for e in entries if Path(e["location"]).read_text() == "second")
        entry = {
            "mode": "trash",
            "paths": [{"path": str(src)}],
            "trash": {"location": target["location"], "kind": target["kind"]},
        }
        class DummyRecovery(RecoveryTabMixin):
            def __init__(self):
                self._recovery_paths_by_key = {}
                self._recovery_path_store = None

            def _append(self, *_args):
                pass

            def _toast(self, *_args):
                pass

        fake = DummyRecovery()
        with (
            mock.patch("package_purger.journal.record_restore"),
            mock.patch(
                "package_purger.gui.app_config.gui_settings",
                return_value={"restore_overwrite": "always", "restore_system_paths": True},
            ),
        ):
            fake._restore_entry(entry, paths=[str(src)])
        self.assertTrue(src.exists())
        self.assertEqual(src.read_text(), "second")


class OwnerCacheTests(unittest.TestCase):
    def tearDown(self):
        from package_purger import pkgman

        pkgman.clear_owner_cache()

    def test_apk_prefetch_populates_owner_cache(self):
        from package_purger import pkgman

        pkgman.clear_owner_cache()
        cp = mock.Mock(returncode=0, stdout="/usr/bin/foo: owned by foo-pkg")
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(pkgman, "run", return_value=cp) as run,
        ):
            pkgman.prefetch_owner_cache(["/usr/bin/foo"])
            self.assertEqual(pkgman.other_owner("/usr/bin/foo"), "foo-pkg")
        run.assert_called_once()
