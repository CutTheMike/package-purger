"""Flatpak-specific helpers.

Package uninstall goes through ``operations._flatpak_remove``. This module
covers installed-app discovery and orphaned/unused runtime cleanup.
"""

from __future__ import annotations

import shutil
import subprocess

from .privilege import child_env

#: Bounded timeouts for flatpak subprocess calls (AUD-7).
FLATPAK_QUERY_TIMEOUT = 10    # seconds – list/installed details
FLATPAK_UNINSTALL_TIMEOUT = 120  # seconds – uninstall --unused
FLATPAK_CACHE_TIMEOUT = 15     # seconds – cache refresh operations


def available() -> bool:
    """Return True when the `flatpak` binary is on PATH."""
    return shutil.which("flatpak") is not None


def installed_details(should_stop=None) -> list[dict]:
    """Return installed Flatpak apps (not runtimes) as Installed-row dicts.

    `flatpak list --app --columns=application,name,version,origin,installation`;
    `name` is app-id for Purge routing. Missing `flatpak`/error -> [].
    """
    if not available():
        return []
    cmds = (
        ["flatpak", "list", "--app", "--columns=application,name,version,origin,installation"],
        ["flatpak", "list", "--app", "--columns=application,name,version,origin"],
        ["flatpak", "list", "--app", "--columns=application"],
    )
    out = ""
    for cmd in cmds:
        if should_stop is not None and should_stop():
            return []
        try:
            cp = subprocess.run(cmd, check=False, capture_output=True, text=True, env=child_env(), timeout=FLATPAK_QUERY_TIMEOUT)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return []
        if cp.returncode != 0:
            continue
        out = cp.stdout or ""
        break
    if not out.strip():
        return []
    details: list[dict] = []
    for line in out.splitlines():
        if should_stop is not None and should_stop():
            break
        s = line.strip()
        if not s or s.lower().startswith(("name", "application", "id")) or set(s) <= set("-= "):
            continue
        parts = s.split("\t") if "\t" in s else s.split()
        app_id = parts[0]
        # columns=application[,name,version,origin,installation]; app IDs have no spaces.
        display_name = app_id
        version = parts[2] if len(parts) >= 4 else ""
        origin = ""
        installation = ""
        if len(parts) >= 2:
            # `--columns=application,name,version,origin,installation` names may
            # contain spaces; app id first. `flatpak list` uses tabs.
            installation = parts[-1] if parts[-1] in ("user", "system") else ""
            origin = parts[-2] if installation and len(parts) >= 4 else ""
            if not installation:
                origin = parts[-1] if len(parts) >= 4 else ""
        details.append(
            {
                "name": app_id,
                "version": version,
                "install_date": "",
                "reason": "Flatpak",
                "system_crucial": False,
                "system": installation == "system",
                "groups": "Flatpak" + (f";{origin}" if origin else ""),
                "group": "Flatpak" + (f";{origin}" if origin else ""),
                "is_orphan": False,
                "package_type": "flatpak",
                "display_name": display_name,
                "origin": origin,
            }
        )
    return details


def unused_runtimes() -> list[str]:
    """Return unused Flatpak app/runtime IDs reported by ``flatpak list --unused``.

    Missing `flatpak` binary or command failure -> [].
    """
    cmds = (
        ["flatpak", "list", "--unused", "--columns=application"],
        ["flatpak", "list", "--unused"],
    )
    for cmd in cmds:
        try:
            cp = subprocess.run(cmd, check=False, capture_output=True, text=True, env=child_env(), timeout=FLATPAK_QUERY_TIMEOUT)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return []
        if cp.returncode != 0:
            continue
        out = (cp.stdout or "").strip()
        if not out:
            return []
        ids: list[str] = []
        for line in out.splitlines():
            s = line.strip()
            if not s or s.lower().startswith(("name", "application", "id")) or set(s) <= set("-= "):
                continue
            # Prefer `--columns=application`; fallback first whitespace token.
            ids.append(s.split()[0])
        return ids
    return []


def uninstall_unused(dry_run: bool = False) -> tuple[bool, str]:
    """Run `flatpak uninstall -y --unused` (not `--delete-data`)."""
    cmd = ["flatpak", "uninstall", "-y", "--unused"]
    if dry_run:
        return True, "dry-run: " + " ".join(cmd)
    try:
        cp = subprocess.run(cmd, check=False, text=True, capture_output=True, env=child_env(), timeout=FLATPAK_UNINSTALL_TIMEOUT)
    except FileNotFoundError as exc:
        return False, str(exc)
    except subprocess.TimeoutExpired:
        return False, "flatpak uninstall timed out"
    if cp.returncode != 0:
        return False, (cp.stderr or cp.stdout or "removal failed").strip()
    return True, "removed unused Flatpak runtimes"
