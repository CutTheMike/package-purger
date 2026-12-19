"""Tests for package_purger.self_uninstall (safe: no real removal, tmp HOME).

Every test isolates HOME + XDG + PACKAGE_PURGER_* into a temp dir, mocks
package-manager invocation, and asserts the project checkout is never a
removal target. No test runs a real uninstall on the repository.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from package_purger import journal, self_uninstall  # noqa: E402
from package_purger.self_uninstall import SelfInstall  # noqa: E402

PROJECT_ROOT = self_uninstall.PROJECT_ROOT


class _EnvIsolation(unittest.TestCase):
    """Point HOME/XDG/PACKAGE_PURGER_* at a fresh temp dir."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-selfuninstall-")
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        self._saved = dict(os.environ)
        # isolate everything; never touch the real user or repo
        for key in list(os.environ):
            if key.startswith(("XDG_", "PACKAGE_PURGER_")) or key in (
                "HOME",
                "APPIMAGE",
                "APPDIR",
                "ARGV0",
                "SNAP",
                "SNAP_NAME",
                "SNAP_NAME",
                "PIPX_HOME",
                "TMPDIR",
                "XDG_RUNTIME_DIR",
            ):
                os.environ.pop(key, None)
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_CONFIG_HOME"] = str(self.home / ".config")
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")
        os.environ["XDG_CACHE_HOME"] = str(self.home / ".cache")
        os.environ["XDG_STATE_HOME"] = str(self.home / ".local" / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.home / "runtime")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(self.home / "cfg" / "config.json")
        (self.home / "cfg").mkdir(parents=True, exist_ok=True)
        journal.set_enabled(True)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved)
        journal.set_enabled(True)
        self.tmp.cleanup()


