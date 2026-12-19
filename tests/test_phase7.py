"""Remaining integration and interaction tests for package-purger."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow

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


from package_purger import pacman


class CLIIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-phase7-")
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        (self.home / ".config").mkdir()
        self._old = {
            "HOME": os.environ.get("HOME"),
            "PACKAGE_PURGER_OS_RELEASE": os.environ.get("PACKAGE_PURGER_OS_RELEASE"),
            "PACKAGE_PURGER_LOG_DIR": os.environ.get("PACKAGE_PURGER_LOG_DIR"),
        }
        os.environ["HOME"] = str(self.home)
        os.environ["PACKAGE_PURGER_OS_RELEASE"] = "/etc/os-release"
        os.environ["PACKAGE_PURGER_LOG_DIR"] = str(Path(self._tmp.name) / "logs")

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "package_purger", *args],
            cwd=ROOT,
            env=dict(os.environ),
            text=True,
            capture_output=True,
        )

    def test_remove_dry_run_installed_package(self):
        installed = sorted(pacman.installed_packages())
        if not installed:
            self.skipTest("no installed packages available")
        pkg = installed[0]
        cp = self._run_cli("remove", "--dry-run", "--yes", "--user-only", pkg)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("dry-run", cp.stdout + cp.stderr)

    def test_scan_max_results_option(self):
        cp = self._run_cli("scan", "--user-only", "--max-results", "1")
        self.assertEqual(cp.returncode, 0, cp.stderr)


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GUIInteractionTests(unittest.TestCase):
    def test_nothing_selected_does_not_crash(self):
        window = PackagePurgerWindow()
        captured = []
        window._toast = lambda text, timeout=None: captured.append(text)
        window._on_purge_delete_selected()
        self.assertTrue(any("Nothing selected" in text for text in captured))


if __name__ == "__main__":
    unittest.main()
