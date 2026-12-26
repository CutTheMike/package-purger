"""Release-packaging metadata checks (review item B12)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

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
    assert _assignment(console_scripts, "package-purger-mcp") == "package_purger.mcp:main"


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


def test_metainfo_xml_valid_and_top_release_matches_changelog():
    metainfo = ROOT / "package_purger/data/com.packagepurger.Gui.metainfo.xml"
    root = ElementTree.parse(metainfo).getroot()
    assert root.tag == "component"
    assert root.findtext("id") == "com.packagepurger.Gui"
    releases = root.findall("./releases/release")
    assert releases
    top = releases[0]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"(?m)^##\s+\[([^\]]+)\]\s+-\s+(\d{4}-\d{2}-\d{2})\s*$", changelog)
    assert match is not None
    version, date = match.groups()
    assert top.get("version") == version
    assert top.get("date") == date
    description = top.find("description")
    assert description is not None
    text = "".join(description.itertext()).strip()
    assert text


def test_set_version_stamps_metainfo_date_description_and_validates_xml(tmp_path):
    for rel in (
        "scripts/set-version.sh",
        "pyproject.toml",
        "package_purger/__init__.py",
        "package_purger/data/com.packagepurger.Gui.metainfo.xml",
    ):
        src = ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [9.9.9] - 2030-01-02\n\n- Test release.\n",
        encoding="utf-8",
    )
    base_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"RELEASE_DATE", "RELEASE_DESCRIPTION"}
    }
    original_versions = [release.get("version") for release in ElementTree.parse(
        tmp_path / "package_purger/data/com.packagepurger.Gui.metainfo.xml"
    ).getroot().findall("./releases/release")]
    env = dict(base_env, RELEASE_DESCRIPTION="Fix <tags> & cleanup.")
    subprocess.run(
        ["bash", str(tmp_path / "scripts/set-version.sh"), "9.9.9"],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    metainfo = tmp_path / "package_purger/data/com.packagepurger.Gui.metainfo.xml"
    root = ElementTree.parse(metainfo).getroot()
    releases = root.findall("./releases/release")
    assert releases[0].get("version") == "9.9.9"
    assert releases[0].get("date") == "2030-01-02"
    assert "".join(releases[0].find("description").itertext()).strip() == "Fix <tags> & cleanup."
    assert 'version = "9.9.9"' in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")

    env = dict(
        base_env,
        RELEASE_DATE="2030-03-04",
        RELEASE_DESCRIPTION="Updated & safe.",
    )
    subprocess.run(
        ["bash", str(tmp_path / "scripts/set-version.sh"), "9.9.9"],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    root = ElementTree.parse(metainfo).getroot()
    releases = root.findall("./releases/release")
    assert [release.get("version") for release in releases] == ["9.9.9", *original_versions]
    assert releases[0].get("version") == "9.9.9"
    assert releases[0].get("date") == "2030-03-04"
    assert "".join(releases[0].find("description").itertext()).strip() == "Updated & safe."
