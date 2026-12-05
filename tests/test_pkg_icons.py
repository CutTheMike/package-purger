"""Per-package icon discovery (pure layer, no GTK required)."""

import os
from pathlib import Path

from package_purger import pkg_icons


def _write_desktop(dirpath: Path, name: str, body: str):
    dirpath.mkdir(parents=True, exist_ok=True)
    (dirpath / name).write_text(body, encoding="utf-8")


def test_parse_desktop_entry_section_and_keys(tmp_path):
    p = tmp_path / "foo.desktop"
    p.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Foo App\n"
        "Icon=foo-icon\n"
        "StartupWMClass=FooClass\n"
        "NoDisplay=true\n"
        "\n"
        "[Desktop Action New]\n"
        "Name=New Window\n"
        "Icon=other\n",
        encoding="utf-8",
    )
    data = pkg_icons.parse_desktop_file(p)
    assert data["Name"] == "Foo App"
    assert data["Icon"] == "foo-icon"
    assert data["StartupWMClass"] == "FooClass"
    assert data["NoDisplay"] == "true"
    # keys from later sections are not merged into Desktop Entry
    assert data.get("Icon") == "foo-icon"


def test_parse_desktop_missing_file_never_raises(tmp_path):
    assert pkg_icons.parse_desktop_file(tmp_path / "nope.desktop") == {}


def test_match_desktop_by_stem_icon_wmclass(tmp_path, monkeypatch):
    apps = tmp_path / "applications"
    _write_desktop(
        apps, "myapp.desktop", "[Desktop Entry]\nType=Application\nName=My App\nIcon=myapp-icon\nStartupWMClass=MyApp\n"
    )
    icon = tmp_path / "myapp-icon.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: (str(tmp_path),))
    pkg_icons.reset_icon_caches()
    # re-apply after cache clear
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: (str(tmp_path),))

    cands = pkg_icons.package_icon_candidates("myapp", include_owned=False)
    assert "myapp-icon" in cands
    assert str(icon) in cands

    # match by Icon= value
    assert "myapp" in pkg_icons.package_icon_candidates("myapp-icon", include_owned=False)
    # match by StartupWMClass
    assert "myapp-icon" in pkg_icons.package_icon_candidates("MyApp", include_owned=False)


def test_absolute_icon_path(tmp_path, monkeypatch):
    apps = tmp_path / "applications"
    icon = tmp_path / "art.svg"
    icon.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    _write_desktop(apps, "thing.desktop", f"[Desktop Entry]\nType=Application\nName=Thing\nIcon={icon}\n")
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    pkg_icons.reset_icon_caches()
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    cands = pkg_icons.package_icon_candidates("thing", include_owned=False)
    assert str(icon) in cands


def test_no_match_returns_empty(monkeypatch):
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    monkeypatch.setattr(pkg_icons, "_owned_desktop", lambda name: ())
    pkg_icons.reset_icon_caches()
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    monkeypatch.setattr(pkg_icons, "_owned_desktop", lambda name: ())
    cands = pkg_icons.package_icon_candidates("definitely-not-a-real-package-xyz", include_owned=False)
    # no verified source: nothing absolute/file-backed is emitted
    assert not any(os.path.isabs(c) and os.path.isfile(c) for c in cands)
    # garbage input never raises
    assert pkg_icons.package_icon_candidates("", "", "", True) == ()
    assert pkg_icons.package_icon_candidates(None or "", "", "", True) == ()  # type: ignore[arg-type]


def test_prefix_stripped_variants(monkeypatch, tmp_path):
    apps = tmp_path / "applications"
    _write_desktop(apps, "thing.desktop", "[Desktop Entry]\nType=Application\nName=Thing\nIcon=thing\n")
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    pkg_icons.reset_icon_caches()
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: ())
    # python-thing / thing-git style prefixes
    cands = pkg_icons.package_icon_candidates("python-thing", include_owned=False)
    assert any(c.lower() == "thing" for c in cands)


def test_appimage_sibling_icon(tmp_path):
    appimg = tmp_path / "Foo-1.2.AppImage"
    appimg.write_bytes(b"\x7fELF" + b"AI\x02" + b"\x00" * 16)
    icon = tmp_path / "Foo-1.2.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    cands = pkg_icons.appimage_icon_candidates(str(appimg))
    assert str(icon) in cands


def test_appimage_versioned_stem_sibling(tmp_path):
    appimg = tmp_path / "Foo-1.2.AppImage"
    appimg.write_bytes(b"\x7fELF" + b"AI\x02" + b"\x00" * 16)
    icon = tmp_path / "Foo.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    cands = pkg_icons.appimage_icon_candidates(str(appimg))
    assert str(icon) in cands


def test_appimage_no_icon_returns_empty_or_theme_name(tmp_path):
    appimg = tmp_path / "Nope.AppImage"
    appimg.write_bytes(b"\x7fELF" + b"AI\x02" + b"\x00" * 16)
    cands = pkg_icons.appimage_icon_candidates(str(appimg))
    # no sibling, no integration desktop, no extractor -> only (nonexistent) theme name;
    # GUI layer drops anything that doesn't resolve. Never raises.
    assert isinstance(cands, (list, tuple))
    assert all(isinstance(c, str) for c in cands)


def test_appimage_missing_file_never_raises(tmp_path):
    assert pkg_icons.appimage_icon_candidates(str(tmp_path / "nope.AppImage")) == ()


def test_appimage_icon_helper(tmp_path):
    from package_purger.appimage import appimage_icon

    appimg = tmp_path / "X.AppImage"
    appimg.write_bytes(b"\x7fELF" + b"AI\x02" + b"\x00" * 16)
    icon = tmp_path / "X.svg"
    icon.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    assert appimage_icon(appimg) == str(icon)
    assert appimage_icon(tmp_path / "nope.AppImage") is None or isinstance(
        appimage_icon(tmp_path / "nope.AppImage"), str
    )


def test_package_type_appimage_uses_source_path(tmp_path):
    appimg = tmp_path / "Bar.AppImage"
    appimg.write_bytes(b"\x7fELF" + b"AI\x02" + b"\x00" * 16)
    icon = tmp_path / "Bar.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    cands = pkg_icons.package_icon_candidates("Bar", "appimage", str(appimg), include_owned=False)
    assert str(icon) in cands


def test_reset_icon_caches():
    pkg_icons.package_icon_candidates("x", include_owned=False)
    pkg_icons.reset_icon_caches()
    # still callable after clear
    assert isinstance(pkg_icons.package_icon_candidates("x", include_owned=False), tuple)
