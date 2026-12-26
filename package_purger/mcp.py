"""Standalone stdio Model Context Protocol (MCP) server for Package Purger.

The server runs as an independent process over stdin/stdout JSON-RPC 2.0
(newline-delimited). It does not require the GUI, an HTTP port, or
authentication. Every task maps to a fixed CLI command; user input is limited
to validated package names. Real (non-dry-run) runs must opt in with
``"dry_run": false``, ``"yes": true``, and the ``mcp_allow_destructive`` GUI
setting enabled.
"""

from __future__ import annotations

import json
import logging
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from . import __version__, config
from .log_setup import get_logger
from .privilege import _LOCK as _PRIVILEGE_LOCK, ELEVATION_ENV, child_env

logger = get_logger("mcp")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_REQUEST_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 200_000
MAX_NAMES = 50
RUN_TIMEOUT = 900
LOG_HISTORY = 500
DEFAULT_LOG_LIMIT = 20
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_NAME = "package-purger"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+-]{0,127}$")

TASKS: dict[str, dict[str, Any]] = {
    "scan_leftovers": {
        "name": "Scan leftover files",
        "description": "Report leftover files from removed packages. Read-only.",
        "parameters": {"deep": "bool", "user_only": "bool"},
        "read_only": True,
    },
    "purge_orphans": {
        "name": "Purge orphaned packages",
        "description": "Remove packages no longer required by anything.",
        "parameters": {},
        "read_only": False,
    },
    "purge_leftovers": {
        "name": "Purge leftover files",
        "description": "Delete leftover files for the given package names.",
        "parameters": {"names": "list[str]", "deep": "bool", "user_only": "bool", "trash": "bool"},
        "read_only": False,
    },
    "purge_appimage": {
        "name": "Purge an AppImage",
        "description": "Delete one AppImage and its leftover data.",
        "parameters": {"name": "str", "deep": "bool", "trash": "bool"},
        "read_only": False,
    },
    "remove_packages": {
        "name": "Remove packages and leftovers",
        "description": "Uninstall the given packages and delete their leftovers.",
        "parameters": {"packages": "list[str]", "deep": "bool", "user_only": "bool", "trash": "bool"},
        "read_only": False,
    },
    "list_trash": {
        "name": "List trash entries",
        "description": "List user-trash and quarantine entries available for restore. Read-only.",
        "parameters": {},
        "read_only": True,
    },
    "restore_trash": {
        "name": "Restore a trash entry",
        "description": "Restore one trashed or quarantined path to its original location.",
        "parameters": {"path": "str", "replace": "bool"},
        "read_only": False,
    },
    "empty_trash": {
        "name": "Empty the trash",
        "description": "Permanently empty user-trash and quarantine entries.",
        "parameters": {"replace": "bool"},
        "read_only": False,
    },
    "list_recovery": {
        "name": "List recovery journal entries",
        "description": "List recent deletion journal entries with snapshot/trash details. Read-only.",
        "parameters": {"limit": "int"},
        "read_only": True,
    },
    "recover": {
        "name": "Recover deleted paths",
        "description": "Restore the last operation or a specific journal operation from trash or snapshots.",
        "parameters": {
            "operation": "str",
            "last": "bool",
            "snapshot_id": "str",
            "replace": "bool",
            "merge": "bool",
            "restore_system_paths": "bool",
        },
        "read_only": False,
    },
    "list_snapshots": {
        "name": "List system snapshots",
        "description": "List local timeshift/snapper snapshots. Read-only.",
        "parameters": {"manager": "str"},
        "read_only": True,
    },
    "snapshot_status": {
        "name": "Report snapshot capability",
        "description": "Report snapshot manager, filesystem, configuration, and restore readiness. Read-only.",
        "parameters": {"manager": "str"},
        "read_only": True,
    },
    "create_snapshot": {
        "name": "Create a system snapshot",
        "description": "Create one system snapshot via timeshift or snapper.",
        "parameters": {"package": "str", "manager": "str"},
        "read_only": False,
    },
}

SETTINGS_TOOLS: dict[str, dict[str, Any]] = {
    "get_settings": {
        "name": "Get application settings",
        "description": "Return known GUI settings and config metadata. Read-only; secrets are omitted.",
        "parameters": {},
        "read_only": True,
    },
    "update_settings": {
        "name": "Update application settings",
        "description": (
            "Preview or update known GUI settings. Same safety gates as cleanup tasks. "
            "The mcp_allow_destructive safety switch cannot be changed through MCP."
        ),
        "parameters": {"settings": "object", "dry_run": "bool", "yes": "bool"},
        "read_only": False,
    },
}

PROTECTED_SETTINGS_KEYS = frozenset({"mcp_allow_destructive"})
SETTINGS_ENUMS: dict[str, tuple[Any, ...]] = {
    "theme_mode": ("auto", "light", "dark"),
    "snapshot_failure_policy": ("abort", "continue"),
    "restore_overwrite": ("ask", "never", "always"),
    "reduce_motion": ("system", "on", "off"),
    "toast_duration": ("short", "long"),
    "snapshot_manager": ("auto", "timeshift", "snapper"),
    "log_level": ("debug", "info", "warning", "error"),
    "mcp_allow_destructive": (False,),
}

