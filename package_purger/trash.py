"""Move leftover paths to trash instead of deleting them permanently.

User paths follow the freedesktop Trash specification. System paths that cannot
use a trash directory go to a privileged quarantine with a manifest.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote

from . import paths
from . import text as ui_text
from .log_setup import get_logger, log_error
from .privilege import child_env, sudo_prefix

_LOGGER = get_logger("trash")

QUARANTINE_ENV = "PACKAGE_PURGER_TRASH_DIR"
DEFAULT_QUARANTINE = Path("/var/lib/package-purger/trash")


def _invoking_home() -> Path | None:
    """Home of the user who invoked us via sudo, if any (XD-7)."""
    if os.geteuid() != 0:
        return None
    try:
        import pwd

        uid_raw = os.environ.get("SUDO_UID", "").strip()
        if uid_raw:
            home = pwd.getpwuid(int(uid_raw)).pw_dir
            if home:
                return Path(home)
        user = os.environ.get("SUDO_USER", "").strip()
        if user and user != "root":
            home = pwd.getpwnam(user).pw_dir
            if home:
                return Path(home)
    except (ImportError, KeyError, ValueError, OSError):
        return None
    return None


def _active_home() -> Path:
    return _invoking_home() or Path.home()


def _data_home() -> Path:
    home = paths.invoking_home()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        candidate = Path(xdg).expanduser()
        try:
            under_root = candidate.resolve(strict=False).is_relative_to(Path("/root").resolve(strict=False))
        except OSError:
            under_root = False
        # Under sudo, inherited XDG variables may point at /root. Keep the
        # invoking user's trash unless XDG_DATA_HOME is already a non-root path.
        if not under_root or home.resolve(strict=False) == Path("/root").resolve(strict=False):
            return candidate
    return home / ".local" / "share"


def user_trash_files() -> Path:
    return _data_home() / "Trash" / "files"


def user_trash_info() -> Path:
    return _data_home() / "Trash" / "info"


def quarantine_root() -> Path:
    override = os.environ.get(QUARANTINE_ENV)
    return Path(override) if override else DEFAULT_QUARANTINE


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _op_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)


def _allowed(p: Path) -> bool:
    if paths.is_protected(p):
        return False
    if paths.is_within_allowed(p, paths.all_roots(True)):
        return True
    try:
        from . import appimage

        return appimage._allowed_appimage_path(p) and not appimage._protected(p)
    except Exception:
        return False


def _unique_name(directory: Path, name: str) -> str:
    candidate = name
    i = 1
    while _lexists(directory / candidate) or _lexists(directory / (candidate + ".trashinfo")):
        candidate = f"{name}.{i}"
        i += 1
    return candidate


def _same_device(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _mount_topdir(path: Path) -> Path:
    p = path.resolve()
    while p != p.parent:
        if os.path.ismount(p):
            return p
        p = p.parent
    return Path("/")


def _trash_dirs(path: Path) -> tuple[Path, Path] | None:
    """Return (files, info) for the trash that can hold *path*, or None."""
    home = _active_home()
    if _same_device(path, home):
        return user_trash_files(), user_trash_info()
    top = _mount_topdir(path)
    if top == Path("/"):
        return None
    # Under sudo, use the invoking uid so the caller can see/empty the trash.
    uid = os.getuid()
    if uid == 0:
        raw_uid = os.environ.get("SUDO_UID", "").strip()
        if raw_uid.isdigit():
            uid = int(raw_uid)
    base = top / ".Trash" / str(uid)
    if not base.is_dir():
        try:
            trash_root = top / ".Trash"
            if not trash_root.is_dir():
                trash_root.mkdir(mode=0o1777, exist_ok=True)
                os.chmod(trash_root, 0o1777)
            base.mkdir(mode=0o700, exist_ok=True)
        except OSError:
            return None
    if base.is_dir() and os.access(base, os.W_OK):
        return base / "files", base / "info"
    return None


def _fsync(path: Path) -> None:
    """Flush a copied file or tree so a crash cannot leave a torn copy."""
    if path.is_symlink():
        return
    if path.is_dir():
        for child in path.rglob("*"):
            if child.is_file() and not child.is_symlink():
                with open(child, "rb") as fh:
                    os.fsync(fh.fileno())
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return
    with open(path, "rb") as fh:
        os.fsync(fh.fileno())


def _copy(src: Path, dst: Path) -> None:
    if src.is_symlink():
        os.symlink(os.readlink(src), dst)
        return
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        _safe_copy2(src, dst)
    _fsync(dst)


def _remove(src: Path) -> None:
    if src.is_symlink() or not src.is_dir():
        src.unlink()
    else:
        shutil.rmtree(src)


def _move(src: Path, dst: Path) -> None:
    if _same_device(src, dst.parent):
        os.rename(src, dst)
        return
    # C-list: on cross-device, rollback a partial copy; never leave partial dst
    # nor remove src unless the copy fully succeeded.
    try:
        _copy(src, dst)
    except OSError:
        try:
            _remove(dst)
        except OSError:
            pass
        raise
    try:
        _remove(src)
    except OSError:
        try:
            _remove(dst)
        except OSError:
            pass
        raise


def _run_privileged(cmd: list[str], input_text: str | None = None) -> None:
    import subprocess

    full = sudo_prefix() + cmd
    cp = subprocess.run(
        full,
        check=False,
        text=True,
        capture_output=True,
        input=input_text,
        env=child_env(keep_sudo_askpass=True),
    )
    if cp.returncode != 0:
        raise OSError((cp.stderr or cp.stdout or "command failed").strip())


def _run_privileged_out(cmd: list[str]) -> str:
    """Run *cmd* with sudo when needed; return stdout. No-raise -> ""."""
    import subprocess

    try:
        full = cmd if os.geteuid() == 0 else sudo_prefix() + cmd
    except AttributeError:
        full = sudo_prefix() + cmd
    try:
        cp = subprocess.run(
            full,
            check=False,
            text=True,
            capture_output=True,
            env=child_env(keep_sudo_askpass=True),
            timeout=15,
        )
        return cp.stdout if cp.returncode == 0 else ""
    except Exception:
        return ""


def _list_quarantine_privileged(qroot: Path) -> list[dict]:
    """List quarantine manifests via sudo when unprivileged read fails."""
    entries: list[dict] = []
    out = _run_privileged_out(["find", str(qroot), "-name", "manifest.json", "-print"])
    for man in out.splitlines():
        man = man.strip()
        if not man:
            continue
        raw = _run_privileged_out(["cat", "--", man])
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, list):
            continue
        opdir = Path(man).parent
        for e in data:
            original = e.get("path") or ""
            op = Path(original)
            loc = str(opdir / Path(*op.parts[1:])) if op.is_absolute() else str(opdir / op.name)
            # existence check privileged
            exists = bool(_run_privileged_out(["test", "-e", loc]) or _run_privileged_out(["test", "-L", loc]))
            # `test` prints nothing; use find to confirm
            exists = bool(_run_privileged_out(["find", loc, "-maxdepth", "0"]))
            if not exists:
                continue
            entries.append(
                {
                    "kind": "quarantine",
                    "location": loc,
                    "original": original,
                    "deletion_date": e.get("time"),
                    "size": e.get("size", 0),
                    "op_id": opdir.name,
                }
            )
    return entries


def _write_text(path: Path, text: str, mode: int = 0o600) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.chmod(path, mode)
    except PermissionError:
        import tempfile

        fd, tmp = tempfile.mkstemp(prefix="package-purger-trash-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            _run_privileged(["install", "-m", f"{mode:o}", tmp, str(path)])
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _trashinfo(path: Path) -> str:
    return f"[Trash Info]\nPath={quote(str(path), safe='/')}\nDeletionDate={_now()}\n"


def _quarantine_entry(path: Path) -> dict:
    try:
        st = path.lstat()
        mode = st.st_mode
        uid, gid, size, mtime = st.st_uid, st.st_gid, st.st_size, st.st_mtime
    except OSError:
        mode, uid, gid, size, mtime = None, None, None, None, None
    return {
        "path": str(path),
        "kind": "symlink" if path.is_symlink() else ("dir" if path.is_dir() else "file"),
        "mode": mode,
        "uid": uid,
        "gid": gid,
        "size": size,
        "mtime": mtime,
        "time": _now(),
    }


def _append_manifest(qdir: Path, entry: dict) -> None:
    manifest = qdir / "manifest.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
    except (OSError, ValueError):
        data = []
    data.append(entry)
    _write_text(manifest, json.dumps(data, indent=2) + "\n", 0o600)


def _move_to_quarantine(path: Path, dry_run: bool, op_id: str) -> tuple[bool, str]:
    qdir = quarantine_root() / op_id
    dest = qdir / Path(*path.parts[1:]) if path.is_absolute() else qdir / path.name
    if dry_run:
        return True, f"dry-run: would move to quarantine {dest}"
    entry = _quarantine_entry(path)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(qdir, 0o700)
    except PermissionError:
        _run_privileged(["install", "-d", "-m", "0700", str(dest.parent)])
    try:
        _move(path, dest)
    except PermissionError:
        _run_privileged(["mv", "--", str(path), str(dest)])
    except OSError:
        # Cross-device copy through sudo when the source needs root.
        _run_privileged(["mv", "--", str(path), str(dest)])
    _append_manifest(qdir, entry)
    return True, f"moved to quarantine {dest}"


def _assert_real_dir_path(target: Path, stop: Path) -> None:
    """Refuse a trash path with a symlinked component below *stop*.

    Under ``sudo`` these components live in the invoking user's home. Following
    a symlink there would let that user redirect root's ``mkdir``/``chmod``/
    write outside their home, so every component is checked.
    """
    p = target
    while True:
        if p.is_symlink():
            raise OSError(f"refusing symlinked trash path: {p}")
        if p == stop or p == p.parent:
            return
        p = p.parent


def _move_to_user_trash(path: Path, dry_run: bool, dirs: tuple[Path, Path]) -> tuple[bool, str]:
    files, info = dirs
    name = path.name or "trashed"
    if dry_run:
        return True, f"dry-run: would move to trash {files / name}"
    home = _active_home()
    _assert_real_dir_path(files, home)
    _assert_real_dir_path(info, home)
    files.mkdir(parents=True, exist_ok=True)
    info.mkdir(parents=True, exist_ok=True)
    os.chmod(files.parent, 0o700)
    unique = _unique_name(files, name)
    info_path = info / (unique + ".trashinfo")
    _write_text(info_path, _trashinfo(path))
    try:
        _move(path, files / unique)
    except OSError:
        try:
            info_path.unlink()
        except OSError:
            pass
        raise
    _chown_invoking_user((files.parent, files, info, info_path, files / unique))
    return True, f"moved to trash {files / unique}"


def _chown_invoking_user(targets: tuple[Path, ...]) -> None:
    """When root trashes for a sudo caller, return ownership best-effort."""
    if os.geteuid() != 0:
        return
    try:
        uid_raw = os.environ.get("SUDO_UID", "").strip()
        gid_raw = os.environ.get("SUDO_GID", "").strip()
        if not uid_raw:
            return
        uid = int(uid_raw)
        gid = int(gid_raw) if gid_raw else -1
        for target in targets:
            try:
                os.chown(target, uid, gid, follow_symlinks=False)
            except (OSError, TypeError):
                pass
    except ValueError:
        return


def move_one(path, dry_run: bool = False, op_id: str | None = None) -> tuple[bool, str]:
    p = Path(path)
    if not _allowed(p):
        _LOGGER.warning("refused trash outside allowed roots: %s", p)
        return False, f"refused (not within an allowed root): {p}"
    if not p.exists() and not p.is_symlink():
        return True, "already gone"
    try:
        home = _active_home()
        if p == home or home in p.parents:
            dirs = _trash_dirs(p)
            if dirs is None:
                return _move_to_quarantine(p, dry_run, op_id or _op_id())
            return _move_to_user_trash(p, dry_run, dirs)
        return _move_to_quarantine(p, dry_run, op_id or _op_id())
    except OSError as exc:
        _LOGGER.error("trash failed %s: %s", p, exc)
        log_error(exc, context="trash.move", path=str(p))
        return False, str(exc)


def move_to_trash(paths_to_trash, dry_run: bool = False, log=print) -> list[tuple[Path, bool, str]]:
    op_id = _op_id()
    results = []
    for p in paths_to_trash:
        ok, msg = move_one(p, dry_run, op_id)
        if log is not None:
            log(f"  {p}: {msg}")
        results.append((Path(p), ok, msg))
    return results


def _parse_trashinfo(text: str) -> dict[str, str]:
    info: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip()
    return info


def list_user_trash() -> list[dict]:
    """List entries in the user's freedesktop trash."""
    entries: list[dict] = []
    files = user_trash_files()
    info_dir = user_trash_info()
    if not files.is_dir():
        return entries
    for item in sorted(files.iterdir()):
        entry = {
            "kind": "user",
            "location": str(item),
            "original": item.name,
            "deletion_date": None,
            "size": 0,
            "op_id": None,
        }
        infop = info_dir / (item.name + ".trashinfo")
        if infop.is_file():
            try:
                parsed = _parse_trashinfo(infop.read_text(encoding="utf-8"))
                entry["original"] = unquote(parsed.get("Path", item.name))
                entry["deletion_date"] = parsed.get("DeletionDate")
            except OSError:
                pass
        try:
            entry["size"] = item.lstat().st_size
        except OSError:
            pass
        entries.append(entry)
    return entries


