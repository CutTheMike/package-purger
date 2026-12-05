"""Phase 5 scan limit and robustness tests for package-purger."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import scanner


class ScanLimitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-phase5-")
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        (self.home / ".config").mkdir()
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self._tmp.cleanup()

    def _make_many(self, count):
        root = self.home / ".config"
        for i in range(count):
            (root / f"leftover-{i:03d}").mkdir()

    def test_max_results_caps_output(self):
        self._make_many(10)
        roots = [self.home / ".config"]
        result = scanner.find_leftovers({"leftover"}, roots, deep=False, max_results=3)
        self.assertEqual(len(result), 3)

    def test_max_depth_prevents_deep_matches(self):
        deep_dir = self.home / ".config" / "a" / "b" / "c" / "d"
        deep_dir.mkdir(parents=True)
        (deep_dir / "needle").mkdir()
        roots = [self.home / ".config"]
        shallow = scanner.find_leftovers({"needle"}, roots, deep=True, max_results=10, max_depth=1)
        self.assertEqual(shallow, [])
        deep = scanner.find_leftovers({"needle"}, roots, deep=True, max_results=10, max_depth=4)
        self.assertEqual(len(deep), 1)

    def test_symlink_loop_does_not_hang(self):
        root = self.home / ".config"
        loop = root / "loop"
        loop.mkdir()
        (loop / "self").symlink_to(loop)
        (root / "needle").mkdir()
        result = scanner.find_leftovers({"needle"}, [root], deep=True, max_results=10, max_depth=5)
        self.assertEqual([p.name for p in result], ["needle"])

    def test_permission_error_is_handled(self):
        root = self.home / ".config"
        protected = root / "protected"
        protected.mkdir()
        (protected / "needle").mkdir()
        try:
            protected.chmod(0o000)
            result = scanner.find_leftovers({"needle"}, [root], deep=True, max_results=10, max_depth=5)
            self.assertIsInstance(result, list)
        finally:
            protected.chmod(0o755)


if __name__ == "__main__":
    unittest.main()
