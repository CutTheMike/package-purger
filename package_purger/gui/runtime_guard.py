"""Compatibility shim for the GUI runtime guard.

The implementation lives in :mod:`package_purger.runtime_guard` so tools and
tests can check the runtime floor without importing the GUI package (and
triggering the guard itself).
"""

from __future__ import annotations

from ..runtime_guard import (
    MIN_ADW,
    MIN_GTK,
    check_runtime,
    check_version_pair,
    detect_versions,
    ensure_runtime,
    parse_version,
    show_runtime_problem,
    version_at_least,
)

__all__ = [
    "MIN_ADW",
    "MIN_GTK",
    "check_runtime",
    "check_version_pair",
    "detect_versions",
    "ensure_runtime",
    "parse_version",
    "show_runtime_problem",
    "version_at_least",
]
