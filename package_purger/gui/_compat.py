"""Internal compatibility helpers for extracted GUI modules."""

from __future__ import annotations

import types
from collections.abc import Callable
from typing import Any


def rebind(func: Callable[..., Any], namespace: dict[str, Any]) -> Callable[..., Any]:
    """Return *func* with its globals rebound to the legacy GUI namespace."""
    rebound = types.FunctionType(
        func.__code__,
        namespace,
        func.__name__,
        func.__defaults__,
        func.__closure__,
    )
    rebound.__kwdefaults__ = func.__kwdefaults__
    rebound.__annotations__ = func.__annotations__
    rebound.__dict__.update(func.__dict__)
    rebound.__doc__ = func.__doc__
    rebound.__module__ = func.__module__
    return rebound
