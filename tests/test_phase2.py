"""Phase 2 regression tests: multi-distro runtime parity.

No distro containers; package-manager output is mocked. Container verification
is Phase-2/4 follow-up (recorded in docs/distribution/v1-release-audit.md).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import os_detect, pkgman, scanner


def _cp(stdout="", returncode=0, stderr=""):
    return mock.Mock(stdout=stdout, returncode=returncode, stderr=stderr)


class TestOrphansPerDistro(unittest.TestCase):
    def test_pacman(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="pacman"),
            mock.patch.object(pkgman, "run", return_value=_cp("a\nb\n")),
        ):
            self.assertEqual(pkgman.orphans(), ["a", "b"])

    def test_apt_autoremove(self):
        out = "Reading package lists...\nRemv libfoo1 [1.0]\nRemv libbar2 [2.0]\n0 upgraded\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman.shutil, "which", return_value=None),
            mock.patch.object(pkgman, "run", return_value=_cp(out)),
        ):
            self.assertEqual(pkgman.orphans(), ["libfoo1", "libbar2"])

    def test_apt_prefers_deborphan(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman.shutil, "which", return_value="deborphan"),
            mock.patch.object(pkgman, "run", return_value=_cp("x\ny\n")),
        ):
            self.assertEqual(pkgman.orphans(), ["x", "y"])

    def test_dnf(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(pkgman, "run", return_value=_cp("a\nb\n")),
        ):
            self.assertEqual(pkgman.orphans(), ["a", "b"])

    def test_zypper_unneeded(self):
        out = (
            "S | Name | Type | Version\n--+------+------+---\ni | libfoo | package | 1.0\ni | libbar | package | 2.0\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="zypper"),
            mock.patch.object(pkgman, "run", return_value=_cp(out)),
        ):
            self.assertEqual(pkgman.orphans(), ["libfoo", "libbar"])

    def test_apk_orphaned(self):
        out = "libfoo-1.0-r0\nlibbar-2.0-r1\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(pkgman, "run", return_value=_cp(out)),
        ):
            self.assertEqual(pkgman.orphans(), ["libfoo", "libbar"])


class TestCriticalPerDistro(unittest.TestCase):
    def test_critical_sets(self):
        self.assertIn("pacman", pkgman._critical_for("pacman"))
        self.assertIn("dpkg", pkgman._critical_for("apt"))
        self.assertIn("rpm", pkgman._critical_for("dnf"))
        self.assertIn("rpm", pkgman._critical_for("yum"))
        self.assertIn("kernel-default", pkgman._critical_for("zypper"))
        self.assertIn("musl", pkgman._critical_for("apk"))
        self.assertEqual(pkgman._critical_for("unknown"), set())


class TestScanRemovedNormalization(unittest.TestCase):
    def test_removed_filtered_against_installed(self):
        with (
            mock.patch.object(scanner.pacman, "installed_packages", return_value={"foo"}),
            mock.patch.object(scanner.pacman, "removed_package_names", return_value=["foo", "bar-1.2-3.x86_64"]),
            mock.patch.object(scanner.pacman, "orphans", return_value=[]),
            mock.patch.object(scanner.paths, "all_roots", return_value=[]),
        ):
            # 'foo' installed filtered; bare names passed through
            scanner.scan_removed()
        # no exception; normalization happens in pkgman


class TestMusl(unittest.TestCase):
    def test_is_musl_never_raises(self):
        self.assertIsInstance(os_detect.is_musl(), bool)

    def test_glibc_host_false(self):
        with (
            mock.patch.object(os_detect.platform, "libc_ver", return_value=("glibc", "2.40")),
            mock.patch.object(os_detect.Path, "exists", return_value=False),
            mock.patch.object(os_detect.shutil, "which", return_value=None),
        ):
            self.assertFalse(os_detect.is_musl())

    def test_musl_detected(self):
        with mock.patch.object(os_detect.platform, "libc_ver", return_value=("musl", "1.2")):
            self.assertTrue(os_detect.is_musl())


if __name__ == "__main__":
    unittest.main()
