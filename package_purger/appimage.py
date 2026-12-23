"""AppImage detection and purge helpers."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import paths
from .log_setup import get_logger, log_error

_LOGGER = get_logger("appimage")

_SKIPPED_DIRS = {".venv", ".cache", "node_modules", ".gradle", "bower_components", "__pycache__"}


def _under_root(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except (OSError, ValueError):
        return False


def _scan_dir(path: Path) -> bool:
    """Return True when a second-level scan may descend into *path* (AUD-14)."""
    if path.is_symlink() or not path.is_dir():
        return False
    name = path.name
    return not name.startswith(".") and name not in _SKIPPED_DIRS


def search_roots() -> list[Path]:
    """Return AppImage search roots resolved lazily from invoking home.

    Uses ``paths.invoking_home()`` so that under ``sudo`` the roots point at
    the real user's home directory instead of ``/root``.  XDG directories are
    included; when running under ``sudo`` an inherited XDG path under ``/root``
    is ignored in favor of the invoking user's data directory.
    """
    home = paths.invoking_home()
    roots: list[Path] = [home]
    for sub in ("Applications", "Downloads", "AppImages", ".local/bin"):
        roots.append(home / sub)
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    data_home = Path(xdg).expanduser() if xdg else home / ".local" / "share"
    if home != Path("/root") and _under_root(data_home, Path("/root")):
        data_home = home / ".local" / "share"
    roots.append(data_home)
    # Fixed system roots that are always valid.
    roots += [Path("/opt"), Path("/usr/local/bin")]
    deduped: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(root)
    return deduped


def _name_matches(query: str, stem: str, cname: str) -> bool:
    """Match AppImage names without arbitrary substring false positives."""
    if query == stem or query == cname:
        return True
    if len(query) < 3:
        return False
    if stem.startswith(query) and len(query) >= 4:
        return True
    return False


def is_appimage_file(path) -> bool:
    p = Path(path)
    if not p.is_file() or not os.access(p, os.X_OK):
        return False
    name = p.name.lower()
    # Phase 3: `.appimage` short-circuit; no 1 MiB scan.
    if name.endswith(".appimage"):
        return True
    try:
        with p.open("rb") as f:
            header = f.read(16)
        # AppImage type-2 magic `AI\x02` at offset 8; type-1 `0x4149 0x01`.
        if len(header) >= 11 and header[8:11] == b"AI\x02":
            return True
        if len(header) >= 10 and header[8:10] == b"AI" and header[10:11] == b"\x01":
            return True
        return b"AppImage" in header
    except OSError:
        return False


def find_appimages(name) -> list[Path]:
    out: set[Path] = set()
    query = str(name).lower()
    p = Path(name)
    # Only short-circuit a real AppImage path; a same-named plain file (e.g. repo
    # wrapper `package-purger`, or a name match in CWD) must NOT bypass is_appimage_file.
    if p.exists() and p.is_file() and is_appimage_file(p):
        out.add(p)
        return sorted(out)

    for root in search_roots():
        if not root.exists() or not root.is_dir():
            continue
        try:
            children = list(root.iterdir())  # Phase 3: single iterdir
            for child in children:
                if child.is_symlink():
                    continue
                if child.is_file() and is_appimage_file(child):
                    cname = child.name.lower()
                    stem = cname[: -len(".appimage")] if cname.endswith(".appimage") else cname
                    if _name_matches(query, stem, cname):
                        out.add(child)
            for child in children:
                if _scan_dir(child):
                    try:
                        for grand in child.iterdir():
                            if grand.is_symlink():
                                continue
                            if grand.is_file() and is_appimage_file(grand):
                                cname = grand.name.lower()
                                stem = cname[: -len(".appimage")] if cname.endswith(".appimage") else cname
                                if _name_matches(query, stem, cname):
                                    out.add(grand)
                    except OSError:
                        pass
        except OSError:
            pass
    return sorted(out)


def _home_fuzzy_allowed(variants, name) -> bool:
    for v in variants:
        if len(v) < 4:
            continue
        if name == v:
            return True
        if not name.startswith(v):
            continue
        rest = name[len(v) :]
        if rest and rest[0] in ("-", "_", "."):
            return True
    return False


def find_candidates(name, deep: bool = False) -> list[Path]:
    candidates: set[Path] = set()
    variants = {name.lower(), name.lower().replace(" ", "-"), name.lower().replace(" ", "_")}
    for p in find_appimages(name):
        candidates.add(p)
        for suf in (".home", ".config"):
            side = Path(str(p) + suf)
            if side.exists():
                candidates.add(side)

    home = paths.invoking_home()
    home_roots = [
        home / ".config",
        home / ".local",
        home / ".cache",
        home / ".var",
        home / ".var" / "app",
    ]
    for root in home_roots:
        if not root.exists() or not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                cname = child.name.lower()
                if cname in variants or _home_fuzzy_allowed(variants, cname):
                    candidates.add(child)
        except OSError:
            pass

    try:
        for child in home.iterdir():
            if not child.name.startswith("."):
                continue
            cname = child.name.lower().lstrip(".")
            if cname in variants:
                candidates.add(child)
    except OSError:
        pass

    for d in (home / ".local/bin", Path("/usr/local/bin")):
        if not d.exists():
            continue
        try:
            for child in d.iterdir():
                cname = child.name.lower()
                if cname in variants or cname == name.lower():
                    candidates.add(child)
        except OSError:
            pass

    for d in (home / ".local/share/applications", Path("/usr/share/applications")):
        if not d.exists():
            continue
        try:
            for child in d.iterdir():
                cname = child.name.lower()
                if cname in variants or any(cname.startswith(v + ".") for v in variants):
                    candidates.add(child)
        except OSError:
            pass

    if deep:
        tokens = [v for v in variants if len(v) >= 4]
        for root in home_roots:
            if not root.exists():
                continue
            stack = [(root, 0)]
            while stack and len(candidates) < 100:
                cur, depth = stack.pop()
                if depth > 3:
                    continue
                try:
                    for child in cur.iterdir():
                        if not _scan_dir(child) or child.name in {"target", "dist"}:
                            continue
                        cname = child.name.lower()
                        if cname in variants or _home_fuzzy_allowed(set(tokens), cname):
                            candidates.add(child)
                            continue
                        stack.append((child, depth + 1))
                except OSError:
                    pass

    out = []
    for c in candidates:
        if _protected(c):
            continue
        if not _allowed_appimage_path(c):
            continue
        if not c.exists() and not c.is_symlink():
            continue
        out.append(c)
    out.sort(key=lambda x: str(x))
    return out


def scan_all_appimages(should_stop=None) -> list[Path]:
    out: set[Path] = set()
    for root in search_roots():
        if should_stop is not None and should_stop():
            break
        if not root.exists() or not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                if should_stop is not None and should_stop():
                    break
                if child.is_symlink():
                    continue
                if child.is_file() and is_appimage_file(child):
                    out.add(child)
                elif _scan_dir(child):
                    try:
                        for grand in child.iterdir():
                            if should_stop is not None and should_stop():
                                break
                            if grand.is_file() and not grand.is_symlink() and is_appimage_file(grand):
                                out.add(grand)
                    except OSError:
                        pass
        except OSError:
            pass
    return sorted(out)


def _allowed_appimage_path(path) -> bool:
    try:
        p = Path(path).resolve(strict=False)
    except Exception:
        p = Path(path)
    # AppImages and their sidecars may live in the configured search roots.
    # Only check search roots; delete_path already validates with is_within_allowed.
    roots = list(search_roots())
    for root in roots:
        try:
            rr = root.resolve(strict=False)
        except Exception:
            rr = root
        if p == rr:
            return False
        try:
            p.relative_to(rr)
            return True
        except ValueError:
            continue
    return False


def _protected(path) -> bool:
    try:
        p = Path(path).resolve(strict=False)
    except Exception:
        p = Path(path)
    # C12: protect roots themselves + system-protected paths, but NOT shallow
    # children such as /opt/Foo.AppImage (`/opt` is an AppImage search root).
    protected = {
        Path("/"),
        Path("/home"),
        Path("/root"),
        Path("/etc"),
        Path("/var"),
        Path("/opt"),
        Path("/usr"),
        Path("/tmp"),
        Path("/boot"),
        paths.invoking_home(),
    }
    if p in protected:
        return True
    # delegate full protection (etc-direct-child, protected subtrees, ancestors)
    return paths.is_protected(p)


def _safe_remove(
    path: Path,
    dry: bool,
    trash: bool = False,
    snapshot: dict | None = None,
    operation_id: str | None = None,
    owner_pkg: str | None = None,
) -> bool:
    p = Path(path)
    # C13: skipped paths are NOT success.
    if not _allowed_appimage_path(p):
        print(f"  SKIPPED (outside allowed roots): {p}", file=sys.stderr)
        return False
    if _protected(p):
        print(f"  SKIPPED (protected): {p}", file=sys.stderr)
        return False
    if not p.exists() and not p.is_symlink():
        return True
    if dry:
        print(f"  [candidate] {p}")
        return True
    try:
        resolved = p.resolve(strict=False)
    except Exception:
        resolved = p
    if _protected(resolved):
        print(f"  SKIPPED (resolves to protected): {p}", file=sys.stderr)
        return False
    # route through purger.delete_path: protected + allowed + owner + trash +
    # journal + snapshot. AppImage no longer bypasses the recovery journal.
    try:
        from . import purger

        ok, msg = purger.delete_path(
            p, dry_run=dry, owner_pkg=owner_pkg, trash=trash, snapshot=snapshot, operation_id=operation_id
        )
        if ok:
            print(f"  {'moved to trash' if trash else 'removed'} {p}")
            return True
        print(f"  FAILED {p}: {msg}", file=sys.stderr)
        _LOGGER.error("failed to remove %s: %s", p, msg)
        return False
    except Exception as e:
        print(f"  FAILED {p}: {e}", file=sys.stderr)
        _LOGGER.error("failed to remove %s: %s", p, e)
        log_error(e, context="appimage.remove", path=str(p))
        return False


def purge(
    name,
    dry_run: bool = False,
    yes: bool = False,
    deep: bool = False,
    trash: bool = False,
    snapshot: dict | None = None,
    operation_id: str | None = None,
) -> int:
    apps = find_appimages(name)
    cands = find_candidates(name, deep)
    if not apps and not cands:
        print(f"purge-package: no AppImage or leftovers found for {name!r}", file=sys.stderr)
        return 1

    print(f"Target AppImage: {name}")
    if apps:
        print("AppImage files:")
        for a in apps:
            print(f"  {a}")

    manager = shutil.which("app-manager") or shutil.which("appman")
    if manager:
        print(f"Note: AppImage manager detected ({manager}). You may prefer: {manager} uninstall <path>")

    rc = 0
    if cands:
        print("Candidate leftovers:")
        for c in cands:
            if dry_run:
                print(f"  {c} ({paths.size_label(c)})")
            else:
                print(f"  {c}")
        if dry_run:
            sizes = [paths.estimate_size(c) for c in cands]
            total = sum(size for size, _ in sizes)
            suffix = "" if all(complete for _, complete in sizes) else "+"
            print(f"Total estimated space: {paths.format_size(total)}{suffix}")
            for c in cands:
                if not _safe_remove(c, True, trash=trash, snapshot=snapshot, operation_id=operation_id, owner_pkg=name):
                    rc = 1
        else:
            if not yes:
                if not sys.stdin.isatty():
                    print("purge-package: not a tty; re-run with --yes to remove candidates", file=sys.stderr)
                    return 1
                ans = input("Remove these AppImage leftovers? [y/N] ").strip().lower()
                if not ans.startswith("y"):
                    print("Skipped candidate leftovers.")
                    cands = []
            # C11: snapshot sizes BEFORE deleting; count only actually removed.
            sized = [(c, paths.estimate_size(c)) for c in cands]
            removed_total = 0
            removed_complete = True
            for c, (size, complete) in sized:
                if not _safe_remove(
                    c, False, trash=trash, snapshot=snapshot, operation_id=operation_id, owner_pkg=name
                ):
                    rc = 1
                    continue
                removed_total += size
                if not complete:
                    removed_complete = False
            if cands:
                suffix = "" if removed_complete else "+"
                print(f"Total freed space: {paths.format_size(removed_total)}{suffix}")
    else:
        print("No candidate leftovers found.")

    print("Done.")
    return rc


def appimage_icon(path) -> str | None:
    """Best-effort icon candidate for an AppImage file. Never raises.

    Returns an icon theme name or absolute icon file path, or None.
    """
    try:
        from .pkg_icons import appimage_icon_candidates

        cands = appimage_icon_candidates(str(path))
        return cands[0] if cands else None
    except Exception:
        return None
