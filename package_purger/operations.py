"""High-level operations shared by the CLI and GUI."""

from __future__ import annotations

import subprocess
from logging import Logger
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import TypeVar

from . import appimage, candidates, pacman, paths, purger, scanner, journal
from . import flatpak
from . import text as ui_text
from .i18n import _
from .privilege import child_env, privileged
from .log_setup import get_logger, log_action, log_error


LogFn = Callable[[str], None]
SnapshotDict = dict[str, object]

T = TypeVar("T")


def _dedup(items: Iterable[T]) -> list[T]:
    seen: set[str] = set()
    out: list[T] = []
    for p in items:
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


_FLATPAK_CACHE: dict[str, bool] = {}


def clear_flatpak_cache() -> None:
    _FLATPAK_CACHE.clear()


def _flatpak_installed(app_id: str) -> bool:
    # C22 + Phase 3: `flatpak info --show-ref`; memoize (shared flatpak cache).
    # `flatpak info` has no `--app` flag; require an `app/` ref to exclude runtimes.
    if app_id in _FLATPAK_CACHE:
        return _FLATPAK_CACHE[app_id]
    try:
        cp = subprocess.run(
            ["flatpak", "info", "--show-ref", app_id],
            check=False, capture_output=True, text=True, env=child_env(), timeout=flatpak.FLATPAK_QUERY_TIMEOUT,
        )
        ref = (cp.stdout or "").strip().splitlines()[0].strip() if (cp.stdout or "").strip() else ""
        result = cp.returncode == 0 and ref.startswith("app/")
    except FileNotFoundError:
        result = False
    except subprocess.TimeoutExpired:
        result = False
    _FLATPAK_CACHE[app_id] = result
    return result


def _flatpak_remove(
    app_id: str, dry_run: bool, trash: bool = False, snapshot: SnapshotDict | None = None, operation_id: str | None = None
) -> tuple[bool, str]:
    cmd = ["flatpak", "uninstall", "-y", "--delete-data", app_id]
    if dry_run:
        # `flatpak uninstall --delete-data` is package-owned and permanent;
        # preview it. The app-data dir is also surfaced by the leftover scan.
        return True, f"dry-run: {' '.join(cmd)}"
    try:
        cp = subprocess.run(cmd, check=False, text=True, capture_output=True, env=child_env(), timeout=flatpak.FLATPAK_UNINSTALL_TIMEOUT)
    except FileNotFoundError as exc:
        return False, str(exc)
    except subprocess.TimeoutExpired:
        return False, "flatpak uninstall timed out"
    if cp.returncode != 0:
        return False, (cp.stderr or cp.stdout or "removal failed").strip()
    if not dry_run:
        try:
            journal.record_package_removal(app_id, kind="flatpak", snapshot=snapshot, operation_id=operation_id)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_flatpak_remove", _exc)
    data_dir = paths.invoking_home() / ".var" / "app" / app_id
    if data_dir.exists():
        # `flatpak uninstall --delete-data` normally removes app data; if it
        # remains, apply the same trash/journal policy as leftovers. Package
        # uninstall itself is not trashable.
        ok, _msg = purger.delete_path(
            data_dir, dry_run, owner_pkg=app_id, trash=trash, snapshot=snapshot, operation_id=operation_id
        )
        if not ok:
            return False, _msg
    return True, "removed"


def _confirm_force_system(force_system: bool, yes: bool, confirm: Callable[[str], bool] | None, log: LogFn) -> bool:
    """Force-system confirmation. `_confirm_threadsafe`/`confirm` honored.

    `yes` still allows non-interactive runs, but `confirm` is invoked for
    force-system when not `yes`. Fails closed when `confirm` missing/False.
    """
    if not force_system:
        return True
    # `yes` still allows non-interactive runs, but `confirm` is invoked...
    if confirm is None:
        if yes:
            return True
        log("aborted: --force-system requires confirmation (use --yes for non-interactive runs)")
        return False
    if yes:
        return True
    if not confirm(_("Allow purging critical system packages?")):
        log("aborted: --force-system requires confirmation")
        return False
    return True


