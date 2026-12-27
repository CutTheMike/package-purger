"""Package-manager abstraction for major Linux distributions."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

from . import os_detect
from .log_setup import get_logger, log_command, log_error
from .privilege import env_for_cmd, sudo_prefix

PREFIXES = (
    "python-",
    "python3-",
    "lib32-",
    "lib",
    "gtk-",
    "qt5-",
    "qt6-",
    "qt-",
    "gnome-",
    "kde-",
    "xorg-",
    "gstreamer-",
    "perl-",
    "ruby-",
    "nodejs-",
)

_PM_CACHE: str | None = None

StopCheck = Callable[[], bool]
InstalledDetails = dict[str, object]


def _pm() -> str:
    # Phase 3: cache package-manager detection; `clear_pm_cache`.
    global _PM_CACHE
    if _PM_CACHE is not None:
        return _PM_CACHE
    try:
        _PM_CACHE = os_detect.detect_package_manager()
    except Exception:
        _PM_CACHE = "unknown"
    return _PM_CACHE


def clear_pm_cache() -> None:
    global _PM_CACHE
    _PM_CACHE = None


def _family() -> str:
    try:
        family = os_detect.os_family()
        return family if isinstance(family, str) else "unknown"
    except Exception:
        return "unknown"


def _critical_for(pm: str) -> set[str]:
    if pm == "pacman":
        return {
            "base",
            "linux",
            "linux-lts",
            "linux-zen",
            "linux-hardened",
            "glibc",
            "pacman",
            "systemd",
            "grub",
            "mkinitcpio",
            "filesystem",
            "bash",
            "coreutils",
            "gcc-libs",
            "glib2",
        }
    if pm == "apt":
        return {"libc6", "systemd", "apt", "dpkg", "bash", "coreutils", "ubuntu-minimal", "base-files"}
    if pm in ("dnf", "yum"):
        return {"glibc", "systemd", "dnf", "rpm", "bash", "coreutils", "kernel", "kernel-core"}
    if pm == "zypper":
        return {"glibc", "systemd", "zypper", "rpm", "bash", "coreutils", "kernel-default"}
    if pm == "apk":
        return {"musl", "apk-tools", "busybox", "alpine-base", "openrc"}
    return set()


# CRITICAL_PACKAGES is resolved dynamically so detection reflects the current env.
def __getattr__(name: str) -> set[str]:
    if name == "CRITICAL_PACKAGES":
        return _critical_for(_pm())
    raise AttributeError(name)


_LOGGER = get_logger("pkgman")


def _child_env(cmd: list[str]) -> dict[str, str]:
    """Child environment with stable C locale for parseable package output."""
    env = env_for_cmd(cmd)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def run(
    cmd: list[str], check: bool = True, capture: bool = False, input_text: str | None = None
) -> subprocess.CompletedProcess[str]:
    log_command(cmd)
    _LOGGER.debug("run %r check=%s capture=%s", cmd, check, capture)
    try:
        return subprocess.run(
            cmd, check=check, text=True, capture_output=capture, input=input_text, env=_child_env(cmd)
        )
    except Exception as exc:
        log_error(exc, context="pkgman.run", cmd=cmd)
        raise


def _sudo(cmd: list[str]) -> list[str]:
    # CLEANUP de-dup: shared privilege.sudo_prefix
    prefix: list[str] = sudo_prefix()
    return prefix + cmd


def installed_packages() -> set[str]:
    pm = _pm()
    try:
        if pm == "pacman":
            cp = run(["pacman", "-Q"], check=False, capture=True)
            return {ln.split()[0] for ln in (cp.stdout or "").splitlines() if ln.split()}
        if pm == "apt":
            # C3: list only packages whose dpkg status is exactly `installed`;
            # `dpkg-query -W` alone also lists `not-installed`/`config-files`.
            cp = run(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Status}\n"], check=False, capture=True)
            out: set[str] = set()
            for ln in (cp.stdout or "").splitlines():
                if not ln.strip():
                    continue
                parts = ln.split("\t")
                name = parts[0].strip()
                status = parts[1].strip() if len(parts) > 1 else ""
                if name and status == "installed":
                    out.add(name)
            return out
        if pm in ("dnf", "yum"):
            cp = run(["rpm", "-qa", "--qf", "%{NAME}\n"], check=False, capture=True)
            return {ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()}
        if pm == "zypper":
            cp = run(["rpm", "-qa", "--qf", "%{NAME}\n"], check=False, capture=True)
            return {ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()}
        if pm == "apk":
            cp = run(["apk", "info"], check=False, capture=True)
            return {ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()}
    except FileNotFoundError:
        pass
    return set()


_IS_INSTALLED_CACHE: dict[str, bool] = {}


def clear_is_installed_cache() -> None:
    _IS_INSTALLED_CACHE.clear()


def is_installed(name: str) -> bool:
    pm = _pm()
    # Phase 3: memoize install-state queries; `clear_is_installed_cache`.
    ck = f"{pm}\x00{name}"
    if ck in _IS_INSTALLED_CACHE:
        return _IS_INSTALLED_CACHE[ck]
    result = False
    try:
        if pm == "pacman":
            cp = run(["pacman", "-Q", name], check=False, capture=True)
            result = cp.returncode == 0
        elif pm == "apt":
            cp = run(["dpkg-query", "-W", "-f=${db:Status-Status}", name], check=False, capture=True)
            # C2: dpkg emits `not-installed`/`half-installed`; require exact `installed`.
            result = cp.returncode == 0 and (cp.stdout or "").strip() == "installed"
        elif pm in ("dnf", "yum"):
            cp = run(["rpm", "-q", name], check=False, capture=True)
            result = cp.returncode == 0
        elif pm == "zypper":
            cp = run(["rpm", "-q", name], check=False, capture=True)
            result = cp.returncode == 0
        elif pm == "apk":
            cp = run(["apk", "info", "-e", name], check=False, capture=True)
            result = cp.returncode == 0
    except FileNotFoundError:
        result = False
    _IS_INSTALLED_CACHE[ck] = result
    return result


def package_info(name: str) -> dict[str, str]:
    pm = _pm()
    info: dict[str, str] = {}
    try:
        if pm == "pacman":
            for cmd in (["pacman", "-Qi", name], ["pacman", "-Si", name]):
                cp = run(cmd, check=False, capture=True)
                if cp.returncode == 0 and cp.stdout:
                    break
            else:
                return {}
            current_key = None
            for line in cp.stdout.splitlines():
                m = re.match(r"^([A-Za-z][A-Za-z ]*?)\s*:\s*(.*)$", line)
                if m:
                    current_key = m.group(1).strip()
                    info[current_key] = m.group(2).strip()
                elif current_key and line.startswith(" "):
                    info[current_key] += " " + line.strip()
            return info
        if pm == "apt":
            # prefer apt-cache show
            if shutil.which("apt-cache"):
                cp = run(["apt-cache", "show", name], check=False, capture=True)
                if cp.returncode == 0 and cp.stdout:
                    for line in cp.stdout.splitlines():
                        if ":" in line and not line.startswith(" "):
                            key, _, val = line.partition(":")
                            info[key.strip()] = val.strip()
                    # map debian fields
                    out = {}
                    if "Package" in info:
                        out["Name"] = info["Package"]
                    for src, dst in (
                        ("Provides", "Provides"),
                        ("Replaces", "Replaces"),
                        ("Conflicts", "Conflicts With"),
                        ("Breaks", "Conflicts With"),
                        ("Depends", "Depends On"),
                        ("Pre-Depends", "Depends On"),
                        ("Recommends", "Recommends"),
                    ):
                        if src in info:
                            val = info[src].replace(",", " ")
                            out[dst] = (out[dst] + " " + val) if dst in out else val
                    return out
            # fallback dpkg-query
            cp = run(
                ["dpkg-query", "-W", "-f=${Package}\t${Provides}\t${Replaces}\t${Conflicts}\n", name],
                check=False,
                capture=True,
            )
            if cp.returncode == 0 and cp.stdout:
                parts = cp.stdout.strip().split("\t")
                if parts:
                    info["Name"] = parts[0]
                if len(parts) > 1 and parts[1].strip():
                    info["Provides"] = parts[1].strip()
                if len(parts) > 2 and parts[2].strip():
                    info["Replaces"] = parts[2].strip()
                if len(parts) > 3 and parts[3].strip():
                    info["Conflicts With"] = parts[3].strip()
            return info
        if pm in ("dnf", "yum", "zypper"):
            cp = run(["rpm", "-qi", name], check=False, capture=True)
            if cp.returncode != 0 or not cp.stdout:
                return {}
            current_key = None
            for line in cp.stdout.splitlines():
                m = re.match(r"^([A-Za-z][A-Za-z ]*?)\s*:\s*(.*)$", line)
                if m:
                    current_key = m.group(1).strip()
                    info[current_key] = m.group(2).strip()
                elif current_key and line.startswith(" "):
                    info[current_key] += " " + line.strip()
            # normalize Provides from rpm
            cp2 = run(["rpm", "-q", "--provides", name], check=False, capture=True)
            if cp2.returncode == 0 and cp2.stdout:
                info["Provides"] = " ".join(cp2.stdout.split())
            cp3 = run(["rpm", "-q", "--obsoletes", name], check=False, capture=True)
            if cp3.returncode == 0 and cp3.stdout:
                info["Replaces"] = " ".join(cp3.stdout.split())
            cp4 = run(["rpm", "-q", "--conflicts", name], check=False, capture=True)
            if cp4.returncode == 0 and cp4.stdout:
                info["Conflicts With"] = " ".join(cp4.stdout.split())
            return info
        if pm == "apk":
            cp = run(["apk", "info", "-v", name], check=False, capture=True)
            # apk info doesn't give provides easily; return basic
            if cp.returncode == 0:
                info["Name"] = name
            return info
    except FileNotFoundError:
        pass
    return {}


def package_files(name: str) -> list[str]:
    pm = _pm()
    paths: list[str] = []
    try:
        if pm == "pacman":
            cp = run(["pacman", "-Ql", name], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2:
                    paths.append(parts[1])
            return paths
        if pm == "apt":
            cp = run(["dpkg", "-L", name], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                line = line.strip()
                if line:
                    paths.append(line)
            return paths
        if pm in ("dnf", "yum", "zypper"):
            cp = run(["rpm", "-ql", name], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                line = line.strip()
                if line:
                    paths.append(line)
            return paths
        if pm == "apk":
            cp = run(["apk", "info", "-L", name], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                line = line.strip()
                if line and not line.endswith(":"):
                    paths.append(line if line.startswith("/") else "/" + line)
            return paths
    except FileNotFoundError:
        pass
    return paths


def removed_package_names() -> list[str]:
    pm = _pm()
    names: set[str] = set()
    try:
        if pm == "pacman":
            log = Path("/var/log/pacman.log")
            if log.exists():
                text = log.read_text(errors="replace")
                for m in re.finditer(r"\[ALPM\] removed ([^\s(]+)", text):
                    names.add(m.group(1))
            return sorted(names)
        if pm == "apt":
            for logfile in ("/var/log/dpkg.log", "/var/log/dpkg.log.1"):
                p = Path(logfile)
                if not p.exists():
                    continue
                try:
                    text = p.read_text(errors="replace")
                except OSError:
                    continue
                for m in re.finditer(r"\b(?:remove|purge)\s+(\S+?)(?::\S+)?\s", text):
                    names.add(m.group(1))
            return sorted(names)
        if pm in ("dnf", "yum"):
            # C5/XD-4: dnf5 logs to dnf5.log; keep dnf/yum legacy logs too.
            for logfile in (
                "/var/log/dnf5.log",
                "/var/log/dnf5.log.1",
                "/var/log/dnf.log",
                "/var/log/dnf.log.1",
                "/var/log/yum.log",
            ):
                p = Path(logfile)
                if not p.exists():
                    continue
                try:
                    text = p.read_text(errors="replace")
                except OSError:
                    continue
                for m in re.finditer(r"\bRemoved:\s*(\S+)", text):
                    names.add(_extract_rpm_name(m.group(1)))
                for m in re.finditer(r"\bRemoving\s+(?:package\s+)?([A-Za-z0-9][A-Za-z0-9+._:-]*)", text):
                    token = m.group(1)
                    # Transaction prose ("Removing unused dependencies",
                    # "Removing dependent packages") carries no version, so
                    # require a digit before treating the token as a package.
                    if not re.search(r"\d", token):
                        continue
                    names.add(_extract_rpm_name(token))
            return sorted(names)
        if pm == "zypper":
            # C4: openSUSE zypper logs to /var/log/zypp/history (not dnf/yum logs).
            for name in _zypper_removed_names():
                names.add(name)
            return sorted(names)
        if pm == "apk":
            # XD-5: Alpine keeps no removed-package history by default.
            # Optional syslog/app log if operator configured one.
            for logfile in ("/var/log/apk.log",):
                p = Path(logfile)
                if not p.exists():
                    continue
                try:
                    text = p.read_text(errors="replace")
                except OSError:
                    continue
                for m in re.finditer(r"\b(?:del|delete|remove)\s+([a-z0-9][a-z0-9+._-]*)", text, re.IGNORECASE):
                    names.add(m.group(1))
            return sorted(names)
    except OSError:
        pass
    return sorted(names)


def _zypper_removed_names() -> list[str]:
    """Parse openSUSE `/var/log/zypp/history` for removed package names (C4).

    zypp history lines are `<timestamp>|<command>|<name>|<version>|...`;
    removals use `remove`/`uninstall`. Names are bare (no version/arch).
    """
    names: set[str] = set()
    p = Path("/var/log/zypp/history")
    if not p.exists():
        return []
    try:
        text = p.read_text(errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if len(fields) < 3:
            continue
        cmd = fields[1].strip().lower()
        if cmd in ("remove", "uninstall", "removed"):
            name = fields[2].strip()
            if name:
                names.add(name)
    return sorted(names)


def _parse_apt_autoremove(out: str) -> list[str]:
    """Parse `apt-get -s autoremove` `Remv <pkg>` lines."""
    names: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("Remv ") or line.startswith("Remove "):
            rest = line.split(None, 1)[1].strip()
            name = rest.split()[0].split(":", 1)[0].strip()
            if name:
                names.append(name)
    return names


def _parse_zypper_unneeded(out: str) -> list[str]:
    """Parse `zypper packages --unneeded` table rows.

    Real output has a leading status column and a repository column:
    ``i | @System | foo | 1.2-1 | 1.2-1 | x86_64``. Older/synthetic rows may
    omit them, so fall back to a two-column ``i | name`` layout.
    """
    names: list[str] = []
    for line in out.splitlines():
        if "|" not in line:
            continue
        fields = [f.strip() for f in line.split("|")]
        if not fields:
            continue
        status = fields[0]
        if len(fields) >= 6:
            if status not in ("i", "i+", "i-", "v", "S"):
                continue
            name = fields[2]
        else:
            if status not in ("i", "i+", "v", "", "S"):
                continue
            name = fields[1] if len(fields) > 1 else ""
        if name in ("Name", "name", "") or name.startswith("--") or set(name) <= {"-", "+"}:
            continue
        names.append(name)
    return names


def _parse_apk_orphaned(out: str) -> list[str]:
    """Parse `apk list --orphaned` `name-version` lines."""
    names: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.endswith(":"):
            continue
        name = re.split(r"-[0-9]", line, maxsplit=1)[0]
        if name:
            names.append(name)
    return names


def _dnf_frontends(pm: str) -> list[str]:
    out: list[str] = []
    if shutil.which("dnf5"):
        out.append("dnf5")
    if pm not in out and shutil.which(pm):
        out.append(pm)
    if "dnf" not in out and pm != "dnf" and shutil.which("dnf"):
        out.append("dnf")
    # Detection already chose *pm*; still try it when `which` cannot see it
    # (chroot, trimmed PATH, mocked environments).
    return out or [pm]


def _parse_dnf_autoremove(out: str) -> list[str]:
    """Parse dry-run `dnf autoremove --assumeno` package removal preview."""
    names: list[str] = []
    in_remove = False
    for raw in out.splitlines():
        line = raw.strip()
        if not line:
            in_remove = False
            continue
        low = line.lower()
        if low.startswith(("removing", "removed:", "packages to remove")):
            in_remove = True
            continue
        if low.startswith("transaction"):
            # Summary counts ("Removing:\n 2 packages") are not package rows.
            break
        if low.startswith(("nothing to do", "complete", "dependencies resolved", "installing")):
            in_remove = False
            continue
        if not in_remove:
            continue
        token = line.split()[0].strip(",")
        if token in ("Package", "Name", "Removing", "Removed", "State") or token.isdigit():
            continue
        token = re.sub(r"\.(x86_64|noarch|aarch64|i686|ppc64le|s390x|armv7hl|riscv64)$", "", token)
        marker = token.rfind("-")
        if marker > 0:
            # strip version-release suffix `-1.2.3-4.fc44`
            token = re.sub(r"-[0-9][^-]*(-[^-]*)?$", "", token)
        if re.match(r"^[A-Za-z0-9][A-Za-z0-9+._-]*$", token):
            names.append(token)
    return sorted(set(names))


def _dnf_orphans(pm: str) -> list[str]:
    fronts = _dnf_frontends(pm)
    for front in fronts:
        try:
            cp = run([front, "repoquery", "--unneeded", "-q"], check=False, capture=True)
        except (FileNotFoundError, OSError):
            continue
        # repoquery prints NEVRA tokens; report bare package names.
        names = sorted(
            {_extract_rpm_name(x) for x in (cp.stdout or "").split() if x}
        )
        if names:
            return names
    for front in fronts:
        try:
            cp = run([front, "autoremove", "-q", "--assumeno"], check=False, capture=True)
        except (FileNotFoundError, OSError):
            continue
        names = _parse_dnf_autoremove(cp.stdout or "")
        if names:
            return names
    return []


def orphans() -> list[str]:
    pm = _pm()
    try:
        if pm == "pacman":
            cp = run(["pacman", "-Qdtq"], check=False, capture=True)
            return [x for x in (cp.stdout or "").split() if x]
        if pm == "apt":
            # Phase 2 / C6: native `apt autoremove` orphan set; prefer deborphan if present.
            if shutil.which("deborphan"):
                cp = run(["deborphan"], check=False, capture=True)
                out = [x for x in (cp.stdout or "").split() if x]
                if out:
                    return out
            cp = run(["apt-get", "-s", "autoremove"], check=False, capture=True)
            return _parse_apt_autoremove(cp.stdout or "")
        if pm in ("dnf", "yum"):
            # XD-4: dnf5 binary, `repoquery --unneeded`, then autoremove preview.
            return _dnf_orphans(pm)
        if pm == "zypper":
            # openSUSE `zypper remove --clean-deps` orphan set.
            cp = run(["zypper", "--non-interactive", "packages", "--unneeded"], check=False, capture=True)
            return _parse_zypper_unneeded(cp.stdout or "")
        if pm == "apk":
            # Alpine `apk list --orphaned`.
            cp = run(["apk", "list", "--orphaned"], check=False, capture=True)
            return _parse_apk_orphaned(cp.stdout or "")
    except FileNotFoundError:
        pass
    return []


def _dep_names(field: str | None) -> list[str]:
    """Extract bare package names from a pacman dependency field."""
    if not field or field in ("None", ""):
        return []
    # strip version constraints: `pkg (= 1.0)`, `pkg (>= 1.0)`, `pkg>=1.0`,
    # `pkg=1.0`, rpm `(64bit)` qualifiers, `<`/`>` comparators.
    cleaned = re.sub(r"\([^)]*\)", " ", field)
    names: list[str] = []
    for token in re.split(r"[\s,]+", cleaned):
        m = re.match(r"^([A-Za-z0-9@._+:-]+?)(?=[=<>~^]|$)", token)
        if m and m.group(1) not in ("None", ""):
            name = m.group(1)
            if re.match(r"^[0-9]+\.", name):  # bare version, not a package name
                continue
            names.append(name)
    return names


def package_deps(name: str) -> list[str]:
    """Packages that ``name`` depends on.

    Multi-distro: pacman `Depends On`; apt `Depends`/`Pre-Depends`; rpm
    `Requires`. Version constraints stripped by `_dep_names`.
    """
    pm = _pm()
    if pm in ("dnf", "yum", "zypper"):
        # `rpm -qi` does not emit Requires; `rpm -qR` lists capabilities.
        names = _rpm_package_deps(pm, name)
        if names:
            return names
    if pm == "apk":
        names = _apk_package_deps(name)
        if names:
            return names
    info = package_info(name)
    field = (
        info.get("Depends On")
        or info.get("Depends")
        or info.get("Pre-Depends")
        or info.get("Requires")
        or info.get("Requires(pre)")
    )
    return _dep_names(field)


def _apk_package_deps(name: str) -> list[str]:
    """Alpine `apk info -a` `depends on:` section; filter `so:` capabilities."""
    try:
        cp = run(["apk", "info", "-a", name], check=False, capture=True)
    except FileNotFoundError:
        return []
    if cp.returncode != 0:
        return []
    names: list[str] = []
    in_deps = False
    for line in (cp.stdout or "").splitlines():
        s = line.strip()
        low = s.lower()
        if low.endswith("depends on:") or low == "depends on:":
            in_deps = True
            continue
        if in_deps:
            if not s:
                in_deps = False
                continue
            if s.endswith(":") and not s.startswith("so:"):
                in_deps = False
                continue
            n = re.split(r"[>=<~! ]", s, maxsplit=1)[0].strip()
            if n.startswith("so:"):
                n = n.split(":", 1)[1].rsplit(".so", 1)[0].split(".so.")[0]
            n = re.split(r"-[0-9]", n, maxsplit=1)[0]
            if n and not n.startswith("so") and not n.startswith("libc.musl") and n not in ("so", "musl", "libc"):
                names.append(n)
    return names


def _rpm_package_deps(pm: str, name: str) -> list[str]:
    try:
        cp = run(["rpm", "-qR", name], check=False, capture=True)
    except FileNotFoundError:
        return []
    if cp.returncode != 0:
        return []
    names = [n for n in _dep_names(cp.stdout or "") if not _is_rpm_capability(n)]
    return names


def _is_rpm_capability(name: str) -> bool:
    """Filter rpm capability tokens (not real package names)."""
    if name in ("rpmlib", "None", "rtld", "ld-linux", "ld-linux-x86-64"):
        return True
    if name.startswith("rpmlib("):
        return True
    if ".so" in name or name.endswith(".so"):
        return True
    if name.startswith("/") or name.startswith("bin/") or name.startswith("sbin/"):
        return True
    if name.startswith("python(") or name.startswith("python3."):
        return True
    return False


def reverse_deps(name: str) -> list[str]:
    """Packages that currently require ``name`` (Required By).

    pacman `Required By`; rpm `_reverse_requires`; apt `apt-cache rdepends`.
    """
    info = package_info(name)
    field = info.get("Required By") or info.get("Required-By")
    names = _dep_names(field)
    if names:
        return names
    names = _reverse_requires(name)
    if names:
        return names
    return _apt_rdepends(name)


def _reverse_requires(name: str) -> list[str]:
    """rpm `--whatrequires` for non-pacman rpm systems."""
    if _pm() not in ("dnf", "yum", "zypper"):
        return []
    try:
        cp = run(["rpm", "-q", "--whatrequires", name], check=False, capture=True)
        if cp.returncode != 0:
            return []
        return [
            ln.strip()
            for ln in (cp.stdout or "").splitlines()
            if ln.strip() and "not found" not in ln and "no package" not in ln.lower()
        ]
    except FileNotFoundError:
        return []


def _apt_rdepends(name: str) -> list[str]:
    if _pm() != "apt":
        return []
    if not shutil.which("apt-cache"):
        return []
    try:
        cp = run(["apt-cache", "rdepends", name], check=False, capture=True)
        if cp.returncode != 0:
            return []
        out: list[str] = []
        for ln in (cp.stdout or "").splitlines()[1:]:
            ln = ln.strip()
            if ln and not ln.endswith(":") and not ln.startswith("|"):
                out.append(ln)
        return out
    except FileNotFoundError:
        return []


def orphaned_by_removing(pkg: str) -> list[str]:
    """Which packages would become orphans if ``pkg`` is removed.

    Definitive pre-removal analysis for pacman: a dependency ``D`` of ``pkg``
    is orphaned by removing ``pkg`` when nothing else currently requires ``D``
    and ``D`` was not explicitly installed by the user. Returns [] for
    non-pacman managers (not reliably determinable there).
    """
    pkg = (pkg or "").strip()
    if not pkg or _pm() != "pacman":
        return []
    installed = installed_packages()
    orphaned: list[str] = []
    for d in package_deps(pkg):
        if d == pkg or d not in installed:
            continue
        other_reqs = [r for r in reverse_deps(d) if r != pkg]
        if other_reqs:
            continue  # something else still needs it
        reason = package_info(d).get("Install Reason", "").lower()
        if "explicitly installed" in reason:
            continue  # user intentionally installed it; not an orphan-by-removal
        orphaned.append(d)
    return sorted(set(orphaned))


def owned_paths(pkg: str) -> list[str]:
    return [p for p in package_files(pkg) if p.strip() and p.strip() != "/"]


def remove_package(
    name: str, dry_run: bool, remove_orphans: bool = True, force_system: bool = False
) -> tuple[bool, str]:
    pm = _pm()
    # C8: refuse critical system packages unless explicitly forced; no caller
    # (CLI/GUI/orphans/MCP) can bypass this guard.
    if name in _critical_for(pm) and not force_system:
        return False, f"refusing to remove critical package {name!r}; pass force_system to override"
    if dry_run:
        return True, f"dry-run: {_remove_cmd_str(pm, name, remove_orphans)}"
    # Phase 3: install-state cache is invalid after a real removal attempt.
    clear_is_installed_cache()
    try:
        if pm == "pacman":
            cmd = ["pacman", "-Rns" if remove_orphans else "-Rn", "--noconfirm", name]
            if os.geteuid() != 0:
                cmd = _sudo(cmd)
            cp = run(cmd, check=False, capture=True)
            if cp.returncode != 0:
                return False, (cp.stderr or cp.stdout or "removal failed").strip()
            return True, "removed"
        if pm == "apt":
            cmd = ["apt-get", "remove", "--purge", "-y", name]
            if os.geteuid() != 0:
                cmd = _sudo(cmd)
            cp = run(cmd, check=False, capture=True)
            if cp.returncode != 0:
                return False, (cp.stderr or cp.stdout or "removal failed").strip()
            return True, "removed"
        if pm in ("dnf", "yum"):
            cmd = [pm, "remove", "-y", name]
            if os.geteuid() != 0:
                cmd = _sudo(cmd)
            cp = run(cmd, check=False, capture=True)
            if cp.returncode != 0:
                return False, (cp.stderr or cp.stdout or "removal failed").strip()
            return True, "removed"
        if pm == "zypper":
            cmd = ["zypper", "remove", "-y", name]
            if os.geteuid() != 0:
                cmd = _sudo(cmd)
            cp = run(cmd, check=False, capture=True)
            if cp.returncode != 0:
                return False, (cp.stderr or cp.stdout or "removal failed").strip()
            return True, "removed"
        if pm == "apk":
            cmd = ["apk", "del", name]
            if os.geteuid() != 0:
                cmd = _sudo(cmd)
            cp = run(cmd, check=False, capture=True)
            if cp.returncode != 0:
                return False, (cp.stderr or cp.stdout or "removal failed").strip()
            return True, "removed"
    except FileNotFoundError as e:
        return False, str(e)
    return False, f"unsupported package manager: {pm}"


def _remove_cmd_str(pm: str, name: str, remove_orphans: bool = True) -> str:
    if pm == "pacman":
        return f"pacman {'-Rns' if remove_orphans else '-Rn'} --noconfirm {name}"
    if pm == "apt":
        return f"apt-get remove --purge -y {name}"
    if pm in ("dnf", "yum"):
        return f"{pm} remove -y {name}"
    if pm == "zypper":
        return f"zypper remove -y {name}"
    if pm == "apk":
        return f"apk del {name}"
    return f"{pm} remove {name}"


def _query_output(cmd: list[str], should_stop: StopCheck | None = None, poll: float = 0.2) -> str | None:
    """Run a read-only query and return its stdout, or None when stopped.

    Only safe for queries: a killed query holds no database lock.
    """
    log_command(cmd)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=_child_env(cmd)
        )
    except FileNotFoundError:
        return None
    while True:
        try:
            out, _ = proc.communicate(timeout=poll)
            return out or ""
        except subprocess.TimeoutExpired:
            if should_stop is not None and should_stop():
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                return None


def installed_details(should_stop: StopCheck | None = None) -> list[InstalledDetails]:
    pm = _pm()
    if pm != "pacman":
        # C21: multi-distro Installed page. Minimal name/version for non-pacman;
        # pacman keeps full detail below.
        return _installed_details_generic(pm, should_stop)
    # reuse pacman logic
    stdout = _query_output(["pacman", "-Qi"], should_stop=should_stop)
    if stdout is None:
        return []
    blocks = stdout.split("\n\n")
    out: list[InstalledDetails] = []
    for block in blocks:
        if should_stop is not None and should_stop():
            break
        lines = [ln for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        info: dict[str, str] = {}
        current_key = None
        for line in lines:
            m = re.match(r"^([A-Za-z][A-Za-z ]*?)\s*:\s*(.*)$", line)
            if m:
                current_key = m.group(1).strip()
                info[current_key] = m.group(2).strip()
            elif current_key and line.startswith(" "):
                info[current_key] += " " + line.strip()
        name = info.get("Name")
        if not name:
            continue
        groups = info.get("Groups", "None")
        required_by = info.get("Required By", "None")
        req_count = 0 if required_by in ("", "None") else len(required_by.split())
        out.append(
            {
                "name": name,
                "version": info.get("Version", ""),
                "install_date": info.get("Install Date", ""),
                "reason": info.get("Install Reason", ""),
                "groups": groups,
                "required_by_count": req_count,
                "system_crucial": name in _critical_for(_pm()) or "base" in groups.lower().split() or req_count >= 20,
            }
        )
    return out


def _installed_details_generic(pm: str, should_stop: StopCheck | None = None) -> list[InstalledDetails]:
    """C21: minimal installed list for non-pacman managers (name + version)."""
    out: list[InstalledDetails] = []
    try:
        if pm == "apt":
            cp = run(
                ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Status}\n"], check=False, capture=True
            )
            for ln in (cp.stdout or "").splitlines():
                if should_stop is not None and should_stop():
                    break
                parts = ln.split("\t")
                if len(parts) < 3 or parts[2].strip() != "installed":
                    continue
                name = parts[0].strip()
                if name:
                    out.append(
                        {
                            "name": name,
                            "version": parts[1].strip(),
                            "package_type": "native",
                            "system_crucial": name in _critical_for(pm),
                        }
                    )
        elif pm in ("dnf", "yum", "zypper"):
            cp = run(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}\n"], check=False, capture=True)
            for ln in (cp.stdout or "").splitlines():
                if should_stop is not None and should_stop():
                    break
                parts = ln.split("\t")
                name = parts[0].strip()
                if name:
                    out.append(
                        {
                            "name": name,
                            "version": (parts[1].strip() if len(parts) > 1 else ""),
                            "package_type": "native",
                            "system_crucial": name in _critical_for(pm),
                        }
                    )
        elif pm == "apk":
            cp = run(["apk", "info", "-v"], check=False, capture=True)
            for ln in (cp.stdout or "").splitlines():
                if should_stop is not None and should_stop():
                    break
                ln = ln.strip()
                if not ln:
                    continue
                name = re.split(r"-[0-9]", ln, maxsplit=1)[0]
                out.append(
                    {
                        "name": name or ln,
                        "version": "",
                        "package_type": "native",
                        "system_crucial": (name or ln) in _critical_for(pm),
                    }
                )
    except FileNotFoundError:
        pass
    return out


def cached_package_files(name: str) -> list[str]:
    pm = _pm()
    if pm == "pacman":
        import glob as _glob

        paths = []
        for pattern in (f"/var/cache/pacman/pkg/{name}-*.pkg.tar.zst",):
            for archive in _glob.glob(pattern):
                cp = run(["tar", "-tf", archive], check=False, capture=True)
                for line in (cp.stdout or "").splitlines():
                    line = line.strip()
                    if not line or line.startswith("."):
                        continue
                    if line.startswith("./"):
                        line = line[1:]
                    if not line.startswith("/"):
                        line = "/" + line
                    paths.append(line.rstrip("/"))
                break
        return paths
    if pm == "apt":
        # best-effort: extract file list from cached .deb
        import glob as _glob

        paths = []
        for archive in _glob.glob(f"/var/cache/apt/archives/{name}_*.deb"):
            cp = run(["dpkg-deb", "-c", archive], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                # format: drwxr-xr-x root/root ... ./path
                parts = line.split()
                if parts:
                    p = parts[-1]
                    if p.startswith("./"):
                        p = p[1:]
                    if p.startswith("/"):
                        paths.append(p.rstrip("/"))
            break
        return paths
    if pm in ("dnf", "yum", "zypper"):
        import glob as _glob

        paths = []
        for archive in _glob.glob(f"/var/cache/{pm}/packages/{name}-*.rpm"):
            cp = run(["rpm", "-qlp", archive], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                line = line.strip()
                if line:
                    paths.append(line)
            break
        return paths
    return []


def _extract_rpm_name(out: str) -> str:
    # rpm -qf output: "name-version-release.arch" or "name"
    out = out.strip().splitlines()[0].strip() if out.strip() else ""
    # strip arch suffix
    if "." in out and out.rsplit(".", 1)[-1] in ("x86_64", "i686", "noarch", "aarch64", "armv7hl", "ppc64le", "s390x"):
        out = out.rsplit(".", 1)[0]
    # strip version-release
    # package name may contain hyphens; version starts at first digit segment
    m = re.match(r"^([A-Za-z0-9._+-]+?)-[0-9]", out)
    if m:
        return m.group(1)
    return out


_OWNER_CACHE: dict[str, str | None] = {}


def clear_owner_cache() -> None:
    _OWNER_CACHE.clear()


def _other_owner_uncached(path: str) -> str | None:
    pm = _pm()
    if pm in ("dnf", "yum", "zypper"):
        try:
            cp = run(["rpm", "-qf", path], check=False, capture=True)
            if cp.returncode != 0:
                return None
            out = (cp.stdout or "").strip()
            if not out or "not owned" in out:
                return None
            return _extract_rpm_name(out)
        except FileNotFoundError:
            return None
    # delegate
    if pm == "pacman":
        try:
            cp = run(["pacman", "-Qo", path], check=False, capture=True)
            if cp.returncode != 0:
                return None
            line = (cp.stdout or "").strip()
            if " is owned by " in line:
                return line.split(" is owned by ", 1)[1].split()[0]
            return None
        except FileNotFoundError:
            return None
    if pm == "apt":
        try:
            cp = run(["dpkg", "-S", path], check=False, capture=True)
            if cp.returncode != 0:
                return None
            line = (cp.stdout or "").strip().splitlines()[0] if cp.stdout else ""
            if ":" in line:
                return line.split(":", 1)[0].strip().split(",")[0].strip()
            return None
        except FileNotFoundError:
            return None
    if pm == "apk":
        try:
            cp = run(["apk", "info", "--who-owns", path], check=False, capture=True)
            if cp.returncode != 0:
                return None
            out = (cp.stdout or "").strip()
            m = re.search(r"owned by (\S+)", out)
            if m:
                return m.group(1)
            return None
        except FileNotFoundError:
            return None
    return None


# Update CRITICAL_PACKAGES if pm detection changed after import? Keep as is.
# Aliases
# Convenience passthroughs for callers that expect detection on this module.
def detect_package_manager() -> str:
    manager = os_detect.detect_package_manager()
    return manager if isinstance(manager, str) else "unknown"


def is_supported() -> bool:
    return bool(os_detect.is_supported())


def os_family() -> str:
    return _family()


def other_owner(path: str) -> str | None:
    if path in _OWNER_CACHE:
        return _OWNER_CACHE[path]
    result = _other_owner_uncached(path)
    _OWNER_CACHE[path] = result
    return result


def prefetch_owner_cache(path_list: Iterable[str | Path]) -> None:
    """Phase 3: batch ownership for many paths in one subprocess batch.

    Populates `_OWNER_CACHE`; unknown paths cached as None. Same safety;
    `other_owner` still re-checks nothing destructive.
    """
    pm = _pm()
    ps = [str(p) for p in path_list if p and str(p).strip()]
    if not ps:
        return
    # seed unknowns
    for p in ps:
        _OWNER_CACHE.setdefault(p, None)
    try:
        if pm == "pacman":
            cp = run(["pacman", "-Qo", "--", *ps], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                if " is owned by " in line:
                    path = line.split(" is owned by ", 1)[0].strip()
                    owner = line.split(" is owned by ", 1)[1].split()[0]
                    _OWNER_CACHE[path] = owner
        elif pm in ("dnf", "yum", "zypper"):
            cp = run(["rpm", "-qf", *ps], check=False, capture=True)
            # rpm -qf prints per-path results; match back conservatively
            lines = [ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()]
            if len(lines) == len(ps):
                for p, ln in zip(ps, lines):
                    if "not owned" in ln or "not found" in ln.lower():
                        _OWNER_CACHE[p] = None
                    else:
                        _OWNER_CACHE[p] = _extract_rpm_name(ln)
        elif pm == "apt":
            cp = run(["dpkg", "-S", *ps], check=False, capture=True)
            for line in (cp.stdout or "").splitlines():
                # dpkg -S prints `name[:arch]: path`; separator before path is `: `.
                if ": " not in line:
                    continue
                owner_part, _, path = line.rpartition(": ")
                path = path.strip()
                if not path:
                    continue
                owner = owner_part.strip().split(",")[0].strip()
                owner = owner.split(":", 1)[0].strip()  # drop :arch qualifier
                if owner:
                    _OWNER_CACHE[path] = owner
        elif pm == "apk":
            # apk has no batch ownership query; resolve each path individually.
            for p in ps:
                _OWNER_CACHE[p] = _other_owner_uncached(p)
    except FileNotFoundError:
        pass
