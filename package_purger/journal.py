"""Deletion journal: append-only JSONL record of delete operations.

One JSON line per delete operation, recording what was removed/trashed so a
deleted file can be located and restored later without touching the rest of
the system. Never records file contents.
"""

from __future__ import annotations

import json
import os
import stat
import time
import uuid
from pathlib import Path
from typing import Any

from . import paths
from .config import gui_settings

JOURNAL_FILENAME = "deletions.jsonl"
DEFAULT_RETENTION = 200


def journal_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (paths.invoking_home() / ".local" / "share")
    return Path(base) / "package-purger" / JOURNAL_FILENAME


def _retention() -> int:
    try:
        return max(1, int(gui_settings().get("journal_retention", DEFAULT_RETENTION)))
    except Exception:
        return DEFAULT_RETENTION


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _load_entries(path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not path.exists():
        return entries
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return entries


def append_entry(entry: dict[str, Any]) -> None:
    """Append one JSON line to the journal, capped at the retention count.

    Phase 3: append-only write (no full-file re-read per entry); rotation trims
    to ``journal_retention`` once, retention read once per call. Atomic via tmp
    + `os.replace` on rotation.
    """
    append_entries([entry])


_JOURNAL_ENABLED = True


def set_enabled(enabled: bool) -> None:
    """Enable/disable journal writes (e.g. self-uninstall removing our tree)."""
    global _JOURNAL_ENABLED
    _JOURNAL_ENABLED = bool(enabled)


def is_enabled() -> bool:
    return _JOURNAL_ENABLED


def append_entries(entries: list[dict[str, Any]]) -> None:
    """Append many entries in one operation; rotate once. `_retention` read once."""
    if not entries or not _JOURNAL_ENABLED:
        return
    path = journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    retention = _retention()  # read config once per batch
    new_lines = []
    for entry in entries:
        record = dict(entry)
        record.setdefault("timestamp", _now())
        new_lines.append(json.dumps(record, separators=(",", ":")) + "\n")
    # append-only write
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.writelines(new_lines)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(path, 0o600)
    except OSError:
        # fall back to atomic full write
        existing = _load_entries(path)
        existing.extend(json.loads(line) for line in new_lines if line.strip())
        _atomic_write(path, existing, retention)
        return
    _rotate_if_needed(path, retention)


def _rotate_if_needed(path: Path, retention: int) -> None:
    try:
        existing = _load_entries(path)
    except Exception:
        return
    if len(existing) <= retention:
        return
    _atomic_write(path, existing[-retention:], retention)


def _atomic_write(path: Path, entries: list[dict[str, Any]], retention: int) -> None:
    entries = entries[-retention:]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries),
        encoding="utf-8",
    )
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def read_entries(limit: int | None = None) -> list[dict[str, Any]]:
    """Return journal entries, newest first."""
    entries = _load_entries(journal_path())
    entries.reverse()
    if limit is not None:
        entries = entries[:limit]
    return entries


def clear() -> None:
    """Remove the journal file (destructive)."""
    path = journal_path()
    if path.exists():
        path.unlink()


def path_info(path) -> dict[str, Any]:
    """Snapshot kind/size for *path* before it is deleted (symlinks not followed)."""
    p = Path(path)
    try:
        st = p.lstat()
    except OSError:
        return {"path": str(p), "kind": "unknown", "size": 0, "trash": None}
    if st.st_mode & 0o170000 == 0o120000:  # symlink
        kind = "symlink"
    elif stat.S_ISDIR(st.st_mode):
        kind = "dir"
    else:
        kind = "file"
    return {"path": str(p), "kind": kind, "size": st.st_size, "trash": None}


def _op_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]


def record_delete(
    paths_info: list[dict[str, Any]],
    dry_run: bool,
    trash: bool,
    packages: list[str] | None = None,
    snapshot: dict[str, Any] | None = None,
    operation_id: str | None = None,
    trash_info: dict[str, Any] | None = None,
) -> None:
    """Record one delete operation in the journal.

    ``paths_info`` is the pre-deletion per-path info (from :func:`path_info`).
    Only successful (non-dry-run) operations that actually removed something
    should be recorded here - the caller decides.

    ``operation_id`` groups per-path entries of one purge; ``trash_info``
    records the trash/quarantine location for `mode=trash`.
    """
    if dry_run:
        return
    entry = {
        "action": "delete",
        "mode": "trash" if trash else "permanent",
        "packages": list(packages or []),
        "snapshot": snapshot,
        "trash": trash_info,
        "dry_run": False,
        "operation_id": operation_id or _op_id(),
        "restored": False,
        "paths": list(paths_info),
    }
    append_entry(entry)


def record_restore(
    source: str,
    targets: list[str],
    mode: str,
    ok: bool,
    message: str = "",
    operation_id: str | None = None,
) -> None:
    """Record a recovery restore action in the journal (not dry-run)."""
    append_entry(
        {
            "action": "restore",
            "mode": mode,
            "source": source,
            "targets": list(targets),
            "ok": ok,
            "message": message,
            "operation_id": operation_id or _op_id(),
            "restored": ok,
            "paths": [],
        }
    )


def record_package_removal(
    package: str,
    kind: str = "package",
    snapshot: dict[str, Any] | None = None,
    operation_id: str | None = None,
    packages: list[str] | None = None,
) -> None:
    """Journal package-level removal (pacman/flatpak/orphan/unused).

    Recovery boundary: package-owned files require reinstall + system snapshot;
    no per-path restore. `kind=package`. No `paths` recorded.
    """
    append_entry(
        {
            "action": "remove-package",
            "mode": "permanent",
            "kind": kind,
            "package": package,
            "packages": list(packages or [package]),
            "snapshot": snapshot,
            "operation_id": operation_id or _op_id(),
            "restored": False,
            "paths": [],
            "recoverable": "reinstall + snapshot",
        }
    )
