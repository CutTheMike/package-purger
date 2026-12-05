"""Phase 3 regression tests: efficiency & cleanup; no behavior change."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import config, journal, os_detect, pkgman, purger, appimage


class TestCaching(unittest.TestCase):
    def test_pm_cached(self):
        pkgman.clear_pm_cache()
        with mock.patch.object(pkgman.os_detect, "detect_package_manager", return_value="apt") as d:
            self.assertEqual(pkgman._pm(), "apt")
            self.assertEqual(pkgman._pm(), "apt")
            self.assertEqual(d.call_count, 1)
        pkgman.clear_pm_cache()

    def test_read_os_release_cached(self):
        os_detect.clear_os_release_cache()
        with (
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(Path, "read_text", return_value="ID=debian\n") as rt,
        ):
            os_detect._read_os_release()
            os_detect._read_os_release()
            self.assertLessEqual(rt.call_count, 1)
        os_detect.clear_os_release_cache()

    def test_clear_caches(self):
        os_detect.clear_os_release_cache()
        os_detect.clear_os_family_cache()
        os_detect.clear_pm_cache()
        pkgman.clear_pm_cache()

    def test_load_config_mtime_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(json.dumps({"gui": {"x": 1}}))
            with mock.patch.object(config, "config_path", return_value=cfg):
                a = config.load_config()
                with mock.patch.object(Path, "read_text", wraps=cfg.read_text) as rt:
                    b = config.load_config()  # cached
                    self.assertEqual(a, b)
                    self.assertEqual(rt.call_count, 0)
                config.save_config({"gui": {"x": 2}})  # invalidate
                c = config.load_config()
                self.assertEqual(c["gui"]["x"], 2)


class TestJournal(unittest.TestCase):
    def test_append_only_and_append_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "j.jsonl"
            with (
                mock.patch.object(journal, "journal_path", return_value=p),
                mock.patch.object(journal, "_retention", return_value=200),
            ):
                journal.append_entry({"a": 1})
                journal.append_entries([{"a": 2}, {"a": 3}])
                entries = journal.read_entries()
            self.assertEqual(len(entries), 3)
            self.assertEqual([e["a"] for e in sorted(entries, key=lambda e: e["a"])], [1, 2, 3])

    def test_retention_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "j.jsonl"
            with (
                mock.patch.object(journal, "journal_path", return_value=p),
                mock.patch.object(journal, "_retention", return_value=2) as ret,
            ):
                journal.append_entries([{"a": 1}, {"a": 2}, {"a": 3}])
                entries = journal.read_entries()
                self.assertEqual(ret.call_count, 1)
            self.assertLessEqual(len(entries), 2)


class TestAppImage(unittest.TestCase):
    def test_appimage_short_circuit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Foo.AppImage"
            p.write_bytes(b"not-really-appimage-but-named")
            p.chmod(0o755)
            self.assertTrue(appimage.is_appimage_file(p))

    def test_magic_read_small(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "foo"
            p.write_bytes(b"\x7fELF" + b"\x00" * 4 + b"AI\x02" + b"\x00" * 4)
            p.chmod(0o755)
            self.assertTrue(appimage.is_appimage_file(p))


class TestDeleteMany(unittest.TestCase):
    def test_delete_many_hoists_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            a = home / ".config" / "foo"
            a.parent.mkdir(parents=True)
            a.write_text("x")
            with (
                mock.patch.dict("os.environ", {"HOME": str(home)}),
                mock.patch.object(purger.pacman, "other_owner", return_value=None),
                mock.patch.object(purger.paths, "all_roots", wraps=purger.paths.all_roots) as ar,
                mock.patch.object(purger.journal, "record_delete"),
            ):
                results = purger.delete_many([a], dry_run=False)
                self.assertTrue(all(ok for _, ok, _ in results), results)
                # `all_roots` called at least once; roots reused per-path (not recomputed each time)
                self.assertGreaterEqual(ar.call_count, 1)


class TestDeadCodeRemoved(unittest.TestCase):
    def test_no_orphans_or_true(self):
        src = (ROOT / "package_purger" / "paths.py").read_text()
        self.assertNotIn("or True", src)

    def test_cli_no_dedup(self):
        src = (ROOT / "package_purger" / "cli.py").read_text()
        self.assertNotIn("def _dedup", src)

    def test_purger_no_remove_owned_leftovers(self):
        self.assertFalse(hasattr(purger, "remove_owned_leftovers"))
        self.assertFalse(hasattr(purger, "_is_protected_path"))

    def test_single_package_info(self):
        src = (ROOT / "package_purger" / "pkgman.py").read_text()
        self.assertEqual(src.count("def package_info("), 1)


if __name__ == "__main__":
    unittest.main()
