"""Package Purger: remove packages and their leftover files."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

# Version source (Phase 0 decision): git tag vX.Y.Z -> pyproject.toml `version`
# -> installed package metadata -> `__version__`. `pyproject.toml` is the
# in-repo source of truth; at release time CI sets it from the git tag.
# Fall back to the in-source literal when running from an uninstalled checkout.
_FALLBACK_VERSION = "1.0.3"
try:
    __version__ = _pkg_version("package-purger")
except PackageNotFoundError:
    __version__ = _FALLBACK_VERSION

from . import os_detect as os_detect
from . import log_setup as log_setup
from .log_setup import (
    setup_logging,
    get_logger,
    get_log_file,
    log_action,
    log_error,
)
from . import pkgman as pkgman
from .os_detect import (
    detect_os,
    detect_os_type,
    detect_distro,
    detect_package_manager,
    detect_os_info,
    is_linux,
    is_arch_based,
    is_arch_linux,
    is_pacman_based,
    is_supported,
    has_pacman,
    os_type,
    os_info,
    get_os,
)


__all__ = [
    "__version__",
    "os_detect",
    "log_setup",
    "pkgman",
    "setup_logging",
    "get_logger",
    "get_log_file",
    "log_action",
    "log_error",
    "detect_os",
    "detect_os_type",
    "detect_distro",
    "detect_package_manager",
    "detect_os_info",
    "is_linux",
    "is_arch_based",
    "is_arch_linux",
    "is_pacman_based",
    "is_supported",
    "has_pacman",
    "os_type",
    "os_info",
    "get_os",
]


def __getattr__(name):
    # Deprecated re-export shim: `package_purger.logging` used to be the
    # custom logging module. Delegate to log_setup with a deprecation warning.
    if name == "logging":
        import warnings
        from . import log_setup as _ls
        warnings.warn(
            "package_purger.logging is deprecated; import log_setup instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return _ls
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
