"""Per-package application icon discovery (best-effort, never raises).

Resolves a package / AppImage to an icon *name* (XDG icon theme) or an
absolute icon *file path*. No GTK dependency: returns ordered candidate
strings; the GUI layer resolves them against ``Gtk.IconTheme``.

Sources, in priority order:
1. Explicit package-owned ``.desktop`` files (``Icon=`` / ``StartupWMClass=``).
2. ``.desktop`` files in standard application dirs matched by desktop-id,
   file stem, ``Icon=`` value, ``StartupWMClass=``, or package name
   (Flatpak app-id == package name; prefix-stripped variants included).
3. Flatpak exported icons dirs (theme-level names, resolved GUI-side).
4. AppImage sibling icons (``<stem>.png/.svg/.xpm``), ``.DirIcon`` extracted
   via ``unsquashfs`` when available, matching ``.desktop`` in user apps dir.
5. ``/usr/share/pixmaps`` + icon-dir scan for ``<name>.png/.svg/.xpm``.

When nothing is found, returns ``[]`` -> caller shows nothing.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from .candidates import expand as _expand_names
from .log_setup import get_logger
from .icons import system_desktop_dirs, system_icon_dirs

ICON_SUFFIXES = (".png", ".svg", ".xpm", ".svgz")

# Flatpak-exported application dirs + icons (system + user installations).
FLATPAK_EXPORT_APPS = (
    "/var/lib/flatpak/exports/share/applications",
    os.path.join(os.path.expanduser("~"), ".local", "share", "flatpak", "exports", "share", "applications"),
)
FLATPAK_EXPORT_ICONS = (
    "/var/lib/flatpak/exports/share/icons",
    os.path.join(os.path.expanduser("~"), ".local", "share", "flatpak", "exports", "share", "icons"),
)

# Extra raw icon dirs beyond icon-theme dirs.
EXTRA_ICON_DIRS = (
    "/usr/share/pixmaps",
    "/usr/local/share/pixmaps",
    os.path.join(os.path.expanduser("~"), ".local", "share", "pixmaps"),
    *FLATPAK_EXPORT_ICONS,
)


# ---------- .desktop parsing ----------


def parse_desktop_file(path: Path) -> dict[str, str]:
    """Parse the [Desktop Entry] group; key -> value. Never raises."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return out
    in_entry = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            in_entry = s == "[Desktop Entry]"
            continue
        if not in_entry or not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if key in out:
            continue
        out[key] = val.strip()
    return out


def _strip_icon(value: str) -> str:
    v = value.strip().strip('"').strip("'")
    return v


class DesktopEntry:
    __slots__ = ("path", "id", "stem", "icon", "name", "wm_class", "nodisplay")

    def __init__(self, path: Path, data: dict[str, str]):
        self.path = path
        self.id = path.name[: -len(".desktop")].lower()
        self.stem = path.stem.lower()
        self.icon = _strip_icon(data.get("Icon", ""))
        self.name = data.get("Name", "").strip()
        self.wm_class = data.get("StartupWMClass", "").strip()
        self.nodisplay = data.get("NoDisplay", "").strip().lower() == "true"


def desktop_app_dirs() -> list[str]:
    """Application dirs to scan (XDG + Flatpak exports + user)."""
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs = [os.path.join(home, "applications"), *system_desktop_dirs(), *FLATPAK_EXPORT_APPS]
    seen: set[str] = set()
    out: list[str] = []
    for d in dirs:
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


@lru_cache(maxsize=1)
def _desktop_index() -> tuple[DesktopEntry, ...]:
    entries: list[DesktopEntry] = []
    for d in desktop_app_dirs():
        try:
            children = sorted(Path(d).glob("*.desktop"))
        except OSError:
            continue
        for p in children:
            try:
                if not p.is_file():
                    continue
            except OSError:
                continue
            entries.append(DesktopEntry(p, parse_desktop_file(p)))
    return tuple(entries)


def reset_icon_caches() -> None:
    """Drop session caches (tests; rescan after installs)."""
    for fn in (_desktop_index, _owned_desktop, _raw_icon_dirs, package_icon_candidates, appimage_icon_candidates):
        clear = getattr(fn, "cache_clear", None)
        if callable(clear):
            clear()


# ---------- raw icon file search ----------