def remove_packages(
    packages: list[str],
    include_system: bool = True,
    dry_run: bool = False,
    yes: bool = False,
    remove_orphans: bool = False,
    deep: bool = False,
    force_system: bool = False,
    sudo_password: str | None = None,
    confirm: Callable[[str], bool] | None = None,
    log: LogFn | None = print,
    logger: Logger | None = None,
    trash: bool = False,
    should_stop: Callable[[], bool] | None = None,
    max_results: int = 200,
    max_depth: int = 3,
    leftover_paths: list[Path | str] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    snapshot: SnapshotDict | None = None,
) -> int:
    if log is None:
        log = print
    logger = logger or get_logger("operations")
    logger.info(
        "remove_packages packages=%r include_system=%s dry_run=%s deep=%s", packages, include_system, dry_run, deep
    )
    log_action("remove_packages", packages=packages, dry_run=dry_run, deep=deep)
    clear_flatpak_cache()
    if not _confirm_force_system(force_system, yes, confirm, log):
        return 1
    roots = paths.all_roots(include_system)
    for pkg in packages:
        if pkg in pacman.CRITICAL_PACKAGES and not force_system and pacman.is_installed(pkg):
            log(f"Refusing to purge critical package {pkg!r}; pass --force-system to override")
            logger.warning("refusing critical package %s", pkg)
            return 1

    rc = 0
    operation_id = journal._op_id()
    # Handle AppImages separately.
    appimage_pkgs = [
        p for p in packages if not pacman.is_installed(p) and not _flatpak_installed(p) and appimage.find_appimages(p)
    ]
    other_pkgs = [p for p in packages if p not in appimage_pkgs]

    candidate_map: dict[str, set[str]] = {}
    all_leftovers: list[Path] = []
    if leftover_paths is not None:
        all_leftovers = [Path(p) for p in leftover_paths]
        log(f"leftovers found: {len(all_leftovers)}")
        if dry_run:
            for p in all_leftovers:
                log(f"    {p} ({paths.size_label(p)})")
    else:
        for pkg in other_pkgs:
            if should_stop is not None and should_stop():
                log("stopped")
                return rc
            if not pacman.is_installed(pkg) and not _flatpak_installed(pkg):
                log(f"warning: {pkg} does not appear installed; will still purge leftovers")
            if pacman.is_installed(pkg):
                cands = candidates.candidates_for_package(pkg)
            elif _flatpak_installed(pkg):
                cands = candidates.simple_candidates(pkg) | {pkg}
            else:
                cands = candidates.simple_candidates(pkg)
            candidate_map[pkg] = cands
            leftovers = scanner.find_leftovers(
                cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
            )
            all_leftovers.extend(leftovers)
            log(f"\n[{pkg}] candidate names: {', '.join(sorted(cands))}")
            log(f"  leftovers found: {len(leftovers)}")
            for p in leftovers:
                if dry_run:
                    log(f"    {p} ({paths.size_label(p)})")
                else:
                    log(f"    {p}")

    if not dry_run and not yes:
        if confirm is None or not confirm(_("Proceed with package removal and leftover deletion?")):
            log("aborted")
            return 1

    if should_stop is not None and should_stop():
        log("stopped")
        return rc

    with privileged(sudo_password):
        for pkg in appimage_pkgs:
            if should_stop is not None and should_stop():
                log("stopped")
                return rc
            log(f"\n[{pkg}] AppImage detected")
            r = appimage.purge(
                pkg, dry_run=dry_run, yes=True, deep=deep, trash=trash, snapshot=snapshot, operation_id=operation_id
            )
            if r:
                rc = rc or r
        for i, pkg in enumerate(other_pkgs):
            if should_stop is not None and should_stop():
                log("stopped")
                break
            if progress is not None:
                progress(i, len(other_pkgs) or 1, f"removing {pkg}")
            if pacman.is_installed(pkg):
                ok, msg = pacman.remove_package(pkg, dry_run, remove_orphans=remove_orphans, force_system=force_system)
                log(f"remove {pkg}: {msg}")
                if ok and not dry_run:
                    try:
                        journal.record_package_removal(
                            pkg, kind="package", snapshot=snapshot, operation_id=operation_id
                        )
                    except Exception as _exc:
                        get_logger(__name__).debug("%s: %s", "remove_packages", _exc)
                if not ok:
                    rc = 1
            elif _flatpak_installed(pkg):
                ok, msg = _flatpak_remove(pkg, dry_run, trash=trash, snapshot=snapshot, operation_id=operation_id)
                log(f"remove {pkg}: {msg}")
                if not ok:
                    rc = 1
            if progress is not None:
                progress(i + 1, len(other_pkgs) or 1, f"removed {pkg}")
        final_leftovers = []
        if leftover_paths is None:
            for pkg in other_pkgs:
                if should_stop is not None and should_stop():
                    break
                cands = candidate_map[pkg]
                final_leftovers.extend(
                    scanner.find_leftovers(
                        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
                    )
                )
            final_leftovers = _dedup(final_leftovers + all_leftovers)
        else:
            final_leftovers = _dedup(all_leftovers)
        installed = pacman.installed_packages()
        filtered = []
        try:
            pacman.prefetch_owner_cache([str(p) for p in final_leftovers])
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "remove_packages", _exc)
        for pth in final_leftovers:
            owner = pacman.other_owner(str(pth))
            if owner is not None and owner in installed and owner not in other_pkgs:
                continue
            filtered.append(pth)
        final_leftovers = filtered
        sizes = [paths.estimate_size(p) for p in final_leftovers]
        total = sum(size for size, _ in sizes)
        suffix = "" if all(complete for _, complete in sizes) else "+"
        log(f"\nDeleting {ui_text.count_english(len(final_leftovers), 'leftover path')}...")
        if dry_run and final_leftovers:
            log(f"Total estimated space: {paths.format_size(total)}{suffix}")
        owner_pkg = other_pkgs[0] if len(other_pkgs) == 1 else None
        for i, p in enumerate(final_leftovers):
            if should_stop is not None and should_stop():
                log("stopped")
                break
            ok, msg = purger.delete_path(
                Path(p), dry_run, owner_pkg=owner_pkg, trash=trash, snapshot=snapshot, operation_id=operation_id
            )
            log(f"  {p}: {msg}")
            if not ok:
                rc = 1
                log_error(msg, context="delete_path", path=str(p))
            if progress is not None:
                progress(i + 1, len(final_leftovers) or 1, f"deleting {p}")
        if not dry_run and final_leftovers:
            if trash:
                log(f"Moved to trash: {paths.format_size(total)}{suffix}")
            else:
                log(f"Total freed space: {paths.format_size(total)}{suffix}")
        if remove_orphans:
            if should_stop is not None and should_stop():
                log("stopped")
                return rc
            orph = pacman.orphans()
            if orph:
                log(f"\nOrphaned packages: {', '.join(orph)}")
                if not dry_run:
                    for o in orph:
                        if should_stop is not None and should_stop():
                            log("stopped")
                            return rc
                        # C8: orphan loop honors force_system + critical-package guard; no bypass.
                        if o in pacman.CRITICAL_PACKAGES and not force_system:
                            log(f"  refusing to remove critical orphan {o!r}; pass --force-system to override")
                            rc = 1
                            continue
                        ok, msg = pacman.remove_package(o, dry_run, force_system=force_system)
                        log(f"  remove orphan {o}: {msg}")
                        if ok and not dry_run:
                            try:
                                journal.record_package_removal(
                                    o, kind="orphan", snapshot=snapshot, operation_id=operation_id
                                )
                            except Exception as _exc:
                                get_logger(__name__).debug("%s: %s", "remove_packages", _exc)
                        if not ok:
                            rc = 1
            # Phase 6: Flatpak unused-runtime cleanup (not `--delete-data`).
            unused = flatpak.unused_runtimes()
            if unused:
                log("\nFlatpak unused runtimes: " + ", ".join(unused))
                if not dry_run and (should_stop is None or not should_stop()):
                    ok, msg = flatpak.uninstall_unused(dry_run)
                    log(f"  remove unused Flatpak runtimes: {msg}")
                    if ok and not dry_run:
                        try:
                            journal.record_package_removal(
                                "flatpak-unused", kind="flatpak-unused", snapshot=snapshot, operation_id=operation_id
                            )
                        except Exception as _exc:
                            get_logger(__name__).debug("%s: %s", "remove_packages", _exc)
                    if not ok:
                        rc = 1
    return rc


