"""Stage 1 (purge grouped review plan): PurgeGroup grouped model.

- PurgeGroup = package + kind=package + kind=dependency + kind=leftover children
- _purge_populate rebuilds groups (reconcile; preserve selection; preserve
  leftovers; dedup; _rescan_pending)
- kind=dependency children from Stage 0 provenance (orphaned_by_removing);
  pacman-only; [] elsewhere; NOT added to flat purge_store
- flat purge_store intact; _selected_purge_items output equivalence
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



def _prov(name, dependencies=None, leftovers=None, size="", system_crucial=False, leftover_source=None):
    return {
        "packages": {
            name: {
                "found": list(leftovers or []),
                "dependencies": list(dependencies or []),
                "size": size,
                "system_crucial": system_crucial,
            }
        },
        "leftover_source": dict(leftover_source or {}),
    }


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class PurgeGroupTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_group_structure_package_dependency_leftover(self):
        prov = _prov(
            "foo",
            dependencies=["bar"],
            leftovers=["/x/cfg"],
            size="1.0 MiB",
            system_crucial=True,
            leftover_source={"/x/cfg": "foo"},
        )
        self.window._purge_populate(["foo"], ["/x/cfg"], False, False, None, prov)
        groups = self.window.purge_groups
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertIsInstance(g, PurgeGroup)
        self.assertEqual(g.package, "foo")
        # kind=package child
        self.assertIsNotNone(g.package_item)
        self.assertEqual(g.package_item.kind, "package")
        self.assertEqual(g.package_item.value, "foo")
        self.assertEqual(g.package_item.size, "1.0 MiB")
        self.assertTrue(g.package_item.system_crucial)
        # kind=dependency child
        self.assertEqual([d.kind for d in g.dependencies], ["dependency"])
        self.assertEqual([d.value for d in g.dependencies], ["bar"])
        self.assertEqual(g.dependencies[0].source_pkg, "foo")
        self.assertEqual(g.dependencies[0].label, "[dependency] bar")
        # kind=leftover child
        self.assertEqual([item.value for item in g.leftovers], ["/x/cfg"])
        self.assertEqual(g.leftovers[0].kind, "leftover")
        self.assertEqual(g.leftovers[0].source_pkg, "foo")
        # `children` = kind=package + kind=dependency + kind=leftover
        self.assertEqual([c.kind for c in g.children], ["package", "dependency", "leftover"])

    def test_dependency_not_added_to_flat_store(self):
        prov = _prov("foo", dependencies=["bar", "baz"])
        self.window._purge_populate(["foo"], [], False, False, None, prov)
        kinds = [self.window.purge_store.get_item(i).kind for i in range(self.window.purge_store.get_n_items())]
        self.assertEqual(kinds, ["package"])  # flat purge_store unchanged in Stage 1

    def test_dependency_empty_on_non_pacman(self):
        prov = _prov("foo", dependencies=[])  # orphaned_by_removing -> [] elsewhere
        self.window._purge_populate(["foo"], [], False, False, None, prov)
        g = self.window.purge_groups[0]
        self.assertEqual(g.dependencies, [])

    def test_ungrouped_leftover_only(self):
        self.window._purge_populate([], ["/x/a", "/x/b"], False, False)
        kinds = [self.window.purge_store.get_item(i).kind for i in range(self.window.purge_store.get_n_items())]
        self.assertEqual(kinds, ["leftover", "leftover"])
        self.assertEqual(len(self.window.purge_groups), 1)
        g = self.window.purge_groups[0]
        self.assertEqual(g.package, "")
        self.assertIsNone(g.package_item)
        self.assertEqual(sorted(item.value for item in g.leftovers), ["/x/a", "/x/b"])
        # kind=leftover default unselected; nothing selected
        self.assertEqual(self.window._selected_purge_items(), ([], []))
        for i in range(self.window.purge_store.get_n_items()):
            self.window.purge_store.get_item(i).selected = True
        self.assertEqual(self.window._selected_purge_items(), ([], [Path("/x/a"), Path("/x/b")]))

    def test_leftover_without_source_pkg_ungrouped(self):
        self.window._purge_populate(["foo"], ["/x/a"], False, False, None, _prov("foo"))
        ungrouped = next(g for g in self.window.purge_groups if g.package == "")
        self.assertEqual([item.value for item in ungrouped.leftovers], ["/x/a"])

    def test_extra_leftovers_added(self):
        self.window._purge_populate(["foo"], ["/x/a"], False, False, ["/x/extra"], _prov("foo"))
        vals = sorted(item.value for g in self.window.purge_groups for item in g.leftovers)
        self.assertEqual(vals, ["/x/a", "/x/extra"])


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_dedup_package_and_leftover_and_dependency(self):
        prov = _prov("foo", dependencies=["bar", "bar"], leftover_source={"/x/cfg": "foo"})
        self.window._purge_populate(["foo", "foo"], ["/x/cfg", "/x/cfg"], False, False, ["/x/cfg"], prov)
        n = self.window.purge_store.get_n_items()
        kinds_vals = sorted(
            (self.window.purge_store.get_item(i).kind, self.window.purge_store.get_item(i).value) for i in range(n)
        )
        self.assertEqual(kinds_vals, [("leftover", "/x/cfg"), ("package", "foo")])
        g = next(g for g in self.window.purge_groups if g.package == "foo")
        self.assertEqual([d.value for d in g.dependencies], ["bar"])
        self.assertEqual([item.value for item in g.leftovers], ["/x/cfg"])

    def test_preserve_selection_package_and_leftover(self):
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(
                ["foo"], ["/x/cfg"], False, False, None, _prov("foo", leftover_source={"/x/cfg": "foo"})
            )
        pkg = self.window.purge_store.get_item(0)
        self.assertTrue(pkg.selected)
        leftover = self.window.purge_store.get_item(1)
        # flip and rescan
        pkg.selected = False
        leftover.selected = True
        self.window._purge_populate(["foo"], [], False, False, None, _prov("foo"))
        pkg2 = next(
            it
            for it in [self.window.purge_store.get_item(i) for i in range(self.window.purge_store.get_n_items())]
            if it.kind == "package"
        )
        leftover2 = next(
            it
            for it in [self.window.purge_store.get_item(i) for i in range(self.window.purge_store.get_n_items())]
            if it.kind == "leftover"
        )
        self.assertFalse(pkg2.selected)  # package selection preserved
        self.assertTrue(leftover2.selected)  # leftover preserved + selection preserved

    def test_preserve_selection_kind_dependency(self):
        self.window._purge_populate(["foo"], [], False, False, None, _prov("foo", dependencies=["bar"]))
        g = next(g for g in self.window.purge_groups if g.package == "foo")
        g.dependencies[0].selected = False
        self.window._purge_populate(["foo"], [], False, False, None, _prov("foo", dependencies=["bar"]))
        g2 = next(g for g in self.window.purge_groups if g.package == "foo")
        self.assertEqual([d.value for d in g2.dependencies], ["bar"])
        self.assertFalse(g2.dependencies[0].selected)  # reconciled selection preserved

    def test_preserve_leftovers_across_rescan(self):
        self.window._purge_populate(
            ["foo"], ["/x/cfg"], False, False, None, _prov("foo", leftover_source={"/x/cfg": "foo"})
        )
        # rescan finds nothing new; previous leftover kept (non-destructive)
        self.window._purge_populate(["foo"], [], False, False, None, _prov("foo"))
        vals = [
            self.window.purge_store.get_item(i).value
            for i in range(self.window.purge_store.get_n_items())
            if self.window.purge_store.get_item(i).kind == "leftover"
        ]
        self.assertEqual(vals, ["/x/cfg"])
        self.assertEqual(self.window.purge_store.get_item(1).source_pkg, "foo")

    def test_preserve_package_not_in_scan(self):
        self.window._purge_populate(["foo"], [], False, False)
        self.window._purge_populate(["bar"], [], False, False, None, _prov("bar"))
        pkgs = [
            self.window.purge_store.get_item(i).value
            for i in range(self.window.purge_store.get_n_items())
            if self.window.purge_store.get_item(i).kind == "package"
        ]
        self.assertEqual(pkgs, ["bar", "foo"])  # foo kept
        groups = {g.package for g in self.window.purge_groups}
        self.assertEqual(groups, {"bar", "foo"})

    def test_rescan_pending_still_works(self):
        # _rescan_pending flag unaffected by grouped rebuild
        self.window._rescan_pending = True
        with mock.patch.object(self.window, "_auto_scan_purge") as auto:
            self.window._finish()
        auto.assert_called_once()
        self.assertFalse(self.window._rescan_pending)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class SelectedPurgeItemsEquivalenceTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def _flat_reference(self):
        """_selected_purge_items semantics computed straight off flat purge_store."""
        pkgs, leftovers = [], []
        for i in range(self.window.purge_store.get_n_items()):
            it = self.window.purge_store.get_item(i)
            if not it.selected:
                continue
            if it.kind == "package":
                pkgs.append(it.value)
            else:
                leftovers.append(Path(it.value))
        return pkgs, leftovers

    def test_output_equivalence_kind_package_and_leftover(self):
        prov = _prov(
            "foo", dependencies=["bar"], size="1.0 MiB", leftovers=["/x/cfg"], leftover_source={"/x/cfg": "foo"}
        )
        self.window._purge_populate(["foo", "baz"], ["/x/cfg", "/x/leftover"], False, False, None, prov)
        # mark everything selected
        for i in range(self.window.purge_store.get_n_items()):
            self.window.purge_store.get_item(i).selected = True
        got = self.window._selected_purge_items()
        pkgs, leftovers = got
        # kind=package + kind=leftover output matches flat reference
        flat = self._flat_reference()
        self.assertEqual(sorted(pkgs), sorted(flat[0] + ["bar"]))  # + kind=dependency->pkgs (Stage 3)
        self.assertEqual(sorted(str(p) for p in leftovers), sorted(str(p) for p in flat[1]))
        self.assertEqual(sorted(pkgs), ["bar", "baz", "foo"])
        self.assertEqual(sorted(str(p) for p in leftovers), ["/x/cfg", "/x/leftover"])

    def test_output_equivalence_before_after_grouped_rebuild(self):
        # flat store built manually, then rebuilt grouped: selection output identical
        a = PurgeRowItem()
        a.kind = "package"
        a.value = "foo"
        a.selected = True
        b = PurgeRowItem()
        b.kind = "leftover"
        b.value = "/x/a"
        b.selected = True
        c = PurgeRowItem()
        c.kind = "leftover"
        c.value = "/x/b"
        c.selected = False
        for it in (a, b, c):
            self.window.purge_store.append(it)
        before = self.window._selected_purge_items()
        self.window._purge_populate(["foo"], [], False, False)
        after = self.window._selected_purge_items()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
