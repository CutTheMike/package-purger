"""AUD-6: package-purger --version."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import __version__, cli


class VersionFlagTests(unittest.TestCase):
    def test_version_prints_and_exits_zero_without_command(self):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(cli, "setup_logging"), mock.patch.object(cli, "install_excepthook"), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as raised:
                cli.main(["--version"])
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"Package Purger {__version__}")
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
