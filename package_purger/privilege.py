"""Helpers for running privileged commands from a GUI or service.

Sudo password hardening:

* The sudo password is never written to disk persistently. When a password is
  supplied and the process is not root, it is written transiently to a
  temporary *askpass* shell script so ``sudo -A`` can read it.
* That script lives in an app-owned, ``0700`` directory (not shared ``/tmp``),
  is created ``0600`` then ``0700``, and contains ``shlex.quote``-d plaintext
  for as short a time as possible. It is best-effort zero-filled, truncated,
  ``fsync``-ed and unlinked in a ``finally``; stale ``package-purger-askpass-*``
  helpers are swept; cleanup also runs via ``atexit`` and signal handlers.
* All ``privileged()`` blocks are serialized process-wide with ``_LOCK``;
  ``SUDO_ASKPASS`` is saved and restored exactly; ambient inheritance of
  ``SUDO_ASKPASS`` to non-sudo children is sanitized via ``child_env()``.

The transient on-disk plaintext while a privileged operation runs cannot be
fully eliminated with ``sudo -A``; prefer ``pkexec``/polkit or ``sudo -S`` on a
per-command pipe where a higher bar is required. Scrubbing is best-effort
(journaling/CoW/SSD not guaranteed); tmpfs is not assumed.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import shlex
import shutil
import signal
import tempfile
import threading
from contextlib import contextmanager

from .log_setup import get_logger

_LOGGER = get_logger("privilege")

ASKPASS_PREFIX = "package-purger-askpass-"
PRIVATE_TMP_PREFIX = "package-purger-priv-"
ELEVATION_ENV = "PACKAGE_PURGER_ELEVATION"

# Single process-wide lock serializing every privileged() block.
_LOCK = threading.RLock()

_TMP_DIR_LOCK = threading.Lock()
_PRIVATE_TMP_DIR: str | None = None

_LIVE_LOCK = threading.Lock()
_LIVE_ASKPASS: set[str] = set()

_CLEANUP_REGISTERED = False
_CLEANUP_REG_LOCK = threading.Lock()

# Env vars that must not leak to non-sudo child processes.
_SANITIZE_ENV_KEYS = ("SUDO_ASKPASS",)

_ORIGINAL_SIGNALS: dict[int, object] = {}


# ---------- environment ----------


def _restore_env(key: str, previous: str | None) -> None:
    if previous is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = previous


def _is_sudo(cmd) -> bool:
    if not cmd:
        return False
    first = os.fspath(cmd[0])
    return first == "sudo" or first.endswith("/sudo") or os.path.basename(first) == "sudo"


def child_env(env: dict | None = None, *, keep_sudo_askpass: bool = False) -> dict:
    """Return a copy of env (default ``os.environ``) for a child process.

    ``SUDO_ASKPASS`` is removed unless ``keep_sudo_askpass`` (only for the
    ``sudo`` invocation itself). The password value is never placed in env;
    only a path, and it is stripped here. This prevents unrelated child
    processes spawned inside a privileged block from inheriting it.
    """
    base = dict(os.environ if env is None else env)
    if not keep_sudo_askpass:
        for key in _SANITIZE_ENV_KEYS:
            base.pop(key, None)
    return base


def env_for_cmd(cmd, env: dict | None = None) -> dict:
    """``child_env`` choosing ``keep_sudo_askpass`` based on whether cmd is sudo."""
    return child_env(env, keep_sudo_askpass=_is_sudo(cmd))


# ---------- private temp directory ----------


def _private_tmp_dir() -> str:
    global _PRIVATE_TMP_DIR
    with _TMP_DIR_LOCK:
        if _PRIVATE_TMP_DIR and os.path.isdir(_PRIVATE_TMP_DIR):
            return _PRIVATE_TMP_DIR
        # Prefer XDG_RUNTIME_DIR (user-owned, 0700, tmpfs) when available.
        base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
        try:
            d = tempfile.mkdtemp(prefix=PRIVATE_TMP_PREFIX, dir=base)
        except OSError:
            d = tempfile.mkdtemp(prefix=PRIVATE_TMP_PREFIX)
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
        _PRIVATE_TMP_DIR = d
        return d


def _register_askpass(path: str) -> None:
    with _LIVE_LOCK:
        _LIVE_ASKPASS.add(path)


def _unregister_askpass(path: str) -> None:
    with _LIVE_LOCK:
        _LIVE_ASKPASS.discard(path)


def _sweep_stale(directory: str) -> None:
    """Remove stale askpass helpers in directory not currently in use."""
    try:
        names = os.listdir(directory)
    except OSError:
        return
    with _LIVE_LOCK:
        live = set(_LIVE_ASKPASS)
    for name in names:
        if not name.startswith(ASKPASS_PREFIX):
            continue
        p = os.path.join(directory, name)
        if p in live:
            continue
        with contextlib.suppress(OSError):
            os.remove(p)


# ---------- askpass creation / scrub ----------


def _make_askpass(password: str) -> str:
    directory = _private_tmp_dir()
    _sweep_stale(directory)
    fd, path = tempfile.mkstemp(prefix=ASKPASS_PREFIX, dir=directory)
    try:
        # mkstemp creates 0600; write script securely then make owner-executable.
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")
            fh.write("printf '%s\\n' " + shlex.quote(password) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(path, 0o700)
    except Exception:
        with contextlib.suppress(OSError):
            os.close(fd)
        _scrub_and_remove(path)
        raise
    _register_askpass(path)
    return path


def _scrub_and_remove(path: str) -> None:
    """Best-effort zero-fill + truncate + fsync + unlink. Never raises."""
    try:
        with open(path, "r+b") as fh:
            try:
                size = os.fstat(fh.fileno()).st_size
            except OSError:
                size = 0
            fh.seek(0)
            if size > 0:
                # overwrite original region with zeros
                chunk = b"\x00" * min(size, 65536)
                remaining = size
                while remaining > 0:
                    n = min(remaining, len(chunk))
                    fh.write(chunk[:n])
                    remaining -= n
                fh.flush()
                os.fsync(fh.fileno())
            fh.seek(0)
            fh.truncate(0)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass
    with contextlib.suppress(OSError):
        os.remove(path)
    _unregister_askpass(path)


def _cleanup_all() -> None:
    with _LIVE_LOCK:
        paths = list(_LIVE_ASKPASS)
    for p in paths:
        _scrub_and_remove(p)
    with _TMP_DIR_LOCK:
        d = _PRIVATE_TMP_DIR
    if d:
        with contextlib.suppress(OSError):
            shutil.rmtree(d, ignore_errors=True)


# ---------- process-exit + signal cleanup ----------


def _register_cleanup() -> None:
    global _CLEANUP_REGISTERED
    with _CLEANUP_REG_LOCK:
        if _CLEANUP_REGISTERED:
            return
        _CLEANUP_REGISTERED = True
    with contextlib.suppress(Exception):
        atexit.register(_cleanup_all)
    # Best-effort signal chaining; only valid in the main thread.
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            prev = signal.getsignal(sig)
            _ORIGINAL_SIGNALS[sig] = prev

            def _handler(signum, frame, _prev=prev, _sig=sig):
                _cleanup_all()
                if callable(_prev):
                    _prev(signum, frame)
                elif _prev == signal.SIG_DFL:
                    signal.signal(_sig, signal.SIG_DFL)
                    os.kill(os.getpid(), _sig)
                # SIG_IGN: nothing to chain

            signal.signal(sig, _handler)
        except (ValueError, OSError, RuntimeError):
            pass


# ---------- public API ----------


@contextmanager
def privileged(password: str | None):
    """Set up a sudo askpass helper for *password* for the duration of the block.

    Serialized process-wide; temporary helper scrubbed+removed in ``finally``;
    ``SUDO_ASKPASS`` saved and restored exactly. When *password* is None,
    ambient ``SUDO_ASKPASS`` is left untouched for compatibility (and non-sudo
    children are sanitized via :func:`child_env`).
    """
    _register_cleanup()
    with _LOCK:
        previous = os.environ.get("SUDO_ASKPASS")
        askpass_path = None
        try:
            if os.geteuid() != 0 and password:
                askpass_path = _make_askpass(password)
                os.environ["SUDO_ASKPASS"] = askpass_path
            yield
        finally:
            if askpass_path:
                _scrub_and_remove(askpass_path)
            _restore_env("SUDO_ASKPASS", previous)


def sudo_prefix() -> list[str]:
    """Privilege-escalation prefix for the current host.

    Root needs none. When callers request a desktop polkit prompt via
    ``PACKAGE_PURGER_ELEVATION=pkexec`` (the MCP server), prefer ``pkexec``
    with its internal terminal agent disabled. Otherwise use an askpass
    helper with ``sudo -A``, ``sudo``, ``doas``, then ``pkexec`` (XD-7
    fallback).
    """
    if os.geteuid() == 0:
        return []
    preferred = os.environ.get(ELEVATION_ENV, "").strip().lower()
    if preferred == "pkexec" and shutil.which("pkexec"):
        return ["pkexec", "--disable-internal-agent"]
    if os.environ.get("SUDO_ASKPASS") and shutil.which("sudo"):
        return ["sudo", "-A"]
    if shutil.which("sudo"):
        return ["sudo"]
    if shutil.which("doas"):
        return ["doas"]
    if shutil.which("pkexec"):
        return ["pkexec"]
    return ["sudo"]


# Register atexit + signal cleanup once, in whatever thread imports us first.
_register_cleanup()
