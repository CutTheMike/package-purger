"""Phase 2 GUI/operations tests: shared delete path, trash, snapshots, limits."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import operations, purger, snapshots, trash

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger import gui
    from package_purger.gui import PackagePurgerWindow
    from gi.repository import Adw

    GUI_AVAILABLE = True
except (Exception, SystemExit) as _exc:
    try:
        import gi  # noqa: F401
        from package_purger.runtime_guard import check_runtime

        if not check_runtime()[0]:
            raise ImportError("unsupported GUI runtime")
    except Exception:
        GUI_AVAILABLE = False
    else:
        raise RuntimeError(
            'gi is importable but the GUI import failed; ignoring this would silently '
            'skip GUI tests (B9 strict mode) ' + repr(_exc)
        ) from _exc



class TrashHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-trash-")
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        (self.home / ".config").mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            },
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    @property
    def files(self) -> Path:
        return self.home / ".local" / "share" / "Trash" / "files"

    @property
    def info(self) -> Path:
        return self.home / ".local" / "share" / "Trash" / "info"


class TrashTests(TrashHome):
    def test_move_creates_files_and_trashinfo(self):
        src = self.home / ".config" / "old-app"
        src.mkdir(parents=True)
        (src / "data").write_text("x")
        ok, msg = trash.move_one(src)
        self.assertTrue(ok, msg)
        self.assertFalse(src.exists())
        self.assertTrue((self.files / "old-app" / "data").exists())
        info = (self.info / "old-app.trashinfo").read_text()
        self.assertIn(f"Path={quote(str(src), safe='/')}", info)
        self.assertIn("DeletionDate=", info)

    def test_name_collision_keeps_both_entries(self):
        first = self.home / ".config" / "one" / "report.txt"
        second = self.home / ".config" / "two" / "report.txt"
        first.parent.mkdir(parents=True)
        second.parent.mkdir(parents=True)
        first.write_text("one")
        second.write_text("two")
        self.assertTrue(trash.move_one(first)[0])
        self.assertTrue(trash.move_one(second)[0])
        self.assertEqual((self.files / "report.txt").read_text(), "one")
        self.assertEqual((self.files / "report.txt.1").read_text(), "two")
        self.assertTrue((self.info / "report.txt.1.trashinfo").exists())

    def test_symlink_moves_as_link(self):
        target = self.home / ".config" / "target"
        target.write_text("keep")
        link = self.home / ".config" / "link"
        link.symlink_to(target)
        ok, msg = trash.move_one(link)
        self.assertTrue(ok, msg)
        moved = self.files / "link"
        self.assertTrue(moved.is_symlink())
        self.assertEqual(os.readlink(moved), str(target))
        self.assertTrue(target.exists())

    def test_dry_run_changes_nothing(self):
        src = self.home / ".config" / "dry"
        src.write_text("x")
        ok, msg = trash.move_one(src, dry_run=True)
        self.assertTrue(ok)
        self.assertIn("dry-run", msg)
        self.assertTrue(src.exists())
        self.assertFalse(self.files.exists())

    def test_cross_device_copy_is_fsynced(self):
        src = self.home / ".config" / "data"
        src.mkdir(parents=True)
        (src / "file").write_text("x")
        dst = self.home / "copy"
        with mock.patch("package_purger.trash.os.fsync") as fsync:
            trash._copy(src, dst)
        self.assertTrue((dst / "file").exists())
        self.assertGreaterEqual(fsync.call_count, 2)  # file plus directory

    def test_protected_path_is_refused(self):
        ok, msg = trash.move_one(Path("/etc/passwd"))
        self.assertFalse(ok)
        self.assertIn("refused", msg)

    def test_other_filesystem_uses_topdir_trash(self):
        top = Path(self._tmp.name) / "mnt"
        uid_dir = top / ".Trash" / str(os.getuid())
        (uid_dir / "files").mkdir(parents=True)
        (uid_dir / "info").mkdir(parents=True)
        src = self.home / ".config" / "foreign.txt"
        src.write_text("x")
        with (
            mock.patch("package_purger.trash._same_device", return_value=False),
            mock.patch("package_purger.trash._mount_topdir", return_value=top),
        ):
            ok, msg = trash.move_one(src)
        self.assertTrue(ok, msg)
        self.assertTrue((uid_dir / "files" / "foreign.txt").exists())

    def test_other_filesystem_without_topdir_uses_quarantine(self):
        src = self.home / ".config" / "foreign.txt"
        src.write_text("x")
        with (
            mock.patch("package_purger.trash._same_device", return_value=False),
            mock.patch("package_purger.trash._trash_dirs", return_value=None),
            mock.patch(
                "package_purger.trash._move_to_quarantine", return_value=(True, "moved to quarantine")
            ) as quarantine,
        ):
            ok, msg = trash.move_one(src)
        self.assertTrue(ok, msg)
        quarantine.assert_called_once()
        self.assertTrue(src.exists())


class StopBetweenTransactionsTests(unittest.TestCase):
    def test_stop_waits_for_current_package_removal(self):
        stop = threading.Event()
        calls = []

        def remove(pkg, dry, remove_orphans=True, force_system=False):
            calls.append(pkg)
            stop.set()
            return True, "removed"

        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=True),
            mock.patch("package_purger.operations.pacman.remove_package", side_effect=remove),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.pacman.other_owner", return_value=None),
        ):
            rc = operations.remove_packages(
                ["first", "second"], yes=True, should_stop=stop.is_set, leftover_paths=[], log=lambda *_: None
            )
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["first"])


class PurgerTrashTests(TrashHome):
    def test_delete_path_trash_uses_trash(self):
        src = self.home / ".config" / "trashed"
        src.write_text("x")
        ok, msg = purger.delete_path(src, dry_run=False, trash=True)
        self.assertTrue(ok, msg)
        self.assertFalse(src.exists())
        self.assertTrue((self.files / "trashed").exists())

    def test_operations_delete_paths_reports_trash(self):
        src = self.home / ".config" / "trashed"
        src.write_text("x")
        lines = []
        rc = operations.delete_paths([src], trash=True, yes=True, log=lines.append)
        self.assertEqual(rc, 0)
        self.assertFalse(src.exists())
        self.assertTrue(any("Moved to trash" in line for line in lines))

    def test_delete_paths_dry_run_reports_each_size(self):
        src = self.home / ".config" / "sized"
        src.write_text("x" * 100)
        lines = []
        rc = operations.delete_paths([src], dry_run=True, yes=True, log=lines.append)
        self.assertEqual(rc, 0)
        self.assertTrue(any("100 B" in line for line in lines))
        self.assertTrue(any("Total estimated space" in line for line in lines))
        self.assertTrue(src.exists())


class SnapshotSudoTests(unittest.TestCase):
    def test_snapshot_uses_askpass_prefix(self):
        with mock.patch("package_purger.snapshots.sudo_prefix", return_value=["sudo", "-A"]):
            self.assertEqual(snapshots._sudo(["true"]), ["sudo", "-A", "true"])


class CLITrashFlagTests(unittest.TestCase):
    def test_remove_accepts_trash_and_limits(self):
        from package_purger.cli import build_parser

        args = build_parser().parse_args(["remove", "firefox", "--trash", "--max-results", "5", "--max-depth", "2"])
        self.assertTrue(args.trash)
        self.assertEqual(args.max_results, 5)
        self.assertEqual(args.max_depth, 2)

    def test_purge_accepts_permanent(self):
        from package_purger.cli import build_parser, _trash_mode

        args = build_parser().parse_args(["purge", "firefox", "--permanent"])
        self.assertTrue(args.permanent)
        self.assertFalse(_trash_mode(args), "--permanent opts out of trash mode")

    def test_default_is_trash_and_explicit_trash_opts_in(self):
        from package_purger.cli import build_parser, _trash_mode

        bare = build_parser().parse_args(["remove", "firefox"])
        self.assertTrue(_trash_mode(bare), "trash is the default for mutating commands")
        with_flag = build_parser().parse_args(["remove", "firefox", "--trash"])
        self.assertTrue(_trash_mode(with_flag))


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class PurgeDeleteRoutingTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_dead_desktop_option_adds_dead_desktop_rows(self):
        self.window.leftovers_dead_desktop.set_active(True)
        self.window.leftovers_orphans.set_active(False)
        idle_calls = []
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.GLib.idle_add", lambda *args: idle_calls.append(args)),
            mock.patch("package_purger.gui.scanner.scan_removed", return_value={}),
            mock.patch("package_purger.gui.scanner.scan_removed_appimages", return_value={}),
            mock.patch(
                "package_purger.gui.scanner.scan_dead_desktop_files", return_value=[Path("/tmp/dead.desktop")]
            ) as scan_dead,
        ):
            self.window._start_leftovers_scan()
            launch.call_args[0][0]()

        scan_dead.assert_called_once()
        self.assertEqual(
            idle_calls[-1][1],
            [
                ("dead-desktop", "Dead", "/tmp/dead.desktop"),
            ],
        )

    def test_desktop_entries_use_desktop_name_and_marker(self):
        with (
            mock.patch("package_purger.gui.pacman.other_owner", return_value=None),
            mock.patch("package_purger.gui.paths.size_label", return_value="0 B"),
        ):
            self.window._leftovers_populate([("dead-desktop", "Dead", "/tmp/qemu.desktop")])

        self.assertEqual(self.window.leftovers_store.get_item(0).source, "qemu (.desktop)")

    def test_append_does_not_toast_ordinary_operation_output(self):
        with mock.patch.object(self.window, "_toast") as toast:
            self.window._append_main("remove firefox: removed\n")
            self.window._append_main("Snapshot created.\n")
            self.window._append_main("[exit 0]\n")
            self.window._append_main("Total freed space: 1.5 GiB\n")
        toast.assert_not_called()

    def test_append_still_toasts_errors(self):
        with mock.patch.object(self.window, "_on_error") as on_error:
            self.window._append_main("ERROR: permission denied\n")
        on_error.assert_called_once_with("ERROR: permission denied")

    def test_purge_complete_message_uses_compact_mib_space(self):
        self.window._append_main("Total freed space: 1.5 GiB\n")
        self.assertEqual(self.window._purge_complete_message(), "Purge complete - 1536.0 MiB freed")
        self.window._append_main("Moved to trash: 0 B\n")
        self.assertEqual(self.window._purge_complete_message(), "Purge complete - 0.0 MiB moved to trash")

    def test_purge_clear_deleted_emits_one_compact_completion_toast(self):
        self.window._purge_space_summary = "42.7 MiB freed"
        with (
            mock.patch("package_purger.gui.app_config.gui_settings", return_value={"auto_refresh_after_delete": True}),
            mock.patch.object(self.window, "_toast") as toast,
            mock.patch.object(self.window, "_notify_finished") as notify,
        ):
            self.window._purge_clear_deleted(["firefox"])
        toast.assert_called_once_with("Purge complete - 42.7 MiB freed")
        notify.assert_called_once_with("Purge complete - 42.7 MiB freed")

    def test_purge_clear_deleted_removes_generated_source_rows(self):
        installed = gui.InstalledRowItem()
        installed.name = "firefox"
        self.window.installed_store.append(installed)
        installed_keep = gui.InstalledRowItem()
        installed_keep.name = "thunderbird"
        self.window.installed_store.append(installed_keep)

        appimage = gui.AppImageRowItem()
        appimage.name = "Foo.AppImage"
        appimage.path = "/tmp/Foo.AppImage"
        appimage.source_path = "/tmp/Foo.AppImage"
        self.window.appimage_store.append(appimage)
        appimage_keep = gui.AppImageRowItem()
        appimage_keep.name = "Bar.AppImage"
        appimage_keep.path = "/tmp/Bar.AppImage"
        appimage_keep.source_path = "/tmp/Bar.AppImage"
        self.window.appimage_store.append(appimage_keep)

        leftover = gui.LeftoverRowItem()
        leftover.path = "/tmp/leftover"
        leftover.kind = "package"
        self.window.leftovers_store.append(leftover)
        leftover_keep = gui.LeftoverRowItem()
        leftover_keep.path = "/tmp/keep"
        leftover_keep.kind = "package"
        self.window.leftovers_store.append(leftover_keep)

        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"auto_refresh_after_delete": True}):
            self.window._purge_clear_deleted(["firefox", "Foo", "/tmp/leftover"])

        self.assertEqual(
            [self.window.installed_store.get_item(i).name for i in range(self.window.installed_store.get_n_items())],
            ["thunderbird"],
        )
        self.assertEqual(
            [self.window.appimage_store.get_item(i).name for i in range(self.window.appimage_store.get_n_items())],
            ["Bar.AppImage"],
        )
        self.assertEqual(
            [self.window.leftovers_store.get_item(i).path for i in range(self.window.leftovers_store.get_n_items())],
            ["/tmp/keep"],
        )

    def test_gui_has_no_direct_destructive_calls(self):
        gui_dir = Path(gui.__file__).resolve().parent
        source = "\n".join(path.read_text() for path in sorted(gui_dir.rglob("*.py")))
        self.assertNotIn("pacman.remove_package(", source)
        self.assertNotIn("purger.delete_many(", source)
        self.assertNotIn("purger.delete_path(", source)
        self.assertNotIn('"flatpak", "uninstall"', source)

    def test_delete_routes_through_operations(self):
        opts = self.window._purge_options()
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_purge_clear_deleted"),
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.GLib.idle_add"),
            mock.patch("package_purger.gui.operations.remove_packages", return_value=0) as remove,
        ):
            self.window._start_purge_delete(["firefox"], [Path("/tmp/leftover")], opts, None, False)
            launch.call_args[0][0]()
        kwargs = remove.call_args.kwargs
        self.assertEqual(kwargs["leftover_paths"], [Path("/tmp/leftover")])
        self.assertTrue(kwargs["trash"])
        self.assertTrue(kwargs["yes"])
        self.assertTrue(callable(kwargs["should_stop"]))
        self.assertEqual(kwargs["max_results"], 200)

    def test_leftovers_only_use_delete_paths(self):
        opts = self.window._purge_options()
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_purge_clear_deleted"),
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.GLib.idle_add"),
            mock.patch("package_purger.gui.operations.delete_paths", return_value=0) as delete,
        ):
            self.window._start_purge_delete([], [Path("/tmp/leftover")], opts, None, False)
            launch.call_args[0][0]()
        self.assertTrue(delete.call_args.kwargs["trash"])
        self.assertTrue(delete.call_args.kwargs["yes"])

    def test_trash_only_skips_snapshot_prompt(self):
        self.window._purge_populate([], ["/tmp/leftover"])
        self.window.purge_store.get_item(0).selected = True
        self.window.purge_dry.set_active(False)
        self.window.purge_trash.set_active(True)
        with (
            mock.patch.object(self.window, "_snapshot_choice") as choice,
            mock.patch.object(self.window, "_confirm_delete") as confirm,
        ):
            self.window._on_purge_delete_selected()
        choice.assert_not_called()
        confirm.assert_called_once()
        self.assertFalse(confirm.call_args.kwargs["snapshot"])

    def test_snapshot_switch_on_snapshots_first(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["firefox"], [])
        self.window.purge_dry.set_active(False)
        self.window.purge_snapshot.set_active(True)
        with (
            mock.patch.object(self.window, "_snapshot_capable", return_value=True),
            mock.patch.object(self.window, "_snapshot_choice") as choice,
            mock.patch.object(self.window, "_confirm_delete") as confirm,
        ):
            self.window._on_purge_delete_selected()
        choice.assert_not_called()
        self.assertTrue(confirm.call_args.kwargs["snapshot"])

    def test_snapshot_switch_off_offers_three_way(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["firefox"], [])
        self.window.purge_dry.set_active(False)
        self.window.purge_snapshot.set_active(False)
        with mock.patch.object(self.window, "_snapshot_choice") as choice:
            self.window._on_purge_delete_selected()
        choice.assert_called_once()

    def test_dry_run_skips_prompts(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["firefox"], ["/tmp/leftover"])
        self.window.purge_dry.set_active(True)
        with (
            mock.patch.object(self.window, "_start_purge_delete") as start,
            mock.patch.object(self.window, "_snapshot_choice") as choice,
            mock.patch.object(self.window, "_confirm") as confirm,
        ):
            self.window._on_purge_delete_selected()
        start.assert_called_once()
        self.assertFalse(start.call_args.kwargs["snapshot"])
        choice.assert_not_called()
        confirm.assert_not_called()

    def test_snapshot_failure_aborts_delete(self):
        opts = self.window._purge_options()
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append") as append,
            mock.patch.object(self.window, "_purge_clear_deleted"),
            mock.patch("package_purger.gui.GLib.idle_add"),
            mock.patch("package_purger.gui.snapshots.create_snapshot", return_value=False),
            mock.patch("package_purger.gui.operations.remove_packages") as remove,
        ):
            self.window._start_purge_delete(["firefox"], [], opts, None, True)
            launch.call_args[0][0]()
        remove.assert_not_called()
        append.assert_any_call("Snapshot failed; nothing deleted.\n")

    def test_snapshot_success_then_delete(self):
        opts = self.window._purge_options()
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
            mock.patch.object(self.window, "_purge_clear_deleted"),
            mock.patch("package_purger.gui.GLib.idle_add"),
            mock.patch("package_purger.gui.snapshots.create_snapshot", return_value=True),
            mock.patch("package_purger.gui.operations.remove_packages", return_value=0) as remove,
        ):
            self.window._start_purge_delete(["firefox"], [], opts, None, True)
            launch.call_args[0][0]()
        remove.assert_called_once()

    def test_scan_uses_settings_limits(self):
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.app_config.gui_settings", return_value={"max_results": 7, "max_depth": 2}),
            mock.patch("package_purger.gui.GLib.idle_add"),
            mock.patch("package_purger.gui.pacman.is_installed", return_value=True),
            mock.patch("package_purger.gui.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.gui.candidates.candidates_for_package", return_value={"firefox"}),
            mock.patch("package_purger.gui.scanner.find_leftovers", return_value=[]) as find,
        ):
            self.window._start_purge_scan(["firefox"])
            launch.call_args[0][0]()
        self.assertEqual(find.call_args.kwargs["max_results"], 7)
        self.assertEqual(find.call_args.kwargs["max_depth"], 2)

    def test_truncated_status_is_reported(self):
        self.window._purge_populate([], ["/tmp/leftover"], False, True)
        self.assertIn("limit reached", self.window.purge_status.get_text())


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class DialogWiringTests(unittest.TestCase):
    """Exercise the real Adw dialogs without a pointer or Broadway."""

    def setUp(self):
        self.window = PackagePurgerWindow()

    def _capture(self, method, *args):
        real_cls = Adw.AlertDialog
        created = []

        class FakeAlertDialog(real_cls):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                created.append(self)

        with (
            mock.patch("package_purger.gui.Adw.AlertDialog", FakeAlertDialog),
            mock.patch.object(Adw.AlertDialog, "present"),
        ):
            method(*args)
        return created

    def test_snapshot_choice_defaults_to_cancel(self):
        seen = []
        dialogs = self._capture(self.window._snapshot_choice, seen.append)
        self.assertEqual(dialogs[0].get_default_response(), "cancel")
        dialogs[0].emit("response", "cancel")
        self.assertEqual(seen, ["cancel"])

    def test_snapshot_choice_snapshot_response(self):
        seen = []
        dialogs = self._capture(self.window._snapshot_choice, seen.append)
        dialogs[0].emit("response", "snapshot")
        self.assertEqual(seen, ["snapshot"])

    def test_snapshot_failed_only_deletes_on_delete(self):
        called = []
        dialogs = self._capture(self.window._snapshot_failed, lambda: called.append(True))
        # Safe default snapshot_failure_policy=abort: no dialog, no deletion.
        self.assertEqual(dialogs, [])
        self.assertEqual(called, [])

    def test_confirm_defaults_to_cancel(self):
        seen = []
        dialogs = self._capture(self.window._confirm, "Delete?", seen.append)
        self.assertEqual(dialogs[0].get_default_response(), "cancel")
        dialogs[0].emit("response", "cancel")
        self.assertEqual(seen, [False])


if __name__ == "__main__":
    unittest.main()
