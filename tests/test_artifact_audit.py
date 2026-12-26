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

    def test_repo_ships_compiled_english_catalog(self):
        po = ROOT / "po" / "en.po"
        mo = ROOT / "package_purger" / "locale" / "en" / "LC_MESSAGES" / "package-purger.mo"
        self.assertTrue(po.is_file())
        self.assertTrue(mo.is_file())
        with mo.open("rb") as handle:
            translation = gettext.GNUTranslations(handle)
        self.assertEqual(translation.gettext("Settings"), "Settings")

    def test_zip_audit_requires_compiled_locale_catalog(self):
        with tempfile.TemporaryDirectory(prefix="pp-artifact-audit-") as tmp:
            base = Path(tmp)
            good = base / "good.zip"
            with zipfile.ZipFile(good, "w") as archive:
                archive.writestr("package_purger/locale/en/LC_MESSAGES/package-purger.mo", b"mo")
                archive.writestr("package_purger/mcp.py", b"")
            bad = base / "bad.zip"
            with zipfile.ZipFile(bad, "w") as archive:
                archive.writestr("package_purger/__init__.py", b"")
            ok, detail = audit.audit_artifact(good)
            self.assertTrue(ok, detail)
            ok, detail = audit.audit_artifact(bad)
            self.assertFalse(ok)
            self.assertIn("package-purger.mo", detail)
            missing_mcp = base / "missing-mcp.zip"
            with zipfile.ZipFile(missing_mcp, "w") as archive:
                archive.writestr("package_purger/locale/en/LC_MESSAGES/package-purger.mo", b"mo")
            ok, detail = audit.audit_artifact(missing_mcp)
            self.assertFalse(ok)
            self.assertIn("package_purger/mcp.py", detail)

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