@lru_cache(maxsize=1)
def _raw_icon_dirs() -> tuple[str, ...]:
    dirs: list[str] = [*EXTRA_ICON_DIRS]
    for base in system_icon_dirs():
        dirs.append(base)
        # scalable + size dirs + pixmaps inside theme
        try:
            for sub in ("scalable", "apps", "48x48", "64x64", "32x32", "256x256"):
                p = os.path.join(base, sub)
                if os.path.isdir(p):
                    dirs.append(p)
                    dirs.append(os.path.join(p, "apps"))
        except OSError:
            pass
    seen: set[str] = set()
    out: list[str] = []
    for d in dirs:
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return tuple(out)


def _find_raw_icon_file(name: str) -> str | None:
    """Find a raw icon file named ``name`` (no ext) in known icon dirs. Never raises."""
    if not name or os.path.sep in name:
        return None
    low = name.lower()
    for d in _raw_icon_dirs():
        for suf in ICON_SUFFIXES:
            cand = os.path.join(d, name + suf)
            try:
                if os.path.isfile(cand):
                    return cand
            except OSError:
                continue
        # case-insensitive fallback scan (small dirs only)
        try:
            for child in os.listdir(d):
                stem, ext = os.path.splitext(child)
                if stem.lower() == low and ext.lower() in ICON_SUFFIXES:
                    p = os.path.join(d, child)
                    if os.path.isfile(p):
                        return p
        except OSError:
            continue
    return None


def _abs_icon(value: str, base: Path | None = None) -> str | None:
    """Resolve an Icon= value to an existing absolute file path, if any."""
    if not value:
        return None
    v = _strip_icon(value)
    if not v:
        return None
    p = Path(v)
    if p.is_absolute():
        try:
            if p.is_file():
                return str(p)
        except OSError:
            return None
        # Icon= may omit extension
        if p.suffix.lower() not in ICON_SUFFIXES:
            for suf in ICON_SUFFIXES:
                try:
                    if Path(str(p) + suf).is_file():
                        return str(p) + suf
                except OSError:
                    continue
        return None
    if base is not None:
        # relative to the .desktop file dir
        cand = base / v
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            pass
        if cand.suffix.lower() not in ICON_SUFFIXES:
            for suf in ICON_SUFFIXES:
                try:
                    if Path(str(cand) + suf).is_file():
                        return str(cand) + suf
                except OSError:
                    continue
    return None


# ---------- package-owned .desktop ----------


@lru_cache(maxsize=4096)
def _owned_desktop(name: str) -> tuple[str, ...]:
    """Package-owned .desktop files (via package manager). Best-effort; cached."""
    try:
        from . import pkgman

        files = pkgman.package_files(name)
    except Exception:
        return ()
    out = [f for f in (files or []) if f.endswith(".desktop")]
    return tuple(out)


# ---------- name matching ----------


def _name_variants(name: str, package_type: str) -> list[str]:
    """Ordered lowercase match keys for a package name."""
    keys: list[str] = []
    seen: set[str] = set()

    def add(v: str):
        v = (v or "").strip().lower()
        if v and v not in seen:
            seen.add(v)
            keys.append(v)

    add(name)
    try:
        for v in sorted(_expand_names(name)):
            add(v)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "add", _exc)
    if package_type == "flatpak":
        add(name.lower())
    return keys


# ---------- public API ----------


@lru_cache(maxsize=8192)
def package_icon_candidates(
    name: str, package_type: str = "", source_path: str = "", include_owned: bool = True
) -> tuple[str, ...]:
    """Ordered icon candidates for a package. Empty tuple -> show nothing. Never raises.

    ``include_owned=False`` skips the package-manager-owned ``.desktop`` lookup
    (avoids blocking subprocess calls on huge lists; the desktop index scan
    already covers installed apps).
    """
    try:
        return _package_icon_candidates(name, package_type, source_path, include_owned)
    except Exception:
        return ()