def list_quarantine(privileged: bool = False) -> list[dict]:
    """List entries in the privileged quarantine.

    No silent sudo. Unreadable root-only quarantine returns [] unless
    `privileged=True` (explicitly needed) -> `_list_quarantine_privileged`.
    """
    entries: list[dict] = []
    qroot = quarantine_root()
    try:
        if not qroot.is_dir():
            return _list_quarantine_privileged(qroot) if privileged else entries
        list(qroot.iterdir())
    except (PermissionError, OSError):
        return _list_quarantine_privileged(qroot) if privileged else entries
    for opdir in sorted(qroot.iterdir(), reverse=True):
        manifest = opdir / "manifest.json"
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, list):
            continue
        for e in data:
            original = e.get("path") or ""
            # C16: `location` is the actual trashed `dest`, not the op-dir.
            op = Path(original)
            if op.is_absolute():
                loc = str(opdir / Path(*op.parts[1:]))
            else:
                loc = str(opdir / op.name)
            locp = Path(loc)
            if not locp.exists() and not locp.is_symlink():
                continue  # already restored/removed
            entries.append(
                {
                    "kind": "quarantine",
                    "location": loc,
                    "original": e.get("path"),
                    "deletion_date": e.get("time"),
                    "size": e.get("size", 0),
                    "op_id": opdir.name,
                }
            )
    return entries


