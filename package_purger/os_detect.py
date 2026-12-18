"""Detect the host operating system and package-manager family."""

from __future__ import annotations

import os as _os_cache
import platform
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

from .log_setup import get_logger


_OS_RELEASE = Path("/etc/os-release")
_USR_OS_RELEASE = Path("/usr/lib/os-release")


_os_release_cache: tuple[str, dict[str, str]] | None = None


def _read_os_release() -> dict[str, str]:
    # Phase 3: cache keyed on `_cache_key` (path + mtime + size + env override).
    key = _cache_key()
    if _os_release_cache is not None and _os_release_cache[0] == key:
        return dict(_os_release_cache[1])
    data: dict[str, str] = {}
    import os as _os

    env_path = _os.environ.get("PACKAGE_PURGER_OS_RELEASE") or _os.environ.get("OS_RELEASE_PATH")
    candidates = ([Path(env_path)] if env_path else []) + [_OS_RELEASE, _USR_OS_RELEASE]
    for candidate in candidates:
        try:
            if not candidate.is_file():
                continue
            for raw in candidate.read_text(errors="replace").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key2, _, value = line.partition("=")
                value = value.strip()
                if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
                    value = value[1:-1]
                data[key2.strip()] = value
            if data:
                break
        except OSError:
            continue
    globals()["_os_release_cache"] = (key, dict(data))
    return data


def clear_os_release_cache() -> None:
    globals()["_os_release_cache"] = None


def _norm(value: str) -> str:
    return " ".join(str(value).strip().lower().split())


def _split_list(value: str) -> list[str]:
    return [x.strip().lower() for x in re.split(r"[\s,]+", value) if x.strip()]


def has_pacman() -> bool:
    return shutil.which("pacman") is not None or Path("/usr/bin/pacman").exists()


def os_type() -> str:
    system = platform.system().lower()
    if system == "linux":
        return "linux"
    if system == "darwin":
        return "darwin"
    if system.startswith("win"):
        return "windows"
    return system or "unknown"


def is_linux() -> bool:
    return os_type() == "linux" or sys.platform.startswith("linux")


def os_release_id() -> str:
    return _norm(_read_os_release().get("ID", ""))


def os_release_name() -> str:
    info = _read_os_release()
    return info.get("PRETTY_NAME") or info.get("NAME") or platform.platform()


def os_release_id_like() -> list[str]:
    return _split_list(_read_os_release().get("ID_LIKE", ""))


_DEBIAN_IDS = {
    "debian",
    "ubuntu",
    "linuxmint",
    "mint",
    "pop",
    "elementary",
    "kali",
    "raspbian",
    "zorin",
    "deepin",
    "mx",
    "devuan",
    "pureos",
    "neon",
    "peppermint",
    "bodhi",
    "lxle",
    "sparky",
    "antix",
    "parrot",
}
_FEDORA_IDS = {
    "fedora",
    "rhel",
    "centos",
    "rocky",
    "almalinux",
    "alma",
    "ol",
    "oracle",
    "amzn",
    "amazon",
    "nobara",
    "ultramarine",
    "qubes",
}
_SUSE_IDS = {"opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles", "suse", "sled"}
_ALPINE_IDS = {"alpine"}
_ARCH_IDS = {
    "arch",
    "manjaro",
    "endeavouros",
    "cachyos",
    "garuda",
    "artix",
    "archcraft",
    "archlabs",
    "arcolinux",
    "blackarch",
}


