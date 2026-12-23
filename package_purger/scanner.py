"""Scan for leftover files/directories."""

from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path

from . import candidates, pacman, paths
from .log_setup import get_logger

_LOGGER = get_logger("scanner")

STOPWORDS = candidates.DANGEROUS  # reuse-ish

COMMON_ALLOW = {
    "systemd",
    "pulse",
    "dconf",
    "gtk-3.0",
    "gtk-4.0",
    "fontconfig",
    "mime",
    "menus",
    "autostart",
    "user-dirs.dirs",
    "environment.d",
    "tmpfiles.d",
}


def _is_user_root(root: Path) -> bool:
    return paths.is_user_root(root)


def _matches(name: str, cand_raw: set[str], cand_norms: set[str], user: bool) -> bool:
    nrm = candidates.norm(name)
    if nrm in candidates.DANGEROUS:
        return False
    if nrm in cand_norms:
        return True
    if not user:
        return False
    low = name.lower()
    for c in cand_raw:
        if len(c) < 4:
            continue
        if c in candidates.DANGEROUS:
            continue
        if low == c:
            return True
        if low.startswith(c) and len(low) > len(c) and low[len(c)] in "-_.":
            return True
    return False


def _stopped(should_stop) -> bool:
    return bool(should_stop is not None and should_stop())


def _desktop_entry_fields(path: Path) -> dict[str, str] | None:
    """Read only the main Desktop Entry group, without interpolation."""
    fields: dict[str, str] = {}
    in_entry = False
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return None
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if in_entry:
                break
            in_entry = line[1:-1].strip() == "Desktop Entry"
            continue
        if in_entry and "=" in line:
            key, value = line.split("=", 1)
            fields[key.strip()] = value.strip()
    return fields


def _executable_available(command: str) -> bool:
    command = command.strip()
    if not command:
        return False
    if os.sep in command or (os.altsep and os.altsep in command):
        executable = Path(command).expanduser()
        return executable.is_file() and os.access(executable, os.X_OK)
    return shutil.which(command) is not None


def _desktop_command_available(command: str) -> bool:
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return True  # Malformed syntax is not evidence that the executable is absent.
    if not tokens:
        return False
    return _executable_available(tokens[0])


def _is_dead_desktop_file(path: Path) -> bool:
    if path.is_symlink() and not path.exists():
        return True
    fields = _desktop_entry_fields(path)
    if fields is None:
        return False
    if fields.get("Hidden", "").strip().lower() == "true":
        return False
    if fields.get("Type", "Application").strip() != "Application":
        return False
    if fields.get("TryExec", "").strip() and not _executable_available(fields["TryExec"].strip()):
        return True
    executable = fields.get("Exec", "").strip()
    if not executable:
        return fields.get("DBusActivatable", "").strip().lower() != "true"
    return not _desktop_command_available(executable)


def dead_desktop_roots(include_system: bool = True) -> list[Path]:
    home = paths.invoking_home()
    data_home = os.environ.get("XDG_DATA_HOME")
    data_home_path = Path(data_home).expanduser() if data_home else home / ".local" / "share"
    if home != Path("/root"):
        try:
            root_resolved = Path("/root").resolve(strict=False)
            data_resolved = data_home_path.resolve(strict=False)
            if data_resolved == root_resolved or root_resolved in data_resolved.parents:
                data_home_path = home / ".local" / "share"
        except OSError:
            pass
    roots = [data_home_path / "applications", data_home_path / "flatpak" / "exports" / "share" / "applications"]
    if include_system:
        data_dirs_value = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        data_dirs = data_dirs_value.split(os.pathsep)
        roots.extend(Path(directory).expanduser() / "applications" for directory in data_dirs if directory)
        roots.extend(
            [
                Path("/etc/xdg/applications"),
                Path("/var/lib/flatpak/exports/share/applications"),
            ]
        )
    return roots