class DetectInstallTests(_EnvIsolation):
    def test_appimage_detected_and_file_kept_by_default(self):
        img = self.home / "package-purger-gui-1.0.0-x86_64.AppImage"
        img.write_bytes(b"\x7fELFappimage")
        os.environ["APPIMAGE"] = str(img)
        with mock.patch.object(self_uninstall.appimage, "find_appimages", return_value=[]):
            inst = self_uninstall.detect_install()
        self.assertEqual(inst.kind, "appimage")
        self.assertEqual(inst.appimage_path, img.resolve())
        self.assertIn(img.resolve(), inst.appimage_files)
        # native pip detection must not run for appimage
        self.assertIsNone(inst.package_manager)

    def test_appimage_lists_search_roots(self):
        img = self.home / "PackagePurger.AppImage"
        img.write_bytes(b"x")
        other = self.home / "package-purger-gui.AppImage"
        other.write_bytes(b"y")
        os.environ["APPIMAGE"] = str(img)
        with mock.patch.object(self_uninstall.appimage, "find_appimages", return_value=[other]):
            files = self_uninstall.appimage_files()
        self.assertIn(img.resolve(), files)
        self.assertIn(other.resolve(), files)

    def test_snap_detected(self):
        os.environ["SNAP_NAME"] = "package-purger"
        os.environ["SNAP"] = "/snap/package-purger/current"
        inst = self_uninstall.detect_install()
        self.assertEqual(inst.kind, "snap")

    def test_native_detected(self):
        with (
            mock.patch.object(self_uninstall.os_detect, "detect_package_manager", return_value="pacman"),
            mock.patch.object(
                self_uninstall.pacman,
                "installed_packages",
                return_value={"package-purger", "package-purger-gui"},
            ),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
        ):
            inst = self_uninstall.detect_install()
        self.assertEqual(inst.kind, "native")
        self.assertEqual(inst.package_manager, "pacman")
        self.assertEqual(sorted(inst.packages), ["package-purger", "package-purger-gui"])

    def test_native_only_removable_names(self):
        for pm in ("pacman", "apt", "dnf", "yum", "zypper", "apk"):
            with self.subTest(pm=pm):
                with (
                    mock.patch.object(
                        self_uninstall.pacman,
                        "installed_packages",
                        return_value=set(self_uninstall.SELF_PACKAGES),
                    ),
                    mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
                ):
                    pkgs = self_uninstall._native_packages(pm)
                self.assertEqual(sorted(pkgs), sorted(self_uninstall.REMOVABLE_PACKAGES))
                self.assertNotIn(self_uninstall.PY_PACKAGE_NAME, pkgs)

    def test_native_does_not_queue_provided_aliases(self):
        with (
            mock.patch.object(
                self_uninstall.pacman,
                "installed_packages",
                return_value={"package-purger-git"},
            ),
            mock.patch.object(self_uninstall.pacman, "is_installed", return_value=True),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
        ):
            pkgs = self_uninstall._native_packages("pacman")
        self.assertEqual(pkgs, [])

    def test_native_gui_only_package(self):
        with (
            mock.patch.object(
                self_uninstall.pacman,
                "installed_packages",
                return_value={"package-purger-gui"},
            ),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
        ):
            pkgs = self_uninstall._native_packages("pacman")
        self.assertEqual(pkgs, ["package-purger-gui"])

    def test_pip_detected(self):
        home = self.home

        class FakeDist:
            version = "1.0.0"

            def locate_file(self, _):
                return str(home / "venv" / "lib" / "site-packages")

            def read_text(self, _name):
                return None

        with (
            mock.patch.object(self_uninstall.os_detect, "detect_package_manager", return_value="unknown"),
            mock.patch.object(self_uninstall.pacman, "is_installed", return_value=False),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.shutil, "which", return_value=None),
            mock.patch.object(self_uninstall.metadata, "distribution", return_value=FakeDist()),
        ):
            inst = self_uninstall.detect_install()
        self.assertEqual(inst.kind, "pip")
        self.assertEqual(inst.pip_distribution, "package-purger")

    def test_pip_distribution_detects_installed_app_location_equals_project_root(self):
        # Regression: an installed app has dist.locate_file("") == PROJECT_ROOT
        # (site-packages); that must NOT be skipped as a source checkout.
        site_packages = self.home / "venv" / "lib" / "python3.14" / "site-packages"
        site_packages.mkdir(parents=True, exist_ok=True)

        class FakeDist:
            version = "1.0.0"
            metadata = {"Name": "package-purger"}

            def locate_file(self, _):
                return str(site_packages)

            def read_text(self, _name):
                return None

        with (
            mock.patch.object(self_uninstall, "PROJECT_ROOT", site_packages),
            mock.patch.object(self_uninstall.metadata, "distribution", return_value=FakeDist()),
        ):
            dist = self_uninstall._pip_distribution()
        self.assertEqual(dist, "package-purger")

    def test_pip_distribution_returns_actual_dist_name(self):
        site_packages = self.home / "sp"
        site_packages.mkdir(parents=True, exist_ok=True)

        class FakeDist:
            version = "1.0.0"
            metadata = {"Name": "Package-Purger"}
            name = "Package-Purger"

            def locate_file(self, _):
                return str(site_packages)

            def read_text(self, _name):
                return None

        with mock.patch.object(self_uninstall.metadata, "distribution", return_value=FakeDist()):
            dist = self_uninstall._pip_distribution()
        self.assertEqual(dist, "Package-Purger")

    def test_pip_distribution_skips_real_source_checkout(self):
        checkout = self.home / "checkout"
        checkout.mkdir(parents=True, exist_ok=True)
        (checkout / "pyproject.toml").write_text("[project]\nname='package-purger'\n", encoding="utf-8")

        class FakeDist:
            version = "1.0.0"
            metadata = {"Name": "package-purger"}

            def locate_file(self, _):
                return str(checkout)

            def read_text(self, _name):
                return None

        with mock.patch.object(self_uninstall.metadata, "distribution", return_value=FakeDist()):
            self.assertIsNone(self_uninstall._pip_distribution())

    def test_pip_distribution_skips_editable_install(self):
        checkout = self.home / "checkout"
        checkout.mkdir(parents=True, exist_ok=True)

        class FakeDist:
            version = "1.0.0"
            metadata = {"Name": "package-purger"}

            def locate_file(self, _):
                return str(checkout)

            def read_text(self, name):
                if name == "direct_url.json":
                    return '{"dir_info": {"editable": true}, "url": "file://' + str(checkout) + '"}'
                return None

        with (
            mock.patch.object(self_uninstall, "PROJECT_ROOT", checkout),
            mock.patch.object(self_uninstall.metadata, "distribution", return_value=FakeDist()),
        ):
            self.assertIsNone(self_uninstall._pip_distribution())

    def test_is_source_checkout_distinguishes_site_packages(self):
        site_packages = self.home / "sp"
        site_packages.mkdir(parents=True, exist_ok=True)
        self.assertFalse(self_uninstall._is_source_checkout(site_packages))
        checkout = self.home / "checkout"
        checkout.mkdir(parents=True, exist_ok=True)
        (checkout / "pyproject.toml").write_text("", encoding="utf-8")
        self.assertTrue(self_uninstall._is_source_checkout(checkout))

    def test_source_checkout_detected_and_never_removal_target(self):
        with (
            mock.patch.object(self_uninstall.os_detect, "detect_package_manager", return_value="pacman"),
            mock.patch.object(self_uninstall.pacman, "installed_packages", return_value=set()),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.shutil, "which", return_value=None),
            mock.patch.object(
                self_uninstall.metadata, "distribution", side_effect=self_uninstall.metadata.PackageNotFoundError
            ),
        ):
            inst = self_uninstall.detect_install()
        self.assertEqual(inst.kind, "source")
        self.assertEqual(inst.source_root, PROJECT_ROOT)
        removed, errors = self_uninstall.remove_application(inst, dry_run=False, log=lambda m: None)
        self.assertEqual(removed, [])  # source checkout is not removed
        self.assertEqual(errors, [])

    def test_project_root_never_removal_target(self):
        self.assertTrue(self_uninstall._is_project_path(PROJECT_ROOT))
        self.assertTrue(self_uninstall._is_project_path(PROJECT_ROOT / "package_purger"))
        self.assertTrue(self_uninstall._is_project_path(PROJECT_ROOT / "package_purger" / "gui.py"))
        self.assertFalse(self._raw_remove(PROJECT_ROOT))
        self.assertTrue(PROJECT_ROOT.exists())

    def _raw_remove(self, p):
        return self_uninstall._raw_remove(p, lambda m: None)


