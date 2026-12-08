"""System snapshot helpers (timeshift/snapper).

Create, list, inspect, restore from local timeshift/snapper snapshots, and
report whether the system can create snapshots at all (`snapshot_support`).
Recovery restores individual files and directories only - never whole-system
rollback.

Snapshot creation is fail-closed by callers; restore is per-path safe:
protected + outside-allowed targets refused; symlinks not followed for writing;
source confined to snapshot root; existing target removed (after backup) then
atomically replaced; never privileged restore (only `chmod u+w` best-effort).
"""

from __future__ import annotations

import csv
import io
import functools
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log_setup import get_logger, log_error
from .privilege import env_for_cmd, sudo_prefix
from .paths import is_protected, is_within_allowed, all_roots

_LOGGER = get_logger("snapshots")

_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")


@dataclass
class Snapshot:
    """A single local snapshot."""

    manager: str
    id: str
    timestamp: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    root: str | None = None
    includes_home: bool = False
    # snapper config name (e.g. `root`, `home`), distinct from snapshot id.
    config: str | None = None
    # real filesystem path this snapshot's root mirrors ("/", "/home", subvol...)
    base: str = "/"
    # snapper snapshot type (single/pre/post) or timeshift tag set
    kind: str = ""


@dataclass
class SnapshotResult:
    """Outcome of a snapshot operation. Truthy on success."""

    ok: bool
    snapshot: Snapshot | None = None
    message: str = ""

    def __bool__(self) -> bool:
        return self.ok


@dataclass
class SnapshotCapability:
    """Can this system create snapshots, and can package-purger recover from them?

    Honest, no-raise. `unknown` reasons listed in `reasons`. `ready_*` are
    heuristics, not guarantees.
    """

    manager_available: bool = False
    manager: str | None = None
    manager_version: str = ""
    available_managers: list[str] = field(default_factory=list)
    fs_type: str | None = None
    fs_snapshots: str = "unknown"  # "native" | "rsync-only" | "no" | "unknown"
    snapshot_fs: bool = False
    configured: bool = False
    snapshot_dir: str | None = None
    snapshot_dir_writable: bool = False
    privileged: bool = False
    list_ok: bool = False
    root_resolvable: bool = False
    create_would_succeed: bool = False
    restore_ready: bool = False
    reasons: list[str] = field(default_factory=list)
    recommended: str | None = None

    def __bool__(self) -> bool:
        return self.create_would_succeed


def _which(name: str) -> bool:
    try:
        return shutil.which(name) is not None
    except Exception:
        return False


def available_managers() -> list[str]:
    out = []
    for name in ("timeshift", "snapper"):
        if _which(name):
            out.append(name)
    return out


@functools.lru_cache(maxsize=1)
def _privileged() -> bool:
    """root, or working non-interactive sudo. No-raise. cached. Does NOT invoke pkexec."""
    try:
        if os.geteuid() == 0:
            return True
    except AttributeError:
        pass
    try:
        if _which("sudo"):
            cp = subprocess.run(["sudo", "-n", "true"], check=False, capture_output=True, timeout=5)
            if cp.returncode == 0:
                return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_privileged", _exc)
    return False


def _manager_version(name: str) -> str:
    try:
        flag = "--version"
        cp = subprocess.run(
            [name, flag], check=False, capture_output=True, text=True, timeout=10, env=env_for_cmd([name, flag])
        )
        out = (cp.stdout or cp.stderr or "").strip().splitlines()
        return out[0].strip() if out else ""
    except Exception:
        return ""


def _configured_manager() -> str | None:
    """Honor `snapshot_manager` setting (auto/timeshift/snapper). No-raise."""
    try:
        from .config import gui_settings

        pref = str(gui_settings().get("snapshot_manager", "auto")).lower()
    except Exception:
        pref = "auto"
    avail = available_managers()
    if pref in ("timeshift", "snapper"):
        if pref in avail:
            return pref
        return None
    # auto: prefer configured + usable, then binary order
    for name in ("timeshift", "snapper"):
        if name in avail:
            return name
    return None


def default_manager() -> str | None:
    return _configured_manager()


def _sudo(cmd: list[str]) -> list[str]:
    return sudo_prefix() + cmd


def _run(cmd: list[str], log=None, capture: bool = True) -> subprocess.CompletedProcess:
    if log is not None:
        log(f"  $ {' '.join(cmd)}")
    return subprocess.run(cmd, check=False, text=True, capture_output=capture, env=env_for_cmd(cmd))


