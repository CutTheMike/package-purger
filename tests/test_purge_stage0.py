"""Stage 0 (purge grouped review plan): provenance + kind tagging, no widget change.

- per-package provenance captured in _start_purge_scan (name -> found; flat fallback)
- orphaned_by_removing recorded as would-be kind=dependency children (pacman-only; [] elsewhere)
- kind=package tagged: pacman -Qi Installed Size + system-crucial
- kind=leftover tagged: source_pkg (grouped under package in data, not widget)
- kind=dependency supported kind; flat purge_store + non-destructive merge intact
- _selected_purge_items unchanged in this stage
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
class Stage0PopulateTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def _prov(self, name="foo", **kw):
        entry = {"found": [], "dependencies": [], "size": "", "system_crucial": False}
        entry.update(kw)
        return {"packages": {name: entry}, "leftover_source": kw.pop("leftover_source", {})}

    def test_kind_package_tagged_size_and_system_crucial(self):
        prov = {
            "packages": {"foo": {"found": [], "dependencies": [], "size": "1.0 MiB", "system_crucial": True}},
            "leftover_source": {},
        }
        self.window._purge_populate(["foo"], [], False, False, None, prov)
        it = self.window.purge_store.get_item(0)
        self.assertEqual(it.kind, "package")
        self.assertEqual(it.size, "1.0 MiB")
        self.assertTrue(it.system_crucial)
        self.assertIs(self.window.purge_provenance, prov)

    def test_dependency_children_recorded_not_emitted_in_stage0(self):
        prov = {
            "packages": {"foo": {"found": [], "dependencies": ["bar", "baz"], "size": "", "system_crucial": False}},
            "leftover_source": {},
        }
        with mock.patch("package_purger.gui.app_config.gui_settings", return_value={"preselect_packages": True}):
            self.window._purge_populate(["foo"], [], False, False, None, prov)
        kinds = [self.window.purge_store.get_item(i).kind for i in range(self.window.purge_store.get_n_items())]
        self.assertNotIn("dependency", kinds)  # no widget change in Stage 0
        self.assertEqual(self.window.purge_provenance["packages"]["foo"]["dependencies"], ["bar", "baz"])
        # _selected_purge_items in Stage 0 unchanged; kind=dependency->pkgs is Stage 3
        self.assertIn("foo", self.window._selected_purge_items()[0])

    def test_leftover_source_pkg(self):
        prov = {
            "packages": {"foo": {"found": ["/x/cfg"], "dependencies": [], "size": "", "system_crucial": False}},
            "leftover_source": {"/x/cfg": "foo"},
        }
        self.window._purge_populate(["foo"], ["/x/cfg"], False, False, None, prov)
        leftovers = [
            self.window.purge_store.get_item(i)
            for i in range(self.window.purge_store.get_n_items())
            if self.window.purge_store.get_item(i).kind == "leftover"
        ]
        self.assertEqual(len(leftovers), 1)
        self.assertEqual(leftovers[0].source_pkg, "foo")

    def test_flat_fallback_no_provenance(self):
        self.window._purge_populate(["foo"], ["/x/leftover"])
        n = self.window.purge_store.get_n_items()
        items = [self.window.purge_store.get_item(i) for i in range(n)]
        pkg = next(it for it in items if it.kind == "package")
        leftover = next(it for it in items if it.kind == "leftover")
        self.assertEqual(pkg.size, "")
        self.assertFalse(pkg.system_crucial)
        self.assertEqual(leftover.source_pkg, "")

    def test_non_destructive_merge_preserves_stage0_tags(self):
        prov = {
            "packages": {"foo": {"found": ["/x/cfg"], "dependencies": [], "size": "2.0 MiB", "system_crucial": True}},
            "leftover_source": {"/x/cfg": "foo"},
        }
        self.window._purge_populate(["foo"], ["/x/cfg"], False, False, None, prov)
        # flat re-populate (no provenance) keeps tags via snapshot
        self.window._purge_populate(["foo"], [], False, False)
        n = self.window.purge_store.get_n_items()
        items = [self.window.purge_store.get_item(i) for i in range(n)]
        pkg = next(it for it in items if it.kind == "package")
        leftover = next(it for it in items if it.kind == "leftover")
        self.assertEqual(pkg.size, "2.0 MiB")
        self.assertTrue(pkg.system_crucial)
        self.assertEqual(leftover.source_pkg, "foo")

    def test_selected_purge_items_unchanged(self):
        self.window._purge_populate(
            ["foo"], ["/x/leftover"], False, False, None, {"packages": {}, "leftover_source": {"/x/leftover": "foo"}}
        )
        for i in range(self.window.purge_store.get_n_items()):
            self.window.purge_store.get_item(i).selected = True
        pkgs, leftovers = self.window._selected_purge_items()
        self.assertEqual(pkgs, ["foo"])
        self.assertEqual(leftovers, [Path("/x/leftover")])

    def test_kind_dependency_row_preserved_by_merge(self):
        self.window._purge_populate(["foo"], [], False, False)
        dep = PurgeRowItem()
        dep.kind = "dependency"
        dep.value = "bar"
        dep.label = "[Dependency] bar"
        dep.source_pkg = "foo"
        dep.selected = True
        self.window.purge_store.append(dep)
        self.window._purge_populate(["foo"], [], False, False)
        # Stage 1: kind=dependency lives in the grouped model, not flat purge_store
        kinds = [self.window.purge_store.get_item(i).kind for i in range(self.window.purge_store.get_n_items())]
        self.assertNotIn("dependency", kinds)
        group = next(g for g in self.window.purge_groups if g.package == "foo")
        self.assertEqual([d.value for d in group.dependencies], ["bar"])
        self.assertTrue(group.dependencies[0].selected)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class Stage0ScanProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_start_purge_scan_captures_per_package_provenance(self):
        idle_calls = []
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.GLib.idle_add", lambda *a: idle_calls.append(a)),
            mock.patch("package_purger.gui.pacman.is_installed", return_value=True),
            mock.patch("package_purger.gui.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.gui.pacman.package_info", return_value={"Installed Size": "3.0 MiB"}),
            mock.patch("package_purger.gui.pacman.orphaned_by_removing", return_value=["bar"]),
            mock.patch("package_purger.gui.pacman.other_owner", return_value=None),
            mock.patch("package_purger.gui.pacman.CRITICAL_PACKAGES", {"pacman"}),
            mock.patch("package_purger.gui.candidates.candidates_for_package", return_value={"foo"}),
            mock.patch("package_purger.gui.scanner.find_leftovers", return_value=[Path("/tmp/foo-cfg")]),
        ):
            self.window._start_purge_scan(["foo"])
            launch.call_args[0][0]()  # run worker

        # _purge_populate scheduled with provenance as 6th positional arg
        func, *args = idle_calls[-1]
        packages, leftovers, cancelled, truncated, extra, provenance = args
        self.assertEqual(packages, ["foo"])
        self.assertEqual(leftovers, ["/tmp/foo-cfg"])
        entry = provenance["packages"]["foo"]
        self.assertEqual(entry["found"], ["/tmp/foo-cfg"])  # name -> found
        self.assertEqual(entry["dependencies"], ["bar"])  # would-be kind=dependency
        self.assertEqual(entry["size"], "3.0 MiB")  # pacman -Qi Installed Size
        self.assertFalse(entry["system_crucial"])
        self.assertEqual(provenance["leftover_source"], {"/tmp/foo-cfg": "foo"})
        # flat fallback list still passed flat
        self.assertEqual(leftovers, [str(x) for x in leftovers])

    def test_dependency_empty_on_non_pacman(self):
        idle_calls = []
        with (
            mock.patch.object(self.window, "_launch") as launch,
            mock.patch.object(self.window, "_append"),
            mock.patch("package_purger.gui.GLib.idle_add", lambda *a: idle_calls.append(a)),
            mock.patch("package_purger.gui.pacman.is_installed", return_value=True),
            mock.patch("package_purger.gui.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.gui.pacman.package_info", return_value={}),
            mock.patch("package_purger.gui.pacman.orphaned_by_removing", return_value=[]),
            mock.patch("package_purger.gui.pacman.other_owner", return_value=None),
            mock.patch("package_purger.gui.candidates.candidates_for_package", return_value={"foo"}),
            mock.patch("package_purger.gui.scanner.find_leftovers", return_value=[]),
        ):
            self.window._start_purge_scan(["foo"])
            launch.call_args[0][0]()

        provenance = idle_calls[-1][-1]
        self.assertEqual(provenance["packages"]["foo"]["dependencies"], [])
        self.assertEqual(provenance["packages"]["foo"]["size"], "")


if __name__ == "__main__":
    unittest.main()