def scan_dead_desktop_files(
    include_system: bool = True, should_stop=None, max_results: int = 200, roots: list[Path] | None = None
) -> list[Path]:
    """Find .desktop entries whose launch target is no longer available."""
    scan_roots = dead_desktop_roots(include_system) if roots is None else roots
    found: list[Path] = []
    seen: set[Path] = set()
    for root in scan_roots:
        if _stopped(should_stop) or len(found) >= max_results:
            break
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.rglob("*.desktop"))
        except OSError:
            continue
        for path in entries:
            if _stopped(should_stop) or len(found) >= max_results:
                break
            key = path.absolute()
            if key in seen or not _is_dead_desktop_file(path):
                continue
            seen.add(key)
            found.append(path)
    return found


def find_leftovers(
    candidate_names: set[str],
    roots: list[Path],
    deep: bool = False,
    max_results: int = 200,
    max_depth: int = 3,
    should_stop=None,
) -> list[Path]:
    cand_raw = {str(c).lower() for c in candidate_names}
    cand_norms = {candidates.norm(str(c)) for c in candidate_names}
    found: list[Path] = []
    seen: set[str] = set()
    home_var = paths.invoking_home() / ".var"
    flatpak_apps = home_var / "app"

    def add(p: Path):
        if paths.is_protected(p):
            return
        if str(p) not in seen and len(found) < max_results:
            seen.add(str(p))
            found.append(p)

    for root in roots:
        if _stopped(should_stop):
            break
        if not root.exists() or len(found) >= max_results:
            continue
        user = _is_user_root(root)
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if _stopped(should_stop):
                break
            if len(found) >= max_results:
                break
            if _matches(entry.name, cand_raw, cand_norms, user):
                add(entry)
        # Flatpak app data is one level below ~/.var; a non-deep scan of
        # ~/.var only sees "app". Match the app ID, never descend into it.
        if root == home_var and flatpak_apps.is_dir() and len(found) < max_results:
            try:
                for child in flatpak_apps.iterdir():
                    if len(found) >= max_results or _stopped(should_stop):
                        break
                    if not child.is_dir() or child.is_symlink():
                        continue
                    if _matches(child.name, cand_raw, cand_norms, True):
                        add(child)
            except OSError:
                pass

    if deep and not _stopped(should_stop):
        for root in roots:
            if _stopped(should_stop):
                break
            if not root.exists() or not _is_user_root(root) or len(found) >= max_results:
                continue
            stack = [(root, 0)]
            while stack and len(found) < max_results:
                if _stopped(should_stop):
                    break
                cur, depth = stack.pop()
                if depth > max_depth:
                    continue
                try:
                    for child in cur.iterdir():
                        if len(found) >= max_results:
                            break
                        if not child.is_dir() or child.is_symlink():
                            continue
                        # Flatpak app data is managed by flatpak itself. Match the
                        # app ID at this level but never descend into live data.
                        if child.parent == flatpak_apps:
                            if _matches(child.name, cand_raw, cand_norms, True):
                                add(child)
                            continue
                        if _matches(child.name, cand_raw, cand_norms, True):
                            add(child)
                            continue
                        stack.append((child, depth + 1))
                except OSError:
                    pass

    _LOGGER.debug(
        "find_leftovers candidates=%r roots=%r deep=%s found=%d max_results=%d max_depth=%d",
        candidate_names,
        roots,
        deep,
        len(found),
        max_results,
        max_depth,
    )
    return found


