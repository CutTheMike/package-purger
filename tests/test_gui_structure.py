"""Structural checks for the split GTK GUI package (review item I1)."""

from __future__ import annotations

from pathlib import Path

import package_purger.gui as gui

ROOT = Path(__file__).resolve().parents[1]
GUI_DIR = ROOT / "package_purger" / "gui"


def test_gui_is_package_with_required_modules():
    required = [
        "__init__.py",
        "__main__.py",
        "app.py",
        "helpers.py",
        "icons.py",
        "themes.py",
        "tabs/purge.py",
        "tabs/installed.py",
        "tabs/appimages.py",
        "tabs/leftovers.py",
        "tabs/recovery.py",
        "tabs/settings.py",
        "widgets/__init__.py",
        "widgets/output.py",
        "widgets/menus.py",
    ]
    assert GUI_DIR.is_dir()
    assert not (ROOT / "package_purger" / "gui.py").exists()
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
