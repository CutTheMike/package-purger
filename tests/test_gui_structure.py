"""Structural checks for the split GTK GUI package (review item I1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from package_purger.runtime_guard import check_runtime

ROOT = Path(__file__).resolve().parents[1]
GUI_DIR = ROOT / "package_purger" / "gui"

_GUI_OK = check_runtime()[0]
pytestmark = pytest.mark.skipif(not _GUI_OK, reason="GTK/Adw runtime below floor")

if _GUI_OK:
    import package_purger.gui as gui
else:  # pragma: no cover - skipped below
    gui = None


def test_gui_is_package_with_required_modules():
    required = [
        "__init__.py",
        "__main__.py",
        "app.py",
        "constants.py",
        "gtk.py",
        "helpers.py",
        "icons.py",
        "themes.py",
        "window.py",
        "tabs/purge.py",
        "tabs/installed.py",
        "tabs/appimages.py",
        "tabs/leftovers.py",
        "tabs/recovery.py",
        "tabs/settings.py",
        "tabs/uninstall.py",
        "tabs/updates.py",
        "widgets/__init__.py",
        "widgets/buttons.py",
        "widgets/output.py",
        "widgets/menus.py",
    ]
    assert GUI_DIR.is_dir()
    assert not (ROOT / "package_purger" / "gui.py").exists()
    assert not (GUI_DIR / "_legacy.py").exists()
    assert not (GUI_DIR / "_compat.py").exists()
    for relative in required:
        assert (GUI_DIR / relative).is_file(), relative


def test_compatible_facade_reexports_public_app_and_widgets():
    for name in (
        "PackagePurgerApp",
        "PackagePurgerWindow",
        "PurgeRowItem",
        "PurgeGroup",
        "InstalledRowItem",
        "AppImageRowItem",
        "LeftoverRowItem",
        "RecoveryEntryItem",
        "RecoveryPathItem",
        "main",
    ):
        assert hasattr(gui, name), name