_RUN_LOCK = threading.Lock()
_RUNS: deque[dict[str, Any]] = deque(maxlen=LOG_HISTORY)
_RUNS_LOCK = threading.Lock()

_PACKAGE_LINE = re.compile(r"^remove (?P<target>[^:]+): (?P<message>.+)$")
_ORPHAN_LINE = re.compile(r"^\s*remove orphan (?P<target>[^:]+): (?P<message>.+)$")
_FLATPAK_RUNTIME_LINE = re.compile(r"^remove unused Flatpak runtimes: (?P<message>.+)$")
_PATH_LINE = re.compile(r"^\s{2}(?P<target>/\S.*?): (?P<message>.+)$")
_APPIMAGE_LINE = re.compile(r"^\s{2}(?P<verb>removed|moved to trash) (?P<target>/.+)$")
_APPIMAGE_CANDIDATE_LINE = re.compile(r"^\s{2}\[candidate\] (?P<target>.+)$")
_ORPHAN_LIST_LINE = re.compile(r"^Orphaned packages: (?P<targets>.+)$")
_RUNTIME_LIST_LINE = re.compile(r"^Flatpak unused runtimes: (?P<targets>.+)$")
_FREED_LINE = re.compile(r"(?m)^Total freed space:\s*(.+?)\s*$")
_ESTIMATED_LINE = re.compile(r"(?m)^Total estimated space:\s*(.+?)\s*$")

_ERROR_PARSE = -32700
_ERROR_INVALID_REQUEST = -32600
_ERROR_METHOD_NOT_FOUND = -32601
_ERROR_INVALID_PARAMS = -32602
_ERROR_INTERNAL = -32603


class TaskError(ValueError):
    """Raised for an invalid task request."""


def list_tasks() -> list[dict[str, Any]]:
    return [
        {
            "id": task_id,
            "name": meta["name"],
            "description": meta["description"],
            "parameters": meta["parameters"],
            "read_only": bool(meta.get("read_only")),
            "destructive": not bool(meta.get("read_only")),
        }
        for task_id, meta in {**TASKS, **SETTINGS_TOOLS}.items()
    ]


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


def _optional_name(payload: dict[str, Any], key: str, default: str) -> str:
    if key not in payload or payload.get(key) is None:
        return default
    return _one_name(payload, key)


def _safe_path_arg(payload: dict[str, Any], key: str = "path") -> str:
    value = payload.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 4096
        or any(ch in value for ch in ("\x00", "\n", "\r"))
    ):
        raise TaskError(f"{key!r} must be a non-empty path without control characters")
    return value


def _token_arg(payload: dict[str, Any], key: str) -> str | None:
    if key not in payload or payload.get(key) is None:
        return None
    value = payload[key]
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value):
        raise TaskError(f"{key!r} must be a short identifier")
    return value


def _int_arg(payload: dict[str, Any], key: str, default: int, minimum: int, maximum: int) -> int:
    raw = payload.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TaskError(f"{key!r} must be an integer")
    if raw < minimum or raw > maximum:
        raise TaskError(f"{key!r} must be between {minimum} and {maximum}")
    return raw


def _manager_arg(payload: dict[str, Any]) -> str | None:
    raw = payload.get("manager")
    if raw is None or raw == "auto":
        return None
    if raw not in ("timeshift", "snapper"):
        raise TaskError("'manager' must be 'timeshift' or 'snapper'")
    return raw


def _requires_yes(body: dict[str, Any], dry_run: bool) -> None:
    if not dry_run and body.get("yes") is not True:
        raise TaskError('real runs require "yes": true')


def build_command(task: str, payload: dict[str, Any] | None = None) -> tuple[list[str], bool]:
    """Return (argv, dry_run) for a whitelisted task."""
    if task not in TASKS:
        raise TaskError(f"unknown task: {task}")
    body = payload or {}
    if not isinstance(body, dict):
        raise TaskError("request body must be a JSON object")

    requested_dry_run = _bool(body, "dry_run", True)
    argv = [sys.executable, "-m", "package_purger"]
    if task == "scan_leftovers":
        # Read-only task: always dry-run output, even if callers send
        # destructive-looking flags.
        argv.append("scan")
        if _bool(body, "deep"):
            argv.append("--deep")
        if _bool(body, "user_only"):
            argv.append("--user-only")
        return argv, True

    if task == "list_trash":
        return [*argv, "trash", "list", "--json"], True
    if task == "list_recovery":
        limit = _int_arg(body, "limit", 10, 1, 500)
        return [*argv, "recover", "--list", "--json", "--limit", str(limit)], True
    if task == "list_snapshots":
        manager = _manager_arg(body)
        out = [*argv, "snapshots", "list", "--json"]
        if manager:
            out.extend(["--manager", manager])
        return out, True
    if task == "snapshot_status":
        manager = _manager_arg(body)
        out = [*argv, "snapshots", "status", "--json"]
        if manager:
            out.extend(["--manager", manager])
        return out, True

    dry_run = requested_dry_run
    _requires_yes(body, dry_run)

    if task == "purge_orphans":
        argv.append("orphans")
        argv.append("--dry-run" if dry_run else "--yes")
        return argv, dry_run

    if task == "restore_trash":
        path = _safe_path_arg(body, "path")
        argv.extend(["trash", "restore", path])
        if dry_run:
            argv.append("--dry-run")
        if _bool(body, "replace"):
            argv.append("--replace")
        return argv, dry_run
    if task == "empty_trash":
        argv.extend(["trash", "empty"])
        argv.append("--dry-run" if dry_run else "--yes")
        if _bool(body, "replace"):
            argv.append("--replace")
        return argv, dry_run
    if task == "recover":
        operation = _token_arg(body, "operation")
        last = _bool(body, "last", True)
        argv.append("recover")
        if operation:
            argv.extend(["--operation", operation])
        elif last:
            argv.append("--last")
        else:
            raise TaskError("provide 'operation' or set 'last': true")
        snapshot_id = _token_arg(body, "snapshot_id")
        if snapshot_id:
            argv.extend(["--snapshot", snapshot_id])
        if _bool(body, "replace"):
            argv.append("--replace")
        if _bool(body, "merge"):
            argv.append("--merge")
        if _bool(body, "restore_system_paths"):
            argv.append("--restore-system-paths")
        argv.extend(["--dry-run", "--json"] if dry_run else ["--yes", "--json"])
        return argv, dry_run
    if task == "create_snapshot":
        package = _optional_name(body, "package", "manual")
        manager = _manager_arg(body)
        argv.extend(["snapshots", "create", package])
        if manager:
            argv.extend(["--manager", manager])
        if dry_run:
            argv.append("--dry-run")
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


