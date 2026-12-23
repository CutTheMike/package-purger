from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from package_purger import appimage, paths, scanner


class DeadDesktopTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-dead-desktop-")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_desktop(self, name: str, body: str) -> Path:
        path = self.root / name
        path.write_text(body, encoding="utf-8")
        return path

    def scan(self) -> list[Path]:
        return scanner.scan_dead_desktop_files(roots=[self.root], include_system=False)

    def test_finds_missing_exec_and_try_exec_targets(self) -> None:
        missing_exec = self.write_desktop(
            "missing-exec.desktop",
            "[Desktop Entry]\nType=Application\nName=Missing\nExec=/definitely/missing/package-purger-bin\n",
        )
        missing_try_exec = self.write_desktop(
            "missing-try-exec.desktop",
            "[Desktop Entry]\nType=Application\nName=Missing\nExec=/bin/sh\nTryExec=/definitely/missing/package-purger-bin\n",
        )
        missing_entry_exec = self.write_desktop(
            "missing-entry-exec.desktop",
            "[Desktop Entry]\nType=Application\nName=Missing\n",
        )

        self.assertEqual(self.scan(), sorted([missing_exec, missing_try_exec, missing_entry_exec]))

    def test_keeps_working_launchers_and_other_entry_types(self) -> None:
        self.write_desktop("working.desktop", "[Desktop Entry]\nType=Application\nName=Working\nExec=/bin/sh %U\n")
        self.write_desktop("link.desktop", "[Desktop Entry]\nType=Link\nName=Link\nURL=https://example.com\n")
        self.write_desktop(
            "hidden.desktop",
            "[Desktop Entry]\nType=Application\nName=Hidden\nHidden=true\nExec=/definitely/missing/package-purger-bin\n",
        )
        self.write_desktop(
            "dbus.desktop",
            "[Desktop Entry]\nType=Application\nName=D-Bus\nDBusActivatable=true\n",
        )
        self.write_desktop(
            "grouped.desktop",
            "[Desktop Entry]\nType=Application\nName=Working\nExec=/bin/sh\n"
            "[Desktop Action Other]\nExec=/definitely/missing/package-purger-bin\n",
        )

        self.assertEqual(self.scan(), [])

    def test_finds_broken_desktop_symlink(self) -> None:
        link = self.root / "broken.desktop"
        os.symlink(self.root / "missing-target", link)

        self.assertEqual(self.scan(), [link])

    def test_stop_condition_is_honored(self) -> None:
        self.write_desktop(
            "missing.desktop",
            "[Desktop Entry]\nType=Application\nName=Missing\nExec=/definitely/missing/package-purger-bin\n",
        )

        self.assertEqual(scanner.scan_dead_desktop_files(roots=[self.root], should_stop=lambda: True), [])

    def test_dead_desktop_roots_follow_invoking_home_and_xdg_dirs(self) -> None:
        home = self.root / "home"
        home.mkdir()
        data_dirs = f"{self.root / 'one'}:/usr/local/share"
        with (
            mock.patch.object(paths, "invoking_home", return_value=home),
            mock.patch.dict(
                os.environ,
                {"XDG_DATA_HOME": "", "XDG_DATA_DIRS": data_dirs},
                clear=False,
            ),
        ):
            roots = scanner.dead_desktop_roots(include_system=True)
        self.assertIn(home / ".local" / "share" / "applications", roots)
        self.assertIn(home / ".local" / "share" / "flatpak" / "exports" / "share" / "applications", roots)
        self.assertIn(self.root / "one" / "applications", roots)
        self.assertIn(Path("/usr/local/share/applications"), roots)
        self.assertIn(Path("/etc/xdg/applications"), roots)
        self.assertNotIn(self.root / "one", roots)

    def test_dead_desktop_roots_ignore_root_xdg_under_sudo(self) -> None:
        home = self.root / "home"
        home.mkdir()
        with (
            mock.patch.object(paths, "invoking_home", return_value=home),
            mock.patch.dict(
                os.environ,
                {"XDG_DATA_HOME": "/root/.local/share", "XDG_DATA_DIRS": "/usr/share"},
                clear=False,
            ),
        ):
            roots = scanner.dead_desktop_roots(include_system=False)
        self.assertIn(home / ".local" / "share" / "applications", roots)
        self.assertNotIn(Path("/root/.local/share/applications"), roots)

    def test_scan_removed_appimages_uses_invoking_home(self) -> None:
        home = self.root / "home"
        downloads = home / "Downloads"
        downloads.mkdir(parents=True)
        sidecar = downloads / "Foo.AppImage.home"
        sidecar.write_text("state")
        with (
            mock.patch.object(paths, "invoking_home", return_value=home),
            mock.patch.object(appimage, "scan_all_appimages", return_value=[]),
            mock.patch.dict(
                os.environ,
                {"XDG_DATA_HOME": str(home / ".local" / "share")},
                clear=False,
            ),
        ):
            result = scanner.scan_removed_appimages(include_system=False)
        self.assertIn(sidecar, result.get("Foo.AppImage", []))


if __name__ == "__main__":
    unittest.main()