def list_trash() -> list[dict]:
    """List all trashed/quarantined entries (user trash + quarantine)."""
    return list_user_trash() + list_quarantine()


def find_trashed(
    original_path: str, location: str | None = None, op_id: str | None = None, kind: str | None = None
) -> dict | None:
    """Find a trash/quarantine entry by original path.

    Disambiguate `location` / `op_id` / `kind` when several share an original.
    """
    matches = [e for e in list_trash() if e.get("original") == original_path]
    if location is not None:
        matches = [e for e in matches if e.get("location") == location]
    if op_id is not None:
        matches = [e for e in matches if e.get("op_id") == op_id]
    if kind is not None:
        matches = [e for e in matches if e.get("kind") == kind]
    return matches[0] if matches else None


def _norm(p) -> Path:
    return Path(os.path.abspath(os.path.normpath(os.path.expanduser(str(p)))))


def _parent_refused(pr: Path) -> bool:
    """Restore parent guard: refuse a protected parent *itself*, not a parent
    that merely contains a protected root (e.g. ~/.local/share vs
    ~/.local/share/flatpak). `paths.is_protected` conflates the two; restoring
    a child into a protected-but-not-itself directory is safe.
    """
    try:
        pr = Path(pr).resolve(strict=False)
    except OSError:
        pr = Path(pr)
    try:
        protected_subtrees = {Path(s).resolve(strict=False) for s in paths.PROTECTED_SUBTREES}
    except OSError:
        protected_subtrees = set(paths.PROTECTED_SUBTREES)
    try:
        allowed_roots = {Path(r).resolve(strict=False) for r in paths.all_roots(True)}
    except OSError:
        allowed_roots = set(paths.all_roots(True))
    protected = set(paths.protected_set()) | protected_subtrees
    # System roots such as /opt and /usr/share are protected from deletion
    # themselves, but are also allowed roots whose direct children purge may
    # move. Restoring into them is valid; only non-allowed protected roots
    # (home, /etc, /) and protected subtrees stay refused.
    protected -= allowed_roots
    if pr in protected:
        return True
    for sub in protected_subtrees:
        if pr == sub or sub in pr.parents:
            return True
    if pr.parent == Path("/etc"):
        return True
    return False


