"""Candidate leftover names for a package.

Prefix stripping is retained as a fallback because package names commonly
include distribution prefixes (python-, lib-, gtk-) while their config/data
directories do not. Final candidate sets are still filtered by minimum
length and the dangerous-name denylist.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import pacman
from .log_setup import get_logger

PREFIXES = pacman.PREFIXES


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


DANGEROUS = {
    "etc",
    "usr",
    "var",
    "opt",
    "bin",
    "lib",
    "share",
    "home",
    "root",
    "systemd",
    "tmpfiles",
    "sysctl",
    "modules",
    "config",
    "local",
    "cache",
    "doc",
    "docs",
    "icons",
    "locale",
    "man",
    "info",
    "applications",
    "pixmaps",
    "themes",
    "fonts",
    "mime",
    "menus",
    "autostart",
    "include",
    "licenses",
    "extensions",
    "script",
    "scripts",
    "tools",
    "debug",
    "user",
    "users",
    "snapshot",
    "metainfo",
    "hicolor",
    "scalable",
    "data",
    "run",
    "build",
}

EXECUTABLE_DIRS = ("/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/", "/usr/local/bin/")


KNOWN_ALIASES = {
    "brave": {"brave", "bravesoftware", "brave-origin", "brave-browser"},
    "firefox": {"firefox"},
    "thunderbird": {"thunderbird"},
    "chromium": {"chromium"},
    "chrome": {"chrome", "google-chrome"},
    "opera": {"opera"},
    "vivaldi": {"vivaldi"},
}


def known_aliases(pkg: str) -> set[str]:
    out: set[str] = set()
    low = pkg.lower()
    for key, vals in KNOWN_ALIASES.items():
        if low == key:
            out |= vals
    return out


def desktop_aliases_from_files(files: list[str]) -> set[str]:
    out: set[str] = set()
    suffixes = ("-git", "-bin", "-app", "-desktop", "-nightly")
    for f in files:
        p = f.rstrip("/")
        if not p.endswith(".desktop"):
            continue
        path = Path(p)
        if not path.is_file():
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if key in ("Icon", "StartupWMClass") and val:
                name = val.strip().strip('"').lower()
                # Icons may be absolute theme paths; only their basename is useful.
                name = name.rsplit("/", 1)[-1]
                for suf in suffixes:
                    if name.endswith(suf):
                        name = name[: -len(suf)]
                if name:
                    out.add(name)
                    out.add(name.replace(" ", "-"))
                    out.add(name.replace(" ", "_"))
            elif key == "Exec" and val:
                token = val.split()[0]
                base = Path(token).name.lower()
                if base:
                    out.add(base)
    return {a for a in out if a and len(a) >= 2 and norm(a) not in DANGEROUS}


def expand(name: str) -> set[str]:
    out = {name}
    low = name.lower()
    for prefix in PREFIXES:
        if low.startswith(prefix) and len(name) > len(prefix) + 2:
            stripped = name[len(prefix) :]
            # Keep prefix stripping as a fallback, but never add a dangerous or
            # trivially short candidate directly from it.
            if len(norm(stripped)) >= 2 and norm(stripped) not in DANGEROUS:
                out.add(stripped)
    # hyphen/underscore variants
    out.add(name.replace("-", "_"))
    out.add(name.replace("_", "-"))
    return out


def candidates_for_package(name: str) -> set[str]:
    cands: set[str] = set()
    cands.add(name)
    info = pacman.package_info(name)
    # fields
    for field in ("Provides", "Replaces", "Conflicts With"):
        val = info.get(field, "")
        if val and val != "None":
            for token in re.split(r"\s+", val):
                token = token.split("=")[0].strip()
                if token and token != "None":
                    cands.add(token)
    # files
    files = pacman.package_files(name) or pacman.cached_package_files(name)
    for f in files:
        p = f.rstrip("/")
        base = p.split("/")[-1]
        if "/bin/" in p or "/sbin/" in p or p.startswith("/usr/bin") or p.startswith("/bin"):
            if base:
                cands.add(base)
        if base.endswith(".desktop"):
            cands.add(base[:-8])
        if base.endswith(".service") or base.endswith(".socket"):
            cands.add(base.rsplit(".", 1)[0])
    cands |= known_aliases(name)
    cands |= desktop_aliases_from_files(files)
    # expand
    expanded: set[str] = set()
    for c in cands:
        expanded |= expand(c)
    # filter dangerous
    expanded = {c for c in expanded if norm(c) not in DANGEROUS and len(norm(c)) >= 2}
    return expanded


def simple_candidates(name: str) -> set[str]:
    cands = {name} | expand(name)
    return {c for c in cands if norm(c) not in DANGEROUS and len(norm(c)) >= 2}


def _executable_basenames(files: list[str]) -> set[str]:
    """Return names of files installed in executable directories only."""
    out: set[str] = set()
    for f in files:
        p = f.rstrip("/")
        if not any(p.startswith(d) for d in EXECUTABLE_DIRS):
            continue
        base = p.rsplit("/", 1)[-1]
        if base and not base.endswith(".desktop"):
            out.add(base)
    return out


def candidates_for_removed(name: str) -> set[str]:
    cands = {name} | expand(name)
    cands |= known_aliases(name)
    # Best-effort: derive only executable and desktop names from the package
    # cache. Archive basenames such as "include" or locale codes are not
    # package identifiers and cause destructive false positives.
    try:
        files = pacman.cached_package_files(name)
        cands |= _executable_basenames(files)
        for f in files:
            base = f.rstrip("/").rsplit("/", 1)[-1]
            if base.endswith(".desktop"):
                cands.add(base[:-8])
        cands |= desktop_aliases_from_files(files)
    except Exception as _exc:
        get_logger(__name__).debug("%s: %s", "candidates_for_removed", _exc)
    filtered = {c for c in cands if norm(c) not in DANGEROUS}
    # Keep the exact requested name even when short; drop short derived names.
    return {c for c in filtered if c == name or len(norm(c)) >= 3}