def _action(kind: str, target: str, action: str, applied: bool, wording: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "target": target,
        "action": action,
        "applied": applied,
        "wording": wording,
    }


def _package_action(target: str, message: str, wording: str, kind: str = "package") -> dict[str, Any]:
    if message == "removed":
        return _action(kind, target, "removed", True, wording)
    if message.startswith("dry-run"):
        return _action(kind, target, "dry-run", False, wording)
    return _action(kind, target, "failed", False, wording)


def _path_action(target: str, message: str, wording: str, kind: str = "leftover") -> dict[str, Any]:
    if message in ("deleted", "deleted (sudo)"):
        return _action(kind, target, "deleted", True, wording)
    if message.startswith("moved to trash"):
        return _action(kind, target, "moved-to-trash", True, wording)
    if message.startswith("dry-run"):
        return _action(kind, target, "dry-run", False, wording)
    if message == "already gone":
        return _action(kind, target, "already-gone", False, wording)
    return _action(kind, target, "failed", False, wording)


def _json_output(stdout: str) -> Any:
    try:
        return json.loads(stdout)
    except (ValueError, TypeError):
        return None


def _last_output_line(stdout: str, stderr: str = "") -> str:
    for text in (stdout, stderr):
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return ""


def _parse_recover_actions(stdout: str, dry_run: bool) -> list[dict[str, Any]]:
    data = _json_output(stdout)
    if isinstance(data, list):
        actions: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path", ""))
            ok = bool(item.get("ok"))
            message = str(item.get("message", ""))
            wording = f"{'OK' if ok else 'FAIL'}: {path}  {message}"
            if not ok:
                action = "failed"
            elif dry_run:
                action = "dry-run"
            else:
                action = "restored"
            actions.append(_action("recovery", path, action, bool(ok and not dry_run), wording))
        return actions
    line = _last_output_line(stdout)
    if line:
        return [_action("recovery", "journal", "no-op", False, line)]
    return []


def _run_actions(
    task: str,
    payload: dict[str, Any],
    stdout: str,
    stderr: str,
    returncode: int,
    dry_run: bool,
) -> list[dict[str, Any]]:
    if task == "scan_leftovers":
        return []
    if task in ("list_trash", "list_recovery", "list_snapshots", "snapshot_status"):
        return []
    if task == "recover":
        return _parse_recover_actions(stdout, dry_run)
    if task in ("restore_trash", "empty_trash", "create_snapshot"):
        wording = _last_output_line(stdout, stderr)
        if task == "restore_trash":
            kind = "trash_restore"
            target = str(payload.get("path", ""))
            if returncode != 0:
                action = "failed"
            elif dry_run:
                action = "dry-run"
            else:
                action = "restored"
        elif task == "empty_trash":
            kind = "trash_empty"
            target = "trash"
            if returncode != 0:
                action = "failed"
            elif dry_run:
                action = "dry-run"
            elif wording.strip().lower() == "trash is empty":
                action = "already-empty"
            else:
                action = "emptied"
        else:
            kind = "snapshot"
            target = str(payload.get("package", "manual"))
            if returncode != 0:
                action = "failed"
            elif dry_run:
                action = "dry-run"
            else:
                action = "created"
        applied = bool(returncode == 0 and not dry_run and action in ("restored", "emptied", "created"))
        return [_action(kind, target, action, applied, wording)]
    return _parse_actions(stdout, task, dry_run)