class RemoveApplicationTests(_EnvIsolation):
    def test_native_uses_pkgman_remove_package_no_cascade_no_force(self):
        inst = SelfInstall(kind="native", package_manager="pacman", packages=["package-purger", "package-purger-gui"])
        with mock.patch.object(self_uninstall.pacman, "remove_package", return_value=(True, "removed")) as rm:
            removed, errors = self_uninstall.remove_application(inst, dry_run=False, log=lambda m: None)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(removed), ["package-purger", "package-purger-gui"])
        self.assertEqual(rm.call_count, 2)
        for call in rm.call_args_list:
            self.assertEqual(call.kwargs.get("remove_orphans"), False)
            self.assertEqual(call.kwargs.get("force_system"), False)

    def test_pip_uninstall(self):
        inst = SelfInstall(kind="pip", pip_distribution="package-purger")
        with mock.patch.object(self_uninstall, "_run", return_value=(True, "")) as run:
            removed, errors = self_uninstall.remove_application(inst, dry_run=False, log=lambda m: None)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd, [sys.executable, "-m", "pip", "uninstall", "-y", "package-purger"])
        self.assertEqual(errors, [])

    def test_appimage_file_kept_unless_explicitly_deleted(self):
        img = self.home / "package-purger-gui.AppImage"
        img.write_bytes(b"appimage-bytes")
        inst = SelfInstall(kind="appimage", appimage_path=img, appimage_files=[img])
        # default: do NOT delete appimage file
        removed, errors = self_uninstall.remove_application(
            inst, dry_run=False, log=lambda m: None, remove_appimage_file=False
        )
        self.assertTrue(img.exists(), "AppImage file must not be deleted by default")
        self.assertEqual(errors, [])
        self.assertFalse(any(str(img) == r for r in removed))
        # explicit: delete it
        removed, errors = self_uninstall.remove_application(
            inst, dry_run=False, log=lambda m: None, remove_appimage_file=True
        )
        self.assertFalse(img.exists())
        self.assertTrue(any(str(img) == r for r in removed))

    def test_appimage_dry_run_keeps_file(self):
        img = self.home / "x.AppImage"
        img.write_bytes(b"x")
        inst = SelfInstall(kind="appimage", appimage_path=img, appimage_files=[img])
        self_uninstall.remove_application(inst, dry_run=True, log=lambda m: None, remove_appimage_file=True)
        self.assertTrue(img.exists())

    def test_appimage_sidecars_removed_appowned(self):
        img = self.home / "x.AppImage"
        img.write_bytes(b"x")
        home_side = self.home / "x.AppImage.home"
        conf_side = self.home / "x.AppImage.config"
        home_side.mkdir()
        conf_side.mkdir()
        (home_side / "f").write_text("1")
        (conf_side / "f").write_text("1")
        inst = SelfInstall(kind="appimage", appimage_path=img, appimage_files=[img])
        removed = self_uninstall.remove_appimage_sidecars(inst, dry_run=False, log=lambda m: None)
        self.assertFalse(home_side.exists())
        self.assertFalse(conf_side.exists())
        self.assertTrue(img.exists())  # file itself untouched here
        self.assertEqual(len(removed), 2)


