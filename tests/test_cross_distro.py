"""Cross-distro safety and package-manager correctness tests (WS-2)."""

from __future__ import annotations

import io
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

from package_purger import os_detect, paths, pkgman


class SystemRootTests(unittest.TestCase):
    def test_lib64_and_libexec_are_allowed_children(self):
        roots = paths.all_roots(include_system=True)
        for root in ("/usr/lib64", "/usr/libexec", "/lib64"):
            self.assertTrue(paths.is_within_allowed(Path(root) / "pkg/file", roots), root)
            self.assertFalse(paths.is_within_allowed(Path(root), roots), root)

    def test_usr_bin_is_not_added(self):
        self.assertFalse(
            paths.is_within_allowed(Path("/usr/bin/example"), paths.all_roots(include_system=True))
        )


class PackageManagerProtectionTests(unittest.TestCase):
    def test_package_manager_state_dirs_are_protected(self):
        for directory in (
            "/var/lib/dnf",
            "/var/lib/zypp",
            "/var/lib/apt",
            "/var/lib/apk",
            "/var/cache/dnf",
            "/var/cache/zypp",
            "/var/cache/apt",
            "/var/cache/apk",
        ):
            self.assertTrue(paths.is_protected(Path(directory)), directory)
            self.assertTrue(paths.is_protected(Path(directory) / "state"), directory)

    def test_regular_cache_child_remains_unprotected(self):
        self.assertFalse(paths.is_protected(Path("/var/cache/foo")))


class LocaleTests(unittest.TestCase):
    def test_run_forces_c_locale_only_for_child(self):
        previous = dict(os.environ)
        os.environ["LC_ALL"] = "fr_FR.UTF-8"
        os.environ["LANG"] = "de_DE.UTF-8"
        os.environ["PP_TEST_KEEP"] = "yes"
        try:
            with mock.patch(
                "package_purger.pkgman.subprocess.run",
                return_value=CompletedProcess(["dpkg", "-l"], 0, "", ""),
            ) as run:
                pkgman.run(["dpkg", "-l"], capture=True)
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["LC_ALL"], "C")
            self.assertEqual(env["LANG"], "C")
            self.assertEqual(env["PP_TEST_KEEP"], "yes")
            self.assertEqual(os.environ["LC_ALL"], "fr_FR.UTF-8")
            self.assertEqual(os.environ["LANG"], "de_DE.UTF-8")
        finally:
            os.environ.clear()
            os.environ.update(previous)

    def test_query_output_forces_c_locale_only_for_child(self):
        previous = dict(os.environ)
        os.environ["LC_ALL"] = "fr_FR.UTF-8"
        os.environ["LANG"] = "de_DE.UTF-8"
        try:
            proc = mock.Mock()
            proc.communicate.return_value = ("output", "")
            with mock.patch("package_purger.pkgman.subprocess.Popen", return_value=proc) as popen:
                self.assertEqual(pkgman._query_output(["rpm", "-qa"]), "output")
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["LC_ALL"], "C")
            self.assertEqual(env["LANG"], "C")
            self.assertEqual(os.environ["LC_ALL"], "fr_FR.UTF-8")
        finally:
            os.environ.clear()
            os.environ.update(previous)