def _parse_actions(stdout: str, task: str = "", dry_run: bool = False) -> list[dict[str, Any]]:
    """Extract structured actions with the exact wording printed by the app."""
    if task == "scan_leftovers":
        return []
    actions: list[dict[str, Any]] = []
    for raw in stdout.splitlines():
        wording = raw.strip()
        if not wording:
            continue
        match = _ORPHAN_LINE.match(raw)
        if match:
            actions.append(
                _package_action(match.group("target"), match.group("message"), wording, kind="orphan")
            )
            continue
        match = _FLATPAK_RUNTIME_LINE.match(raw)
        if match:
            message = match.group("message")
            if message.startswith("dry-run"):
                actions.append(_action("flatpak_runtime", "unused runtimes", "dry-run", False, wording))
            elif message.startswith("removed"):
                actions.append(_action("flatpak_runtime", "unused runtimes", "removed", True, wording))
            else:
                actions.append(_action("flatpak_runtime", "unused runtimes", "failed", False, wording))
            continue
        match = _PACKAGE_LINE.match(raw)
        if match:
            actions.append(_package_action(match.group("target"), match.group("message"), wording))
            continue
        match = _APPIMAGE_LINE.match(raw)
        if match:
            verb = match.group("verb")
            action = "moved-to-trash" if verb == "moved to trash" else verb
            actions.append(_action("appimage", match.group("target"), action, True, wording))
            continue
        match = _APPIMAGE_CANDIDATE_LINE.match(raw)
        if match:
            actions.append(_action("appimage", match.group("target"), "dry-run", False, wording))
            continue
        match = _PATH_LINE.match(raw)
        if match:
            actions.append(_path_action(match.group("target"), match.group("message"), wording))
            continue
        if task == "purge_orphans" and dry_run:
            match = _ORPHAN_LIST_LINE.match(wording)
            if match:
                for target in (part.strip() for part in match.group("targets").split(",")):
                    if target:
                        actions.append(_action("package", target, "dry-run", False, wording))
                continue
            match = _RUNTIME_LIST_LINE.match(wording)
            if match:
                for target in (part.strip() for part in match.group("targets").split(",")):
                    if target:
                        actions.append(_action("flatpak_runtime", target, "dry-run", False, wording))
                continue
    return actions


def _summarize(stdout: str, actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if actions is None:
        actions = _parse_actions(stdout)
    cleanup_kinds = {"package", "orphan", "leftover", "appimage", "flatpak_runtime", "trash_empty"}
    removed = sum(
        1 for action in actions if action["applied"] and action.get("kind") in cleanup_kinds
    )
    restored = sum(
        1
        for action in actions
        if action["applied"]
        and (
            action.get("kind") == "recovery"
            or (action.get("kind") == "trash_restore" and action.get("action") == "restored")
        )
    )
    created = sum(
        1
        for action in actions
        if action["applied"] and action.get("kind") == "snapshot" and action.get("action") == "created"
    )
    candidates = sum(
        1
        for action in actions
        if action.get("action") == "dry-run" and action.get("kind") in cleanup_kinds
    )
    would_restore = sum(
        1
        for action in actions
        if action.get("action") == "dry-run"
        and (action.get("kind") in ("recovery", "trash_restore"))
    )
    would_create = sum(
        1
        for action in actions
        if action.get("action") == "dry-run" and action.get("kind") == "snapshot"
    )
    freed = _FREED_LINE.search(stdout)
    estimated = _ESTIMATED_LINE.search(stdout)
    return {
        "removed": removed,
        "restored": restored,
        "created": created,
        "would_remove": candidates,
        "would_restore": would_restore,
        "would_create": would_create,
        "space_saved": freed.group(1) if freed else "",
        "space_estimated": estimated.group(1) if estimated else "",
    }


def _record(report: dict[str, Any]) -> None:
    with _RUNS_LOCK:
        _RUNS.append(report)


def recent_runs(limit: int = DEFAULT_LOG_LIMIT) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), LOG_HISTORY))
    with _RUNS_LOCK:
        return list(_RUNS)[-limit:]


def _allow_destructive() -> bool:
    try:
        return bool(config.gui_settings().get("mcp_allow_destructive", False))
    except Exception:
        return False


