"""Stage 4 (purge grouped review plan): safety (unchanged principles).

- keep _on_purge_delete_selected; pacman -Rns (remove_orphans=True) vs -Rn (False)
- kind=dependency re-introduces -Rns double-remove risk; ordering +
  pacman.is_installed filtering + explicit-vs-auto distinction
- snapshot/trash safety retained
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
    from package_purger import operations, pacman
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



def _child(kind, value, selected=True):
    it = PurgeRowItem()
    it.kind = kind
    it.value = value
    it.selected = selected
    return it


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class OrderedRemoveTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_dedup_and_explicit_before_auto(self):
        ordered = self.window._ordered_remove_pkgs(
            ["dep", "foo", "foo", "dep", "bar"],
            kind_of={"dep": "dependency", "foo": "package", "bar": "package"},
            remove_orphans=True,
        )
        self.assertEqual(ordered, ["foo", "bar", "dep"])  # kind=package explicit first, dedup

    def test_unknown_kind_treated_explicit(self):
        self.assertEqual(self.window._ordered_remove_pkgs(["a", "b"], kind_of={}), ["a", "b"])

    def test_selected_purge_pkgs_kinds(self):
        pkg = _child("package", "foo")
        dep = _child("dependency", "bar")
        leftover = _child("leftover", "/x/a")
        self.window.purge_groups = [
            PurgeGroup(package="foo", package_item=pkg, dependencies=[dep], leftovers=[leftover])
        ]
        self.assertEqual(self.window._selected_purge_pkgs_kinds(), [("foo", "package"), ("bar", "dependency")])

    def test_on_purge_delete_selected_orders_and_applies_safety(self):
        pkg = _child("package", "foo")
        dep = _child("dependency", "bar")
        self.window.purge_groups = [PurgeGroup(package="foo", package_item=pkg, dependencies=[dep])]
        with (
            mock.patch.object(
                self.window,
                "_purge_options",
                return_value={
                    "dry": True,
                    "include_system": True,
                    "deep": False,
                    "force": False,
                    "trash": False,
                    "orphans": True,
                    "max_results": 200,
                    "max_depth": 3,
                },
            ),
            mock.patch.object(self.window, "_start_purge_delete") as start,
        ):
            self.window._on_purge_delete_selected()
        args = start.call_args[0]
        pkgs = args[0]
        self.assertEqual(pkgs, ["foo", "bar"])  # explicit kind=package before kind=dependency
        self.assertTrue(args[2]["orphans"])  # -Rns (remove_orphans=True) preserved

    def test_remove_orphans_maps_to_rns_vs_rn(self):
        # -Rns (remove_orphans=True) vs -Rn (False) retained
        self.assertIn("-Rns", pacman._remove_cmd_str("pacman", "foo", True))
        self.assertIn("-Rn", pacman._remove_cmd_str("pacman", "foo", False))

    def test_pacman_is_installed_filtering_in_operations(self):
        # not-installed kind=package/kind=dependency -> no pacman.remove_package call
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.CRITICAL_PACKAGES", set()),
            mock.patch("package_purger.operations.pacman.remove_package") as remove,
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=[]),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.pacman.orphans", return_value=[]),
            mock.patch("package_purger.operations.scanner.find_leftovers", return_value=[]),
            mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "ok")),
            mock.patch("package_purger.operations._flatpak_installed", return_value=False),
        ):
            operations.remove_packages(
                ["not-installed-pkg"],
                dry_run=True,
                yes=True,
                remove_orphans=True,
                leftover_paths=[],
                log=lambda *a, **k: None,
            )
        remove.assert_not_called()

    def test_kind_dependency_not_double_removed_operations_rechecks_is_installed(self):
        # operations re-checks pacman.is_installed per pkg + final pacman.orphans()
        installed = {"foo", "bar"}
        calls = []

        def fake_is_installed(name):
            return name in installed

        def fake_remove(name, dry, remove_orphans=True, force_system=False):
            calls.append(name)
            installed.discard(name)
            # -Rns: orphan 'bar' removed automatically after 'foo' when explicit kind=dependency
            if name == "foo" and remove_orphans:
                installed.discard("bar")
            return True, "removed"

        with (
            mock.patch("package_purger.operations.pacman.is_installed", side_effect=fake_is_installed),
            mock.patch("package_purger.operations.pacman.CRITICAL_PACKAGES", set()),
            mock.patch("package_purger.operations.pacman.remove_package", side_effect=fake_remove),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=[]),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.pacman.orphans", return_value=[]),
            mock.patch("package_purger.operations.scanner.find_leftovers", return_value=[]),
            mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "ok")),
            mock.patch("package_purger.operations._flatpak_installed", return_value=False),
        ):
            operations.remove_packages(
                ["foo", "bar"], dry_run=True, yes=True, remove_orphans=True, leftover_paths=[], log=lambda *a, **k: None
            )
        # explicit kind=package + kind=dependency ordered; 'bar' auto-removed by -Rns after 'foo'
        # re-checked -> not double-removed (pacman.remove_package called once for 'bar' at most)
        self.assertLessEqual(calls.count("bar"), 1)
        self.assertIn("foo", calls)

    def test_on_purge_delete_selected_keeps_snapshot_trash_and_confirm(self):
        # snapshot/trash safety + confirm + _run_privileged retained
        pkg = _child("package", "foo")
        self.window.purge_groups = [PurgeGroup(package="foo", package_item=pkg)]
        with (
            mock.patch.object(
                self.window,
                "_purge_options",
                return_value={
                    "dry": False,
                    "include_system": True,
                    "deep": False,
                    "force": False,
                    "trash": True,
                    "orphans": False,
                    "max_results": 200,
                    "max_depth": 3,
                },
            ),
            mock.patch("package_purger.gui.app_config.gui_settings", return_value={"ask_before_delete": True}),
            mock.patch.object(self.window, "purge_snapshot") as snap,
            mock.patch.object(self.window, "_confirm_delete") as confirm,
            mock.patch.object(self.window, "_snapshot_choice") as choice,
        ):
            snap.get_active.return_value = False
            self.window._on_purge_delete_selected()
        # not trash-only-with-no-pkgs; snapshot-choice path retained
        self.assertTrue(choice.called or confirm.called)


if __name__ == "__main__":
    unittest.main()
