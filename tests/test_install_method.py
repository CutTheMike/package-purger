"""Tests for install-method auto-detection (Settings -> About)."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from package_purger import install_method


class InstallMethodTests(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()
        # Strip anything that would short-circuit detection in tests.
        for key in ("APPIMAGE", "APPDIR", "FLATPAK_ID", "SNAP", "SNAP_NAME"):
            os.environ.pop(key, None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_appimage_env(self):
        os.environ["APPIMAGE"] = "/home/user/Apps/Package-Purger.AppImage"
        info = install_method.detect_install_method()
        self.assertEqual(info["method"], "AppImage")
        self.assertEqual(info["detail"], "/home/user/Apps/Package-Purger.AppImage")

    def test_appimage_appdir_env(self):
        os.environ["APPDIR"] = "/tmp/.mount_PackagePurgerXXXX"
        info = install_method.detect_install_method()
        self.assertEqual(info["method"], "AppImage")

    def test_appimage_argv0(self):
        with mock.patch.object(sys, "argv", ["/opt/Package-Purger.AppImage"]):
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "AppImage")

    def test_flatpak_env(self):
        os.environ["FLATPAK_ID"] = "com.packagepurger.Gui"
        info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Flatpak")
        self.assertEqual(info["detail"], "com.packagepurger.Gui")

    def test_flatpak_info_file(self):
        with mock.patch.object(install_method, "FLATPAK_INFO_FILE") as f:
            f.exists.return_value = True
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Flatpak")

    def test_snap(self):
        os.environ["SNAP_NAME"] = "package-purger"
        info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Snap")

    def test_appimage_wins_over_flatpak(self):
        os.environ["APPIMAGE"] = "/x/y.AppImage"
        os.environ["FLATPAK_ID"] = "com.packagepurger.Gui"
        self.assertEqual(install_method.detect_install_method()["method"], "AppImage")

    def test_dpkg(self):
        with (
            mock.patch.object(
                install_method, "_which", side_effect=lambda n: "/usr/bin/" + n if n == "dpkg-query" else None
            ),
            mock.patch.object(install_method, "_run_ok", return_value=(True, "install ok installed 1.0.0")),
        ):
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Debian package (.deb)")
        self.assertEqual(info["detail"], "1.0.0")

    def test_rpm(self):
        with (
            mock.patch.object(install_method, "_which", side_effect=lambda n: "/usr/bin/rpm" if n == "rpm" else None),
            mock.patch.object(install_method, "_run_ok", return_value=(True, "1.0.0")),
        ):
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "RPM package (.rpm)")

    def test_pacman(self):
        with (
            mock.patch.object(
                install_method, "_which", side_effect=lambda n: "/usr/bin/pacman" if n == "pacman" else None
            ),
            mock.patch.object(install_method, "_run_ok", return_value=(True, "package-purger 1.0.0-1")),
        ):
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Arch package")
        self.assertEqual(info["detail"], "1.0.0-1")

    def test_apk(self):
        with (
            mock.patch.object(install_method, "_which", side_effect=lambda n: "/sbin/apk" if n == "apk" else None),
            mock.patch.object(install_method, "_run_ok", return_value=(True, "package-purger")),
        ):
            info = install_method.detect_install_method()
        self.assertEqual(info["method"], "Alpine package (.apk)")

    def test_label(self):
        self.assertEqual(install_method.install_method_label({"method": "Flatpak", "detail": "x"}), "Flatpak (x)")
        self.assertEqual(install_method.install_method_label({"method": "AppImage", "detail": None}), "AppImage")

    def test_result_shape(self):
        info = install_method.detect_install_method()
        self.assertIn("method", info)
        self.assertIn("detail", info)
        self.assertIsInstance(info["method"], str)
        self.assertTrue(info["method"])


if __name__ == "__main__":
    unittest.main()