def _package_icon_candidates(
    name: str, package_type: str, source_path: str, include_owned: bool = True
) -> tuple[str, ...]:
    name = (name or "").strip()
    package_type = (package_type or "").strip().lower()
    out: list[str] = []
    seen: set[str] = set()

    def add(v: str | None):
        if not v:
            return
        v = v.strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)

    def add_icon_value(value: str, base: Path | None = None):
        if not value:
            return
        abs_path = _abs_icon(value, base)
        if abs_path:
            add(abs_path)
            return
        # icon name (no extension) or name with extension -> strip ext for theme
        stem = value
        low = stem.lower()
        for suf in ICON_SUFFIXES:
            if low.endswith(suf):
                stem = stem[: -len(suf)]
                break
        # absolute-without-extension case
        if os.path.isabs(stem):
            abs2 = _abs_icon(stem, base)
            if abs2:
                add(abs2)
            return
        add(stem)
        # raw file lookup
        raw = _find_raw_icon_file(stem)
        if raw:
            add(raw)

    # AppImage: probe the file itself first.
    if package_type == "appimage" and source_path:
        for c in appimage_icon_candidates(source_path):
            add(c)

    if name:
        keys = _name_variants(name, package_type)
        key_set = set(keys)
        entries = _desktop_index()

        def _is_match(e) -> bool:
            return (
                e.id in key_set
                or e.stem in key_set
                or (e.icon.lower() in key_set if e.icon else False)
                or (e.wm_class.lower() in key_set if e.wm_class else False)
            )

        matched = [e for e in entries if _is_match(e)]

        # 1. package-owned .desktop files (only when the app-dir scan found nothing;
        # never for pure library packages; skippable for huge lists)
        if include_owned and not matched:
            for owned in _owned_desktop(name):
                p = Path(owned)
                data = parse_desktop_file(p)
                icon = _strip_icon(data.get("Icon", ""))
                add_icon_value(icon, p.parent)
                wm = data.get("StartupWMClass", "").strip()
                if wm:
                    add(wm)

        # 2. scan index, match desktop id / stem / Icon / StartupWMClass / Name
        for e in matched:
            add_icon_value(e.icon, e.path.parent)
            if e.wm_class:
                add(e.wm_class)
            add(e.id)
            add(e.stem)

        # 3. bare name + variants as theme names
        for k in keys:
            add(k)
            raw = _find_raw_icon_file(k)
            if raw:
                add(raw)

    return tuple(out)


@lru_cache(maxsize=4096)
def appimage_icon_candidates(source_path: str) -> tuple[str, ...]:
    """Ordered icon candidates for an AppImage file. Never raises."""
    try:
        return tuple(_appimage_icon_candidates(Path(source_path)))
    except Exception:
        return ()


def _appimage_icon_candidates(p: Path) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()

    def add(v):
        if v and v not in seen:
            seen.add(v)
            out.append(v)

    try:
        if not p.exists():
            return out
    except OSError:
        return out

    parent = p.parent
    stem = p.stem
    # strip trailing version-ish bits for sibling matching, e.g. Foo-1.2.AppImage -> Foo
    alt_stems = [stem, re.sub(r"[-_. ]?\d+(\.\d+)*$", "", stem)]

    # 1. sibling icon files
    for s in alt_stems:
        if not s:
            continue
        for suf in ICON_SUFFIXES:
            cand = parent / (s + suf)
            try:
                if cand.is_file():
                    add(str(cand))
            except OSError:
                continue

    # 2. matching .desktop in user/system apps dirs (appimaged-style integration)
    for d in desktop_app_dirs():
        try:
            for desktop in Path(d).glob("*.desktop"):
                data = parse_desktop_file(desktop)
                exec_val = data.get("Exec", "")
                icon = _strip_icon(data.get("Icon", ""))
                hay = " ".join([desktop.stem, icon, exec_val, data.get("StartupWMClass", "")]).lower()
                if stem.lower() in hay or (p.name.lower() in hay):
                    add_icon = _abs_icon(icon, desktop.parent)
                    if add_icon:
                        add(add_icon)
                    elif icon:
                        add(icon)
        except OSError:
            continue

    # 3. embedded .DirIcon / root icon inside the squashfs (needs unsquashfs)
    extracted = _extract_appimage_icon(p)
    if extracted:
        add(extracted)

    # 4. theme name from stem
    for s in alt_stems:
        if s:
            add(s.lower())

    return out


