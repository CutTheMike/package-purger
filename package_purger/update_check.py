"""GitHub Releases update checking, verification, and install planning.

Standard library only (no GTK). Every network error is mapped to a result
object so GUI and CLI callers never have to catch transport exceptions.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .log_setup import get_logger
from .paths import invoking_home

REPO = "CutTheMike/package-purger"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
MAINTAINER_FPR = "D573AAFE35E8FB9F8C8A204AF205ECAFAF030951"
USER_AGENT = f"package-purger/{__version__}"

MAX_RESPONSE_BYTES = 512 * 1024
SUMS_ASSET_NAME = "SHA256SUMS"
SIG_ASSET_NAME = "SHA256SUMS.sig"
CACHE_TTL_SECONDS = 24 * 60 * 60
FAILURE_TTL_SECONDS = 60 * 60
DOWNLOAD_TIMEOUT = 30
DOWNLOAD_CHUNK = 64 * 1024
DEFAULT_TIMEOUT = 8

_FEDORA_IDS = {
    "fedora",
    "rhel",
    "centos",
    "rocky",
    "almalinux",
    "alma",
    "ol",
    "oracle",
    "amzn",
    "amazon",
    "nobara",
    "ultramarine",
    "qubes",
}
_SUSE_IDS = {"opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles", "suse", "sled"}
_ARCH_IDS = {
    "arch",
    "archlinux",
    "manjaro",
    "endeavouros",
    "cachyos",
    "garuda",
    "artix",
    "archcraft",
    "archlabs",
    "arcolinux",
    "blackarch",
}
_DEBIAN_IDS = {
    "debian",
    "ubuntu",
    "linuxmint",
    "mint",
    "pop",
    "elementary",
    "kali",
    "raspbian",
    "zorin",
    "deepin",
    "mx",
    "devuan",
    "pureos",
    "neon",
    "peppermint",
    "bodhi",
    "lxle",
    "sparky",
    "antix",
    "parrot",
}
_ALPINE_IDS = {"alpine"}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-._]?([0-9A-Za-z][0-9A-Za-z.\-]*))?$")
_INVALID_VERSION: tuple[int, int, int, int, str] = (-1, -1, -1, -1, "")
_REAL_URLOPEN = urllib.request.urlopen


@dataclass
class Asset:
    name: str
    url: str
    size: int = 0

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


@dataclass
class ReleaseInfo:
    version: str
    tag: str
    html_url: str
    published_at: str = ""
    notes: str = ""
    assets: list[Asset] = field(default_factory=list)
    prerelease: bool = False
    draft: bool = False

    def __post_init__(self) -> None:
        normalized: list[Asset] = []
        for item in self.assets or []:
            if isinstance(item, Asset):
                normalized.append(item)
            elif isinstance(item, dict):
                normalized.append(
                    Asset(
                        name=str(item.get("name") or ""),
                        url=str(item.get("url") or ""),
                        size=_safe_int(item.get("size"), 0),
                    )
                )
            elif item is not None:
                normalized.append(
                    Asset(
                        name=str(getattr(item, "name", "") or ""),
                        url=str(getattr(item, "url", "") or ""),
                        size=_safe_int(getattr(item, "size", 0), 0),
                    )
                )
        self.assets = normalized

    def asset_named(self, name: str) -> Asset | None:
        for asset in self.assets:
            if asset.name == name:
                return asset
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "tag": self.tag,
            "html_url": self.html_url,
            "published_at": self.published_at,
            "notes": self.notes,
            "assets": [{"name": a.name, "url": a.url, "size": a.size} for a in self.assets],
            "prerelease": self.prerelease,
            "draft": self.draft,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReleaseInfo":
        assets = []
        for item in data.get("assets") or []:
            if not isinstance(item, dict):
                continue
            assets.append(
                Asset(
                    name=str(item.get("name") or ""),
                    url=str(item.get("url") or ""),
                    size=_safe_int(item.get("size"), 0),
                )
            )
        return cls(
            version=str(data.get("version") or ""),
            tag=str(data.get("tag") or ""),
            html_url=str(data.get("html_url") or ""),
            published_at=str(data.get("published_at") or ""),
            notes=str(data.get("notes") or ""),
            assets=assets,
            prerelease=bool(data.get("prerelease", False)),
            draft=bool(data.get("draft", False)),
        )


@dataclass
class FetchResult:
    ok: bool
    status: str  # "ok", "not_modified", "error", "ignored"
    release: ReleaseInfo | None = None
    etag: str | None = None
    error: str | None = None
    message: str = ""
    status_code: int | None = None

    @property
    def not_modified(self) -> bool:
        return self.status == "not_modified"


@dataclass
class BytesFetchResult:
    ok: bool
    status: str
    data: bytes = b""
    error: str | None = None
    message: str = ""
    status_code: int | None = None
    etag: str | None = None


@dataclass
class CheckResult:
    ok: bool
    current: str
    latest: str = ""
    available: bool = False
    release: ReleaseInfo | None = None
    asset: Asset | None = None
    method: dict[str, Any] = field(default_factory=lambda: {"method": "Unknown", "detail": None})
    error: str | None = None
    from_cache: bool = False
    checked_at: str = ""
    message: str = ""

    @property
    def url(self) -> str:
        if self.release is not None and self.release.html_url:
            return self.release.html_url
        return ""


@dataclass
class VerifyResult:
    ok: bool
    sha256: str = ""
    expected: str | None = None
    signature: str = "unavailable"  # "verified" | "unavailable" | "failed"
    error: str | None = None
    message: str = ""


@dataclass
class DownloadResult:
    ok: bool
    path: Path | None = None
    error: str | None = None
    message: str = ""
    size: int = 0
    verification: VerifyResult | None = None


@dataclass
class UpdatePlan:
    kind: str  # "self_replace", "command", "manual"
    method: str
    command: list[str] | None = None
    target: Path | None = None
    writable: bool = False
    hint: str = ""
    asset: Asset | None = None
    reason: str | None = None
    note: str = ""


@dataclass
class ReplaceResult:
    ok: bool
    target: Path | None = None
    backup: Path | None = None
    error: str | None = None
    message: str = ""


# ---------------------------------------------------------------------------
# Version handling
# ---------------------------------------------------------------------------


def parse_version(text: Any) -> tuple[int, int, int, int, str]:
    """Parse ``X.Y.Z[-prerelease]`` into a comparable tuple.

    The fourth element is ``1`` for a final release and ``0`` for a
    prerelease, so a prerelease sorts before its release. Non-version tags
    return an invalid sentinel tuple.
    """
    if not isinstance(text, str):
        return _INVALID_VERSION
    raw = text.strip()
    if not raw:
        return _INVALID_VERSION
    if raw[:1] in ("v", "V"):
        raw = raw[1:]
    if not raw:
        return _INVALID_VERSION
    # Build metadata does not affect version precedence.
    if "+" in raw:
        raw = raw.split("+", 1)[0]
    match = _VERSION_RE.match(raw)
    if match is None:
        return _INVALID_VERSION
    major, minor, patch = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    prerelease = (match.group(4) or "").strip().lower()
    return (major, minor, patch, 0 if prerelease else 1, prerelease)


def _valid_version(parsed: tuple[int, int, int, int, str]) -> bool:
    return parsed[3] >= 0 and parsed[0] >= 0


def is_prerelease(text: Any) -> bool:
    parsed = parse_version(text)
    return _valid_version(parsed) and parsed[3] == 0


def is_newer(current: Any, latest: Any) -> bool:
    cur = parse_version(current)
    new = parse_version(latest)
    if not _valid_version(cur) or not _valid_version(new):
        return False
    return new > cur


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _now(now: datetime | None = None) -> datetime:
    if now is not None:
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def _iso(now: datetime | None = None) -> str:
    return _now(now).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _network_disabled(opener: Any, open_fn: Any = None) -> bool:
    if opener is not None:
        return False
    if open_fn is not None and open_fn is not _REAL_URLOPEN:
        # A test (or embedding caller) supplied a replacement transport.
        return False
    if urllib.request.urlopen is not _REAL_URLOPEN:
        return False
    return os.environ.get("PACKAGE_PURGER_NO_NETWORK", "").strip().lower() in ("1", "true", "yes", "on")


def _https_url(url: Any) -> bool:
    try:
        parsed = urllib.parse.urlparse(str(url))
        return parsed.scheme.lower() == "https" and bool(parsed.netloc)
    except Exception:
        return False


def _response_status(resp: Any) -> int | None:
    for attr in ("status", "code"):
        value = getattr(resp, attr, None)
        if isinstance(value, (int, str)) and not isinstance(value, bool):
            return _safe_int(value, 0) or None
    getcode = getattr(resp, "getcode", None)
    if callable(getcode):
        try:
            value = getcode()
            if isinstance(value, (int, str)) and not isinstance(value, bool):
                return _safe_int(value, 0) or None
        except Exception:
            return None
    return None


def _response_url(resp: Any, fallback: str) -> str:
    geturl = getattr(resp, "geturl", None)
    if callable(geturl):
        try:
            value = geturl()
            if isinstance(value, str) and value:
                return value
        except Exception:
            pass
    url = getattr(resp, "url", None)
    if isinstance(url, str) and url:
        return url
    return fallback


def _header(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    try:
        getter = getattr(headers, "get", None)
        if callable(getter):
            value = getter(name)
            if isinstance(value, bytes):
                return value.decode("latin-1", errors="replace")
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                return str(value)
    except Exception:
        pass
    try:
        for key, value in headers.items():
            if str(key).lower() == name.lower():
                if isinstance(value, bytes):
                    return value.decode("latin-1", errors="replace")
                if isinstance(value, (str, int)) and not isinstance(value, bool):
                    return str(value)
    except Exception:
        pass
    return None


def _close_response(resp: Any) -> None:
    close = getattr(resp, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


class _FetchError(Exception):
    def __init__(self, error: str, message: str = "", status_code: int | None = None):
        super().__init__(message or error)
        self.error = error
        self.message = message or error
        self.status_code = status_code


def _http_error_result(exc: urllib.error.HTTPError) -> FetchResult:
    code = _safe_int(getattr(exc, "code", 0), 0)
    headers = getattr(exc, "headers", None)
    remaining = _header(headers, "X-RateLimit-Remaining")
    message = f"HTTP {code}"
    if code == 404:
        return FetchResult(False, "error", error="not_found", message="Release not found (HTTP 404)", status_code=code)
    if code == 403 and (remaining in (None, "0") or _header(headers, "Retry-After") is not None):
        return FetchResult(False, "error", error="rate_limit", message="GitHub API rate limit exceeded", status_code=code)
    if code == 429:
        return FetchResult(False, "error", error="rate_limit", message="GitHub API rate limit exceeded", status_code=code)
    if code == 403:
        return FetchResult(False, "error", error="http_error", message="GitHub API request forbidden (HTTP 403)", status_code=code)
    return FetchResult(False, "error", error="http_error", message=message, status_code=code)


def _open_request(
    url: str,
    headers: dict[str, str],
    *,
    timeout: float,
    opener: Callable[..., Any] | None,
    max_bytes: int,
) -> BytesFetchResult:
    if not _https_url(url):
        return BytesFetchResult(False, "error", error="insecure_url", message="Only HTTPS URLs are allowed")
    open_fn = opener if opener is not None else urllib.request.urlopen
    if _network_disabled(opener, open_fn):
        return BytesFetchResult(False, "error", error="network_disabled", message="Network access disabled")
    try:
        request = urllib.request.Request(url, headers=headers, method="GET")
    except Exception as exc:
        return BytesFetchResult(False, "error", error="network", message=str(exc))
    try:
        response = open_fn(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if _safe_int(getattr(exc, "code", 0), 0) == 304:
            return BytesFetchResult(
                True,
                "not_modified",
                status_code=304,
                etag=_header(getattr(exc, "headers", None), "ETag"),
            )
        result = _http_error_result(exc)
        return BytesFetchResult(
            False,
            "error",
            error=result.error,
            message=result.message,
            status_code=result.status_code,
        )
    except (TimeoutError, socket.timeout):
        return BytesFetchResult(False, "error", error="timeout", message="Request timed out")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return BytesFetchResult(False, "error", error="timeout", message="Request timed out")
        return BytesFetchResult(False, "error", error="network", message=str(reason or exc))
    except (OSError, ValueError) as exc:
        message = str(exc)
        if "timeout" in message.lower() or "timed out" in message.lower():
            return BytesFetchResult(False, "error", error="timeout", message=message)
        return BytesFetchResult(False, "error", error="network", message=message)
    try:
        final_url = _response_url(response, url)
        if not _https_url(final_url):
            return BytesFetchResult(False, "error", error="insecure_redirect", message="Redirect to non-HTTPS URL rejected")
        status = _response_status(response)
        headers_obj = getattr(response, "headers", None)
        etag_value = _header(headers_obj, "ETag")
        if status == 304:
            return BytesFetchResult(True, "not_modified", status_code=304, etag=etag_value)
        if status is not None and status != 200:
            return BytesFetchResult(False, "error", error="http_error", message=f"HTTP {status}", status_code=status)
        content_length = _header(headers_obj, "Content-Length")
        if content_length is not None and _safe_int(content_length, 0) > max_bytes:
            return BytesFetchResult(False, "error", error="too_large", message="Response is too large")
        data = response.read(max_bytes + 1)
        if data is None:
            data = b""
        if isinstance(data, str):
            data = data.encode("utf-8")
        if len(data) > max_bytes:
            return BytesFetchResult(False, "error", error="too_large", message="Response is too large")
        return BytesFetchResult(True, "ok", data=bytes(data), status_code=status or 200, etag=etag_value)
    except (TimeoutError, socket.timeout):
        return BytesFetchResult(False, "error", error="timeout", message="Request timed out")
    except (OSError, ValueError) as exc:
        message = str(exc)
        if "timeout" in message.lower() or "timed out" in message.lower():
            return BytesFetchResult(False, "error", error="timeout", message=message)
        return BytesFetchResult(False, "error", error="network", message=message)
    finally:
        _close_response(response)


# ---------------------------------------------------------------------------
# GitHub release fetch
# ---------------------------------------------------------------------------


def _release_from_payload(payload: Any) -> ReleaseInfo:
    if not isinstance(payload, dict):
        raise ValueError("release payload is not an object")
    tag = payload.get("tag_name")
    if not isinstance(tag, str) or not tag.strip():
        raise ValueError("release payload missing tag_name")
    tag = tag.strip()
    version = tag[1:] if tag[:1] in ("v", "V") else tag
    html_url = payload.get("html_url")
    if not isinstance(html_url, str) or not html_url:
        html_url = f"https://github.com/{REPO}/releases/tag/{urllib.parse.quote(tag)}"
    assets: list[Asset] = []
    raw_assets = payload.get("assets")
    if isinstance(raw_assets, list):
        for item in raw_assets:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            url = item.get("browser_download_url") or item.get("url")
            if not isinstance(name, str) or not isinstance(url, str):
                continue
            assets.append(Asset(name=name, url=url, size=_safe_int(item.get("size"), 0)))
    notes = payload.get("body")
    return ReleaseInfo(
        version=version,
        tag=tag,
        html_url=html_url,
        published_at=str(payload.get("published_at") or ""),
        notes=notes if isinstance(notes, str) else "",
        assets=assets,
        prerelease=bool(payload.get("prerelease", False)),
        draft=bool(payload.get("draft", False)),
    )


def fetch_latest_release(
    *, timeout: float = DEFAULT_TIMEOUT, etag: str | None = None, opener: Any = None
) -> FetchResult:
    """Fetch the latest GitHub release; never raises to callers."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    if etag:
        headers["If-None-Match"] = str(etag)
    result = _open_request(
        LATEST_URL,
        headers,
        timeout=timeout,
        opener=opener,
        max_bytes=MAX_RESPONSE_BYTES,
    )
    if result.status == "not_modified":
        return FetchResult(True, "not_modified", etag=result.etag or etag, status_code=304)
    if not result.ok:
        return FetchResult(
            False,
            "error",
            error=result.error,
            message=result.message,
            status_code=result.status_code,
        )
    try:
        payload = json.loads(result.data.decode("utf-8"))
        release = _release_from_payload(payload)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return FetchResult(False, "error", error="malformed", message=f"Malformed release JSON: {exc}", status_code=200)
    if release.draft:
        return FetchResult(False, "ignored", release=None, error="draft", message="Draft release ignored")
    if release.prerelease and not is_prerelease(__version__):
        return FetchResult(
            False,
            "ignored",
            release=None,
            error="prerelease",
            message="Prerelease ignored for stable builds",
        )
    return FetchResult(
        True,
        "ok",
        release=release,
        etag=result.etag,
        status_code=200,
    )


