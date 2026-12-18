"""WS-3 icon-detection correctness tests (score model, ownership, Exec)."""

from __future__ import annotations

import pytest

from package_purger import pkg_icons, pkgman


def _write_desktop(dirpath, name, body):
    dirpath.mkdir(parents=True, exist_ok=True)
    p = dirpath / name
    p.write_text("[Desktop Entry]\nType=Application\n" + body, encoding="utf-8")
    return p


@pytest.fixture
def icon_env(tmp_path, monkeypatch):
    apps = tmp_path / "applications"
    apps.mkdir()
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps)])
    monkeypatch.setattr(pkg_icons, "_raw_icon_dirs", lambda: (str(raw),))
    monkeypatch.setattr(pkgman, "package_files", lambda name: [])
    monkeypatch.setattr(pkgman, "other_owner", lambda path: None)
    pkg_icons.reset_icon_caches()
    # re-apply after cache clear (monkeypatched callables stay)
    yield apps, raw
    pkg_icons.reset_icon_caches()


def test_rust_game_desktop_is_rejected(icon_env):
    apps, raw = icon_env
    (raw / "rust.svg").write_text("<svg/>", encoding="utf-8")
    _write_desktop(
        apps,
        "rust.desktop",
        "Name=Rust Game\nIcon=rust\nExec=steam %U\nCategories=Game\n",
    )
    cands = pkg_icons.package_icon_candidates("rust", include_owned=False)
    assert str(raw / "rust.svg") not in cands
    assert "rust" not in cands
    assert cands == ()


def test_lone_raw_icon_is_not_returned(icon_env):
    _, raw = icon_env
    svg = raw / "rust.svg"
    svg.write_text("<svg/>", encoding="utf-8")
    cands = pkg_icons.package_icon_candidates("rust", include_owned=False)
    assert str(svg) not in cands


def test_package_owned_desktop_beats_global_same_name(icon_env, monkeypatch):
    apps, _raw = icon_env
    owned_dir = apps.parent / "owned"
    owned = _write_desktop(owned_dir, "foo.desktop", "Name=Foo\nIcon=real-icon\n")
    _write_desktop(apps, "foo.desktop", "Name=Wrong\nIcon=wrong-icon\n")
    monkeypatch.setattr(pkgman, "package_files", lambda name: [str(owned)])
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("foo", include_owned=True)
    assert "real-icon" in cands
    assert "wrong-icon" not in cands


def test_exec_mismatch_is_rejected(icon_env):
    apps, _raw = icon_env
    _write_desktop(apps, "foo.desktop", "Name=Foo\nIcon=foo-icon\nExec=bar %U\n")
    cands = pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert "foo-icon" not in cands
    assert cands == ()


def test_ambiguous_same_name_returns_no_icon(icon_env, monkeypatch):
    apps, raw = icon_env
    apps2 = apps.parent / "applications2"
    apps2.mkdir()
    _write_desktop(apps, "foo.desktop", "Name=Foo One\nIcon=icon-one\n")
    _write_desktop(apps2, "foo.desktop", "Name=Foo Two\nIcon=icon-two\n")
    monkeypatch.setattr(pkg_icons, "desktop_app_dirs", lambda: [str(apps), str(apps2)])
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert cands == ()


def test_known_apps_still_resolve(icon_env):
    apps, _raw = icon_env
    _write_desktop(apps, "firefox.desktop", "Name=Firefox\nIcon=firefox\nExec=/usr/lib/firefox/firefox %u\n")
    _write_desktop(apps, "code.desktop", "Name=VS Code\nIcon=vscode\nExec=/usr/share/code/code %F\n")
    _write_desktop(
        apps,
        "org.mozilla.firefox.desktop",
        "Name=Firefox Flatpak\nIcon=org.mozilla.firefox\nExec=flatpak run org.mozilla.firefox\n",
    )
    pkg_icons.reset_icon_caches()
    ff = pkg_icons.package_icon_candidates("firefox", include_owned=False)
    assert "firefox" in ff
    code = pkg_icons.package_icon_candidates("code", include_owned=False)
    assert "vscode" in code
    flatpak = pkg_icons.package_icon_candidates("org.mozilla.firefox", "flatpak", include_owned=False)
    assert "org.mozilla.firefox" in flatpak


def test_env_prefix_exec_matches(icon_env):
    apps, _raw = icon_env
    _write_desktop(apps, "foo.desktop", "Name=Foo\nIcon=foo-icon\nExec=env GDK_BACKEND=x11 /usr/bin/foo --flag\n")
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert "foo-icon" in cands


def test_nodisplay_skipped_unless_package_owned(icon_env, monkeypatch):
    apps, _raw = icon_env
    owned = _write_desktop(apps, "foo.desktop", "Name=Foo\nIcon=foo-icon\nNoDisplay=true\n")
    cands = pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert cands == ()
    # owned path is accepted even with NoDisplay=true
    monkeypatch.setattr(pkgman, "package_files", lambda name: [str(owned)])
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("foo", include_owned=True)
    assert "foo-icon" in cands


def test_package_owned_raw_icon_allowed(icon_env, monkeypatch):
    _apps, raw = icon_env
    icon = raw / "foo.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(pkgman, "package_files", lambda name: [str(icon)])
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("foo", include_owned=True)
    assert str(icon) in cands
    cands2 = pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert str(icon) not in cands2


def test_reset_icon_caches_clears_ownership_cache(icon_env, monkeypatch):
    apps, _raw = icon_env
    _write_desktop(apps, "foo.desktop", "Name=Foo\nIcon=foo-icon\nExec=foo\n")
    calls = []

    def fake_owner(path):
        calls.append(path)
        return None

    monkeypatch.setattr(pkgman, "other_owner", fake_owner)
    pkg_icons.reset_icon_caches()
    pkg_icons.package_icon_candidates("foo", include_owned=False)
    first = len(calls)
    assert first >= 1
    pkgman._OWNER_CACHE["/tmp/keep"] = "foo"
    pkg_icons.reset_icon_caches()
    assert "/tmp/keep" not in pkgman._OWNER_CACHE
    pkg_icons.package_icon_candidates("foo", include_owned=False)
    assert len(calls) == first + 1


def test_derived_variant_never_selects_raw_icon(icon_env, monkeypatch):
    _apps, raw = icon_env
    icon = raw / "foo.png"
    icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(pkgman, "package_files", lambda name: [str(icon)])
    pkg_icons.reset_icon_caches()
    cands = pkg_icons.package_icon_candidates("python-foo", include_owned=True)
    assert str(icon) not in cands


def test_flatpak_exec_options_are_skipped():
    names = pkg_icons._exec_names(
        "flatpak run --branch=stable --arch=x86_64 --command=foo org.example.Foo"
    )
    assert names == ("org.example.foo",)
    env_names = pkg_icons._exec_names("env -u FOO /usr/bin/bar --flag")
    assert env_names == ("bar",)