def run_task(task: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    argv, dry_run = build_command(task, payload)
    if not dry_run and not _allow_destructive():
        raise TaskError("destructive tasks require mcp_allow_destructive to be enabled")
    if not _RUN_LOCK.acquire(blocking=False):
        raise TaskError("another task is already running")
    started = time.monotonic()
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        try:
            # Serialize against in-process privileged() blocks and strip
            # SUDO_ASKPASS so the child cannot reuse a parent's sudo askpass.
            # Prefer pkexec so real destructive tasks can authenticate through
            # the desktop polkit agent without a terminal or askpass helper.
            env = child_env()
            env[ELEVATION_ENV] = "pkexec"
            with _PRIVILEGE_LOCK:
                cp = subprocess.run(
                    argv,
                    cwd=str(PROJECT_ROOT),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=RUN_TIMEOUT,
                    env=env,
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

    actions = _run_actions(task, payload or {}, stdout, stderr, returncode, dry_run)
    summary = _summarize(stdout, actions)
    report = {
        "id": uuid.uuid4().hex,
        "task": task,
        "started_at": stamp,
        "duration": round(time.monotonic() - started, 3),
        "dry_run": dry_run,
        "returncode": returncode,
        "ok": returncode == 0,
        "command": argv,
        "actions": actions,
        **summary,
        "stdout": _trim(stdout),
        "stderr": _trim(stderr),
    }
    parsed = _json_output(stdout)
    if task in ("list_trash", "list_recovery", "list_snapshots") and isinstance(parsed, list):
        report["entries"] = parsed
    elif task == "snapshot_status" and isinstance(parsed, dict):
        report["status"] = parsed
    elif task == "recover" and isinstance(parsed, list):
        report["results"] = parsed
    _record(report)
    logger.info("task=%s rc=%s dry_run=%s removed=%s", task, returncode, dry_run, summary["removed"])
    return report


def _task_input_schema(task: str) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    if task == "scan_leftovers":
        properties.update(
            {
                "deep": {"type": "boolean", "default": False, "description": "Search home directories more deeply."},
                "user_only": {"type": "boolean", "default": False, "description": "Limit to user roots."},
            }
        )
    elif task == "purge_leftovers":
        properties.update(
            {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_NAMES,
                    "description": "Package names whose leftovers should be purged.",
                },
                "deep": {"type": "boolean", "default": False, "description": "Search home directories more deeply."},
                "user_only": {"type": "boolean", "default": False, "description": "Limit to user roots."},
                "trash": {"type": "boolean", "default": True, "description": "Move leftovers to trash instead of deleting permanently."},
            }
        )
        required.append("names")
    elif task == "purge_appimage":
        properties.update(
            {
                "name": {"type": "string", "description": "AppImage file name or validated basename."},
                "deep": {"type": "boolean", "default": False, "description": "Search home directories more deeply."},
                "trash": {"type": "boolean", "default": True, "description": "Move the AppImage to trash instead of deleting permanently."},
            }
        )
        required.append("name")
    elif task == "remove_packages":
        properties.update(
            {
                "packages": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_NAMES,
                    "description": "Package names to uninstall.",
                },
                "deep": {"type": "boolean", "default": False, "description": "Search home directories more deeply."},
                "user_only": {"type": "boolean", "default": False, "description": "Limit to user roots."},
                "trash": {"type": "boolean", "default": True, "description": "Move leftovers to trash instead of deleting permanently."},
            }
        )
        required.append("packages")
    elif task == "restore_trash":
        properties.update(
            {
                "path": {"type": "string", "description": "Original path of the trashed or quarantined entry."},
                "replace": {"type": "boolean", "default": False, "description": "Allow overwriting an existing live path."},
            }
        )
        required.append("path")
    elif task == "empty_trash":
        properties["replace"] = {
            "type": "boolean",
            "default": False,
            "description": "Force removal of read-only trash entries.",
        }
    elif task == "list_recovery":
        properties["limit"] = {
            "type": "integer",
            "minimum": 1,
            "maximum": 500,
            "default": 10,
            "description": "Maximum number of deletion journal entries.",
        }
    elif task == "recover":
        properties.update(
            {
                "operation": {"type": "string", "description": "Deletion journal operation id to restore."},
                "last": {
                    "type": "boolean",
                    "default": True,
                    "description": "Restore the newest operation when operation is omitted.",
                },
                "snapshot_id": {
                    "type": "string",
                    "description": "Optional snapshot override (id or snapper config:id).",
                },
                "replace": {"type": "boolean", "default": False, "description": "Overwrite an existing live path."},
                "merge": {"type": "boolean", "default": False, "description": "Merge directories instead of exact restore."},
                "restore_system_paths": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow restoring system paths (default user paths only).",
                },
            }
        )
    elif task in ("list_snapshots", "snapshot_status"):
        properties["manager"] = {
            "type": "string",
            "enum": ["timeshift", "snapper"],
            "description": "Limit to one snapshot manager instead of all available managers.",
        }
    elif task == "create_snapshot":
        properties.update(
            {
                "package": {
                    "type": "string",
                    "default": "manual",
                    "description": "Short label stored in the snapshot comment.",
                },
                "manager": {
                    "type": "string",
                    "enum": ["timeshift", "snapper"],
                    "description": "Snapshot manager; defaults to the configured manager.",
                },
            }
        )
    properties["dry_run"] = {
        "type": "boolean",
        "default": True,
        "description": "When true (default), print actions without changing files, packages, or system state.",
    }
    properties["yes"] = {
        "type": "boolean",
        "default": False,
        "description": "Must be true together with dry_run=false for a real destructive or system-changing run.",
    }
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _settings_value_schema(key: str, default: Any) -> dict[str, Any]:
    if key in SETTINGS_ENUMS and key not in PROTECTED_SETTINGS_KEYS:
        return {"type": "string", "enum": list(SETTINGS_ENUMS[key]), "default": default}
    if key == "text_scale":
        return {"type": ["string", "integer"], "default": default}
    if isinstance(default, bool):
        return {"type": "boolean", "default": default}
    if isinstance(default, int):
        return {"type": "integer", "default": default}
    if isinstance(default, list):
        return {"type": "array", "items": {"type": "string"}, "default": default}
    return {"type": "string", "default": default}


