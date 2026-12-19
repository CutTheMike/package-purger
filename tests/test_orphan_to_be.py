"""Tests for non-destructive _purge_populate merge + pending rescan."""

from __future__ import annotations

import unittest
from unittest import mock

try:
    from package_purger.gui import PackagePurgerWindow, PurgeRowItem

    GTK_AVAILABLE = True
except (Exception, SystemExit):  # no GTK/PyGObject or old runtime: skip GUI tests cleanly
    PackagePurgerWindow = None
    PurgeRowItem = None
    GTK_AVAILABLE = False


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class NonDestructivePopulateTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_preserve_selected_and_leftovers(self):
        # pre-existing items
        pkg = PurgeRowItem()
        pkg.kind = "package"
        pkg.value = "foo"
        pkg.selected = False
        pkg.label = "[package] foo"
        leftover = PurgeRowItem()
        leftover.kind = "leftover"
        leftover.value = "/x/leftover"
        leftover.selected = True
        leftover.label = "[leftover] /x/leftover"
        self.window.purge_store.append(pkg)
        self.window.purge_store.append(leftover)
        # rescan rebuilds package 'foo' + a scanned leftover
        self.window._purge_populate(["foo"], ["/x/scanned"], False, False)
        n = self.window.purge_store.get_n_items()
        kinds = {self.window.purge_store.get_item(i).value: self.window.purge_store.get_item(i).kind for i in range(n)}
        sel = {
            self.window.purge_store.get_item(i).value: self.window.purge_store.get_item(i).selected for i in range(n)
        }
        self.assertEqual(kinds["foo"], "package")
        self.assertIn("/x/scanned", kinds)  # scanned leftover added
        self.assertIn("/x/leftover", kinds)  # manual leftover preserved
        self.assertEqual(sel["foo"], False)  # selected preserved (not reset to True)
        self.assertEqual(sel["/x/leftover"], True)  # manual leftover selection preserved

    def test_preserve_kind_package_not_in_scan(self):
        pkg = PurgeRowItem()
        pkg.kind = "package"
        pkg.value = "keepme"
        pkg.selected = True
        pkg.label = "[package] keepme"
        self.window.purge_store.append(pkg)
        self.window._purge_populate(["other"], [], False, False)
        n = self.window.purge_store.get_n_items()
        vals = {self.window.purge_store.get_item(i).value for i in range(n)}
        self.assertIn("keepme", vals)
        self.assertIn("other", vals)


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class PendingRescanTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_sets_pending_when_running(self):
        self.window.running = True
        with mock.patch.object(self.window, "_start_purge_scan") as start:
            self.window._auto_scan_purge()
        start.assert_not_called()
        self.assertTrue(self.window._rescan_pending)

    def test_finish_triggers_pending_rescan(self):
        self.window._rescan_pending = True
        with mock.patch.object(self.window, "_auto_scan_purge") as auto:
            self.window._finish()
        auto.assert_called_once()
        self.assertFalse(self.window._rescan_pending)


if __name__ == "__main__":
    unittest.main()
