"""Release-packaging metadata checks (review item B12)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"


def _section(name: str) -> str:
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(rf"(?m)^\[{re.escape(name)}\]\s*$", text)
    if match is None:
        return ""
    remainder = text[match.end() :]
    next_section = re.search(r"(?m)^\[", remainder)
    return remainder[: next_section.start()] if next_section else remainder


def _assignment(section: str, key: str) -> str | None:
    match = re.search(rf'(?m)^{re.escape(key)}\s*=\s*"([^"]*)"', section)
    return match.group(1) if match else None


def test_gui_script_and_desktop_cache_hook_are_registered():
    console_scripts = _section("project.scripts")
    gui_scripts = _section("project.gui-scripts")

    assert _assignment(gui_scripts, "package-purger-gui") == "package_purger.gui:main"
    assert re.search(r"(?m)^package-purger-gui\s*=", console_scripts) is None
    assert _assignment(console_scripts, "package-purger-gui-refresh-desktop-caches") == (
        "package_purger.icons:refresh_desktop_caches_main"
    )


def test_package_discovery_license_and_desktop_data_remain_configured():
    setuptools = _section("tool.setuptools")
    data_files = _section("tool.setuptools.data-files")
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")

    assert 'packages = { find = { include = ["package_purger*"] } }' in setuptools
    assert 'license-files = ["LICENSE"]' in setuptools
    assert (ROOT / "LICENSE").is_file()
    assert re.search(r"(?m)^include\s+LICENSE\s*$", manifest)
    assert '"share/applications" = ["package_purger/data/com.packagepurger.Gui.desktop"]' in data_files
    assert '"share/metainfo" = ["package_purger/data/com.packagepurger.Gui.metainfo.xml"]' in data_files
    assert '"share/icons/hicolor/scalable/apps"' in data_files
    assert "package_purger/data/icons/hicolor/scalable/apps/com.packagepurger.Gui.svg" in data_files


def test_native_linux_package_hooks_refresh_caches():
    hooks = [
        ROOT / "packaging/arch/package-purger-gui.install",
        ROOT / "packaging/alpine/package-purger-gui.post-install",
        ROOT / "packaging/debian/debian/package-purger-gui.postinst",
        ROOT / "packaging/rpm/package-purger.spec",
        ROOT / "packaging/rpm/scripts/postinstall.sh",
        ROOT / "packaging/suse/package-purger.spec",
    ]
    for hook in hooks:
        text = hook.read_text(encoding="utf-8")
        assert "gtk-update-icon-cache" in text, hook
        assert "update-desktop-database" in text, hook