def fetch_bytes(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = 256 * 1024,
    opener: Any = None,
) -> BytesFetchResult:
    """Fetch a small HTTPS resource with the same safety checks as the API."""
    headers = {"User-Agent": USER_AGENT}
    return _open_request(url, headers, timeout=timeout, opener=opener, max_bytes=max_bytes)


def fetch_text(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    max_bytes: int = 256 * 1024,
    opener: Any = None,
) -> BytesFetchResult:
    result = fetch_bytes(url, timeout=timeout, max_bytes=max_bytes, opener=opener)
    if result.ok and result.data:
        result.data = result.data.decode("utf-8", errors="replace").encode("utf-8")
    return result


def find_release_asset(release: ReleaseInfo | None, name: str) -> Asset | None:
    if release is None:
        return None
    return release.asset_named(name)


# ---------------------------------------------------------------------------
# Cache / throttle
# ---------------------------------------------------------------------------


def cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        try:
            base = Path(xdg)
            if base.is_absolute():
                return base / "package-purger"
        except (OSError, RuntimeError):
            pass
    return invoking_home() / ".cache" / "package-purger"


def cache_path() -> Path:
    return cache_dir() / "update-check.json"


def download_dir(version: str, *, base: Path | None = None) -> Path:
    root = Path(base) if base is not None else cache_dir()
    version_text = str(version or "unknown").strip() or "unknown"
    if any(ch in version_text for ch in ("/", "\\", "\x00")) or version_text in (".", ".."):
        version_text = "unknown"
    return root / "updates" / version_text


