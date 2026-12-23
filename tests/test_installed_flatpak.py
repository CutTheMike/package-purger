"""Installed tab Flatpak scanning uses existing Purge workflow."""

from __future__ import annotations

import subprocess
import unittest
from unittest import mock

from package_purger import flatpak

try:
    from package_purger.gui import PackagePurgerWindow

    GTK_AVAILABLE = True
except (Exception, SystemExit):  # no GTK/PyGObject or old runtime: skip GUI tests cleanly
    PackagePurgerWindow = None
    GTK_AVAILABLE = False


class FlatpakInstalledDetailsTests(unittest.TestCase):
    def test_installed_details_apps_only_shape(self):
        with (
            mock.patch("package_purger.flatpak.available", return_value=True),
            mock.patch("package_purger.flatpak.subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = "org.example.App\tExample\t1.0\torigin\tsystem\n"
            run.return_value.stderr = ""
            rows = flatpak.installed_details()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "org.example.App")
        self.assertEqual(rows[0]["package_type"], "flatpak")
        self.assertTrue(rows[0]["system_crucial"] is False)
        self.assertTrue(rows[0]["system"])
        self.assertFalse(rows[0]["is_orphan"])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:3], ["flatpak", "list", "--app"])

    def test_installed_details_missing_flatpak(self):
        with mock.patch("package_purger.flatpak.available", return_value=False):
            self.assertEqual(flatpak.installed_details(), [])

    def test_installed_details_timeout_returns_empty(self):
        with (
            mock.patch("package_purger.flatpak.available", return_value=True),
            mock.patch(
                "package_purger.flatpak.subprocess.run",
                side_effect=subprocess.TimeoutExpired(["flatpak"], flatpak.FLATPAK_QUERY_TIMEOUT),
            ) as run,
        ):
            self.assertEqual(flatpak.installed_details(), [])
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_QUERY_TIMEOUT)


@unittest.skipUnless(GTK_AVAILABLE, "GTK/Adw not available")
class InstalledFlatpakWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_installed_populate_flatpak_row(self):
        self.window._installed_populate(
            [
                {
                    "name": "org.example.App",
                    "version": "1",
                    "install_date": "",
                    "reason": "Flatpak",
                    "system_crucial": False,
                    "system": True,
                    "groups": "Flatpak",
                    "is_orphan": False,
                    "package_type": "flatpak",
                }
            ],
            False,
            set(),
        )
        it = self.window.installed_store.get_item(0)
        self.assertEqual(it.name, "org.example.App")
        self.assertEqual(it.reason, "Flatpak")
        self.assertEqual(it.system, "No")
        self.assertEqual(it.package_type, "flatpak")
        self.assertFalse(it.is_orphan)

    def test_installed_populate_system_crucial_row(self):
        self.window._installed_populate(
            [
                {
                    "name": "pacman",
                    "version": "",
                    "install_date": "",
                    "reason": "",
                    "system_crucial": True,
                    "system": False,
                    "groups": "base",
                    "is_orphan": False,
                    "package_type": "native",
                }
            ],
            False,
            set(),
        )
        it = self.window.installed_store.get_item(0)
        self.assertEqual(it.system, "Yes")

    def test_installed_scan_combines_pacman_and_flatpak_and_orphans(self):
        seen = {}

        def fake_idle(fn, *args):
            seen["fn"] = fn
            seen["args"] = args

        self.window._installed_pacman_supported = True
        self.window._stop_event = type("Stop", (), {"is_set": lambda self: False})()
        self.window._launch = lambda target, btn=None: target()
        with (
            mock.patch(
                "package_purger.gui.pacman.installed_details",
                return_value=[
                    {
                        "name": "pacman-pkg",
                        "version": "",
                        "install_date": "",
                        "reason": "",
                        "system_crucial": False,
                        "groups": "",
                    }
                ],
            ),
            mock.patch(
                "package_purger.gui.flatpak.installed_details",
                return_value=[
                    {
                        "name": "org.example.App",
                        "version": "",
                        "install_date": "",
                        "reason": "Flatpak",
                        "system_crucial": False,
                        "groups": "Flatpak",
                        "package_type": "flatpak",
                    }
                ],
            ),
            mock.patch("package_purger.gui.pacman.orphans", return_value=set()),
            mock.patch("package_purger.gui.GLib.idle_add", side_effect=fake_idle),
        ):
            self.window._on_installed_scan()
        details = seen["args"][0]
        self.assertEqual([d["name"] for d in details], ["pacman-pkg", "org.example.App"])

    def test_installed_add_selected_flatpak_reuses_purge_workflow(self):
        it = self.window.installed_store
        from package_purger.gui import InstalledRowItem

        row = InstalledRowItem()
        row.name = "org.example.App"
        row.selected = True
        row.package_type = "flatpak"
        it.append(row)
        with (
            mock.patch.object(self.window, "_flatpak_installed", return_value=True),
            mock.patch.object(self.window, "_auto_scan_purge") as auto,
            mock.patch.object(self.window, "_toast"),
            mock.patch.object(self.window.stack, "set_visible_child_name"),
        ):
            self.window._on_installed_add_selected()
        self.assertEqual(self.window.purge_store.get_n_items(), 1)
        pr = self.window.purge_store.get_item(0)
        self.assertEqual(pr.kind, "package")
        self.assertEqual(pr.value, "org.example.App")
        self.assertEqual(pr.package_type, "flatpak")
        self.assertEqual(pr.label, "[Flatpak] org.example.App")
        self.assertIn("flatpak uninstall -y --delete-data org.example.App", pr.tooltip)
        auto.assert_called_once()


if __name__ == "__main__":
    unittest.main()
