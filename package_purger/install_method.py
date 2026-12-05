"""Detect how Package Purger itself was installed.

Best-effort runtime detection used by Settings -> About to show the user
which distribution format is running. Order: AppImage, Flatpak, Snap,
native package (dpkg / rpm / pacman / apk), pip, source checkout, unknown.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Package names used across packaging/ (deb, rpm, pacman, apk) and pip.
APP_PACKAGE_NAMES = (
    "package-purger",
    "package-purger-gui",
    "package_purger",
)

FLATPAK_ID = "com.packagepurger.Gui"
FLATPAK_INFO_FILE = Path("/run/.flatpak-info")


def _run_ok(cmd, timeout: int = 5) -> tuple[bool, str]:
    """Run cmd; return (success, combined output). Never raises."""
    try:
        cp = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={k: v for k, v in os.environ.items() if k != "SUDO_ASKPASS"},
        )
        return cp.returncode == 0, ((cp.stdout or "") + (cp.stderr or "")).strip()
    except Exception:
        return False, ""


def _which(name: str) -> str | None:
    try:
        return shutil.which(name)
    except Exception:
        return None


def _detect_appimage() -> dict | None:
    """AppImage runtime sets APPIMAGE (path) / APPDIR; also match argv0."""
    appimage = os.environ.get("APPIMAGE", "").strip()
    if appimage:
        return {"method": "AppImage", "detail": appimage}
    appdir = os.environ.get("APPDIR", "").strip()
    if appdir:
        return {"method": "AppImage", "detail": appdir}
    try:
        argv0 = sys.argv[0] or ""
        if argv0.lower().endswith(".appimage"):
            return {"method": "AppImage", "detail": str(Path(argv0).resolve())}
    except Exception:
        pass
    return None


def _detect_flatpak() -> dict | None:
    """Flatpak sandbox sets FLATPAK_ID; /run/.flatpak-info also exists."""
    flatpak_id = os.environ.get("FLATPAK_ID", "").strip()
    if flatpak_id:
        return {"method": "Flatpak", "detail": flatpak_id}
    try:
        if FLATPAK_INFO_FILE.exists():
            return {"method": "Flatpak", "detail": FLATPAK_ID}
    except Exception:
        pass
    return None


def _detect_snap() -> dict | None:
    snap_name = os.environ.get("SNAP_NAME", "").strip()
    snap = os.environ.get("SNAP", "").strip()
    if snap_name or snap:
        return {"method": "Snap", "detail": snap_name or snap}
    return None


def _detect_dpkg() -> dict | None:
    """Debian/Ubuntu .deb package registered with dpkg."""
    dpkg_query = _which("dpkg-query")
    if not dpkg_query:
        return None
    for name in APP_PACKAGE_NAMES:
        ok, out = _run_ok([dpkg_query, "-W", "-f=${Status} ${Version}", name])
        if ok and "ok installed" in out:
            version = out.split("ok installed", 1)[1].strip()
            return {"method": "Debian package (.deb)", "detail": version or name}
    return None


def _detect_rpm() -> dict | None:
    """RPM-based systems: .rpm package registered with rpm."""
    rpm = _which("rpm")
    if not rpm:
        return None
    for name in APP_PACKAGE_NAMES:
        ok, out = _run_ok([rpm, "-q", "--qf", "%{VERSION}", name])
        if ok and out:
            return {"method": "RPM package (.rpm)", "detail": out or name}
    return None


def _detect_pacman() -> dict | None:
    """Arch Linux package registered with pacman."""
    pacman = _which("pacman")
    if not pacman:
        return None
    for name in APP_PACKAGE_NAMES:
        ok, out = _run_ok([pacman, "-Q", name])
        if ok:
            # output like "package-purger 1.0.0-1"
            version = out.split(None, 1)[1].strip() if len(out.split(None, 1)) > 1 else ""
            return {"method": "Arch package", "detail": version or name}
    return None


def _detect_apk() -> dict | None:
    """Alpine .apk package registered with apk."""
    apk = _which("apk")
    if not apk:
        return None
    for name in APP_PACKAGE_NAMES:
        ok, out = _run_ok([apk, "info", "-e", name])
        if ok and out:
            return {"method": "Alpine package (.apk)", "detail": name}
    return None


def _detect_pip() -> dict | None:
    """Python package installed into the environment (pip / wheel)."""
    try:
        from importlib import metadata

        for name in APP_PACKAGE_NAMES:
            try:
                dist = metadata.distribution(name)
            except metadata.PackageNotFoundError:
                continue
            # Source checkouts ship a .egg-info / dist-info next to the code;
            # only report pip when installed into site-packages.
            location = str(Path(dist.locate_file("") or "").resolve())
            project_root = str(Path(__file__).resolve().parent.parent)
            if project_root not in location:
                version = dist.version or ""
                return {"method": "Python package (pip)", "detail": version or name}
    except Exception:
        pass
    return None


def _detect_source_checkout() -> dict | None:
    try:
        root = Path(__file__).resolve().parent.parent
        if (root / ".git").exists() or (root / "pyproject.toml").exists():
            return {"method": "Source checkout", "detail": str(root)}
    except Exception:
        pass
    return None


def detect_install_method() -> dict:
    """Return {"method": str, "detail": str | None}; method "Unknown" fallback."""
    for probe in (
        _detect_appimage,
        _detect_flatpak,
        _detect_snap,
        _detect_dpkg,
        _detect_rpm,
        _detect_pacman,
        _detect_apk,
        _detect_pip,
        _detect_source_checkout,
    ):
        try:
            found = probe()
        except Exception:
            found = None
        if found:
            return {"method": found.get("method", "Unknown"), "detail": found.get("detail") or None}
    return {"method": "Unknown", "detail": None}


def install_method_label(info: dict | None = None) -> str:
    """Single-line label for display, e.g. 'Flatpak (com.packagepurger.Gui)'."""
    info = info or detect_install_method()
    method = info.get("method", "Unknown")
    detail = info.get("detail")
    return f"{method} ({detail})" if detail else method