def _run_root(
    cmd: list[str], capture: bool = True, allow_privileged: bool = False, ask=None
) -> subprocess.CompletedProcess:
    """Run *cmd*; sudo/pkexec ONLY when `allow_privileged` (not silent).

    Unprivileged first. No silent `_sudo`. `ask`, when given, is called with the
    command before escalation; returning falsy aborts escalation. No-raise.
    Read-only probing (listing/`_path_exists`) should leave `allow_privileged`
    False so no sudo prompt appears for optional info.
    """
    try:
        euid0 = os.geteuid() == 0
    except AttributeError:
        euid0 = False
    if euid0:
        try:
            return _run(cmd, capture=capture)
        except Exception as exc:
            return subprocess.CompletedProcess(cmd, 127, "", str(exc))
    # unprivileged first
    try:
        cp = _run(cmd, capture=capture)
    except Exception as exc:
        cp = subprocess.CompletedProcess(cmd, 127, "", str(exc))
    if cp.returncode == 0:
        return cp
    if not allow_privileged:
        return cp  # do NOT silently escalate
    # escalation only on explicit request; optional `ask` confirmation
    if ask is not None:
        try:
            if not ask(cmd):
                return cp
        except Exception:
            return cp
    # sudo (interactive if needed)
    try:
        alt_sudo = _sudo(cmd)
        cp_sudo = _run(alt_sudo, capture=capture)
        if cp_sudo.returncode == 0:
            return cp_sudo
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_run_root", _exc)
    # pkexec (polkit) fallback
    if _which("pkexec"):
        try:
            alt = ["pkexec"] + cmd
            cp2 = _run(alt, capture=capture)
            if cp2.returncode == 0:
                return cp2
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_run_root", _exc)
    return cp


# ---------------------------------------------------------------------------
# snapshot creation
# ---------------------------------------------------------------------------


def create_snapshot(pkg: str, dry_run: bool = False, manager: str | None = None, log=None) -> SnapshotResult:
    """Create a system snapshot. Returns truthy :class:`SnapshotResult`."""
    log = log or print
    if manager is None:
        manager = default_manager()
    if manager is None:
        msg = "No supported snapshot manager found (timeshift/snapper)."
        log(msg)
        return SnapshotResult(False, None, msg)

    comment = f"package-purger: {pkg}"
    if manager == "timeshift":
        cmd = ["timeshift", "--create", "--comments", comment, "--tags", "O"]
    elif manager == "snapper":
        cmd = ["snapper", "create", "--description", comment]
    else:
        msg = f"Unsupported snapshot manager: {manager}"
        log(msg)
        return SnapshotResult(False, None, msg)

    sudo_cmd = _sudo(cmd)
    if dry_run:
        log(f"Creating snapshot (dry-run) via {manager}...")
        log(f"  would run: {' '.join(sudo_cmd)}")
        return SnapshotResult(True, None, f"dry-run snapshot via {manager}")

    log(f"Creating system snapshot via {manager}...")
    log(f"  $ {' '.join(sudo_cmd)}")
    # explicit snapshot creation is the 'explicitly needed' privileged path
    cp = _run_root(cmd, allow_privileged=True)
    if cp.returncode != 0:
        msg = (cp.stderr or cp.stdout or f"snapshot creation failed (exit {cp.returncode})").strip()
        log(f"  {msg}")
        _LOGGER.error("snapshot creation failed exit=%s via %s", cp.returncode, manager)
        log_error(Exception(msg), context="snapshots.create", pkg=pkg)
        return SnapshotResult(False, None, msg)

    log("  snapshot created")
    created_id = _parse_created_snapshot_id(cp.stdout or "", manager)
    snaps = list_snapshots(manager=manager)
    snap: Snapshot | None = None
    if created_id:
        for s in snaps:
            if s.id == created_id:
                snap = s
                break
    if snap is None and snaps:
        snap = snaps[0]
    if snap is None:
        snap = Snapshot(
            manager=manager,
            id=created_id,
            timestamp="",
            description=comment,
            tags=["O"],
            root=None,
            includes_home=False,
        )
    snap.description = comment
    return SnapshotResult(True, snap, "snapshot created")


def _parse_created_snapshot_id(output: str, manager: str) -> str:
    """Best-effort parse of the created snapshot id from manager stdout."""
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        if manager == "snapper":
            m = re.search(r"#(\d+)", line) or re.fullmatch(r"(\d+)", line)
            if m:
                return m.group(1)
        elif manager == "timeshift":
            m = _TS_RE.search(line)
            if m:
                return m.group(0)
    return ""


