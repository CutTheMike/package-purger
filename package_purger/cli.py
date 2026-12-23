"""Command-line interface."""

from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    # Running this file directly puts package_purger/ on sys.path, where
    # logging.py would shadow the standard library. Drop that entry first.
    _here = _Path(__file__).resolve().parent
    _clean = []
    for _entry in _sys.path:
        try:
            if _Path(_entry or ".").resolve() == _here:
                continue
        except OSError:
            pass
        _clean.append(_entry)
    _sys.path[:] = _clean
    _sys.path.insert(0, str(_here.parent))
    __package__ = "package_purger"

import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__
from . import appimage, i18n, operations, os_detect, pacman, snapshots, trash, journal, paths, update_check
from . import text as ui_text
from .i18n import _
from .log_setup import setup_logging, get_logger, log_action, install_excepthook, tail_log, clear_log, get_log_file


def confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    ans = input(_("%(prompt)s [y/N] ") % {"prompt": prompt}).strip().lower()
    return ans in ("y", "yes")


def cmd_remove(args) -> int:
    log_action("remove", packages=args.packages, dry_run=args.dry_run, yes=args.yes, deep=getattr(args, "deep", False))
    # AppImage auto-detect / explicit
    remaining = []
    rc = 0
    for pkg in args.packages:
        if getattr(args, "appimage", False) or (
            not pacman.is_installed(pkg) and not _flatpak_installed(pkg) and appimage.find_appimages(pkg)
        ):
            if not args.dry_run and not args.yes and not sys.stdin.isatty():
                print(_("package-purger: re-run with --yes to purge %(name)r as an AppImage") % {"name": pkg}, file=sys.stderr)
                rc = 1
                continue
            if not getattr(args, "appimage", False) and not args.yes and not args.dry_run:
                if not sys.stdin.isatty():
                    print(_("package-purger: AppImage found for %(name)r; re-run with --yes to purge it") % {"name": pkg}, file=sys.stderr)
                    rc = 1
                    continue
                ans = input(_("AppImage found for %(name)r. Purge as AppImage? [y/N] ") % {"name": pkg}).strip().lower()
                if not ans.startswith("y"):
                    remaining.append(pkg)
                    continue
            # snapshot handling
            create_snapshot = args.snapshot
            if not args.no_snapshot and not args.dry_run and not create_snapshot and sys.stdin.isatty():
                ans = input(_("Create a system snapshot before purging? [y/N] ")).strip().lower()
                create_snapshot = ans.startswith("y")
            snapshot_journal = None
            if create_snapshot:
                snap_result = snapshots.create_snapshot(pkg, dry_run=args.dry_run)
                if not snap_result and not args.dry_run:
                    print(_("purge-package: snapshot creation failed; aborting %(name)s") % {"name": pkg})
                    rc = 1
                    continue
                snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
            r = appimage.purge(
                pkg,
                dry_run=args.dry_run,
                yes=True,
                deep=args.deep,
                trash=_trash_mode(args),
                snapshot=snapshot_journal,
            )
            if r:
                rc = r
            continue
        remaining.append(pkg)
    if remaining:
        # snapshot once for remaining pacman/flatpak packages
        create_snapshot = args.snapshot
        if not args.no_snapshot and not args.dry_run and not create_snapshot and sys.stdin.isatty() and remaining:
            ans = input(_("Create a system snapshot before purging? [y/N] ")).strip().lower()
            create_snapshot = ans.startswith("y")
        snapshot_journal = None
        if create_snapshot:
            snap_result = snapshots.create_snapshot(", ".join(remaining), dry_run=args.dry_run)
            if not snap_result and not args.dry_run:
                print(_("purge-package: snapshot creation failed; aborting"))
                return 1
            snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
        r = operations.remove_packages(
            remaining,
            include_system=not args.user_only,
            dry_run=args.dry_run,
            yes=args.yes,
            remove_orphans=args.remove_orphans,
            deep=args.deep,
            force_system=args.force_system,
            log=print,
            confirm=confirm,
            trash=_trash_mode(args),
            max_results=args.max_results,
            max_depth=args.max_depth,
            snapshot=snapshot_journal,
        )
        rc = rc or r
    return rc


def cmd_scan(args) -> int:
    log_action(
        "scan",
        all=args.all,
        user_only=args.user_only,
        deep=args.deep,
        max_results=args.max_results,
        max_depth=args.max_depth,
    )
    removed_leftovers, _unknown = operations.scan(
        include_system=not args.user_only,
        show_unknown=args.all,
        deep=args.deep,
        max_results=args.max_results,
        max_depth=args.max_depth,
        log=print,
    )
    total = sum(len(v) for v in removed_leftovers.values())
    if total >= args.max_results:
        print(
            _("package-purger: scan stopped after %(count)s; raise --max-results to see more")
            % {"count": ui_text.count(args.max_results, "result")}
        )
    return 0