def load_cache(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path) if path is not None else cache_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(data: dict[str, Any], path: Path | str | None = None) -> None:
    target = Path(path) if path is not None else cache_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_name, target)
        finally:
            try:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except OSError:
                pass
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except Exception as exc:
        get_logger(__name__).debug("save_cache failed: %s", exc)


def should_check(cache: dict[str, Any] | None, *, force: bool = False, now: datetime | None = None) -> bool:
    if force:
        return True
    if not isinstance(cache, dict) or not cache:
        return True
    current = _now(now)
    last_failure = _parse_time(cache.get("last_failure"))
    last_checked = _parse_time(cache.get("last_checked"))
    if last_failure is not None:
        delta = (current - last_failure).total_seconds()
        if 0 <= delta < FAILURE_TTL_SECONDS:
            return False
        if last_checked is None or last_failure >= last_checked:
            return True
    if last_checked is not None:
        delta = (current - last_checked).total_seconds()
        if 0 <= delta < CACHE_TTL_SECONDS:
            return False
    return True


def cache_age_seconds(cache: dict[str, Any] | None, *, now: datetime | None = None) -> float | None:
    if not isinstance(cache, dict):
        return None
    last_checked = _parse_time(cache.get("last_checked"))
    if last_checked is None:
        return None
    return (_now(now) - last_checked).total_seconds()