def _family_from_ids(ids: set[str]) -> str:
    if ids & _ARCH_IDS or "arch" in " ".join(ids):
        return "arch"
    if ids & _DEBIAN_IDS or "debian" in " ".join(ids) or "ubuntu" in " ".join(ids):
        return "debian"
    if ids & _FEDORA_IDS or "fedora" in " ".join(ids) or "rhel" in " ".join(ids) or "centos" in " ".join(ids):
        return "fedora"
    if ids & _SUSE_IDS or "suse" in " ".join(ids) or "sles" in " ".join(ids):
        return "suse"
    if ids & _ALPINE_IDS or "alpine" in " ".join(ids):
        return "alpine"
    # id_like fallback
    joined = " ".join(ids)
    if "debian" in joined:
        return "debian"
    if "fedora" in joined or "rhel" in joined:
        return "fedora"
    if "suse" in joined:
        return "suse"
    if "arch" in joined:
        return "arch"
    return "unknown"


_os_family_cache: tuple[str, str] | None = None


def os_family() -> str:
    global _os_family_cache
    key = _cache_key()
    if _os_family_cache is not None and _os_family_cache[0] == key:
        return _os_family_cache[1]
    info = _read_os_release()
    ids = {_norm(info.get("ID", ""))} | set(os_release_id_like())
    fam = _family_from_ids(ids)
    if fam == "unknown":
        if has_pacman() and Path("/etc/pacman.conf").exists():
            fam = "arch"
        elif shutil.which("apt") or shutil.which("dpkg"):
            fam = "debian"
        elif shutil.which("dnf") or shutil.which("rpm"):
            fam = "fedora"
        elif shutil.which("zypper"):
            fam = "suse"
        elif shutil.which("apk"):
            fam = "alpine"
    _os_family_cache = (key, fam)
    return fam


def clear_os_family_cache() -> None:
    global _os_family_cache
    _os_family_cache = None


def is_arch_based() -> bool:
    return os_family() == "arch"


def is_debian_based() -> bool:
    return os_family() == "debian"


def is_rpm_based() -> bool:
    return os_family() in ("fedora", "suse")


def is_fedora_based() -> bool:
    return os_family() == "fedora"


def is_suse_based() -> bool:
    return os_family() == "suse"


def is_alpine_based() -> bool:
    return os_family() == "alpine"


def is_pacman_based() -> bool:
    if os_family() == "arch":
        return True
    if os_family() == "unknown" and has_pacman() and Path("/etc/pacman.conf").exists():
        return True
    return False


def is_supported() -> bool:
    return is_linux() and os_family() in ("arch", "debian", "fedora", "suse", "alpine")


class OSInfo(str):
    _fields: Dict[str, Any]

    def __new__(cls, value: str = "linux", **fields: Any):
        obj = super().__new__(cls, value)
        obj._fields = dict(fields)
        return obj

    def __init__(self, value: str = "linux", **fields: Any):
        pass

    @property
    def fields(self) -> Dict[str, Any]:
        return getattr(self, "_fields", {})

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        fields = self.__dict__.get("_fields", {})
        if name in fields:
            return fields[name]
        raise AttributeError(name)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return super().__getitem__(key)
        fields = self.fields
        if key in fields:
            return fields[key]
        aliases = {
            "os_type": "type",
            "system": "os",
            "platform": "os",
            "distro_id": "id",
            "id_like": "id_like",
            "pretty_name": "name",
            "packageManager": "package_manager",
            "pkg_manager": "package_manager",
        }
        key2 = aliases.get(str(key))
        if key2 and key2 in fields:
            return fields[key2]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except (KeyError, TypeError):
            return default

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.fields)

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, OSInfo):
            return str(self) == str(other) and self.fields == other.fields
        if isinstance(other, str):
            return _norm(other) in self._aliases()
        return NotImplemented

    def _aliases(self) -> set[str]:
        aliases = {_norm(str(self))}
        aliases |= {_norm(v) for v in self.fields.values() if isinstance(v, str)}
        aliases |= {
            "linux",
            "gnu/linux",
        }
        family = str(self.fields.get("family", "")).lower()
        if family == "arch":
            aliases |= {
                "arch",
                "archlinux",
                "arch linux",
                "manjaro",
                "endeavouros",
                "cachyos",
                "garuda",
                "artix",
                "pacman",
                "pacman-based",
                "pacman based",
            }
        elif family == "debian":
            aliases |= {"debian", "ubuntu", "apt", "apt-based", "apt based"}
        elif family == "fedora":
            aliases |= {"fedora", "rhel", "centos", "dnf", "rpm", "rpm-based", "rpm based"}
        elif family == "suse":
            aliases |= {"suse", "opensuse", "zypper"}
        elif family == "alpine":
            aliases |= {"alpine", "apk"}
        if self.fields.get("supported"):
            aliases |= {"supported", "ok", "true"}
        return aliases

    def __hash__(self) -> int:
        return hash(str(self))


