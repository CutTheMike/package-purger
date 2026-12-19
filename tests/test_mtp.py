"""Tests for the local MTP bridge."""

from __future__ import annotations

import base64
import json
import os
import stat
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config, mtp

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
            'gi is importable but the GUI import failed; ignoring this would silently '
            'skip GUI tests (B9 strict mode) ' + repr(_exc)
        ) from _exc



class ConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-config-")
        self.path = Path(self._tmp.name) / "config.json"
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(self.path)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_save_creates_private_file(self):
        config.save_mtp_settings(8099, "user", "secret")
        self.assertTrue(self.path.exists())
        mode = stat.S_IMODE(self.path.stat().st_mode)
        self.assertEqual(mode, 0o600)
        settings = config.mtp_settings()
        self.assertEqual(settings["port"], 8099)
        self.assertEqual(settings["username"], "user")
        self.assertTrue(settings["password_hash"])

    def test_password_is_hashed_and_verified(self):
        config.save_mtp_settings(8080, "user", "secret")
        self.assertNotIn("secret", self.path.read_text(encoding="utf-8"))
        self.assertTrue(config.verify_credentials("user", "secret"))
        self.assertFalse(config.verify_credentials("user", "wrong"))
        self.assertFalse(config.verify_credentials("other", "secret"))
        self.assertFalse(config.verify_credentials("äg", "secret"))

    def test_blank_password_keeps_existing_hash(self):
        config.save_mtp_settings(8080, "user", "secret")
        before = config.mtp_settings()["password_hash"]
        config.save_mtp_settings(9090, "user2", None)
        after = config.mtp_settings()
        self.assertEqual(after["password_hash"], before)
        self.assertEqual(after["username"], "user2")
        self.assertEqual(after["port"], 9090)

    def test_missing_credentials_do_not_verify(self):
        self.assertFalse(config.verify_credentials("user", "secret"))


class CommandTests(unittest.TestCase):
    def test_unknown_task_rejected(self):
        with self.assertRaises(mtp.TaskError):
            mtp.build_command("rm_rf", {})

    def test_scan_is_read_only(self):
        argv, dry_run = mtp.build_command("scan_leftovers", {"deep": True})
        self.assertTrue(dry_run)
        self.assertIn("scan", argv)
        self.assertIn("--deep", argv)
        self.assertNotIn("--yes", argv)

    def test_real_run_requires_yes(self):
        with self.assertRaises(mtp.TaskError):
            mtp.build_command("purge_leftovers", {"names": ["demo"], "dry_run": False})
        argv, dry_run = mtp.build_command("purge_leftovers", {"names": ["demo"], "dry_run": False, "yes": True})
        self.assertFalse(dry_run)
        self.assertIn("--yes", argv)
        self.assertIn("--no-snapshot", argv)

    def test_dry_run_is_the_default(self):
        argv, dry_run = mtp.build_command("purge_leftovers", {"names": ["demo"]})
        self.assertTrue(dry_run)
        self.assertIn("--dry-run", argv)
        self.assertNotIn("--yes", argv)

    def test_names_are_validated(self):
        for bad in ("../../etc", "-rf", "a b", "x/y", ""):
            with self.assertRaises(mtp.TaskError):
                mtp.build_command("purge_leftovers", {"names": [bad]})

    def test_appimage_and_orphan_commands(self):
        argv, _ = mtp.build_command("purge_appimage", {"name": "demo.AppImage"})
        self.assertIn("--appimage", argv)
        self.assertIn("demo.AppImage", argv)
        argv, _ = mtp.build_command("purge_orphans", {"dry_run": False, "yes": True})
        self.assertIn("orphans", argv)
        self.assertIn("--yes", argv)

    def test_boolean_options_are_type_checked(self):
        with self.assertRaises(mtp.TaskError):
            mtp.build_command("purge_leftovers", {"names": ["demo"], "deep": "yes"})

    def test_summary_counts_removals_and_space(self):
        stdout = (
            "  /tmp/a: deleted\n"
            "remove demo: removed\n"
            "  removed /tmp/demo.AppImage\n"
            "  /tmp/b: dry-run: delete /tmp/b\n"
            "Total freed space: 2.0 KiB\n"
        )
        summary = mtp._summarize(stdout)
        self.assertEqual(summary["removed"], 3)
        self.assertEqual(summary["would_remove"], 1)
        self.assertEqual(summary["space_saved"], "2.0 KiB")