def _cache_after_success(
    cache: dict[str, Any], release: ReleaseInfo, etag: str | None, now: datetime | None = None
) -> dict[str, Any]:
    out = dict(cache or {})
    out.update(
        {
            "last_checked": _iso(now),
            "etag": etag or "",
            "latest_version": release.version,
            "latest_tag": release.tag,
            "html_url": release.html_url,
            "last_error": "",
            "last_failure": "",
            "release": release.to_dict(),
        }
    )
    out.setdefault("dismissed_version", "")
    return out


def _cache_after_not_modified(
    cache: dict[str, Any], etag: str | None, now: datetime | None = None
) -> dict[str, Any]:
    out = dict(cache or {})
    out["last_checked"] = _iso(now)
    if etag:
        out["etag"] = etag
    out["last_error"] = ""
    out["last_failure"] = ""
    out.setdefault("dismissed_version", "")
    return out


def _cache_after_failure(cache: dict[str, Any], error: str | None, now: datetime | None = None) -> dict[str, Any]:
    out = dict(cache or {})
    out["last_failure"] = _iso(now)
    out["last_error"] = error or "error"
    out.setdefault("dismissed_version", "")
    return out


def set_dismissed_version(version: str, path: Path | str | None = None) -> dict[str, Any]:
    cache = load_cache(path)
    cache["dismissed_version"] = str(version or "").strip()
    save_cache(cache, path)
    return cache


# ---------------------------------------------------------------------------
# Asset selection
# ---------------------------------------------------------------------------


def validate_asset_name(name: Any) -> str | None:
    if not isinstance(name, str):
        return None
    if not name or name in (".", ".."):
        return None
    if "\x00" in name or "/" in name or "\\" in name or os.sep in name:
        return None
    if ".." in name:
        return None
    if os.path.basename(name) != name:
        return None
    return name


def _method_name(method_info: Any) -> str:
    if isinstance(method_info, str):
        return method_info.strip().lower()
    if isinstance(method_info, dict):
        value = method_info.get("method")
        if isinstance(value, str):
            return value.strip().lower()
    return "unknown"


def _os_field(os_info: Any, key: str, default: Any = None) -> Any:
    if os_info is None:
        return default
    if isinstance(os_info, dict):
        return os_info.get(key, default)
    getter = getattr(os_info, "get", None)
    if callable(getter):
        try:
            value = getter(key, default)
            if value is not None:
                return value
        except Exception:
            pass
    try:
        return getattr(os_info, key)
    except Exception:
        try:
            return os_info[key]
        except Exception:
            return default


def _distro_family(os_info: Any) -> str:
    raw_id = str(_os_field(os_info, "id", "") or "").strip().lower()
    ids: set[str] = {raw_id} if raw_id else set()
    id_like = _os_field(os_info, "id_like", []) or []
    if isinstance(id_like, str):
        id_like = [part for part in re.split(r"[\s,]+", id_like) if part]
    try:
        for item in id_like:
            text = str(item).strip().lower()
            if text:
                ids.add(text)
    except TypeError:
        pass
    family = str(_os_field(os_info, "family", "") or "").strip().lower()
    if family in ("arch", "debian", "fedora", "suse", "alpine"):
        ids.add(family)
    joined = " ".join(sorted(ids))
    if ids & _SUSE_IDS or "suse" in joined or "sles" in joined:
        return "suse"
    if ids & _FEDORA_IDS or "fedora" in joined or "rhel" in joined or "centos" in joined:
        return "fedora"
    if ids & _DEBIAN_IDS or "debian" in joined or "ubuntu" in joined:
        return "debian"
    if ids & _ARCH_IDS or "arch" in joined:
        return "arch"
    if ids & _ALPINE_IDS or "alpine" in joined:
        return "alpine"
    return "unknown"


