"""Tests for localization (i18n), Auto language detection, and text helpers."""

from __future__ import annotations

import json
import logging
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from package_purger import config, i18n, journal, text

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

ROOT = Path(__file__).resolve().parents[1]

_ENV_KEYS = (
    "LANGUAGE",
    "LC_ALL",
    "LC_MESSAGES",
    "LANG",
    "PACKAGE_PURGER_LOCALE_DIR",
    "PACKAGE_PURGER_LANG",
    "PACKAGE_PURGER_CONFIG",
    "XDG_DATA_HOME",
)


def _write_mo(path: Path, entries: dict[str, object], *, language: str, plural_forms: str | None = None) -> None:
    """Write a minimal GNU .mo file accepted by gettext."""
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = [
        "Project-Id-Version: Package Purger test",
        f"Language: {language}",
        "MIME-Version: 1.0",
        "Content-Type: text/plain; charset=UTF-8",
        "Content-Transfer-Encoding: 8bit",
    ]
    if plural_forms:
        metadata.append(f"Plural-Forms: {plural_forms}")
    pairs: list[tuple[bytes, bytes]] = [(b"", ("\n".join(metadata) + "\n").encode("utf-8"))]
    for key, value in entries.items():
        if isinstance(value, tuple):
            plural, forms = value
            pairs.append((key.encode("utf-8") + b"\x00" + plural.encode("utf-8"), "\x00".join(forms).encode("utf-8")))
        else:
            pairs.append((key.encode("utf-8"), str(value).encode("utf-8")))
    pairs.sort(key=lambda item: item[0])
    n = len(pairs)
    orig_offset = 28 + 16 * n
    data = bytearray()
    offsets = []
    for key, value in pairs:
        offsets.append((len(key), orig_offset + len(data)))
        data.extend(key + b"\x00")
    trans_offset = orig_offset + len(data)
    trans = bytearray()
    table = []
    for key, value in pairs:
        table.append((len(value), trans_offset + len(trans)))
        trans.extend(value + b"\x00")
    header = struct.pack("<7I", 0x950412DE, 0, n, 28, 28 + 8 * n, 0, 0)
    orig_table = b"".join(struct.pack("<2I", length, off) for length, off in offsets)
    trans_table = b"".join(struct.pack("<2I", length, off) for length, off in table)
    path.write_bytes(header + orig_table + trans_table + bytes(data) + bytes(trans))


_RU_PLURAL = "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"


class _FixtureMixin:
    """Temporary locale tree with fake de, fr, pt_BR, and ru catalogs."""

    def make_locale_tree(self) -> Path:
        base = Path(self.tmp.name) / "locale"
        _write_mo(
            base / "de" / "LC_MESSAGES" / "package-purger.mo",
            {
                "Open": "Öffnen",
                "Settings": "Einstellungen",
                "Package Purger": "Paket-Purger",
                "Auto (System)": "Automatisch (System)",
                "Delete %(packages)s and %(leftovers)s?": "%(leftovers)s und %(packages)s löschen?",
                "Scan cancelled: %(count)s found": "Scan abgebrochen: %(count)s gefunden",
                "found": "gefunden",
            },
            language="de",
        )
        for lang in ("fr", "pt_BR"):
            _write_mo(
                base / lang / "LC_MESSAGES" / "package-purger.mo",
                {"Open": f"Open-{lang}"},
                language=lang,
            )
        _write_mo(
            base / "ru" / "LC_MESSAGES" / "package-purger.mo",
            {
                "%(n)s package": ("%(n)s packages", ["%(n)s пакет", "%(n)s пакета", "%(n)s пакетов"]),
                "one file": ("many files", ["один файл", "%(n)s файла", "%(n)s файлов"]),
                "found": "найдено",
            },
            language="ru",
            plural_forms=_RU_PLURAL,
        )
        return base


class AutoDetectionTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-")
        for key in _ENV_KEYS:
            os.environ.pop(key, None)

    def tearDown(self):
        self.tmp.cleanup()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def test_detection_matrix_with_catalogs(self):
        base = _FixtureLocalTree.create(self.tmp)
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(base)
        cases = [
            ({"LANG": "de_DE.UTF-8"}, "de"),
            ({"LANG": "pt_BR.UTF-8"}, "pt_BR"),
            ({"LANGUAGE": "fr:de"}, "fr"),
            ({"LANGUAGE": "xx:de"}, "de"),
            ({"LC_ALL": "C"}, "en"),
            ({"LANG": "POSIX"}, "en"),
            ({}, "en"),
            ({"LANG": "unknown_XX.UTF-8"}, "en"),
            ({"LANG": "de_AT.UTF-8"}, "de"),
            ({"LANG": "de_DE@euro"}, "de"),
            ({"LANG": "ru_RU.UTF-8"}, "ru"),
        ]
        for env, expected in cases:
            with self.subTest(env=env):
                self.assertEqual(i18n.detect_system_language(env), expected)

    def test_language_list_priority(self):
        base = _FixtureLocalTree.create(self.tmp)
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(base)
        self.assertEqual(i18n.detect_system_language({"LANGUAGE": "fr:de", "LANG": "de_DE.UTF-8"}), "fr")
        self.assertEqual(i18n.detect_system_language({"LC_ALL": "de_DE.UTF-8", "LANG": "fr_FR.UTF-8"}), "de")

    def test_no_catalogs_falls_back_to_english(self):
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(Path(self.tmp.name) / "missing")
        self.assertEqual(i18n.detect_system_language({"LANG": "de_DE.UTF-8"}), "en")
        self.assertEqual(i18n.available_languages()[0].code, "en")
        self.assertEqual([lang.code for lang in i18n.available_languages()], ["en"])

    def test_available_languages_scan_and_endonyms(self):
        base = _FixtureLocalTree.create(self.tmp)
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(base)
        langs = i18n.available_languages()
        codes = [lang.code for lang in langs]
        self.assertEqual(codes[0], "en")
        self.assertIn("de", codes)
        self.assertIn("pt_BR", codes)
        by_code = {lang.code: lang.name for lang in langs}
        self.assertEqual(by_code["en"], "English")
        self.assertEqual(by_code["de"], "Deutsch")
        self.assertEqual(by_code["fr"], "Français")
        self.assertEqual(by_code["pt_BR"], "Português (Brasil)")


class _FixtureLocalTree:
    @staticmethod
    def create(tmp) -> Path:
        mixin = _FixtureMixin()
        mixin.tmp = tmp
        return mixin.make_locale_tree()


class InitTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-")
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        self.base = _FixtureLocalTree.create(self.tmp)
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(self.base)

    def tearDown(self):
        self.tmp.cleanup()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def test_explicit_language_overrides_env(self):
        os.environ["LANG"] = "fr_FR.UTF-8"
        self.assertEqual(i18n.init("de"), "de")
        self.assertEqual(i18n._("Open"), "Öffnen")
        self.assertEqual(i18n.current_language(), "de")

    def test_auto_ignores_stale_explicit_language(self):
        os.environ["LANG"] = "de_DE.UTF-8"
        self.assertEqual(i18n.init("fr"), "fr")
        self.assertEqual(i18n.init("auto"), "de")
        self.assertEqual(i18n.current_language(), "de")

    def test_package_lang_env_override(self):
        os.environ["PACKAGE_PURGER_LANG"] = "de"
        os.environ["LANG"] = "fr_FR.UTF-8"
        self.assertEqual(i18n.init("auto"), "de")
        self.assertEqual(i18n.init("fr"), "de")

    def test_missing_catalog_falls_back_without_error(self):
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(Path(self.tmp.name) / "absent")
        self.assertEqual(i18n.init("de"), "en")
        self.assertEqual(i18n._("Settings"), "Settings")
        self.assertEqual(i18n.ngettext("%(n)s package", "%(n)s packages", 2), "%(n)s packages")

    def test_broken_catalog_falls_back_without_error(self):
        broken = self.base / "de" / "LC_MESSAGES" / "package-purger.mo"
        broken.write_bytes(b"not a real mo file")
        self.assertEqual(i18n.init("de"), "en")
        self.assertEqual(i18n._("Settings"), "Settings")

    def test_untranslated_string_falls_back_to_english(self):
        i18n.init("de")
        self.assertEqual(i18n._("Open"), "Öffnen")
        self.assertEqual(i18n._("Unrelated string"), "Unrelated string")

    def test_ngettext_plural_forms(self):
        i18n.init("ru")
        self.assertEqual(i18n.ngettext("one file", "many files", 1), "один файл")
        self.assertEqual(i18n.ngettext("one file", "many files", 2), "%(n)s файла")
        self.assertEqual(i18n.ngettext("one file", "many files", 5), "%(n)s файлов")

    def test_text_count_uses_ngettext(self):
        i18n.init("ru")
        self.assertEqual(text.count(1, "package"), "1 пакет")
        self.assertEqual(text.count(2, "package"), "2 пакета")
        self.assertEqual(text.count(5, "package"), "5 пакетов")
        self.assertEqual(text.count(21, "package"), "21 пакет")
        self.assertEqual(text.count_english(2, "package"), "2 packages")

    def test_named_placeholder_word_order(self):
        i18n.init("de")
        self.assertEqual(text.purge_summary(2, 3), "3 leftover paths und 2 packages löschen?")
        self.assertEqual(text.scan_cancelled(2, "package"), "Scan abgebrochen: 2 packages gefunden.")
        self.assertEqual(i18n._("Settings"), "Einstellungen")

    def test_n_marker_is_not_translated(self):
        i18n.init("de")
        self.assertEqual(i18n.N_("Open"), "Open")


class TextHelperTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        i18n.init("en")

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def test_count_english(self):
        self.assertEqual(text.count(1, "package"), "1 package")
        self.assertEqual(text.count(2, "package"), "2 packages")
        self.assertEqual(text.count(0, "package"), "0 packages")
        self.assertEqual(text.count(1, "entry"), "1 entry")
        self.assertEqual(text.count(3, "entry"), "3 entries")
        self.assertEqual(text.count(2, "file", "files"), "2 files")

    def test_purge_summary(self):
        self.assertEqual(text.purge_summary(1, 2), "Delete 1 package and 2 leftover paths?")
        self.assertEqual(text.purge_summary(0, 0), "Delete 0 packages and 0 leftover paths?")

    def test_scan_cancelled(self):
        self.assertEqual(text.scan_cancelled(1), "Scan cancelled: 1 package found.")
        self.assertEqual(text.scan_cancelled(3, "item"), "Scan cancelled: 3 items found.")

    def test_found_line(self):
        self.assertEqual(text.found_line(1, "package"), "1 package found.")
        self.assertEqual(text.found_line(3, "orphan"), "3 orphans found.")
        self.assertEqual(text.found_line(2, "package", extra=3), "2 packages found. | 3 orphans.")
        self.assertEqual(
            text.found_line(3, "package", shown_of_total=(10, 20), verb="shown"),
            "10 of 20 packages shown.",
        )

    def test_dead_helpers_removed(self):
        self.assertFalse(hasattr(text, "count_parenthesized"))
        self.assertNotIn("entr(y/ies)", text._IRREGULARS)


class LanguageSettingTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-setting-")
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")

    def tearDown(self):
        self.tmp.cleanup()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def test_default_is_auto(self):
        self.assertEqual(config.DEFAULT_GUI_SETTINGS["language"], "auto")
        self.assertEqual(config.gui_settings()["language"], "auto")

    def test_save_and_load_language(self):
        saved = config.save_gui_settings({"language": "de"})
        self.assertEqual(saved["language"], "de")
        self.assertEqual(config.gui_settings()["language"], "de")
        data = json.loads(config.config_path().read_text())
        self.assertEqual(data["gui"]["appearance"]["language"], "de")

    def test_invalid_language_falls_back_to_auto(self):
        for bad in ("", "bogus", 123, None, "system"):
            with self.subTest(bad=bad):
                saved = config.save_gui_settings({"language": bad})
                self.assertEqual(saved["language"], "auto")

    def test_locale_packaging_metadata(self):
        pyproject = (ROOT / "pyproject.toml").read_text()
        self.assertIn("locale/*/LC_MESSAGES/*.mo", pyproject)
        manifest = (ROOT / "MANIFEST.in").read_text()
        self.assertIn("po/*.pot", manifest)
        self.assertIn("package_purger/locale", manifest)


class StabilityTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-stability-")
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        self.base = _FixtureLocalTree.create(self.tmp)
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(self.base)

    def tearDown(self):
        self.tmp.cleanup()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def test_log_lines_do_not_change_with_language(self):
        from package_purger.log_setup import get_logger

        logger = get_logger("actions")
        records: list[str] = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(self.format(record))

        handler = Capture()
        handler.setFormatter(logging.Formatter("%(message)s"))
        old_level = logger.level
        old_propagate = logger.propagate
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        try:
            i18n.init("en")
            logger.info("removed %s", "demo-pkg")
            i18n.init("de")
            logger.info("removed %s", "demo-pkg")
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
            logger.propagate = old_propagate
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0], "removed demo-pkg")
        self.assertEqual(records[0], records[1])

    def test_journal_entries_do_not_change_with_language(self):
        os.environ["XDG_DATA_HOME"] = str(Path(self.tmp.name) / "xdg")
        entry = {
            "action": "delete",
            "mode": "permanent",
            "packages": ["demo"],
            "snapshot": None,
            "dry_run": False,
            "paths": [{"path": "/tmp/demo", "kind": "leftover", "size": 1}],
            "timestamp": "2026-12-21T00:00:00+00:00",
        }
        i18n.init("en")
        journal.append_entry(dict(entry))
        path = journal.journal_path()
        first = path.read_bytes()
        path.unlink()
        i18n.init("de")
        journal.append_entry(dict(entry))
        second = path.read_bytes()
        self.assertEqual(first, second)