# ---------------------------------------------------------------------------
# snapshot listing (robust, sudo, validated, never raises)
# ---------------------------------------------------------------------------


def _timeshift_list() -> list[Snapshot]:
    """Parse ``timeshift --list`` output. Requires admin; uses sudo.

    Only accepts lines containing a `YYYY-MM-DD_HH-MM-SS` timestamp; header
    lines, `Application needs admin access.`, blanks are skipped. No-raise.
    """
    snaps: list[Snapshot] = []
    try:
        cp = _run_root(["timeshift", "--list"], capture=True)
    except Exception:
        return snaps
    if cp.returncode != 0:
        return snaps
    for line in (cp.stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _TS_RE.search(line)
        if not m:
            continue  # skip headers / error lines / non-snapshot lines
        ts = m.group(0)
        snaps.append(
            Snapshot(
                manager="timeshift",
                id=ts,
                timestamp=ts,
                description="timeshift snapshot",
                tags=["O"],
                root=None,
                includes_home=False,
                kind="timeshift",
            )
        )
    return snaps


def _csv_rows(text: str) -> list[list[str]]:
    """CSV-aware row parse (quoted fields, embedded commas)."""
    rows = []
    try:
        for row in csv.reader(io.StringIO(text)):
            if row:
                rows.append([c.strip() for c in row])
    except Exception:
        return []
    return rows


def _snapper_list() -> list[Snapshot]:
    """List snapper snapshots for every config. sudo; CSV-aware; no-raise."""
    snaps: list[Snapshot] = []
    try:
        cp = _run_root(["snapper", "--csvout", "list-configs"], capture=True)
    except Exception:
        return snaps
    if cp.returncode != 0:
        return snaps
    rows = _csv_rows(cp.stdout or "")
    configs = []  # (name, subvolume)
    for row in rows:
        if not row or row[0].startswith("#"):
            continue
        if row[0].lower() in ("config", "name"):
            continue
        name = row[0]
        subvol = row[1] if len(row) > 1 else "/"
        configs.append((name, subvol or "/"))
    for cfg, subvol in configs:
        try:
            lp = _run_root(["snapper", "-c", cfg, "--csvout", "list"], capture=True)
        except Exception:
            continue
        if lp.returncode != 0:
            continue
        lines = [r for r in _csv_rows(lp.stdout or "")]
        if not lines:
            continue
        header = [c.lower() for c in lines[0]]

        def col(names, row, default=""):
            for n in names:
                if n in header and header.index(n) < len(row):
                    return row[header.index(n)]
            return default

        # real snapper uses `number`; some versions `id`
        try:
            id_idx = header.index("number")
        except ValueError:
            try:
                id_idx = header.index("id")
            except ValueError:
                continue
        for row in lines[1:]:
            if len(row) <= id_idx:
                continue
            sid = row[id_idx].strip()
            if not sid:
                continue
            # snapper id 0 = "current" live system; not a snapshot
            if sid == "0" or sid.lower() == "current":
                continue
            ts = col(["timestamp", "date"], row, sid)
            desc = col(["description"], row, "")
            typ = col(["type"], row, "")
            clean = col(["cleanup"], row, "")
            tags = [t for t in (clean,) if t]
            snaps.append(
                Snapshot(
                    manager="snapper",
                    id=sid,
                    timestamp=ts,
                    description=desc,
                    tags=tags,
                    root=None,
                    includes_home=False,
                    config=cfg,
                    base=subvol or "/",
                    kind=typ,
                )
            )
    return snaps


def _ts_sort_key(s: Snapshot) -> tuple:
    # real timestamp first; numeric-id tiebreak (not string sort)
    try:
        n = int(s.id)
    except (ValueError, TypeError):
        n = -1
    return (s.timestamp or "", n, s.id)


def list_snapshots(manager: str | None = None) -> list[Snapshot]:
    """Return snapshots newest first. Never raises; [] on any error."""
    try:
        managers = [manager] if manager else available_managers()
        all_snaps: list[Snapshot] = []
        if "timeshift" in managers:
            all_snaps.extend(_timeshift_list())
        if "snapper" in managers:
            all_snaps.extend(_snapper_list())
        seen: set[tuple[str, str, str]] = set()
        unique: list[Snapshot] = []
        for s in all_snaps:
            # P1-C3: snapper multi-config ids collide across configs; key on config too.
            key = (s.manager, s.config or "", s.id)
            if key in seen:
                continue
            seen.add(key)
            unique.append(s)
        unique.sort(key=_ts_sort_key, reverse=True)
        return unique
    except Exception as exc:
        _LOGGER.error("list_snapshots failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# snapshot root + base
# ---------------------------------------------------------------------------


def _timeshift_snapshot_base_dir() -> list[Path]:
    """Candidate timeshift snapshot parents (config-aware)."""
    dirs = [
        Path("/timeshift/snapshots"),
        Path("/timeshift-btrfs/snapshots"),
        Path("/timeshift-btrfs"),
        Path("/timeshift"),
    ]
    # timeshift mounts backup device at /run/timeshift/<pid>/backup
    try:
        import glob as _glob

        for m in _glob.glob("/run/timeshift/*/backup"):
            mp = Path(m)
            for sub in ("timeshift-btrfs/snapshots", "timeshift/snapshots", "snapshots", "timeshift-btrfs", ""):
                dirs.append(mp / sub if sub else mp)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_timeshift_snapshot_base_dir", _exc)
    # also scan mounted backups from /proc/self/mounts
    try:
        with open("/proc/self/mounts", "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and (parts[1].startswith("/run/timeshift") or parts[1].startswith("/timeshift")):
                    mp = Path(parts[1].replace("\\040", " "))
                    for sub in ("timeshift-btrfs/snapshots", "timeshift/snapshots", "snapshots", "timeshift-btrfs", ""):
                        dirs.append(mp / sub if sub else mp)
    except OSError:
        pass
    # read timeshift.json snapshot location
    for cfg in (Path("/etc/timeshift/timeshift.json"),):
        try:
            import json

            data = json.loads(cfg.read_text(encoding="utf-8"))
            for k in ("snapshot_location", "snapshot_device", "backup_device", "parent_device"):
                v = data.get(k)
                if isinstance(v, str) and v.startswith("/"):
                    dirs.append(Path(v) / "timeshift" / "snapshots")
                    dirs.append(Path(v) / "snapshots")
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_timeshift_snapshot_base_dir", _exc)
    # dedup
    out, seen = [], set()
    for d in dirs:
        if str(d) not in seen:
            seen.add(str(d))
            out.append(d)
    return out


def _path_exists(p: Path) -> bool:
    """exists or is symlink; falls back to privileged `test`. No-raise."""
    try:
        if p.exists() or p.is_symlink():
            return True
    except OSError:
        pass
    try:
        if _run_root(["test", "-e", str(p)]).returncode == 0:
            return True
        if _run_root(["test", "-L", str(p)]).returncode == 0:
            return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_path_exists", _exc)
    return False


def snapshot_root(snapshot: Snapshot) -> str | None:
    """Resolve filesystem root of a snapshot. No-raise; None if unavailable.

    Snapshot root mirrors `snapshot.base` (see `snapshot_base`). Honors explicit
    `snapshot.root`. timeshift rsync `/timeshift/snapshots/<ts>/localhost`;
    timeshift btrfs `/timeshift-btrfs/snapshots/<ts>/@`(+`@home`); snapper
    `<subvol-parent>/.snapshots/<id>/snapshot` honoring `SUBVOLUME`.
    """
    try:
        if getattr(snapshot, "root", None):
            return snapshot.root
        if snapshot.manager == "timeshift":
            ts = snapshot.id or snapshot.timestamp
            for base_dir in _timeshift_snapshot_base_dir():
                rsync_root = base_dir / ts / "localhost"
                if rsync_root.exists():
                    return str(rsync_root)
                btrfs_root = base_dir / ts / "@"
                if btrfs_root.exists():
                    return str(btrfs_root)
                home_root = base_dir / ts / "@home"
                if home_root.exists():
                    return str(home_root)
                # timeshift btrfs snapshot subvolume dir named by ts
                direct = base_dir / ts
                if (direct / "@").exists():
                    return str(direct / "@")
                if (direct / "localhost").exists():
                    return str(direct / "localhost")
            return None
        if snapshot.manager == "snapper":
            subvol = snapshot.base or "/"
            cfg_name = getattr(snapshot, "config", None) or snapshot.id
            cfg_path = Path(f"/etc/snapper/configs/{cfg_name}")
            try:
                for line in cfg_path.read_text(encoding="utf-8").splitlines():
                    if line.strip().startswith("SUBVOLUME="):
                        subvol = line.split("=", 1)[1].strip().strip('"') or subvol
                        break
            except OSError:
                pass
            snap_subvol = Path(subvol or "/")
            root = snap_subvol.parent / ".snapshots" / snapshot.id / "snapshot"
            candidates = [
                Path(f"/.snapshots/{snapshot.id}/snapshot"),
                root,
                snap_subvol / ".snapshots" / snapshot.id / "snapshot",
            ]
            for cand in candidates:
                if _path_exists(cand):
                    return str(cand)
            return None
    except Exception as exc:
        _LOGGER.error("snapshot_root failed: %s", exc)
    return None


def snapshot_base(snapshot: Snapshot) -> str:
    """Real filesystem path the snapshot root mirrors. Default `/`."""
    base = getattr(snapshot, "base", "/") or "/"
    if snapshot.manager == "timeshift":
        return "/"
    # snapper snapshot root mirrors SUBVOLUME
    try:
        if not getattr(snapshot, "root", None):
            cfg_name = getattr(snapshot, "config", None) or snapshot.id
            cfg_path = Path(f"/etc/snapper/configs/{cfg_name}")
            for line in cfg_path.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("SUBVOLUME="):
                    v = line.split("=", 1)[1].strip().strip('"')
                    if v:
                        return v
    except OSError:
        pass
    return base or "/"


def snapshot_journal_dict(snapshot: Snapshot | None) -> dict[str, Any] | None:
    """Render a snapshot as a journal `snapshot` record (or None)."""
    if snapshot is None:
        return None
    return {
        "manager": snapshot.manager,
        "id": snapshot.id,
        "timestamp": snapshot.timestamp,
        "description": snapshot.description,
        "config": snapshot.config,
        "root": snapshot.root,
        "base": snapshot_base(snapshot),
        "includes_home": snapshot.includes_home,
    }


# ---------------------------------------------------------------------------
# capability detection: does this system support snapshots?
# ---------------------------------------------------------------------------


def _fs_type_for(path: Path) -> str | None:
    """Filesystem type of the mount containing *path*. No-raise."""
    try:
        p = path
        while not p.exists() and p != p.parent:
            p = p.parent
        rp = p.resolve()
        # /proc/self/mounts: find longest matching mountpoint
        best = None
        try:
            with open("/proc/self/mounts", "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 3:
                        mp = parts[1].replace("\\040", " ")
                        fst = parts[2]
                        if str(rp) == mp or str(rp).startswith(mp.rstrip("/") + "/") or mp == "/":
                            if best is None or len(mp) > len(best[0]):
                                best = (mp, fst)
        except OSError:
            best = None
        if best:
            return best[1]
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_fs_type_for", _exc)
    try:
        cp = subprocess.run(
            ["findmnt", "-no", "FSTYPE", "--target", str(path)], check=False, capture_output=True, text=True, timeout=5
        )
        out = (cp.stdout or "").strip()
        if cp.returncode == 0 and out:
            return out.splitlines()[0].strip()
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_fs_type_for", _exc)
    return None


def _fs_snapshots_kind(fs: str | None) -> str:
    if not fs:
        return "unknown"
    f = fs.lower()
    if f in ("btrfs", "zfs", "nilfs2", "bcachefs"):
        return "native"
    if f in ("ext4", "ext3", "ext2", "xfs", "f2fs", "vfat", "ntfs", "exfat", "tmpfs", "overlay"):
        return "rsync-only"
    return "no"


def _delete_snapshot(snap: Snapshot) -> bool:
    """Delete a snapshot (probe cleanup). No-raise."""
    try:
        if snap.manager == "snapper":
            cfg = snap.config or "root"
            return _run_root(["snapper", "-c", cfg, "delete", snap.id]).returncode == 0
        if snap.manager == "timeshift":
            return _run_root(["timeshift", "--delete", "--snapshot", snap.id]).returncode == 0
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_delete_snapshot", _exc)
    return False


def _probe_create(manager: str) -> tuple[bool, str]:
    """Actually create + delete a probe snapshot. No-raise."""
    try:
        before = {(s.manager, s.config or "", s.id) for s in list_snapshots(manager=manager)}
        res = create_snapshot("support-probe", manager=manager, log=lambda *a: None)
        if not res.ok:
            return False, res.message or "probe create failed"
        snap = res.snapshot
        after = list_snapshots(manager=manager)
        # find newly created
        created = None
        for s in after:
            if (s.manager, s.config or "", s.id) not in before:
                created = s
                break
        if created is None:
            created = snap
        if created is not None:
            _delete_snapshot(created)
        return True, "probe create succeeded"
    except Exception as exc:
        return False, f"probe create failed: {exc}"


def snapshot_support(
    manager: str | None = None, roots: list[str] | None = None, probe_create: bool = False
) -> SnapshotCapability:
    """Report whether snapshots are available + recovery-ready. No-raise.

    Distinguishes `no manager` vs `manager present but unconfigured` vs
    `filesystem can't snapshot`. Never `shutil.which`-only; never silent.
    """
    cap = SnapshotCapability()
    reasons: list[str] = []
    try:
        avail = available_managers()
        cap.available_managers = list(avail)
        chosen = manager or _configured_manager()
        cap.manager = chosen
        cap.manager_available = bool(chosen and chosen in avail)
        if not avail:
            reasons.append("no snapshot manager installed (timeshift/snapper)")
        elif not cap.manager_available:
            reasons.append(f"manager {chosen!r} not installed; available={avail}")

        check_paths = [Path(p) for p in (roots or ["/"])]
        fs = _fs_type_for(check_paths[0])
        cap.fs_type = fs
        cap.fs_snapshots = _fs_snapshots_kind(fs)
        cap.snapshot_fs = cap.fs_snapshots == "native"
        if cap.fs_snapshots == "no":
            reasons.append(f"filesystem {fs} cannot snapshot; no manager can")
        elif cap.fs_snapshots == "rsync-only":
            reasons.append(f"filesystem {fs}: no native FS snapshots; rsync-mode only")

        if chosen:
            cap.manager_version = _manager_version(chosen)

        # privilege
        cap.privileged = _privileged()
        if not cap.privileged:
            reasons.append("not privileged; listing/creation need root/sudo (listing runs unprivileged first)")

        # configured?
        if chosen == "timeshift":
            try:
                import json

                cfg = json.loads(Path("/etc/timeshift/timeshift.json").read_text(encoding="utf-8"))
                cap.configured = bool(cfg.get("backup_device_uuid") or cfg.get("parent_device_uuid"))
                # snapshot dir
                for d in _timeshift_snapshot_base_dir():
                    if d.exists():
                        cap.snapshot_dir = str(d)
                        cap.snapshot_dir_writable = os.access(d, os.W_OK)
                        break
                if not cap.configured:
                    reasons.append("timeshift not configured (no backup_device_uuid); run timeshift setup")
                if not cap.snapshot_dir:
                    reasons.append("timeshift snapshot directory not mounted/found")
            except Exception as exc:
                reasons.append(f"timeshift config unreadable: {exc}")
        elif chosen == "snapper":
            try:
                cp = _run_root(["snapper", "--csvout", "list-configs"], capture=True)
                rows = _csv_rows(cp.stdout or "")
                cfgs = [r[0] for r in rows if r and not r[0].startswith("#") and r[0].lower() not in ("config", "name")]
                cap.configured = bool(cfgs)
                if cap.configured:
                    # snapshot dir for first config
                    subvol = "/"
                    try:
                        for line in Path(f"/etc/snapper/configs/{cfgs[0]}").read_text(encoding="utf-8").splitlines():
                            if line.strip().startswith("SUBVOLUME="):
                                subvol = line.split("=", 1)[1].strip().strip('"') or "/"
                                break
                    except OSError:
                        pass
                    sd = Path(subvol).parent / ".snapshots"
                    cap.snapshot_dir = str(sd)
                    cap.snapshot_dir_writable = sd.exists() and os.access(sd, os.W_OK)
                    if not sd.exists():
                        reasons.append(f"snapper .snapshots dir not found: {sd}")
                else:
                    reasons.append("snapper has no configs; run snapper create-config")
            except Exception as exc:
                reasons.append(f"snapper list-configs failed: {exc}")

        # listing + root + readiness
        try:
            snaps = list_snapshots(manager=chosen) if chosen else []
            cap.list_ok = True
            if snaps:
                cap.root_resolvable = any(snapshot_root(s) is not None for s in snaps)
                cap.restore_ready = cap.root_resolvable
                if not cap.root_resolvable:
                    reasons.append("snapshots listed but snapshot_root cannot resolve a snapshot dir")
            else:
                reasons.append("no snapshots listed (list_ok but empty; may need privilege or none exist)")
        except Exception as exc:
            cap.list_ok = False
            reasons.append(f"list_snapshots failed: {exc}")

        cap.create_would_succeed = (
            cap.manager_available
            and cap.privileged
            and (cap.snapshot_fs or chosen == "timeshift")
            and (cap.configured is not False)
        )
        # `configured` unknown-False shouldn't hard-fail rsync timeshift
        if chosen == "timeshift" and not cap.snapshot_fs:
            cap.create_would_succeed = cap.manager_available and cap.privileged and cap.configured
        if not cap.privileged:
            cap.create_would_succeed = False
            reasons.append("creation not verified: not privileged")
        if cap.fs_snapshots == "no":
            cap.create_would_succeed = False

        # optional real probe-create
        if probe_create and cap.manager_available and chosen:
            ok_probe, why = _probe_create(chosen)
            if ok_probe:
                cap.create_would_succeed = True
            else:
                cap.create_would_succeed = False
                cap.reasons.append(f"probe-create failed: {why}")
        cap.reasons = reasons + ([r for r in cap.reasons if r not in reasons])
        cap.recommended = (
            chosen
            if cap.create_would_succeed
            else ("no-snapshot-trash" if not cap.manager_available else "fix-configuration")
        )
        return cap
    except Exception as exc:  # never raise
        cap.reasons.append(f"snapshot_support failed: {exc}")
        cap.reasons.extend(reasons)
        return cap


# ---------------------------------------------------------------------------
# restore
# ---------------------------------------------------------------------------


def _is_within_allowed_root(path: Path) -> bool:
    return is_within_allowed(path, all_roots(True))


def _restore_backup_root() -> Path:
    return (
        Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        / "package-purger"
        / "restore-backup"
    )


def _unique_name(directory: Path, name: str) -> str:
    candidate = name
    i = 1
    while _lexists(directory / candidate):
        candidate = f"{name}.{i}"
        i += 1
    return candidate


def _safe_copy2(src: Path, dst: Path) -> None:
    """copy2 to a NEW dst with O_NOFOLLOW/O_EXCL; no write-through; metadata."""
    # CLEANUP de-dup: shared trash._safe_copy2
    from .trash import _safe_copy2 as _safe_copy2_impl

    return _safe_copy2_impl(src, dst)


def _copy_safe(src: Path, dst: Path) -> None:
    # CLEANUP de-dup: shared trash._copy_safe
    from .trash import _copy_safe as _copy_safe_impl

    return _copy_safe_impl(src, dst)


def _remove_path(p: Path) -> None:
    """Remove file/symlink/dir. No-raise."""
    try:
        if p.is_symlink() or not p.is_dir():
            p.unlink()
        else:
            shutil.rmtree(p)
    except FileNotFoundError:
        pass


def _lexists(p: Path) -> bool:
    return os.path.lexists(str(p))


def _locate_source(root_path: Path, base: Path, tp: Path) -> Path | None:
    """Locate source inside snapshot root. Confined to root. No-raise.

    Uses lexical target path (not symlink-resolved). Restoring a snapshot
    symlink reads `os.readlink` only; snapshot-internal symlinks are not
    followed outside root for *reading contents*.
    """
    try:
        try:
            base_resolved = base.resolve()
        except OSError:
            base_resolved = base
        try:
            rel = tp.relative_to(base_resolved)
        except ValueError:
            return None
        # no traversal inside snapshot
        if any(part == ".." for part in rel.parts):
            return None
        cand = root_path / rel
        if not _path_exists(cand):
            return None
        root_resolved = root_path.resolve()
        # symlink at candidate: restoring the link, not reading target
        if cand.is_symlink():
            return cand
        # confinement: resolved source under resolved root; don't escape
        try:
            cand.resolve().relative_to(root_resolved)
        except ValueError:
            return None
        return cand
    except Exception:
        return None


def _apply_metadata(src: Path, dst: Path) -> None:
    """Best-effort reapply mode/mtime (and uid/gid when privileged). No-raise."""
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
    try:
        if _privileged():
            os.chown(dst, st.st_uid, st.st_gid, follow_symlinks=False)
    except (OSError, NotImplementedError, AttributeError):
        pass


def restore_paths(
    snapshot: Snapshot,
    paths: list[str],
    dry_run: bool = False,
    replace: bool = False,
    merge: bool = False,
    should_stop=None,
) -> list[tuple[str, bool, str]]:
    """Restore *paths* from *snapshot*.

    Refuses protected + outside-allowed targets; refuses to overwrite unless
    `replace=True`; with replace, current target is copied to `restore-backup`
    then removed then atomically replaced (exact restore; `merge=True` merges
    directories instead). Symlinks restored as symlinks, never followed for
    writing; source confined to snapshot root; never privileged. Per-path
    `(path, ok, message)`. Never raises for a single path.
    """
    root = snapshot_root(snapshot)
    results: list[tuple[str, bool, str]] = []
    if root is None:
        for p in paths:
            results.append((p, False, f"snapshot root unavailable for {snapshot.manager} {snapshot.id}"))
        return results
    root_path = Path(root)
    try:
        base_path = Path(snapshot_base(snapshot))
    except Exception:
        base_path = Path("/")
    backup_root = _restore_backup_root()

    for target in paths:
        if should_stop is not None and should_stop():
            results.append((target, False, "cancelled"))
            break
        try:
            raw = os.path.expanduser(str(target))
            tp = Path(os.path.normpath(raw))
            if not tp.is_absolute():
                tp = Path(os.path.abspath(str(tp)))
            # safety on resolved target
            if not _is_within_allowed_root(tp):
                results.append((target, False, "refused (not within an allowed root)"))
                continue
            if is_protected(tp):
                results.append((target, False, "refused (protected path)"))
                continue
            # resolve target for source mapping (parent may contain symlinks)
            try:
                tp_resolved = tp.resolve()
            except OSError:
                tp_resolved = tp
            # re-verify on resolved target
            if not _is_within_allowed_root(tp_resolved) or is_protected(tp_resolved):
                results.append((target, False, "refused (protected/outside-allowed after resolve)"))
                continue

            src = _locate_source(root_path, base_path, tp)
            if src is None:
                results.append((target, False, "not present in snapshot"))
                continue

            target_exists = _lexists(tp)
            if target_exists and not replace:
                results.append((target, False, "refused (existing path, use --replace)"))
                continue
            if dry_run:
                results.append((target, True, f"dry-run: would restore {src} -> {tp}"))
                continue

            # backup existing target (symlink-aware; capture link + target we'd clobber)
            if target_exists:
                backup_root.mkdir(parents=True, exist_ok=True)
                backup_root.chmod(0o700)
                bak = backup_root / _unique_name(backup_root, f"{tp.name}.{int(time.time())}.{os.getpid()}")
                _copy_safe(tp, bak)
                try:
                    bak.chmod(0o700)
                except OSError:
                    pass

            # parent
            parent = tp.parent
            try:
                parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                results.append((target, False, "refused (cannot create parent directory)"))
                continue
            # parent must not escape allowed roots after symlink resolution
            try:
                pr = parent.resolve()
            except OSError:
                pr = parent
            if is_protected(pr):
                results.append((target, False, "refused (parent outside allowed/protected)"))
                continue
            if not os.access(parent, os.W_OK):
                results.append(
                    (target, False, "refused (target directory not writable; not running privileged restore)")
                )
                continue

            is_dir_src = src.is_dir() and not src.is_symlink()
            # merge mode: keep existing target dir, merge snapshot over it
            if merge and is_dir_src and _lexists(tp) and tp.is_dir() and not tp.is_symlink():
                shutil.copytree(src, tp, symlinks=True, dirs_exist_ok=True)
                _apply_metadata(src, tp)
                if _lexists(tp):
                    results.append((target, True, "restored (merged)"))
                else:
                    results.append((target, False, "merge verification failed"))
                continue

            # remove existing target after backup (exact restore; no write-through)
            if _lexists(tp):
                _remove_path(tp)

            # atomic restore via temp sibling
            tmp = parent / f".pp-restore-{os.getpid()}-{int(time.time() * 1000)}-{tp.name}"
            _remove_path(tmp)
            try:
                if src.is_symlink():
                    os.symlink(os.readlink(src), tmp)
                elif src.is_dir():
                    shutil.copytree(src, tmp, symlinks=True)
                else:
                    _safe_copy2(src, tmp)
                _apply_metadata(src, tmp)
                os.replace(tmp, tp)
            except Exception:
                _remove_path(tmp)
                raise

            # post-verify
            if not _lexists(tp):
                results.append((target, False, "restored but verification failed (target missing)"))
                continue
            # make writable best-effort (NOT sudo); honest, ignore rc
            try:
                if not tp.is_symlink() and not os.access(tp, os.W_OK):
                    os.chmod(tp, 0o600 if not tp.is_dir() else 0o700)
            except OSError:
                pass
            results.append((target, True, "restored"))
        except Exception as exc:  # keep going per-path
            _LOGGER.error("restore failed %s: %s", target, exc)
            log_error(exc, context="snapshots.restore", path=target)
            results.append((target, False, str(exc)))
    return results
