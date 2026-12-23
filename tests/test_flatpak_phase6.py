"""Phase 6: Flatpak unused-runtime / orphan cleanup."""

from __future__ import annotations

import subprocess
import unittest
from unittest import mock

from package_purger import flatpak, operations
from package_purger.cli import build_parser


class FlatpakUnusedTests(unittest.TestCase):
    def test_unused_runtimes_list(self):
        with mock.patch("package_purger.flatpak.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "org.freedesktop.Platform\norg.freedesktop.Sdk\n"
            run.return_value.stderr = ""
            ids = flatpak.unused_runtimes()
        self.assertEqual(ids, ["org.freedesktop.Platform", "org.freedesktop.Sdk"])
        self.assertEqual(run.call_args.args[0], ["flatpak", "list", "--unused", "--columns=application"])

    def test_unused_runtimes_missing_flatpak(self):
        with mock.patch("package_purger.flatpak.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(flatpak.unused_runtimes(), [])

    def test_unused_runtimes_timeout_returns_empty(self):
        with mock.patch(
            "package_purger.flatpak.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["flatpak"], flatpak.FLATPAK_QUERY_TIMEOUT),
        ) as run:
            self.assertEqual(flatpak.unused_runtimes(), [])
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_QUERY_TIMEOUT)

    def test_uninstall_unused_timeout_fails(self):
        with mock.patch(
            "package_purger.flatpak.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["flatpak"], flatpak.FLATPAK_UNINSTALL_TIMEOUT),
        ) as run:
            ok, msg = flatpak.uninstall_unused(dry_run=False)
        self.assertFalse(ok)
        self.assertIn("timed out", msg)
        self.assertEqual(run.call_args.kwargs["timeout"], flatpak.FLATPAK_UNINSTALL_TIMEOUT)

    def test_uninstall_unused_dry_run(self):
        with mock.patch("package_purger.flatpak.subprocess.run") as run:
            ok, msg = flatpak.uninstall_unused(dry_run=True)
        self.assertTrue(ok)
        self.assertIn("dry-run: flatpak uninstall -y --unused", msg)
        run.assert_not_called()

    def test_uninstall_unused_real(self):
        with mock.patch("package_purger.flatpak.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stderr = ""
            run.return_value.stdout = ""
            ok, msg = flatpak.uninstall_unused(dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(run.call_args.args[0], ["flatpak", "uninstall", "-y", "--unused"])

    def test_remove_packages_remove_orphans_includes_flatpak_unused(self):
        with (
            mock.patch("package_purger.operations.pacman.is_installed", return_value=False),
            mock.patch("package_purger.operations.pacman.CRITICAL_PACKAGES", set()),
            mock.patch("package_purger.operations.pacman.installed_packages", return_value=set()),
            mock.patch("package_purger.operations.pacman.other_owner", return_value=None),
            mock.patch("package_purger.operations.pacman.orphans", return_value=[]),
            mock.patch("package_purger.operations.appimage.find_appimages", return_value=[]),
            mock.patch("package_purger.operations.scanner.find_leftovers", return_value=[]),
            mock.patch("package_purger.operations._flatpak_installed", return_value=False),
            mock.patch("package_purger.operations.purger.delete_path", return_value=(True, "ok")),
            mock.patch("package_purger.operations.flatpak.unused_runtimes", return_value=["org.freedesktop.Platform"]),
            mock.patch(
                "package_purger.operations.flatpak.uninstall_unused", return_value=(True, "removed")
            ) as uninstall,
        ):
            rc = operations.remove_packages(["demo"], dry_run=False, yes=True, remove_orphans=True, log=lambda _: None)
        self.assertEqual(rc, 0)
        uninstall.assert_called_once_with(False)

    def test_cli_orphans_subcommand_exists(self):
        parser = build_parser()
        args = parser.parse_args(["orphans", "--dry-run"])
        self.assertTrue(args.dry_run)


if __name__ == "__main__":
    unittest.main()