def _settings_input_schema(tool: str) -> dict[str, Any]:
    if tool == "get_settings":
        return {"type": "object", "properties": {}, "additionalProperties": False}
    properties: dict[str, Any] = {
        "settings": {
            "type": "object",
            "description": (
                "Canonical flat GUI setting keys to change. mcp_allow_destructive and "
                "secret-like fields are rejected."
            ),
            "properties": {
                key: _settings_value_schema(key, default)
                for key, default in config.DEFAULT_GUI_SETTINGS.items()
                if key not in PROTECTED_SETTINGS_KEYS
            },
            "additionalProperties": False,
        },
        "dry_run": {
            "type": "boolean",
            "default": True,
            "description": "When true (default), validate and report changes without saving config.",
        },
        "yes": {
            "type": "boolean",
            "default": False,
            "description": "Must be true together with dry_run=false for a real config write.",
        },
    }
    return {
        "type": "object",
        "properties": properties,
        "required": ["settings"],
        "additionalProperties": False,
    }


def _tool_definitions() -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = [
        {
            "name": "list_tasks",
            "description": "List whitelisted Package Purger tasks with their parameters and safety metadata.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "get_logs",
            "description": "Return recent in-memory task runs from this MCP server process.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": LOG_HISTORY,
                        "default": DEFAULT_LOG_LIMIT,
                        "description": "Maximum number of recent runs to return.",
                    }
                },
                "additionalProperties": False,
            },
        },
    ]
    for task_id, meta in TASKS.items():
        suffix = (
            " Read-only."
            if meta.get("read_only")
            else " Real runs require dry_run=false, yes=true, and explicit permission in Settings."
        )
        if task_id != "scan_leftovers":
            suffix += (
                " Returned `actions` list each item with the app wording in `wording`;"
                " share those wordings with the user and do not claim unapplied actions occurred."
            )
        tools.append(
            {
                "name": task_id,
                "description": f"{meta['description']}{suffix}",
                "inputSchema": _task_input_schema(task_id),
            }
        )
    for tool_id, meta in SETTINGS_TOOLS.items():
        suffix = (
            " Read-only; secrets are omitted."
            if meta.get("read_only")
            else (
                " Real writes require dry_run=false, yes=true, and explicit permission in Settings."
                " The mcp_allow_destructive setting cannot be changed through MCP."
                " Returned `actions` report each previewed or applied setting change."
            )
        )
        tools.append(
            {
                "name": tool_id,
                "description": f"{meta['description']}{suffix}",
                "inputSchema": _settings_input_schema(tool_id),
            }
        )
    return tools


def _tool_names() -> set[str]:
    return {"list_tasks", "get_logs", *TASKS, *SETTINGS_TOOLS}


def _json_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _tool_result(structured: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": _json_text(structured)}],
        "structuredContent": structured,
        "isError": bool(is_error),
    }


def _tool_error(message: str, *, task: str | None = None) -> dict[str, Any]:
    structured: dict[str, Any] = {"ok": False, "error": message}
    if task is not None:
        structured["task"] = task
    return _tool_result(structured, is_error=True)


def _reject_unknown_arguments(arguments: dict[str, Any], schema: dict[str, Any]) -> None:
    allowed = set((schema.get("properties") or {}).keys())
    unknown = sorted(key for key in arguments if key not in allowed)
    if unknown:
        raise TaskError(f"unknown argument(s): {', '.join(unknown)}")


_SECRET_WORDS = ("password", "secret", "token", "password_hash")
_SETTINGS_INT_RANGES = {
    "window_width": (640, 4096),
    "window_height": (480, 4096),
    "max_results": (20, 2000),
    "max_depth": (1, 10),
    "journal_retention": (50, 1000),
    "trash_auto_empty_days": (0, 36500),
}


