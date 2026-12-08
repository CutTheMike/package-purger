"""Compatibility shim for historical ``package_purger.pacman`` imports.

The implementation lives in :mod:`package_purger.pkgman`.  This module re-exports
the public names instead of rebinding ``sys.modules``, so existing
``from package_purger import pacman`` callers keep working unchanged.
"""

from __future__ import annotations

from . import pkgman as _pkgman
from .pkgman import *  # noqa: F401,F403


def __getattr__(name: str):
    # Delegate dynamic attributes (e.g. CRITICAL_PACKAGES) to pkgman.
    return getattr(_pkgman, name)
