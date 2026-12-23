"""Allowed filesystem roots and safety helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path

SYSTEM_ROOTS = (
    "/etc",
    "/var/lib",
    "/var/cache",
    "/opt",
    "/usr/share",
    "/usr/lib",
    "/usr/lib64",
    "/usr/libexec",
    "/lib64",
    "/etc/systemd/system",
    "/etc/tmpfiles.d",
    "/etc/sysctl.d",
    "/etc/modules-load.d",
)


def invoking_home() -> Path:
    """Home directory of the user who invoked the process.

    Under ``sudo`` ``Path.home()`` resolves to ``/root`` (sudo resets ``HOME``).
    That would leave the invoking user's files outside the allowed roots, so
    resolve the real home from ``SUDO_UID`` instead.
    """
    if os.geteuid() == 0:
        raw = os.environ.get("SUDO_UID", "").strip()
        if raw:
            try:
                import pwd

                return Path(pwd.getpwuid(int(raw)).pw_dir)
            except (KeyError, ValueError, ImportError):
                pass
    try:
        return Path.home()
    except RuntimeError:
        return Path("/root")


def user_roots() -> list[Path]:
    home = invoking_home()
    roots = [home / ".config", home / ".local" / "share", home / ".local" / "state", home / ".cache", home / ".var"]
    return list(roots)


def system_roots() -> list[Path]:
    return [Path(p) for p in SYSTEM_ROOTS]


def all_roots(include_system: bool = True) -> list[Path]:
    roots = user_roots()
    if include_system:
        roots += system_roots()
    return roots


PROTECTED_ROOTS = (
    Path("/"),
    Path("/home"),
    Path("/root"),
    Path("/etc"),
    Path("/var"),
    Path("/var/lib"),
    Path("/var/cache"),
    Path("/opt"),
    Path("/usr"),
    Path("/usr/lib"),
    Path("/usr/share"),
    Path("/tmp"),
    Path("/boot"),
)

# Subtrees that must survive even when a matching leftover is found.
PROTECTED_SUBTREES = (
    Path("/etc/pacman.d"),
    Path("/etc/pam.d"),
    Path("/etc/ssh"),
    Path("/etc/ssl"),
    Path("/etc/systemd"),
    Path("/var/lib/pacman"),
    Path("/var/lib/dpkg"),
    Path("/var/lib/rpm"),
    Path("/var/lib/dnf"),
    Path("/var/lib/zypp"),
    Path("/var/lib/apt"),
    Path("/var/lib/apk"),
    Path("/var/cache/dnf"),
    Path("/var/cache/zypp"),
    Path("/var/cache/apt"),
    Path("/var/cache/apk"),
    Path("/var/cache/pacman"),
    Path("/var/cache/pacman/pkg"),
    Path("/var/cache/pacman/sync"),
    Path("/var/lib/flatpak"),
    Path("/etc/flatpak"),
    Path("/usr/share/flatpak"),
    Path("/usr/lib/pacman"),
    Path("/usr/lib/systemd"),
    Path("/usr/share/glib-2.0"),
)


SYSTEMD_DIR = Path("/etc/systemd")
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")

# systemd unit file suffixes eligible for orphaned-unit cleanup.
SYSTEMD_UNIT_SUFFIXES = (
    ".service",
    ".socket",
    ".device",
    ".mount",
    ".automount",
    ".swap",
    ".target",
    ".path",
    ".timer",
    ".slice",
    ".scope",
)

# When True (Settings -> Safety -> Relax systemd unit cleanup), `/etc/systemd`
# subtree protection is narrowed so orphaned unit files inside
# `/etc/systemd/system` can be purged; systemd roots + enabling/masking
# structure (`*.wants`, `*.requires`, `*.masked`) + drop-in `*.d` stay protected.
_relax_systemd_units: bool = False


def set_relax_systemd_units(enabled: bool) -> None:
    """Enable/disable narrowed `/etc/systemd` protection."""
    global _relax_systemd_units
    _relax_systemd_units = bool(enabled)


def relax_systemd_units() -> bool:
    return _relax_systemd_units


def _systemd_blocked(p: Path) -> bool:
    """Explicit `/etc/systemd` protection when systemd relaxation is enabled."""
    if p == SYSTEMD_DIR or p == SYSTEMD_SYSTEM_DIR:
        return True
    try:
        rel = p.relative_to(SYSTEMD_DIR)
    except ValueError:
        return False
    parts = rel.parts
    if not parts:
        return True
    if parts[0] != "system":
        return True  # /etc/systemd root files, user, *.conf.d, etc.
    inside = parts[1:]
    if not inside:
        return True  # /etc/systemd/system itself
    for seg in inside:
        if seg.endswith((".wants", ".requires", ".masked")) or seg.endswith(".d"):
            return True
    # Only top-level unit files inside `/etc/systemd/system` are releasable.
    if len(inside) == 1 and inside[0].endswith(SYSTEMD_UNIT_SUFFIXES):
        return False
    return True


# User-added protected paths (Settings -> Safety -> Your protected paths).
# Paths are stored resolved; a protected path also protects everything inside it.
_extra_protected_paths: set[Path] = set()


def set_extra_protected_paths(values) -> None:
    """Replace the user-added protected paths.

    Accepts an iterable of strings or Paths; empty entries are skipped,
    ``~`` is expanded, and each path is resolved without requiring it to exist.
    """
    global _extra_protected_paths
    cleaned: set[Path] = set()
    for value in values or []:
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        try:
            p = Path(text).expanduser()
        except (OSError, RuntimeError):
            continue
        try:
            p = p.resolve(strict=False)
        except OSError:
            pass
        cleaned.add(p)
    _extra_protected_paths = cleaned


def extra_protected_paths() -> list[Path]:
    """Return the current user-added protected paths, sorted for display."""
    return sorted(_extra_protected_paths, key=str)


def protected_set(home: Path | None = None) -> set[Path]:
    """Phase 3: hoisted protected-roots set (+ home)."""
    if home is None:
        try:
            home = invoking_home().resolve(strict=False)
        except OSError:
            home = invoking_home()
    protected = set(PROTECTED_ROOTS) | {home}
    protected.add(home / ".var" / "app")
    protected.add(home / ".local" / "share" / "flatpak")
    return protected


def is_protected(path: Path, *, home: Path | None = None, protected: set[Path] | None = None) -> bool:
    """Return True when *path* must never be deleted.

    Protects the system roots, the user's home directory, ancestors of those
    roots, direct children of /etc, and a small set of critical subtrees.
    Phase 3: optional hoisted `home`/`protected`.
    """
    try:
        p = Path(path).resolve(strict=False)
    except OSError:
        p = Path(path)
    if home is None:
        try:
            home = invoking_home().resolve(strict=False)
        except OSError:
            home = invoking_home()
    if protected is None:
        protected = set(PROTECTED_ROOTS) | {home}
    # Protect Flatpak app-data root itself; name-matched `~/.var/app/<app-id>`
    # children remain eligible for cleanup after `flatpak uninstall`.
    protected.add(home / ".var" / "app")
    protected.add(home / ".local" / "share" / "flatpak")
    # User-added protected paths (Settings -> Safety) are always honored.
    user_paths = set(_extra_protected_paths)
    protected = protected | user_paths
    if p in protected:
        return True
    # Refuse deleting an ancestor of a protected root (for example /home).
    for root in protected:
        if p in root.parents:
            return True
    # System configuration directories are high risk; keep them.
    if p.parent == Path("/etc"):
        return True
    protected_subtrees = set(PROTECTED_SUBTREES) | {home / ".local" / "share" / "flatpak"} | user_paths
    if _relax_systemd_units:
        protected_subtrees.discard(SYSTEMD_DIR)
        if _systemd_blocked(p):
            return True
    for sub in protected_subtrees:
        if p == sub or sub in p.parents:
            return True
    return False


def is_within_allowed(path: Path, roots: list[Path]) -> bool:
    # Symlinks are resolved to their targets; a link outside the allowed roots
    # that points inside one is allowed, but deletion removes the link itself.
    try:
        rp = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            rr = root.resolve()
        except OSError:
            continue
        if rp == rr:
            return False  # never delete a root itself
        try:
            rp.relative_to(rr)
            return True
        except ValueError:
            continue
    return False


def is_direct_child(path: Path, roots: list[Path]) -> bool:
    try:
        rp = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            rr = root.resolve()
        except OSError:
            continue
        if rp.parent == rr:
            return True
    return False


SIZE_WALK_LIMIT = 200_000


def estimate_size(path: Path) -> tuple[int, bool]:
    """Return (bytes, complete) for *path* without following symlinks.

    Permission errors are ignored. The walk stops after ``SIZE_WALK_LIMIT``
    entries; ``complete`` is False when the limit was reached.
    """
    p = Path(path)
    try:
        st = p.lstat()
    except OSError:
        return 0, True
    if stat.S_ISLNK(st.st_mode):
        return 0, True
    if not stat.S_ISDIR(st.st_mode):
        return st.st_size, True
    total = 0
    seen = 0
    stack = [p]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    seen += 1
                    if seen > SIZE_WALK_LIMIT:
                        return total, False
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total, True


def format_size(num: int) -> str:
    value = float(max(num, 0))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{int(value)} B"


def size_label(path: Path) -> str:
    size, complete = estimate_size(path)
    suffix = "" if complete else "+"
    return f"{format_size(size)}{suffix}"


def is_user_root(path: Path) -> bool:
    try:
        rp = Path(path).resolve()
        home = invoking_home().resolve()
    except OSError:
        return False
    try:
        rp.relative_to(home)
        return True
    except ValueError:
        return False
