"""WS-4 Recovery UX tests (checkboxes, filtering, restored tracking)."""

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

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow, RecoveryEntryItem, RecoveryPathItem
    from package_purger import journal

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
class RecoveryWs4Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-rec-ws4-")
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".config").mkdir(parents=True)
        self._env = mock.patch.dict(
            os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local" / "share")}
        )
        self._env.start()
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    # ---------- helpers ----------

    def _entry(self, key, paths, selected=True):
        item = RecoveryEntryItem()
        item.entry_key = key
        item.timestamp = f"t-{key}"
        item.packages = "pkg"
        item.selected = selected
        item.entry_data = {"mode": "permanent", "paths": [{"path": p} for p in paths]}
        item.path_count = len(paths)
        item.recoverable_count = len(paths)
        self.window.recovery_store.append(item)
        return item

    def _rows(self, key, rows):
        self.window._recovery_paths_by_key[key] = rows

    def _path_item(self, key, path, status="will-restore", available=True, selected=True):
        it = RecoveryPathItem()
        it.entry_key = key
        it.path = path
        it.status = status
        it.restorable = status
        it.available = available
        it.selected = selected
        self.window.recovery_paths_store.append(it)
        return it

    # ---------- filtering ----------

    def test_empty_entry_is_hidden(self):
        item = RecoveryEntryItem()
        item.entry_key = "empty"
        self._rows("empty", [])
        self.assertFalse(self.window._entry_is_visible(item))

    def test_trash_missing_entry_is_hidden(self):
        item = RecoveryEntryItem()
        item.entry_key = "tm"
        self._rows("tm", [({"path": "/x"}, "trash-missing")])
        self.assertFalse(self.window._entry_is_visible(item))

    def test_snapshot_root_unavailable_entry_is_hidden(self):
        item = RecoveryEntryItem()
        item.entry_key = "sr"
        self._rows("sr", [({"path": "/x"}, "snapshot-root-unavailable")])
        self.assertFalse(self.window._entry_is_visible(item))

    def test_partial_entry_visible_with_impossible_path_disabled(self):
        item = RecoveryEntryItem()
        item.entry_key = "part"
        self._rows(
            "part",
            [({"path": str(self.home / ".config" / "ok")}, "will-restore"), ({"path": "/etc/passwd"}, "protected")],
        )
        self.assertTrue(self.window._entry_is_visible(item))
        ok = self.window._path_item_from_info({"path": str(self.home / ".config" / "ok")}, item.entry_data, "part", "g", "will-restore")
        bad = self.window._path_item_from_info({"path": "/etc/passwd"}, item.entry_data, "part", "g", "protected")
        self.assertTrue(ok.available)
        self.assertTrue(ok.selected)
        self.assertFalse(bad.available)
        self.assertFalse(bad.selected)

    def test_system_scope_entry_kept_with_settings_hint(self):
        e = {"mode": "permanent", "paths": [{"path": "/etc/foo.conf"}]}
        with mock.patch.object(self.window, "_restorable", return_value="not-in-scope(system)"):
            item = self.window._entry_item_from_journal(e)
        self.assertEqual(item.status, "System path - enable in Settings")
        self.assertTrue(self.window._entry_is_visible(item))

    # ---------- selection ----------

    def test_checkbox_selection_and_select_all(self):
        a = self._entry("a", ["/p/a"])
        b = self._entry("b", ["/p/b"])
        self.window._recovery_select_all(True)
        self.assertTrue(a.selected and b.selected)
        self.assertEqual(self.window.recovery_select_all_btn.get_label(), "Deselect selected")
        self.window._recovery_select_toggle()
        self.assertFalse(a.selected or b.selected)
        self.assertEqual(self.window.recovery_select_all_btn.get_label(), "Select all")
        self.window._recovery_select_toggle()
        self.assertTrue(a.selected and b.selected)

    def test_path_pane_follows_checked_entries(self):
        a = self._entry("a", ["/p/a1", "/p/a2"], selected=False)
        b = self._entry("b", ["/p/b1"], selected=False)
        self._rows("a", [({"path": "/p/a1"}, "will-restore"), ({"path": "/p/a2"}, "will-restore")])
        self._rows("b", [({"path": "/p/b1"}, "will-restore")])
        self.window._rebuild_recovery_paths()
        self.assertEqual(self.window.recovery_paths_store.get_n_items(), 0)
        a.selected = True
        self.window._rebuild_recovery_paths()
        paths = [
            self.window.recovery_paths_store.get_item(i).path
            for i in range(self.window.recovery_paths_store.get_n_items())
            if not self.window.recovery_paths_store.get_item(i).is_group_header
        ]
        self.assertEqual(paths, ["/p/a1", "/p/a2"])
        b.selected = True
        self.window._rebuild_recovery_paths()
        paths = [
            self.window.recovery_paths_store.get_item(i).path
            for i in range(self.window.recovery_paths_store.get_n_items())
            if not self.window.recovery_paths_store.get_item(i).is_group_header
        ]
        self.assertEqual(paths, ["/p/a1", "/p/a2", "/p/b1"])
        # Group headers separate the entries.
        self.assertTrue(self.window.recovery_paths_store.get_item(0).is_group_header)

    def test_restore_uses_only_checked_entries_and_paths(self):
        a = self._entry("a", ["/p/a1", "/p/a2"], selected=True)
        b = self._entry("b", ["/p/b1"], selected=False)
        a.entry_key = self.window._recovery_entry_key(a.entry_data)
        b.entry_key = self.window._recovery_entry_key(b.entry_data)
        self._rows(a.entry_key, [({"path": "/p/a1"}, "will-restore"), ({"path": "/p/a2"}, "will-restore")])
        self._rows(b.entry_key, [({"path": "/p/b1"}, "will-restore")])
        self._path_item(a.entry_key, "/p/a1", selected=True)
        self._path_item(a.entry_key, "/p/a2", selected=False)
        self._path_item(b.entry_key, "/p/b1", selected=True)
        with mock.patch.object(self.window, "_is_user_path", return_value=True):
            self.assertEqual(self.window._restore_paths_for_entry(a.entry_data), ["/p/a1"])
            self.assertEqual(self.window._restore_paths_for_entry(b.entry_data), [])

    # ---------- refresh + restored tracking ----------

    def _append_delete(self, paths, mode="permanent", ts="2026-01-01T00:00:00Z"):
        journal.append_entry(
            {
                "action": "delete",
                "mode": mode,
                "packages": ["pkg"],
                "snapshot": None,
                "dry_run": False,
                "operation_id": "op-" + ts,
                "restored": False,
                "timestamp": ts,
                "paths": [{"path": p, "kind": "file", "size": 1} for p in paths],
            }
        )

    def test_refresh_preserves_checked_keys(self):
        self._append_delete([str(self.home / ".config" / "a")], ts="2026-01-01T00:00:01Z")
        with mock.patch.object(self.window, "_restorable", return_value="will-restore"):
            self.window._refresh_recovery()
            self.assertEqual(self.window.recovery_store.get_n_items(), 1)
            self.window._recovery_select_all(True)
            key = self.window.recovery_store.get_item(0).entry_key
            self._append_delete([str(self.home / ".config" / "b")], ts="2026-01-01T00:00:02Z")
            self.window._refresh_recovery()
        self.assertEqual(self.window.recovery_store.get_n_items(), 2)
        checked = [self.window.recovery_store.get_item(i) for i in range(2) if self.window.recovery_store.get_item(i).selected]
        self.assertEqual([it.entry_key for it in checked], [key])

    def test_restored_index_and_partial_entry_visibility(self):
        a = self.home / ".config" / "a"
        b = self.home / ".config" / "b"
        a.parent.mkdir(parents=True, exist_ok=True)
        self._append_delete([str(a), str(b)], ts="2026-01-01T00:00:01Z")
        journal.record_restore("trash", [str(a)], "trash", True, "restored")
        idx = self.window._recovery_restore_index()
        self.assertEqual(idx, {str(a)})
        self.window._recovery_restored_paths = idx
        e = {"mode": "trash", "paths": [{"path": str(a)}, {"path": str(b)}]}
        self.assertEqual(self.window._restorable(e, {"path": str(a)}), "already-restored")
        # Fully restored entry is hidden; partial entry stays visible.
        full = RecoveryEntryItem()
        full.entry_key = "full"
        self._rows("full", [({"path": str(a)}, "already-restored")])
        self.assertFalse(self.window._entry_is_visible(full))
        part = RecoveryEntryItem()
        part.entry_key = "part2"
        self._rows("part2", [({"path": str(a)}, "already-restored"), ({"path": str(b)}, "will-restore")])
        self.assertTrue(self.window._entry_is_visible(part))

    def test_later_delete_is_not_hidden_by_older_restore(self):
        a = self.home / ".config" / "a"
        self._append_delete([str(a)], ts="2026-01-01T00:00:01Z")
        journal.record_restore("trash", [str(a)], "trash", True, "restored")
        self.assertIn(str(a), self.window._recovery_restore_index())
        self._append_delete([str(a)], ts="2026-01-01T00:00:03Z")
        self.assertNotIn(str(a), self.window._recovery_restore_index())

    def test_no_journal_entries_deleted_by_refresh(self):
        self._append_delete([str(self.home / ".config" / "a")], ts="2026-01-01T00:00:01Z")
        before = len(journal.read_entries())
        with mock.patch.object(self.window, "_restorable", return_value="will-restore"):
            self.window._refresh_recovery()
        self.assertEqual(len(journal.read_entries()), before)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class RecoveryInlinePathsTests(unittest.TestCase):
    """Entry and paths are one row; no separate path pane (user request)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-rec-inline-")
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".config").mkdir(parents=True)
        self._env = mock.patch.dict(
            os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local" / "share")}
        )
        self._env.start()
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def _entry(self, key, paths, selected=False):
        from package_purger.gui import RecoveryEntryItem

        item = RecoveryEntryItem()
        item.entry_key = key
        item.selected = selected
        item.entry_data = {"mode": "permanent", "paths": [{"path": p} for p in paths]}
        item.recoverable_count = len(paths)
        self.window.recovery_store.append(item)
        return item

    def _fake_list_item(self):
        from gi.repository import Gtk

        class _Item:
            pass

        li = _Item()
        li.paths_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        return li

    def _selected_entry(self, key="k", paths=("/p/a", "/p/b")):
        from package_purger.gui import RecoveryEntryItem

        entry = RecoveryEntryItem()
        entry.entry_key = key
        entry.selected = True
        entry.timestamp = "t"
        entry.mode = "permanent"
        entry.packages = "pkg"
        entry.entry_data = {"mode": "permanent", "paths": [{"path": p} for p in paths]}
        self.window.recovery_store.append(entry)
        self.window._recovery_paths_by_key[key] = [({"path": p}, "will-restore") for p in paths]
        self.window._rebuild_recovery_paths()
        return entry

    def test_no_separate_paths_pane(self):
        self.assertFalse(hasattr(self.window, "recovery_paths_list"))

    def test_entry_row_shows_paths_inline(self):
        entry = self._selected_entry()
        li = self._fake_list_item()
        self.window._recovery_fill_entry_paths(li, entry)
        children = []
        child = li.paths_box.get_first_child()
        while child is not None:
            children.append(child)
            child = child.get_next_sibling()
        self.assertEqual(len(children), 2)

    def test_unchecked_entry_still_shows_paths(self):
        entry = self._selected_entry()
        entry.selected = False
        li = self._fake_list_item()
        self.window._recovery_fill_entry_paths(li, entry)
        row = li.paths_box.get_first_child()
        self.assertIsNotNone(row)
        self.assertIsNotNone(row.get_first_child())

    def test_path_rows_have_no_checkbox(self):
        from gi.repository import Gtk

        entry = self._selected_entry()
        li = self._fake_list_item()
        self.window._recovery_fill_entry_paths(li, entry)
        row = li.paths_box.get_first_child()
        self.assertNotIsInstance(row.get_first_child(), Gtk.CheckButton)

    def test_status_line_does_not_mention_hidden_entries(self):
        text = self.window._recovery_status_text(3, 36)
        self.assertNotIn("hidden", text.lower())
        self.assertIn("3", text)

    def test_package_label_falls_back_to_path_name(self):
        self.assertEqual(
            self.window._recovery_package_label({"packages": [], "paths": [{"path": "/home/u/.config/evolution"}]}),
            "evolution",
        )
        self.assertEqual(
            self.window._recovery_package_label({"packages": ["evolution", "evolution-data-server"], "paths": []}),
            "evolution, evolution-data-server",
        )

    def test_display_labels_are_consistent(self):
        self.assertEqual(self.window._recovery_mode_label("trash"), "Trash")
        self.assertEqual(self.window._recovery_mode_label("permanent"), "Permanent")
        self.assertEqual(self.window._recovery_status_label("trash-missing"), "Trash entry missing")
        self.assertEqual(
            self.window._recovery_status_label("not-in-scope(system)"), "System path - enable in Settings"
        )
        self.assertEqual(self.window._recovery_status_label("will-restore"), "Will restore")

    def test_select_all_skips_unrecoverable_entries(self):
        ok = self._entry("ok", ["/p/ok"])
        ok.recoverable_count = 1
        bad = self._entry("bad", ["/p/bad"])
        bad.recoverable_count = 0
        self.window._recovery_select_all(True)
        self.assertTrue(ok.selected)
        self.assertFalse(bad.selected)
        self.assertFalse(self.window._recovery_entry_selectable(bad))


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class RecoverySafetyTests(unittest.TestCase):
    """CP2 fixes: restore safety, filtering, key preservation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-rec-safety-")
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".config").mkdir(parents=True)
        self._env = mock.patch.dict(
            os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local" / "share")}
        )
        self._env.start()
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def _entry(self, key, paths, selected=True):
        item = RecoveryEntryItem()
        item.entry_key = key
        item.timestamp = f"t-{key}"
        item.packages = "pkg"
        item.selected = selected
        item.entry_data = {"mode": "permanent", "paths": [{"path": p} for p in paths]}
        item.path_count = len(paths)
        item.recoverable_count = len(paths)
        self.window.recovery_store.append(item)
        return item

    def _path_item(self, key, path, status="will-restore", available=True, selected=True):
        it = RecoveryPathItem()
        it.entry_key = key
        it.path = path
        it.status = status
        it.restorable = status
        it.available = available
        it.selected = selected
        self.window.recovery_paths_store.append(it)
        return it

    def _append_delete(self, paths, mode="permanent", ts="2026-01-01T00:00:00Z"):
        journal.append_entry(
            {
                "action": "delete",
                "mode": mode,
                "packages": ["pkg"],
                "snapshot": None,
                "dry_run": False,
                "operation_id": "op-" + ts,
                "restored": False,
                "timestamp": ts,
                "paths": [{"path": p, "kind": "file", "size": 1} for p in paths],
            }
        )

    def test_missing_entry_restores_nothing(self):
        e = {"mode": "permanent", "paths": [{"path": "/p/vanished"}]}
        self._path_item("other", "/p/vanished", selected=True)
        with mock.patch.object(self.window, "_is_user_path", return_value=True):
            self.assertEqual(self.window._restore_paths_for_entry(e), [])

    def test_unknown_path_is_unavailable(self):
        it = self.window._path_item_from_info(
            {"path": "/p/x", "kind": "file", "size": 1}, {"mode": "permanent"}, "k", "", "unknown"
        )
        self.assertFalse(it.available)
        self.assertFalse(it.selected)

    def test_select_all_respects_search_filter(self):
        a = self._entry("a", ["/p/a"], selected=False)
        b = self._entry("b", ["/p/b"], selected=False)
        a.timestamp = "alpha"
        b.timestamp = "beta"
        with mock.patch.object(self.window, "_rebuild_recovery_paths"), mock.patch.object(
            self.window, "_apply_recovery_sensitivity"
        ):
            self.window.recovery_search.set_text("alpha")
            self.window._on_recovery_filter_changed(self.window.recovery_search)
            self.window._recovery_select_all(True)
        self.assertTrue(a.selected)
        self.assertFalse(b.selected)

    def test_hidden_entry_drops_checked_key(self):
        a = self.home / ".config" / "a"
        self._append_delete([str(a)], ts="2026-01-01T00:00:01Z")
        with mock.patch.object(self.window, "_restorable", return_value="will-restore"):
            self.window._refresh_recovery()
        self.window._recovery_select_all(True)
        key = self.window.recovery_store.get_item(0).entry_key
        self.assertIn(key, self.window._recovery_checked_keys)
        journal.record_restore("trash", [str(a)], "trash", True, "restored", operation_id="op-restore")
        with mock.patch.object(self.window, "_restorable", return_value="already-restored"):
            self.window._refresh_recovery()
        self.assertEqual(self.window.recovery_store.get_n_items(), 0)
        self.assertEqual(self.window._recovery_checked_keys, set())
        self.assertEqual(self.window.recovery_stack.get_visible_child_name(), "list")

    def test_restore_records_grouped_per_entry(self):
        p1, p2 = "/p/a", "/p/b"
        e = {"mode": "trash", "paths": [{"path": p1}, {"path": p2}]}
        calls = []

        def fake_record(*args, **kwargs):
            calls.append((args, kwargs))

        with (
            mock.patch("package_purger.trash.restore_trashed", side_effect=[(True, "ok"), (True, "ok")]),
            mock.patch("package_purger.journal.record_restore", side_effect=fake_record),
            mock.patch.object(self.window, "_append"),
            mock.patch.object(self.window, "_toast"),
            mock.patch(
                "package_purger.gui.app_config.gui_settings",
                return_value={"restore_overwrite": "always", "restore_system_paths": True},
            ),
        ):
            self.window._restore_entry(e, paths=[p1, p2])
        self.assertEqual(len(calls), 1)
        self.assertEqual(list(calls[0][0][1]), [p1, p2])
        self.assertTrue(calls[0][0][3])


if __name__ == "__main__":
    unittest.main()


