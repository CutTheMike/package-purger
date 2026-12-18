"""WS-5 regression fixtures: os-release table and package-manager output."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import os_detect, pkgman, trash


OS_RELEASE_ROWS = [
    (
        "arch",
        'NAME="Arch Linux"\nPRETTY_NAME="Arch Linux"\nID=arch\nBUILD_ID=rolling\n',
        "arch",
        "pacman",
    ),
    (
        "debian",
        'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nNAME="Debian GNU/Linux"\n'
        'VERSION_ID="13"\nVERSION="13 (trixie)"\nID=debian\n',
        "debian",
        "apt",
    ),
    (
        "ubuntu",
        'PRETTY_NAME="Ubuntu 24.04.3 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\n'
        "ID=ubuntu\nID_LIKE=debian\nUBUNTU_CODENAME=noble\n",
        "debian",
        "apt",
    ),
    (
        "fedora",
        'NAME="Fedora Linux"\nVERSION="44 (Workstation Edition)"\nID=fedora\nVERSION_ID=44\n',
        "fedora",
        "dnf",
    ),
    (
        "opensuse-tumbleweed",
        'NAME="openSUSE Tumbleweed"\nID="opensuse-tumbleweed"\n'
        'ID_LIKE="opensuse suse"\nVERSION_ID="20261201"\n',
        "suse",
        "zypper",
    ),
    (
        "opensuse-leap",
        'NAME="openSUSE Leap"\nVERSION="15.6"\nID="opensuse-leap"\n'
        'ID_LIKE="suse opensuse"\nVERSION_ID="15.6"\n',
        "suse",
        "zypper",
    ),
    (
        "alpine",
        'NAME="Alpine Linux"\nID=alpine\nVERSION_ID=3.23.0\nPRETTY_NAME="Alpine Linux v3.23"\n',
        "alpine",
        "apk",
    ),
    ("rhel", 'ID="rhel"\nID_LIKE="fedora"\n', "fedora", "dnf"),
    ("rocky", 'ID="rocky"\nID_LIKE="rhel centos fedora"\n', "fedora", "dnf"),
    ("alma", 'ID="almalinux"\nID_LIKE="rhel centos fedora"\n', "fedora", "dnf"),
    ("pop", 'ID=pop\nID_LIKE="ubuntu debian"\n', "debian", "apt"),
    ("mint", 'ID=linuxmint\nID_LIKE="ubuntu debian"\n', "debian", "apt"),
    ("kali", 'ID=kali\nID_LIKE=debian\n', "debian", "apt"),
    ("raspberry", 'ID=raspbian\nID_LIKE=debian\n', "debian", "apt"),
    ("nobara", 'ID=nobara\nID_LIKE="fedora"\n', "fedora", "dnf"),
    ("bazzite", 'ID=bazzite\nID_LIKE="fedora"\n', "fedora", "dnf"),
    ("cachyos", 'ID=cachyos\nID_LIKE=arch\n', "arch", "pacman"),
    ("manjaro", 'ID=manjaro\nID_LIKE=arch\n', "arch", "pacman"),
]


class OsReleaseFixturesTests(unittest.TestCase):
    def test_all_distro_families_and_managers(self):
        with tempfile.TemporaryDirectory() as tmp:
            osrel = Path(tmp) / "os-release"
            for name, body, family, pm in OS_RELEASE_ROWS:
                osrel.write_text(body, encoding="utf-8")
                with (
                    mock.patch.dict(os.environ, {"PACKAGE_PURGER_OS_RELEASE": str(osrel)}),
                    mock.patch.object(
                        os_detect.shutil,
                        "which",
                        side_effect=lambda n, _pm=pm: "/usr/bin/" + n if n == _pm else None,
                    ),
                ):
                    os_detect.clear_os_release_cache()
                    os_detect.clear_os_family_cache()
                    os_detect.clear_pm_cache()
                    try:
                        self.assertEqual(os_detect.os_family(), family, name)
                        self.assertEqual(os_detect.detect_package_manager(), pm, name)
                    finally:
                        os_detect.clear_os_release_cache()
                        os_detect.clear_os_family_cache()
                        os_detect.clear_pm_cache()


def _completed(cmd, stdout="", rc=0):
    return CompletedProcess(cmd, rc, stdout, "")


class AptDpkgFixturesTests(unittest.TestCase):
    def test_dpkg_log_remove_and_purge(self):
        log = (
            "2026-12-01 10:00:00 startup archives unpack\n"
            "2026-12-01 10:00:01 remove dummy:amd64 1.0-1 <none>\n"
            "2026-12-01 10:00:02 purge oldconf:all <none> 0.9\n"
            "2026-12-01 10:00:03 status installed other:amd64 2.0-1\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(Path, "exists", lambda self: str(self).startswith("/var/log/dpkg.log")),
            mock.patch.object(Path, "read_text", lambda self, *a, **k: log),
        ):
            self.assertEqual(pkgman.removed_package_names(), ["dummy", "oldconf"])

    def test_apt_get_simulation_output(self):
        out = (
            "Reading package lists...\n"
            "Building dependency tree...\n"
            "The following packages will be REMOVED:\n"
            "  libfoo1 libbar2\n"
            "0 upgraded, 0 newly installed, 2 to remove and 0 not upgraded.\n"
            "Remv libfoo1 [1.2-3]\n"
            "Remv libbar2 [2.0-1]\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman.shutil, "which", return_value=None),
            mock.patch.object(pkgman, "run", return_value=_completed(["apt-get"], out)),
        ):
            self.assertEqual(pkgman.orphans(), ["libfoo1", "libbar2"])

    def test_localized_host_output_is_forced_to_c_locale(self):
        def fake_run(cmd, **kwargs):
            env = kwargs.get("env") or {}
            if env.get("LC_ALL") == "C" and env.get("LANG") == "C":
                out = "Remv libfoo1 [1.2-3]\n"
            else:
                out = "Entferne libfoo1 [1.2-3]\n"
            return _completed(cmd, out)

        with (
            mock.patch.dict(os.environ, {"LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8"}),
            mock.patch.object(pkgman, "_pm", return_value="apt"),
            mock.patch.object(pkgman.shutil, "which", return_value=None),
            mock.patch("package_purger.pkgman.subprocess.run", side_effect=fake_run),
        ):
            self.assertEqual(pkgman.orphans(), ["libfoo1"])


class DnfFixturesTests(unittest.TestCase):
    DNF4_AUTOREMOVE = (
        "Dependencies resolved.\n"
        "================================================================================\n"
        " Package        Architecture   Version             Repository            Size\n"
        "================================================================================\n"
        "Removing:\n"
        " foo            x86_64         1.2-1.fc44          @fedora               10 k\n"
        " bar            noarch         2.0-1.fc44          @fedora               20 k\n"
        "\n"
        "Transaction Summary\n"
        "================================================================================\n"
        "Remove  2 Packages\n"
        "\nComplete!\n"
    )

    DNF5_AUTOREMOVE = (
        "Updating and loading repositories:\n"
        "Repositories loaded.\n"
        "Package                  Arch     Version             Repository       Size\n"
        "Removing:\n"
        " foo                     x86_64   1.2-3.fc44          @System        10.0 KiB\n"
        "Removing dependent packages:\n"
        " bar                     noarch   2.0-1.fc44          @System        20.0 KiB\n"
        "Transaction Summary:\n"
        "Removing:\n"
        " 2 packages\n"
    )

    def test_dnf4_autoremove_preview(self):
        self.assertEqual(pkgman._parse_dnf_autoremove(self.DNF4_AUTOREMOVE), ["bar", "foo"])

    def test_dnf5_autoremove_preview(self):
        # Both `Removing:` and `Removing dependent packages:` headers list
        # packages; the summary count is not a package row.
        self.assertEqual(pkgman._parse_dnf_autoremove(self.DNF5_AUTOREMOVE), ["bar", "foo"])

    def test_dnf5_repoquery_nevra_is_normalized(self):
        out = "foo-1.2-3.fc44.x86_64\nbar-2:4.0-1.fc44.noarch\nbaz-0.1-1.fc44.aarch64\n"

        def fake_run(cmd, check=False, capture=True, input_text=None):
            if "repoquery" in cmd:
                return _completed(cmd, out)
            return _completed(cmd, "", 1)

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(
                pkgman.shutil, "which", side_effect=lambda n: "/usr/bin/dnf5" if n == "dnf5" else None
            ),
            mock.patch.object(pkgman, "run", side_effect=fake_run),
        ):
            self.assertEqual(pkgman.orphans(), ["bar", "baz", "foo"])

    def test_repoquery_missing_front_falls_back_to_autoremove(self):
        calls = []

        def fake_run(cmd, check=False, capture=True, input_text=None):
            calls.append(cmd)
            if "repoquery" in cmd:
                raise FileNotFoundError(cmd[0])
            if "autoremove" in cmd:
                return _completed(cmd, self.DNF4_AUTOREMOVE)
            return _completed(cmd, "", 1)

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(
                pkgman.shutil, "which", side_effect=lambda n: "/usr/bin/dnf5" if n == "dnf5" else None
            ),
            mock.patch.object(pkgman, "run", side_effect=fake_run),
        ):
            self.assertEqual(pkgman.orphans(), ["bar", "foo"])
        self.assertTrue(any("autoremove" in c for c in calls))

    def test_dnf4_log_removed_lines_are_normalized(self):
        log = (
            "Dec 01 10:00:00 host dnf[1]: Removed: foo-1.2-3.fc44.x86_64\n"
            "2026-12-01T10:00:00+0000 INFO Removed: bar-2:4.0-1.fc44.noarch\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=log),
        ):
            self.assertEqual(pkgman.removed_package_names(), ["bar", "foo"])

    def test_rpm_installed_list(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(pkgman, "run", return_value=_completed(["rpm"], "dummy\nother\n")),
        ):
            self.assertEqual(pkgman.installed_packages(), {"dummy", "other"})


class ZypperFixturesTests(unittest.TestCase):
    ZYPPER_UNNEEDED = (
        "S  | Repository | Name  | Current Version | Available Version | Arch\n"
        "---+------------+-------+-----------------+-------------------+-------\n"
        "i  | @System    | foo   | 1.2-1           | 1.2-1             | x86_64\n"
        "i+ | @System    | bar   | 2.0-1           | 2.0-1             | noarch\n"
        "   | repo-oss   | baz   | 3.0-1           | 3.0-1             | x86_64\n"
    )

    def test_zypper_packages_unneeded_table(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="zypper"),
            mock.patch.object(pkgman, "run", return_value=_completed(["zypper"], self.ZYPPER_UNNEEDED)),
        ):
            self.assertEqual(pkgman.orphans(), ["foo", "bar"])

    def test_zypper_history_remove_and_uninstall(self):
        history = (
            "# timestamp|command|name|version|arch|repo|...\n"
            "2026-12-01 10:00:00|install|keep|1.0|1.0|repo\n"
            "2026-12-01 10:01:00|remove|foo|1.2-1|x86_64|@System\n"
            "2026-12-01 10:02:00|uninstall|bar|2.0-1|noarch|@System\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="zypper"),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=history),
        ):
            self.assertEqual(pkgman.removed_package_names(), ["bar", "foo"])

    def test_zypper_installed_list(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="zypper"),
            mock.patch.object(pkgman, "run", return_value=_completed(["rpm"], "dummy\nother\n")),
        ):
            self.assertEqual(pkgman.installed_packages(), {"dummy", "other"})


class ApkFixturesTests(unittest.TestCase):
    def test_apk_list_orphaned(self):
        out = (
            "foo-1.2.3-r0 x86_64 {foo} (MIT) [installed]\n"
            "bar-2.0-r1 x86_64 {bar} (Apache-2.0) [installed]\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(pkgman, "run", return_value=_completed(["apk"], out)),
        ):
            self.assertEqual(pkgman.orphans(), ["foo", "bar"])

    def test_apk_installed_list(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(pkgman, "run", return_value=_completed(["apk"], "dummy\nother\n")),
        ):
            self.assertEqual(pkgman.installed_packages(), {"dummy", "other"})

    def test_apk_without_syslog_has_no_removed_history(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(Path, "exists", return_value=False),
        ):
            self.assertEqual(pkgman.removed_package_names(), [])


class RpmFixturesTests(unittest.TestCase):
    def test_extract_rpm_name_from_nevra(self):
        cases = {
            "foo-1.2-3.fc44.x86_64": "foo",
            "bar-2:4.0-1.fc44.noarch": "bar",
            "python3-foo-1.2-3.fc44.aarch64": "python3-foo",
            "baz-0.1-1.fc44.aarch64": "baz",
            "bare": "bare",
        }
        for raw, expect in cases.items():
            self.assertEqual(pkgman._extract_rpm_name(raw), expect, raw)

    def test_rpm_qi_info(self):
        qi = (
            "Name        : dummy\n"
            "Epoch       : 1\n"
            "Version     : 2.0\n"
            "Release     : 3.fc44\n"
            "Architecture: x86_64\n"
            "Summary     : Dummy package\n"
            "Description :\n"
            "Dummy package for tests\n"
        )

        def fake_run(cmd, check=False, capture=True, input_text=None):
            if cmd[:2] == ["rpm", "-qi"]:
                return _completed(cmd, qi)
            if cmd[-2:] == ["--provides", "dummy"]:
                return _completed(cmd, "dummy = 1:2.0-3.fc44\n")
            if cmd[-2:] == ["--obsoletes", "dummy"]:
                return _completed(cmd, "")
            if cmd[-2:] == ["--conflicts", "dummy"]:
                return _completed(cmd, "old-dummy < 1.0\n")
            return _completed(cmd, "", 1)

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(pkgman, "run", side_effect=fake_run),
        ):
            info = pkgman.package_info("dummy")
        self.assertEqual(info["Name"], "dummy")
        self.assertEqual(info["Provides"], "dummy = 1:2.0-3.fc44")
        self.assertEqual(info["Conflicts With"], "old-dummy < 1.0")


class TrashRestoreGuardTests(unittest.TestCase):
    def test_allowed_system_roots_can_host_restored_children(self):
        for parent in ("/opt", "/usr/share", "/var/cache"):
            self.assertFalse(trash._parent_refused(Path(parent)), parent)

    def test_refuses_protected_subtrees_and_outside_paths(self):
        self.assertTrue(trash._parent_refused(Path("/var/lib/dnf")))
        self.assertTrue(trash._parent_refused(Path("/var/lib/dnf/child")))
        self.assertTrue(trash._parent_refused(Path("/home")))
        self.assertTrue(trash._parent_refused(Path("/")))


if __name__ == "__main__":
    unittest.main()
