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
import shlex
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


def _exec_names(value: str) -> tuple[str, ...]:
    """Extract real executable names from Exec=/TryExec= values.

    Handles ``env VAR=1 /usr/bin/foo``, absolute paths, and Flatpak
    ``flatpak run org.example.App`` forms. Returns lowercase names.
    """
    raw = (value or "").strip()
    if not raw:
        return ()
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    names: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i].strip()
        i += 1
        if not tok:
            continue
        low = tok.lower()
        base = os.path.basename(low.rstrip("/"))
        if base == "env" or low == "/usr/bin/env":
            # Skip env's own flags (`-u NAME`, `-C DIR`, `-i`, VAR=VAL).
            while i < len(tokens):
                nxt = tokens[i].strip()
                if nxt in ("-u", "-C", "-S", "--unset", "--chdir"):
                    i += 2
                    continue
                if nxt.startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", nxt):
                    i += 1
                    continue
                break
            continue
        if tok.startswith("-"):
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            continue
        if base in ("sudo", "pkexec", "doas"):
            continue
        if base in ("flatpak", "flatpak-spawn"):
            # flatpak [options] run [options] <app-id> [args]
            rest = tokens[i:]
            try:
                run_at = rest.index("run")
            except ValueError:
                break
            j = run_at + 1
            while j < len(rest):
                part = rest[j].strip()
                if part in ("--branch", "--arch", "--command", "--env", "--runtime"):
                    j += 2
                    continue
                if part.startswith("-"):
                    j += 1
                    continue
                app_id = part.lower()
                if app_id:
                    names.append(app_id)
                break
            break
        name = base or low
        if name:
            names.append(name)
        break
    return tuple(names)


class DesktopEntry:
    __slots__ = (
        "path",
        "id",
        "stem",
        "icon",
        "name",
        "wm_class",
        "nodisplay",
        "exec_names",
        "try_exec_names",
    )

    def __init__(self, path: Path, data: dict[str, str]):
        self.path = path
        self.id = path.name[: -len(".desktop")].lower() if path.name.lower().endswith(".desktop") else path.name.lower()
        self.stem = path.stem.lower()
        self.icon = _strip_icon(data.get("Icon", ""))
        self.name = data.get("Name", "").strip()
        self.wm_class = data.get("StartupWMClass", "").strip()
        self.nodisplay = data.get("NoDisplay", "").strip().lower() == "true"
        self.exec_names = _exec_names(data.get("Exec", ""))
        self.try_exec_names = _exec_names(data.get("TryExec", ""))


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
    """Drop session caches including package ownership cache (WS-3)."""
    for fn in (
        _desktop_index,
        _owned_desktop,
        _owned_icon_files,
        _desktop_owner,
        _raw_icon_dirs,
        package_icon_candidates,
        appimage_icon_candidates,
    ):
        clear = getattr(fn, "cache_clear", None)
        if callable(clear):
            clear()
    try:
        from . import pkgman

        pkgman.clear_owner_cache()
    except Exception:
        pass
    try:
        from .gui import constants, icons

        for mod in (constants, icons):
            cache = getattr(mod, "_ICON_RESOLVE_CACHE", None)
            if cache is not None:
                cache.clear()
    except (Exception, SystemExit):
        # GUI runtime unavailable (old GTK/Adw floor): no GUI caches to clear.
        pass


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


@lru_cache(maxsize=4096)
def _owned_icon_files(name: str) -> tuple[str, ...]:
    """Icon files installed by the package itself (cached)."""
    try:
        from . import pkgman

        files = pkgman.package_files(name)
    except Exception:
        return ()
    return tuple(f for f in (files or []) if f.lower().endswith(ICON_SUFFIXES))


@lru_cache(maxsize=4096)
def _desktop_owner(path: str) -> str | None:
    """Cached package owner for one .desktop path via pkgman.other_owner."""
    try:
        from . import pkgman

        owner = pkgman.other_owner(path)
        return owner if isinstance(owner, str) and owner.strip() else None
    except Exception:
        return None


# ---------- name matching ----------


def _exact_keys(name: str) -> list[str]:
    low = (name or "").strip().lower()
    return [low] if low else []


def _derived_keys(name: str) -> list[str]:
    low = (name or "").strip().lower()
    if not low:
        return []
    try:
        expanded = {str(v).strip().lower() for v in _expand_names(name)}
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_derived_keys", _exc)
        expanded = set()
    return sorted(k for k in expanded if k and k != low)


def _exec_matches(entry: DesktopEntry, keys: set[str]) -> bool:
    names = set(entry.exec_names) | set(entry.try_exec_names)
    return bool(names & keys)