def remove_orphans(
    dry_run: bool = False,
    yes: bool = False,
    force_system: bool = False,
    trash: bool = False,
    sudo_password: str | None = None,
    confirm: Callable[[str], bool] | None = None,
    log: LogFn | None = print,
    logger: Logger | None = None,
    snapshot: SnapshotDict | None = None,
) -> int:
    """Remove orphaned packages through ``operations`` (C8; no ``pacman`` bypass).

    Honors ``_confirm_force_system``, ``force_system``, and the
    critical-package guard; nothing is removed for an orphan in
    ``CRITICAL_PACKAGES`` unless ``force_system`` is set.
    """
    if log is None:
        log = print
    logger = logger or get_logger("operations")
    orphaned = pacman.orphans()
    if not orphaned:
        return 0
    log_action("remove_orphans", orphaned=orphaned, dry_run=dry_run)
    # Route through operations.remove_packages so critical check, force-system
    # confirmation, leftover scan, trash, dry-run, and privileged removal are
    # all applied; no direct pacman.remove_package bypass. C8.
    return remove_packages(
        orphaned,
        dry_run=dry_run,
        yes=yes,
        remove_orphans=False,
        force_system=force_system,
        trash=trash,
        sudo_password=sudo_password,
        confirm=confirm,
        log=log,
        logger=logger,
        snapshot=snapshot,
    )