class ScriptGateTests(unittest.TestCase):
    def test_string_lint_passes(self):
        script = ROOT / "scripts" / "check_i18n_lint.py"
        result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_compile_locales_script_passes(self):
        if not any((Path(p) / "msgfmt").exists() for p in os.environ.get("PATH", "").split(":") if p):
            self.skipTest("msgfmt not installed")
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "compile-locales.sh")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pot_freshness_when_xgettext_available(self):
        if not any((Path(p) / "xgettext").exists() for p in os.environ.get("PATH", "").split(":") if p):
            self.skipTest("xgettext not installed")
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "update-pot.sh"), "--check"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_compile_locales_builds_fixture_po(self):
        # Compile a temporary .po by pointing the script at a copy of the repo layout?
        # Keep it simple: run msgfmt logic through a temp tree with our own .po file.
        if not any((Path(p) / "msgfmt").exists() for p in os.environ.get("PATH", "").split(":") if p):
            self.skipTest("msgfmt not installed")
        tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-po-")
        try:
            root = Path(tmp.name)
            (root / "scripts").mkdir(parents=True)
            (root / "po").mkdir()
            script = (ROOT / "scripts" / "compile-locales.sh").read_text()
            (root / "scripts" / "compile-locales.sh").write_text(script)
            po = root / "po" / "de.po"
            po.write_text(
                'msgid ""\nmsgstr ""\n'
                '"Language: de\\n"\n'
                '"Content-Type: text/plain; charset=UTF-8\\n"\n'
                '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
                'msgid "Open"\nmsgstr "Öffnen"\n'
            )
            result = subprocess.run(
                ["bash", str(root / "scripts" / "compile-locales.sh")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            mo = root / "package_purger" / "locale" / "de" / "LC_MESSAGES" / "package-purger.mo"
            self.assertTrue(mo.is_file())
        finally:
            tmp.cleanup()


@unittest.skipUnless(GUI_AVAILABLE, "GTK/Adw not available")
class LanguageRowTests(_FixtureMixin, unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-i18n-gui-")
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")
        os.environ["LANG"] = "C"
        os.environ["PACKAGE_PURGER_LOCALE_DIR"] = str(self.make_locale_tree())
        self.window = PackagePurgerWindow()

    def tearDown(self):
        self.window.mtp.stop()
        self.tmp.cleanup()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        i18n.init("en")

    def _strings(self, row):
        model = row.get_model()
        return [model.get_string(i) for i in range(model.get_n_items())]

    def test_language_row_first_option_matches_system_rows(self):
        row = self.window.settings_language_row
        strings = self._strings(row)
        self.assertEqual(strings[0], "Auto (System)")
        self.assertEqual(strings[0], self._strings(self.window.settings_mode_row)[0])
        self.assertEqual(strings[0], self._strings(self.window.settings_theme_row)[0])
        self.assertEqual(strings[0], self._strings(self.window.settings_motion_row)[0])
        self.assertEqual(strings[0], self._strings(self.window.settings_text_scale_row)[0])

    def test_language_row_lists_english_and_catalog_endonyms(self):
        strings = self._strings(self.window.settings_language_row)
        self.assertIn("English", strings)
        self.assertIn("Deutsch", strings)
        self.assertIn("Français", strings)
        self.assertIn("Português (Brasil)", strings)

    def test_selecting_language_saves_and_shows_restart_notice(self):
        row = self.window.settings_language_row
        strings = self._strings(row)
        index = strings.index("Deutsch")
        notices = []
        original = self.window._show_restart_notice
        self.window._show_restart_notice = lambda: notices.append(True)
        try:
            row.set_selected(index)
        finally:
            self.window._show_restart_notice = original
        self.assertEqual(config.gui_settings()["language"], "de")
        self.assertTrue(notices)

    def test_language_row_restores_saved_value(self):
        config.save_gui_settings({"language": "fr"})
        self.window._rebuild_settings_subtabs()
        row = self.window.settings_language_row
        strings = self._strings(row)
        self.assertEqual(strings[row.get_selected()], "Français")


if __name__ == "__main__":
    unittest.main()
