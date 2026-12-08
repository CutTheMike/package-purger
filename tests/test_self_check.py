"""Wire the legacy self-check script into the default test run."""

import subprocess
import sys
import unittest
from pathlib import Path


class SelfCheckTests(unittest.TestCase):
    def test_self_check_ok(self):
        root = Path(__file__).resolve().parents[1]
        cp = subprocess.run(
            [sys.executable, str(root / "tests" / "self_check.py")],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