def purge_names(
    names: list[str],
    include_system: bool = True,
    dry_run: bool = False,
    yes: bool = False,
    deep: bool = False,
    force_system: bool = False,
    sudo_password: str | None = None,
    confirm: Callable[[str], bool] | None = None,
    log: LogFn | None = print,
    logger: Logger | None = None,
    trash: bool = False,
    should_stop: Callable[[], bool] | None = None,
    max_results: int = 200,
    max_depth: int = 3,
    progress: Callable[[int, int, str], None] | None = None,
    snapshot: SnapshotDict | None = None,
) -> int:
    if log is None:
        log = print
    logger = logger or get_logger("operations")
    logger.info("purge_names names=%r include_system=%s dry_run=%s deep=%s", names, include_system, dry_run, deep)
    log_action("purge_names", names=names, dry_run=dry_run, deep=deep)
    if not _confirm_force_system(force_system, yes, confirm, log):
        return 1
    roots = paths.all_roots(include_system)
    for name in names:
        # C9: symmetry with remove_packages — only refuse critical packages
        # that are actually installed; purging leftovers of an uninstalled
        # critical name is allowed without --force-system.
        if name in pacman.CRITICAL_PACKAGES and not force_system and pacman.is_installed(name):
            log(f"Refusing to purge critical package {name!r}; pass --force-system to override")
            logger.warning("refusing critical package %s", name)
            return 1
    rc = 0
    operation_id = journal._op_id()
    appimage_names = []
    remaining_names = []
    for name in names:
        if not pacman.is_installed(name) and appimage.find_appimages(name):
            appimage_names.append(name)
            continue
        remaining_names.append(name)
    all_paths: list[Path] = []
    for name in remaining_names:
        if should_stop is not None and should_stop():
            log("stopped")
            break
        cands = candidates.candidates_for_removed(name)
        if pacman.is_installed(name):
            cands |= candidates.candidates_for_package(name)
        found = scanner.find_leftovers(
            cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
        )
        all_paths.extend(found)
        log(f"{name}: {ui_text.count_english(len(found), 'leftover')}")
        for p in found:
            if dry_run:
                log(f"  {p} ({paths.size_label(p)})")
            else:
                log(f"  {p}")
    all_paths = _dedup(all_paths)
    installed = pacman.installed_packages()
    filtered = []
    try:
        pacman.prefetch_owner_cache([str(p) for p in all_paths])
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "purge_names", _exc)
    for pth in all_paths:
        owner = pacman.other_owner(str(pth))
        if owner is not None and owner in installed and owner not in remaining_names:
            continue
        filtered.append(pth)
    all_paths = filtered
    sizes = [paths.estimate_size(p) for p in all_paths]
    total = sum(size for size, _ in sizes)
    suffix = "" if all(complete for _, complete in sizes) else "+"
    if dry_run and all_paths:
        log(f"Total estimated space: {paths.format_size(total)}{suffix}")
    if not dry_run and not yes:
        if appimage_names:
            prompt = _("Proceed with package removal and leftover deletion?")
        else:
            prompt = _("Delete %(paths)s?") % {"paths": ui_text.count(len(all_paths), "leftover path")}
        if confirm is None or not confirm(prompt):
            log("aborted")
            return 1
    if should_stop is not None and should_stop():
        log("stopped")
        return rc
    owner_pkg = remaining_names[0] if len(remaining_names) == 1 else None
    with privileged(sudo_password):
        for name in appimage_names:
            if should_stop is not None and should_stop():
                log("stopped")
                return rc
            log(f"\n[{name}] AppImage detected")
            r = appimage.purge(
                name,
                dry_run=dry_run,
                yes=True,
                deep=deep,
                trash=trash,
                snapshot=snapshot,
                operation_id=operation_id,
            )
            if r:
                rc = rc or r
        for i, p in enumerate(all_paths):
            if should_stop is not None and should_stop():
                log("stopped")
                break
            ok, msg = purger.delete_path(
                Path(p), dry_run, owner_pkg=owner_pkg, trash=trash, snapshot=snapshot, operation_id=operation_id
            )
            log(f"  {p}: {msg}")
            if not ok:
                rc = 1
                log_error(msg, context="delete_path", path=str(p))
            if progress is not None:
                progress(i + 1, len(all_paths) or 1, f"deleting {p}")
    if not dry_run and all_paths:
        if trash:
            log(f"Moved to trash: {paths.format_size(total)}{suffix}")
        else:
            log(f"Total freed space: {paths.format_size(total)}{suffix}")
    return rc


