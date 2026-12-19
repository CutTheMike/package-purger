"""Stage 2 (purge grouped review plan): grouped tree widget.

- flat Gtk.ListView + purge_store replaced by Gtk.TreeListModel (purge_list)
- PurgeGroup root + kind=package / kind=dependency / kind=leftover children
- per-group header check + per-child check; dropdown expand/collapse (Gtk.TreeExpander)
- data-layer tests (visuals need live GTK run; can't verify headless)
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
    from gi.repository import Gio, Gtk
    from package_purger.gui import PackagePurgerWindow, PurgeGroup, PurgeRowItem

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



def _child(kind, value, selected=True, source_pkg=""):
    it = PurgeRowItem()
    it.kind = kind
    it.value = value
    it.label = value
    it.selected = selected
    it.source_pkg = source_pkg
    return it


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class TreeModelTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_tree_list_model_over_purge_groups(self):
        self.window._purge_populate(
            ["foo"],
            ["/x/cfg"],
            False,
            False,
            None,
            {
                "packages": {"foo": {"found": [], "dependencies": ["bar"], "size": "", "system_crucial": False}},
                "leftover_source": {"/x/cfg": "foo"},
            },
        )
        model = self.window.purge_list.get_model()
        self.assertIsInstance(model, Gtk.NoSelection)
        tree = model.get_model()
        self.assertIsInstance(tree, Gtk.TreeListModel)
        root = tree.get_model()
        self.assertIsInstance(root, Gio.ListStore)
        self.assertEqual(root.get_item_type(), PurgeGroup.__gtype__)
        self.assertEqual(root.get_n_items(), 1)

    def test_tree_create_children(self):
        pkg = _child("package", "foo")
        dep = _child("dependency", "bar", source_pkg="foo")
        leftover = _child("leftover", "/x/cfg", selected=False, source_pkg="foo")
        g = PurgeGroup(package="foo", package_item=pkg, dependencies=[dep], leftovers=[leftover])
        store = self.window._tree_create_children(g)
        self.assertIsInstance(store, Gio.ListStore)
        self.assertEqual(store.get_n_items(), 3)
        self.assertIsNone(self.window._tree_create_children(pkg))  # leaf -> no children

    def test_purge_group_selected(self):
        kids = [_child("package", "foo", selected=True), _child("dependency", "bar", selected=True)]
        g = PurgeGroup(package="foo", package_item=kids[0], dependencies=[kids[1]])
        self.assertTrue(self.window._purge_group_selected(g))
        kids[1].selected = False
        self.assertFalse(self.window._purge_group_selected(g))
        self.assertFalse(self.window._purge_group_selected(PurgeGroup(package="x")))

    def test_rebuild_purge_tree_filters_deleted_and_drops_empty(self):
        pkg = _child("package", "foo")
        dep = _child("dependency", "bar", source_pkg="foo")
        self.window.purge_groups = [
            PurgeGroup(package="foo", package_item=pkg, dependencies=[dep]),
            PurgeGroup(package="", leftovers=[_child("leftover", "/x/a", selected=False)]),
        ]
        # delete kind=package + kind=dependency + kind=leftover by value
        self.window._rebuild_purge_tree({"foo", "bar", "/x/a"})
        tree = self.window.purge_list.get_model().get_model()
        self.assertEqual(tree.get_n_items(), 0)

    def test_per_group_header_toggle_selects_all_children(self):
        pkg = _child("package", "foo", selected=False)
        dep = _child("dependency", "bar", selected=False)
        leftover = _child("leftover", "/x/a", selected=False)
        g = PurgeGroup(package="foo", package_item=pkg, dependencies=[dep], leftovers=[leftover])
        self.window.purge_groups = [g]

        check = Gtk.CheckButton()
        check.set_active(True)
        list_item = mock.Mock()
        list_item.get_item.return_value = g
        with mock.patch.object(self.window, "_purge_update_select_button"):
            self.window._purge_toggle(check, list_item)
        self.assertTrue(pkg.selected and dep.selected and leftover.selected)

    def test_per_child_toggle(self):
        pkg = _child("package", "foo", selected=True)
        self.window.purge_groups = [PurgeGroup(package="foo", package_item=pkg)]
        check = Gtk.CheckButton()
        check.set_active(False)
        list_item = mock.Mock()
        list_item.get_item.return_value = pkg
        with mock.patch.object(self.window, "_purge_update_select_button"):
            self.window._purge_toggle(check, list_item)
        self.assertFalse(pkg.selected)

    def test_select_all_covers_kind_dependency(self):
        pkg = _child("package", "foo", selected=False)
        dep = _child("dependency", "bar", selected=False)
        self.window.purge_groups = [PurgeGroup(package="foo", package_item=pkg, dependencies=[dep])]
        self.window._purge_select_all(True)
        self.assertTrue(dep.selected)
        self.assertTrue(self.window._purge_any_selected())
        self.window._purge_select_all(False)
        self.assertFalse(self.window._purge_any_selected())

    def test_selected_purge_items_walks_groups_kind_dependency_to_pkgs(self):
        # Stage 3: _selected_purge_items walks groups; kind=dependency->pkgs
        self.window._purge_populate(
            ["foo"],
            ["/x/a"],
            False,
            False,
            None,
            {
                "packages": {"foo": {"found": [], "dependencies": ["bar"], "size": "", "system_crucial": False}},
                "leftover_source": {"/x/a": "foo"},
            },
        )
        for i in range(self.window.purge_store.get_n_items()):
            self.window.purge_store.get_item(i).selected = True
        for g in self.window.purge_groups:
            for c in g.children:
                c.selected = True
        pkgs, leftovers = self.window._selected_purge_items()
        self.assertEqual(sorted(pkgs), ["bar", "foo"])
        self.assertEqual(leftovers, [Path("/x/a")])


if __name__ == "__main__":
    unittest.main()