def _lexists(p: Path) -> bool:
    return os.path.lexists(str(p))


def _remove_path(p: Path) -> None:
    try:
        if p.is_symlink() or not p.is_dir():
            p.unlink()
        else:
            shutil.rmtree(p)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _safe_copy2(src: Path, dst: Path) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(dst), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        _remove_path(dst)
        raise
    try:
        shutil.copystat(src, dst, follow_symlinks=False)
    except OSError:
        pass


def _copy_safe(src: Path, dst: Path) -> None:
    if src.is_symlink():
        os.symlink(os.readlink(src), dst)
        return
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
        return
    _safe_copy2(src, dst)


def _apply_metadata(src: Path, dst: Path) -> None:
    try:
        st = src.lstat()
    except OSError:
        return
    try:
        if not dst.is_symlink():
            os.chmod(dst, st.st_mode & 0o7777)
    except OSError:
        pass
    try:
        os.utime(dst, (st.st_atime, st.st_mtime), follow_symlinks=False)
    except (OSError, NotImplementedError):
        pass


def _restore_copy(src: Path, dst: Path) -> None:
    """Copy src->dst; privileged fallback for root-only quarantine. No-raise wrapper."""
    try:
        _copy_safe(src, dst)
        return
    except (PermissionError, OSError):
        pass
    _run_privileged(["cp", "-a", "--reflink=never", "--", str(src), str(dst)])