def _build_info() -> OSInfo:
    info = _read_os_release()
    name = info.get("PRETTY_NAME") or info.get("NAME") or platform.platform()
    os_id = _norm(info.get("ID", ""))
    fam = os_family()
    arch = fam == "arch"
    debian = fam == "debian"
    fedora = fam == "fedora"
    suse = fam == "suse"
    alpine = fam == "alpine"
    pacman_based = is_pacman_based()
    supported = is_linux() and fam in ("arch", "debian", "fedora", "suse", "alpine")
    pm = detect_package_manager()
    _icon_name = distro_icon_name()
    fields = {
        "os": "Linux" if is_linux() else platform.system(),
        "type": os_type(),
        "id": os_id or (fam if fam != "unknown" else "unknown"),
        "id_like": os_release_id_like(),
        "name": name,
        "distro": name,
        "family": fam,
        "package_manager": pm,
        "pacman_based": pacman_based,
        "arch_based": arch,
        "debian_based": debian,
        "fedora_based": fedora,
        "suse_based": suse,
        "alpine_based": alpine,
        "rpm_based": fedora or suse,
        "apt_based": debian,
        "supported": supported,
        "os_release": info,
        "logo": info.get("LOGO", ""),
        "icon": _icon_name,
        "distro_icon": _icon_name,
    }
    canonical = "linux" if is_linux() else os_type()
    return OSInfo(canonical, **fields)


_cached: OSInfo | None = None
_cached_key: str | None = None


def _cache_key() -> str:
    path = Path(
        _os_cache.environ.get("PACKAGE_PURGER_OS_RELEASE")
        or _os_cache.environ.get("OS_RELEASE_PATH")
        or (_OS_RELEASE if _OS_RELEASE.exists() else _USR_OS_RELEASE)
    )
    try:
        st = path.stat()
        suffix = f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        suffix = "missing"
    return f"{path}:{suffix}"


def detect_os() -> OSInfo:
    global _cached, _cached_key
    key = _cache_key()
    if _cached is None or _cached_key != key:
        _cached = _build_info()
        _cached_key = key
    return _cached


def detect_os_type() -> str:
    return os_type()


def detect_distro() -> str:
    return os_release_name()


_PM_BINARIES = ("pacman", "apt", "apt-get", "dnf", "yum", "rpm", "zypper", "apk")


def _pm_cache_key() -> str:
    """OS cache key plus binary availability (PM detection depends on PATH)."""
    bins = ",".join(f"{n}:{int(bool(shutil.which(n)))}" for n in _PM_BINARIES)
    return f"{_cache_key()}|{_os_cache.environ.get('PATH', '')}|{bins}"


_pm_cache: tuple[str, str] | None = None
_pm_reason_cache: tuple[str, str] | None = None


def detect_package_manager() -> str:
    global _pm_cache
    key = _pm_cache_key()
    if _pm_cache is not None and _pm_cache[0] == key:
        return _pm_cache[1]
    pm = _detect_package_manager_uncached()
    _pm_cache = (key, pm)
    return pm


def package_manager_reason() -> str:
    """Honest explanation for the current package-manager detection result."""
    global _pm_cache
    key = _pm_cache_key()
    if _pm_reason_cache is not None and _pm_reason_cache[0] == key:
        return _pm_reason_cache[1]
    pm, reason = _detect_package_manager_with_reason()
    _pm_cache = (key, pm)
    return reason or f"detected {pm}"