class AppDataTests(_EnvIsolation):
    def test_app_owned_paths_listed(self):
        owned = self_uninstall.app_data_paths()
        s = {str(p) for p in owned}
        self.assertIn(str(self.home / ".config" / "package-purger"), s)
        self.assertIn(str(self.home / ".local" / "share" / "package-purger"), s)
        self.assertIn(str(self.home / ".cache" / "package-purger"), s)
        self.assertIn(str(self.home / ".local" / "state" / "package-purger"), s)
        # never project, never protected
        for p in owned:
            self.assertFalse(self_uninstall._is_project_path(p))
        self.assertNotIn(str(PROJECT_ROOT), s)

    def test_user_desktop_and_icons_are_app_owned_data(self):
        apps = self.home / ".local" / "share" / "applications"
        apps.mkdir(parents=True)
        icons = self.home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
        icons.mkdir(parents=True)
        desktop = apps / "com.packagepurger.Gui.desktop"
        alias = apps / "package-purger.desktop"
        icon = icons / "com.packagepurger.Gui.svg"
        alias_icon = icons / "package-purger.svg"
        for p in (desktop, alias, icon, alias_icon):
            p.write_text("x")
        owned = {str(p) for p in self_uninstall.app_data_paths()}
        self.assertIn(str(desktop), owned)
        self.assertIn(str(alias), owned)
        self.assertIn(str(icon), owned)
        self.assertIn(str(alias_icon), owned)
        self_uninstall.remove_app_data(dry_run=False, log=lambda m: None)
        self.assertFalse(desktop.exists())
        self.assertFalse(alias.exists())
        self.assertFalse(icon.exists())
        self.assertFalse(alias_icon.exists())

    def test_package_purger_themes_env_not_removed(self):
        custom = self.home / "mythemes"
        custom.mkdir()
        (custom / "x.css").write_text("x")
        os.environ["PACKAGE_PURGER_THEMES"] = str(custom)
        owned = {str(p) for p in self_uninstall.app_data_paths()}
        self.assertNotIn(str(custom), owned)
        self_uninstall.remove_app_data(dry_run=False, log=lambda m: None)
        self.assertTrue(custom.exists())

    def test_config_override_removes_only_file(self):
        cfg = self.home / "cfg" / "config.json"
        cfg.write_text("{}")
        (cfg.parent / "keep.txt").write_text("keep")
        owned = {str(p) for p in self_uninstall.app_data_paths()}
        self.assertIn(str(cfg), owned)
        self.assertNotIn(str(cfg.parent), owned)  # not the whole dir
        self_uninstall.remove_app_data(dry_run=False, log=lambda m: None)
        self.assertFalse(cfg.exists())
        self.assertTrue((cfg.parent / "keep.txt").exists())

    def test_remove_app_data_real_tmp(self):
        home = self.home
        (home / ".config" / "package-purger").mkdir(parents=True)
        (home / ".config" / "package-purger" / "config.json").write_text("{}")
        (home / ".local" / "share" / "package-purger" / "logs").mkdir(parents=True)
        (home / ".local" / "share" / "package-purger" / "deletions.jsonl").write_text("{}\n")
        (home / ".local" / "share" / "package-purger" / "logs" / "package-purger.log").write_text("x")
        (home / ".cache" / "package-purger").mkdir(parents=True)
        (home / ".cache" / "package-purger" / "x").write_text("x")
        (home / ".local" / "share" / "applications").mkdir(parents=True)
        (home / ".local" / "share" / "applications" / "package-purger.desktop").write_text("[Desktop Entry]")
        # sibling unrelated content stays
        (home / ".config" / "other").mkdir(parents=True)
        (home / ".config" / "other" / "x").write_text("x")
        (home / "package-purger").mkdir()  # a random user dir named package-purger in HOME (not XDG app-owned)...
        self_uninstall.remove_app_data(dry_run=False, log=lambda m: None)
        self.assertFalse((home / ".config" / "package-purger").exists())
        self.assertFalse((home / ".local" / "share" / "package-purger").exists())
        self.assertFalse((home / ".cache" / "package-purger").exists())
        self.assertFalse((home / ".local" / "share" / "applications" / "package-purger.desktop").exists())
        self.assertTrue((home / ".config" / "other" / "x").exists())
        # nothing escaped to project
        self.assertTrue(PROJECT_ROOT.exists())
        self.assertTrue(list(PROJECT_ROOT.iterdir()))

    def test_dry_run_changes_nothing(self):
        d = self.home / ".config" / "package-purger"
        d.mkdir(parents=True)
        (d / "config.json").write_text("{}")
        self_uninstall.remove_app_data(dry_run=True, log=lambda m: None)
        self.assertTrue((d / "config.json").exists())

    def test_project_root_survives_remove_app_data(self):
        before = sorted(p.name for p in PROJECT_ROOT.iterdir())
        self_uninstall.remove_app_data(dry_run=False, log=lambda m: None)
        after = sorted(p.name for p in PROJECT_ROOT.iterdir())
        self.assertEqual(before, after)
        self.assertTrue((PROJECT_ROOT / "pyproject.toml").exists())
        self.assertTrue((PROJECT_ROOT / "package_purger").exists())


