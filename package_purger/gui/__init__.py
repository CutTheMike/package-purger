"""GTK GUI package with a backward-compatible ``package_purger.gui`` facade."""

from __future__ import annotations

import sys
import types
from typing import TYPE_CHECKING

from ..runtime_guard import ensure_runtime as _ensure_runtime

_ensure_runtime()

from . import _legacy  # noqa: E402  (runtime guard must run first)

_MODULE_DUNDERS = {
    "__builtins__",
    "__cached__",
    "__doc__",
    "__file__",
    "__loader__",
    "__name__",
    "__package__",
    "__spec__",
}

for _name, _value in vars(_legacy).items():
    if _name not in _MODULE_DUNDERS:
        globals()[_name] = _value

del _name, _value


class _GuiModule(types.ModuleType):
    """Keep legacy ``package_purger.gui.X`` patching connected to the implementation."""

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        if name in vars(_legacy):
            setattr(_legacy, name, value)


sys.modules[__name__].__class__ = _GuiModule

if TYPE_CHECKING:
    # Provide the exported entry point to static type checkers; at runtime the
    # legacy re-export loop above supplies the same object.
    from ._legacy import main as _legacy_main

    main = _legacy_main
