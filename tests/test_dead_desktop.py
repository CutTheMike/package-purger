from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from package_purger import scanner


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


if __name__ == "__main__":
    unittest.main()