def delete_paths(
    paths_to_delete: Iterable[Path | str],
    dry_run: bool = False,
    trash: bool = False,
    sudo_password: str | None = None,
    owner_pkg: str | None = None,
    confirm: Callable[[str], bool] | None = None,
    yes: bool = False,
    log: LogFn | None = print,
    logger: Logger | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    snapshot: SnapshotDict | None = None,
) -> int:
    """Delete or trash explicit paths, with the same size reporting as the CLI."""
    if log is None:
        log = print
    logger = logger or get_logger("operations")
    items = _dedup([Path(p) for p in paths_to_delete])
    if not items:
        return 0
    logger.info("delete_paths count=%d dry_run=%s trash=%s", len(items), dry_run, trash)
    log_action("delete_paths", paths=[str(p) for p in items], dry_run=dry_run, trash=trash)
    if not dry_run and not yes:
        if confirm is None or not confirm(
            _("Delete %(paths)s?") % {"paths": ui_text.count(len(items), "leftover path")}
        ):
            log("aborted")
            return 1
    sizes = [paths.estimate_size(p) for p in items]
    total = sum(size for size, _ in sizes)
    suffix = "" if all(complete for _, complete in sizes) else "+"
    if dry_run:
        for p in items:
            log(f"    {p} ({paths.size_label(p)})")
        log(f"Total estimated space: {paths.format_size(total)}{suffix}")
    rc = 0
    operation_id = journal._op_id()
    with privileged(sudo_password):
        for i, p in enumerate(items):
            ok, msg = purger.delete_path(
                p, dry_run, owner_pkg=owner_pkg, trash=trash, snapshot=snapshot, operation_id=operation_id
            )
            log(f"  {p}: {msg}")
            if not ok:
                rc = 1
                log_error(msg, context="delete_path", path=str(p))
            if progress is not None:
                progress(i + 1, len(items), f"deleting {p}")
    if not dry_run:
        if trash:
            log(f"Moved to trash: {paths.format_size(total)}{suffix}")
        else:
            log(f"Total freed space: {paths.format_size(total)}{suffix}")
    return rc


def scan(
    include_system: bool = True,
    show_unknown: bool = False,
    deep: bool = False,
    max_results: int = 200,
    max_depth: int = 3,
    log: LogFn | None = print,
    logger: Logger | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[dict[str, list[Path]], dict[Path, list[Path]]]:
    if log is None:
        log = print
    logger = logger or get_logger("operations")
    logger.info(
        "scan include_system=%s show_unknown=%s deep=%s max_results=%d max_depth=%d",
        include_system,
        show_unknown,
        deep,
        max_results,
        max_depth,
    )
    log_action("scan", show_unknown=show_unknown, deep=deep, max_results=max_results, max_depth=max_depth)
    unknown: dict[Path, list[Path]] = {}
    if show_unknown:
        unknown = scanner.scan_unknown(include_system)
        log("Unknown/unmatched entries (low confidence):")
        for root, entries in unknown.items():
            for e in entries:
                log(f"  {e}")
    removed_leftovers = scanner.scan_removed(
        include_system, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
    )
    log("\nLeftovers from removed (no longer installed) packages:")
    if not removed_leftovers:
        log("  none found")
    for name, paths_list in sorted(removed_leftovers.items()):
        log(f"  {name}:")
        for p in paths_list:
            log(f"    {p}")
    orph = pacman.orphans()
    if orph:
        log(f"\nOrphaned packages: {', '.join(orph)}")
    return removed_leftovers, unknown