class LoggingShutdownTests(_EnvIsolation):
    def test_shutdown_logging_no_reopen_after_remove(self):
        import shutil
        from package_purger import log_setup as pp_logging

        data = self.home / ".local" / "share" / "package-purger"
        pp_logging.setup_logging(log_dir=data / "logs", force=True)
        pp_logging.log_action("before", x=1)
        pp_logging.shutdown_logging()
        shutil.rmtree(data)
        # after shutdown + removing tree, logging is a no-op; nothing re-created
        pp_logging.log_action("after", x=2)
        pp_logging.log_error("boom", context="t")
        self.assertFalse(data.exists())

    def test_app_artifact_detection(self):
        proj = self_uninstall.PROJECT_ROOT
        self.assertTrue(self_uninstall._is_app_artifact(proj / "build"))
        self.assertTrue(self_uninstall._is_app_artifact(proj / "dist"))
        self.assertTrue(self_uninstall._is_app_artifact(proj / "package_purger.egg-info"))
        self.assertTrue(self_uninstall._is_app_artifact(proj / "package_purger" / "__pycache__"))
        self.assertFalse(self_uninstall._is_app_artifact(proj / "package_purger"))
        self.assertFalse(self_uninstall._is_app_artifact(proj / "package_purger" / "gui.py"))
        self.assertFalse(self_uninstall._is_app_artifact(proj / ".git"))
        # project root itself never
        self.assertFalse(self_uninstall._is_app_artifact(proj))


