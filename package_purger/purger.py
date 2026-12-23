"""Delete leftover paths safely."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from . import paths, pacman
from .privilege import env_for_cmd, sudo_prefix
from .log_setup import get_logger, log_error
from . import journal


_LOGGER = get_logger("purger")


def delete_path(
    path: Path,
    dry_run: bool,
    owner_pkg: str | None = None,
    trash: bool = False,
    snapshot: dict | None = None,
    roots: list | None = None,
    operation_id: str | None = None,
) -> tuple[bool, str]:
    p = Path(path)
    roots = roots if roots is not None else paths.all_roots(True)
    allowed = paths.is_within_allowed(p, roots)
    if not allowed:
        # Only fall back to AppImage path check for paths that are actually
        # AppImages; this prevents non-AppImage paths within the user home
        # from being incorrectly allowed (AUD-1: search roots now include home).
        try:
            from . import appimage

            is_ai = appimage.is_appimage_file(p)
            allowed = is_ai and appimage._allowed_appimage_path(p) and not appimage._protected(p)
        except Exception:
            allowed = False
    if not allowed:
        _LOGGER.warning("refused delete outside allowed roots: %s", p)
        return False, f"refused (not within an allowed root): {p}"
    if paths.is_protected(p):
        _LOGGER.warning("refused delete of protected path: %s", p)
        return False, f"refused (protected): {p}"
    if not p.exists() and not p.is_symlink():
        return True, "already gone"
    if owner_pkg is not None:
        owner = pacman.other_owner(str(p))
        if owner is not None and owner != owner_pkg:
            return False, f"refused (owned by {owner}): {p}"
    info = journal.path_info(p)
    if trash:
        from . import trash as trash_mod

        ok, msg = trash_mod.move_one(p, dry_run)
        if ok and not dry_run:
            trash_info = None
            try:
                ent = trash_mod.find_trashed(str(p))
                if ent is not None:
                    trash_info = {
                        "location": ent.get("location"),
                        "op_id": ent.get("op_id"),
                        "kind": ent.get("kind"),
                        "original": ent.get("original"),
                    }
            except Exception:
                trash_info = None
            journal.record_delete(
                [info],
                dry_run=False,
                trash=True,
                packages=[owner_pkg] if owner_pkg else [],
                snapshot=snapshot,
                operation_id=operation_id,
                trash_info=trash_info,
            )
        return ok, msg
    if dry_run:
        _LOGGER.info("dry-run delete %s", p)
        return True, f"dry-run: delete {p}"
    # system path may need sudo
    if not os.access(p.parent, os.W_OK):
        cmd = sudo_prefix() + ["rm", "-rf", "--", str(p)]
        cp = subprocess.run(cmd, check=False, text=True, capture_output=True, env=env_for_cmd(cmd), stdin=subprocess.DEVNULL)
        if cp.returncode != 0:
            msg = (cp.stderr or cp.stdout or "delete failed").strip()
            _LOGGER.error("sudo delete failed %s: %s", p, msg)
            log_error(msg, context="delete_path", path=str(p))
            return False, msg
        journal.record_delete(
            [info],
            dry_run=False,
            trash=False,
            packages=[owner_pkg] if owner_pkg else [],
            snapshot=snapshot,
            operation_id=operation_id,
        )
        _LOGGER.info("deleted (sudo) %s", p)
        return True, "deleted (sudo)"
    try:
        if p.is_symlink():
            p.unlink()
        elif p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
        journal.record_delete(
            [info],
            dry_run=False,
            trash=False,
            packages=[owner_pkg] if owner_pkg else [],
            snapshot=snapshot,
            operation_id=operation_id,
        )
        _LOGGER.info("deleted %s", p)
    except OSError as e:
        _LOGGER.error("delete failed %s: %s", p, e)
        log_error(e, context="delete_path", path=str(p))
        return False, str(e)
    return True, "deleted"


def delete_many(
    paths_to_delete: list[Path],
    dry_run: bool,
    owner_pkg: str | None = None,
    trash: bool = False,
    snapshot: dict | None = None,
    operation_id: str | None = None,
) -> list[tuple[Path, bool, str]]:
    """Phase 3: hoist `all_roots` once; same safety per path."""
    roots = paths.all_roots(True)
    results = []
    for p in paths_to_delete:
        ok, msg = delete_path(
            Path(p), dry_run, owner_pkg, trash, snapshot=snapshot, roots=roots, operation_id=operation_id
        )
        results.append((Path(p), ok, msg))
    return results