def restore_trashed(
    original_path: str,
    replace: bool = False,
    dry_run: bool = False,
    location: str | None = None,
    op_id: str | None = None,
    kind: str | None = None,
    backup: bool = True,
    should_stop=None,
) -> tuple[bool, str]:
    """Restore a trashed entry to its original path.

    Refuses protected + outside-allowed targets; refuses to overwrite unless
    ``replace=True``; with replace, current target backed up to restore-backup
    then removed then atomically replaced (exact; no merge; no symlink
    write-through). Symlinks restored as links; metadata best-effort; privileged
    fallback for root-only quarantine. `location`/`op_id`/`kind` disambiguate
    `find_trashed`. Journal not touched here.
    """
    if should_stop is not None and should_stop():
        return False, "cancelled"
    entry = find_trashed(original_path, location=location, op_id=op_id, kind=kind)
    if entry is None:
        return False, f"no trash entry for {original_path}"
    tp = _norm(original_path)
    # C16 + hardened: never restore onto protected OR outside-allowed target.
    if paths.is_protected(tp):
        return False, f"refused (protected): {original_path}"
    # is_within_allowed recheck; allow restoring exactly to recorded original
    orig = _norm(entry.get("original") or original_path)
    is_quarantine = entry.get("kind") == "quarantine"
    if not _allowed(tp) and not (is_quarantine and orig == tp):
        return False, f"refused (not within an allowed root): {original_path}"
    target_exists = _lexists(tp)
    if target_exists and not replace:
        return False, f"refused (existing path, use --replace): {original_path}"
    if dry_run:
        return True, f"dry-run: would restore {entry['location']} -> {original_path}"
    current = Path(entry["location"])
    if not current.exists() and not current.is_symlink():
        return False, f"trashed file no longer present: {current}"

    # backup existing target (symlink-aware; no write-through since we remove it)
    if target_exists and backup:
        try:
            from . import snapshots as _snap

            bd = _snap._restore_backup_root()
            bd.mkdir(parents=True, exist_ok=True)
            bd.chmod(0o700)
            bak = bd / _snap._unique_name(bd, f"{tp.name}.{int(time.time())}.{os.getpid()}")
            _copy_safe(tp, bak)
            try:
                bak.chmod(0o700)
            except OSError:
                pass
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "restore_trashed", _exc)
            return False, f"refused (backup failed): {_exc}"
    try:
        tp.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    # parent resolved must stay inside allowed + not protected
    try:
        pr = tp.parent.resolve()
    except OSError:
        pr = tp.parent
    if _parent_refused(pr):
        return False, "refused (parent outside allowed/protected)"

    tmp = tp.parent / f".pp-restore-{os.getpid()}-{int(time.time() * 1000)}-{tp.name}"
    _remove_path(tmp)
    try:
        # materialize to temp first
        if current.is_symlink():
            os.symlink(os.readlink(current), tmp)
        elif current.is_dir():
            _restore_copy(current, tmp)
        else:
            _restore_copy(current, tmp)
        _apply_metadata(current, tmp)
        if _lexists(tp):
            _remove_path(tp)
        os.replace(tmp, tp)
    except OSError as exc:
        _remove_path(tmp)
        return False, str(exc)
    except Exception as exc:
        _remove_path(tmp)
        return False, str(exc)

    # remove the trash entry and its trashinfo
    try:
        if current.is_dir() and not current.is_symlink():
            shutil.rmtree(current)
        else:
            current.unlink()
    except OSError:
        pass
    if entry["kind"] == "user":
        infop = user_trash_info() / (current.name + ".trashinfo")
        try:
            infop.unlink()
        except OSError:
            pass
    return True, f"restored {original_path}"


