"""Phase 4 candidate precision tests for package-purger."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import candidates


class CandidatePrecisionTests(unittest.TestCase):
    def test_expand_strips_package_prefix(self):
        self.assertIn("requests", candidates.expand("python-requests"))

    def test_expand_keeps_original_name(self):
        self.assertIn("firefox", candidates.expand("firefox"))

    def test_simple_candidates_filters_dangerous_names(self):
        self.assertEqual(candidates.simple_candidates("etc"), set())

    def test_desktop_alias_uses_basename_for_icon_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            desktop = Path(tmp) / "example.desktop"
            desktop.write_text(
                "[Desktop Entry]\n"
                "Name=Example\n"
                "Icon=/usr/share/icons/hicolor/48x48/apps/example.png\n"
                "Exec=/usr/bin/example --flag\n"
            )
            aliases = candidates.desktop_aliases_from_files([str(desktop)])
            self.assertIn("example", aliases)
            self.assertNotIn("/usr/share/icons/hicolor/48x48/apps/example.png", aliases)

    def test_desktop_alias_extracts_startup_wm_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            desktop = Path(tmp) / "example.desktop"
            desktop.write_text("[Desktop Entry]\nStartupWMClass=Example App\n")
            aliases = candidates.desktop_aliases_from_files([str(desktop)])
            self.assertIn("example-app", aliases)

    def test_candidates_for_package_prefers_provided_names(self):
        with (
            mock.patch(
                "package_purger.candidates.pacman.package_info",
                return_value={
                    "Provides": "example-bin",
                    "Replaces": "old-example",
                },
            ),
            mock.patch("package_purger.candidates.pacman.package_files", return_value=[]),
            mock.patch("package_purger.candidates.pacman.cached_package_files", return_value=[]),
        ):
            result = candidates.candidates_for_package("example")
            self.assertIn("example", result)
            self.assertIn("example-bin", result)
            self.assertIn("old-example", result)

    def test_known_dangerous_candidate_not_added_from_prefix(self):
        # "lib" prefix stripping must not create a dangerous standalone root name.
        self.assertNotIn("etc", candidates.expand("libetc"))


if __name__ == "__main__":
    unittest.main()
