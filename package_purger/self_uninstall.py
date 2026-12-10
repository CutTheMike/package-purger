"""Self-uninstall: remove Package Purger itself + app-owned data.

GTK-free core shared by the GUI (Settings -> About) and the CLI
(``python3 -m package_purger self-uninstall``). Reuses the app's own safety stack:

* package removal through :func:`pkgman.remove_package`
  (per-distro pacman/apt/dnf/yum/zypper/apk commands, ``_sudo``, and the
  critical-package guard; ``package-purger`` is not a critical package),
* AppImage self case (``APPIMAGE`` env): app-owned data removed; the
  AppImage *file* is only removed when explicitly requested,
* pip ``sys.executable -m pip uninstall -y package-purger`` / pipx,
* optional scanner leftovers through :mod:`candidates`, :mod:`scanner`,
  :mod:`purger` (opt-in; exact app-owned names, protected paths, allowed
  roots, ownership filtering, optional trash); app-owned data removal last,
* snapshots through :mod:`snapshots`,
* recovery journal through :mod:`journal`, disabled before app-owned
  data removal so nothing re-creates ``~/.local/share/package-purger``,
* privilege handling through :mod:`privilege` (``privileged`` context,
  scrubbed askpass, ``sudo`` fallback; ``SUDO_ASKPASS`` never leaks).

Self-uninstall is destructive; callers must obtain explicit user
confirmation (ask separately about scanner leftovers and, for AppImage,
about deleting the AppImage file)
*before* calling :func:`run_self_uninstall`. Package Purger's own source
checkout is never deleted, nor is the project root, protected roots, or
any path owned by another package. When *dry_run* is true nothing is changed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Callable

from . import appimage, candidates, journal, operations, os_detect, paths, purger, scanner, snapshots
from . import pacman
from . import trash as trash_mod
from .log_setup import get_logger, log_action, log_error
from .privilege import env_for_cmd, privileged

_LOGGER = get_logger("self_uninstall")

# Package names used across packaging/ (deb, rpm, pacman, apk) and pip.
APP_PACKAGE_NAME = "package-purger"
GUI_PACKAGE_NAME = "package-purger-gui"
PY_PACKAGE_NAME = "package_purger"
SELF_PACKAGES: tuple[str, ...] = (APP_PACKAGE_NAME, GUI_PACKAGE_NAME, PY_PACKAGE_NAME)

# Packages we actually ask the package manager to remove.
REMOVABLE_PACKAGES: tuple[str, ...] = (APP_PACKAGE_NAME, GUI_PACKAGE_NAME)

APP_DATA_NAME = "package-purger"

# Package-purger distribution names used for self-package/app-data matching.
SELF_NAMES: frozenset[str] = frozenset(
    {
        "package-purger",
        "package-purger-gui",
        "package_purger",
        "packagepurger",
        "package-purger-gui.appimage",
        "package-purger.appimage",
        "com.packagepurger.gui",
        "com.packagepurger",
        "com.packagepurger.Purger".lower(),
    }
)

# Normalized names an optional scanner leftover may match. Self-uninstall
# scanner mode requires an EXACT app-owned name; `package-purger-*` user data
# is not enough. App-owned data itself is removed separately, raw, at the end.
SELF_NORMS: frozenset[str] = frozenset(candidates.norm(n) for n in SELF_NAMES) | {
    candidates.norm("package-purger.desktop"),
    candidates.norm("package-purger-gui.desktop"),
    candidates.norm("package-purger.AppImage"),
    candidates.norm("package-purger-gui.AppImage"),
    candidates.norm("com.packagepurger.Gui.desktop"),
    candidates.norm("com.packagepurger.Gui"),
    candidates.norm("com.packagepurger.Purger"),
}


def _name_is_app_leftover(p: Path) -> bool:
    """Leftover name must be exactly an app-owned name (not `package-purger-*`)."""
    name = p.name
    norm = candidates.norm(name)
    if norm in SELF_NORMS:
        return True
    # `<appimage>.home` / `<appimage>.config` sidecars + `.desktop` variants
    stem = name
    for suf in (".home", ".config", ".desktop", ".AppImage", ".appimage"):
        if stem.lower().endswith(suf.lower()):
            stem = stem[: -len(suf)]
            break
    base = candidates.norm(stem)
    return base in SELF_NORMS or norm in SELF_NORMS


# XDG base dirs + user data we own. `PACKAGE_PURGER_THEMES` (user theme root)
# is intentionally NOT removed: it is user content, not app data.
_QUARANTINE_DEFAULT = trash_mod.DEFAULT_QUARANTINE

LogFn = Callable[[str], None]

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Install-type detection
# ---------------------------------------------------------------------------


@dataclass
class SelfInstall:
    """How this copy of Package Purger is installed."""

    kind: str  # appimage|snap|native|pipx|pip|source|unknown
    package_manager: str | None = None
    packages: list[str] = field(default_factory=list)
    snap_name: str | None = None
    appimage_path: Path | None = None
    appimage_files: list[Path] = field(default_factory=list)
    pip_distribution: str | None = None
    pipx_name: str | None = None
    source_root: Path | None = None
    detail: str | None = None


def _env(name: str) -> str:
    try:
        return (os.environ.get(name) or "").strip()
    except Exception:
        return ""


def _current_appimage() -> Path | None:
    raw = _env("APPIMAGE")
    if raw:
        p = Path(raw)
        try:
            return p.resolve(strict=False)
        except OSError:
            return p
    return None


def _appimage_install_active() -> bool:
    if _env("APPIMAGE") or _env("APPDIR"):
        return True
    try:
        argv0 = sys.argv[0] or ""
        return argv0.lower().endswith(".appimage")
    except Exception:
        return False


def appimage_files() -> list[Path]:
    """AppImage file(s) the user is currently using, deduped.

    Includes ``$APPIMAGE`` plus any ``package-purger*`` AppImages in the app's
    own search roots. Never includes directories; never inside protected
    system trees.
    """
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path | None):
        if p is None:
            return
        try:
            rp = p.resolve(strict=False)
        except OSError:
            rp = p
        key = str(rp)
        if key in seen:
            return
        try:
            if not rp.is_file():
                return
        except OSError:
            return
        try:
            if appimage._protected(rp):  # noqa: SLF001 - reuse app's own guard
                return
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "add", _exc)
        seen.add(key)
        out.append(rp)

    add(_current_appimage())
    for name in (APP_PACKAGE_NAME, GUI_PACKAGE_NAME, PY_PACKAGE_NAME):
        try:
            for found in appimage.find_appimages(name):
                add(found)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "add", _exc)
    # match self-contained builds whose file name lacks "package-purger"
    cur = _current_appimage()
    if cur is not None:
        add(cur)
    out.sort(key=lambda x: str(x))
    return out


def _native_packages(pm: str) -> list[str]:
    pkgs: list[str] = []
    try:
        pacman.clear_is_installed_cache()
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_native_packages", _exc)
    try:
        installed = pacman.installed_packages()
    except Exception:
        installed = set()
    for name in REMOVABLE_PACKAGES:
        if name in installed and name not in pkgs:
            pkgs.append(name)
    # restrict to packages this package manager can actually remove
    if pm in ("pacman", "apt", "dnf", "yum", "zypper", "apk"):
        return [p for p in pkgs if p in REMOVABLE_PACKAGES]
    return []


def _is_source_checkout(root: Path) -> bool:
    """True if *root* is a source checkout, not a pip-installed location.

    An installed app's ``dist-info``/``egg-info`` sits directly inside
    ``site-packages`` (which is also ``PROJECT_ROOT`` for an installed app);
    that is a pip install, NOT a checkout. A real checkout has
    ``pyproject.toml`` / ``setup.py`` / ``.git`` next to the package.
    """
    try:
        if (root / ".git").exists():
            return True
        if (root / "pyproject.toml").exists():
            return True
        if (root / "setup.py").exists() or (root / "setup.cfg").exists():
            return True
        if any(root.glob("*.egg-info")):
            return True
    except OSError:
        return False
    return False


def _dist_name(dist, fallback: str) -> str:
    """Actual distribution name for `pip uninstall`; robust to stubs."""
    meta = getattr(dist, "metadata", None)
    if meta is not None:
        try:
            name = meta.get("Name") or meta.get("name")
        except Exception:
            name = None
        if name:
            return name
    try:
        name = dist.name  # importlib.metadata.Distribution.name
    except Exception:
        name = None
    if name:
        return name
    return fallback


def _pip_distribution() -> str | None:
    """Robust pip-install detection (not a source checkout / venv-in-repo).

    An installed app always has ``dist.locate_file("")`` == ``PROJECT_ROOT``
    (``site-packages``); that is a pip install, not a checkout. Only skip when
    the distribution lives in a real source checkout or is an editable install.
    """
    try:
        for name in SELF_PACKAGES:
            try:
                dist = metadata.distribution(name)
            except metadata.PackageNotFoundError:
                continue
            try:
                location = Path(str(dist.locate_file("") or "")).resolve()
            except OSError:
                location = Path(str(dist.locate_file("") or ""))
            # editable installs pointing back at the checkout are not removals
            try:
                direct_url = dist.read_text("direct_url.json")
            except Exception:
                direct_url = None
            if direct_url and '"editable": true' in direct_url and str(PROJECT_ROOT) in direct_url:
                continue
            # a real source checkout is not a pip-installed app to uninstall
            if _is_source_checkout(location):
                continue
            # `location == PROJECT_ROOT` is the normal installed case, NOT a skip
            return _dist_name(dist, name)
    except Exception:
        return None
    return None


def _pipx_install() -> str | None:
    if not shutil.which("pipx"):
        return None
    prefix = _env("PIPX_HOME")
    venv_path = str(Path(sys.prefix).resolve())
    try:
        if "pipx" in venv_path.lower() or "pipx" in (prefix or "").lower():
            return APP_PACKAGE_NAME
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_pipx_install", _exc)
    return None


def detect_install() -> SelfInstall:
    """Detect how this Package Purger copy is installed. Never raises."""
    # 1. AppImage (self-contained; NOT registered with any package manager)
    if _appimage_install_active():
        cur = _current_appimage()
        try:
            files = appimage_files()
        except Exception:
            files = [cur] if cur else []
        return SelfInstall(
            kind="appimage",
            appimage_path=cur,
            appimage_files=files,
            detail=str(cur or _env("APPDIR") or "AppImage"),
        )
    # 2. Snap
    snap_name = _env("SNAP_NAME") or (Path(_env("SNAP")).name if _env("SNAP") else "")
    if snap_name or _env("SNAP"):
        name = snap_name or APP_PACKAGE_NAME
        return SelfInstall(kind="snap", snap_name=name, detail=name)
    # 3. Native distro package
    try:
        pm = os_detect.detect_package_manager()
    except Exception:
        pm = "unknown"
    pkgs = _native_packages(pm) if pm in ("pacman", "apt", "dnf", "yum", "zypper", "apk") else []
    if pkgs:
        return SelfInstall(kind="native", package_manager=pm, packages=pkgs, detail=f"{pm}: {', '.join(pkgs)}")
    # 4. pipx
    pipx_name = _pipx_install()
    if pipx_name:
        return SelfInstall(kind="pipx", pipx_name=pipx_name, detail=sys.prefix)
    # 5. pip
    dist = _pip_distribution()
    if dist:
        return SelfInstall(kind="pip", pip_distribution=dist, detail=sys.prefix)
    # 6. source checkout
    try:
        if (PROJECT_ROOT / ".git").exists() or (PROJECT_ROOT / "pyproject.toml").exists():
            return SelfInstall(kind="source", source_root=PROJECT_ROOT, detail=str(PROJECT_ROOT))
    except OSError:
        pass
    return SelfInstall(kind="unknown")


# ---------------------------------------------------------------------------
# App-owned data
# ---------------------------------------------------------------------------


def _xdg(var: str, default: Path) -> Path:
    raw = _env(var)
    return Path(raw).expanduser() if raw else default


def app_data_paths() -> list[Path]:
    """Package-Purger-owned files/dirs, conservative + explicit.

    Never includes protected roots, the project root, user content outside
    app-owned names, or `PACKAGE_PURGER_THEMES`. Honors XDG overrides and
    `PACKAGE_PURGER_CONFIG` / `PACKAGE_PURGER_LOG_DIR` /
    `PACKAGE_PURGER_TRASH_DIR`.
    """
    home = Path.home()
    xdg_config = _xdg("XDG_CONFIG_HOME", home / ".config")
    xdg_data = _xdg("XDG_DATA_HOME", home / ".local" / "share")
    xdg_cache = _xdg("XDG_CACHE_HOME", home / ".cache")
    xdg_state = _xdg("XDG_STATE_HOME", home / ".local" / "state")

    out: list[Path] = [
        xdg_config / APP_DATA_NAME,
        xdg_data / APP_DATA_NAME,
        xdg_cache / APP_DATA_NAME,
        xdg_state / APP_DATA_NAME,
        # system trash quarantine (root-owned; removed with sudo fallback)
        _QUARANTINE_DEFAULT,
        _QUARANTINE_DEFAULT.parent,
        Path(_env("PACKAGE_PURGER_TRASH_DIR")) if _env("PACKAGE_PURGER_TRASH_DIR") else _QUARANTINE_DEFAULT,
    ]
    # .desktop + icons we own (user + system handled by package manager; user ones here)
    apps = xdg_data / "applications"
    icons_root = xdg_data / "icons"
    for stem in ("package-purger", GUI_PACKAGE_NAME, PY_PACKAGE_NAME):
        out.append(apps / f"{stem}.desktop")
        out.append(apps / f"{stem}.Desktop".lower())
    # canonical GTK app id `.desktop` created by icons.ensure_user_install()
    out.append(apps / "com.packagepurger.Gui.desktop")
    try:
        if apps.is_dir():
            for f in apps.iterdir():
                if (
                    f.name.startswith(("package-purger", "package_purger", "com.packagepurger.Gui"))
                    and f.suffix == ".desktop"
                ):
                    out.append(f)
    except OSError:
        pass
    try:
        if icons_root.is_dir():
            for f in icons_root.rglob("package-purger*"):
                out.append(f)
            for f in icons_root.rglob("package_purger*"):
                out.append(f)
            for f in icons_root.rglob("com.packagepurger.Gui*"):
                out.append(f)
    except OSError:
        pass
    # `PACKAGE_PURGER_CONFIG` override is a *file*; remove just it (+tmp),
    # never its parent directory.
    cfg_override = _env("PACKAGE_PURGER_CONFIG")
    if cfg_override:
        p = Path(cfg_override).expanduser()
        out.append(p)
        out.append(p.with_name(p.name + ".tmp"))

    # `PACKAGE_PURGER_LOG_DIR` override: remove only app log files inside,
    # not the whole (possibly shared) directory.
    log_dir_override = _env("PACKAGE_PURGER_LOG_DIR")
    if log_dir_override:
        d = Path(log_dir_override).expanduser()
        out.append(d / "package-purger.log")
        for i in range(1, 10):
            out.append(d / f"package-purger.log.{i}")

    # transient privilege scratch + askpass (also scrubbed by privilege)
    tmp_bases = [
        Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile_dir()),
        Path(tempfile_dir()),
        Path(tempfile.gettempdir()),
    ]
    for base in tmp_bases:
        try:
            if base.is_dir():
                for f in base.iterdir():
                    if (
                        f.name.startswith("package-purger-askpass-")
                        or f.name.startswith("package-purger-priv-")
                        or f.name.startswith("package-purger-trash-")
                        or f.name == "package-purger-icons"
                    ):
                        out.append(f)
        except OSError:
            pass

    # dedup, filter protected + project
    seen: set[str] = set()
    clean: list[Path] = []
    for p in out:
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        if _is_project_path(p):
            continue
        try:
            if paths.is_protected(p):
                continue
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "app_data_paths", _exc)
        clean.append(p)
    return clean


def tempfile_dir() -> str:
    return os.environ.get("TMPDIR") or os.environ.get("TEMP") or "/tmp"


def _is_project_path(p: Path) -> bool:
    try:
        rp = p.resolve(strict=False)
    except OSError:
        rp = p
    try:
        if rp == PROJECT_ROOT or PROJECT_ROOT in rp.parents:
            return True
        if rp in PROJECT_ROOT.parents:
            return True
    except Exception:
        return True
    return False


# ---------------------------------------------------------------------------
# Optional scanner leftovers (opt-in; app-owned data still removed raw last)
# ---------------------------------------------------------------------------


def self_candidates(install: SelfInstall, owned_before: list[str]) -> set[str]:
    cands: set[str] = set(SELF_NAMES)
    names = list(install.packages)
    if install.snap_name:
        names.append(install.snap_name)
    if install.appimage_path:
        names.append(install.appimage_path.stem)
    if install.pip_distribution:
        names.append(install.pip_distribution)
    for extra in install.appimage_files:
        names.append(extra.stem)
    names += [APP_PACKAGE_NAME, GUI_PACKAGE_NAME, PY_PACKAGE_NAME]
    for name in names:
        if not name:
            continue
        try:
            cands |= candidates.simple_candidates(name)
            cands |= candidates.expand(name)
            cands |= candidates.candidates_for_removed(name)
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "self_candidates", _exc)
        cands.add(name)
    # package-owned metadata captured *before* removal
    for owned in owned_before:
        # only keep leftover-name candidates, never treat owned paths as names
        base = Path(owned.rstrip("/")).name
        if base and len(candidates.norm(base)) >= 2 and candidates.norm(base) not in candidates.DANGEROUS:
            try:
                cands |= candidates.expand(base)
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "self_candidates", _exc)
    return {
        c
        for c in cands
        if candidates.norm(c) not in candidates.DANGEROUS and len(candidates.norm(c)) >= 2 or c in SELF_NAMES
    }


def _is_app_owned(p: Path) -> bool:
    s = str(p)
    try:
        rp = p.resolve(strict=False)
    except OSError:
        rp = p
    for owned in app_data_paths():
        try:
            if rp == owned or owned in rp.parents or rp == owned.resolve(strict=False):
                return True
        except OSError:
            if s == str(owned):
                return True
    return False


def capture_owned_before(install: SelfInstall) -> list[str]:
    """Package-manager-owned files, captured BEFORE uninstall."""
    owned: list[str] = []
    if install.kind == "native":
        for name in install.packages:
            try:
                owned.extend(pacman.package_files(name) or [])
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "capture_owned_before", _exc)
            try:
                owned.extend(pacman.owned_paths(name) or [])
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "capture_owned_before", _exc)
    return owned


def collect_leftovers(
    install: SelfInstall,
    *,
    include_system: bool = True,
    deep: bool = False,
    max_results: int = 200,
    max_depth: int = 3,
    owned_before: list[str] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[Path]:
    """Find app-owned scanner leftovers; app-owned data excluded here."""
    roots = paths.all_roots(include_system)
    cands = self_candidates(install, owned_before or [])
    found = scanner.find_leftovers(
        cands, roots, deep=deep, max_results=max_results, max_depth=max_depth, should_stop=should_stop
    )
    out: list[Path] = []
    seen: set[str] = set()
    # ownership snapshot of currently installed packages
    try:
        installed = pacman.installed_packages()
    except Exception:
        installed = set()
    try:
        pacman.prefetch_owner_cache([str(p) for p in found])
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "collect_leftovers", _exc)
    for p in found:
        key = str(p)
        if key in seen:
            continue
        # app-owned data is handled separately, raw, at the end
        if _is_app_owned(p):
            continue
        # require exact app-owned name; never remove unrelated `package-purger-*`
        if not _name_is_app_leftover(p):
            continue
        # never delete a path owned by another installed package
        try:
            owner = pacman.other_owner(key)
        except Exception:
            owner = None
        if (
            owner is not None
            and owner in installed
            and candidates.norm(owner)
            not in {candidates.norm(APP_PACKAGE_NAME), candidates.norm(GUI_PACKAGE_NAME), PY_PACKAGE_NAME.lower()}
        ):
            continue
        seen.add(key)
        out.append(p)
    return out


# ---------------------------------------------------------------------------
# Package-manager removal per install kind
# ---------------------------------------------------------------------------


def _sudo(cmd: list[str]) -> list[str]:
    try:
        if os.geteuid() == 0:
            return cmd
    except (AttributeError, OSError):
        return cmd
    if os.environ.get("SUDO_ASKPASS"):
        return ["sudo", "-A"] + cmd
    return ["sudo"] + cmd


def _run(cmd: list[str], log: LogFn) -> tuple[bool, str]:
    log("  $ " + " ".join(cmd))
    try:
        cp = subprocess.run(cmd, check=False, text=True, capture_output=True, env=env_for_cmd(cmd))
    except FileNotFoundError as exc:
        return False, str(exc)
    msg = ((cp.stdout or "") + (cp.stderr or "")).strip()
    return cp.returncode == 0, msg


def remove_application(
    install: SelfInstall, dry_run: bool, log: LogFn, remove_appimage_file: bool = False, remove_orphans: bool = False
) -> tuple[list[str], list[str]]:
    """Remove the app itself. Returns (removed, errors)."""
    removed: list[str] = []
    errors: list[str] = []
    if install.kind == "native":
        pm = install.package_manager or "unknown"
        for name in install.packages:
            ok, msg = pacman.remove_package(name, dry_run, remove_orphans=False, force_system=False)
            log(f"remove {name}: {msg}")
            if ok:
                removed.append(name)
            else:
                errors.append(f"remove {name}: {msg}")
        if remove_orphans and not dry_run:
            try:
                if pm == "pacman":
                    orph = pacman.orphans()
                    for o in orph:
                        if o in pacman.CRITICAL_PACKAGES or candidates.norm(o) in {
                            candidates.norm(APP_PACKAGE_NAME),
                            candidates.norm(GUI_PACKAGE_NAME),
                        }:
                            continue
                        ok, msg = pacman.remove_package(o, dry_run, force_system=False)
                        log(f"  remove orphan {o}: {msg}")
                        if not ok:
                            errors.append(f"orphan {o}: {msg}")
            except Exception as exc:
                errors.append(f"orphans: {exc}")
        return removed, errors
    if install.kind == "snap":
        name = install.snap_name or APP_PACKAGE_NAME
        cmd = _sudo(["snap", "remove", "--purge", name])
        if dry_run:
            log("dry-run: " + " ".join(cmd))
            removed.append(name)
            return removed, errors
        ok, msg = _run(cmd, log)
        if ok:
            removed.append(name)
        else:
            errors.append(f"snap remove {name}: {msg or 'failed'}")
        return removed, errors
    if install.kind in ("pip",):
        dist = install.pip_distribution or APP_PACKAGE_NAME
        cmd = [sys.executable, "-m", "pip", "uninstall", "-y", dist]
        if dry_run:
            log("dry-run: " + " ".join(cmd))
            removed.append(dist)
            return removed, errors
        ok, msg = _run(cmd, log)
        if ok:
            removed.append(dist)
        else:
            errors.append(f"pip uninstall {dist}: {msg or 'failed'}")
        return removed, errors
    if install.kind == "pipx":
        name = install.pipx_name or APP_PACKAGE_NAME
        cmd = ["pipx", "uninstall", name]
        if dry_run:
            log("dry-run: " + " ".join(cmd))
            removed.append(name)
            return removed, errors
        ok, msg = _run(cmd, log)
        if ok:
            removed.append(name)
        else:
            errors.append(f"pipx uninstall {name}: {msg or 'failed'}")
        return removed, errors
    if install.kind == "appimage":
        # Nothing registered with a package manager. App-owned data is removed
        # separately. The AppImage *file* is removed ONLY on explicit request.
        removed.append("(no package to uninstall; AppImage is not registered)")
        if remove_appimage_file:
            targets = list(install.appimage_files)
            cur = install.appimage_path
            if cur and cur not in targets:
                targets.append(cur)
            for t in targets:
                t = Path(t)
                # safety: only real files, never protected, never project
                try:
                    if appimage._protected(t) or _is_project_path(t):  # noqa: SLF001
                        errors.append(f"refused (protected): {t}")
                        continue
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "remove_application", _exc)
                if dry_run:
                    log(f"dry-run: remove AppImage {t}")
                    removed.append(str(t))
                    continue
                if _raw_remove(t, log):
                    removed.append(str(t))
                else:
                    errors.append(f"remove AppImage {t} failed")
            # appimaged-style sidecars next to each removed/kept image handled as app-owned data
        return removed, errors
    # source / unknown: nothing packaged to remove; leftovers-only
    log(f"install kind {install.kind!r}: no package to uninstall; app-owned data + leftovers only")
    return removed, errors


def remove_appimage_sidecars(install: SelfInstall, dry_run: bool, log: LogFn) -> list[str]:
    """Remove `<appimage>.home` / `<appimage>.config` sidecar dirs (app-owned)."""
    removed: list[str] = []
    imgs = list(install.appimage_files)
    if install.appimage_path:
        imgs.append(install.appimage_path)
    for img in imgs:
        for suf in (".home", ".config"):
            side = Path(str(img) + suf)
            if not (side.exists() or side.is_symlink()):
                continue
            try:
                if appimage._protected(side):  # noqa: SLF001
                    continue
            except Exception as _exc:
                get_logger(__name__).debug("%s: %s", "remove_appimage_sidecars", _exc)
            if dry_run:
                log(f"dry-run: remove sidecar {side}")
                removed.append(str(side))
                continue
            if _raw_remove(side, log):
                removed.append(str(side))
    return removed


# ---------------------------------------------------------------------------
# Safe raw removal (app-owned only; journal disabled by caller)
# ---------------------------------------------------------------------------


def _is_app_artifact(p: Path) -> bool:
    """App-generated artifact inside project root (never source; safe to drop)."""
    try:
        rp = p.resolve(strict=False)
    except OSError:
        rp = p
    try:
        if not (rp == PROJECT_ROOT or PROJECT_ROOT in rp.parents):
            return False
    except Exception:
        return False
    name = p.name
    if name in ("build", "dist", "__pycache__", ".pytest_cache"):
        return True
    if name.endswith(".egg-info"):
        return True
    # anything nested inside app-generated artifact dirs
    for anc in p.parents:
        if anc.name in ("build", "dist", "__pycache__", ".pytest_cache") or anc.name.endswith(".egg-info"):
            return True
        if anc == PROJECT_ROOT:
            break
    return False


def _raw_remove(p: Path, log: LogFn) -> bool:
    p = Path(p)
    try:
        if not p.exists() and not p.is_symlink():
            return True
    except OSError:
        pass
    # never remove protected roots / ancestors / project
    try:
        if paths.is_protected(p):
            log(f"  refused (protected): {p}")
            return False
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "_raw_remove", _exc)
    if _is_project_path(p) and not _is_app_artifact(p):
        log(f"  refused (project root): {p}")
        return False
    try:
        if p.is_symlink() or p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
        return True
    except OSError:
        # root-owned (e.g. /var/lib/package-purger): try sudo rm -rf
        try:
            cmd = _sudo(["rm", "-rf", "--", str(p)])
            cp = subprocess.run(cmd, check=False, text=True, capture_output=True, env=env_for_cmd(cmd))
            if cp.returncode == 0:
                return True
            log(f"  remove failed {p}: {(cp.stderr or cp.stdout or '').strip()}")
            return False
        except FileNotFoundError as exc:
            log(f"  remove failed {p}: {exc}")
            return False


def project_app_artifacts() -> list[Path]:
    """App-generated build artifacts inside a source checkout; never source."""
    out: list[Path] = []
    for name in ("build", "dist", ".pytest_cache"):
        p = PROJECT_ROOT / name
        if p.exists() or p.is_symlink():
            out.append(p)
    try:
        for p in PROJECT_ROOT.iterdir():
            if p.name.endswith(".egg-info"):
                out.append(p)
    except OSError:
        pass
    try:
        for p in PROJECT_ROOT.rglob("__pycache__"):
            out.append(p)
    except OSError:
        pass
    return out


def remove_app_data(dry_run: bool, log: LogFn) -> list[str]:
    """Remove app-owned config/data/cache LAST. Requires journal disabled."""
    removed: list[str] = []
    for p in app_data_paths():
        if dry_run:
            log(f"dry-run: remove app data {p}")
            removed.append(str(p))
            continue
        if _raw_remove(p, log):
            removed.append(str(p))
    return removed


def remove_project_artifacts(dry_run: bool, log: LogFn) -> list[str]:
    """Remove app-generated artifacts inside a source checkout; never source."""
    removed: list[str] = []
    for p in project_app_artifacts():
        if dry_run:
            log(f"dry-run: remove build artifact {p}")
            removed.append(str(p))
            continue
        if _raw_remove(p, log):
            removed.append(str(p))
    return removed


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


@dataclass
class SelfUninstallResult:
    ok: bool
    kind: str
    removed_packages: list[str] = field(default_factory=list)
    removed_leftovers: list[Path] = field(default_factory=list)
    removed_app_data: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False
    snapshot: dict | None = None

    def summary(self) -> str:
        bits = [
            f"kind={self.kind}",
            f"packages={len(self.removed_packages)}",
            f"leftovers={len(self.removed_leftovers)}",
            f"app_data={len(self.removed_app_data)}",
        ]
        if self.errors:
            bits.append(f"errors={len(self.errors)}")
        return " ".join(bits)


def run_self_uninstall(
    *,
    remove_leftovers: bool = False,
    delete_appimage: bool = False,
    remove_orphans: bool = False,
    include_system: bool = True,
    deep: bool = False,
    trash: bool = False,
    snapshot: bool = False,
    snapshot_manager: str | None = None,
    sudo_password: str | None = None,
    dry_run: bool = False,
    max_results: int = 200,
    max_depth: int = 3,
    should_stop: Callable[[], bool] | None = None,
    log: LogFn | None = print,
    logger=None,
) -> SelfUninstallResult:
    """Execute self-uninstall. Caller MUST have obtained explicit confirmation.

    Ordering: snapshot -> capture owned-before -> remove app -> clear caches
    -> optional scanner leftovers -> app-owned data LAST -> disable journal
    before app-data removal -> scrub privilege scratch. Scanner leftovers are
    opt-in; app-owned data is always removed.
    """
    logger = logger or _LOGGER
    if log is None:
        log = print
    install = detect_install()
    result = SelfUninstallResult(ok=False, kind=install.kind, dry_run=dry_run)

    if install.kind == "unknown":
        log("could not detect installation type; will only clean app-owned data" + (" + leftovers" if remove_leftovers else ""))

    log_action(
        "self_uninstall",
        kind=install.kind,
        packages=install.packages,
        remove_leftovers=remove_leftovers,
        delete_appimage=delete_appimage,
        dry_run=dry_run,
    )

    operation_id = journal._op_id()  # noqa: SLF001 - reuse op id scheme

    snap_journal = None
    try:
        with privileged(sudo_password):
            # 1. optional system snapshot BEFORE anything destructive
            if snapshot and not dry_run:
                snap_result = snapshots.create_snapshot(
                    "python3 -m package_purger self-uninstall", manager=snapshot_manager, log=log
                )
                if not snap_result:
                    result.errors.append(f"snapshot failed: {snap_result.message}; aborted")
                    log("snapshot failed; nothing deleted.")
                    return result
                snap_journal = snapshots.snapshot_journal_dict(getattr(snap_result, "snapshot", None))
                result.snapshot = snap_journal
            elif snapshot and dry_run:
                snap_result = snapshots.create_snapshot(
                    "python3 -m package_purger self-uninstall", dry_run=True, manager=snapshot_manager, log=log
                )

            # 2. capture package-owned files BEFORE uninstall
            owned_before = capture_owned_before(install)

            # 3. uninstall the application itself
            removed_pkgs, pkg_errors = remove_application(
                install,
                dry_run,
                log,
                remove_appimage_file=delete_appimage,
                remove_orphans=remove_orphans,
            )
            result.removed_packages.extend(removed_pkgs)
            result.errors.extend(pkg_errors)

            # AppImage sidecars are app-owned regardless of file choice
            if install.kind == "appimage":
                try:
                    result.removed_packages.extend(remove_appimage_sidecars(install, dry_run, log))
                except Exception as exc:
                    result.errors.append(f"appimage sidecars: {exc}")

            # 4. invalidate caches
            for clear in (
                pacman.clear_is_installed_cache,
                pacman.clear_pm_cache,
                pacman.clear_owner_cache,
                operations.clear_flatpak_cache,
            ):
                try:
                    clear()
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "run_self_uninstall", _exc)
            # 5. optional scanner leftovers; app-owned data excluded here
            leftover_paths: list[Path] = []
            if remove_leftovers:
                leftover_paths = collect_leftovers(
                    install,
                    include_system=include_system,
                    deep=deep,
                    max_results=max_results,
                    max_depth=max_depth,
                    owned_before=owned_before,
                    should_stop=should_stop,
                )
                log(f"leftovers found: {len(leftover_paths)}")
                for p in leftover_paths:
                    log(f"  {p} ({paths.size_label(p)})")
                sizes = [paths.estimate_size(p) for p in leftover_paths]
                total = sum(s for s, _ in sizes)
                suffix = "" if all(c for _, c in sizes) else "+"
                if leftover_paths:
                    log(f"leftover estimate: {paths.format_size(total)}{suffix}")
                for p in leftover_paths:
                    if should_stop is not None and should_stop():
                        log("stopped")
                        break
                    ok, msg = purger.delete_path(
                        p,
                        dry_run=dry_run,
                        owner_pkg=APP_PACKAGE_NAME,
                        trash=trash,
                        snapshot=snap_journal,
                        operation_id=operation_id,
                    )
                    log(f"  {p}: {msg}")
                    if ok and not dry_run:
                        result.removed_leftovers.append(p)
                    elif not ok:
                        result.errors.append(f"leftover {p}: {msg}")
                        log_error(msg, context="self_uninstall.leftover", path=str(p))

            # 6. app-owned data LAST; stop journaling + logging first so
            # nothing re-creates `~/.local/share/package-purger`.
            if not dry_run:
                try:
                    journal.set_enabled(False)
                except AttributeError:
                    pass
                try:
                    from .log_setup import shutdown_logging

                    shutdown_logging()
                except Exception as _exc:
                    get_logger(__name__).debug("%s: %s", "run_self_uninstall", _exc)
            try:
                result.removed_app_data.extend(remove_app_data(dry_run, log))
            except Exception as exc:
                result.errors.append(f"app data: {exc}")
            if install.kind == "source":
                try:
                    result.removed_app_data.extend(remove_project_artifacts(dry_run, log))
                except Exception as exc:
                    result.errors.append(f"build artifacts: {exc}")
    except Exception as exc:  # never crash the app on self-uninstall
        result.errors.append(str(exc))
        try:
            log_error(exc, context="self_uninstall")
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "run_self_uninstall", _exc)
    finally:
        # scrub transient sudo askpass + private tmp; never touches app data
        try:
            from . import privilege

            privilege._cleanup_all()  # noqa: SLF001
        except Exception as _exc:
            get_logger(__name__).debug("%s: %s", "run_self_uninstall", _exc)
        # do NOT re-enable journal into a tree we just removed

    result.ok = not result.errors
    return result