class RunTaskTests(unittest.TestCase):
    def test_run_task_reports_output(self):
        cp = SimpleNamespace(
            returncode=0,
            stdout="  /tmp/a: removed\nTotal freed space: 1.0 KiB\n",
            stderr="",
        )
        with (
            mock.patch("package_purger.mtp.subprocess.run", return_value=cp) as run,
            mock.patch("package_purger.mtp.config.gui_settings", return_value={"mtp_allow_destructive": True}),
        ):
            report = mtp.run_task(
                "purge_leftovers",
                {"names": ["demo"], "dry_run": False, "yes": True},
            )
        self.assertTrue(report["ok"])
        self.assertEqual(report["removed"], 1)
        self.assertEqual(report["space_saved"], "1.0 KiB")
        self.assertEqual(report["returncode"], 0)
        self.assertIn("--yes", run.call_args[0][0])

    def test_timeout_is_reported(self):
        import subprocess

        with mock.patch(
            "package_purger.mtp.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["x"], 1),
        ):
            report = mtp.run_task("scan_leftovers", {})
        self.assertFalse(report["ok"])
        self.assertEqual(report["returncode"], 124)
        self.assertIn("timed out", report["stderr"])


class ServerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mtp-")
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        config.save_mtp_settings(8080, "user", "secret")
        self.controller = mtp.MTPController()
        self.port = self.controller.start(0)
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.controller.stop()
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def _request(self, path, *, method="GET", body=None, auth=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if auth:
            token = base64.b64encode(auth.encode()).decode()
            req.add_header("Authorization", f"Basic {token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        return urllib.request.urlopen(req, timeout=5)

    def test_requires_auth(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request("/list_tasks")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request("/list_tasks", auth="user:wrong")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

    def test_list_tasks(self):
        with self._request("/list_tasks", auth="user:secret") as resp:
            self.assertEqual(resp.status, 200)
            payload = json.loads(resp.read())
        ids = {task["id"] for task in payload["tasks"]}
        self.assertIn("scan_leftovers", ids)
        self.assertIn("purge_orphans", ids)

    def test_get_logs(self):
        with self._request("/get_logs?limit=5", auth="user:secret") as resp:
            payload = json.loads(resp.read())
        self.assertIsInstance(payload["runs"], list)

    def test_unknown_route(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request("/nope", auth="user:secret")
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_trigger_validates_before_running(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request(
                "/trigger/purge_leftovers",
                method="POST",
                body={"names": ["../../etc"]},
                auth="user:secret",
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request(
                "/trigger/purge_leftovers",
                method="POST",
                body={"names": ["demo"], "dry_run": False},
                auth="user:secret",
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

    def test_trigger_returns_report(self):
        report = {"task": "scan_leftovers", "ok": True, "removed": 0}
        with mock.patch("package_purger.mtp.run_task", return_value=report):
            with self._request("/trigger/scan_leftovers", method="POST", body={}, auth="user:secret") as resp:
                payload = json.loads(resp.read())
        self.assertEqual(payload["task"], "scan_leftovers")
        self.assertTrue(payload["ok"])


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class GuiSettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pp-mtp-gui-")
        self._old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self._tmp.name) / "config.json")
        self.window = PackagePurgerWindow()
        self.window._open_preferences()  # MTP moved to Preferences ('About') window

    def tearDown(self):
        self.window.mtp.stop()
        if self._old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self._old
        self._tmp.cleanup()

    def test_settings_group_exists(self):
        self.assertTrue(hasattr(self.window, "mtp_enable"))
        self.assertTrue(hasattr(self.window, "mtp_port"))
        self.assertEqual(self.window.mtp_status.get_subtitle(), "Stopped")

    def test_enable_without_password_refuses(self):
        self.window.mtp_password.set_text("")
        self.window.mtp_enable.set_active(True)
        self.assertFalse(self.window.mtp_enable.get_active())
        self.assertIn("password", self.window.mtp_status.get_subtitle())

    def test_enable_with_password_starts_and_stops(self):
        self.window.mtp_password.set_text("secret")
        with (
            mock.patch("package_purger.gui.app_config.save_mtp_settings") as save,
            mock.patch.object(self.window.mtp, "start", return_value=8099) as start,
            mock.patch.object(self.window.mtp, "stop") as stop,
        ):
            self.window.mtp_enable.set_active(True)
            save.assert_called_once()
            start.assert_called_once()
            self.assertIn("8099", self.window.mtp_status.get_subtitle())
            self.window.mtp_enable.set_active(False)
            stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