class JournalTests(_EnvIsolation):
    def test_journal_disabled_no_recreate(self):
        data = self.home / ".local" / "share" / "package-purger"
        data.mkdir(parents=True)
        journal.append_entry({"action": "x"})
        self.assertTrue((data / "deletions.jsonl").exists())
        journal.set_enabled(False)
        import shutil

        shutil.rmtree(data)
        journal.append_entry({"action": "y"})
        journal.record_delete([], dry_run=False, trash=False)
        self.assertFalse(data.exists(), "journal must not re-create app data tree")
        journal.set_enabled(True)


class LeftoverFilterTests(_EnvIsolation):
    def test_unrelated_package_purger_extra_excluded(self):
        inst = SelfInstall(kind="source")
        extra = self.home / ".config" / "package-purger-extra"
        extra.mkdir(parents=True)
        with (
            mock.patch.object(self_uninstall.scanner, "find_leftovers", return_value=[extra]),
            mock.patch.object(self_uninstall.pacman, "installed_packages", return_value=set()),
            mock.patch.object(self_uninstall.pacman, "prefetch_owner_cache"),
            mock.patch.object(self_uninstall.pacman, "other_owner", return_value=None),
        ):
            out = self_uninstall.collect_leftovers(inst, include_system=False)
        self.assertEqual(out, [], "unrelated package-purger-* user data must not be removed")

    def test_app_owned_and_other_owned_excluded(self):
        inst = SelfInstall(kind="native", package_manager="pacman", packages=["package-purger"])
        app_owned = self.home / ".config" / "package-purger"
        app_owned.mkdir(parents=True)
        normal = self.home / ".config" / "package-purger-extra"
        normal.mkdir(parents=True)
        other_owned = self.home / ".local" / "share" / "package-purger-x"
        other_owned.mkdir(parents=True)
        found = [app_owned, normal, other_owned]
        with (
            mock.patch.object(self_uninstall.scanner, "find_leftovers", return_value=found),
            mock.patch.object(self_uninstall.pacman, "installed_packages", return_value={"otherpkg"}),
            mock.patch.object(self_uninstall.pacman, "prefetch_owner_cache"),
            mock.patch.object(
                self_uninstall.pacman,
                "other_owner",
                side_effect=lambda p: "otherpkg" if "package-purger-x" in p else None,
            ),
        ):
            out = self_uninstall.collect_leftovers(inst, include_system=False)
        out_s = {str(p) for p in out}
        self.assertNotIn(str(app_owned), out_s)  # app-owned data is raw-removed separately
        self.assertNotIn(str(other_owned), out_s)  # owned by another installed package
        self.assertNotIn(str(normal), out_s)  # unrelated package-purger-* name is not app-owned
        self.assertTrue(PROJECT_ROOT.exists())

    def test_app_owned_desktop_recognized_but_app_data_excluded(self):
        apps = self.home / ".local" / "share" / "applications"
        apps.mkdir(parents=True)
        desktop = apps / "com.packagepurger.Gui.desktop"
        desktop.write_text("[Desktop Entry]\n")
        self.assertTrue(self_uninstall._name_is_app_leftover(desktop))
        self.assertTrue(self_uninstall._is_app_owned(desktop))

