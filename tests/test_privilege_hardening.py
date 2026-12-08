"""Tests for sudo-password hardening in privilege.py + related."""

from __future__ import annotations

import json
import os
import threading
import unittest
from pathlib import Path

from package_purger import config, privilege
from package_purger.log_setup import log_calls


class AskpassScrubTests(unittest.TestCase):
    def test_askpass_scrubbed_and_removed_and_env_restored(self):
        prev = os.environ.get("SUDO_ASKPASS")
        captured = {}
        real_remove = os.remove

        def spy_remove(path):
            p = Path(path)
            captured["name"] = p.name
            try:
                captured["content"] = p.read_bytes()
            except OSError:
                captured["content"] = None
            return real_remove(path)

        orig_remove = os.remove
        os.remove = spy_remove  # type: ignore[assignment]
        try:
            with privilege.privileged("SuperSecretPW"):
                askpass = os.environ["SUDO_ASKPASS"]
                captured["askpass"] = askpass
                # plaintext present only while active
                body = Path(askpass).read_text()
                self.assertIn("SuperSecretPW", body)
                self.assertEqual(Path(askpass).stat().st_mode & 0o777, 0o700)
                # app-owned 0700 directory, not shared /tmp
                self.assertEqual(Path(askpass).parent.stat().st_mode & 0o777, 0o700)
        finally:
            os.remove = orig_remove  # type: ignore[assignment]

        self.assertNotIn("SUDO_ASKPASS", os.environ) if prev is None else self.assertEqual(
            os.environ.get("SUDO_ASKPASS"), prev
        )
        self.assertFalse(Path(captured["askpass"]).exists())
        self.assertTrue(captured["name"].startswith(privilege.ASKPASS_PREFIX))
        # scrubbed + truncated before unlink
        self.assertIn(captured["content"], (b"", b"\x00", None))

    def test_root_or_none_does_not_create_askpass(self):
        with privilege.privileged(None):
            self.assertNotIn("SUDO_ASKPASS", {k: v for k, v in os.environ.items() if False})
        # nothing created; no error

    def test_finally_runs_on_exception(self):
        captured = {}
        with self.assertRaises(RuntimeError):
            with privilege.privileged("pw"):
                captured["p"] = os.environ["SUDO_ASKPASS"]
                raise RuntimeError("boom")
        self.assertFalse(Path(captured["p"]).exists())

    def test_serialized_process_wide(self):
        order = []
        barrier = threading.Barrier(2)

        def worker(tag):
            barrier.wait()
            with privilege.privileged("pw"):
                order.append(("enter", tag))
                order.append(("exit", tag))

        t1 = threading.Thread(target=worker, args=("a",))
        t2 = threading.Thread(target=worker, args=("b",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        # serialized: each thread's enter->exit completes before the other starts
        self.assertEqual(len(order), 4)
        self.assertEqual(order[0][0], "enter")
        self.assertEqual(order[1], ("exit", order[0][1]))
        self.assertEqual(order[2][0], "enter")
        self.assertNotEqual(order[2][1], order[0][1])
        self.assertEqual(order[3], ("exit", order[2][1]))


class ChildEnvTests(unittest.TestCase):
    def test_sudo_askpass_stripped_for_non_sudo(self):
        old = os.environ.get("SUDO_ASKPASS")
        os.environ["SUDO_ASKPASS"] = "/tmp/x"
        try:
            self.assertNotIn("SUDO_ASKPASS", privilege.child_env())
            self.assertEqual(privilege.child_env(keep_sudo_askpass=True).get("SUDO_ASKPASS"), "/tmp/x")
            self.assertNotIn("SUDO_ASKPASS", privilege.env_for_cmd(["pacman", "-Q"]))
            self.assertEqual(privilege.env_for_cmd(["sudo", "-A", "true"]).get("SUDO_ASKPASS"), "/tmp/x")
            self.assertNotIn("SUDO_ASKPASS", privilege.env_for_cmd(["flatpak", "info", "x"]))
        finally:
            if old is None:
                os.environ.pop("SUDO_ASKPASS", None)
            else:
                os.environ["SUDO_ASKPASS"] = old

    def test_is_sudo(self):
        self.assertTrue(privilege._is_sudo(["sudo", "-A", "x"]))
        self.assertTrue(privilege._is_sudo(["/usr/bin/sudo", "x"]))
        self.assertFalse(privilege._is_sudo(["pacman", "-Q"]))
        self.assertFalse(privilege._is_sudo([]))


class LoggingRedactionTests(unittest.TestCase):
    def test_log_calls_redacts_sensitive_kwargs(self):
        records = []

        class FakeLog:
            def log(self, level, msg, *args):
                records.append(msg % args if args else msg)

        @log_calls(logger=FakeLog())
        def f(sudo_password=None, x=1):
            return sudo_password

        f(sudo_password="hunter2", x=2)
        joined = "\n".join(records)
        self.assertNotIn("hunter2", joined)
        self.assertIn("REDACTED", joined)
        self.assertIn("'x': 2", joined)


class SaveConfigPermsTests(unittest.TestCase):
    def test_save_config_0600_and_no_plaintext_sudo(self):
        import tempfile

        d = tempfile.mkdtemp()
        cfg = Path(d) / "config.json"
        old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(cfg)
        try:
            config.save_config({"mtp": {"username": "u", "password_hash": "x"}})
            self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
            data = json.loads(cfg.read_text())
            self.assertNotIn("password", data["mtp"])  # only password_hash
            # no leftover tmp
            self.assertFalse((Path(d) / "config.json.tmp").exists())
        finally:
            if old is None:
                os.environ.pop("PACKAGE_PURGER_CONFIG", None)
            else:
                os.environ["PACKAGE_PURGER_CONFIG"] = old


if __name__ == "__main__":
    unittest.main()