def _extract_appimage_icon(p: Path) -> str | None:
    """Best-effort extract embedded icon from AppImage type-2 squashfs. Never raises.

    Order: ``.DirIcon`` (follow symlink member), then any root-level icon file.
    Result cached under a temp cache dir.
    """
    try:
        tool = shutil.which("unsquashfs")
        if not tool:
            return None
        offset = _appimage_squashfs_offset(p, tool)
        if offset is None:
            return None
        cache_dir = Path(tempfile.gettempdir()) / "package-purger-icons"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_key = re.sub(r"[^A-Za-z0-9._-]", "_", p.name)
        try:
            cache_key += f"-{p.stat().st_mtime_ns}"
        except OSError:
            pass
        dest_base = cache_dir / cache_key

        with tempfile.TemporaryDirectory(dir=str(cache_dir)) as tmp:
            out_dir = Path(tmp) / "x"

            def _extract(member: str) -> Path | None:
                member = member.lstrip("/")
                if member.startswith("squashfs-root/"):
                    member = member[len("squashfs-root/") :]
                subprocess.run(
                    [tool, "-o", str(offset), "-no-progress", "-f", "-d", str(out_dir), str(p), member],
                    check=False,
                    capture_output=True,
                    timeout=20,
                )
                cand = out_dir / member
                try:
                    if cand.exists() or cand.is_symlink():
                        return cand
                except OSError:
                    return None
                return None

            def _materialize(cand: Path, depth: int = 0) -> str | None:
                try:
                    if depth > 3:
                        return None
                    if cand.is_symlink():
                        link = os.readlink(cand)
                        # symlink target is a member path inside the archive;
                        # relative targets resolve against the symlink's directory.
                        if link.startswith("/"):
                            rel = link.lstrip("/")
                        else:
                            rel = os.path.normpath(os.path.join(os.path.dirname(str(cand.relative_to(out_dir))), link))
                        target = _extract(rel)
                        if target is None:
                            return None
                        return _materialize(target, depth + 1)
                    if cand.is_file():
                        suf = cand.suffix.lower() or ".png"
                        dest = dest_base.with_suffix(dest_base.suffix + suf)
                        shutil.copyfile(str(cand), str(dest))
                        return str(dest)
                except OSError:
                    return None
                return None

            # 1. .DirIcon
            d = _extract(".DirIcon")
            if d is not None:
                r = _materialize(d)
                if r:
                    return r

            # 2. any root-level icon member
            cp = subprocess.run(
                [tool, "-o", str(offset), "-no-progress", "-ll", str(p)],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
            root_icons = []
            for ln in (cp.stdout or "").splitlines():
                parts = ln.split()
                if len(parts) < 2:
                    continue
                path = parts[-1]
                if " -> " in ln:
                    path = ln.split(" -> ", 1)[0].split()[-1]
                name = path.rsplit("/", 1)[-1]
                depth = path.count("/")
                if depth <= 1 and name.lower().endswith(ICON_SUFFIXES):
                    root_icons.append(name)
            for member in sorted(set(root_icons))[:4]:
                cand = _extract(member)
                if cand is not None:
                    r = _materialize(cand)
                    if r:
                        return r
        return None
    except Exception:
        return None


def _appimage_squashfs_offset(p: Path, tool: str | None = None) -> int | None:
    """Locate embedded squashfs offset in an AppImage. Never raises.

    Finds all ``hsqs`` magic occurrences; when ``tool`` (unsquashfs) is given,
    validates each candidate by attempting a listing; returns first working.
    """
    try:
        # stream in chunks; don't read the entire AppImage into memory.
        magic = b"hsqs"
        idxs: list[int] = []
        with p.open("rb") as f:
            overlap = len(magic) - 1
            prev = b""
            offset = 0
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                hay = prev + chunk
                i = hay.find(magic)
                while i != -1:
                    idxs.append(offset - len(prev) + i)
                    i = hay.find(magic, i + 1)
                prev = hay[-overlap:] if overlap else b""
                offset += len(chunk)
        if not idxs:
            return None
        if not tool:
            return idxs[0]
        for idx in idxs[:8]:
            try:
                cp = subprocess.run(
                    [tool, "-o", str(idx), "-no-progress", "-ll", str(p)], check=False, capture_output=True, timeout=15
                )
                if cp.returncode == 0:
                    return idx
            except Exception:
                continue
        return None
    except OSError:
        return None