def _reject_secret_keys(value: Any, path: str = "settings") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if any(word in str(key).lower() for word in _SECRET_WORDS):
                raise TaskError(f"secret fields are not allowed in {path}: {key}")
            _reject_secret_keys(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_secret_keys(item, f"{path}[{index}]")


def _public_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    current = config.gui_settings() if settings is None else settings
    return {
        key: current.get(key, default)
        for key, default in config.DEFAULT_GUI_SETTINGS.items()
        if not any(word in key.lower() for word in _SECRET_WORDS) and key in current
    }


def _writable_settings_keys() -> list[str]:
    return sorted(
        key
        for key in config.DEFAULT_GUI_SETTINGS
        if key not in PROTECTED_SETTINGS_KEYS
        and not any(word in key.lower() for word in _SECRET_WORDS)
    )


def _validate_settings_values(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        raise TaskError("'settings' must be a non-empty object")
    _reject_secret_keys(raw)
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise TaskError("setting keys must be strings")
        if key in PROTECTED_SETTINGS_KEYS:
            raise TaskError(
                f"{key!r} cannot be changed through MCP; use Settings -> Agent Integration"
            )
        if key not in config.DEFAULT_GUI_SETTINGS:
            raise TaskError(f"unknown or non-writable setting: {key!r}")
        default = config.DEFAULT_GUI_SETTINGS[key]
        if key == "extra_protected_paths":
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise TaskError("'extra_protected_paths' must be an array of strings")
        elif key == "text_scale":
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise TaskError("'text_scale' must be 'system' or an integer percent")
            if isinstance(value, int) and not 100 <= value <= 150:
                raise TaskError("'text_scale' must be between 100 and 150")
            if isinstance(value, str) and value.strip().lower() != "system":
                raise TaskError("'text_scale' must be 'system' or an integer percent")
        elif key in SETTINGS_ENUMS:
            if value not in SETTINGS_ENUMS[key]:
                raise TaskError(f"{key!r} must be one of: {', '.join(map(str, SETTINGS_ENUMS[key]))}")
        elif key == "language":
            if not isinstance(value, str) or not value.strip():
                raise TaskError("'language' must be a language code or 'auto'")
            from . import i18n

            allowed = {"auto", "system"} | {lang.code for lang in i18n.available_languages()}
            allowed |= set(i18n.LANGUAGE_NAMES)
            if value.strip() not in allowed:
                raise TaskError(f"unsupported language: {value!r}")
        elif isinstance(default, bool):
            if not isinstance(value, bool):
                raise TaskError(f"{key!r} must be true or false")
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TaskError(f"{key!r} must be an integer")
            lo, hi = _SETTINGS_INT_RANGES.get(key, (None, None))
            if lo is not None and hi is not None and (value < lo or value > hi):
                raise TaskError(f"{key!r} must be between {lo} and {hi}")
        elif isinstance(default, list):
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise TaskError(f"{key!r} must be an array of strings")
        else:
            if not isinstance(value, str):
                raise TaskError(f"{key!r} must be a string")
        cleaned[key] = value.strip() if isinstance(value, str) and key == "language" else value
    return cleaned


def _get_settings_result() -> dict[str, Any]:
    return {
        "ok": True,
        "settings": _public_settings(),
        "writable_keys": _writable_settings_keys(),
        "protected_keys": sorted(PROTECTED_SETTINGS_KEYS),
        "config_path": str(config.config_path()),
    }


def _update_settings(args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_arguments(args, _settings_input_schema("update_settings"))
    changes_in = _validate_settings_values(args.get("settings"))
    dry_run = _bool(args, "dry_run", True)
    _requires_yes(args, dry_run)
    if not dry_run and not _allow_destructive():
        raise TaskError("destructive tasks require mcp_allow_destructive to be enabled")
    if not _RUN_LOCK.acquire(blocking=False):
        raise TaskError("another task is already running")
    started = time.monotonic()
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        before = _public_settings()
        proposed = config._clamp_gui_settings({**before, **changes_in})
        if dry_run:
            after_settings = proposed
        else:
            after_settings = _public_settings(config.save_gui_settings(changes_in))
    finally:
        _RUN_LOCK.release()
    changes: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    for key, requested_value in changes_in.items():
        before_value = before.get(key)
        after_value = after_settings.get(key, requested_value)
        if before_value == after_value:
            status = "unchanged"
            wording = f"setting unchanged: {key}={before_value!r}"
            applied = False
        elif dry_run:
            status = "dry-run"
            wording = f"would set {key}: {before_value!r} -> {after_value!r}"
            applied = False
        else:
            status = "updated"
            wording = f"set {key}: {before_value!r} -> {after_value!r}"
            applied = True
        if before_value != after_value:
            changes.append({"key": key, "before": before_value, "after": after_value})
        actions.append(_action("setting", key, status, applied, wording))
    report = {
        "id": uuid.uuid4().hex,
        "task": "update_settings",
        "started_at": stamp,
        "duration": round(time.monotonic() - started, 3),
        "dry_run": dry_run,
        "returncode": 0,
        "ok": True,
        "command": ["config", "update_settings"],
        "actions": actions,
        "changes": changes,
        "settings": after_settings,
        "stdout": "",
        "stderr": "",
    }
    _record(report)
    logger.info(
        "task=update_settings dry_run=%s changed=%s", dry_run, len(changes)
    )
    return report


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute one MCP tool and return an MCP ``tools/call`` result."""
    args = arguments if arguments is not None else {}
    if not isinstance(args, dict):
        return _tool_error("arguments must be a JSON object")

    if name == "list_tasks":
        if args:
            return _tool_error("list_tasks accepts no arguments")
        return _tool_result({"tasks": list_tasks()})

    if name == "get_logs":
        if set(args) - {"limit"}:
            return _tool_error("get_logs accepts only the limit argument")
        raw_limit = args.get("limit", DEFAULT_LOG_LIMIT)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
            return _tool_error("'limit' must be an integer")
        limit = max(1, min(raw_limit, LOG_HISTORY))
        return _tool_result({"runs": recent_runs(limit)})

    if name == "get_settings":
        if args:
            return _tool_error("get_settings accepts no arguments")
        return _tool_result(_get_settings_result())

    if name == "update_settings":
        try:
            return _tool_result(_update_settings(args), is_error=False)
        except TaskError as exc:
            return _tool_error(str(exc), task=name)

    task = TASKS.get(name)
    if task is None:
        return _tool_error(f"unknown tool: {name}")
    schema = _task_input_schema(name)
    try:
        _reject_unknown_arguments(args, schema)
        report = run_task(name, args)
    except TaskError as exc:
        return _tool_error(str(exc), task=name)
    except Exception as exc:  # pragma: no cover - defensive server boundary
        logger.exception("tool %s failed", name)
        return _tool_error(f"internal error: {exc}", task=name)
    return _tool_result(report, is_error=not bool(report.get("ok")))


def _initialize_result(params: Any) -> dict[str, Any]:
    requested = params.get("protocolVersion") if isinstance(params, dict) else None
    negotiated = requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
    return {
        "protocolVersion": negotiated,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": SERVER_NAME, "version": __version__},
        "instructions": (
            "Local stdio server for Package Purger cleanup, trash/recovery, snapshot, and "
            "settings tools. Tools default to dry-run. Real destructive or system-changing "
            "runs require dry_run=false, yes=true, and the 'Allow destructive MCP tasks' "
            "setting enabled in the GUI configuration. MCP cannot change mcp_allow_destructive. "
            "Each result includes `actions` where applicable: every removed, deleted, trashed, "
            "restored, failed, or dry-run item with Package Purger wording in `wording` and an "
            "`applied` flag. Report those wordings to the user; never claim an unapplied action "
            "happened."
        ),
    }


def _error_response(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result_response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def handle_message(message: Any) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message and return a response or ``None``."""
    if not isinstance(message, dict):
        return _error_response(None, _ERROR_INVALID_REQUEST, "Invalid Request")
    has_id = "id" in message
    request_id = message.get("id")
    if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        if not has_id:
            return None
        return _error_response(request_id, _ERROR_INVALID_REQUEST, "Invalid Request")
    method = message["method"]
    if not has_id:
        # Notifications never receive a response; initialized is the only one
        # this server defines, and unknown notifications are ignored.
        logger.debug("notification method=%s", method)
        return None
    params = message.get("params")
    try:
        if method == "initialize":
            return _result_response(request_id, _initialize_result(params))
        if method == "ping":
            return _result_response(request_id, {})
        if method == "tools/list":
            return _result_response(request_id, {"tools": _tool_definitions()})
        if method == "tools/call":
            if not isinstance(params, dict):
                return _error_response(request_id, _ERROR_INVALID_PARAMS, "params must be an object")
            name = params.get("name")
            if not isinstance(name, str):
                return _error_response(request_id, _ERROR_INVALID_PARAMS, "tool name must be a string")
            if name not in _tool_names():
                return _error_response(request_id, _ERROR_INVALID_PARAMS, f"unknown tool: {name}")
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict):
                return _error_response(request_id, _ERROR_INVALID_PARAMS, "arguments must be an object")
            return _result_response(request_id, call_tool(name, arguments))
        return _error_response(request_id, _ERROR_METHOD_NOT_FOUND, f"Method not found: {method}")
    except Exception as exc:  # pragma: no cover - defensive server boundary
        logger.exception("request method=%s failed", method)
        return _error_response(request_id, _ERROR_INTERNAL, f"Internal error: {exc}")


def _write_response(stdout: TextIO, response: dict[str, Any]) -> None:
    stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
    stdout.flush()


def _read_request_line(source: TextIO) -> tuple[str, bool]:
    """Read one bounded line, draining an oversized line safely.

    Returns ``(line, too_large)``. An empty line on EOF returns ``("", False)``.
    """
    line = source.readline(MAX_REQUEST_BYTES + 1)
    if line == "":
        return "", False
    try:
        size = len(line.encode("utf-8", errors="replace"))
    except Exception:
        size = MAX_REQUEST_BYTES + 1
    too_large = size > MAX_REQUEST_BYTES
    if too_large and not line.endswith("\n"):
        # Drain the rest of the oversized line without buffering it so the
        # next request starts on a clean line boundary.
        while True:
            chunk = source.readline(MAX_REQUEST_BYTES + 1)
            if chunk == "" or chunk.endswith("\n"):
                break
    return line, too_large


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Process newline-delimited JSON-RPC messages until EOF."""
    source = stdin if stdin is not None else sys.stdin
    sink = stdout if stdout is not None else sys.stdout
    while True:
        try:
            line, too_large = _read_request_line(source)
        except KeyboardInterrupt:
            break
        if line == "":
            break
        if too_large:
            _write_response(sink, _error_response(None, _ERROR_INVALID_REQUEST, "Request too large"))
            continue
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except (ValueError, TypeError):
            _write_response(sink, _error_response(None, _ERROR_PARSE, "Parse error"))
            continue
        response = handle_message(message)
        if response is not None:
            _write_response(sink, response)
    return 0


def _configure_logging() -> None:
    if logger.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s [%(name)s] %(message)s"))
    handler.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _handle_sigterm(signum: int, frame: Any) -> None:
    del signum, frame
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    """Console entry point for the standalone stdio MCP server."""
    del argv
    _configure_logging()
    previous_sigterm = None
    try:
        previous_sigterm = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except (ValueError, OSError):
        previous_sigterm = None
    logger.info("starting stdio MCP server version=%s", __version__)
    try:
        return serve()
    except KeyboardInterrupt:
        return 0
    finally:
        if previous_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, previous_sigterm)
            except (ValueError, OSError):
                pass
        logger.info("stopped stdio MCP server")


if __name__ == "__main__":
    raise SystemExit(main())
