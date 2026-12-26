"""Phase 5 artifact audit: locale catalogs and update-flow asset names."""

from __future__ import annotations

import gettext
import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_audit_module():
    path = ROOT / "scripts" / "audit_artifacts.py"
    spec = importlib.util.spec_from_file_location("audit_artifacts", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = _load_audit_module()


class ArtifactAuditTests(unittest.TestCase):
    def test_expected_asset_names_match_update_check_selection(self):
        failures = audit.verify_asset_mapping("1.0.3")
        self.assertEqual(failures, [])

    def test_repo_ships_all_seven_compiled_catalogs(self):
        for lang in ("en", "de", "fr", "pt", "pt_BR", "ru", "zh_CN"):
            po = ROOT / "po" / f"{lang}.po"
            mo = ROOT / "package_purger" / "locale" / lang / "LC_MESSAGES" / "package-purger.mo"
            self.assertTrue(po.is_file(), lang)
            self.assertTrue(mo.is_file(), lang)
        en_mo = ROOT / "package_purger" / "locale" / "en" / "LC_MESSAGES" / "package-purger.mo"
        with en_mo.open("rb") as handle:
            translation = gettext.GNUTranslations(handle)
        self.assertEqual(translation.gettext("Settings"), "Settings")

    def _good_zip(self, path: Path, *, locales=audit.EXPECTED_LOCALES, mcp=True, script=True, extra=()):
        with zipfile.ZipFile(path, "w") as archive:
            for lang in locales:
                archive.writestr(f"package_purger/locale/{lang}/LC_MESSAGES/package-purger.mo", b"mo")
            if mcp:
                archive.writestr("package_purger/mcp.py", b"")
            if script:
                archive.writestr(
                    "pyproject.toml",
                    '[project.scripts]\npackage-purger-mcp = "package_purger.mcp:main"\n',
                )
            for name, data in extra:
                archive.writestr(name, data)

    def test_zip_audit_requires_all_seven_compiled_locale_catalogs(self):
        with tempfile.TemporaryDirectory(prefix="pp-artifact-audit-") as tmp:
            base = Path(tmp)
            good = base / "good.zip"
            self._good_zip(good)
            ok, detail = audit.audit_artifact(good)
            self.assertTrue(ok, detail)
            self.assertIn("all 7 compiled locale catalogs", detail)

            for lang in ("de", "fr", "pt", "pt_BR", "ru", "zh_CN"):
                missing_lang = base / f"missing-{lang}.zip"
                self._good_zip(missing_lang, locales=tuple(x for x in audit.EXPECTED_LOCALES if x != lang))
                ok, detail = audit.audit_artifact(missing_lang)
                self.assertFalse(ok, lang)
                self.assertIn(f"package_purger/locale/{lang}/LC_MESSAGES/package-purger.mo", detail)

            bad = base / "bad.zip"
            with zipfile.ZipFile(bad, "w") as archive:
                archive.writestr("package_purger/__init__.py", b"")
            ok, detail = audit.audit_artifact(bad)
            self.assertFalse(ok)
            self.assertIn("missing compiled locale catalogs", detail)

            missing_mcp = base / "missing-mcp.zip"
            self._good_zip(missing_mcp, mcp=False)
            ok, detail = audit.audit_artifact(missing_mcp)
            self.assertFalse(ok)
            self.assertIn("package_purger/mcp.py", detail)

            missing_script = base / "missing-script.zip"
            self._good_zip(missing_script, script=False)
            ok, detail = audit.audit_artifact(missing_script)
            self.assertFalse(ok)
            self.assertIn("package-purger-mcp", detail)

    def test_artifact_audit_rejects_mtp_junk_and_binary_tests(self):
        with tempfile.TemporaryDirectory(prefix="pp-artifact-audit-") as tmp:
            base = Path(tmp)
            retired_name = "mt" + "p.py"
            with_legacy = base / "with-legacy.zip"
            self._good_zip(with_legacy, extra=[(f"package_purger/{retired_name}", b"")])
            ok, detail = audit.audit_artifact(with_legacy)
            self.assertFalse(ok)
            self.assertIn("removed legacy-protocol file", detail)

            with_junk = base / "with-junk.zip"
            self._good_zip(with_junk, extra=[("package_purger/__pycache__/x.pyc", b"")])
            ok, detail = audit.audit_artifact(with_junk)
            self.assertFalse(ok)
            self.assertIn("build junk", detail)

            entries = [
                f"usr/lib/python3.14/site-packages/package_purger/locale/{lang}/LC_MESSAGES/package-purger.mo"
                for lang in audit.EXPECTED_LOCALES
            ] + [
                "usr/lib/python3.14/site-packages/package_purger/mcp.py",
                "usr/bin/package-purger-mcp",
                "usr/lib/python3.14/site-packages/tests/test_smoke.py",
            ]
            ok, detail = audit.audit_entries(entries, "package-purger-gui_1.0.3-1_all.deb")
            self.assertFalse(ok)
            self.assertIn("tests/ inside binary payload", detail)

            binary_mcp = [e for e in entries if "tests/" not in e]
            ok, detail = audit.audit_entries(binary_mcp, "package-purger-gui_1.0.3-1_all.deb")
            self.assertTrue(ok, detail)

            missing_entry = [e for e in binary_mcp if not e.endswith("package-purger-mcp")]
            ok, detail = audit.audit_entries(missing_entry, "package-purger-gui_1.0.3-1_all.deb")
            self.assertFalse(ok)
            self.assertIn("package-purger-mcp", detail)

            appimage_entries = binary_mcp + ["AppRun"]
            ok, detail = audit.audit_entries(
                appimage_entries,
                "package-purger-gui-1.0.3-x86_64.AppImage",
                apprun_text='if [ "$1" = "--mcp" ]; then exec python -m package_purger.mcp "$@"; fi\n',
            )
            self.assertTrue(ok, detail)
            ok, detail = audit.audit_entries(
                appimage_entries,
                "package-purger-gui-1.0.3-x86_64.AppImage",
                apprun_text="exec python -m package_purger.gui\n",
            )
            self.assertFalse(ok)
            self.assertIn("AppRun --mcp", detail)

    def test_directory_audit_reports_missing_release_artifacts(self):
        with tempfile.TemporaryDirectory(prefix="pp-artifact-dir-") as tmp:
            results = audit.audit_directory(Path(tmp), "1.0.3")
        states = {name: ok for name, ok, _ in results}
        self.assertTrue(states["update-asset-mapping"])
        expected = audit.expected_update_assets("1.0.3")
        for name in list(expected.values()) + [audit.expected_source_asset("1.0.3")]:
            self.assertFalse(states[name], name)
        self.assertFalse(states["SHA256SUMS"])


if __name__ == "__main__":
    unittest.main()
