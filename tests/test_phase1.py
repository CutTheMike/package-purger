"""Phase 1 safety tests for package-purger.

These tests use disposable temporary directories and never touch real user data.
"""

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

from package_purger import appimage, paths, purger


class DisposableHomeMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-phase1-")
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        (self.home / ".config").mkdir()
        (self.home / ".local" / "share").mkdir(parents=True)
        (self.home / ".cache").mkdir()
        (self.home / ".var").mkdir()
        self.logdir = Path(self._tmp.name) / "logs"
        self.logdir.mkdir()
        self._old_env = {
            "HOME": os.environ.get("HOME"),
            "XDG_DATA_HOME": os.environ.get("XDG_DATA_HOME"),
            "PACKAGE_PURGER_LOG_DIR": os.environ.get("PACKAGE_PURGER_LOG_DIR"),
            "PACKAGE_PURGER_OS_RELEASE": os.environ.get("PACKAGE_PURGER_OS_RELEASE"),
        }
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")
        os.environ["PACKAGE_PURGER_LOG_DIR"] = str(self.logdir)
        os.environ["PACKAGE_PURGER_OS_RELEASE"] = "/etc/os-release"

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()


class TestPaths(DisposableHomeMixin, unittest.TestCase):
    def test_allowed_child(self):
        root = self.home / ".config"
        target = root / "example"
        target.mkdir()
        self.assertTrue(paths.is_within_allowed(target, paths.all_roots(include_system=False)))
        self.assertFalse(paths.is_within_allowed(root, paths.all_roots(include_system=False)))

    def test_outside_rejected(self):
        target = self.home / "not-a-root" / "example"
        target.parent.mkdir()
        target.touch()
        self.assertFalse(paths.is_within_allowed(target, paths.all_roots(include_system=False)))

    def test_symlink_escape_rejected(self):
        link = self.home / ".config" / "escape"
        link.symlink_to("/etc")
        self.assertFalse(paths.is_within_allowed(link, paths.all_roots(include_system=False)))


class TestPurger(DisposableHomeMixin, unittest.TestCase):
    def test_dry_run_does_not_delete(self):
        target = self.home / ".config" / "dry-run-target"
        target.mkdir()
        ok, msg = purger.delete_path(target, dry_run=True)
        self.assertTrue(ok)
        self.assertTrue(target.exists())

    def test_real_delete_removes_disposable_path(self):
        target = self.home / ".config" / "real-delete-target"
        target.mkdir()
        (target / "file.txt").write_text("x")
        ok, msg = purger.delete_path(target, dry_run=False)
        self.assertTrue(ok, msg)
        self.assertFalse(target.exists())

    def test_root_itself_refused(self):
        root = self.home / ".config"
        ok, msg = purger.delete_path(root, dry_run=False)
        self.assertFalse(ok)
        self.assertTrue(root.exists())

    def test_outside_allowed_refused(self):
        target = self.home / "outside"
        target.mkdir()
        ok, msg = purger.delete_path(target, dry_run=False)
        self.assertFalse(ok)
        self.assertTrue(target.exists())


class TestAppImageSafeRemove(DisposableHomeMixin, unittest.TestCase):
    def test_dry_run_keeps_file(self):
        target = self.home / ".config" / "appimage-dry-run.AppImage"
        target.write_text("x")
        target.chmod(0o755)
        result = appimage._safe_remove(target, dry=True)
        self.assertTrue(result)
        self.assertTrue(target.exists())

    def test_real_delete_removes_disposable_file(self):
        target = self.home / ".config" / "appimage-real-delete.AppImage"
        target.write_text("x")
        target.chmod(0o755)
        result = appimage._safe_remove(target, dry=False)
        self.assertTrue(result)
        self.assertFalse(target.exists())

    def test_protected_root_kept(self):
        result = appimage._safe_remove(self.home, dry=False)
        # C13: a skipped/protected path is NOT reported as success.
        self.assertFalse(result)
        self.assertTrue(self.home.exists())


class TestCLIDryRun(DisposableHomeMixin, unittest.TestCase):
    def _run_cli(self, *args):
        env = dict(os.environ)
        return subprocess.run(
            [sys.executable, "-m", "package_purger", *args],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
        )

    def test_dry_run_keeps_leftover(self):
        target = self.home / ".config" / "cli-dry-run-pkg"
        target.mkdir()
        cp = self._run_cli("purge", "--dry-run", "--yes", "--user-only", "cli-dry-run-pkg")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertTrue(target.exists())

    def test_real_cli_delete_removes_disposable_leftover(self):
        target = self.home / ".config" / "cli-real-delete-pkg"
        target.mkdir()
        cp = self._run_cli("purge", "--yes", "--user-only", "cli-real-delete-pkg")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
