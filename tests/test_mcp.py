"""Tests for the standalone stdio MCP server, configuration, and UI."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config, mcp

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from package_purger.gui import PackagePurgerWindow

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
            "gi is importable but the GUI import failed; ignoring this would silently "
            "skip GUI tests (B9 strict mode) " + repr(_exc)
        ) from _exc


def _clear_runs() -> None:
    with mcp._RUNS_LOCK:
        mcp._RUNS.clear()


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mcp-config-")
        self.path = Path(self._tmp.name) / "config.json"
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(self.path)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_mcp_allow_destructive_defaults_false(self):
        self.assertFalse(config.DEFAULT_GUI_SETTINGS["mcp_allow_destructive"])
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])

    def test_mcp_allow_destructive_roundtrips_flat_and_nested(self):
        config.save_gui_settings({"mcp_allow_destructive": True})
        self.assertTrue(config.gui_settings()["mcp_allow_destructive"])
        saved = json.loads(self.path.read_text(encoding="utf-8"))["gui"]
        self.assertTrue(saved["mcp_allow_destructive"])
        self.assertEqual(saved["mcp"]["mcp_allow_destructive"], True)
        self.assertNotIn("mtp", saved)

        self.path.write_text(
            json.dumps({"gui": {"mcp": {"allow_destructive": False}}}),
            encoding="utf-8",
        )
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_legacy_mtp_keys_are_removed_and_not_migrated(self):
        self.assertFalse(any(key.startswith("mtp") for key in config.DEFAULT_GUI_SETTINGS))
        self.assertNotIn("mtp", config.GUI_SETTING_GROUPS)
        for name in (
            "DEFAULT_MTP_PORT",
            "DEFAULT_MTP_USER",
            "PBKDF2_ITERATIONS",
            "hash_password",
            "verify_password",
            "mtp_settings",
            "save_mtp_settings",
            "verify_credentials",
        ):
            self.assertFalse(hasattr(config, name), name)

        self.path.write_text(
            json.dumps(
                {
                    "mtp": {"username": "admin", "password_hash": "old"},
                    "gui": {
                        "mtp_start_on_launch": True,
                        "mtp_allow_destructive": True,
                        "mtp_log_size": 200,
                        "mtp": {"allow_destructive": True},
                    },
                }
            ),
            encoding="utf-8",
        )
        settings = config.gui_settings()
        self.assertFalse(settings["mcp_allow_destructive"])
        config.save_gui_settings({"theme_mode": "dark"})
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])


class CommandTests(unittest.TestCase):
    def test_unknown_task_rejected(self):
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("rm_rf", {})

    def test_scan_is_read_only_even_with_destructive_flags(self):
        for payload in (
            {"deep": True},
            {"deep": True, "dry_run": False},
            {"user_only": True, "dry_run": False, "yes": True},
        ):
            with self.subTest(payload=payload):
                argv, dry_run = mcp.build_command("scan_leftovers", payload)
                self.assertTrue(dry_run)
                self.assertIn("scan", argv)
                self.assertNotIn("--yes", argv)
                self.assertNotIn("--dry-run", argv)

    def test_real_run_requires_yes(self):
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_leftovers", {"names": ["demo"], "dry_run": False})
        argv, dry_run = mcp.build_command(
            "purge_leftovers", {"names": ["demo"], "dry_run": False, "yes": True}
        )
        self.assertFalse(dry_run)
        self.assertIn("--yes", argv)
        self.assertIn("--trash", argv)
        self.assertIn("--no-snapshot", argv)

    def test_trash_can_be_disabled_for_real_runs(self):
        argv, _ = mcp.build_command(
            "remove_packages",
            {"packages": ["demo"], "dry_run": False, "yes": True, "trash": False},
        )
        self.assertNotIn("--trash", argv)

    def test_dry_run_is_the_default(self):
        argv, dry_run = mcp.build_command("purge_leftovers", {"names": ["demo"]})
        self.assertTrue(dry_run)
        self.assertIn("--dry-run", argv)
        self.assertNotIn("--yes", argv)
        self.assertNotIn("--trash", argv)

    def test_names_are_validated(self):
        for bad in ("../../etc", "-rf", "a b", "x/y", "", "a;b", "a\nb"):
            with self.subTest(bad=bad), self.assertRaises(mcp.TaskError):
                mcp.build_command("purge_leftovers", {"names": [bad]})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_leftovers", {"names": ["ok"] * (mcp.MAX_NAMES + 1)})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_leftovers", {"names": []})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_appimage", {"name": "../demo.AppImage"})

    def test_appimage_and_orphan_commands(self):
        argv, _ = mcp.build_command("purge_appimage", {"name": "demo.AppImage"})
        self.assertIn("--appimage", argv)
        self.assertIn("demo.AppImage", argv)
        argv, _ = mcp.build_command("purge_orphans", {"dry_run": False, "yes": True})
        self.assertIn("orphans", argv)
        self.assertIn("--yes", argv)

    def test_boolean_options_are_type_checked(self):
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_leftovers", {"names": ["demo"], "deep": "yes"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("purge_leftovers", {"names": ["demo"], "dry_run": "yes"})

    def test_read_only_trash_recovery_and_snapshot_commands(self):
        cases = {
            "list_trash": (["trash", "list", "--json"], {}),
            "list_recovery": (["recover", "--list", "--json", "--limit", "25"], {"limit": 25}),
            "list_snapshots": (["snapshots", "list", "--json", "--manager", "snapper"], {"manager": "snapper"}),
            "snapshot_status": (
                ["snapshots", "status", "--json", "--manager", "timeshift"],
                {"manager": "timeshift"},
            ),
        }
        for task, (tail, payload) in cases.items():
            with self.subTest(task=task):
                argv, dry_run = mcp.build_command(task, {**payload, "dry_run": False, "yes": True})
                self.assertTrue(dry_run)
                self.assertEqual(argv[3:], tail)
                self.assertNotIn("--probe-create", argv)
                self.assertNotIn("--yes", argv)

    def test_trash_restore_and_empty_commands(self):
        argv, dry_run = mcp.build_command("restore_trash", {"path": "/home/u/a b"})
        self.assertTrue(dry_run)
        self.assertEqual(argv[3:], ["trash", "restore", "/home/u/a b", "--dry-run"])
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("restore_trash", {"path": "/tmp/a", "dry_run": False})
        argv, dry_run = mcp.build_command(
            "restore_trash",
            {"path": "/tmp/a", "dry_run": False, "yes": True, "replace": True},
        )
        self.assertFalse(dry_run)
        self.assertEqual(argv[3:], ["trash", "restore", "/tmp/a", "--replace"])

        argv, dry_run = mcp.build_command("empty_trash", {"dry_run": False, "yes": True, "replace": True})
        self.assertFalse(dry_run)
        self.assertEqual(argv[3:], ["trash", "empty", "--yes", "--replace"])
        argv, dry_run = mcp.build_command("empty_trash", {})
        self.assertTrue(dry_run)
        self.assertEqual(argv[3:], ["trash", "empty", "--dry-run"])

    def test_recover_and_snapshot_create_commands(self):
        argv, dry_run = mcp.build_command("recover", {"operation": "20260101T000000-abc"})
        self.assertTrue(dry_run)
        self.assertEqual(argv[3:], ["recover", "--operation", "20260101T000000-abc", "--dry-run", "--json"])
        argv, dry_run = mcp.build_command(
            "recover",
            {
                "dry_run": False,
                "yes": True,
                "snapshot_id": "root:42",
                "replace": True,
                "merge": True,
                "restore_system_paths": True,
            },
        )
        self.assertFalse(dry_run)
        self.assertEqual(
            argv[3:],
            [
                "recover",
                "--last",
                "--snapshot",
                "root:42",
                "--replace",
                "--merge",
                "--restore-system-paths",
                "--yes",
                "--json",
            ],
        )

        argv, dry_run = mcp.build_command("create_snapshot", {"package": "manual"})
        self.assertTrue(dry_run)
        self.assertEqual(argv[3:], ["snapshots", "create", "manual", "--dry-run"])
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("create_snapshot", {"dry_run": False})
        argv, dry_run = mcp.build_command(
            "create_snapshot", {"package": "demo", "manager": "timeshift", "dry_run": False, "yes": True}
        )
        self.assertFalse(dry_run)
        self.assertEqual(argv[3:], ["snapshots", "create", "demo", "--manager", "timeshift"])

    def test_new_task_arguments_are_validated(self):
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("restore_trash", {"path": "bad\npath"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("restore_trash", {})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("restore_trash", {"path": "/tmp/a", "replace": "yes"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("list_recovery", {"limit": 0})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("list_recovery", {"limit": True})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("list_snapshots", {"manager": "other"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("create_snapshot", {"package": "../bad"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("recover", {"operation": "bad op"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("recover", {"snapshot_id": "bad/snapshot"})
        with self.assertRaises(mcp.TaskError):
            mcp.build_command("recover", {"last": False})

    def test_summary_counts_removals_and_space(self):
        stdout = (
            "  /tmp/a: deleted\n"
            "remove demo: removed\n"
            "  removed /tmp/demo.AppImage\n"
            "  /tmp/b: dry-run: delete /tmp/b\n"
            "Total freed space: 2.0 KiB\n"
        )
        summary = mcp._summarize(stdout)
        self.assertEqual(summary["removed"], 3)
        self.assertEqual(summary["would_remove"], 1)
        self.assertEqual(summary["space_saved"], "2.0 KiB")

    def test_actions_preserve_exact_app_wording(self):
        stdout = (
            "\n[demo] candidate names: demo\n"
            "  leftovers found: 2\n"
            "remove demo: removed\n"
            "\nDeleting 2 leftover paths...\n"
            "  /tmp/a: deleted\n"
            "  /tmp/b: moved to trash /home/u/.local/share/Trash/files/b\n"
            "  /tmp/c: dry-run: delete /tmp/c\n"
            "  /tmp/d: refused (protected): /tmp/d\n"
        )
        actions = mcp._parse_actions(stdout, "remove_packages", False)
        self.assertEqual(
            actions,
            [
                {
                    "kind": "package",
                    "target": "demo",
                    "action": "removed",
                    "applied": True,
                    "wording": "remove demo: removed",
                },
                {
                    "kind": "leftover",
                    "target": "/tmp/a",
                    "action": "deleted",
                    "applied": True,
                    "wording": "/tmp/a: deleted",
                },
                {
                    "kind": "leftover",
                    "target": "/tmp/b",
                    "action": "moved-to-trash",
                    "applied": True,
                    "wording": "/tmp/b: moved to trash /home/u/.local/share/Trash/files/b",
                },
                {
                    "kind": "leftover",
                    "target": "/tmp/c",
                    "action": "dry-run",
                    "applied": False,
                    "wording": "/tmp/c: dry-run: delete /tmp/c",
                },
                {
                    "kind": "leftover",
                    "target": "/tmp/d",
                    "action": "failed",
                    "applied": False,
                    "wording": "/tmp/d: refused (protected): /tmp/d",
                },
            ],
        )

    def test_actions_cover_appimage_orphans_and_flatpak(self):
        appimage_stdout = (
            "  removed /home/u/Demo.AppImage\n"
            "  moved to trash /home/u/.local/share/Trash/files/Cache\n"
            "  [candidate] /home/u/.cache/demo\n"
        )
        actions = mcp._parse_actions(appimage_stdout, "purge_appimage", False)
        self.assertEqual(
            [(a["target"], a["action"], a["applied"]) for a in actions],
            [
                ("/home/u/Demo.AppImage", "removed", True),
                ("/home/u/.local/share/Trash/files/Cache", "moved-to-trash", True),
                ("/home/u/.cache/demo", "dry-run", False),
            ],
        )
        orphan_stdout = (
            "Orphaned packages: libfoo, libbar\n"
            "Flatpak unused runtimes: org.example.Runtime\n"
        )
        actions = mcp._parse_actions(orphan_stdout, "purge_orphans", True)
        self.assertEqual(
            [(a["kind"], a["target"], a["action"], a["wording"]) for a in actions],
            [
                ("package", "libfoo", "dry-run", "Orphaned packages: libfoo, libbar"),
                ("package", "libbar", "dry-run", "Orphaned packages: libfoo, libbar"),
                (
                    "flatpak_runtime",
                    "org.example.Runtime",
                    "dry-run",
                    "Flatpak unused runtimes: org.example.Runtime",
                ),
            ],
        )
        real_stdout = (
            "Orphaned packages: libfoo\n"
            "remove libfoo: removed\n"
            "remove unused Flatpak runtimes: removed unused Flatpak runtimes\n"
        )
        actions = mcp._parse_actions(real_stdout, "purge_orphans", False)
        self.assertEqual(
            [(a["kind"], a["target"], a["action"], a["applied"]) for a in actions],
            [
                ("package", "libfoo", "removed", True),
                ("flatpak_runtime", "unused runtimes", "removed", True),
            ],
        )

    def test_output_truncation(self):
        text = "x" * (mcp.MAX_OUTPUT_CHARS + 100)
        trimmed = mcp._trim(text)
        self.assertTrue(trimmed.endswith("\n... output truncated ..."))
        self.assertEqual(len(trimmed), mcp.MAX_OUTPUT_CHARS + len("\n... output truncated ..."))
        self.assertEqual(mcp._trim(None), "")


class RunTaskTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mcp-run-")
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        _clear_runs()

    def tearDown(self):
        _clear_runs()
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_run_task_reports_output_and_sanitizes_env(self):
        cp = SimpleNamespace(
            returncode=0,
            stdout="  /tmp/a: deleted\nTotal freed space: 1.0 KiB\n",
            stderr="",
        )
        config.save_gui_settings({"mcp_allow_destructive": True})
        with (
            mock.patch.dict(os.environ, {"SUDO_ASKPASS": "/tmp/private-askpass"}),
            mock.patch("package_purger.mcp.subprocess.run", return_value=cp) as run,
        ):
            report = mcp.run_task(
                "purge_leftovers",
                {"names": ["demo"], "dry_run": False, "yes": True},
            )
        self.assertTrue(report["ok"])
        self.assertEqual(report["removed"], 1)
        self.assertEqual(report["space_saved"], "1.0 KiB")
        self.assertEqual(
            report["actions"],
            [
                {
                    "kind": "leftover",
                    "target": "/tmp/a",
                    "action": "deleted",
                    "applied": True,
                    "wording": "/tmp/a: deleted",
                }
            ],
        )
        self.assertEqual(report["returncode"], 0)
        argv = run.call_args.args[0]
        self.assertIn("--yes", argv)
        self.assertNotIn("SUDO_ASKPASS", run.call_args.kwargs["env"])
        self.assertEqual(run.call_args.kwargs["env"]["PACKAGE_PURGER_ELEVATION"], "pkexec")
        self.assertEqual(report["task"], "purge_leftovers")
        self.assertFalse(report["dry_run"])
        self.assertIn("id", report)
        self.assertIn("duration", report)
        self.assertIn("command", report)
        self.assertEqual(len(mcp.recent_runs(10)), 1)

    def test_destructive_run_denied_when_switch_off(self):
        with mock.patch("package_purger.mcp.subprocess.run") as run:
            with self.assertRaises(mcp.TaskError):
                mcp.run_task(
                    "purge_leftovers",
                    {"names": ["demo"], "dry_run": False, "yes": True},
                )
        run.assert_not_called()

    def test_destructive_run_reads_config_per_task(self):
        cp = SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            with self.assertRaises(mcp.TaskError):
                mcp.run_task("purge_orphans", {"dry_run": False, "yes": True})
            config.save_gui_settings({"mcp_allow_destructive": True})
            self.assertTrue(mcp.run_task("purge_orphans", {"dry_run": False, "yes": True})["ok"])
            config.save_gui_settings({"mcp_allow_destructive": False})
            with self.assertRaises(mcp.TaskError):
                mcp.run_task("purge_orphans", {"dry_run": False, "yes": True})

    def test_lock_contention_is_reported(self):
        self.assertTrue(mcp._RUN_LOCK.acquire(blocking=False))
        try:
            with self.assertRaises(mcp.TaskError):
                mcp.run_task("scan_leftovers", {})
        finally:
            mcp._RUN_LOCK.release()

    def test_timeout_is_reported(self):
        with mock.patch(
            "package_purger.mcp.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["x"], 1),
        ):
            report = mcp.run_task("scan_leftovers", {})
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 124)
        self.assertIn("timed out", report["stderr"])

    def test_nonzero_exit_is_reported(self):
        cp = SimpleNamespace(returncode=2, stdout="", stderr="failed")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task("scan_leftovers", {})
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 2)
        self.assertEqual(report["stderr"], "failed")

    def test_oserror_is_reported(self):
        with mock.patch(
            "package_purger.mcp.subprocess.run",
            side_effect=OSError("exec failed"),
        ):
            report = mcp.run_task("scan_leftovers", {})
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 1)
        self.assertIn("failed to start task", report["stderr"])

    def test_normal_destructive_run_rejected_without_yes(self):
        config.save_gui_settings({"mcp_allow_destructive": True})
        with mock.patch("package_purger.mcp.subprocess.run") as run:
            with self.assertRaises(mcp.TaskError):
                mcp.run_task("purge_leftovers", {"names": ["demo"], "dry_run": False})
        run.assert_not_called()

    def test_new_read_only_tasks_expose_structured_payloads(self):
        trash_entries = [{"kind": "user", "original": "/home/u/a", "location": "/trash/a"}]
        journal_entries = [{"operation_id": "op-1", "mode": "trash", "paths": []}]
        snapshots = [{"manager": "snapper", "id": "42", "timestamp": "t", "description": "d"}]
        status = {"manager": "snapper", "create_would_succeed": False, "reasons": ["not configured"]}
        cases = [
            ("list_trash", {}, trash_entries, "entries"),
            ("list_recovery", {"limit": 5}, journal_entries, "entries"),
            ("list_snapshots", {"manager": "snapper"}, snapshots, "entries"),
            ("snapshot_status", {}, status, "status"),
        ]
        for task, payload, value, field in cases:
            cp = SimpleNamespace(returncode=0, stdout=json.dumps(value), stderr="")
            with self.subTest(task=task), mock.patch(
                "package_purger.mcp.subprocess.run", return_value=cp
            ):
                report = mcp.run_task(task, payload)
            self.assertTrue(report["ok"])
            self.assertTrue(report["dry_run"])
            self.assertEqual(report[field], value)
            self.assertEqual(report["actions"], [])

    def test_trash_restore_actions_use_exact_wording(self):
        cases = [
            ({}, 0, "dry-run: would restore /trash/a -> /tmp/a", "dry-run", False),
            (
                {"dry_run": False, "yes": True},
                0,
                "restored /tmp/a",
                "restored",
                True,
            ),
            (
                {"dry_run": False, "yes": True},
                1,
                "refused (existing path, use --replace): /tmp/a",
                "failed",
                False,
            ),
        ]
        config.save_gui_settings({"mcp_allow_destructive": True})
        for payload, rc, message, action, applied in cases:
            cp = SimpleNamespace(returncode=rc, stdout=message + "\n", stderr="")
            with self.subTest(action=action), mock.patch(
                "package_purger.mcp.subprocess.run", return_value=cp
            ):
                report = mcp.run_task("restore_trash", {"path": "/tmp/a", **payload})
            self.assertEqual(report["ok"], rc == 0)
            self.assertEqual(
                report["actions"],
                [
                    {
                        "kind": "trash_restore",
                        "target": "/tmp/a",
                        "action": action,
                        "applied": applied,
                        "wording": message,
                    }
                ],
            )
            self.assertEqual(report["restored"], 1 if applied else 0)

    def test_empty_trash_and_create_snapshot_actions(self):
        config.save_gui_settings({"mcp_allow_destructive": True})
        cp = SimpleNamespace(returncode=0, stdout="emptied 2 entries\n", stderr="")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task("empty_trash", {"dry_run": False, "yes": True})
        self.assertEqual(report["removed"], 1)
        self.assertEqual(report["actions"][0]["action"], "emptied")
        self.assertTrue(report["actions"][0]["applied"])
        self.assertEqual(report["actions"][0]["wording"], "emptied 2 entries")

        cp = SimpleNamespace(returncode=0, stdout="trash is empty\n", stderr="")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task("empty_trash", {"dry_run": False, "yes": True})
        self.assertEqual(report["actions"][0]["action"], "already-empty")
        self.assertFalse(report["actions"][0]["applied"])

        cp = SimpleNamespace(
            returncode=0,
            stdout="Creating snapshot via timeshift...\n  $ pkexec timeshift --create\nsnapshot created\n",
            stderr="",
        )
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task("create_snapshot", {"package": "demo", "dry_run": False, "yes": True})
        self.assertEqual(report["created"], 1)
        self.assertEqual(report["actions"][0]["kind"], "snapshot")
        self.assertEqual(report["actions"][0]["action"], "created")
        self.assertTrue(report["actions"][0]["applied"])
        self.assertEqual(report["actions"][0]["wording"], "snapshot created")

    def test_recover_actions_expose_results_and_exact_wording(self):
        config.save_gui_settings({"mcp_allow_destructive": True})
        results = [
            {"path": "/tmp/a", "ok": True, "message": "restored /tmp/a"},
            {"path": "/etc/b", "ok": False, "message": "skipped (system path; restore_system_paths off)"},
        ]
        cp = SimpleNamespace(returncode=1, stdout=json.dumps(results), stderr="")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task(
                "recover",
                {"operation": "op-1", "dry_run": False, "yes": True},
            )
        self.assertEqual(report["results"], results)
        self.assertEqual(
            report["actions"],
            [
                {
                    "kind": "recovery",
                    "target": "/tmp/a",
                    "action": "restored",
                    "applied": True,
                    "wording": "OK: /tmp/a  restored /tmp/a",
                },
                {
                    "kind": "recovery",
                    "target": "/etc/b",
                    "action": "failed",
                    "applied": False,
                    "wording": "FAIL: /etc/b  skipped (system path; restore_system_paths off)",
                },
            ],
        )
        self.assertEqual(report["restored"], 1)

        cp = SimpleNamespace(returncode=0, stdout="No deletion journal entries.\n", stderr="")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            report = mcp.run_task("recover", {})
        self.assertEqual(report["actions"][0]["action"], "no-op")
        self.assertEqual(report["actions"][0]["wording"], "No deletion journal entries.")


class ProtocolTests(unittest.TestCase):
    def test_initialize_negotiates_protocol_version(self):
        response = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            }
        )
        self.assertEqual(response["id"], 1)
        result = response["result"]
        self.assertEqual(result["protocolVersion"], "2025-03-26")
        self.assertIn("tools", result["capabilities"])
        self.assertIn("actions", result["instructions"])
        self.assertIn("wording", result["instructions"])
        self.assertEqual(result["serverInfo"]["name"], "package-purger")
        self.assertEqual(result["serverInfo"]["version"], mcp.__version__)

        fallback = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {"protocolVersion": "1900-01-01"},
            }
        )
        self.assertEqual(fallback["result"]["protocolVersion"], mcp.PROTOCOL_VERSION)

    def test_initialized_notification_has_no_response(self):
        self.assertIsNone(
            mcp.handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
            )
        )
        self.assertIsNone(
            mcp.handle_message({"jsonrpc": "2.0", "method": "notifications/unknown"})
        )

    def test_ping_and_tools_list(self):
        ping = mcp.handle_message({"jsonrpc": "2.0", "id": "p", "method": "ping"})
        self.assertEqual(ping["result"], {})

        listing = mcp.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in listing["result"]["tools"]}
        self.assertEqual(
            set(tools),
            {
                "list_tasks",
                "get_logs",
                "get_settings",
                "update_settings",
                "scan_leftovers",
                "purge_orphans",
                "purge_leftovers",
                "purge_appimage",
                "remove_packages",
                "list_trash",
                "restore_trash",
                "empty_trash",
                "list_recovery",
                "recover",
                "list_snapshots",
                "snapshot_status",
                "create_snapshot",
            },
        )
        for task_name in mcp.TASKS:
            schema = tools[task_name]["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertIn("dry_run", schema["properties"])
            self.assertTrue(schema["properties"]["dry_run"]["default"])
            self.assertIn("yes", schema["properties"])
            self.assertFalse(schema["properties"]["yes"]["default"])
            self.assertFalse(schema["additionalProperties"])
        purge_schema = tools["purge_leftovers"]["inputSchema"]
        self.assertIn("names", purge_schema["required"])
        self.assertEqual(purge_schema["properties"]["names"]["items"]["type"], "string")
        self.assertIn("wording", tools["purge_leftovers"]["description"])
        self.assertIn("actions", tools["remove_packages"]["description"])
        update_schema = tools["update_settings"]["inputSchema"]
        self.assertEqual(update_schema["required"], ["settings"])
        self.assertNotIn(
            "mcp_allow_destructive",
            update_schema["properties"]["settings"]["properties"],
        )
        self.assertIn("mcp_allow_destructive", tools["update_settings"]["description"])

    def test_unknown_method_and_invalid_params(self):
        unknown = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "resources/list"}
        )
        self.assertEqual(unknown["error"]["code"], -32601)

        invalid_cases = [
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": []},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "nope"},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "scan_leftovers", "arguments": []},
            },
        ]
        for message in invalid_cases:
            with self.subTest(message=message):
                response = mcp.handle_message(message)
                self.assertEqual(response["error"]["code"], -32602)

    def test_invalid_requests(self):
        cases = [
            ([], None, -32600),
            ("hello", None, -32600),
            ({"jsonrpc": "1.0", "id": 2, "method": "ping"}, 2, -32600),
            ({"id": 3, "method": "ping"}, 3, -32600),
            ({"jsonrpc": "2.0", "id": 4}, 4, -32600),
        ]
        for message, expected_id, code in cases:
            with self.subTest(message=message):
                response = mcp.handle_message(message)
                self.assertEqual(response["id"], expected_id)
                self.assertEqual(response["error"]["code"], code)
        self.assertIsNone(mcp.handle_message({"jsonrpc": "1.0", "method": "ping"}))

    def test_serve_stdout_is_valid_json_and_survives_errors(self):
        lines = "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18"},
                    }
                ),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                "not json",
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            ]
        )
        out = io.StringIO()
        rc = mcp.serve(io.StringIO(lines + "\n"), out)
        self.assertEqual(rc, 0)
        output_lines = out.getvalue().splitlines()
        self.assertEqual(len(output_lines), 3)
        parsed = [json.loads(line) for line in output_lines]
        self.assertEqual(parsed[0]["id"], 1)
        self.assertEqual(parsed[1]["error"]["code"], -32700)
        self.assertEqual(parsed[2]["result"], {})
        for line in output_lines:
            self.assertNotIn("starting stdio", line)

    def test_serve_empty_and_eof(self):
        out = io.StringIO()
        self.assertEqual(mcp.serve(io.StringIO(""), out), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(mcp.serve(io.StringIO("\n  \n"), out), 0)
        self.assertEqual(out.getvalue(), "")

    def test_oversized_line_is_rejected_and_next_request_works(self):
        big = "x" * (mcp.MAX_REQUEST_BYTES + 100)
        ping = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"})
        out = io.StringIO()
        mcp.serve(io.StringIO(big + "\n" + ping + "\n"), out)
        parsed = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["error"]["code"], -32600)
        self.assertIn("too large", parsed[0]["error"]["message"].lower())
        self.assertEqual(parsed[1]["id"], 9)
        self.assertEqual(parsed[1]["result"], {})

    def test_serve_handles_keyboard_interrupt(self):
        class InterruptingInput:
            def readline(self, *_args):
                raise KeyboardInterrupt

        out = io.StringIO()
        self.assertEqual(mcp.serve(InterruptingInput(), out), 0)
        self.assertEqual(out.getvalue(), "")

    def test_main_threads_sigterm_handler(self):
        with (
            mock.patch.object(mcp, "_configure_logging"),
            mock.patch.object(mcp, "serve", return_value=0),
            mock.patch.object(signal, "getsignal", return_value=signal.SIG_DFL),
            mock.patch.object(signal, "signal") as signal_mock,
        ):
            self.assertEqual(mcp.main([]), 0)
        handlers = [call.args[1] for call in signal_mock.call_args_list if call.args[0] == signal.SIGTERM]
        self.assertIn(mcp._handle_sigterm, handlers)


class ToolCallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mcp-tool-")
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        _clear_runs()

    def tearDown(self):
        _clear_runs()
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_list_tasks_tool(self):
        result = mcp.call_tool("list_tasks", {})
        self.assertFalse(result["isError"])
        tasks = result["structuredContent"]["tasks"]
        ids = {task["id"] for task in tasks}
        self.assertEqual(ids, set(mcp.TASKS) | set(mcp.SETTINGS_TOOLS))
        for task in tasks:
            self.assertIn("name", task)
            self.assertIn("description", task)
            self.assertIn("parameters", task)
            self.assertIn("read_only", task)
            self.assertIn("destructive", task)
            self.assertEqual(task["destructive"], not task["read_only"])
        self.assertTrue(mcp.call_tool("list_tasks", {"extra": 1})["isError"])

    def test_get_logs_tool_limits_and_types(self):
        for task in ("scan_leftovers", "purge_orphans", "purge_leftovers"):
            def fake_run(name, arguments, task=task):
                report = {"id": task, "task": name, "args": arguments, "ok": True}
                mcp._record(report)
                return report

            with mock.patch("package_purger.mcp.run_task", side_effect=fake_run):
                self.assertFalse(mcp.call_tool(task, {})["isError"])
        result = mcp.call_tool("get_logs", {"limit": 2})
        self.assertEqual(
            [run["id"] for run in result["structuredContent"]["runs"]],
            ["purge_orphans", "purge_leftovers"],
        )
        self.assertEqual(len(mcp.call_tool("get_logs", {"limit": 0})["structuredContent"]["runs"]), 1)
        self.assertEqual(len(mcp.call_tool("get_logs", {"limit": 99999})["structuredContent"]["runs"]), 3)
        self.assertTrue(mcp.call_tool("get_logs", {"limit": True})["isError"])
        self.assertTrue(mcp.call_tool("get_logs", {"limit": "5"})["isError"])
        self.assertTrue(mcp.call_tool("get_logs", {"extra": 1})["isError"])

    def test_get_settings_omits_secrets_and_marks_protected_keys(self):
        config.save_config(
            {
                "gui": {
                    "theme_mode": "dark",
                    "password": "do-not-leak",
                    "api_token": "also-secret",
                }
            }
        )
        result = mcp.call_tool("get_settings", {})
        self.assertFalse(result["isError"])
        data = result["structuredContent"]
        self.assertTrue(data["ok"])
        self.assertEqual(data["settings"]["theme_mode"], "dark")
        self.assertNotIn("password", data["settings"])
        self.assertNotIn("api_token", data["settings"])
        self.assertIn("theme_mode", data["writable_keys"])
        self.assertNotIn("mcp_allow_destructive", data["writable_keys"])
        self.assertEqual(data["protected_keys"], ["mcp_allow_destructive"])
        self.assertEqual(data["config_path"], str(Path(self._tmp.name) / "config.json"))
        self.assertTrue(mcp.call_tool("get_settings", {"extra": 1})["isError"])

    def test_update_settings_dry_run_and_real_gates(self):
        result = mcp.call_tool(
            "update_settings",
            {"settings": {"theme_mode": "dark", "extra_protected_paths": ["/tmp/keep"]}},
        )
        self.assertFalse(result["isError"])
        report = result["structuredContent"]
        self.assertTrue(report["dry_run"])
        self.assertEqual(
            [(change["key"], change["after"]) for change in report["changes"]],
            [("theme_mode", "dark"), ("extra_protected_paths", ["/tmp/keep"])],
        )
        self.assertTrue(all(action["action"] == "dry-run" for action in report["actions"]))
        self.assertTrue(all(not action["applied"] for action in report["actions"]))
        self.assertEqual(config.gui_settings()["theme_mode"], "auto")
        self.assertIn("would set theme_mode:", report["actions"][0]["wording"])

        denied = mcp.call_tool(
            "update_settings",
            {"settings": {"theme_mode": "dark"}, "dry_run": False, "yes": True},
        )
        self.assertTrue(denied["isError"])
        self.assertIn("mcp_allow_destructive", denied["structuredContent"]["error"])
        self.assertEqual(config.gui_settings()["theme_mode"], "auto")

        config.save_gui_settings({"mcp_allow_destructive": True})
        no_yes = mcp.call_tool(
            "update_settings",
            {"settings": {"theme_mode": "dark"}, "dry_run": False},
        )
        self.assertTrue(no_yes["isError"])
        self.assertIn("yes", no_yes["structuredContent"]["error"])

        applied = mcp.call_tool(
            "update_settings",
            {"settings": {"theme_mode": "dark"}, "dry_run": False, "yes": True},
        )
        self.assertFalse(applied["isError"])
        report = applied["structuredContent"]
        self.assertFalse(report["dry_run"])
        self.assertEqual(config.gui_settings()["theme_mode"], "dark")
        self.assertEqual(config.gui_settings()["mcp_allow_destructive"], True)
        self.assertEqual(report["actions"][0]["action"], "updated")
        self.assertTrue(report["actions"][0]["applied"])
        self.assertEqual(report["actions"][0]["wording"], "set theme_mode: 'auto' -> 'dark'")

        unchanged = mcp.call_tool(
            "update_settings",
            {"settings": {"theme_mode": "dark"}, "dry_run": False, "yes": True},
        )
        self.assertFalse(unchanged["isError"])
        self.assertEqual(unchanged["structuredContent"]["changes"], [])
        self.assertEqual(unchanged["structuredContent"]["actions"][0]["action"], "unchanged")
        self.assertFalse(unchanged["structuredContent"]["actions"][0]["applied"])

        logs = mcp.call_tool("get_logs", {"limit": 10})["structuredContent"]["runs"]
        self.assertTrue(any(run.get("task") == "update_settings" for run in logs))

    def test_update_settings_rejects_protected_secret_and_invalid_values(self):
        bad_cases = [
            {"settings": {"mcp_allow_destructive": True}},
            {"settings": {"mcp": {"allow_destructive": True}}},
            {"settings": {"password": "leak"}},
            {"settings": {"theme_mode": "neon"}},
            {"settings": {"max_results": 1}},
            {"settings": {"max_results": True}},
            {"settings": {"extra_protected_paths": "/tmp"}},
            {"settings": {"language": "xx"}},
            {"settings": {"text_scale": 999}},
            {"settings": {}},
            {"settings": "theme_mode=dark"},
            {"settings": {"theme_mode": "dark"}, "extra": 1},
        ]
        for args in bad_cases:
            with self.subTest(args=args):
                result = mcp.call_tool("update_settings", args)
                self.assertTrue(result["isError"])
                self.assertFalse(result["structuredContent"]["ok"])
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])

    def test_update_settings_lock_contention(self):
        self.assertTrue(mcp._RUN_LOCK.acquire(blocking=False))
        try:
            result = mcp.call_tool("update_settings", {"settings": {"theme_mode": "dark"}})
        finally:
            mcp._RUN_LOCK.release()
        self.assertTrue(result["isError"])
        self.assertIn("already running", result["structuredContent"]["error"])

    def test_each_task_tool_invokes_run_task(self):
        cases = {
            "scan_leftovers": {"deep": True},
            "purge_orphans": {},
            "purge_leftovers": {"names": ["demo"]},
            "purge_appimage": {"name": "demo.AppImage"},
            "remove_packages": {"packages": ["demo"]},
        }
        for name, arguments in cases.items():
            with self.subTest(name=name), mock.patch(
                "package_purger.mcp.run_task",
                return_value={"id": "run", "task": name, "ok": True},
            ) as run_task:
                result = mcp.call_tool(name, arguments)
                run_task.assert_called_once_with(name, arguments)
                self.assertFalse(result["isError"])
                self.assertEqual(result["structuredContent"]["task"], name)

    def test_new_task_tools_invoke_run_task(self):
        cases = {
            "list_trash": {},
            "restore_trash": {"path": "/tmp/demo"},
            "empty_trash": {"dry_run": True},
            "list_recovery": {"limit": 5},
            "recover": {"operation": "op-1"},
            "list_snapshots": {"manager": "timeshift"},
            "snapshot_status": {},
            "create_snapshot": {"package": "demo"},
        }
        for name, arguments in cases.items():
            with self.subTest(name=name), mock.patch(
                "package_purger.mcp.run_task",
                return_value={"id": "run", "task": name, "ok": True},
            ) as run_task:
                result = mcp.call_tool(name, arguments)
                run_task.assert_called_once_with(name, arguments)
                self.assertFalse(result["isError"])
                self.assertEqual(result["structuredContent"]["task"], name)

    def test_task_tool_validation_errors_are_structured(self):
        for name, arguments in (
            ("purge_leftovers", {"names": ["../../etc"]}),
            ("purge_orcheckbox", {}),
            ("purge_leftovers", {"names": ["demo"], "unknown": True}),
            ("scan_leftovers", {"deep": "yes"}),
        ):
            if name == "purge_orcheckbox":
                response = mcp.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    }
                )
                self.assertEqual(response["error"]["code"], -32602)
                continue
            with self.subTest(name=name, arguments=arguments):
                result = mcp.call_tool(name, arguments)
                self.assertTrue(result["isError"])
                self.assertFalse(result["structuredContent"]["ok"])
                self.assertIn("error", result["structuredContent"])

    def test_task_tool_nonzero_exit_sets_is_error(self):
        cp = SimpleNamespace(returncode=1, stdout="", stderr="failed")
        with mock.patch("package_purger.mcp.subprocess.run", return_value=cp):
            result = mcp.call_tool("scan_leftovers", {})
        self.assertTrue(result["isError"])
        self.assertFalse(result["structuredContent"]["ok"])
        self.assertEqual(result["structuredContent"]["returncode"], 1)

    def test_task_tool_lock_contention_sets_is_error(self):
        self.assertTrue(mcp._RUN_LOCK.acquire(blocking=False))
        try:
            result = mcp.call_tool("scan_leftovers", {})
        finally:
            mcp._RUN_LOCK.release()
        self.assertTrue(result["isError"])
        self.assertIn("already running", result["structuredContent"]["error"])

    def test_task_tool_timeout_sets_is_error(self):
        with mock.patch(
            "package_purger.mcp.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["x"], 1),
        ):
            result = mcp.call_tool("scan_leftovers", {})
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["returncode"], 124)

    def test_task_tool_permission_denied_sets_is_error(self):
        result = mcp.call_tool(
            "purge_leftovers",
            {"names": ["demo"], "dry_run": False, "yes": True},
        )
        self.assertTrue(result["isError"])
        self.assertIn("mcp_allow_destructive", result["structuredContent"]["error"])

    def test_no_network_or_socket_calls(self):
        import socket

        source = Path(mcp.__file__).read_text(encoding="utf-8")
        for forbidden in ("http.server", "BaseHTTPRequestHandler", "ThreadingHTTPServer", "socket", "urllib"):
            self.assertNotIn(forbidden, source)
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            self.assertFalse(mcp.call_tool("list_tasks", {})["isError"])
            response = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(len(response["result"]["tools"]), 17)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mcp-launch-")
        self.env = dict(os.environ)
        self.env.update(
            {
                "PACKAGE_PURGER_NO_NETWORK": "1",
                "PACKAGE_PURGER_CONFIG": str(Path(self._tmp.name) / "config.json"),
                "PACKAGE_PURGER_LOG_DIR": str(Path(self._tmp.name) / "logs"),
                "XDG_DATA_HOME": str(Path(self._tmp.name) / "data"),
                "PYTHONPATH": str(ROOT) + os.pathsep + self.env.get("PYTHONPATH", ""),
            }
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_module_stdio_process_works_without_gui(self):
        requests = "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18"},
                    }
                ),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            ]
        )
        result = subprocess.run(
            [sys.executable, "-m", "package_purger.mcp"],
            cwd=str(ROOT),
            env=self.env,
            input=requests + "\n",
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        stdout_lines = result.stdout.splitlines()
        self.assertEqual(len(stdout_lines), 2)
        parsed = [json.loads(line) for line in stdout_lines]
        self.assertEqual(parsed[0]["id"], 1)
        self.assertEqual(parsed[1]["id"], 2)
        self.assertIn("starting stdio MCP server", result.stderr)
        self.assertNotIn("starting stdio MCP server", result.stdout)

    def test_import_does_not_load_gtk_or_gui(self):
        code = (
            "import sys\n"
            "from package_purger import mcp\n"
            "response = mcp.handle_message({'jsonrpc':'2.0','id':1,'method':'tools/list'})\n"
            "assert len(response['result']['tools']) == 17\n"
            "assert 'gi' not in sys.modules, sorted(k for k in sys.modules if k.startswith('gi'))\n"
            "assert 'package_purger.gui' not in sys.modules\n"
            "print('no-gui-ok')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "no-gui-ok")

    def test_console_script_and_packaging_paths_are_configured(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(
            pyproject,
            r'(?m)^package-purger-mcp\s*=\s*"package_purger\.mcp:main"$',
        )
        for spec in (
            ROOT / "packaging" / "rpm" / "package-purger.spec",
            ROOT / "packaging" / "suse" / "package-purger.spec",
        ):
            self.assertIn("%{_bindir}/package-purger-mcp", spec.read_text(encoding="utf-8"))
        appimage = (ROOT / "scripts" / "build-appimage.sh").read_text(encoding="utf-8")
        self.assertIn('"\\${1:-}" = "--mcp"', appimage)
        self.assertIn("package_purger.mcp", appimage)

    def test_no_mtp_references_remain_in_active_tree(self):
        self.assertIsNone(importlib.util.find_spec("package_purger.mtp"))
        with self.assertRaises(ModuleNotFoundError):
            __import__("package_purger.mtp")

        roots = [
            ROOT / "package_purger",
            ROOT / "scripts",
            ROOT / "packaging",
            ROOT / "tests",
            ROOT / "docs",
            ROOT / "pyproject.toml",
            ROOT / "README.md",
            ROOT / "CHANGELOG.md",
            ROOT / "MANIFEST.in",
        ]
        skip = {
            Path("tests/test_mcp.py"),
            Path("docs/NEXT-RELEASE-PLAN.md"),
            Path("docs/RELEASE-1.0.3.md"),
        }
        pattern = re.compile(r"\bmtp\w*\b", re.IGNORECASE)
        hits = []
        for root in roots:
            files = [root] if root.is_file() else sorted(root.rglob("*"))
            for path in files:
                if not path.is_file():
                    continue
                rel = path.relative_to(ROOT)
                if rel in skip or "__pycache__" in rel.parts or path.suffix in (".mo", ".pyc"):
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                for lineno, line in enumerate(text.splitlines(), 1):
                    if pattern.search(line):
                        hits.append(f"{rel}:{lineno}: {line.strip()[:100]}")
        self.assertEqual(hits, [])


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GuiSettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mcp-gui-")
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        self.window = PackagePurgerWindow()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_mcp_settings_page_and_controls(self):
        self.assertTrue(hasattr(self.window, "mcp_allow_destructive_row"))
        self.assertTrue(hasattr(self.window, "mcp_command_row"))
        row = self.window.mcp_allow_destructive_row
        self.assertFalse(row.get_active())
        self.assertIn("package-purger-mcp", self.window.mcp_command_row.get_subtitle())
        for name in (
            "mtp_enable",
            "mtp_port",
            "mtp_user",
            "mtp_password",
            "mtp_status",
            "_build_mtp_group",
            "_apply_mtp",
        ):
            self.assertFalse(hasattr(self.window, name), name)
        self.assertFalse(hasattr(self.window, "mtp"))

        names = []
        stack = self.window.settings_view_stack
        model = stack.get_pages()
        for index in range(model.get_n_items()):
            names.append(model.get_item(index).get_name())
        self.assertIn("mcp", names)
        self.assertNotIn("remote", names)

    def test_mcp_switch_persists_and_resets(self):
        row = self.window.mcp_allow_destructive_row
        row.set_active(True)
        self.assertTrue(config.gui_settings()["mcp_allow_destructive"])
        row.set_active(False)
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])

        config.save_gui_settings({"mcp_allow_destructive": True})
        self.window._reset_settings()
        self.assertFalse(config.gui_settings()["mcp_allow_destructive"])
        self.assertFalse(self.window.mcp_allow_destructive_row.get_active())

    def test_search_finds_agent_integration(self):
        self.window.settings_search.set_text("agent integration")
        self.window._filter_settings()
        page = self.window.settings_view_stack.get_child_by_name("mcp")
        self.assertTrue(page.get_visible())
        self.window.settings_search.set_text("")
        self.window._filter_settings()

    def test_copy_mcp_command(self):
        clipboard = mock.Mock()
        with (
            mock.patch.object(self.window, "get_clipboard", return_value=clipboard),
            mock.patch.object(self.window, "_toast") as toast,
        ):
            self.window._copy_mcp_command()
        clipboard.set_text.assert_called_once_with("package-purger-mcp", -1)
        toast.assert_called_once()


if __name__ == "__main__":
    unittest.main()