def _entry_icon_identity(entry: DesktopEntry) -> str:
    return (entry.icon or entry.wm_class or entry.id or entry.stem).strip().lower()


def _new_owned_entries(name: str, entries: list[DesktopEntry]) -> tuple[list[DesktopEntry], set[str]]:
    """Append package-owned .desktop paths not already present in the index."""
    owned_paths: set[str] = set()
    if not name:
        return entries, owned_paths
    seen = {os.path.abspath(str(e.path)) for e in entries}
    for owned in _owned_desktop(name):
        if not owned:
            continue
        ap = os.path.abspath(owned)
        owned_paths.add(ap)
        if ap in seen:
            continue
        p = Path(owned)
        try:
            data = parse_desktop_file(p)
        except Exception:
            data = {}
        entries.append(DesktopEntry(p, data))
        seen.add(ap)
    return entries, owned_paths


def _dead_desktop_icon(
    entry: DesktopEntry,
    exec_keys: set[str],
    exact: set[str],
    derived: set[str],
    owned: bool,
) -> tuple[int, bool] | None:
    """Return (score, owned) when an entry matches; None rejects it."""
    if owned:
        return 100, True
    if entry.nodisplay:
        return None
    exec_names = set(entry.exec_names) | set(entry.try_exec_names)
    if exec_names:
        # User-owned entry: explicit executable evidence must match.
        if not (exec_names & exec_keys):
            return None
    id_low = entry.id.lower()
    stem_low = entry.stem.lower()
    icon_low = entry.icon.lower()
    wm_low = entry.wm_class.lower()
    id_exact = id_low in exact or stem_low in exact
    wm_exact = wm_low in exact
    icon_exact = icon_low in exact
    id_derived = id_low in derived or stem_low in derived
    wm_derived = wm_low in derived
    icon_derived = icon_low in derived
    if not (id_exact or wm_exact or icon_exact or id_derived or wm_derived or icon_derived):
        return None
    exec_evidence = bool(exec_names & exec_keys)
    if id_exact:
        return (90 if exec_evidence else 60), False
    if wm_exact:
        return (80 if exec_evidence else 50), False
    if icon_exact:
        return 40, False
    if id_derived:
        return 20, False
    if wm_derived:
        return 15, False
    if icon_derived:
        return 10, False
    return None


def _entry_matches_keys(entry: DesktopEntry, exact: set[str], derived: set[str]) -> bool:
    keys = exact | derived
    return bool(
        entry.id.lower() in keys
        or entry.stem.lower() in keys
        or entry.icon.lower() in keys
        or entry.wm_class.lower() in keys
    )


def _select_winning_entries(
    entries: list[DesktopEntry],
    exact: list[str],
    derived: list[str],
    aliases: set[str],
    owned_paths: set[str],
    name: str,
) -> tuple[list[DesktopEntry] | None, bool]:
    """Pick highest-scoring entries; None means ambiguous conflicting icons.

    Also returns whether a name/icon collision was rejected (Exec mismatch,
    another owner, NoDisplay, ambiguity); such collisions suppress the bare
    low-confidence theme-name fallback.
    """
    exact_set = set(exact)
    derived_set = set(derived)
    exec_keys = exact_set | derived_set | {a.lower() for a in aliases}
    scored: list[tuple[int, DesktopEntry, bool]] = []
    rejected = False
    for e in entries:
        ap = os.path.abspath(str(e.path))
        owned = ap in owned_paths
        key_hit = _entry_matches_keys(e, exact_set, derived_set) or bool(
            (set(e.exec_names) | set(e.try_exec_names)) & exec_keys
        )
        res = _dead_desktop_icon(e, exec_keys, exact_set, derived_set, owned)
        if res is None:
            if key_hit:
                rejected = True
            continue
        score, is_owned = res
        if not is_owned:
            # Verify ownership only for name/evidence collisions (cached).
            owner = _desktop_owner(ap)
            if owner:
                if owner.strip().lower() != name.strip().lower():
                    if key_hit:
                        rejected = True
                    continue
                score, is_owned = 100, True
        scored.append((score, e, is_owned))
    if not scored:
        return [], rejected
    max_score = max(s for s, _, _ in scored)
    top = [e for s, e, _ in scored if s == max_score]
    # Equal top evidence with conflicting icon identities -> prefer no icon.
    identities = {_entry_icon_identity(e) for e in top}
    if len(top) > 1 and len(identities) > 1:
        return None, True
    return top, rejected


# ---------- public API ----------