def cmd_purge(args) -> int:
    log_action("purge", names=args.names, dry_run=args.dry_run, yes=args.yes, deep=args.deep)
    # appimage handling
    remaining = []
    rc = 0
    for name in args.names:
        if getattr(args, "appimage", False) or (
            not pacman.is_installed(name) and not _flatpak_installed(name) and appimage.find_appimages(name)
        ):
            if not args.dry_run and not args.yes and not sys.stdin.isatty():
                print(_("package-purger: re-run with --yes to purge %(name)r as an AppImage") % {"name": name}, file=sys.stderr)
                rc = 1
                continue
            if not getattr(args, "appimage", False) and not args.yes and not args.dry_run:
                if not sys.stdin.isatty():
                    print(
                        _("package-purger: AppImage found for %(name)r; re-run with --yes to purge it") % {"name": name},
                        file=sys.stderr,
                    )
                    rc = 1
                    continue
                ans = input(_("AppImage found for %(name)r. Purge as AppImage? [y/N] ") % {"name": name}).strip().lower()
                if not ans.startswith("y"):
                    remaining.append(name)
                    continue
            create_snapshot = args.snapshot
            if not args.no_snapshot and not args.dry_run and not create_snapshot and sys.stdin.isatty():
                ans = input(_("Create a system snapshot before purging? [y/N] ")).strip().lower()
                create_snapshot = ans.startswith("y")
            snapshot_journal = None
            if create_snapshot:
                snap_result = snapshots.create_snapshot(name, dry_run=args.dry_run)
                if not snap_result and not args.dry_run:
                    print(_("purge-package: snapshot creation failed; aborting %(name)s") % {"name": name})
                    rc = 1
                    continue
                snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
            r = appimage.purge(
                name,
                dry_run=args.dry_run,
                yes=True,
                deep=args.deep,
                trash=_trash_mode(args),
                snapshot=snapshot_journal,
            )
            if r:
                rc = r
            continue
        remaining.append(name)
    if remaining:
        create_snapshot = args.snapshot
        if not args.no_snapshot and not args.dry_run and not create_snapshot and sys.stdin.isatty() and remaining:
            ans = input(_("Create a system snapshot before purging? [y/N] ")).strip().lower()
            create_snapshot = ans.startswith("y")
        snapshot_journal = None
        if create_snapshot:
            snap_result = snapshots.create_snapshot(", ".join(remaining), dry_run=args.dry_run)
            if not snap_result and not args.dry_run:
                print(_("purge-package: snapshot creation failed; aborting"))
                return 1
            snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
        r = operations.purge_names(
            remaining,
            include_system=not args.user_only,
            dry_run=args.dry_run,
            yes=args.yes,
            deep=args.deep,
            force_system=args.force_system,
            log=print,
            confirm=confirm,
            trash=_trash_mode(args),
            max_results=args.max_results,
            max_depth=args.max_depth,
            snapshot=snapshot_journal,
        )
        rc = rc or r
    return rc


def _flatpak_installed(app_id: str) -> bool:
    # C22 de-dup: shared operations._flatpak_installed (app/ ref + memoize).
    return operations._flatpak_installed(app_id)


# Flatpak removal lives in operations._flatpak_remove; no direct `flatpak
# uninstall` from CLI/GUI. `_flatpak_installed` only checks `flatpak info`.


def cmd_self_uninstall(args) -> int:
    """Self-uninstall Package Purger (success only exits; failure returns 1)."""
    from . import self_uninstall

    dry = args.dry_run
    yes = args.yes
    install = self_uninstall.detect_install()

    kind = install.kind
    detail = f" ({install.detail})" if install.detail else ""
    print(_("Package Purger self-uninstall; detected installation: %(kind)s%(detail)s") % {"kind": kind, "detail": detail})
    if install.packages:
        print(_("Packages to remove: %(packages)s") % {"packages": ", ".join(install.packages)})
    if kind == "appimage":
        print(_("AppImage file is kept unless --appimage (delete-appimage) is given."))
    elif kind == "source":
        print(_("Source checkout: no package removal; app-owned data + optional leftovers only."))
    elif kind not in ("native", "pip", "pipx", "snap", "appimage", "source"):
        print(_("Unknown installation type; will only clean app-owned data + leftovers."))

    if not dry and not yes:
        if not sys.stdin.isatty():
            print(_("package-purger: re-run with --yes for non-interactive self-uninstall"), file=sys.stderr)
            return 1
        if not confirm(_("Uninstall Package Purger completely? This cannot be undone")):
            print(_("aborted"))
            return 1

    delete_appimage = bool(getattr(args, "appimage", False) or getattr(args, "delete_appimage", False))
    if kind == "appimage" and not delete_appimage and not dry and not yes and sys.stdin.isatty():
        delete_appimage = confirm(_("Also delete the AppImage file(s) you are using?"))

    remove_leftovers = bool(getattr(args, "leftovers", False))
    if getattr(args, "no_leftovers", False):
        remove_leftovers = False
    if remove_leftovers is None:
        remove_leftovers = False
    if remove_leftovers is False and not dry and not yes and sys.stdin.isatty() and not getattr(args, "no_leftovers", False):
        remove_leftovers = confirm(_("Also delete ALL app-owned scanner leftovers found by Package Purger?"))
    trash_mode = _trash_mode(args)

    result = self_uninstall.run_self_uninstall(
        remove_leftovers=remove_leftovers,
        delete_appimage=delete_appimage,
        remove_orphans=args.remove_orphans,
        include_system=not getattr(args, "user_only", False),
        deep=getattr(args, "deep", False),
        trash=trash_mode,
        snapshot=args.snapshot,
        sudo_password=None,
        dry_run=dry,
        max_results=getattr(args, "max_results", 200),
        max_depth=getattr(args, "max_depth", 3),
        log=print,
    )

    if dry:
        print(_("self-uninstall dry-run result: %(summary)s") % {"summary": result.summary()})
    else:
        print(_("self-uninstall result: %(summary)s") % {"summary": result.summary()})
    for err in result.errors:
        print(_("error: %(error)s") % {"error": err}, file=sys.stderr)
    if not result.ok:
        print(_("self-uninstall did not fully complete; nothing was hidden. app remains usable."), file=sys.stderr)
        return 1
    if dry:
        print(_("dry-run: no changes made"))
        return 0
    kept = _(" AppImage file kept.") if kind == "appimage" and not delete_appimage else ""
    print(_("Package Purger uninstalled.") + kept)
    # CLI process exits here; no separate 'close app' step is needed.
    return 0


