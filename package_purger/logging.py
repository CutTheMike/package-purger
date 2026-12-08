"""Deprecated compatibility shim for :mod:`package_purger.log_setup`.

Importing this module emits a :class:`DeprecationWarning`.  New code must use
``package_purger.log_setup`` instead.
"""

from __future__ import annotations

import warnings as _warnings

from . import log_setup as _log_setup

_warnings.warn(
    "package_purger.logging is deprecated; import from package_purger.log_setup instead",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = list(getattr(_log_setup, "__all__", []))


def __getattr__(name):
    # Delegate anything not captured by module-level imports (module-level dunders, etc.)
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_log_setup, name)
