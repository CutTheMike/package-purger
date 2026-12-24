"""App icon / desktop integration (OS-level surfaces, all distros/installs)."""

import os
import sys
from pathlib import Path

from package_purger import icons

ROOT = Path(__file__).resolve().parent.parent


def test_canonical_names():
    assert icons.APP_ID == "com.packagepurger.Gui"
    assert icons.ICON_NAME == "com.packagepurger.Gui"
    assert icons.ICON_NAME_ALIAS == "package-purger"
    assert icons.WM_CLASS == "com.packagepurger.Gui"
    assert icons.DESKTOP_FILENAME == "com.packagepurger.Gui.desktop"
    assert icons.DESKTOP_FILENAME_ALIAS == "package-purger.desktop"
    assert icons.ARTWORK_NAME == "package-purger-icon.svg"
    assert icons.DESKTOP_ICON == icons.ICON_NAME
    assert set(icons.ICON_NAMES) == {"com.packagepurger.Gui", "package-purger"}


def test_artwork_byte_identical_to_asset():
    asset = ROOT / "assets" / "package-purger-icon.svg"
    packaged = ROOT / "package_purger" / "data" / "package-purger-icon.svg"
    assert asset.exists() and packaged.exists()
    assert packaged.read_bytes() == asset.read_bytes()
    assert icons.artwork_path() is not None


def test_hicolor_complete_and_aliased():
    base = ROOT / "package_purger" / "data" / "icons" / "hicolor"
    svg = base / "scalable" / "apps"
    assert (svg / "package-purger.svg").read_bytes() == (ROOT / "assets" / "package-purger-icon.svg").read_bytes()
    assert (svg / "com.packagepurger.Gui.svg").read_bytes() == (svg / "package-purger.svg").read_bytes()
    for size in icons.PNG_SIZES:
        d = base / f"{size}x{size}" / "apps"
        assert (d / "package-purger.png").exists(), size
        assert (d / "com.packagepurger.Gui.png").exists(), size


def test_desktop_entries():
    p = ROOT / "package_purger" / "data" / icons.DESKTOP_FILENAME
    assert p.exists()
    text = p.read_text()
    assert "Type=Application" in text
    assert f"Icon={icons.DESKTOP_ICON}" in text
    assert "Exec=package-purger-gui" in text
    assert "StartupWMClass=com.packagepurger.Gui" in text
    assert "StartupNotify=true" in text
    assert "Icon=com.packagepurger.Gui" in text


def test_asset_path_finds_packaged_icon():
    p = icons.asset_path("package-purger-icon.svg")
    assert p is not None and p.exists()


def test_ensure_user_install(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nosys"))
    monkeypatch.delenv("PACKAGE_PURGER_NO_ICON_INSTALL", raising=False)
    assert icons.ensure_user_install() is True
    apps = tmp_path / "data" / "applications"
    assert (apps / icons.DESKTOP_FILENAME).exists()
    hic = tmp_path / "data" / "icons" / "hicolor"
    assert (hic / "scalable" / "apps" / "com.packagepurger.Gui.svg").exists()
    assert (hic / "scalable" / "apps" / "package-purger.svg").exists()
    assert (hic / "48x48" / "apps" / "com.packagepurger.Gui.png").exists()
    assert (hic / "48x48" / "apps" / "package-purger.png").exists()


def test_ensure_user_install_skippable(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nosys"))
    monkeypatch.setenv("PACKAGE_PURGER_NO_ICON_INSTALL", "1")
    assert icons.ensure_user_install() is False


def test_refresh_desktop_caches_uses_xdg_data_dirs(tmp_path, monkeypatch):
    data_home = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(icons, "_refresh_caches", lambda icons_root, apps_dir: calls.append((icons_root, apps_dir)))

    icons.refresh_desktop_caches()

    assert calls == [
        (
            str(data_home / "icons" / "hicolor"),
            str(data_home / "applications"),
        )
    ]


def test_refresh_desktop_caches_cli_accepts_shared_data_dir(tmp_path, monkeypatch):
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(icons, "_refresh_caches", lambda icons_root, apps_dir: calls.append((icons_root, apps_dir)))

    result = icons.refresh_desktop_caches_main(["--data-dir", str(tmp_path / "share")])

    assert result == 0
    assert calls == [
        (
            str(tmp_path / "share" / "icons" / "hicolor"),
            str(tmp_path / "share" / "applications"),
        )
    ]


def test_refresh_caches_invokes_freedesktop_tools(tmp_path, monkeypatch):
    tool_paths = {
        "gtk-update-icon-cache": "/usr/bin/gtk-update-icon-cache",
        "update-desktop-database": "/usr/bin/update-desktop-database",
    }
    commands: list[list[str]] = []
    calls: list[dict] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        calls.append(kwargs)

    monkeypatch.setattr(icons.shutil, "which", tool_paths.get)
    monkeypatch.setattr(icons.subprocess, "run", fake_run)
    icons_root = str(tmp_path / "icons" / "hicolor")
    apps_dir = str(tmp_path / "applications")

    icons._refresh_caches(icons_root, apps_dir)

    assert commands == [
        ["/usr/bin/gtk-update-icon-cache", "-f", "-t", icons_root],
        ["/usr/bin/update-desktop-database", "-q", apps_dir],
    ]
    assert all(call["timeout"] == icons.CACHE_REFRESH_TIMEOUT for call in calls)


def test_refresh_caches_times_out_without_hiding_failures(tmp_path, monkeypatch):
    calls: list[dict] = []

    def fake_run(command, **kwargs):
        calls.append({"command": command, **kwargs})
        raise icons.subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(icons.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(icons.subprocess, "run", fake_run)

    icons._refresh_caches(str(tmp_path / "icons" / "hicolor"), str(tmp_path / "applications"))

    assert [call["command"][0] for call in calls] == [
        "/usr/bin/gtk-update-icon-cache",
        "/usr/bin/update-desktop-database",
        "/usr/bin/kbuildsycoca6",
        "/usr/bin/kbuildsycoca5",
    ]
    assert all(call["timeout"] == icons.CACHE_REFRESH_TIMEOUT for call in calls)


def test_gui_uses_canonical_icon():
    gui_dir = ROOT / "package_purger" / "gui"
    gui = "\n".join(path.read_text() for path in sorted(gui_dir.rglob("*.py")))
    assert "set_default_icon_name(app_icons.ICON_NAME)" in gui
    assert "set_icon_name(app_icons.ICON_NAME)" in gui
    assert "application_id=app_icons.APP_ID" in gui
    assert "app_icons.ensure_user_install" in gui
    assert 'application_id="com.packagepurger.Gui.Unsupported"' not in gui


def test_process_name_set():
    assert icons.PROCESS_NAME == "package-purger"
    assert len(icons.PROCESS_NAME) <= 15
    ok = icons.set_process_name("package-purger")
    if ok and sys.platform.startswith("linux"):
        assert open("/proc/self/comm").read().strip() == "package-purger"


def test_exec_absolute_no_path_no_venv():
    exe = icons._exec_command()
    # never a bare `package-purger-gui` requiring PATH
    assert exe.strip() != "package-purger-gui"
    first = exe.split()[0].strip('"')
    assert os.path.isabs(first), exe