def empty_trash_older_than(days: int, dry_run: bool = False) -> tuple[bool, str]:
    """Remove only expired user-trash entries; never touch quarantine.

    Entries without a parseable freedesktop DeletionDate are kept.
    """
    if days <= 0:
        return True, "auto-empty disabled"
    cutoff = datetime.now() - timedelta(days=days)
    removed = 0
    for entry in list_user_trash():
        deletion_date = entry.get("deletion_date")
        if not deletion_date:
            continue
        try:
            deleted_at = datetime.fromisoformat(str(deletion_date))
        except ValueError:
            continue
        if deleted_at > cutoff:
            continue
        if dry_run:
            removed += 1
            continue
        loc = Path(entry["location"])
        try:
            if loc.is_dir() and not loc.is_symlink():
                shutil.rmtree(loc)
            else:
                loc.unlink()
            removed += 1
        except OSError:
            continue
        infop = user_trash_info() / (loc.name + ".trashinfo")
        try:
            infop.unlink()
        except OSError:
            pass
    return True, f"emptied {ui_text.count_english(removed, 'expired trash entry')}"


def _force_remove(loc: Path, replace: bool = False) -> None:
    if loc.is_dir() and not loc.is_symlink():
        shutil.rmtree(loc)
        return
    loc.unlink()


def empty_trash(dry_run: bool = False, replace: bool = False) -> tuple[bool, str]:
    """Empty the user trash and quarantine. Destructive.

    C16: `replace` forces removal of read-only entries (retry after chmod);
    OSErrors are no longer silently swallowed for partial cleanup ordering.
    """
    entries = list_trash()
    if not entries:
        return True, "trash is empty"
    if dry_run:
        return True, f"dry-run: would empty {len(entries)} entries"
    removed = 0
    failed = 0
    handled_qdirs: set[Path] = set()
    qroot = quarantine_root()
    for entry in entries:
        if entry["kind"] == "quarantine":
            opdir = qroot / entry["op_id"]
            if opdir in handled_qdirs:
                continue
            handled_qdirs.add(opdir)
            try:
                _force_remove(opdir, replace=replace)
                removed += 1
            except OSError:
                if replace:
                    try:
                        os.chmod(opdir, 0o700)
                        _force_remove(opdir, replace=replace)
                        removed += 1
                        continue
                    except OSError:
                        pass
                failed += 1
            continue
        loc = Path(entry["location"])
        try:
            _force_remove(loc, replace=replace)
            removed += 1
        except OSError:
            if replace:
                try:
                    os.chmod(loc, 0o700)
                    _force_remove(loc, replace=replace)
                    removed += 1
                    loc_name = loc.name
                    try:
                        (user_trash_info() / (loc_name + ".trashinfo")).unlink()
                    except OSError:
                        pass
                    continue
                except OSError:
                    pass
            failed += 1
            continue
        try:
            (user_trash_info() / (loc.name + ".trashinfo")).unlink()
        except OSError:
            pass
    return (failed == 0), f"emptied {ui_text.count_english(removed, ui_text.ENTRY)}" + (f", {failed} failed" if failed else "")