@lru_cache(maxsize=8192)
def package_icon_candidates(
    name: str, package_type: str = "", source_path: str = "", include_owned: bool = True
) -> tuple[str, ...]:
    """Ordered icon candidates for a package. Empty tuple -> show nothing. Never raises.

    ``include_owned=False`` skips the package-manager-owned ``.desktop`` file
    lookup (the desktop index scan still verifies collisions via cached owner
    checks and executable evidence).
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
        stem = value
        low = stem.lower()
        for suf in ICON_SUFFIXES:
            if low.endswith(suf):
                stem = stem[: -len(suf)]
                break
        if os.path.isabs(stem):
            abs2 = _abs_icon(stem, base)
            if abs2:
                add(abs2)
            return
        add(stem)
        # Raw file lookup only for an icon explicitly referenced by a desktop
        # entry (WS-3: never a lone package-name raw icon).
        raw = _find_raw_icon_file(stem)
        if raw:
            add(raw)

    # AppImage: probe the file itself first.
    if package_type == "appimage" and source_path:
        for c in appimage_icon_candidates(source_path):
            add(c)

    if name:
        exact = _exact_keys(name)
        derived = _derived_keys(name)
        keys = exact + [k for k in derived if k not in exact]
        entries = list(_desktop_index())
        owned_paths: set[str] = set()
        if include_owned:
            entries, owned_paths = _new_owned_entries(name, entries)
        try:
            from .candidates import known_aliases

            aliases = {a.lower() for a in known_aliases(name)}
        except Exception:
            aliases = set()
        winners, rejected = _select_winning_entries(entries, exact, derived, aliases, owned_paths, name)
        if winners is None:
            # Conflicting equal-evidence entries: show no icon.
            return tuple(out)
        for e in winners:
            add_icon_value(e.icon, e.path.parent)
            if e.wm_class:
                add(e.wm_class)
            add(e.id)
            add(e.stem)
        if include_owned:
            # Package-owned raw icon files are acceptable only when name-matched
            # exactly; derived (prefix-stripped) variants never select raw icons.
            allowed = set(exact)
            for icon_path in _owned_icon_files(name):
                stem = Path(icon_path).stem.lower()
                if stem in allowed:
                    add(icon_path)
        # Low-priority bare theme names (score 10). No raw file lookup here.
        # Suppress when a name collision was rejected (wrong game/generic icon).
        if not winners and not owned_paths and not rejected:
            for k in keys:
                add(k)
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
    # Same evidence/scoring rules as package icon matching (WS-3).
    exact_keys = {p.name.lower(), p.stem.lower()}
    for s in alt_stems:
        if s:
            exact_keys.add(s.lower())
    matched_appimage: list[tuple[int, DesktopEntry]] = []
    for d in desktop_app_dirs():
        try:
            for desktop_path in Path(d).glob("*.desktop"):
                entry = DesktopEntry(desktop_path, parse_desktop_file(desktop_path))
                if entry.nodisplay:
                    continue
                exec_names = set(entry.exec_names) | set(entry.try_exec_names)
                if exec_names and not (exec_names & exact_keys):
                    continue
                id_low = entry.id.lower()
                stem_low = entry.stem.lower()
                wm_low = entry.wm_class.lower()
                icon_low = entry.icon.lower()
                id_exact = id_low in exact_keys or stem_low in exact_keys
                wm_exact = wm_low in exact_keys
                icon_exact = icon_low in exact_keys
                if not (id_exact or wm_exact or icon_exact):
                    continue
                exec_evidence = bool(exec_names & exact_keys)
                if id_exact:
                    score = 90 if exec_evidence else 60
                elif wm_exact:
                    score = 80 if exec_evidence else 50
                else:
                    score = 40
                matched_appimage.append((score, entry))
        except OSError:
            continue
    ambiguous = False
    if matched_appimage:
        top_score = max(sc for sc, _ in matched_appimage)
        top_entries = [e for sc, e in matched_appimage if sc == top_score]
        identities = {_entry_icon_identity(e) for e in top_entries}
        if len(top_entries) > 1 and len(identities) > 1:
            ambiguous = True
        else:
            for entry in top_entries[:1]:
                icon = entry.icon
                if icon:
                    add_icon = _abs_icon(icon, entry.path.parent)
                    if add_icon:
                        add(add_icon)
                    else:
                        add(icon)
                if entry.wm_class:
                    add(entry.wm_class.lower())
                add(entry.id)

    # 3. embedded .DirIcon / root icon inside the squashfs (needs unsquashfs)
    extracted = _extract_appimage_icon(p)
    if extracted:
        add(extracted)

    # 4. theme name from stem (suppressed on an ambiguous desktop collision)
    if not ambiguous:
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