def cmd_orphans(args) -> int:
    log_action("orphans", dry_run=args.dry_run, yes=args.yes)
    force_system = bool(getattr(args, "force_system", False))
    trash = _trash_mode(args)
    orphaned = pacman.orphans()
    unused_flatpak = operations.flatpak.unused_runtimes()
    if not orphaned and not unused_flatpak:
        print(_("No orphaned packages."))
        return 0
    if orphaned:
        print(_("Orphaned packages: %(packages)s") % {"packages": ", ".join(orphaned)})
    if unused_flatpak:
        print(_("Flatpak unused runtimes: %(runtimes)s") % {"runtimes": ", ".join(unused_flatpak)})
    if args.dry_run:
        return 0
    # C8: route orphan removal through operations; no pacman bypass.
    # `_confirm_force_system` + critical check + trash + no-bypass live in operations.
    rc = 0
    # snapshot support for orphans
    snapshot_journal = None
    create_snapshot = getattr(args, "snapshot", False) is True
    if (
        getattr(args, "no_snapshot", False) is not True
        and not args.dry_run
        and not create_snapshot
        and sys.stdin.isatty()
        and (orphaned or unused_flatpak)
    ):
        ans = input(_("Create a system snapshot before purging orphans? [y/N] ")).strip().lower()
        create_snapshot = ans.startswith("y")
    if create_snapshot and not args.dry_run:
        snap_result = snapshots.create_snapshot("orphans", dry_run=args.dry_run)
        if not snap_result:
            print(_("purge-package: snapshot creation failed; aborting orphans"))
            return 1
        snapshot_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
    if orphaned:
        rc = operations.remove_orphans(
            dry_run=args.dry_run,
            yes=args.yes,
            force_system=force_system,
            trash=trash,
            confirm=confirm,
            log=print,
            snapshot=snapshot_journal,
        )
    if unused_flatpak:
        if not args.yes and not sys.stdin.isatty():
            print(_("package-purger: not a tty; re-run with --yes"), file=sys.stderr)
            return rc or 1
        ok, msg = operations.flatpak.uninstall_unused(dry_run=False)
        print(_("remove unused Flatpak runtimes: %(message)s") % {"message": msg})
        if not ok:
            rc = 1
    return rc


def cmd_detect_os(args) -> int:
    info = os_detect.detect_os_info()
    if getattr(args, "json", False):
        import json

        print(json.dumps(info, indent=2, default=str))
        return 0
    print(_("OS type: %(value)s") % {"value": info["type"]})
    print(_("OS: %(value)s") % {"value": info["os"]})
    print(_("Distro: %(name)s (%(id)s)") % {"name": info["name"], "id": info["id"]})
    print(_("Arch-based: %(value)s") % {"value": info["arch_based"]})
    print(_("Pacman-based: %(value)s") % {"value": info["pacman_based"]})
    print(_("Package manager: %(value)s") % {"value": info["package_manager"]})
    print(_("Supported: %(value)s") % {"value": info["supported"]})
    return 0 if info["supported"] else 1


def cmd_logs(args) -> int:
    setup_logging(
        level=getattr(args, "log_level", None),
        log_file=getattr(args, "log_file", None),
        log_dir=getattr(args, "log_dir", None),
        console=getattr(args, "log_console", False),
    )
    if getattr(args, "clear", False):
        clear_log(getattr(args, "log_file", None))
        print(_("log cleared"))
        return 0
    if getattr(args, "path", False):
        print(get_log_file())
        return 0
    for line in tail_log(getattr(args, "tail", 50), getattr(args, "log_file", None)):
        print(line, end="")
    return 0


def cmd_update(args) -> int:
    """Check GitHub Releases for a newer version."""
    from .config import gui_settings

    action = getattr(args, "update_action", "check")
    if action != "check":
        return 1
    settings = gui_settings()
    if not bool(settings.get("check_updates", True)):
        method_info = {"method": "Unknown", "detail": None}
        try:
            from .install_method import detect_install_method

            method_info = detect_install_method()
        except Exception:
            pass
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "current": __version__,
                        "latest": None,
                        "available": False,
                        "url": None,
                        "asset": None,
                        "method": method_info.get("method", "Unknown"),
                        "error": "disabled",
                    },
                    indent=2,
                )
            )
        else:
            print(_("Update checks are disabled in Settings."), file=sys.stderr)
        return 1
    result = update_check.check_for_update(force=bool(getattr(args, "force", False)))
    if getattr(args, "json", False):
        method_name = result.method.get("method", "Unknown") if isinstance(result.method, dict) else str(result.method)
        print(
            json.dumps(
                {
                    "current": result.current,
                    "latest": result.latest or None,
                    "available": bool(result.available),
                    "url": result.url or None,
                    "asset": result.asset.name if result.asset is not None else None,
                    "method": method_name,
                    "error": result.error,
                },
                indent=2,
            )
        )
        return 0 if result.ok else 1
    if not result.ok:
        print(_("Could not check for updates: %(error)s") % {"error": result.error or "error"}, file=sys.stderr)
        return 1
    if not result.available:
        print(_("Up to date (v%(version)s).") % {"version": result.current})
        return 0
    print(_("Update available: v%(version)s") % {"version": result.latest})
    if result.url:
        print(result.url)
    os_info: object = None
    try:
        os_info = os_detect.detect_os()
    except Exception:
        os_info = {}
    asset_name = result.asset.name if result.asset is not None else None
    plan = update_check.update_plan(
        result.method,
        os_info,
        result.asset,
        file_path=asset_name,
    )
    hint = update_check.update_hint(plan)
    if hint:
        print(_("Install: %(hint)s") % {"hint": hint})
    if plan.note:
        print(plan.note)
    return 0


