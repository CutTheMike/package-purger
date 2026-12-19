"""Stage 3 (purge grouped review plan): display semantics.

- Group header: Name (System Package - N dependency - M leftover - <aggregate size>)
- Aggregate <size> = sum of sizes of SELECTED sub-items, recomputed on any toggle;
  kind=package/kind=dependency size + kind=leftover size
- Counts reflect kinds; kind=package -> "System Package"; dedup
- _selected_purge_items walks groups emitting package/dependency->pkgs,
  leftover->paths; kind=dependency->pkgs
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
    from gi.repository import Gtk
    from package_purger.gui import PackagePurgerWindow, PurgeGroup, PurgeRowItem, _parse_size_bytes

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



def _child(kind, value, selected=True, size="", source_pkg=""):
    it = PurgeRowItem()
    it.kind = kind
    it.value = value
    it.label = value
    it.selected = selected
    it.size = size
    it.source_pkg = source_pkg
    return it


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class ParseSizeTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(_parse_size_bytes("512 B"), 512)
        self.assertAlmostEqual(_parse_size_bytes("1.0 KiB"), 1024)
        self.assertAlmostEqual(_parse_size_bytes("1.5 MiB"), 1.5 * 1024**2)
        self.assertAlmostEqual(_parse_size_bytes("2 GiB"), 2 * 1024**3)
        self.assertAlmostEqual(_parse_size_bytes("1 TiB"), 1024**4)
        self.assertAlmostEqual(_parse_size_bytes("1.23 MiB"), 1.23 * 1024**2)
        self.assertAlmostEqual(_parse_size_bytes("132.34 KiB"), 132.34 * 1024)
        self.assertAlmostEqual(_parse_size_bytes("4.2 KiB"), 4.2 * 1024)
        self.assertAlmostEqual(_parse_size_bytes("8.1 KiB"), 8.1 * 1024)
        self.assertAlmostEqual(_parse_size_bytes("1 KB"), 1000)  # SI
        self.assertAlmostEqual(_parse_size_bytes("0 B"), 0)

    def test_suffix_and_garbage(self):
        self.assertAlmostEqual(_parse_size_bytes("10.0 KiB+"), 10.0 * 1024)  # incomplete "+"
        self.assertEqual(_parse_size_bytes(""), 0)
        self.assertEqual(_parse_size_bytes(None), 0)
        self.assertEqual(_parse_size_bytes("not a size"), 0)
        self.assertEqual(_parse_size_bytes("1.0 XB"), 1.0)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GroupHeaderTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_header_format(self):
        pkg = _child("package", "QBittorrent", selected=True, size="1.0 MiB")
        dep = _child("dependency", "libtorrent-rasterbar", selected=True, size="1.0 KiB", source_pkg="QBittorrent")
        leftovers = [
            _child(
                "leftover", "/home/user/.config/qBittorrent", selected=True, size="4.2 KiB", source_pkg="QBittorrent"
            ),
            _child(
                "leftover",
                "/home/user/.local/share/qBittorrent",
                selected=True,
                size="8.1 KiB",
                source_pkg="QBittorrent",
            ),
            _child("leftover", "/x", selected=True, size="0 B", source_pkg="QBittorrent"),
        ]
        g = PurgeGroup(package="QBittorrent", package_item=pkg, dependencies=[dep], leftovers=leftovers)
        header = self.window._purge_group_header(g)
        self.assertTrue(header.startswith("QBittorrent ("))
        self.assertIn("System Package", header)  # kind=package -> "System Package"
        self.assertIn("1 dependency", header)  # N dependency
        self.assertIn("3 leftovers", header)  # M leftover
        # aggregate size = sum of SELECTED sub-items
        total = 1.0 * 1024**2 + 1.0 * 1024 + 4.2 * 1024 + 8.1 * 1024
        from package_purger import paths

        self.assertIn(paths.format_size(int(round(total))), header)
        self.assertEqual(
            header,
            f"QBittorrent (System Package - 1 dependency - 3 leftovers - {paths.format_size(int(round(total)))})",
        )

    def test_aggregate_only_selected(self):
        pkg = _child("package", "foo", selected=True, size="1.0 MiB")
        dep = _child("dependency", "bar", selected=False, size="1.0 MiB", source_pkg="foo")
        leftover = _child("leftover", "/x/a", selected=False, size="1.0 MiB", source_pkg="foo")
        g = PurgeGroup(package="foo", package_item=pkg, dependencies=[dep], leftovers=[leftover])
        # only kind=package selected -> only its size counted
        self.assertEqual(self.window._group_selected_size(g), "1.0 MiB")
        pkg.selected = False
        self.assertEqual(self.window._group_selected_size(g), "0 B")
        dep.selected = True
        self.assertEqual(self.window._group_selected_size(g), "1.0 MiB")

    def test_aggregate_recomputed_on_toggle(self):
        pkg = _child("package", "foo", selected=True, size="1.0 MiB")
        leftover = _child("leftover", "/x/a", selected=True, size="512.0 KiB", source_pkg="foo")
        g = PurgeGroup(package="foo", package_item=pkg, leftovers=[leftover])
        self.window.purge_groups = [g]
        before = self.window._purge_group_header(g)
        # toggle leftover off -> aggregate recomputed (1.0 MiB + 512.0 KiB -> 1.0 MiB)
        check = Gtk.CheckButton()
        check.set_active(False)
        list_item = mock.Mock()
        list_item.get_item.return_value = leftover
        with (
            mock.patch.object(self.window, "_purge_update_select_button"),
            mock.patch("package_purger.gui.GLib.idle_add"),
        ):
            self.window._purge_toggle(check, list_item)
        after = self.window._purge_group_header(g)
        self.assertNotEqual(before, after)
        self.assertIn("1.0 MiB", after)

    def test_counts_reflect_kinds_and_dedup(self):
        pkg = _child("package", "foo", selected=True)
        dep = _child("dependency", "bar", selected=True, source_pkg="foo")
        lefts = [
            _child("leftover", "/x/a", selected=True, source_pkg="foo"),
            _child("leftover", "/x/b", selected=True, source_pkg="foo"),
        ]
        g = PurgeGroup(package="foo", package_item=pkg, dependencies=[dep], leftovers=lefts)
        header = self.window._purge_group_header(g)
        self.assertIn("1 dependency", header)
        self.assertIn("2 leftovers", header)
        self.assertNotIn("2 dependency", header)

    def test_ungrouped_leftover_header(self):
        g = PurgeGroup(package="", leftovers=[_child("leftover", "/x/a", selected=True, size="1.0 KiB")])
        header = self.window._purge_group_header(g)
        self.assertTrue(header.startswith("Leftovers ("))
        self.assertNotIn("System Package", header)  # no kind=package
        self.assertIn("0 dependencies", header)
        self.assertIn("1 leftover", header)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class SelectedPurgeItemsStage3Tests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def _build(self):
        prov = {
            "packages": {"foo": {"found": [], "dependencies": ["bar"], "size": "", "system_crucial": False}},
            "leftover_source": {"/x/a": "foo"},
        }
        self.window._purge_populate(["foo"], ["/x/a", "/x/a"], False, False, None, prov)
        for g in self.window.purge_groups:
            for c in g.children:
                c.selected = True

    def test_walks_groups_kind_dependency_to_pkgs(self):
        self._build()
        pkgs, leftovers = self.window._selected_purge_items()
        self.assertEqual(sorted(pkgs), ["bar", "foo"])  # kind=package + kind=dependency -> pkgs
        self.assertEqual(leftovers, [Path("/x/a")])  # kind=leftover -> paths

    def test_dedup_pkg_and_leftover(self):
        self._build()
        # duplicate kind=dependency + kind=package name collision deduped
        g = next(g for g in self.window.purge_groups if g.package == "foo")
        dup = _child("dependency", "foo", selected=True, source_pkg="foo")
        g.dependencies.append(dup)
        pkgs, leftovers = self.window._selected_purge_items()
        self.assertEqual(pkgs.count("foo"), 1)
        self.assertEqual(len(leftovers), 1)

    def test_unselected_excluded(self):
        self._build()
        for g in self.window.purge_groups:
            for c in g.children:
                c.selected = False
        self.assertEqual(self.window._selected_purge_items(), ([], []))

    def test_kind_dependency_only_selected(self):
        self._build()
        for g in self.window.purge_groups:
            for c in g.children:
                c.selected = c.kind == "dependency"
        pkgs, leftovers = self.window._selected_purge_items()
        self.assertEqual(pkgs, ["bar"])
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