class RunSelfUninstallTests(_EnvIsolation):
    def _native_install(self):
        return SelfInstall(kind="native", package_manager="pacman", packages=["package-purger", "package-purger-gui"])

    def test_ordering_and_result_app_owned_data(self):
        inst = self._native_install()
        calls = []
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall, "capture_owned_before", return_value=[]),
            mock.patch.object(
                self_uninstall.pacman,
                "remove_package",
                side_effect=lambda *a, **k: calls.append("remove_package") or (True, "removed"),
            ),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_pm_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_owner_cache"),
            mock.patch.object(self_uninstall.operations, "clear_flatpak_cache"),
            mock.patch.object(
                self_uninstall,
                "remove_app_data",
                side_effect=lambda dry_run, log: calls.append("remove_app_data") or [],
            ),
        ):
            res = self_uninstall.run_self_uninstall(dry_run=False, log=lambda m: None)
        self.assertTrue(res.ok, res.errors)
        self.assertEqual(res.removed_packages, ["package-purger", "package-purger-gui"])
        # package removal happens before app-owned data removal
        self.assertLess(calls.index("remove_package"), calls.index("remove_app_data"))
        self.assertTrue(PROJECT_ROOT.exists())

    def test_optional_scanner_leftovers_opt_in(self):
        inst = self._native_install()
        calls = []
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall, "capture_owned_before", return_value=[]),
            mock.patch.object(self_uninstall.pacman, "remove_package", return_value=(True, "removed")),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_pm_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_owner_cache"),
            mock.patch.object(self_uninstall.operations, "clear_flatpak_cache"),
            mock.patch.object(
                self_uninstall, "collect_leftovers", side_effect=lambda *a, **k: calls.append("collect_leftovers") or []
            ),
            mock.patch.object(self_uninstall, "remove_app_data", side_effect=lambda dry_run, log: []),
        ):
            self_uninstall.run_self_uninstall(log=lambda m: None)
        self.assertEqual(calls, [], "scanner leftovers are opt-in")
        calls.clear()
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall, "capture_owned_before", return_value=[]),
            mock.patch.object(self_uninstall.pacman, "remove_package", return_value=(True, "removed")),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_pm_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_owner_cache"),
            mock.patch.object(self_uninstall.operations, "clear_flatpak_cache"),
            mock.patch.object(
                self_uninstall, "collect_leftovers", side_effect=lambda *a, **k: calls.append("collect_leftovers") or []
            ),
            mock.patch.object(self_uninstall, "remove_app_data", side_effect=lambda dry_run, log: []),
        ):
            self_uninstall.run_self_uninstall(remove_leftovers=True, log=lambda m: None)
        self.assertEqual(calls, ["collect_leftovers"])

    def test_dry_run_no_mutation_and_no_journal_disable(self):
        inst = self._native_install()
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall.pacman, "remove_package", return_value=(True, "dry")) as rm,
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_pm_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_owner_cache"),
            mock.patch.object(self_uninstall.operations, "clear_flatpak_cache"),
            mock.patch.object(self_uninstall.journal, "set_enabled") as se,
        ):
            res = self_uninstall.run_self_uninstall(dry_run=True, log=lambda m: None)
        self.assertTrue(res.ok)
        self.assertTrue(res.dry_run)
        rm.assert_called()
        se.assert_not_called()  # journal not disabled in dry-run
        self.assertTrue(journal.is_enabled())

    def test_failure_collected_not_raised(self):
        inst = self._native_install()
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall.pacman, "remove_package", return_value=(False, "boom")),
            mock.patch.object(self_uninstall.pacman, "clear_is_installed_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_pm_cache"),
            mock.patch.object(self_uninstall.pacman, "clear_owner_cache"),
            mock.patch.object(self_uninstall.operations, "clear_flatpak_cache"),
        ):
            res = self_uninstall.run_self_uninstall(log=lambda m: None)
        self.assertFalse(res.ok)
        self.assertTrue(res.errors)
        self.assertTrue(PROJECT_ROOT.exists())


