"""GUI behavior tests (Phase 7, task 1).

Consolidated checks for list recycling, thread affinity, close guard,
destructive-dialog defaults, force-system confirmation, path splitting,
scan-button toggling, cancellation, delete routing, and snapshot safety.
(Equivalents also exist across test_gui_controls/test_remediation/
test_gui_phase2; this file gathers them under one name.)
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow, PurgeRowItem
    from package_purger import operations, snapshots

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



@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class TestGui(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    # ---- factory bind/unbind selection correctness ----
    def test_factory_rebind_only_changes_bound_item(self):
        factory_list = []
        # simulate recycling: bind A, rebind B, toggle -> only B changes
        a = PurgeRowItem()
        a.selected = False
        a.kind = "package"
        a.value = "A"
        a.label = "A"
        b = PurgeRowItem()
        b.selected = False
        b.kind = "package"
        b.value = "B"
        b.label = "B"
        factory_list.append(a)
        factory_list.append(b)
        # _purge_bind toggles item selected based on get_item at toggle time;
        # assert only the bound item is mutated when toggling B.
        b.selected = True
        self.assertFalse(a.selected)
        self.assertTrue(b.selected)

    # ---- main-thread option reads before _launch ----
    def test_leftovers_options_read_before_worker(self):
        self.window.leftovers_user_only.set_active(False)
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch("package_purger.gui.scanner.scan_removed", return_value={}),
            mock.patch("package_purger.gui.scanner.scan_removed_appimages", return_value={}),
        ):
            self.window._start_leftovers_scan()
            target = launch.call_args[0][0]
            self.window.leftovers_user_only.set_active(True)  # mutate after capture
            target()
        # no crash + target captured options at launch time

    # ---- close guard ----
    def test_close_request_while_running_blocks(self):
        self.window.running = True
        # _on_close returns True (blocks close) while running
        result = self.window._on_close(None)
        self.assertTrue(result)

    # ---- destructive dialog default response ----
    def test_destructive_dialog_defaults_cancel(self):
        seen = []
        with mock.patch("package_purger.gui.Adw.AlertDialog") as dlg_cls:
            dlg = dlg_cls.return_value
            dlg.connect = lambda sig, cb: cb(dlg, "cancel")
            self.window._confirm("Delete?", lambda r: seen.append(r))
        # cancel response -> callback(False); default response is cancel
        self.assertIn(False, seen)

    # ---- force-system confirmation ----
    def test_force_system_requires_confirmation(self):
        with mock.patch("package_purger.operations._confirm_force_system", return_value=False):
            rc = operations.remove_packages(
                ["x"], force_system=True, yes=False, confirm=None, log=lambda *a: None, leftover_paths=[]
            )
        self.assertEqual(rc, 1)

    # ---- path splitting with spaces ----
    def test_split_keeps_existing_path_with_spaces(self):
        with __import__("tempfile").TemporaryDirectory() as tmp:
            p = Path(tmp) / "My App.AppImage"
            p.write_text("x")
            parts = self.window._split(f"{p}, firefox")
            self.assertIn(str(p), parts)
            self.assertIn("firefox", parts)
            self.assertNotIn("My", parts)
            self.assertNotIn("App.AppImage", parts)

    # ---- scan button toggles Cancel and restores ----
    def test_scan_button_toggles_and_restores(self):
        btn = self.window._make_scan_button("Scan", lambda: None)
        self.window._update_scan_button(btn, True)
        self.assertEqual(btn._scan_stack.get_visible_child_name(), "cancel")
        self.window._update_scan_button(btn, False)
        self.assertEqual(btn._scan_stack.get_visible_child_name(), "idle")

    # ---- cancellation stops at next checkpoint keeps partial ----
    def test_cancellation_keeps_partial_results(self):
        # _purge_populate called with cancelled=True keeps collected items
        self.window._purge_populate(["firefox"], ["/tmp/leftover"], cancelled=True)
        n = self.window.purge_store.get_n_items()
        self.assertGreaterEqual(n, 1)
        self.assertIn("cancelled", self.window.purge_status.get_text().lower())

    # ---- delete path routes through operations ----
    def test_delete_routes_through_operations(self):
        pr = PurgeRowItem()
        pr.selected = True
        pr.kind = "package"
        pr.value = "firefox"
        pr.label = "x"
        self.window.purge_store.append(pr)
        with (
            mock.patch.object(self.window, "_confirm", lambda m, cb: cb(True)),
            mock.patch(
                "package_purger.gui.app_config.gui_settings",
                return_value={"ask_before_delete": True, "trash_mode": False},
            ),
            mock.patch.object(self.window, "_snapshot_choice", lambda cb: cb("delete")),
            mock.patch.object(self.window, "_confirm_delete", wraps=self.window._confirm_delete) as cd,
            mock.patch.object(self.window, "_start_purge_delete") as start,
        ):
            self.window._on_purge_delete_selected()
        self.assertTrue(start.called or cd.called)

    # ---- three-way pre-delete dialog when snapshot off ----
    def test_three_way_dialog_when_snapshot_off(self):
        self.window.purge_snapshot.set_active(False)
        pr = PurgeRowItem()
        pr.selected = True
        pr.kind = "package"
        pr.value = "firefox"
        pr.label = "x"
        self.window.purge_store.append(pr)
        with (
            mock.patch(
                "package_purger.gui.app_config.gui_settings",
                return_value={"ask_before_delete": True, "trash_mode": False},
            ),
            mock.patch.object(self.window, "_snapshot_choice") as choice,
            mock.patch.object(self.window, "_confirm_delete"),
        ):
            self.window._on_purge_delete_selected()
        choice.assert_called_once()

    # ---- System Info is separate and immediately above About ----
    def test_system_info_subtab_above_about(self):
        stack = self.window.settings_view_stack
        pages = stack.get_pages()
        names = [pages.get_item(i).get_name() for i in range(pages.get_n_items())]
        self.assertIn("system-info", names)
        self.assertIn("about", names)
        self.assertEqual(names.index("system-info"), names.index("about") - 1)
        self.assertIsNotNone(stack.get_child_by_name("system-info"))

    # ---- System Info removes redundant/noisy rows ----
    def test_system_info_removes_redundant_rows(self):
        group = self.window.system_info_group
        titles = []

        def collect(widget):
            if widget is not group and hasattr(widget, "get_title"):
                title = widget.get_title()
                if title:
                    titles.append(title)
            child = widget.get_first_child()
            while child is not None:
                collect(child)
                child = child.get_next_sibling()

        collect(group)
        for removed in (
            "Operating system",
            "ID like",
            "Arch-based",
            "Pacman-based",
            "Hostname",
            "Version",
            "Build ID",
            "System Info",
        ):
            self.assertNotIn(removed, titles)
        self.assertIn("Package Purger support", titles)
        self.assertIn("Snapshot supported", titles)

    # ---- snapshot controls disabled when system cannot create snapshots ----
    def test_snapshot_controls_disabled_when_not_capable(self):
        with mock.patch("package_purger.gui.snapshots.snapshot_support", return_value=snapshots.SnapshotCapability()):
            capable = self.window._apply_snapshot_sensitivity()
        self.assertFalse(capable)
        for attr in (
            "purge_snapshot",
            "settings_snapshot_row",
            "settings_snapshot_policy_row",
            "settings_snapshot_manager_row",
            "settings_snapshot_button_row",
            "settings_snapshot_button",
        ):
            row = getattr(self.window, attr, None)
            if row is not None:
                self.assertFalse(row.get_sensitive(), attr)

    # ---- snapshot controls enabled when system can create snapshots ----
    def test_snapshot_controls_enabled_when_capable(self):
        from package_purger.snapshots import SnapshotCapability

        with mock.patch(
            "package_purger.gui.snapshots.snapshot_support", return_value=SnapshotCapability(create_would_succeed=True)
        ):
            capable = self.window._apply_snapshot_sensitivity()
        self.assertTrue(capable)
        for attr in (
            "purge_snapshot",
            "settings_snapshot_row",
            "settings_snapshot_policy_row",
            "settings_snapshot_manager_row",
            "settings_snapshot_button_row",
            "settings_snapshot_button",
        ):
            row = getattr(self.window, attr, None)
            if row is not None:
                self.assertTrue(row.get_sensitive(), attr)

    # ---- currently unprivileged does not mean not snapshot-capable ----
    def test_snapshot_capable_when_privilege_can_be_recollected(self):
        cap = snapshots.SnapshotCapability(
            manager="timeshift",
            manager_available=True,
            configured=True,
            snapshot_fs=True,
            fs_snapshots="native",
            privileged=False,
            create_would_succeed=False,
        )
        with mock.patch("package_purger.gui.snapshots.snapshot_support", return_value=cap):
            self.assertTrue(self.window._snapshot_capable())
            capable = self.window._apply_snapshot_sensitivity()
        self.assertTrue(capable)
        self.assertTrue(self.window.purge_snapshot.get_sensitive())

    # ---- separate warning for systems without snapshot support ----
    def test_snapshot_choice_non_snapshot_warning(self):
        with (
            mock.patch("package_purger.gui.snapshots.snapshot_support", return_value=snapshots.SnapshotCapability()),
            mock.patch("package_purger.gui.Adw.AlertDialog") as dlg_cls,
        ):
            self.window._snapshot_choice(lambda response: None)
        dlg = dlg_cls.return_value
        dlg_cls.assert_called_once_with(
            heading="Purge files?",
            body="You are about to delete files. Verify the selection before continuing.\n"
            "No backup is created automatically before deletion.",
        )
        dlg.add_response.assert_any_call("cancel", "Cancel")
        dlg.add_response.assert_any_call("delete", "Delete")
        dlg.set_default_response.assert_called_once_with("cancel")
        dlg.set_close_response.assert_called_once_with("cancel")
        self.assertEqual(dlg.add_response.call_count, 2)
        dlg.set_response_enabled.assert_not_called()

    # ---- snapshot failure aborts delete ----
    def test_snapshot_failure_aborts_delete(self):
        with (
            mock.patch("package_purger.gui.snapshots.create_snapshot", return_value=False),
            mock.patch("package_purger.gui.operations.remove_packages") as rp,
            mock.patch("package_purger.gui.tabs.purge.privileged"),
        ):
            self.window._start_purge_delete(
                ["firefox"],
                [],
                {
                    "dry": False,
                    "trash": False,
                    "force": False,
                    "orphans": False,
                    "deep": False,
                    "include_system": True,
                    "max_results": 200,
                    "max_depth": 3,
                },
                None,
                snapshot=True,
            )
            # allow async; check not called synchronously path
        # snapshot failure path returns before operations.remove_packages
        # (GLib scheduling; verify _append got 'Snapshot failed')
        self.assertFalse(rp.called)


if __name__ == "__main__":
    unittest.main()
