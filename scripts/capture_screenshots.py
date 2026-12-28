#!/usr/bin/env python3
"""Capture reproducible GUI screenshots for the README and docs.

The script runs the real GTK4/libadwaita window inside Xvfb with an isolated
HOME/XDG directory, injects curated demo data (no personal paths), captures
each page and theme, then adds the rounded-window frame and shadow used by the
existing screenshot set.

Requirements (capture host only): Python virtualenv with the app dependencies,
`xvfb-run`, ImageMagick (`magick`, `import`), and a hicolor icon theme.

Run from the repository root:

    .venv/bin/python scripts/capture_screenshots.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREEN_W, SCREEN_H = 2460, 1620


def _reexec_in_xvfb() -> None:
    """Run the capture inside a clean 2460x1620 Xvfb at GDK scale 2."""
    if os.environ.get("_PACKAGE_PURGER_SHOT_INNER") == "1":
        return
    env = os.environ.copy()
    env.pop("WAYLAND_DISPLAY", None)
    env["GDK_BACKEND"] = "x11"
    env["GDK_SCALE"] = "2"
    env["PACKAGE_PURGER_NO_NETWORK"] = "1"
    env["_PACKAGE_PURGER_SHOT_INNER"] = "1"
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        f"-screen 0 {SCREEN_W}x{SCREEN_H}x24 -extension RANDR",
        sys.executable,
        str(Path(__file__).resolve()),
        *sys.argv[1:],
    ]
    raise SystemExit(subprocess.call(cmd, env=env))


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kwargs)


def _find_icon(*names: str) -> str:
    dirs = [
        Path("/usr/share/icons/hicolor/256x256/apps"),
        Path("/usr/share/icons/hicolor/128x128/apps"),
        Path("/usr/share/icons/hicolor/scalable/apps"),
    ]
    for name in names:
        for directory in dirs:
            for ext in (".png", ".svg", ""):
                candidate = directory / (name + ext)
                if candidate.is_file():
                    return str(candidate)
    return ""


def _round_crop(raw: Path, out: Path, *, width: int, height: int, radius: int = 34) -> None:
    """Crop the Xvfb root capture to the window, round corners, add shadow."""
    crop = "2456x1616+2+2"
    mask = out.with_name(out.stem + "-mask.png")
    resized = out.with_name(out.stem + "-resized.png")
    rounded = out.with_name(out.stem + "-rounded.png")
    try:
        _run(["magick", str(raw), "-crop", crop, "+repage", "-resize", f"{width}x{height}!", str(resized)])
        _run(
            [
                "magick",
                "-size",
                f"{width}x{height}",
                "xc:black",
                "-fill",
                "white",
                "-draw",
                f"roundrectangle 0,0 {width - 1},{height - 1} {radius},{radius}",
                str(mask),
            ]
        )
        _run(["magick", str(resized), str(mask), "-compose", "CopyOpacity", "-composite", str(rounded)])
        _run(
            [
                "magick",
                str(rounded),
                "(",
                "+clone",
                "-background",
                "black",
                "-shadow",
                "55x18+0+8",
                ")",
                "+swap",
                "-background",
                "none",
                "-layers",
                "merge",
                "+repage",
                "-gravity",
                "center",
                "-background",
                "none",
                "-extent",
                f"{SCREEN_W}x{SCREEN_H}",
                "-strip",
                "-define",
                "png:compression-level=9",
                str(out),
            ]
        )
    finally:
        for temp in (mask, resized, rounded):
            temp.unlink(missing_ok=True)


def _capture() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="package-purger-shots-"))
    home = tmp / "home"
    raw_dir = tmp / "raw"
    raw_dir.mkdir(parents=True)
    config_dir = home / ".config" / "package-purger"
    config_dir.mkdir(parents=True)
    (home / ".local" / "share").mkdir(parents=True)
    (home / ".cache").mkdir(parents=True)

    os.environ["HOME"] = str(home)
    os.environ["XDG_CONFIG_HOME"] = str(home / ".config")
    os.environ["XDG_DATA_HOME"] = str(home / ".local" / "share")
    os.environ["XDG_CACHE_HOME"] = str(home / ".cache")
    os.environ["XDG_STATE_HOME"] = str(home / ".local" / "state")
    os.environ["PACKAGE_PURGER_NO_NETWORK"] = "1"

    cfg = {
        "gui": {
            "theme": "Material Theme",
            "theme_mode": "dark",
            "language": "en",
            "preselect_packages": True,
            "include_system_roots": True,
            "remember_last_tab": True,
            "remember_last_settings_tab": True,
            "last_tab": "purge",
            "last_settings_tab": "appearance",
            "window_width": 1230,
            "window_height": 810,
            "remember_window": True,
            "restore_overwrite": "ask",
            "snapshot_manager": "auto",
            "mcp_allow_destructive": False,
        }
    }
    (config_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    sys.path.insert(0, str(ROOT))

    from gi.repository import Gio, GLib

    from package_purger import config as app_config
    from package_purger import journal, pacman, paths, snapshots
    from package_purger import text as ui_text
    from package_purger.gui import Adw, Gtk
    from package_purger.gui.icons import install_icons, install_wm_class
    from package_purger.gui.tabs.settings import _add_settings_subtab  # noqa: F401
    from package_purger.gui.widgets import AppImageRowItem, InstalledRowItem
    from package_purger.gui.window import PackagePurgerWindow
    from unittest import mock

    icons = {
        "firefox": _find_icon("firefox"),
        "gimp": _find_icon("gimp"),
        "vlc": _find_icon("vlc"),
        "obs-studio": _find_icon("com.obsproject.Studio"),
        "krita": _find_icon("krita"),
        "inkscape": _find_icon("org.inkscape.Inkscape"),
        "thunderbird": _find_icon("org.mozilla.Thunderbird"),
        "qbittorrent": _find_icon("qbittorrent"),
        "remmina": _find_icon("org.remmina.Remmina"),
        "libreoffice-fresh": _find_icon("libreoffice-startcenter"),
        "steam": _find_icon("steam"),
        "godot": _find_icon("godot"),
        "Krita-5.2.9": _find_icon("krita"),
    }

    # Show a fully configured snapshot-capable system in the demo state.
    fake_cap = snapshots.SnapshotCapability(
        manager_available=True,
        manager="timeshift",
        manager_version="Timeshift 24.06.5",
        available_managers=["timeshift"],
        fs_type="btrfs",
        fs_snapshots="native",
        snapshot_fs=True,
        configured=True,
        snapshot_dir="/run/timeshift/backup/timeshift/snapshots",
        privileged=True,
        list_ok=True,
        root_resolvable=True,
        create_would_succeed=True,
        restore_ready=True,
        recommended="timeshift",
    )
    snapshots.snapshot_support = lambda *args, **kwargs: fake_cap

    outputs: dict[str, Path] = {}

    def setup_purge(window):
        prov_packages = {
            "firefox": {
                "dependencies": ["ffmpeg", "libavcodec"],
                "size": "252.4 MiB",
                "system_crucial": False,
                "package_type": "",
                "icon": icons["firefox"],
            },
            "gimp": {
                "dependencies": ["gegl"],
                "size": "118.2 MiB",
                "system_crucial": False,
                "package_type": "",
                "icon": icons["gimp"],
            },
            "Krita-5.2.9": {
                "dependencies": [],
                "size": "189.4 MiB",
                "system_crucial": False,
                "package_type": "appimage",
                "source_path": "/home/alex/Applications/Krita-5.2.9-x86_64.AppImage",
                "icon": icons["Krita-5.2.9"],
            },
        }
        leftovers = [
            "/home/alex/.mozilla",
            "/home/alex/.config/GIMP",
            "/home/alex/.config/krita",
        ]
        leftover_source = {
            "/home/alex/.mozilla": "firefox",
            "/home/alex/.config/GIMP": "gimp",
            "/home/alex/.config/krita": "Krita-5.2.9",
        }
        sizes = {
            "/home/alex/.mozilla": "62.0 MiB",
            "/home/alex/.config/GIMP": "14.8 MiB",
            "/home/alex/.config/krita": "14.8 MiB",
        }
        dep_info = {
            "ffmpeg": {"Installed Size": "12.6 MiB"},
            "libavcodec": {"Installed Size": "8.4 MiB"},
            "gegl": {"Installed Size": "8.4 MiB"},
        }
        provenance = {"packages": prov_packages, "leftover_source": leftover_source}
        with (
            mock.patch.object(paths, "size_label", side_effect=lambda p: sizes.get(str(p), "0 B")),
            mock.patch.object(pacman, "other_owner", side_effect=lambda p: "none"),
            mock.patch.object(pacman, "package_info", side_effect=lambda n: dep_info.get(n, {})),
        ):
            window._purge_populate(
                ["firefox", "gimp", "Krita-5.2.9"], leftovers, provenance=provenance
            )
        window.purge_entry.set_text("firefox gimp Krita-5.2.9")
        window._purge_update_select_button()

    def setup_installed(window):
        def detail(name, version, date, reason, pt=""):
            return {
                "name": name,
                "version": version,
                "install_date": date,
                "reason": reason,
                "system_crucial": False,
                "groups": "None",
                "package_type": pt,
            }

        details = [
            detail("com.obsproject.Studio", "30.2.3", "Sun 22 Nov 2026 10:15:22 AM CET", "Flatpak", "flatpak"),
            detail("firefox", "145.0.2-1", "Sat 21 Nov 2026 08:42:10 AM CET", "Explicitly installed"),
            detail("gimp", "3.0.4-2", "Wed 18 Nov 2026 19:05:44 PM CET", "Explicitly installed"),
            detail("godot", "4.5.1-1", "Tue 17 Nov 2026 14:30:12 PM CET", "Explicitly installed"),
            detail("inkscape", "1.4.2-3", "Sun 15 Nov 2026 11:20:08 AM CET", "Explicitly installed"),
            detail("krita", "5.2.9-1", "Sat 14 Nov 2026 09:12:40 AM CET", "Explicitly installed"),
            detail("libreoffice-fresh", "25.8.1-1", "Fri 13 Nov 2026 16:48:02 PM CET", "Explicitly installed"),
            detail("obs-studio", "30.2.3-1", "Thu 12 Nov 2026 12:05:19 PM CET", "Explicitly installed"),
            detail("qbittorrent", "5.1.2-1", "Wed 11 Nov 2026 20:30:55 PM CET", "Explicitly installed"),
            detail("remmina", "1.4.41-2", "Mon 09 Nov 2026 18:22:13 PM CET", "Explicitly installed"),
            detail("steam", "1.0.0.82-2", "Sun 08 Nov 2026 22:11:05 PM CET", "Explicitly installed"),
        ]
        window._installed_populate(details, cancelled=False, orphans=set())
        items = []
        for i in range(window.installed_store.get_n_items()):
            old = window.installed_store.get_item(i)
            item = InstalledRowItem()
            for attr in (
                "selected",
                "name",
                "version",
                "install_date",
                "reason",
                "system",
                "group",
                "is_orphan",
                "package_type",
            ):
                setattr(item, attr, getattr(old, attr))
            item.icon = icons.get(item.name, "")
            if item.name == "gimp":
                item.selected = True
            items.append(item)
        window.installed_store.splice(0, window.installed_store.get_n_items(), items)
        window._installed_filter_changed()
        window._installed_update_select_button()

    def setup_appimages(window):
        rows = [
            ("Krita-5.2.9-x86_64.AppImage", "5.2.9", "12 Dec 2026", "krita"),
            ("Inkscape-1.4.2-x86_64.AppImage", "1.4.2", "08 Dec 2026", "inkscape"),
            ("GIMP-3.0.4-x86_64.AppImage", "3.0.4", "03 Dec 2026", "gimp"),
            ("OBS-Studio-30.2.3-x86_64.AppImage", "30.2.3", "29 Nov 2026", "obs-studio"),
            ("VLC-3.0.21-x86_64.AppImage", "3.0.21", "24 Nov 2026", "vlc"),
            ("Firefox-145.0.2-x86_64.AppImage", "145.0.2", "19 Nov 2026", "firefox"),
            ("LibreOffice-25.8.1-x86_64.AppImage", "25.8.1", "14 Nov 2026", "libreoffice-fresh"),
            ("Thunderbird-145.0-x86_64.AppImage", "145.0", "09 Nov 2026", "thunderbird"),
            ("qBittorrent-5.1.2-x86_64.AppImage", "5.1.2", "04 Nov 2026", "qbittorrent"),
            ("Remmina-1.4.41-x86_64.AppImage", "1.4.41", "30 Oct 2026", "remmina"),
        ]
        items = []
        for fname, version, date, icon_key in rows:
            item = AppImageRowItem()
            item.selected = fname.startswith("Krita-")
            item.name = fname
            item.version = version
            item.install_date = date
            item.path = f"/home/alex/Applications/{fname}"
            item.source_path = item.path
            item.icon = icons.get(icon_key, "")
            items.append(item)
        window.appimage_store.splice(0, window.appimage_store.get_n_items(), items)
        window.appimage_status.set_text(ui_text.found_line(len(items), ui_text.APPIMAGE))
        window._appimage_update_select_button()
        window._update_empty_state("appimage")

    def setup_leftovers(window):
        rows = [
            ("leftover", "gimp", "/home/alex/.config/GIMP/2.10"),
            ("leftover", "gimp", "/home/alex/.cache/gimp"),
            ("leftover", "inkscape", "/home/alex/.config/inkscape"),
            ("leftover", "krita", "/home/alex/.local/share/krita"),
            ("leftover", "obs-studio", "/home/alex/.config/obs-studio"),
            ("dead-desktop", "Dead", "/home/alex/.local/share/applications/old-player.desktop"),
            ("leftover", "qbittorrent", "/home/alex/.config/qBittorrent"),
            ("leftover", "remmina", "/home/alex/.local/share/remmina"),
            ("leftover", "steam", "/home/alex/.local/share/Steam"),
            ("leftover", "thunderbird", "/home/alex/.thunderbird"),
            ("leftover", "vlc", "/home/alex/.config/vlc"),
        ]
        sizes = {
            "/home/alex/.config/GIMP/2.10": "14.8 MiB",
            "/home/alex/.cache/gimp": "6.2 MiB",
            "/home/alex/.config/inkscape": "4.1 MiB",
            "/home/alex/.local/share/krita": "32.6 MiB",
            "/home/alex/.config/obs-studio": "8.4 MiB",
            "/home/alex/.local/share/applications/old-player.desktop": "312 B",
            "/home/alex/.config/qBittorrent": "2.3 MiB",
            "/home/alex/.local/share/remmina": "1.2 MiB",
            "/home/alex/.local/share/Steam": "12.4 MiB",
            "/home/alex/.thunderbird": "48.7 MiB",
            "/home/alex/.config/vlc": "1.1 MiB",
        }
        with (
            mock.patch.object(paths, "size_label", side_effect=lambda p: sizes.get(str(p), "0 B")),
            mock.patch.object(pacman, "other_owner", side_effect=lambda p: "none"),
        ):
            window._leftovers_populate(rows)
        for i in range(window.leftovers_store.get_n_items()):
            item = window.leftovers_store.get_item(i)
            if item.path in (
                "/home/alex/.config/GIMP/2.10",
                "/home/alex/.local/share/applications/old-player.desktop",
            ):
                item.selected = True
        window._leftovers_update_select_button()

    def setup_recovery(window):
        entries = [
            {
                "action": "delete",
                "mode": "trash",
                "packages": ["vlc"],
                "timestamp": "2026-12-27T16:42:18Z",
                "operation_id": "20261227T164218-a91c3d2e",
                "dry_run": False,
                "restored": False,
                "snapshot": {},
                "trash": {"location": "/home/alex/.local/share/Trash/files/vlc", "kind": "user"},
                "paths": [
                    {"path": "/home/alex/.config/vlc/vlcrc", "kind": "file", "size": 1840, "trash": None},
                    {"path": "/home/alex/.cache/vlc", "kind": "dir", "size": 4096, "trash": None},
                ],
            },
            {
                "action": "delete",
                "mode": "permanent",
                "packages": ["gimp"],
                "timestamp": "2026-12-27T15:10:44Z",
                "operation_id": "20261227T151044-7bd41c90",
                "dry_run": False,
                "restored": False,
                "snapshot": {
                    "id": "2026-12-27_15-00-00",
                    "manager": "timeshift",
                    "timestamp": "2026-12-27T15:00:00Z",
                    "base": "/",
                    "includes_home": True,
                },
                "trash": None,
                "paths": [
                    {"path": "/home/alex/.config/GIMP/2.10", "kind": "dir", "size": 4096, "trash": None},
                    {"path": "/home/alex/.cache/gimp", "kind": "dir", "size": 4096, "trash": None},
                ],
            },
            {
                "action": "delete",
                "mode": "permanent",
                "packages": ["inkscape"],
                "timestamp": "2026-12-26T19:25:03Z",
                "operation_id": "20261226T192503-4fe28ab1",
                "dry_run": False,
                "restored": False,
                "snapshot": {
                    "id": "2026-12-26_18-00-00",
                    "manager": "timeshift",
                    "timestamp": "2026-12-26T18:00:00Z",
                    "base": "/",
                    "includes_home": True,
                },
                "trash": None,
                "paths": [
                    {"path": "/home/alex/.config/inkscape", "kind": "dir", "size": 4096, "trash": None},
                    {"path": "/home/alex/.local/share/inkscape", "kind": "dir", "size": 4096, "trash": None},
                ],
            },
        ]
        journal.clear()
        for entry in entries:
            journal.append_entry(entry)
        statuses = {}
        for entry in entries:
            for info in entry["paths"]:
                statuses[info["path"]] = "will-restore"
        window._restorable = lambda e, info, already_restored=None: statuses.get(
            info.get("path", ""), "will-restore"
        )
        window._recovery_checked_keys = {window._recovery_entry_key(entries[0])}
        window._refresh_recovery()

    def reset_scrolls(window):
        def walk(widget):
            if isinstance(widget, Gtk.ScrolledWindow):
                adjustment = widget.get_vadjustment()
                if adjustment is not None:
                    adjustment.set_value(0)
            child = widget.get_first_child()
            while child is not None:
                walk(child)
                child = child.get_next_sibling()

        walk(window)

    def patch_journal_display(window):
        def walk(widget):
            if isinstance(widget, Adw.ActionRow) and widget.get_title() == "Open journal":
                widget.set_subtitle("/home/alex/.local/share/package-purger/deletions.jsonl")
            child = widget.get_first_child()
            while child is not None:
                walk(child)
                child = child.get_next_sibling()

        walk(window)

    def set_theme(window, theme, mode="dark"):
        app_config.save_gui_settings({"theme": theme, "theme_mode": mode})
        window.gui_settings = app_config.gui_settings()
        window._apply_theme()

    def capture_root(name: str) -> Path:
        path = raw_dir / f"{name}.png"
        _run(["import", "-window", "root", str(path)])
        return path

    install_icons()
    install_wm_class()
    app = Adw.Application(
        application_id="com.packagepurger.Screenshots",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )

    def on_activate(application):
        window = PackagePurgerWindow(application=application)
        window.set_icon_name("com.packagepurger.Gui")
        window.present()

        steps = []

        def step(name, fn, delay=700):
            def callback():
                try:
                    fn()
                except Exception:
                    import traceback

                    traceback.print_exc()
                    application.quit()
                    return False

                def capture():
                    try:
                        path = capture_root(name or "_scratch")
                        if name:
                            outputs[name] = path
                    except Exception:
                        import traceback

                        traceback.print_exc()
                        application.quit()
                        return False
                    GLib.timeout_add(150, next_step)
                    return False

                GLib.timeout_add(delay, capture)
                return False

            steps.append(callback)

        index = {"i": 0}

        def next_step():
            i = index["i"]
            index["i"] += 1
            if i >= len(steps):
                application.quit()
                return False
            return steps[i]()

        def show_tab(tab):
            def fn():
                window.stack.set_visible_child_name(tab)
                reset_scrolls(window)
                window.set_focus(None)
            return fn

        def show_settings(name):
            def fn():
                window.stack.set_visible_child_name("settings")
                window.settings_view_stack.set_visible_child_name(name)
                reset_scrolls(window)
                window.set_focus(None)
            return fn

        def setup_state():
            setup_purge(window)
            setup_installed(window)
            setup_appimages(window)
            setup_leftovers(window)
            setup_recovery(window)
            patch_journal_display(window)

        step(None, setup_state, delay=1500)
        step("purge", show_tab("purge"))
        step("installed", show_tab("installed"))
        step("appimages", show_tab("appimage"))
        step("leftovers", show_tab("leftovers"))
        step("recovery", show_tab("recovery"))
        step("settings-appearance", show_settings("appearance"))
        step("settings-behavior", show_settings("behavior"))
        step("settings-safety", show_settings("safety"))
        step("settings-backup", show_settings("backup"))
        step("settings-agent", show_settings("mcp"))

        theme_specs = [
            ("catppuccin-dark", "Catppuccin", "dark"),
            ("gruvbox-hard-dark", "Gruvbox Hard", "dark"),
            ("nord-dark", "Nord", "dark"),
            ("rose-pine-dark", "Rosé Pine", "dark"),
            ("tokyonight-dark", "Tokyonight", "dark"),
            ("adwaita-light", "Adwaita", "light"),
            ("catppuccin-light", "Catppuccin", "light"),
            ("everforest-light", "Everforest", "light"),
        ]
        step(None, show_tab("purge"))
        for slug, theme, mode in theme_specs:
            step(f"theme-{slug}", lambda t=theme, m=mode: set_theme(window, t, m))
        step(None, lambda: set_theme(window, "Material Theme", "dark"))

        GLib.timeout_add(900, next_step)

    app.connect("activate", on_activate)
    app.run([])

    try:
        out_dir = ROOT / "assets" / "screenshots"
        themes_dir = out_dir / "themes"
        out_dir.mkdir(parents=True, exist_ok=True)
        themes_dir.mkdir(parents=True, exist_ok=True)

        # Window frame matches prior screenshot framing: 2304x1516 inside 2460x1620.
        target_h = 1516
        target_w = round(2456 * target_h / 1616)
        # Use exact centered placement with a transparent shadow margin.
        # Compute final window size without distortion: height 1516, width 2304.
        def write_screenshot(name: str, dest: Path) -> None:
            _round_crop(outputs[name], dest, width=target_w, height=target_h)

        feature_map = {
            "purge": out_dir / "purge.png",
            "installed": out_dir / "installed.png",
            "appimages": out_dir / "appimages.png",
            "leftovers": out_dir / "leftovers.png",
            "recovery": out_dir / "recovery.png",
            "settings-appearance": out_dir / "settings-appearance.png",
            "settings-behavior": out_dir / "settings-behavior.png",
            "settings-safety": out_dir / "settings-safety.png",
            "settings-backup": out_dir / "settings-backup.png",
            "settings-agent": out_dir / "settings-agent.png",
        }
        for name, dest in feature_map.items():
            write_screenshot(name, dest)

        theme_slugs = [
            "catppuccin-dark",
            "gruvbox-hard-dark",
            "nord-dark",
            "rose-pine-dark",
            "tokyonight-dark",
            "adwaita-light",
            "catppuccin-light",
            "everforest-light",
        ]
        for slug in theme_slugs:
            write_screenshot(f"theme-{slug}", themes_dir / f"{slug}.png")

        # 2x2 overview used by docs/themes.md and docs/gui-guide.md.
        overview = ["catppuccin-dark", "gruvbox-hard-dark", "catppuccin-light", "everforest-light"]
        halves = []
        for i, slug in enumerate(overview):
            half = tmp / f"overview-{i}.png"
            _run(
                [
                    "magick",
                    str(themes_dir / f"{slug}.png"),
                    "-resize",
                    f"{SCREEN_W // 2}x{SCREEN_H // 2}",
                    str(half),
                ]
            )
            halves.append(str(half))
        rows = []
        for row_index in range(0, len(halves), 2):
            row_path = tmp / f"overview-row-{row_index}.png"
            _run(["magick", *halves[row_index : row_index + 2], "+append", str(row_path)])
            rows.append(str(row_path))
        _run(
            [
                "magick",
                *rows,
                "-append",
                "-strip",
                "-define",
                "png:compression-level=9",
                str(out_dir / "themes.png"),
            ]
        )
        print(f"Wrote screenshots to {out_dir}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    _reexec_in_xvfb()
    _capture()