def scan_removed(
    include_system: bool = True, deep: bool = False, max_results: int = 200, max_depth: int = 3, should_stop=None
) -> dict[str, list[Path]]:
    installed = pacman.installed_packages()
    # Phase 2: name normalization; removed names are bare (version/arch stripped
    # in pkgman.removed_package_names) and filtered against currently-installed.
    removed = [n for n in pacman.removed_package_names() if n not in installed]
    roots = paths.all_roots(include_system)
    result: dict[str, list[Path]] = {}
    for name in removed:
        if _stopped(should_stop):
            break
        cands = candidates.candidates_for_removed(name)
        leftovers = find_leftovers(
            cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
        )
        filtered = []
        try:
            pacman.prefetch_owner_cache([str(p) for p in leftovers])
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "scan_removed", _exc)
        for pth in leftovers:
            owner = pacman.other_owner(str(pth))
            if owner is not None and owner in installed and owner != name:
                continue
            filtered.append(pth)
        if filtered:
            result[name] = filtered
    return result


def scan_unknown(include_system: bool = True, should_stop=None) -> dict[Path, list[Path]]:
    installed_norms = {candidates.norm(p) for p in pacman.installed_packages()}
    roots = paths.all_roots(include_system)
    result: dict[Path, list[Path]] = {}
    for root in roots:
        if _stopped(should_stop):
            break
        if not root.exists():
            continue
        unknown: list[Path] = []
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if _stopped(should_stop):
                break
            n = candidates.norm(entry.name)
            if n in COMMON_ALLOW or n in installed_norms:
                continue
            if any(n and n in pn for pn in installed_norms if len(n) >= 4):
                continue
            unknown.append(entry)
        if unknown:
            result[root] = unknown
    return result


def scan_removed_appimages(include_system: bool = True, should_stop=None) -> dict[str, list[Path]]:
    """Detect AppImage sidecar/config leftovers whose AppImage is gone."""
    try:
        from . import appimage
    except Exception:
        return {}

    try:
        installed_stems = {candidates.norm(p.stem) for p in appimage.scan_all_appimages(should_stop=should_stop)}
    except Exception:
        installed_stems = set()

    home = paths.invoking_home().resolve(strict=False)
    roots = list(appimage.search_roots())
    if not include_system:
        local_roots = []
        for root in roots:
            try:
                Path(root).resolve(strict=False).relative_to(home)
            except (OSError, ValueError):
                continue
            local_roots.append(root)
        roots = local_roots

    result: dict[str, list[Path]] = {}
    suffixes = (".home", ".config")

    def _add(base: str, path: Path):
        base_path = path.parent / base
        appimage_like = base.lower().endswith(".appimage")
        try:
            exists_appimage = base_path.exists() and appimage.is_appimage_file(base_path)
        except Exception:
            exists_appimage = False
        if not appimage_like and not exists_appimage:
            return
        try:
            stem_norm = candidates.norm(Path(base).stem)
        except Exception:
            stem_norm = candidates.norm(base)
        if stem_norm and stem_norm in installed_stems:
            return
        base_path = path.parent / base
        try:
            if base_path.exists() and appimage.is_appimage_file(base_path):
                return
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "_add", _exc)
        result.setdefault(base, []).append(path)

    for root in roots:
        if _stopped(should_stop):
            break
        if not root.exists() or not root.is_dir():
            continue
        try:
            for child in root.iterdir():
                if _stopped(should_stop):
                    break
                if child.is_symlink():
                    continue
                for suf in suffixes:
                    if child.name.endswith(suf):
                        base = child.name[: -len(suf)]
                        if base:
                            _add(base, child)
                if child.is_dir() and not child.is_symlink():
                    try:
                        for grand in child.iterdir():
                            if _stopped(should_stop):
                                break
                            if grand.is_symlink():
                                continue
                            for suf in suffixes:
                                if grand.name.endswith(suf):
                                    base = grand.name[: -len(suf)]
                                    if base:
                                        _add(base, grand)
                    except OSError:
                        pass
        except OSError:
            pass

    # dedup
    for key in list(result):
        seen: set[str] = set()
        uniq: list[Path] = []
        for p in result[key]:
            if str(p) in seen:
                continue
            seen.add(str(p))
            uniq.append(p)
        if uniq:
            result[key] = uniq
        else:
            del result[key]
    return result