def cmd_snapshots(args) -> int:
    if args.snapshots_action == "list":
        snaps = snapshots.list_snapshots(manager=args.manager)
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "manager": s.manager,
                            "id": s.id,
                            "timestamp": s.timestamp,
                            "description": s.description,
                            "tags": s.tags,
                            "root": s.root,
                            "includes_home": s.includes_home,
                        }
                        for s in snaps
                    ],
                    indent=2,
                )
            )
            return 0
        if not snaps:
            print(_("No snapshots found."))
            return 0
        print(f"{_('Manager'):<10} {_('ID'):<24} {_('Timestamp'):<24} {_('Description')}")
        print("-" * 72)
        for s in snaps:
            print(f"{s.manager:<10} {s.id:<24} {s.timestamp:<24} {s.description}")
        return 0
    if args.snapshots_action == "status":
        cap = snapshots.snapshot_support(manager=args.manager, probe_create=bool(getattr(args, "probe_create", False)))
        data = {
            "manager_available": cap.manager_available,
            "manager": cap.manager,
            "manager_version": cap.manager_version,
            "available_managers": cap.available_managers,
            "fs_type": cap.fs_type,
            "fs_snapshots": cap.fs_snapshots,
            "snapshot_fs": cap.snapshot_fs,
            "configured": cap.configured,
            "snapshot_dir": cap.snapshot_dir,
            "snapshot_dir_writable": cap.snapshot_dir_writable,
            "privileged": cap.privileged,
            "list_ok": cap.list_ok,
            "root_resolvable": cap.root_resolvable,
            "create_would_succeed": cap.create_would_succeed,
            "restore_ready": cap.restore_ready,
            "recommended": cap.recommended,
            "reasons": cap.reasons,
        }
        if getattr(args, "json", False):
            print(json.dumps(data, indent=2))
            return 0
        print(
            _("manager: %(manager)s  available=%(available)s  version=%(version)s")
            % {"manager": cap.manager or "none", "available": cap.manager_available, "version": cap.manager_version or "?"}
        )
        print(_("available_managers: %(value)s") % {"value": cap.available_managers})
        print(_("filesystem: %(fs)s  snapshot_fs=%(snap_fs)s  fs_snapshots=%(fs_snap)s") % {"fs": cap.fs_type or "?", "snap_fs": cap.snapshot_fs, "fs_snap": cap.fs_snapshots})
        print(
            _("configured: %(configured)s  snapshot_dir=%(dir)s  writable=%(writable)s")
            % {"configured": cap.configured, "dir": cap.snapshot_dir or "?", "writable": cap.snapshot_dir_writable}
        )
        print(_("privileged: %(privileged)s  list_ok=%(list_ok)s  root_resolvable=%(root_resolvable)s") % {"privileged": cap.privileged, "list_ok": cap.list_ok, "root_resolvable": cap.root_resolvable})
        print(
            _("create_would_succeed: %(create)s  restore_ready=%(restore)s  recommended=%(recommended)s")
            % {"create": cap.create_would_succeed, "restore": cap.restore_ready, "recommended": cap.recommended}
        )
        for r in cap.reasons:
            print(f"  - {r}")
        return 0 if cap.create_would_succeed else 1
    if args.snapshots_action == "create":
        result = snapshots.create_snapshot(
            args.package or "manual", dry_run=args.dry_run, manager=args.manager, log=print
        )
        if result.ok:
            print(result.message)
            return 0
        print(result.message, file=sys.stderr)
        return 1
    return 1


def cmd_trash(args) -> int:
    if args.trash_action == "list":
        entries = trash.list_trash()
        if args.json:
            print(json.dumps(entries, indent=2))
            return 0
        if not entries:
            print(_("Trash is empty."))
            return 0
        print(f"{_('Kind'):<11} {_('Original path')}")
        print("-" * 72)
        for e in entries:
            print(f"{e['kind']:<11} {e.get('original')}")
        return 0
    if args.trash_action == "restore":
        ok, msg = trash.restore_trashed(args.path, replace=args.replace, dry_run=args.dry_run)
        print(msg)
        return 0 if ok else 1
    if args.trash_action == "empty":
        count = len(trash.list_trash())
        if not args.dry_run and not args.yes:
            if not sys.stdin.isatty():
                print(_("package-purger: not a tty; re-run with --yes"), file=sys.stderr)
                return 1
            if not confirm(_("Empty %(count)s trash entries? [y/N] ") % {"count": count}):
                return 1
        ok, msg = trash.empty_trash(dry_run=args.dry_run, replace=getattr(args, "replace", False))
        print(msg)
        return 0 if ok else 1
    return 1