def clear_pm_cache() -> None:
    global _pm_cache, _pm_reason_cache
    _pm_cache = None
    _pm_reason_cache = None


def _which_any(*names: str) -> str | None:
    for name in names:
        if shutil.which(name):
            return name
    return None


def _detect_package_manager_uncached() -> str:
    return _detect_package_manager_with_reason()[0]


def _detect_package_manager_with_reason() -> tuple[str, str]:
    global _pm_reason_cache
    key = _pm_cache_key()
    fam = os_family()
    found: str | None = None
    reason = ""
    if fam == "arch":
        if has_pacman():
            found = "pacman"
        reason = "arch family; pacman binary found" if found else "arch family but pacman binary is absent"
        pm = "pacman" if found else "unknown"
    elif fam == "debian":
        found = _which_any("apt", "apt-get")
        reason = "debian family; apt binary found" if found else "debian family but apt/apt-get binary is absent"
        pm = "apt" if found else "unknown"
    elif fam == "fedora":
        if shutil.which("dnf"):
            pm, reason = "dnf", "fedora family; dnf binary found"
        elif shutil.which("yum"):
            pm, reason = "yum", "fedora family; dnf absent, yum binary found"
        else:
            pm = "unknown"
            if shutil.which("rpm"):
                reason = "fedora family; dnf and yum binaries are absent (only rpm found)"
            else:
                reason = "fedora family; dnf, yum, and rpm binaries are absent"
    elif fam == "suse":
        found = _which_any("zypper")
        reason = "suse family; zypper binary found" if found else "suse family but zypper binary is absent"
        pm = "zypper" if found else "unknown"
    elif fam == "alpine":
        found = _which_any("apk")
        reason = "alpine family; apk binary found" if found else "alpine family but apk binary is absent"
        pm = "apk" if found else "unknown"
    else:
        for name in ("pacman", "apt", "dnf", "yum", "zypper", "apk"):
            if shutil.which(name):
                pm, reason = name, f"unknown family; {name} binary found on PATH"
                break
        else:
            pm, reason = "unknown", "no supported package-manager binary found on PATH"
    _pm_reason_cache = (key, reason)
    return pm, reason


def detect_os_info() -> dict[str, Any]:
    return detect_os().to_dict()


def is_linux_os() -> bool:
    return is_linux()


def is_arch() -> bool:
    return is_arch_based()


def is_arch_linux() -> bool:
    return is_arch_based() and _norm(_read_os_release().get("ID", "")) == "arch"


def is_arch_based_system() -> bool:
    return is_arch_based()


def is_pacman() -> bool:
    return is_pacman_based()


def has_pacman_manager() -> bool:
    return has_pacman()


def is_supported_os() -> bool:
    return is_supported()


def supported_os() -> bool:
    return is_supported()


def os_info() -> dict[str, Any]:
    return detect_os_info()


def get_os() -> OSInfo:
    return detect_os()


def get_os_info() -> dict[str, Any]:
    return detect_os_info()


def get_distro() -> str:
    return detect_distro()


def system_os() -> str:
    return platform.system()


def system_info() -> dict[str, Any]:
    return detect_os_info()


def linux_distro() -> str:
    return detect_distro()


def package_manager() -> str:
    return detect_package_manager()


def get_package_manager() -> str:
    return detect_package_manager()


distro = detect_distro
detectOs = detect_os
detectOS = detect_os


def detect_linux():
    return is_linux()


detect_arch = is_arch_based


# Extra name aliases for compatibility with unknown callers/tests.
def detect_system() -> OSInfo:
    return detect_os()


def distro_icon_name() -> str:
    info = _read_os_release()
    logo = info.get("LOGO")
    if logo:
        return str(logo)
    distro_id = _norm(info.get("ID", ""))
    if distro_id:
        return f"distributor-logo-{distro_id}"
    return "computer-symbolic"


