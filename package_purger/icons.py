"""Application icon + .desktop integration.

Canonical icon name: ``com.packagepurger.Gui`` (reverse-DNS, == app id, GNOME
recommended). Back-compat alias: ``package-purger``. Artwork source: ``package-purger-icon.svg``
(copied byte-identical from ``assets/package-purger-icon.svg``).

Goals: app logo shows automatically on OS-level surfaces (app launcher/dashboard/dock,
taskbar/window list, GNOME System Monitor Resources + Processes, ...) across distros
(GNOME/KDE/Cinnamon/XFCE/...) and install types (pip, pip --user, venv, pipx, wheel, sdist,
native packages, AppImage, repo checkout) on X11 + Wayland. No silent failure.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from .log_setup import get_logger

# Application id (Gio.Application); matches desktop filename on Wayland.
APP_ID = "com.packagepurger.Gui"

# Icon names.
ICON_NAME = APP_ID  # canonical
ICON_NAME_ALIAS = "package-purger"  # back-compat alias
ARTWORK_NAME = "package-purger-icon.svg"  # source artwork file

# WM_CLASS: instance set via GLib.set_prgname("package-purger"); class == app id.
WM_CLASS = APP_ID
WM_INSTANCE = "package-purger"

# Desktop entry.
DESKTOP_FILENAME = f"{APP_ID}.desktop"
DESKTOP_FILENAME_ALIAS = "package-purger.desktop"
DESKTOP_ICON = ICON_NAME

# Bundled data.
DATA_DIR = Path(__file__).resolve().parent / "data"
ICON_DIR = DATA_DIR / "icons"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"

# hicolor sizes shipped.
PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512, 1024)

# Both names we ship so any matcher finds it.
ICON_NAMES = (ICON_NAME, ICON_NAME_ALIAS)


def artwork_path() -> Path | None:
    """Locate bundled package-purger-icon.svg (packaged data first, then repo assets)."""
    for base in (DATA_DIR, ASSETS_DIR):
        p = base / ARTWORK_NAME
        try:
            if p.exists():
                return p
        except Exception:
            continue
    return None


def asset_path(name: str) -> Path | None:
    """Find a bundled asset (packaged data first, then repo assets)."""
    for base in (DATA_DIR, ASSETS_DIR):
        p = base / name
        try:
            if p.exists():
                return p
        except Exception:
            continue
    return None


def icon_theme_dirs() -> list[str]:
    """Extra icon-theme search dirs to prepend (bundled hicolor first)."""
    return [str(ICON_DIR)] if ICON_DIR.exists() else []


def system_icon_dirs() -> list[str]:
    """XDG system dirs where hicolor app icons are installed."""
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    roots = [home, *[d for d in data_dirs if d]]
    return [os.path.join(r, "icons", "hicolor") for r in roots]


def system_desktop_dirs() -> list[str]:
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    roots = [home, *[d for d in data_dirs if d]]
    return [os.path.join(r, "applications") for r in roots]


def _executable_exists(exe: str) -> bool:
    exe = exe.strip().strip('"').strip("'")
    if not exe:
        return False
    try:
        if os.path.isabs(exe):
            return os.path.isfile(exe) and os.access(exe, os.X_OK)
    except Exception:
        return False
    return shutil.which(exe) is not None


def _desktop_present() -> bool:
    """A package-purger desktop entry that exists AND whose Exec executable is resolvable.
    `Exec=package-purger-gui` with package-purger-gui NOT on PATH must NOT count
    (GNOME/KDE/Cinnamon/XFCE hide such entries)."""
    names = (DESKTOP_FILENAME, DESKTOP_FILENAME_ALIAS)
    for d in system_desktop_dirs():
        for n in names:
            path = os.path.join(d, n)
            try:
                if not os.path.exists(path):
                    continue
                with open(path, encoding="utf-8", errors="ignore") as f:
                    text = f.read()
                exec_line = next((ln[5:].strip() for ln in text.splitlines() if ln.startswith("Exec=")), "")
                # Exec may be `cmd args` or `/abs/cmd args` or `"quoted cmd" args`
                if exec_line.startswith('"'):
                    end = exec_line.find('"', 1)
                    exe = exec_line[1:end] if end > 1 else exec_line[1:].split()[0]
                else:
                    exe = exec_line.split()[0] if exec_line.split() else ""
                if _executable_exists(exe):
                    return True
            except Exception:
                continue
    return False


def _icon_present_system() -> bool:
    for d in system_icon_dirs():
        for n in ICON_NAMES:
            try:
                if os.path.exists(os.path.join(d, "scalable", "apps", n + ".svg")):
                    return True
                if os.path.exists(os.path.join(d, "scalable", "apps", n + ".png")):
                    return True
                if os.path.exists(os.path.join(d, "48x48", "apps", n + ".png")):
                    return True
            except Exception:
                continue
    return False


def _xdg_data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def ensure_user_install() -> bool:
    """Best-effort first-run self-install for installs that didn't install icons/desktop
    (pip venv, pipx, repo checkout). Installs into $XDG_DATA_HOME (~/.local/share).
    Never raises. Skippable via PACKAGE_PURGER_NO_ICON_INSTALL=1. Returns True if installed."""
    try:
        if os.environ.get("PACKAGE_PURGER_NO_ICON_INSTALL", "").strip() in ("1", "true", "yes"):
            return False
        # Already available from any source? nothing to do.
        if _desktop_present() and _icon_present_system():
            return False

        data_home = _xdg_data_home()
        apps_dir = os.path.join(data_home, "applications")
        icons_root = os.path.join(data_home, "icons", "hicolor")
        os.makedirs(apps_dir, exist_ok=True)

        art = artwork_path()
        # icons: scalable + png sizes, both names
        scalable_dir = os.path.join(icons_root, "scalable", "apps")
        os.makedirs(scalable_dir, exist_ok=True)
        if art is not None:
            for n in ICON_NAMES:
                _copy(art, os.path.join(scalable_dir, n + ".svg"))
        for size in PNG_SIZES:
            src = ICON_DIR / "hicolor" / f"{size}x{size}" / "apps" / (ICON_NAME_ALIAS + ".png")
            if not src.exists():
                continue
            dst_dir = os.path.join(icons_root, f"{size}x{size}", "apps")
            os.makedirs(dst_dir, exist_ok=True)
            for n in ICON_NAMES:
                _copy(src, os.path.join(dst_dir, n + ".png"))

        # canonical desktop entry with ABSOLUTE Exec that doesn't rely on PATH
        # and uses system python3 (has PyGObject + GTK4 + libadwaita; venv python may not).
        exec_cmd = _exec_command()
        text = _desktop_text(exec_cmd)
        _write(os.path.join(apps_dir, DESKTOP_FILENAME), text)

        _refresh_caches(icons_root, apps_dir)
        return True
    except Exception:
        return False


def _copy(src, dst) -> None:
    try:
        shutil.copyfile(str(src), str(dst))
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_copy", _exc)
def _write(path, text: str) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_write", _exc)
def _system_python() -> str:
    """System python3 with PyGObject/GTK (prefer /usr/bin/python3 over venv)."""
    for c in ("/usr/bin/python3", "/usr/local/bin/python3", shutil.which("python3") or "python3"):
        try:
            if os.path.exists(c):
                return c
        except Exception:
            continue
    return shutil.which("python3") or "python3"


def _desktop_quote(s: str) -> str:
    s = s.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + s + '"'


def _exec_command() -> str:
    """Absolute Exec so GNOME/KDE/Cinnamon/XFCE don't hide the entry (exe must exist).
    Never rely on `package-purger-gui` being on PATH; never use venv python lacking gi."""
    # 1. installed console script in system dirs / PATH
    for d in ("/usr/bin", "/usr/local/bin", *os.environ.get("PATH", "").split(os.pathsep)):
        try:
            cand = os.path.join(d, "package-purger-gui")
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
        except Exception:
            continue
    exe = shutil.which("package-purger-gui")
    if exe:
        return exe
    # 2. repo checkout: force system python3 + bundled script (script prepends repo root)
    repo_script = PROJECT_ROOT / "package-purger-gui"
    try:
        if repo_script.exists():
            return f"{_system_python()} {_desktop_quote(str(repo_script))}"
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_exec_command", _exc)
    # 3. module form with system python3
    return f"{_system_python()} -m package_purger.gui"


def _desktop_text(exec_cmd: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Package Purger\n"
        "Comment=Remove packages and their leftover files\n"
        f"Exec={exec_cmd}\n"
        f"Icon={DESKTOP_ICON}\n"
        "Terminal=false\n"
        "Categories=System;Utility;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={WM_CLASS}\n"
    )


CACHE_REFRESH_TIMEOUT = 15  # seconds (AUD-7)


def _refresh_caches(icons_root: str, apps_dir: str) -> None:
    try:
        exe = shutil.which("gtk-update-icon-cache")
        if exe:
            subprocess.run(
                [exe, "-f", "-t", icons_root],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=CACHE_REFRESH_TIMEOUT,
            )
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_refresh_caches", _exc)
    try:
        exe = shutil.which("update-desktop-database")
        if exe:
            subprocess.run(
                [exe, "-q", apps_dir],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=CACHE_REFRESH_TIMEOUT,
            )
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_refresh_caches", _exc)
    # KDE service cache
    for k in ("kbuildsycoca6", "kbuildsycoca5"):
        try:
            exe = shutil.which(k)
            if exe:
                subprocess.run(
                    [exe],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=CACHE_REFRESH_TIMEOUT,
                )
                break
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_refresh_caches", _exc)


def refresh_desktop_caches(
    icons_root: str | os.PathLike[str] | None = None,
    apps_dir: str | os.PathLike[str] | None = None,
) -> None:
    """Refresh Freedesktop icon and launcher caches; missing tools are skipped."""
    data_home = Path(_xdg_data_home())
    icon_dir = Path(icons_root) if icons_root is not None else data_home / "icons" / "hicolor"
    desktop_dir = Path(apps_dir) if apps_dir is not None else data_home / "applications"
    _refresh_caches(os.fspath(icon_dir), os.fspath(desktop_dir))


def refresh_desktop_caches_main(argv: list[str] | None = None) -> int:
    """Console/package-manager hook for refreshing installed desktop caches."""
    parser = argparse.ArgumentParser(description="Refresh Freedesktop icon and launcher caches.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        metavar="DIR",
        help="shared data directory containing applications/ and icons/hicolor/ "
        "(default: XDG_DATA_HOME or ~/.local/share)",
    )
    args = parser.parse_args(argv)
    data_dir = args.data_dir
    if data_dir is None:
        refresh_desktop_caches()
    else:
        refresh_desktop_caches(
            icons_root=data_dir / "icons" / "hicolor",
            apps_dir=data_dir / "applications",
        )
    return 0


# Linux process name (/proc/<pid>/comm); GNOME System Monitor "Process" shows this.
# `python3` -> `package-purger`. Kernel limit 15 chars; "package-purger" is 14.
PROCESS_NAME = "package-purger"
_PR_SET_NAME = 15


def set_process_name(name: str = PROCESS_NAME) -> bool:
    """Set kernel process name via prctl(PR_SET_NAME) on Linux; no-op elsewhere. Never raises."""
    try:
        import ctypes

        libc = ctypes.CDLL(None)
        prctl = libc.prctl
        prctl.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        prctl.restype = ctypes.c_int
        data = name.encode("utf-8")[:15]
        return prctl(_PR_SET_NAME, data, 0, 0, 0) == 0
    except Exception:
        return False