class CliTests(_EnvIsolation):
    def _args(self, **kw):
        base = dict(
            dry_run=True,
            yes=True,
            appimage=False,
            remove_orphans=False,
            snapshot=False,
        )
        base.update(kw)
        return argparse.Namespace(**base)

    def test_cli_dry_run_success(self):
        from package_purger import cli

        inst = SelfInstall(kind="source", source_root=PROJECT_ROOT)
        result = self_uninstall.SelfUninstallResult(ok=True, kind="source", dry_run=True)
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall, "run_self_uninstall", return_value=result) as run,
        ):
            rc = cli.cmd_self_uninstall(self._args(dry_run=True))
        self.assertEqual(rc, 0)
        self.assertTrue(run.call_args.kwargs["dry_run"])
        self.assertTrue(PROJECT_ROOT.exists())

    def test_cli_non_interactive_requires_yes(self):
        from package_purger import cli

        with mock.patch.object(sys, "stdin") as stdin:
            stdin.isatty.return_value = False
            rc = cli.cmd_self_uninstall(self._args(dry_run=False, yes=False))
        self.assertEqual(rc, 1)

    def test_cli_failure_returns_1(self):
        from package_purger import cli

        inst = SelfInstall(kind="native", package_manager="apt", packages=["package-purger"])
        result = self_uninstall.SelfUninstallResult(ok=False, kind="native", errors=["x"])
        with (
            mock.patch.object(self_uninstall, "detect_install", return_value=inst),
            mock.patch.object(self_uninstall, "run_self_uninstall", return_value=result),
        ):
            rc = cli.cmd_self_uninstall(self._args(dry_run=False, yes=True))
        self.assertEqual(rc, 1)


# --- GUI (skipped when GTK/Adw unavailable) ---
try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow  # noqa: E402

    GUI_AVAILABLE = True
except (Exception, SystemExit) as _exc:
    try:
        import gi  # noqa: F401
        from package_purger.runtime_guard import check_runtime

        if not check_runtime()[0]:
            raise ImportError("unsupported GUI runtime")
    except Exception:
        GUI_AVAILABLE = False
    else:
        raise RuntimeError(
            'gi is importable but the GUI import failed; ignoring this would silently '
            'skip GUI tests (B9 strict mode) ' + repr(_exc)
        ) from _exc



@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GuiUninstallTests(unittest.TestCase):
    def setUp(self):
        self.window = PackagePurgerWindow()

    def test_uninstall_group_built(self):
        group = self.window._build_uninstall_group()
        self.assertIsNotNone(group)

    def test_failure_keeps_app_open_no_quit(self):
        called = {"quit": False}
        self.window.quit = lambda: called.__setitem__("quit", True)
        result = self_uninstall.SelfUninstallResult(ok=False, kind="native", errors=["boom"])
        self.window._on_self_uninstall_finished(result)
        self.assertFalse(called["quit"])

    def test_quit_after_self_uninstall_stops_mtp_and_quits(self):
        called = {"quit": False, "mtp": False}
        app = mock.Mock()
        app.quit = lambda: called.__setitem__("quit", True)
        self.window.get_application = lambda: app
        self.window.mtp.stop = lambda: called.__setitem__("mtp", True)
        self.window._quit_after_self_uninstall()
        self.assertTrue(called["quit"])  # quits the Gtk application
        self.assertTrue(called["mtp"])

    def test_quit_works_without_application_attr(self):
        # no `.quit` on PackagePurgerWindow; no app -> close fallback, no raise
        self.window.get_application = lambda: None
        self.window.mtp.stop = lambda: None
        self.window._quit_after_self_uninstall()


if __name__ == "__main__":
    unittest.main()