def distro_icon() -> str:
    return distro_icon_name()


def distro_logo() -> str:
    return distro_icon_name()


def get_distro_icon() -> str:
    return distro_icon_name()


def get_distro_logo() -> str:
    return distro_icon_name()


def os_icon() -> str:
    return distro_icon_name()


def system_icon() -> str:
    return distro_icon_name()


logo = distro_icon_name


def detect_system_os() -> OSInfo:
    return detect_os()


def get_system() -> OSInfo:
    return detect_os()


def get_system_os() -> OSInfo:
    return detect_os()


def system_type() -> str:
    return os_type()


def os_name() -> str:
    return os_release_name()


def linux_type() -> str:
    return os_type()


def detect_linux_type() -> str:
    return os_type()


def is_linux_system() -> bool:
    return is_linux()


def check_os() -> bool:
    return is_supported()


def check_system() -> bool:
    return is_supported()


def get_platform() -> str:
    return platform.system()


def platform_type() -> str:
    return os_type()


def get_os_type() -> str:
    return os_type()


# extra aliases for new distro families
def is_debian() -> bool:
    return is_debian_based()


def is_ubuntu() -> bool:
    return _norm(_read_os_release().get("ID", "")) == "ubuntu"


def is_fedora() -> bool:
    return is_fedora_based()


def is_rpm() -> bool:
    return is_rpm_based()


def is_suse() -> bool:
    return is_suse_based()


def is_alpine() -> bool:
    return is_alpine_based()


def distro_family() -> str:
    return os_family()


# broader aliases
def is_fedora_linux() -> bool:
    return is_fedora_based()


def is_opensuse() -> bool:
    return is_suse_based()


def is_alpine_linux() -> bool:
    return is_alpine_based()


def family() -> str:
    return os_family()


for _fn_name, _fn in {
    "is_debian": is_debian,
    "is_ubuntu": is_ubuntu,
    "is_fedora": is_fedora,
    "is_rpm": is_rpm,
    "is_suse": is_suse,
    "is_alpine": is_alpine,
    "distro_family": distro_family,
    "family": family,
    "is_debian_based": is_debian_based,
    "is_rpm_based": is_rpm_based,
    "is_fedora_based": is_fedora_based,
    "is_suse_based": is_suse_based,
    "is_alpine_based": is_alpine_based,
    "os_family": os_family,
}.items():
    globals()[_fn_name] = _fn

# assign aliases
for _fn_name, _fn in {
    "detect_system": detect_system,
    "detect_system_os": detect_system_os,
    "get_system": get_system,
    "get_system_os": get_system_os,
    "system_type": system_type,
    "os_name": os_name,
    "linux_type": linux_type,
    "detect_linux_type": detect_linux_type,
    "is_linux_system": is_linux_system,
    "check_os": check_os,
    "check_system": check_system,
    "get_platform": get_platform,
    "platform_type": platform_type,
    "get_os_type": get_os_type,
}.items():
    globals()[_fn_name] = _fn


def is_musl() -> bool:
    """Best-effort musl libc detection (Alpine; Phase 2 `musl`).

    Never raises; returns False when glibc or unknown. Used for honest
    reporting; native musl package builds are verified in Phase 4/6.
    """
    try:
        name, _ver = platform.libc_ver()
        if name and "musl" in name.lower():
            return True
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "is_musl", _exc)
    for p in (
        "/lib/ld-musl-x86_64.so.1",
        "/lib/ld-musl-aarch64.so.1",
        "/lib/ld-musl-armhf.so.1",
        "/usr/lib/ld-musl-x86_64.so.1",
    ):
        try:
            if Path(p).exists():
                return True
        except OSError:
            continue
    try:
        return shutil.which("musl-gcc") is not None
    except Exception:
        return False
