"""Deprecated compatibility shim for :mod:`package_purger.log_setup`.

Importing this module emits a :class:`DeprecationWarning`.  New code must use
``package_purger.log_setup`` instead.
"""

from __future__ import annotations

import warnings as _warnings

from . import log_setup as _log_setup
from .log_setup import *  # noqa: F401,F403
from .log_setup import __all__ as _orig_all

_warnings.warn(
    "package_purger.logging is deprecated; import from package_purger.log_setup instead",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = list(_orig_all)


def __getattr__(name):
    # Delegate anything not caught by the star import (module-level dunders, etc.)
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_log_setup, name)