def _snapshot_from_journal(snapshot: dict) -> "snapshots.Snapshot":
    """Build Snapshot propagating config + root + base + includes_home."""
    return snapshots.Snapshot(
        manager=snapshot.get("manager", ""),
        id=snapshot.get("id", ""),
        timestamp=snapshot.get("timestamp", ""),
        description=snapshot.get("description", ""),
        config=snapshot.get("config"),
        root=snapshot.get("root"),
        base=snapshot.get("base", "/") or "/",
        includes_home=bool(snapshot.get("includes_home", False)),
    )


def _find_snapshot_by_id(snapshot_id: str) -> dict | None:
    """Match snapper `config:id` or plain id; propagate config. No-raise."""
    want_cfg = None
    want_id = snapshot_id
    if ":" in snapshot_id:
        want_cfg, want_id = snapshot_id.split(":", 1)
    try:
        snaps = snapshots.list_snapshots()
    except Exception:
        return None
    cands = []
    for s in snaps:
        if s.id != want_id:
            continue
        if want_cfg is not None and (s.config or "") != want_cfg:
            continue
        cands.append(s)
    if not cands:
        return None
    s = cands[0]
    return snapshots.snapshot_journal_dict(s)


def _restore_paths_filtered(recover_paths: list[str], restore_system_paths: bool) -> list[str]:
    if restore_system_paths:
        return list(recover_paths)
    out = []
    for p in recover_paths:
        try:
            if paths.is_user_root(Path(p)):
                out.append(p)
        except Exception:
            continue
    return out


def _recover_replace_for_target(target: str, replace: bool, ow: str, dry: bool, args) -> bool:
    """Per-target replace honoring restore_overwrite (`ask` per-conflict)."""
    if ow == "never":
        return False
    if replace or ow == "always":
        return True
    if ow == "ask":
        try:
            if os.path.lexists(target):
                if dry:
                    return True
                if getattr(args, "yes", False) or getattr(args, "json", False):
                    return replace  # non-interactive: don't overwrite unless replace
                return confirm(_("Overwrite existing %(path)s? [y/N] ") % {"path": target})
        except Exception:
            return replace
    return replace


def cmd_recover(args) -> int:
    restore_system_paths = bool(getattr(args, "restore_system_paths", False))
    try:
        from .config import gui_settings

        restore_system_paths = restore_system_paths or bool(gui_settings().get("restore_system_paths", False))
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "cmd_recover", _exc)
    # restore_overwrite policy
    replace = bool(getattr(args, "replace", False))
    _ow = "ask"
    try:
        from .config import gui_settings

        _ow = gui_settings().get("restore_overwrite", "ask")
    except Exception:
        _ow = "ask"
    if _ow == "always":
        replace = True
    if _ow == "never":
        replace = False  # `never` wins over --replace

    if args.list:
        entries = journal.read_entries(limit=args.limit)
        entries = [e for e in entries if e.get("action", "delete") == "delete"]
        if not entries:
            print(_("No deletion journal entries."))
            return 0
        if args.json:
            print(json.dumps(entries, indent=2))
            return 0
        for e in entries:
            snap = e.get("snapshot") or {}
            trash_info = e.get("trash") or {}
            print(
                f"{e['timestamp']}  {e.get('mode'):<9}  "
                f"pkgs={e.get('packages')}  "
                f"snapshot={snap.get('manager')} {snap.get('id')}  "
                f"op={e.get('operation_id')}  restored={e.get('restored', False)}  "
                f"paths={len(e.get('paths', []))}"
            )
            for p in e.get("paths", []):
                extra = f"  trash={trash_info.get('location')}" if trash_info else ""
                print(f"    {p.get('path')}  ({p.get('kind')}, {p.get('size')} B){extra}")
        return 0

    if args.last or getattr(args, "operation", None):
        entries = [e for e in journal.read_entries() if e.get("action", "delete") == "delete"]
        if not entries:
            print(_("No deletion journal entries."))
            return 0
        if getattr(args, "operation", None):
            op_id = args.operation
            group = [e for e in entries if e.get("operation_id") == op_id]
        else:
            # last operation: newest entry's operation_id; restore whole op
            op_id = entries[0].get("operation_id")
            if op_id is None:
                group = [entries[0]]
            else:
                group = [e for e in entries if e.get("operation_id") == op_id]
        if not group:
            print(_("No matching journal entries."))
            return 0

        # snapshot override
        snapshot_override = None
        if getattr(args, "snapshot_id", None):
            snapshot_override = _find_snapshot_by_id(args.snapshot_id)
            if snapshot_override is None:
                print(_("snapshot %(snapshot)s not found") % {"snapshot": args.snapshot_id}, file=sys.stderr)
                return 1

        # collect per-path (entry,path)
        work = []
        for e in group:
            for p in e.get("paths", []):
                work.append((e, p))
        if not work:
            print(_("No paths in last journal entry."))
            return 0

        dry = bool(getattr(args, "dry_run", False))
        if not dry and not getattr(args, "yes", False) and not getattr(args, "json", False):
            n = len(work)
            if not sys.stdin.isatty():
                print(_("package-purger: not a tty; re-run with --yes"), file=sys.stderr)
                return 1
            if not confirm(_("Restore %(paths)s from journal? [y/N] ") % {"paths": ui_text.count(n, ui_text.PATH)}):
                print(_("aborted"))
                return 1

        all_results = []
        for e, p in work:
            target = p["path"]
            mode = e.get("mode", "permanent")
            # snapshot (override or recorded); propagate config+root
            snapshot = snapshot_override or e.get("snapshot")
            if snapshot is not None:
                snap_obj = _snapshot_from_journal(snapshot)
                # restore_system_paths scope
                if not _restore_paths_filtered([target], restore_system_paths):
                    ok, msg = False, "skipped (system path; restore_system_paths off)"
                else:
                    replace_t = _recover_replace_for_target(target, replace, _ow, dry, args)
                    r = snapshots.restore_paths(
                        snap_obj, [target], dry_run=dry, replace=replace_t, merge=bool(getattr(args, "merge", False))
                    )
                    ok, msg = (r[0][1], r[0][2]) if r else (False, "no result")
                src = f"snapshot {snap_obj.manager} {snap_obj.id}"
            elif mode == "trash":
                # CLI recover now restores trash-mode entries
                if not _restore_paths_filtered([target], restore_system_paths):
                    ok, msg = False, "skipped (system path; restore_system_paths off)"
                else:
                    tinfo = e.get("trash") or {}
                    replace_t = _recover_replace_for_target(target, replace, _ow, dry, args)
                    ok, msg = trash.restore_trashed(
                        target,
                        replace=replace_t,
                        dry_run=dry,
                        location=tinfo.get("location"),
                        op_id=tinfo.get("op_id"),
                        kind=tinfo.get("kind"),
                    )
                src = f"trash {((e.get('trash') or {}).get('location')) or ''}"
            else:
                ok, msg = False, "no snapshot recorded; reinstall package / use trash restore / provide --snapshot"
                src = "none"
            all_results.append((target, ok, msg))
            if not dry:
                try:
                    journal.record_restore(src, [target], mode, ok, msg, operation_id=e.get("operation_id"))
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "cmd_recover", _exc)
        if getattr(args, "json", False):
            print(json.dumps([{"path": p, "ok": ok, "message": msg} for p, ok, msg in all_results], indent=2))
        else:
            for p, ok, msg in all_results:
                print(
                    _("%(status)s: %(path)s  %(message)s")
                    % {"status": _("OK") if ok else _("FAIL"), "path": p, "message": msg}
                )
        return 0 if all(ok for _, ok, _ in all_results) else 1
    return 1


