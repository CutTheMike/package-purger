"""Centralized logging for Package Purger.

Everything the application does can be recorded here: user actions, package
manager commands, file deletions, scan results, and errors.  Logs are written
to a rotating file by default so they can be reviewed later.
"""

from __future__ import annotations

import contextlib
import json
import logging as _stdlib_logging
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Union

from . import paths
APP_NAME = "package-purger"
LOGGER_NAME = "package_purger"
DEFAULT_LEVEL = "INFO"
DEFAULT_LOG_FILENAME = "package-purger.log"
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_BACKUP_COUNT = 5

try:
    from logging.handlers import RotatingFileHandler
except Exception:  # pragma: no cover - stdlib always has it
    RotatingFileHandler = None  # type: ignore[assignment,misc]

_LAST_LOG_FILE: Optional[Path] = None


def _xdg_data_home() -> Path:
    env = os.environ.get("XDG_DATA_HOME")
    if env:
        return Path(env).expanduser()
    return paths.invoking_home() / ".local" / "share"


def get_log_dir() -> Path:
    """Return the directory where log files are stored."""
    override = os.environ.get("PACKAGE_PURGER_LOG_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg_data_home() / APP_NAME / "logs"


def get_log_file(name: Optional[str] = None) -> Path:
    """Return the default log file path (creating the parent is not required)."""
    if _LAST_LOG_FILE is not None and name is None:
        return _LAST_LOG_FILE
    if name:
        return get_log_dir() / name
    return get_log_dir() / DEFAULT_LOG_FILENAME


def _coerce_level(level: Any) -> int:
    if level is None:
        level = os.environ.get("PACKAGE_PURGER_LOG_LEVEL", DEFAULT_LEVEL)
    if isinstance(level, bool):
        return _stdlib_logging.DEBUG if level else _stdlib_logging.INFO
    if isinstance(level, int):
        return level
    text = str(level).strip().upper()
    # accept numeric strings too
    if text.isdigit():
        return int(text)
    return getattr(_stdlib_logging, text, _stdlib_logging.INFO)


def _resolve_log_file(log_file: Any, log_dir: Any) -> Path:
    if log_file is not None:
        p = Path(log_file).expanduser()
        return p
    if log_dir is not None:
        return Path(log_dir).expanduser() / DEFAULT_LOG_FILENAME
    return get_log_file()


def setup_logging(
    level: Any = None,
    log_file: Any = None,
    log_dir: Any = None,
    *,
    console: bool = False,
    file: bool = True,
    format: Optional[str] = None,
    datefmt: Optional[str] = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = DEFAULT_BACKUP_COUNT,
    propagate: bool = True,
    force: bool = True,
    logger_name: str = LOGGER_NAME,
) -> _stdlib_logging.Logger:
    """Configure and return the application logger.

    By default only a rotating file handler is attached; console output is
    opt-in via ``console=True`` so the normal CLI/GUI output is not duplicated.
    """
    global _LAST_LOG_FILE
    logger = _stdlib_logging.getLogger(logger_name)
    if force:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                get_logger(__name__).debug("dropping handler %s failed", handler, exc_info=True)
    logger.setLevel(_coerce_level(level))
    logger.propagate = bool(propagate)

    fmt = format or "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
    formatter = _stdlib_logging.Formatter(fmt, datefmt=datefmt)

    if file:
        path = _resolve_log_file(log_file, log_dir)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if RotatingFileHandler is not None:
                handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
            else:
                handler = _stdlib_logging.FileHandler(path, encoding="utf-8")
            handler.setFormatter(formatter)
            handler.setLevel(logger.level)
            logger.addHandler(handler)
            _LAST_LOG_FILE = path
        except OSError as exc:
            # Fall back to stderr if the log file cannot be opened.
            fallback = _stdlib_logging.StreamHandler(sys.stderr)
            fallback.setFormatter(formatter)
            logger.addHandler(fallback)
            logger.warning("could not open log file %s: %s", path, exc)

    if console:
        stream_handler = _stdlib_logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        stream_handler.setLevel(logger.level)
        logger.addHandler(stream_handler)

    # Module-level convenience paths follow the last configuration.
    try:
        globals()["LOG_DIR"] = get_log_dir()
        globals()["LOG_FILE"] = get_log_file()
    except Exception:
        get_logger(__name__).debug("setting LOG_DIR/LOG_FILE failed", exc_info=True)

    return logger


def get_logger(name: Optional[str] = None) -> _stdlib_logging.Logger:
    """Return a child logger under the application namespace."""
    if not name:
        return _stdlib_logging.getLogger(LOGGER_NAME)
    if name.startswith(LOGGER_NAME) or name.startswith(APP_NAME):
        # normalize hyphens to underscores for logger names
        return _stdlib_logging.getLogger(name.replace("-", "_"))
    return _stdlib_logging.getLogger(f"{LOGGER_NAME}.{name}")


def log_action(action: str, **details: Any) -> None:
    """Record a high-level application action."""
    logger = get_logger("actions")
    if details:
        try:
            rendered = " ".join(f"{k}={v!r}" for k, v in details.items())
        except Exception:
            rendered = repr(details)
        logger.info("%s %s", action, rendered)
    else:
        logger.info("%s", action)


def log_error(error: Union[BaseException, str], context: Optional[str] = None, **details: Any) -> None:
    """Record an error with optional context and traceback."""
    logger = get_logger("errors")
    if isinstance(error, BaseException):
        message = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    else:
        message = str(error)
    if context:
        logger.error("context=%s error=%s", context, message)
    else:
        logger.error("%s", message)
    if details:
        logger.error("details=%r", details)


def log_command(command: Any, **details: Any) -> None:
    """Record a shell/package-manager command invocation."""
    logger = get_logger("commands")
    logger.debug("command=%r details=%r", command, details)


def log_result(operation: str, ok: bool, message: Any = "", **details: Any) -> None:
    logger = get_logger("results")
    level = _stdlib_logging.INFO if ok else _stdlib_logging.WARNING
    logger.log(level, "%s ok=%s msg=%s details=%r", operation, ok, message, details)


@contextlib.contextmanager
def log_operation(
    name: str, logger: Optional[_stdlib_logging.Logger] = None, level: int = _stdlib_logging.INFO, **context: Any
) -> Iterator[_stdlib_logging.Logger]:
    """Context manager that logs the start, outcome and duration of an operation."""
    log = logger or get_logger("operations")
    start = time.monotonic()
    log.log(level, "start %s %s", name, _safe_repr(context))
    try:
        yield log
    except BaseException as exc:  # log and re-raise
        elapsed = time.monotonic() - start
        log.exception("failed %s after %.3fs %s: %s", name, elapsed, _safe_repr(context), exc)
        raise
    else:
        elapsed = time.monotonic() - start
        log.log(level, "completed %s in %.3fs %s", name, elapsed, _safe_repr(context))


def _safe_repr(value: Any) -> str:
    try:
        return json.dumps(value, default=str, sort_keys=True)
    except Exception:
        return repr(value)


_REDACTED = "***REDACTED***"
_SENSITIVE_KEYS = {
    "password",
    "sudo_password",
    "password_hash",
    "passwd",
    "secret",
    "token",
    "askpass",
    "sudo_askpass",
    "authorization",
    "auth",
}


def _redact_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return _REDACTED
    return value


def _redact_kwargs(kwargs: dict) -> dict:
    return {k: _redact_value(k, v) for k, v in kwargs.items()}


def log_calls(
    func: Optional[Callable] = None,
    *,
    logger: Optional[_stdlib_logging.Logger] = None,
    level: int = _stdlib_logging.DEBUG,
) -> Any:
    """Decorator that logs function entry, exit and exceptions.

    Sensitive kwargs (password, sudo_password, password_hash, secret, token,
    authorization, ...) are redacted so a misapplied decorator cannot leak
    secrets into logs. Positional args are still rendered; avoid putting
    secrets positionally.
    """
    import functools

    def decorator(fn: Callable) -> Callable:
        log = logger or get_logger(getattr(fn, "__module__", "functions"))

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            log.log(level, "calling %s args=%r kwargs=%r", fn.__qualname__, args, _redact_kwargs(kwargs))
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                log.exception("exception in %s: %s", fn.__qualname__, exc)
                raise
            log.log(level, "returned from %s", fn.__qualname__)
            return result

        return wrapper

    if func is not None:
        return decorator(func)
    return decorator


def install_excepthook(logger_name: str = "uncaught") -> None:
    """Install a sys.excepthook that records uncaught exceptions."""
    original = sys.excepthook

    def hook(exc_type, exc_value, exc_tb):
        try:
            get_logger(logger_name).critical(
                "Uncaught exception:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
            )
        except Exception:
            get_logger(__name__).debug("excepthook logging failed", exc_info=True)
        original(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


def tail_log(lines: int = 50, log_file: Any = None) -> list[str]:
    """Return the last ``lines`` lines of the log file."""
    path = Path(log_file).expanduser() if log_file is not None else get_log_file()
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            data = fh.readlines()
    except OSError:
        return []
    if lines is None or lines <= 0:
        return data
    return data[-lines:]


def shutdown_logging() -> None:
    """Flush + close all handlers; nothing writes afterwards (self-uninstall).

    Safe to call before removing the log directory; subsequent log calls are
    no-ops rather than re-creating files. Handlers are *removed*, not just
    closed, so a later `log_action` cannot reopen a removed log file.
    """
    try:
        _stdlib_logging.shutdown()
    except Exception:
        get_logger(__name__).debug("logging shutdown failed", exc_info=True)
    try:
        loggers = [_stdlib_logging.getLogger()]
        manager = _stdlib_logging.Logger.manager
        loggers += [lg for lg in list(manager.loggerDict.values()) if isinstance(lg, _stdlib_logging.Logger)]
        for lg in loggers:
            for handler in list(lg.handlers):
                try:
                    lg.removeHandler(handler)
                except Exception:
                    get_logger(__name__).debug("removeHandler failed for %s", handler, exc_info=True)
                try:
                    handler.close()
                except Exception:
                    get_logger(__name__).debug("handler.close failed for %s", handler, exc_info=True)
    except Exception:
        get_logger(__name__).debug("clear_log handler cleanup failed", exc_info=True)


def clear_log(log_file: Any = None) -> bool:
    """Truncate the log file."""
    path = Path(log_file).expanduser() if log_file is not None else get_log_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return True
    except OSError:
        return False


def list_log_files() -> list[Path]:
    """List log files in the log directory."""
    d = get_log_dir()
    if not d.exists():
        return []
    return sorted(p for p in d.iterdir() if p.is_file())


# Module-level convenience (best-effort, dynamic via functions above).
LOG_DIR = get_log_dir()
LOG_FILE = get_log_file()

__all__ = [
    "APP_NAME",
    "LOGGER_NAME",
    "DEFAULT_LEVEL",
    "DEFAULT_LOG_FILENAME",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_BACKUP_COUNT",
    "LOG_DIR",
    "LOG_FILE",
    "get_log_dir",
    "get_log_file",
    "setup_logging",
    "get_logger",
    "log_action",
    "log_error",
    "log_command",
    "log_result",
    "log_operation",
    "log_calls",
    "install_excepthook",
    "tail_log",
    "clear_log",
    "list_log_files",
]


# Convenience aliases for common alternative names.
configure_logging = setup_logging
init_logging = setup_logging
setup_logger = setup_logging
get_log_path = get_log_file
get_log_filepath = get_log_file
log_file_path = get_log_file
get_logs = tail_log
read_log = tail_log
read_logs = tail_log
clear_logs = clear_log


def log(message: Any, *args: Any, level: Any = "INFO", logger: Any = None, **details: Any) -> None:
    """Log a free-form message (convenience wrapper)."""
    target = logger or get_logger()
    rendered = str(message)
    if details:
        rendered = f"{rendered} {details!r}"
    target.log(_coerce_level(level), rendered, *args)


logger = get_logger()
LOG = logger
LOG_PATH = LOG_FILE


class Logging:  # simple namespace-like helper for tests expecting a class
    setup = staticmethod(setup_logging)
    get_logger = staticmethod(get_logger)
    get_log_file = staticmethod(get_log_file)
    tail = staticmethod(tail_log)
    clear = staticmethod(clear_log)


# Configure a default logger on import so early messages are not lost.  This is
# cheap and uses the default (file) destination; callers may reconfigure.
try:
    setup_logging()
except Exception:
    _stdlib_logging.getLogger(__name__).debug("default setup_logging failed", exc_info=True)
