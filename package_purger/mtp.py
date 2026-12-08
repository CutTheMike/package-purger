"""Local HTTP bridge for local scripts and tools ("MTP server").

The server binds to 127.0.0.1 only and requires HTTP basic auth. Every task
maps to a fixed CLI command; user input is limited to validated package names.
Real (non-dry-run) runs must opt in with ``"yes": true`` in the request body.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import config
from .log_setup import get_logger
from .privilege import _LOCK as _PRIVILEGE_LOCK, child_env

logger = get_logger("mtp")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_BODY_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 200_000
MAX_NAMES = 50
RUN_TIMEOUT = 900
# Per-request timeout for the HTTP bridge (connect/read/write). Bounded so a
# slow or stuck client cannot pin a worker thread; task execution is still
# bounded by RUN_TIMEOUT via subprocess timeout.
REQUEST_TIMEOUT = 30
LOG_HISTORY = 500
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+-]{0,127}$")

TASKS: dict[str, dict[str, Any]] = {
    "scan_leftovers": {
        "name": "Scan leftover files",
        "description": "Report leftover files from removed packages. Read-only.",
        "parameters": {"deep": "bool", "user_only": "bool"},
    },
    "purge_orphans": {
        "name": "Purge orphaned packages",
        "description": "Remove packages no longer required by anything.",
        "parameters": {},
    },
    "purge_leftovers": {
        "name": "Purge leftover files",
        "description": "Delete leftover files for the given package names.",
        "parameters": {"names": "list[str]", "deep": "bool", "user_only": "bool", "trash": "bool"},
    },
    "purge_appimage": {
        "name": "Purge an AppImage",
        "description": "Delete one AppImage and its leftover data.",
        "parameters": {"name": "str", "deep": "bool", "trash": "bool"},
    },
    "remove_packages": {
        "name": "Remove packages and leftovers",
        "description": "Uninstall the given packages and delete their leftovers.",
        "parameters": {"packages": "list[str]", "deep": "bool", "user_only": "bool", "trash": "bool"},
    },
}

_RUN_LOCK = threading.Lock()
_RUNS: deque[dict[str, Any]] = deque(maxlen=LOG_HISTORY)
_RUNS_LOCK = threading.Lock()

_REMOVED_LINE = re.compile(r"(?m)^\s*(?:\[[^\]]+\]\s*)?\S.*:\s*(?:removed|deleted)\s*$")
_APPIMAGE_REMOVED_LINE = re.compile(r"(?m)^\s*removed\s+\S")
_CANDIDATE_LINE = re.compile(r"(?m)^\s*\[candidate\]\s+\S")
_WOULD_DELETE_LINE = re.compile(r"(?m)^\s*\S.*:\s*dry-run: delete\b")
_FREED_LINE = re.compile(r"(?m)^Total freed space:\s*(.+?)\s*$")
_ESTIMATED_LINE = re.compile(r"(?m)^Total estimated space:\s*(.+?)\s*$")


class TaskError(ValueError):
    """Raised for an invalid task request."""


def list_tasks() -> list[dict[str, Any]]:
    return [{"id": task_id, **meta} for task_id, meta in TASKS.items()]


def _bool(payload: dict[str, Any], key: str, default: bool = False) -> bool:
    value = payload.get(key, default)
    if not isinstance(value, bool):
        raise TaskError(f"{key!r} must be true or false")
    return value


def _names(payload: dict[str, Any], key: str) -> list[str]:
    value = payload.get(key)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value:
        raise TaskError(f"{key!r} must be a non-empty list")
    if len(value) > MAX_NAMES:
        raise TaskError(f"{key!r} accepts at most {MAX_NAMES} entries")
    names = []
    for item in value:
        if not isinstance(item, str) or not NAME_RE.match(item):
            raise TaskError(f"invalid name: {item!r}")
        names.append(item)
    return names


def _one_name(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not NAME_RE.match(value):
        raise TaskError(f"{key!r} must be a valid package name")
    return value


def build_command(task: str, payload: dict[str, Any] | None = None) -> tuple[list[str], bool]:
    """Return (argv, dry_run) for a whitelisted task."""
    if task not in TASKS:
        raise TaskError(f"unknown task: {task}")
    body = payload or {}
    if not isinstance(body, dict):
        raise TaskError("request body must be a JSON object")

    dry_run = _bool(body, "dry_run", True)
    if not dry_run and body.get("yes") is not True:
        raise TaskError('real runs require "yes": true')

    argv = [sys.executable, "-m", "package_purger"]
    if task == "scan_leftovers":
        argv.append("scan")
        if _bool(body, "deep"):
            argv.append("--deep")
        if _bool(body, "user_only"):
            argv.append("--user-only")
        return argv, True

    if task == "purge_orphans":
        argv.append("orphans")
        argv.append("--dry-run" if dry_run else "--yes")
        return argv, dry_run

    if task == "purge_leftovers":
        argv.append("purge")
        argv.extend(_names(body, "names"))
        argv.append("--dry-run" if dry_run else "--yes")
    elif task == "purge_appimage":
        argv.extend(["purge", _one_name(body, "name"), "--appimage"])
        argv.append("--dry-run" if dry_run else "--yes")
    elif task == "remove_packages":
        argv.append("remove")
        argv.extend(_names(body, "packages"))
        argv.append("--dry-run" if dry_run else "--yes")
    else:  # pragma: no cover - guarded by TASKS
        raise TaskError(f"unknown task: {task}")

    if task != "purge_appimage" and _bool(body, "user_only"):
        argv.append("--user-only")
    if task != "purge_orphans" and _bool(body, "deep"):
        argv.append("--deep")
    if not dry_run and _bool(body, "trash", True):
        argv.append("--trash")
    argv.append("--no-snapshot")
    return argv, dry_run


def _trim(text: str | None) -> str:
    text = text or ""
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + "\n... output truncated ..."


def _summarize(stdout: str) -> dict[str, Any]:
    removed = len(_REMOVED_LINE.findall(stdout)) + len(_APPIMAGE_REMOVED_LINE.findall(stdout))
    candidates = len(_CANDIDATE_LINE.findall(stdout)) + len(_WOULD_DELETE_LINE.findall(stdout))
    freed = _FREED_LINE.search(stdout)
    estimated = _ESTIMATED_LINE.search(stdout)
    return {
        "removed": removed,
        "would_remove": candidates,
        "space_saved": freed.group(1) if freed else "",
        "space_estimated": estimated.group(1) if estimated else "",
    }


def _record(report: dict[str, Any]) -> None:
    with _RUNS_LOCK:
        _RUNS.append(report)


def recent_runs(limit: int = 20) -> list[dict[str, Any]]:
    try:
        configured = int(config.gui_settings().get("mtp_log_size", LOG_HISTORY))
    except Exception:
        configured = LOG_HISTORY
    configured = max(1, min(configured, LOG_HISTORY))
    limit = max(1, min(int(limit), configured, LOG_HISTORY))
    with _RUNS_LOCK:
        return list(_RUNS)[-limit:]


def _mtp_allow_destructive() -> bool:
    try:
        return bool(config.gui_settings().get("mtp_allow_destructive", False))
    except Exception:
        return False


def run_task(task: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    argv, dry_run = build_command(task, payload)
    if not dry_run and not _mtp_allow_destructive():
        raise TaskError("destructive tasks require mtp_allow_destructive to be enabled")
    if not _RUN_LOCK.acquire(blocking=False):
        raise TaskError("another task is already running")
    started = time.monotonic()
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        try:
            # Serialize against in-process privileged() blocks and strip
            # SUDO_ASKPASS so the child cannot reuse a parent's sudo askpass.
            with _PRIVILEGE_LOCK:
                cp = subprocess.run(
                    argv,
                    cwd=str(PROJECT_ROOT),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=RUN_TIMEOUT,
                    env=child_env(),
                )
            returncode = cp.returncode
            stdout = cp.stdout or ""
            stderr = cp.stderr or ""
        except subprocess.TimeoutExpired as exc:
            returncode = 124
            stdout = _trim(exc.stdout.decode() if isinstance(exc.stdout, bytes) else exc.stdout)
            stderr = f"task timed out after {RUN_TIMEOUT}s"
        except OSError as exc:
            returncode = 1
            stdout = ""
            stderr = f"failed to start task: {exc}"
    finally:
        _RUN_LOCK.release()

    summary = _summarize(stdout)
    report = {
        "id": uuid.uuid4().hex,
        "task": task,
        "started_at": stamp,
        "duration": round(time.monotonic() - started, 3),
        "dry_run": dry_run,
        "returncode": returncode,
        "ok": returncode == 0,
        "command": argv,
        **summary,
        "stdout": _trim(stdout),
        "stderr": _trim(stderr),
    }
    _record(report)
    logger.info("task=%s rc=%s dry_run=%s removed=%s", task, returncode, dry_run, summary["removed"])
    return report


class MTPHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class MTPHandler(BaseHTTPRequestHandler):
    server_version = "PackagePurgerMTP/1.0"
    sys_version = ""

    def handle(self) -> None:
        # Bounds each request: if the client stalls mid-read while holding the
        # connection, we return instead of pinning the thread forever.
        try:
            self.connection.settimeout(REQUEST_TIMEOUT)
            super().handle()
        except (TimeoutError, OSError) as exc:
            logger.debug("request aborted: %s", exc)

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        logger.debug("mtp %s - %s", self.address_string(), fmt % args)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Package Purger"')
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            raw = base64.b64decode(header[6:], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        username, _, password = raw.partition(":")
        return config.verify_credentials(username, password)

    def _check_auth(self) -> bool:
        settings = config.mtp_settings()
        if not settings["password_hash"]:
            self._error(503, "MTP credentials are not configured")
            return False
        if not self._authorized():
            self._error(401, "authentication required")
            return False
        return True

    def _client_ok(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self) -> None:  # noqa: N802
        if not self._client_ok():
            self._error(403, "localhost only")
            return
        if not self._check_auth():
            return
        parsed = urlparse(self.path)
        if parsed.path == "/list_tasks":
            self._send_json(200, {"tasks": list_tasks()})
            return
        if parsed.path == "/get_logs":
            query = parse_qs(parsed.query)
            try:
                limit = int(query.get("limit", ["20"])[0])
            except ValueError:
                limit = 20
            self._send_json(200, {"runs": recent_runs(limit)})
            return
        self._error(404, "not found")

    def do_POST(self) -> None:  # noqa: N802
        if not self._client_ok():
            self._error(403, "localhost only")
            return
        if not self._check_auth():
            return
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/trigger/"):
            self._error(404, "not found")
            return
        task = parsed.path[len("/trigger/") :]
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._error(400, "invalid Content-Length")
            return
        if length < 0:
            self._error(400, "invalid Content-Length")
            return
        if length > MAX_BODY_BYTES:
            self._error(413, "request body too large")
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            self._error(400, "request body must be JSON")
            return
        try:
            report = run_task(task, payload)
        except TaskError as exc:
            status = 409 if "already running" in str(exc) else 400
            self._error(status, str(exc))
            return
        self._send_json(200, report)


class MTPController:
    """Start and stop the local MTP server from the GUI."""

    def __init__(self) -> None:
        self._server: MTPHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        return self._server.server_address[1] if self._server else 0

    def start(self, port: int) -> int:
        if self._server is not None:
            return self.port
        server = MTPHTTPServer(("127.0.0.1", int(port)), MTPHandler)
        thread = threading.Thread(target=server.serve_forever, name="mtp-server", daemon=True)
        thread.start()
        self._server = server
        self._thread = thread
        logger.info("MTP server listening on 127.0.0.1:%s", self.port)
        return self.port

    def watchdog(self) -> bool:
        """Return False if the server thread died unexpectedly."""
        if self._server is None:
            return True
        if self._thread is None or not self._thread.is_alive():
            self.stop()
            return False
        return True

    def stop(self) -> None:
        server, thread = self._server, self._thread
        self._server = None
        self._thread = None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        logger.info("MTP server stopped")
