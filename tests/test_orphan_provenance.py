"""Tests for orphan provenance: pacman package_info / deps / orphaned_by_removing."""

from __future__ import annotations

import unittest
from unittest import mock

from package_purger import pacman


def _pm_pacman(*a, **k):
    return "pacman"


class PackageInfoTests(unittest.TestCase):
    def test_parses_pacman_qi(self):
        sample = (
            "Name            : foo\n"
            "Version         : 1.0-1\n"
            "Install Reason  : Installed as a dependency for another package\n"
            "Depends On      : bar>=1.0  baz\n"
            "Required By     : qux\n"
        )
        with mock.patch("package_purger.pkgman._pm", _pm_pacman), mock.patch("package_purger.pkgman.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=sample)
            info = pacman.package_info("foo")
        self.assertEqual(info["Name"], "foo")
        self.assertEqual(info["Depends On"], "bar>=1.0  baz")
        self.assertEqual(info["Required By"], "qux")
        self.assertIn("dependency", info["Install Reason"].lower())

    def test_dep_names_strips_version_constraints(self):
        with (
            mock.patch("package_purger.pkgman._pm", _pm_pacman),
            mock.patch("package_purger.pkgman.package_info", return_value={"Depends On": "bar>=1.0 baz=2.0 qux None"}),
        ):
            self.assertEqual(pacman.package_deps("foo"), ["bar", "baz", "qux"])

    def test_reverse_deps_none(self):
        with (
            mock.patch("package_purger.pkgman._pm", _pm_pacman),
            mock.patch("package_purger.pkgman.package_info", return_value={"Required By": "None"}),
        ):
            self.assertEqual(pacman.reverse_deps("foo"), [])

    def test_non_pacman_returns_empty(self):
        with mock.patch("package_purger.pkgman._pm", return_value="apt"):
            self.assertEqual(pacman.package_info("foo"), {})
            self.assertEqual(pacman.orphaned_by_removing("foo"), [])


class OrphanedByRemovingTests(unittest.TestCase):
    def _patch(self, deps, reverse_map, reasons, installed):
        """deps: pkg->list; reverse_map: pkg->list; reasons: pkg->str; installed: set."""

        def fake_package_info(name):
            return {
                "Install Reason": reasons.get(name, ""),
                "Required By": " ".join(reverse_map.get(name, [])) or "None",
                "Depends On": " ".join(deps.get(name, [])) or "None",
            }

        return [
            mock.patch("package_purger.pkgman._pm", _pm_pacman),
            mock.patch("package_purger.pkgman.installed_packages", return_value=set(installed)),
            mock.patch("package_purger.pkgman.package_deps", lambda n: list(deps.get(n, []))),
            mock.patch("package_purger.pkgman.reverse_deps", lambda n: list(reverse_map.get(n, []))),
            mock.patch("package_purger.pkgman.package_info", side_effect=fake_package_info),
        ]

    def test_orphaned_when_only_required_by_removed_pkg(self):
        # foo depends on bar; only foo requires bar; bar installed-as-dependency
        patches = self._patch(
            deps={"foo": ["bar"]},
            reverse_map={"bar": ["foo"]},
            reasons={"bar": "Installed as a dependency for another package"},
            installed={"foo", "bar"},
        )
        for p in patches:
            p.start()
        try:
            self.assertEqual(pacman.orphaned_by_removing("foo"), ["bar"])
        finally:
            for p in patches:
                p.stop()

    def test_not_orphaned_when_other_package_requires_it(self):
        patches = self._patch(
            deps={"foo": ["bar"]},
            reverse_map={"bar": ["foo", "other"]},
            reasons={"bar": "Installed as a dependency for another package"},
            installed={"foo", "bar", "other"},
        )
        for p in patches:
            p.start()
        try:
            self.assertEqual(pacman.orphaned_by_removing("foo"), [])
        finally:
            for p in patches:
                p.stop()

    def test_not_orphaned_when_explicitly_installed(self):
        patches = self._patch(
            deps={"foo": ["bar"]},
            reverse_map={"bar": ["foo"]},
            reasons={"bar": "Explicitly installed"},
            installed={"foo", "bar"},
        )
        for p in patches:
            p.start()
        try:
            self.assertEqual(pacman.orphaned_by_removing("foo"), [])
        finally:
            for p in patches:
                p.stop()

    def test_dep_not_installed_skipped(self):
        patches = self._patch(
            deps={"foo": ["bar"]},
            reverse_map={"bar": ["foo"]},
            reasons={"bar": "Installed as a dependency for another package"},
            installed={"foo"},  # bar not installed
        )
        for p in patches:
            p.start()
        try:
            self.assertEqual(pacman.orphaned_by_removing("foo"), [])
        finally:
            for p in patches:
                p.stop()

    def test_self_dep_and_empty(self):
        patches = self._patch(deps={"foo": ["foo"]}, reverse_map={"foo": ["foo"]}, reasons={}, installed={"foo"})
        for p in patches:
            p.start()
        try:
            self.assertEqual(pacman.orphaned_by_removing("foo"), [])
            self.assertEqual(pacman.orphaned_by_removing(""), [])
        finally:
            for p in patches:
                p.stop()


if __name__ == "__main__":
    unittest.main()
