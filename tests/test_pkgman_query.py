"""Tests for the cancellable read-only package query."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import pkgman

QI_OUTPUT = """Name            : firefox
Version         : 130.0-1
Install Date    : Mon 01 Jan 2026
Install Reason  : Explicitly installed
Groups          : None
Required By     : None

Name            : base
Version         : 3-1
Install Date    : Mon 01 Jan 2026
Install Reason  : Explicitly installed
Groups          : base
Required By     : None
"""


class FakeProc:
    def __init__(self, output="", pending=1):
        self.output = output
        self.pending = pending
        self.terminated = False
        self.killed = False

    def communicate(self, timeout=None):
        if self.terminated or self.killed:
            return (self.output, "")
        if timeout is not None and self.pending > 0:
            self.pending -= 1
            raise subprocess.TimeoutExpired("pacman", timeout)
        return (self.output, "")

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True


class QueryOutputTests(unittest.TestCase):
    def test_returns_output(self):
        proc = FakeProc(QI_OUTPUT)
        with mock.patch("package_purger.pkgman.subprocess.Popen", return_value=proc):
            self.assertEqual(pkgman._query_output(["pacman", "-Qi"]), QI_OUTPUT)

    def test_stop_terminates_query(self):
        proc = FakeProc(QI_OUTPUT)
        with mock.patch("package_purger.pkgman.subprocess.Popen", return_value=proc):
            self.assertIsNone(pkgman._query_output(["pacman", "-Qi"], should_stop=lambda: True))
        self.assertTrue(proc.terminated)

    def test_missing_binary_returns_none(self):
        with mock.patch("package_purger.pkgman.subprocess.Popen", side_effect=FileNotFoundError):
            self.assertIsNone(pkgman._query_output(["pacman", "-Qi"]))


class InstalledDetailsTests(unittest.TestCase):
    def test_parses_blocks(self):
        proc = FakeProc(QI_OUTPUT)
        with (
            mock.patch("package_purger.pkgman._pm", return_value="pacman"),
            mock.patch("package_purger.pkgman.subprocess.Popen", return_value=proc),
        ):
            details = pkgman.installed_details()
        self.assertEqual([d["name"] for d in details], ["firefox", "base"])
        self.assertTrue(details[1]["system_crucial"])
        self.assertFalse(details[0]["system_crucial"])

    def test_stopped_returns_empty(self):
        proc = FakeProc(QI_OUTPUT)
        with (
            mock.patch("package_purger.pkgman._pm", return_value="pacman"),
            mock.patch("package_purger.pkgman.subprocess.Popen", return_value=proc),
        ):
            self.assertEqual(pkgman.installed_details(should_stop=lambda: True), [])
        self.assertTrue(proc.terminated)


if __name__ == "__main__":
    unittest.main()
