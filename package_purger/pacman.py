"""Pacman integration helpers (now a multi-distro package-manager shim)."""

from __future__ import annotations

import sys

from . import pkgman

# Make this module an alias of the generic package manager module.
sys.modules[__name__] = pkgman