def select_asset(release: ReleaseInfo | None, method_info: Any, os_info: Any) -> Asset | None:
    if release is None:
        return None
    method = _method_name(method_info)
    version = str(release.version or "").strip()
    if not version:
        version = release.tag[1:] if release.tag[:1] in ("v", "V") else release.tag
    if any(ch in version for ch in ("/", "\\")) or not version:
        return None
    assets: dict[str, Asset] = {}
    for asset in release.assets or []:
        safe_name = validate_asset_name(asset.name)
        if safe_name:
            assets[safe_name] = asset

    def exact(name: str) -> Asset | None:
        safe_name = validate_asset_name(name)
        if not safe_name:
            return None
        return assets.get(safe_name)

    if "appimage" in method:
        expected = f"package-purger-gui-{version}-x86_64.AppImage"
        found = exact(expected)
        if found is not None:
            return found
        prefix = f"package-purger-gui-{version}-"
        for name, asset in assets.items():
            if name.startswith(prefix) and name.endswith("-x86_64.AppImage"):
                return asset
        return None
    if "snap" in method:
        return None
    if any(token in method for token in ("debian", "ubuntu", ".deb", "dpkg", "apt")):
        return exact(f"package-purger-gui_{version}-1_all.deb")
    if any(token in method for token in ("rpm", "dnf", "zypper", "fedora", "rhel", "suse", "opensuse")):
        family = _distro_family(os_info)
        if family == "fedora":
            return exact(f"package-purger-gui-{version}-1.fedora.noarch.rpm")
        if family == "suse":
            return exact(f"package-purger-gui-{version}-1.suse.noarch.rpm")
        return None
    if "arch" in method or "pacman" in method:
        return exact(f"package-purger-gui-{version}-1-any.pkg.tar.zst")
    if "alpine" in method or "apk" in method:
        return exact(f"package-purger-gui-{version}-r0-noarch.apk")
    if "pip" in method or "source" in method or "checkout" in method:
        return None
    return None


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _parse_sums(sums_text: str | bytes | None) -> dict[str, str]:
    if sums_text is None:
        return {}
    if isinstance(sums_text, bytes):
        text = sums_text.decode("utf-8", errors="replace")
    else:
        text = str(sums_text)
    entries: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest = parts[0].strip().lower()
        name = parts[1].strip()
        if name.startswith("*"):
            name = name[1:]
        name = os.path.basename(name)
        if _SHA256_RE.match(digest) and name:
            entries.setdefault(name, digest)
    return entries


def _gpg_base_args(gpg_keyring: Any = None) -> list[str]:
    args = ["gpg", "--batch", "--no-tty", "--no-auto-key-retrieve"]
    if gpg_keyring:
        args.extend(["--no-default-keyring", "--keyring", str(gpg_keyring)])
    return args