def _add_trash_options(parser: argparse.ArgumentParser) -> None:
    # Trash is the safe default; --permanent opts out explicitly.
    parser.set_defaults(trash=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--trash", action="store_true", help=_("move leftover files to the trash (default)"))
    group.add_argument("--permanent", action="store_true", help=_("delete leftover files permanently (opt-in)"))


def _trash_mode(args) -> bool:
    """Effective trash mode: trash is the default; --permanent opts out."""
    return bool(getattr(args, "trash", True)) and getattr(args, "permanent", False) is not True


def _add_logging_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("logging")
    group.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default=None,
        help=_("logging verbosity (default: INFO)"),
    )
    group.add_argument("--log-file", default=None, help=_("path to the log file"))
    group.add_argument("--log-dir", default=None, help=_("directory for log files"))
    group.add_argument("--log-console", action="store_true", help=_("also print logs to stderr"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="package-purger", description=_("Remove packages and all leftovers"))
    parser.add_argument(
        "--version",
        action="version",
        version=f"Package Purger {__version__}",
        help=_("Show the version and exit"),
    )
    _add_logging_options(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    p_remove = sub.add_parser("remove", help=_("Remove packages and purge leftovers"))
    p_remove.add_argument("packages", nargs="+")
    p_remove.add_argument("--dry-run", action="store_true")
    p_remove.add_argument("--yes", "-y", action="store_true")
    p_remove.add_argument("--user-only", action="store_true", help=_("Only user directories"))
    p_remove.add_argument("--remove-orphans", action="store_true")
    p_remove.add_argument("--deep", action="store_true", help=_("recursively search home for additional leftovers"))
    p_remove.add_argument("--force-system", action="store_true", help=_("allow purging critical system packages"))
    p_remove.add_argument("--snapshot", action="store_true", help=_("create a system snapshot before purging"))
    p_remove.add_argument("--no-snapshot", action="store_true", help=_("do not prompt for or create a system snapshot"))
    p_remove.add_argument("--appimage", action="store_true", help=_("treat target as an AppImage"))
    p_remove.add_argument("--max-results", type=int, default=200, help=_("maximum number of leftovers to report"))
    p_remove.add_argument("--max-depth", type=int, default=3, help=_("maximum directory depth for deep scans"))
    _add_trash_options(p_remove)
    _add_logging_options(p_remove)
    p_remove.set_defaults(func=cmd_remove)

    p_scan = sub.add_parser("scan", help=_("Detect leftovers of removed packages"))
    p_scan.add_argument("--all", action="store_true", help=_("Also show unmatched entries"))
    p_scan.add_argument("--user-only", action="store_true")
    p_scan.add_argument("--deep", action="store_true", help=_("recursively search home"))
    p_scan.add_argument("--max-results", type=int, default=200, help=_("maximum number of leftovers to report"))
    p_scan.add_argument("--max-depth", type=int, default=3, help=_("maximum directory depth for deep scans"))
    _add_logging_options(p_scan)
    p_scan.set_defaults(func=cmd_scan)

    p_purge = sub.add_parser("purge", help=_("Purge leftovers for names without uninstalling"))
    p_purge.add_argument("names", nargs="+")
    p_purge.add_argument("--dry-run", action="store_true")
    p_purge.add_argument("--yes", "-y", action="store_true")
    p_purge.add_argument("--user-only", action="store_true")
    p_purge.add_argument("--deep", action="store_true", help=_("recursively search home for additional leftovers"))
    p_purge.add_argument("--force-system", action="store_true", help=_("allow purging critical system packages"))
    p_purge.add_argument("--snapshot", action="store_true", help=_("create a system snapshot before purging"))
    p_purge.add_argument("--no-snapshot", action="store_true", help=_("do not prompt for or create a system snapshot"))
    p_purge.add_argument("--appimage", action="store_true", help=_("treat target as an AppImage"))
    p_purge.add_argument("--max-results", type=int, default=200, help=_("maximum number of leftovers to report"))
    p_purge.add_argument("--max-depth", type=int, default=3, help=_("maximum directory depth for deep scans"))
    _add_trash_options(p_purge)
    _add_logging_options(p_purge)
    p_purge.set_defaults(func=cmd_purge)

    p_orphans = sub.add_parser("orphans", help=_("Remove orphaned packages"))
    p_orphans.add_argument("--dry-run", action="store_true")
    p_orphans.add_argument("--yes", "-y", action="store_true")
    p_orphans.add_argument("--force-system", action="store_true", help=_("allow removing critical system packages"))
    p_orphans.add_argument("--snapshot", action="store_true", help=_("create a system snapshot before purging orphans"))
    p_orphans.add_argument("--no-snapshot", action="store_true", help=_("do not prompt for or create a system snapshot"))
    _add_trash_options(p_orphans)
    _add_logging_options(p_orphans)
    p_orphans.set_defaults(func=cmd_orphans)

    p_self = sub.add_parser(
        "self-uninstall",
        help=_("Uninstall Package Purger itself; app-owned data; optional scanner leftovers; closes on success"),
    )
    p_self.add_argument("--dry-run", action="store_true", help=_("show what would happen; change nothing"))
    p_self.add_argument("--yes", "-y", action="store_true", help=_("non-interactive; required when not a TTY"))
    leftovers = p_self.add_mutually_exclusive_group()
    leftovers.add_argument(
        "--leftovers",
        dest="leftovers",
        action="store_true",
        default=None,
        help=_("also delete app-owned scanner leftovers found by Package Purger"),
    )
    leftovers.add_argument("--no-leftovers", dest="no_leftovers", action="store_true", help=_("do not delete scanner leftovers (default)"))
    appimage_choice = p_self.add_mutually_exclusive_group()
    appimage_choice.add_argument(
        "--appimage",
        "--delete-appimage",
        dest="appimage",
        action="store_true",
        help=_("AppImage installs: also delete the AppImage file(s) (default: keep)"),
    )
    appimage_choice.add_argument(
        "--keep-appimage",
        dest="appimage",
        action="store_false",
        help=_("AppImage installs: keep the AppImage file (default)"),
    )
    p_self.set_defaults(appimage=False)
    p_self.add_argument("--remove-orphans", action="store_true", help=_("also remove orphaned packages (native only)"))
    p_self.add_argument("--user-only", action="store_true", help=_("only user directories for scanner leftovers"))
    p_self.add_argument("--deep", action="store_true", help=_("recursively search home for additional scanner leftovers"))
    p_self.add_argument("--snapshot", action="store_true", help=_("create a system snapshot before removing anything"))
    p_self.add_argument("--max-results", type=int, default=200, help=_("maximum number of scanner leftovers to report"))
    p_self.add_argument("--max-depth", type=int, default=3, help=_("maximum directory depth for deep scanner leftovers"))
    _add_trash_options(p_self)
    _add_logging_options(p_self)
    p_self.set_defaults(func=cmd_self_uninstall)

    p_detect = sub.add_parser("detect-os", help=_("Detect the host OS and package manager"))
    p_detect.add_argument("--json", action="store_true", help=_("Output as JSON"))
    _add_logging_options(p_detect)
    p_detect.set_defaults(func=cmd_detect_os)
    # aliases
    for alias in ("os", "info", "doctor"):
        sp = sub.add_parser(alias, help=_("Detect the host OS and package manager"))
        sp.add_argument("--json", action="store_true")
        _add_logging_options(sp)
        sp.set_defaults(func=cmd_detect_os)

    p_logs = sub.add_parser("logs", help=_("Show or manage application logs"))
    p_logs.add_argument("--path", action="store_true", help=_("Print the log file path"))
    p_logs.add_argument("--tail", type=int, default=50, help=_("Number of lines to show"))
    p_logs.add_argument("--clear", action="store_true", help=_("Truncate the log file"))
    _add_logging_options(p_logs)
    p_logs.set_defaults(func=cmd_logs)

    p_update = sub.add_parser("update", help=_("Check for application updates"))
    sp_update = p_update.add_subparsers(dest="update_action", required=True)
    p_update_check = sp_update.add_parser(
        "check",
        help=_("Check GitHub Releases for a newer version"),
        epilog=_("Exit codes: 0 = check succeeded; 1 = check failed or updates are disabled."),
    )
    p_update_check.add_argument("--json", action="store_true", help=_("Output as JSON"))
    p_update_check.add_argument("--force", action="store_true", help=_("Ignore the throttle and check now"))
    _add_logging_options(p_update_check)
    p_update_check.set_defaults(func=cmd_update)

    p_snapshots = sub.add_parser("snapshots", help=_("List and create system snapshots"))
    sp_snap = p_snapshots.add_subparsers(dest="snapshots_action", required=True)
    p_snap_list = sp_snap.add_parser("list", help=_("List snapshots"))
    p_snap_list.add_argument("--manager", help=_("timeshift or snapper"))
    p_snap_list.add_argument("--json", action="store_true")
    p_snap_list.set_defaults(func=cmd_snapshots)
    p_snap_create = sp_snap.add_parser("create", help=_("Create a system snapshot"))
    p_snap_create.add_argument("package", nargs="?", default="manual", help=_("package name for the snapshot comment"))
    p_snap_create.add_argument("--manager", help=_("timeshift or snapper"))
    p_snap_create.add_argument("--dry-run", action="store_true")
    p_snap_create.set_defaults(func=cmd_snapshots)
    p_snap_status = sp_snap.add_parser("status", help=_("Report snapshot capability / system support"))
    p_snap_status.add_argument("--manager", help=_("timeshift or snapper"))
    p_snap_status.add_argument("--json", action="store_true")
    p_snap_status.add_argument("--probe-create", action="store_true", help=_("actually create+delete a probe snapshot"))
    p_snap_status.set_defaults(func=cmd_snapshots)
    # alias
    sp_snap.add_parser("support", help=_("alias for status")).set_defaults(
        func=cmd_snapshots, snapshots_action="status", manager=None, json=True
    )

    p_trash = sub.add_parser("trash", help=_("List, restore, or empty the trash"))
    sp_trash = p_trash.add_subparsers(dest="trash_action", required=True)
    p_trash_list = sp_trash.add_parser("list", help=_("List trashed entries"))
    p_trash_list.add_argument("--json", action="store_true")
    p_trash_list.set_defaults(func=cmd_trash)
    p_trash_restore = sp_trash.add_parser("restore", help=_("Restore a trashed entry"))
    p_trash_restore.add_argument("path", help=_("original path to restore"))
    p_trash_restore.add_argument("--dry-run", action="store_true")
    p_trash_restore.add_argument("--replace", action="store_true", help=_("overwrite an existing live path"))
    p_trash_restore.set_defaults(func=cmd_trash)
    p_trash_empty = sp_trash.add_parser("empty", help=_("Empty the trash"))
    p_trash_empty.add_argument("--dry-run", action="store_true")
    p_trash_empty.add_argument("--yes", "-y", action="store_true")
    p_trash_empty.add_argument("--replace", action="store_true", help=_("force removal of read-only entries"))
    p_trash_empty.set_defaults(func=cmd_trash)

    p_recover = sub.add_parser("recover", help=_("Restore deleted files from the journal/snapshots"))
    p_recover.add_argument("--list", action="store_true", help=_("list recent deletion journal entries"))
    p_recover.add_argument("--last", action="store_true", help=_("restore the last whole operation (all its paths)"))
    p_recover.add_argument(
        "--operation", dest="operation", metavar="OPERATION_ID", help=_("restore a specific operation_id")
    )
    p_recover.add_argument("--dry-run", action="store_true")
    p_recover.add_argument("--yes", "-y", action="store_true", help=_("restore without confirmation"))
    p_recover.add_argument("--replace", action="store_true", help=_("overwrite an existing live path"))
    p_recover.add_argument("--merge", action="store_true", help=_("merge directories instead of exact restore"))
    p_recover.add_argument(
        "--restore-system-paths", action="store_true", help=_("allow restoring system paths (default user-paths only)")
    )
    p_recover.add_argument("--snapshot", dest="snapshot_id", help=_("snapshot id to restore from"))
    p_recover.add_argument("--limit", type=int, default=10, help=_("max entries for --list"))
    p_recover.add_argument("--json", action="store_true")
    p_recover.set_defaults(func=cmd_recover)

    return parser


def app_config_language() -> str:
    """Read the saved GUI language setting for CLI localization."""
    from .config import gui_settings

    return str(gui_settings().get("language", "auto"))


def main(argv=None) -> int:
    install_excepthook()
    setup_logging()
    try:
        language = app_config_language()
    except Exception:
        language = "auto"
    i18n.init(language)
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(
        level=getattr(args, "log_level", None),
        log_file=getattr(args, "log_file", None),
        log_dir=getattr(args, "log_dir", None),
        console=getattr(args, "log_console", False),
    )
    logger = get_logger("cli")
    logger.info("invoked argv=%r", list(argv) if argv is not None else sys.argv[1:])
    if getattr(args, "command", None) not in {
        "detect-os",
        "os",
        "info",
        "doctor",
        "logs",
        "snapshots",
        "trash",
        "recover",
        "update",
    }:
        if not os_detect.is_supported():
            logger.error("unsupported operating system")
            print(
                _(
                    "package-purger: unsupported operating system; supported: Arch (pacman), "
                    "Debian/Ubuntu (apt), Fedora/RHEL (dnf), openSUSE (zypper), Alpine (apk)."
                ),
                file=sys.stderr,
            )
            return 1
    try:
        rc = args.func(args)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("command %s failed: %s", getattr(args, "command", None), exc)
        raise
    logger.info("command %s finished rc=%s", getattr(args, "command", None), rc)
    log_action("cli_command", command=getattr(args, "command", None), rc=rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