class Dnf5Tests(unittest.TestCase):
    def test_dnf5_log_is_read(self):
        log = "2026-11-01T06:47:42+0000 INFO Removed: dummy-1.0-1.fc44.x86_64\n"
        read_paths = []

        def fake_exists(self):
            return str(self).startswith("/var/log/dnf5")

        def fake_read(self, *args, **kwargs):
            read_paths.append(str(self))
            return log

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(Path, "exists", fake_exists),
            mock.patch.object(Path, "read_text", fake_read),
        ):
            names = pkgman.removed_package_names()
        self.assertIn("dummy", names)
        self.assertTrue(read_paths)
        self.assertTrue(all(p.startswith("/var/log/dnf5") for p in read_paths), read_paths)

    def test_removing_prose_is_ignored_and_nevra_normalized(self):
        log = (
            "Removing unused dependencies\n"
            "Removing dependent packages\n"
            "Removing package foo-1.2-3.fc44.x86_64\n"
            "Removed: bar-2.0-1.fc44.x86_64\n"
        )
        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=log),
        ):
            names = pkgman.removed_package_names()
        self.assertEqual(names, ["bar", "foo"])

    def test_dnf5_repoquery_used_first(self):
        calls = []

        def fake_run(cmd, check=False, capture=True, input_text=None):
            calls.append(cmd)
            if cmd[0] == "dnf5" and "repoquery" in cmd:
                return CompletedProcess(cmd, 0, "foo\nbar\n", "")
            return CompletedProcess(cmd, 0, "", "")

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(pkgman.shutil, "which", side_effect=lambda n: "/usr/bin/dnf5" if n == "dnf5" else None),
            mock.patch.object(pkgman, "run", side_effect=fake_run),
        ):
            self.assertEqual(pkgman.orphans(), ["bar", "foo"])
        self.assertEqual(calls[0][:2], ["dnf5", "repoquery"])

    def test_dnf_autoremove_simulation_fallback(self):
        out = "Removing:\n  foo-1.2-1.fc44.x86_64\n  bar-2.0-1.fc44.noarch\n"

        def fake_run(cmd, check=False, capture=True, input_text=None):
            if "repoquery" in cmd:
                return CompletedProcess(cmd, 0, "", "")
            if "autoremove" in cmd:
                return CompletedProcess(cmd, 0, out, "")
            return CompletedProcess(cmd, 0, "", "")

        with (
            mock.patch.object(pkgman, "_pm", return_value="dnf"),
            mock.patch.object(pkgman.shutil, "which", side_effect=lambda n: "/usr/bin/dnf" if n == "dnf" else None),
            mock.patch.object(pkgman, "run", side_effect=fake_run),
        ):
            self.assertEqual(pkgman.orphans(), ["bar", "foo"])


class AlpineHistoryTests(unittest.TestCase):
    def test_apk_without_log_returns_empty(self):
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(Path, "exists", return_value=False),
        ):
            self.assertEqual(pkgman.removed_package_names(), [])

    def test_apk_optional_log_is_parsed(self):
        log = "2026-01-01 apk del dummy\n"
        with (
            mock.patch.object(pkgman, "_pm", return_value="apk"),
            mock.patch.object(Path, "exists", return_value=True),
            mock.patch.object(Path, "read_text", return_value=log),
        ):
            self.assertEqual(pkgman.removed_package_names(), ["dummy"])