def _gpg_key_present(gpg_keyring: Any = None) -> bool:
    if shutil.which("gpg") is None:
        return False
    try:
        proc = subprocess.run(
            _gpg_base_args(gpg_keyring) + ["--list-keys", "--with-colons", MAINTAINER_FPR],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if proc.returncode != 0:
        return False
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return "pub:" in output or MAINTAINER_FPR in output.upper()


def _gpg_verify(sums_text: str | bytes, sig_text: str | bytes, gpg_keyring: Any = None) -> str:
    """Return "verified", "unavailable", or "failed"."""
    if shutil.which("gpg") is None:
        return "unavailable"
    if not _gpg_key_present(gpg_keyring):
        return "unavailable"
    try:
        sums_bytes = sums_text if isinstance(sums_text, bytes) else str(sums_text).encode("utf-8")
        sig_bytes = sig_text if isinstance(sig_text, bytes) else str(sig_text).encode("utf-8")
    except Exception:
        return "failed"
    try:
        with tempfile.TemporaryDirectory(prefix="pp-gpg-") as tmp:
            sums_path = Path(tmp) / SUMS_ASSET_NAME
            sig_path = Path(tmp) / SIG_ASSET_NAME
            sums_path.write_bytes(sums_bytes)
            sig_path.write_bytes(sig_bytes)
            proc = subprocess.run(
                _gpg_base_args(gpg_keyring)
                + ["--status-fd", "1", "--verify", str(sig_path), str(sums_path)],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
    except (OSError, subprocess.SubprocessError):
        return "failed"
    if proc.returncode != 0:
        return "failed"
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).upper()
    if "VALIDSIG" not in output or MAINTAINER_FPR not in output:
        return "failed"
    return "verified"


def verify_download(
    path: Path | str,
    sums_text: str | bytes | None,
    asset_name: str,
    sig_text: str | bytes | None = None,
    gpg_keyring: Any = None,
) -> VerifyResult:
    """Verify SHA-256 (mandatory) and optional GPG signature (best effort)."""
    target = Path(path)
    safe_name = validate_asset_name(asset_name)
    if safe_name is None:
        _unlink_quiet(target)
        return VerifyResult(False, error="invalid_name", message="Invalid asset name")

    def fail(error: str, message: str, signature: str = "unavailable", sha: str = "", expected: str | None = None) -> VerifyResult:
        _unlink_quiet(target)
        return VerifyResult(False, sha256=sha, expected=expected, signature=signature, error=error, message=message)

    if sums_text is None or not str(sums_text).strip():
        return fail("missing_sums", "SHA256SUMS is missing")
    entries = _parse_sums(sums_text)
    if safe_name not in entries:
        return fail("missing_entry", f"No SHA256SUMS entry for {safe_name}")
    expected = entries[safe_name]
    try:
        actual = _sha256_file(target)
    except OSError as exc:
        return fail("read_failed", str(exc), expected=expected)
    if actual != expected:
        return fail(
            "checksum_mismatch",
            f"SHA-256 mismatch for {safe_name}",
            expected=expected,
            sha=actual,
        )
    signature = "unavailable"
    if sig_text is not None and str(sig_text).strip():
        signature = _gpg_verify(sums_text, sig_text, gpg_keyring=gpg_keyring)
        if signature == "failed":
            return fail("signature_failed", "GPG signature verification failed", signature="failed", sha=actual, expected=expected)
    return VerifyResult(
        True,
        sha256=actual,
        expected=expected,
        signature=signature,
        error=None,
        message="Checksum verified",
    )


def _unlink_quiet(path: Path) -> None:
    try:
        if path.is_file() or path.is_symlink():
            path.unlink()
    except OSError:
        pass


def _verify_outcome(result: Any) -> tuple[bool, VerifyResult | None, str | None]:
    if isinstance(result, VerifyResult):
        return result.ok, result, result.error
    if isinstance(result, tuple) and result:
        ok = bool(result[0])
        error = result[1] if not ok and len(result) > 1 and isinstance(result[1], str) else None
        return ok, None, error
    if isinstance(result, bool):
        return result, None, None if result else "verify_failed"
    if result is None:
        return False, None, "verify_failed"
    return bool(result), None, None if bool(result) else "verify_failed"


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


def _error_from_exception(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, urllib.error.HTTPError):
        result = _http_error_result(exc)
        return result.error or "http_error", result.message
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout", "Download timed out"
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return "timeout", "Download timed out"
        return "network", str(reason or exc)
    message = str(exc)
    if "timeout" in message.lower() or "timed out" in message.lower():
        return "timeout", message
    return "network", message


def download_asset(
    asset: Asset,
    dest_dir: Path | str,
    *,
    progress: Callable[[int, int], Any] | None = None,
    cancel: Callable[[], bool] | None = None,
    timeout: float = DOWNLOAD_TIMEOUT,
    opener: Any = None,
    verify: Callable[[Path], Any] | None = None,
) -> DownloadResult:
    """Stream an asset to ``<dest>.part``, optionally verify, then rename."""
    if asset is None:
        return DownloadResult(False, error="missing_asset", message="No asset to download")
    safe_name = validate_asset_name(asset.name)
    if safe_name is None:
        return DownloadResult(False, error="invalid_name", message="Invalid asset name")
    if not _https_url(asset.url):
        return DownloadResult(False, error="insecure_url", message="Asset URL must use HTTPS")
    open_fn = opener if opener is not None else urllib.request.urlopen
    if _network_disabled(opener, open_fn):
        return DownloadResult(False, error="network_disabled", message="Network access disabled")
    directory = Path(dest_dir)
    try:
        existed = directory.exists()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        st = directory.stat()
        if st.st_uid != os.getuid() and os.geteuid() != 0:
            return DownloadResult(False, error="not_owned", message="Download directory is not owned by this user")
        # Cache directories are private (0700). Never chmod an existing
        # directory such as the AppImage's own parent directory.
        in_cache = False
        try:
            directory.resolve().relative_to(cache_dir().resolve())
            in_cache = True
        except (OSError, ValueError):
            in_cache = False
        if not existed or in_cache:
            try:
                os.chmod(directory, 0o700)
            except OSError:
                pass
    except OSError as exc:
        return DownloadResult(False, error="mkdir_failed", message=str(exc))
    dest = directory / safe_name
    part = directory / (safe_name + ".part")
    _unlink_quiet(part)
    expected_size = max(0, _safe_int(getattr(asset, "size", 0), 0))
    cap = expected_size + max(1024, expected_size // 10) if expected_size > 0 else 512 * 1024 * 1024
    try:
        request = urllib.request.Request(asset.url, headers={"User-Agent": USER_AGENT}, method="GET")
    except Exception as exc:
        return DownloadResult(False, error="network", message=str(exc))
    response = None
    done = 0
    total = expected_size
    try:
        response = open_fn(request, timeout=timeout)
        final_url = _response_url(response, asset.url)
        if not _https_url(final_url):
            _unlink_quiet(part)
            return DownloadResult(False, error="insecure_redirect", message="Redirect to non-HTTPS URL rejected")
        status = _response_status(response)
        if status is not None and status != 200:
            _unlink_quiet(part)
            return DownloadResult(False, error="http_error", message=f"HTTP {status}")
        content_length = _header(getattr(response, "headers", None), "Content-Length")
        if content_length is not None:
            parsed_length = _safe_int(content_length, 0)
            if parsed_length > 0:
                if parsed_length > cap:
                    _unlink_quiet(part)
                    return DownloadResult(False, error="too_large", message="Download is larger than expected")
                if total <= 0:
                    total = parsed_length
        with open(part, "wb") as handle:
            while True:
                if cancel is not None:
                    try:
                        if cancel():
                            _unlink_quiet(part)
                            return DownloadResult(False, error="cancelled", message="Download cancelled", size=done)
                    except Exception:
                        pass
                try:
                    chunk = response.read(DOWNLOAD_CHUNK)
                except (OSError, ValueError) as exc:
                    error, message = _error_from_exception(exc)
                    _unlink_quiet(part)
                    return DownloadResult(False, error=error, message=message, size=done)
                if not chunk:
                    break
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                done += len(chunk)
                if done > cap:
                    _unlink_quiet(part)
                    return DownloadResult(False, error="too_large", message="Download is larger than expected", size=done)
                handle.write(chunk)
                if progress is not None:
                    try:
                        progress(done, total)
                    except Exception:
                        pass
        if cancel is not None:
            try:
                if cancel():
                    _unlink_quiet(part)
                    return DownloadResult(False, error="cancelled", message="Download cancelled", size=done)
            except Exception:
                pass
        verification: VerifyResult | None = None
        if verify is not None:
            try:
                verify_result = verify(part)
            except Exception as exc:
                _unlink_quiet(part)
                return DownloadResult(False, error="verify_failed", message=str(exc), size=done)
            ok, verification, verify_error = _verify_outcome(verify_result)
            if not ok:
                _unlink_quiet(part)
                return DownloadResult(
                    False,
                    error=verify_error or "verify_failed",
                    message=getattr(verification, "message", "") or "Verification failed",
                    size=done,
                    verification=verification,
                )
        try:
            os.replace(part, dest)
        except OSError as exc:
            _unlink_quiet(part)
            return DownloadResult(False, error="rename_failed", message=str(exc), size=done)
        return DownloadResult(True, path=dest, size=done, verification=verification)
    except urllib.error.HTTPError as exc:
        _unlink_quiet(part)
        error, message = _error_from_exception(exc)
        return DownloadResult(False, error=error, message=message, size=done)
    except (TimeoutError, socket.timeout, urllib.error.URLError, OSError, ValueError) as exc:
        _unlink_quiet(part)
        error, message = _error_from_exception(exc)
        return DownloadResult(False, error=error, message=message, size=done)
    finally:
        if response is not None:
            _close_response(response)


# ---------------------------------------------------------------------------
# Update plan / native command mapping
# ---------------------------------------------------------------------------


def native_command(method_info: Any, os_info: Any, file_path: str | Path | None = None) -> list[str] | None:
    method = _method_name(method_info)
    if "appimage" in method or "snap" in method or "pip" in method or "source" in method:
        return None
    target = str(file_path) if file_path is not None else ""
    if any(token in method for token in ("debian", "ubuntu", ".deb", "dpkg", "apt")):
        return ["sudo", "apt", "install", target]
    if any(token in method for token in ("rpm", "dnf", "zypper", "fedora", "rhel", "suse", "opensuse")):
        family = _distro_family(os_info)
        if family == "fedora":
            return ["sudo", "dnf", "install", target]
        if family == "suse":
            return ["sudo", "zypper", "install", target]
        return None
    if "arch" in method or "pacman" in method:
        return ["sudo", "pacman", "-U", target]
    if "alpine" in method or "apk" in method:
        return ["sudo", "apk", "add", target]
    return None


def _dir_writable(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
        mode = directory.stat().st_mode
        if not (mode & 0o222):
            return False
        return os.access(directory, os.W_OK)
    except OSError:
        return False


def _running_appimage_path() -> Path | None:
    env_path = os.environ.get("APPIMAGE", "").strip()
    if env_path:
        return Path(env_path)
    try:
        argv0 = sys.argv[0] if sys.argv else ""
    except Exception:
        argv0 = ""
    if argv0:
        path = Path(argv0)
        if str(argv0).lower().endswith(".appimage") or path.name.lower().endswith(".appimage"):
            try:
                return path.resolve()
            except OSError:
                return path
    return None


def update_plan(
    method_info: Any,
    os_info: Any,
    asset: Asset | None,
    *,
    file_path: str | Path | None = None,
    appimage_path: str | Path | None = None,
) -> UpdatePlan:
    method = _method_name(method_info)
    if "appimage" in method:
        target: Path | None
        if appimage_path is not None:
            target = Path(appimage_path)
        else:
            target = _running_appimage_path()
        writable = False
        reason: str | None = None
        if target is not None:
            try:
                parent = target.parent
                writable = target.is_file() and _dir_writable(parent)
                if not writable:
                    reason = "not_writable" if parent.is_dir() else "parent_missing"
            except OSError:
                writable = False
                reason = "not_writable"
        else:
            reason = "no_target"
        if writable:
            return UpdatePlan(
                kind="self_replace",
                method="AppImage",
                target=target,
                writable=True,
                hint="",
                asset=asset,
            )
        return UpdatePlan(
            kind="manual",
            method="AppImage",
            target=target,
            writable=False,
            hint="Download the AppImage from the release page and replace the current file manually.",
            asset=asset,
            reason=reason,
        )
    if "snap" in method:
        return UpdatePlan(kind="manual", method="Snap", hint="Update from the release page.", asset=asset, reason="snap")
    if "pip" in method:
        return UpdatePlan(
            kind="manual",
            method="pip",
            hint="pipx upgrade package-purger",
            asset=asset,
            reason="pip",
        )
    if "source" in method or "checkout" in method:
        return UpdatePlan(kind="manual", method="source", hint="git pull", asset=asset, reason="source")
    file_text = str(file_path) if file_path is not None else (asset.name if asset is not None else "")
    command = native_command(method_info, os_info, file_text)
    if command is not None and asset is not None:
        note = ""
        if "alpine" in method or "apk" in method:
            note = "If apk rejects the package signing key, check the Alpine keyring."
        return UpdatePlan(
            kind="command",
            method=method,
            command=command,
            hint=" ".join(command),
            asset=asset,
            note=note,
        )
    if "debian" in method or "rpm" in method or "arch" in method or "alpine" in method or "pacman" in method:
        reason = "unknown_distro" if ("rpm" in method and _distro_family(os_info) == "unknown") else "no_asset"
        return UpdatePlan(kind="manual", method=method, hint="Open the release page for the package.", asset=asset, reason=reason)
    return UpdatePlan(kind="manual", method=method or "Unknown", hint="Open the release page for download instructions.", asset=asset, reason="unknown_method")


def update_hint(plan: UpdatePlan) -> str:
    if plan.kind == "command" and plan.command:
        return " ".join(plan.command)
    if plan.hint:
        return plan.hint
    if plan.kind == "self_replace":
        return "Download and install the new AppImage from the app."
    return "Open the release page for download instructions."


# ---------------------------------------------------------------------------
# AppImage self-replace
# ---------------------------------------------------------------------------


def backup_path_for(target: Path | str) -> Path:
    target_path = Path(target)
    return target_path.with_name(target_path.name + ".old")


def replace_appimage(new_path: Path | str, target_path: Path | str) -> ReplaceResult:
    new = Path(new_path)
    target = Path(target_path)
    if not new.is_file():
        return ReplaceResult(False, target=target, error="missing_download", message="Downloaded file is missing")
    if not target.is_file():
        return ReplaceResult(False, target=target, error="missing_target", message="Running AppImage not found")
    try:
        if new.resolve().parent != target.resolve().parent:
            return ReplaceResult(
                False,
                target=target,
                error="not_same_directory",
                message="Update must be in the same directory as the running AppImage",
            )
    except OSError:
        pass
    if not _dir_writable(target.parent):
        return ReplaceResult(False, target=target, error="not_writable", message="AppImage directory is not writable")
    backup = backup_path_for(target)
    # Make the new file executable before replacing.
    try:
        os.chmod(new, 0o755)
    except OSError as exc:
        return ReplaceResult(False, target=target, error="chmod_failed", message=str(exc))
    # Keep a copy of the old file as <name>.old; remove any older backup.
    try:
        _unlink_quiet(backup)
        shutil.copy2(target, backup)
    except OSError as exc:
        return ReplaceResult(False, target=target, error="backup_failed", message=str(exc))
    try:
        os.replace(new, target)
    except OSError as exc:
        _unlink_quiet(backup)
        return ReplaceResult(False, target=target, error="replace_failed", message=str(exc))
    try:
        os.chmod(target, 0o755)
    except OSError:
        pass
    return ReplaceResult(True, target=target, backup=backup)


def cleanup_old_backup(target_path: Path | str | None = None) -> bool:
    target = Path(target_path) if target_path is not None else _running_appimage_path()
    if target is None:
        return False
    backup = backup_path_for(target)
    try:
        if backup.is_file() or backup.is_symlink():
            backup.unlink()
            return True
    except OSError as exc:
        get_logger(__name__).debug("cleanup_old_backup failed: %s", exc)
    return False


# ---------------------------------------------------------------------------
# High-level check
# ---------------------------------------------------------------------------


def _release_from_cache(cache: dict[str, Any]) -> ReleaseInfo | None:
    raw = cache.get("release")
    if isinstance(raw, dict):
        try:
            release = ReleaseInfo.from_dict(raw)
            if release.version:
                return release
        except Exception:
            pass
    version = cache.get("latest_version")
    if isinstance(version, str) and version:
        tag = str(cache.get("latest_tag") or f"v{version}")
        html_url = str(cache.get("html_url") or f"https://github.com/{REPO}/releases/tag/{tag}")
        return ReleaseInfo(version=version, tag=tag, html_url=html_url)
    return None


def _cached_result(
    cache: dict[str, Any],
    method_info: Any,
    os_info: Any,
    *,
    from_cache: bool = True,
) -> CheckResult:
    last_failure = _parse_time(cache.get("last_failure"))
    last_checked = _parse_time(cache.get("last_checked"))
    if last_failure is not None and (last_checked is None or last_failure > last_checked):
        if cache.get("latest_version"):
            # Keep showing a known older result if the latest attempt failed.
            pass
        else:
            return CheckResult(
                ok=False,
                current=__version__,
                latest="",
                available=False,
                release=None,
                asset=None,
                method=method_info,
                error=str(cache.get("last_error") or "error"),
                from_cache=from_cache,
                checked_at=str(cache.get("last_failure") or ""),
                message="Cached failure",
            )
    release = _release_from_cache(cache)
    if release is None:
        return CheckResult(
            ok=False,
            current=__version__,
            latest="",
            available=False,
            release=None,
            asset=None,
            method=method_info,
            error=str(cache.get("last_error") or "no_release"),
            from_cache=from_cache,
            checked_at=str(cache.get("last_checked") or ""),
            message="No cached release",
        )
    available = is_newer(__version__, release.version)
    asset = select_asset(release, method_info, os_info) if available else None
    return CheckResult(
        ok=True,
        current=__version__,
        latest=release.version,
        available=available,
        release=release,
        asset=asset,
        method=method_info,
        error=None,
        from_cache=from_cache,
        checked_at=str(cache.get("last_checked") or ""),
        message="",
    )


def cached_result(
    *,
    method_info: Any = None,
    os_info: Any = None,
    cache_file: Path | str | None = None,
) -> CheckResult | None:
    """Return the cached check result without touching the network."""
    cache = load_cache(cache_file)
    if not cache:
        return None
    try:
        if method_info is None:
            from . import install_method

            method_info = install_method.detect_install_method()
        if os_info is None:
            from . import os_detect

            os_info = os_detect.detect_os()
    except Exception:
        method_info = method_info or {"method": "Unknown", "detail": None}
    return _cached_result(cache, method_info, os_info, from_cache=True)


def check_for_update(
    *,
    force: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
    etag: str | None = None,
    opener: Any = None,
    method_info: Any = None,
    os_info: Any = None,
    cache_file: Path | str | None = None,
    now: datetime | None = None,
    save: bool = True,
    use_throttle: bool = True,
) -> CheckResult:
    """Check for an update with throttle/cache; never raises to callers."""
    try:
        if method_info is None:
            from . import install_method

            method_info = install_method.detect_install_method()
        if os_info is None:
            from . import os_detect

            os_info = os_detect.detect_os()
    except Exception:
        method_info = method_info or {"method": "Unknown", "detail": None}
        os_info = os_info
    cache = load_cache(cache_file)
    if use_throttle and not force and not should_check(cache, force=False, now=now):
        return _cached_result(cache, method_info, os_info, from_cache=True)
    request_etag = etag if etag is not None else (str(cache.get("etag") or "") or None)
    fetched = fetch_latest_release(timeout=timeout, etag=request_etag, opener=opener)
    if fetched.not_modified:
        updated = _cache_after_not_modified(cache, fetched.etag, now=now)
        if save:
            save_cache(updated, cache_file)
        result = _cached_result(updated, method_info, os_info, from_cache=True)
        result.checked_at = str(updated.get("last_checked") or "")
        return result
    if fetched.status == "ignored":
        updated = dict(cache or {})
        updated["last_checked"] = _iso(now)
        updated["last_error"] = ""
        updated["last_failure"] = ""
        updated.setdefault("dismissed_version", "")
        if save:
            save_cache(updated, cache_file)
        return CheckResult(
            ok=True,
            current=__version__,
            latest=__version__,
            available=False,
            release=None,
            asset=None,
            method=method_info,
            error=None,
            from_cache=False,
            checked_at=str(updated["last_checked"]),
            message=fetched.message,
        )
    if not fetched.ok or fetched.release is None:
        updated = _cache_after_failure(cache, fetched.error, now=now)
        if save:
            save_cache(updated, cache_file)
        return CheckResult(
            ok=False,
            current=__version__,
            latest=str(cache.get("latest_version") or ""),
            available=False,
            release=None,
            asset=None,
            method=method_info,
            error=fetched.error or "error",
            from_cache=False,
            checked_at=str(updated.get("last_failure") or ""),
            message=fetched.message,
        )
    release = fetched.release
    updated = _cache_after_success(cache, release, fetched.etag, now=now)
    if save:
        save_cache(updated, cache_file)
    available = is_newer(__version__, release.version)
    asset = select_asset(release, method_info, os_info) if available else None
    return CheckResult(
        ok=True,
        current=__version__,
        latest=release.version,
        available=available,
        release=release,
        asset=asset,
        method=method_info,
        error=None,
        from_cache=False,
        checked_at=str(updated.get("last_checked") or ""),
        message="",
    )
