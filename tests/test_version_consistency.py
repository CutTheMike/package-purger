"""B11: version source-of-truth consistency.

The project versions itself in three places: pyproject.toml (in-repo source of
truth), importlib metadata (when installed), and the ``__version__`` fallback
in ``package_purger/__init__.py``.  Nothing enforced agreement between them.
"""

from __future__ import annotations

import os
import re
import unittest
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import package_purger

ROOT = Path(__file__).resolve().parent.parent


def _pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise AssertionError("pyproject.toml has no [project] version")
    return match.group(1)


class VersionConsistencyTests(unittest.TestCase):
    def test_pyproject_version_matches_package_fallback(self):
        # __version__ must never disagree with the in-repo source of truth.
        self.assertEqual(package_purger.__version__, _pyproject_version())

    def test_installed_metadata_agrees_when_present(self):
        try:
            installed = version("package-purger")
        except PackageNotFoundError:
            self.skipTest("package-purger not installed in this environment")
        self.assertEqual(installed, _pyproject_version())

    def test_fallback_version_is_semver_like(self):
        self.assertRegex(_pyproject_version(), r"^\d+\.\d+\.\d+")

    def test_release_tag_matches_pyproject_when_set(self):
        raw_tag = os.environ.get("RELEASE_TAG", "").strip()
        if not raw_tag:
            git_ref = os.environ.get("GITHUB_REF_NAME", "").strip()
            raw_tag = git_ref if git_ref.startswith("v") else ""
        if not raw_tag:
            self.skipTest("RELEASE_TAG (or v-prefixed GITHUB_REF_NAME) not set")
        tag_version = raw_tag.removeprefix("v")
        self.assertEqual(tag_version, _pyproject_version())


if __name__ == "__main__":
    unittest.main()