class PackageManagerDetectionTests(unittest.TestCase):
    def _fake_bin(self, root: Path, name: str):
        p = root / name
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)

    def test_fedora_without_dnf_or_yum_is_unknown_with_reason(self):
        import tempfile

        for case, expect_pm, expect_reason in (
            ({"rpm"}, "unknown", "only rpm"),
            ({"yum"}, "yum", "yum binary found"),
            ({"dnf"}, "dnf", "dnf binary found"),
            (set(), "unknown", "dnf, yum, and rpm binaries are absent"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                t = Path(tmp)
                for name in case:
                    self._fake_bin(t, name)
                osrel = t / "os-release"
                osrel.write_text('ID=fedora\nNAME="Fedora Linux"\n', encoding="utf-8")
                with (
                    mock.patch.dict(os.environ, {"PATH": str(t), "PACKAGE_PURGER_OS_RELEASE": str(osrel)}),
                ):
                    os_detect.clear_os_release_cache()
                    os_detect.clear_os_family_cache()
                    os_detect.clear_pm_cache()
                    try:
                        self.assertEqual(os_detect.detect_package_manager(), expect_pm, case)
                        self.assertIn(expect_reason, os_detect.package_manager_reason(), case)
                    finally:
                        os_detect.clear_os_release_cache()
                        os_detect.clear_os_family_cache()
                        os_detect.clear_pm_cache()

    def test_pm_cache_invalidates_when_binaries_disappear(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            self._fake_bin(t, "dnf")
            osrel = t / "os-release"
            osrel.write_text('ID=fedora\nNAME="Fedora Linux"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"PATH": str(t), "PACKAGE_PURGER_OS_RELEASE": str(osrel)}):
                os_detect.clear_os_release_cache()
                os_detect.clear_os_family_cache()
                os_detect.clear_pm_cache()
                try:
                    self.assertEqual(os_detect.detect_package_manager(), "dnf")
                    (t / "dnf").unlink()
                    self.assertEqual(os_detect.detect_package_manager(), "unknown")
                    reason = os_detect.package_manager_reason()
                    self.assertIn("absent", reason)
                finally:
                    os_detect.clear_os_release_cache()
                    os_detect.clear_os_family_cache()
                    os_detect.clear_pm_cache()

    def test_arch_family_uses_has_pacman_fallback(self):
        with (
            mock.patch.object(os_detect, "os_family", return_value="arch"),
            mock.patch.object(os_detect, "has_pacman", return_value=True),
            mock.patch.dict(os.environ, {"PATH": ""}),
        ):
            os_detect.clear_pm_cache()
            try:
                self.assertEqual(os_detect.detect_package_manager(), "pacman")
                self.assertIn("pacman binary found", os_detect.package_manager_reason())
            finally:
                os_detect.clear_pm_cache()


class PrivilegeAndTrashTests(unittest.TestCase):
    def test_askpass_requires_sudo_binary(self):
        from package_purger import privilege

        with (
            mock.patch.object(privilege.os, "geteuid", return_value=1000),
            mock.patch.object(privilege.shutil, "which", return_value=None),
            mock.patch.dict(os.environ, {"SUDO_ASKPASS": "/tmp/ask"}),
        ):
            self.assertEqual(privilege.sudo_prefix(), ["sudo"])
        with (
            mock.patch.object(privilege.os, "geteuid", return_value=1000),
            mock.patch.object(privilege.shutil, "which", side_effect=lambda n: "/bin/sudo" if n == "sudo" else None),
            mock.patch.dict(os.environ, {"SUDO_ASKPASS": "/tmp/ask"}),
        ):
            self.assertEqual(privilege.sudo_prefix(), ["sudo", "-A"])

    def test_user_roots_follow_invoking_home_under_sudo(self):
        import pwd

        real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        with (
            mock.patch.object(paths.os, "geteuid", return_value=0),
            mock.patch.dict(os.environ, {"SUDO_UID": str(os.getuid()), "HOME": "/root"}),
        ):
            self.assertEqual(paths.invoking_home(), real_home)
            self.assertIn(real_home / ".config", paths.user_roots())
            self.assertTrue(paths.is_protected(real_home))
            self.assertTrue(paths.is_within_allowed(real_home / ".config" / "x", paths.all_roots(True)))

    def test_is_user_root_follows_invoking_home_under_sudo(self):
        import pwd

        real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        with (
            mock.patch.object(paths.os, "geteuid", return_value=0),
            mock.patch.dict(os.environ, {"SUDO_UID": str(os.getuid()), "HOME": "/root"}),
        ):
            self.assertTrue(paths.is_user_root(real_home / ".config" / "example"))
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            entry = mock.Mock(pw_dir=str(home))
            with (
                mock.patch.object(paths.os, "geteuid", return_value=0),
                mock.patch("pwd.getpwuid", return_value=entry),
                mock.patch.dict(os.environ, {"SUDO_UID": "4242", "HOME": "/root"}),
            ):
                self.assertTrue(paths.is_user_root(home / ".config" / "example"))
                self.assertFalse(paths.is_user_root(Path("/tmp/outside-example")))

    def test_xdg_unset_path_fallbacks_use_invoking_home_under_sudo(self):
        import tempfile

        from package_purger import journal, log_setup, trash

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "alice"
            home.mkdir()
            pwd_entry = mock.Mock(pw_dir=str(home))
            with (
                mock.patch("os.geteuid", return_value=0),
                mock.patch("pwd.getpwuid", return_value=pwd_entry),
                mock.patch.dict(os.environ, {"HOME": "/root", "SUDO_UID": "4242"}, clear=False),
            ):
                os.environ.pop("XDG_DATA_HOME", None)
                os.environ.pop("PACKAGE_PURGER_LOG_DIR", None)
                os.environ.pop("SUDO_USER", None)
                self.assertEqual(paths.invoking_home(), home)
                self.assertEqual(journal.journal_path(), home / ".local/share/package-purger/deletions.jsonl")
                self.assertEqual(log_setup.get_log_dir(), home / ".local/share/package-purger/logs")
                self.assertEqual(trash.user_trash_files(), home / ".local/share/Trash/files")
                os.environ["XDG_DATA_HOME"] = str(home / ".xdg")
                self.assertEqual(journal.journal_path(), home / ".xdg/package-purger/deletions.jsonl")
                self.assertEqual(log_setup.get_log_dir(), home / ".xdg/package-purger/logs")
                self.assertEqual(trash.user_trash_files(), home / ".xdg/Trash/files")

    def test_package_manager_caches_are_protected(self):
        for p in (
            "/var/cache/pacman/pkg/foo-1.0-1-x86_64.pkg.tar.zst",
            "/var/cache/pacman/sync/core.db",
            "/var/lib/pacman/local/foo-1.0-1/desc",
            "/var/lib/dnf/userdata",
            "/var/cache/zypp/packages",
        ):
            self.assertTrue(paths.is_protected(Path(p)), p)

    def test_sudo_prefix_fallbacks(self):
        from package_purger import privilege

        with (
            mock.patch.object(privilege.os, "geteuid", return_value=1000),
            mock.patch.dict(os.environ, {}, clear=False),
        ):
            os.environ.pop("SUDO_ASKPASS", None)
            with mock.patch.object(privilege.shutil, "which", side_effect=lambda n: "/bin/sudo" if n == "sudo" else None):
                self.assertEqual(privilege.sudo_prefix(), ["sudo"])
            with mock.patch.object(privilege.shutil, "which", side_effect=lambda n: "/bin/doas" if n == "doas" else None):
                self.assertEqual(privilege.sudo_prefix(), ["doas"])
            with mock.patch.object(privilege.shutil, "which", side_effect=lambda n: "/bin/pkexec" if n == "pkexec" else None):
                self.assertEqual(privilege.sudo_prefix(), ["pkexec"])
            with mock.patch.object(privilege.shutil, "which", return_value=None):
                self.assertEqual(privilege.sudo_prefix(), ["sudo"])

    def test_child_env_strips_askpass_under_sudo(self):
        from package_purger import privilege

        env = {"SUDO_ASKPASS": "/tmp/x", "SUDO_USER": "alice", "HOME": "/root"}
        cleaned = privilege.child_env(env)
        self.assertNotIn("SUDO_ASKPASS", cleaned)
        self.assertEqual(cleaned["HOME"], "/root")
        kept = privilege.env_for_cmd(["sudo", "true"], env)
        self.assertEqual(kept["SUDO_ASKPASS"], "/tmp/x")
        non_sudo = privilege.env_for_cmd(["rm", "-rf", "/x"], env)
        self.assertNotIn("SUDO_ASKPASS", non_sudo)

    def test_trash_uses_invoking_user_data_home_under_sudo(self):
        from package_purger import trash

        with (
            mock.patch.dict(os.environ, {"HOME": "/root"}, clear=False),
            mock.patch.object(paths, "invoking_home", return_value=Path("/home/alice")),
        ):
            os.environ.pop("XDG_DATA_HOME", None)
            self.assertEqual(trash.user_trash_files(), Path("/home/alice/.local/share/Trash/files"))
            os.environ["XDG_DATA_HOME"] = "/root/.local/share"
            self.assertEqual(trash.user_trash_files(), Path("/home/alice/.local/share/Trash/files"))
            os.environ["XDG_DATA_HOME"] = "/home/alice/.xdg"
            self.assertEqual(trash.user_trash_files(), Path("/home/alice/.xdg/Trash/files"))

    def test_trash_refuses_symlinked_trash_dir(self):
        import tempfile

        from package_purger import trash

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            home = t / "home"
            victim = t / "victim"
            (home / ".local" / "share").mkdir(parents=True)
            victim.mkdir()
            (home / ".local" / "share" / "Trash").symlink_to(victim, target_is_directory=True)
            src = home / "file.txt"
            src.write_text("x", encoding="utf-8")
            dirs = (home / ".local" / "share" / "Trash" / "files", home / ".local" / "share" / "Trash" / "info")
            with mock.patch.object(trash, "_active_home", return_value=home):
                with self.assertRaises(OSError):
                    trash._move_to_user_trash(src, False, dirs)
            self.assertEqual(list(victim.rglob("*")), [])
            self.assertTrue(src.exists())


class RuntimeGuardTests(unittest.TestCase):
    def test_version_floor_accepts_and_rejects(self):
        from package_purger import runtime_guard

        self.assertIsNone(runtime_guard.check_version_pair((4, 10, 0), (1, 5, 0)))
        self.assertIsNone(runtime_guard.check_version_pair((4, 22, 4), (1, 9, 2)))
        old = runtime_guard.check_version_pair((4, 8, 0), (1, 4, 0))
        self.assertIsNotNone(old)
        self.assertIn("AppImage", old)
        self.assertIn("GTK 4.8", old)
        self.assertIn("libadwaita 1.4", old)

    def test_ensure_runtime_exits_without_traceback(self):
        from package_purger import runtime_guard

        with (
            mock.patch.object(runtime_guard, "check_runtime", return_value=(False, "old runtime")),
            mock.patch.object(runtime_guard, "show_runtime_problem") as show,
        ):
            with self.assertRaises(SystemExit) as cm:
                runtime_guard.ensure_runtime()
        self.assertEqual(cm.exception.code, 1)
        show.assert_called_once_with("old runtime")

    def test_show_runtime_problem_logs_exception(self):
        from package_purger import runtime_guard

        with (
            mock.patch("builtins.__import__", side_effect=RuntimeError("no gi")),
            mock.patch.object(runtime_guard._LOGGER, "debug") as debug,
            mock.patch("sys.stderr", new=io.StringIO()),
        ):
            runtime_guard.show_runtime_problem("headless runtime")
        debug.assert_called_once()

    def test_show_runtime_problem_logs_destroy_failure(self):
        import types

        from package_purger import runtime_guard

        callbacks = []
        dialog = mock.Mock()
        dialog.get_visible.return_value = False
        dialog.destroy.side_effect = RuntimeError("destroy failed")
        gtk = types.ModuleType("gi.repository.Gtk")
        gtk.init = lambda: None
        gtk.MessageType = types.SimpleNamespace(ERROR=1)
        gtk.ButtonsType = types.SimpleNamespace(CLOSE=1)
        gtk.MessageDialog = mock.Mock(return_value=dialog)
        glib = types.ModuleType("gi.repository.GLib")
        glib.timeout_add_seconds = lambda _seconds, callback: callbacks.append(callback) or 1
        glib.MainContext = types.SimpleNamespace(
            default=lambda: types.SimpleNamespace(iteration=lambda _blocking: False)
        )
        repository = types.ModuleType("gi.repository")
        repository.Gtk = gtk
        repository.GLib = glib
        fake_gi = types.ModuleType("gi")
        fake_gi.require_version = lambda *_args: None
        with (
            mock.patch.dict(sys.modules, {"gi": fake_gi, "gi.repository": repository}),
            mock.patch.object(runtime_guard._LOGGER, "debug") as debug,
            mock.patch("sys.stderr", new=io.StringIO()),
        ):
            runtime_guard.show_runtime_problem("unsupported")
            self.assertEqual(len(callbacks), 1)
            self.assertIs(callbacks[0](), False)
        debug.assert_called_once()
        self.assertIn("failed to destroy runtime guard dialog", debug.call_args.args[0])


class DerivativeFixturesTests(unittest.TestCase):
    ROWS = [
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

    def test_derivative_ids_family_and_manager(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            osrel = t / "os-release"
            for name, body, family, pm in self.ROWS:
                osrel.write_text(body, encoding="utf-8")
                with (
                    mock.patch.dict(os.environ, {"PACKAGE_PURGER_OS_RELEASE": str(osrel)}),
                    mock.patch.object(
                        os_detect.shutil, "which", side_effect=lambda n, _pm=pm: "/usr/bin/" + n if n == _pm else None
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


if __name__ == "__main__":
    unittest.main()
