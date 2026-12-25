"""Tests for GitHub Releases update checking (WS-3)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import cli, config, update_check as uc


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None, url=None, chunks=None):
        self._chunks = list(chunks) if chunks is not None else [body]
        self.status = status
        self.code = status
        self.headers = headers or {}
        self._url = url
        self.closed = False
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        if not self._chunks:
            return b""
        chunk = self._chunks.pop(0)
        if isinstance(chunk, BaseException):
            raise chunk
        return chunk

    def geturl(self):
        return self._url

    def close(self):
        self.closed = True


def release_payload(version="1.0.3", prerelease=False, draft=False, tag=None):
    tag = tag if tag is not None else f"v{version}"
    assets = [
        {
            "name": f"package-purger-gui-{version}-x86_64.AppImage",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/app.AppImage",
            "size": 123,
        },
        {
            "name": f"package-purger-gui-{version}-1.fedora.noarch.rpm",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/fedora.rpm",
            "size": 100,
        },
        {
            "name": f"package-purger-gui-{version}-1.suse.noarch.rpm",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/suse.rpm",
            "size": 100,
        },
        {
            "name": f"package-purger-gui_{version}-1_all.deb",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/app.deb",
            "size": 100,
        },
        {
            "name": f"package-purger-gui-{version}-1-any.pkg.tar.zst",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/arch.pkg.tar.zst",
            "size": 100,
        },
        {
            "name": f"package-purger-gui-{version}-r0-noarch.apk",
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/alpine.apk",
            "size": 100,
        },
        {
            "name": uc.SUMS_ASSET_NAME,
            "browser_download_url": f"https://github.com/{uc.REPO}/releases/download/{tag}/SHA256SUMS",
            "size": 50,
        },
    ]
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/{uc.REPO}/releases/tag/{tag}",
        "published_at": "2026-12-20T00:00:00Z",
        "body": "Release notes",
        "assets": assets,
        "prerelease": prerelease,
        "draft": draft,
    }


class VersionTests(unittest.TestCase):
    def test_newer_patch_minor_major(self):
        self.assertTrue(uc.is_newer("1.0.2", "1.0.3"))
        self.assertTrue(uc.is_newer("1.0.2", "1.1.0"))
        self.assertTrue(uc.is_newer("1.0.2", "2.0.0"))

    def test_equal_older_and_v_prefix(self):
        self.assertFalse(uc.is_newer("1.0.2", "1.0.2"))
        self.assertFalse(uc.is_newer("1.0.2", "1.0.1"))
        self.assertTrue(uc.is_newer("1.0.2", "v1.0.3"))

    def test_prerelease_ordering(self):
        self.assertTrue(uc.is_newer("1.0.3-rc1", "1.0.3"))
        self.assertFalse(uc.is_newer("1.0.3", "1.0.3-rc1"))
        self.assertTrue(uc.is_newer("1.0.3-alpha", "1.0.3-beta"))
        self.assertTrue(uc.is_prerelease("1.0.3-rc1"))

    def test_non_version_tags_and_empty(self):
        for bad in ("", "nightly", "release", "1.2", None, 42):
            self.assertFalse(uc.is_newer("1.0.2", bad))
            self.assertFalse(uc.is_newer(bad, "9.9.9"))
            self.assertEqual(uc.parse_version(bad), uc._INVALID_VERSION)

    def test_build_metadata_ignored(self):
        self.assertEqual(uc.parse_version("1.2.3+build.5")[:4], (1, 2, 3, 1))
        self.assertFalse(uc.is_newer("1.2.3+one", "1.2.3+two"))


class FetchTests(unittest.TestCase):
    def test_fetch_200_parses_release_and_headers(self):
        calls = []

        def opener(request, timeout=None):
            calls.append((request, timeout))
            return FakeResponse(
                json.dumps(release_payload()).encode(),
                headers={"ETag": '"abc"'},
                url=uc.LATEST_URL,
            )

        result = uc.fetch_latest_release(etag='"old"', opener=opener)
        self.assertTrue(result.ok)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.etag, '"abc"')
        self.assertEqual(result.release.version, "1.0.3")
        self.assertEqual(result.release.tag, "v1.0.3")
        self.assertEqual(result.release.notes, "Release notes")
        self.assertTrue(result.release.assets)
        self.assertEqual(calls[0][1], uc.DEFAULT_TIMEOUT)
        request = calls[0][0]
        self.assertEqual(request.full_url, uc.LATEST_URL)
        headers = {k.lower(): v for k, v in request.header_items()}
        self.assertEqual(headers.get("accept"), "application/vnd.github+json")
        self.assertEqual(headers.get("x-github-api-version"), "2022-11-28")
        self.assertEqual(headers.get("user-agent"), uc.USER_AGENT)
        self.assertEqual(headers.get("if-none-match"), '"old"')

    def test_fetch_304_not_modified_keeps_etag(self):
        def opener(request, timeout=None):
            return FakeResponse(status=304, url=uc.LATEST_URL, headers={"ETag": '"same"'})
        result = uc.fetch_latest_release(etag='"same"', opener=opener)
        self.assertTrue(result.ok)
        self.assertTrue(result.not_modified)
        self.assertEqual(result.status, "not_modified")
        self.assertEqual(result.etag, '"same"')

    def test_fetch_304_raises_http_error_from_urlopen(self):
        def opener(request, timeout=None):
            raise urllib.error.HTTPError(uc.LATEST_URL, 304, "Not Modified", {"ETag": '"same"'}, None)

        result = uc.fetch_latest_release(etag='"same"', opener=opener)
        self.assertTrue(result.ok)
        self.assertTrue(result.not_modified)
        self.assertEqual(result.status, "not_modified")
        self.assertEqual(result.etag, '"same"')

    def _http_error(self, code, headers=None):
        return urllib.error.HTTPError(uc.LATEST_URL, code, "err", headers or {}, None)

    def test_fetch_403_rate_limit(self):
        def opener(request, timeout=None):
            raise self._http_error(403, {"X-RateLimit-Remaining": "0"})

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "rate_limit")
        self.assertEqual(result.status_code, 403)

    def test_fetch_429_rate_limit(self):
        def opener(request, timeout=None):
            raise self._http_error(429)

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "rate_limit")
        self.assertEqual(result.status_code, 429)

    def test_fetch_404_not_found(self):
        def opener(request, timeout=None):
            raise self._http_error(404)

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "not_found")
        self.assertEqual(result.status_code, 404)

    def test_fetch_timeout(self):
        def opener(request, timeout=None):
            raise TimeoutError("timed out")

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "timeout")

    def test_fetch_urlerror_timeout(self):
        def opener(request, timeout=None):
            raise urllib.error.URLError("timed out")

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "timeout")

    def test_fetch_network_error(self):
        def opener(request, timeout=None):
            raise urllib.error.URLError("name resolution failed")

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "network")

    def test_fetch_malformed_json(self):
        def opener(request, timeout=None):
            return FakeResponse(b"not json", url=uc.LATEST_URL)
        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "malformed")

    def test_fetch_missing_tag(self):
        def opener(request, timeout=None):
            return FakeResponse(b'{"assets": []}', url=uc.LATEST_URL)
        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "malformed")

    def test_fetch_oversized_body_and_content_length(self):
        big = b"x" * (uc.MAX_RESPONSE_BYTES + 1)
        def opener(request, timeout=None):
            return FakeResponse(big, url=uc.LATEST_URL)
        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "too_large")

        def opener_len(request, timeout=None):
            return FakeResponse(
                b"small",
                headers={"Content-Length": str(uc.MAX_RESPONSE_BYTES + 10)},
                url=uc.LATEST_URL,
            )

        result = uc.fetch_latest_release(opener=opener_len)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "too_large")

    def test_fetch_rejects_non_https_redirect(self):
        def opener(request, timeout=None):
            return FakeResponse(
                json.dumps(release_payload()).encode(),
                url="http://api.github.com/releases/latest",
            )

        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "insecure_redirect")

    def test_fetch_rejects_insecure_url_helper(self):
        result = uc.fetch_bytes("http://example.com/x")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "insecure_url")

    def test_fetch_network_env_guard(self):
        with mock.patch.dict(os.environ, {"PACKAGE_PURGER_NO_NETWORK": "1"}):
            result = uc.fetch_latest_release()
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "network_disabled")

    def test_draft_ignored(self):
        payload = release_payload(draft=True)
        def opener(request, timeout=None):
            return FakeResponse(json.dumps(payload).encode(), url=uc.LATEST_URL)
        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.status, "ignored")
        self.assertEqual(result.error, "draft")

    def test_prerelease_ignored_for_stable_and_accepted_for_prerelease(self):
        payload = release_payload(version="1.1.0-rc1", prerelease=True)
        def opener(request, timeout=None):
            return FakeResponse(json.dumps(payload).encode(), url=uc.LATEST_URL)
        result = uc.fetch_latest_release(opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.status, "ignored")
        self.assertEqual(result.error, "prerelease")
        with mock.patch.object(uc, "__version__", "1.0.3-rc0"):
            result = uc.fetch_latest_release(opener=opener)
        self.assertTrue(result.ok)
        self.assertEqual(result.release.version, "1.1.0-rc1")

    def test_patched_urlopen_is_used(self):
        fake = FakeResponse(json.dumps(release_payload()).encode(), url=uc.LATEST_URL)
        with mock.patch("urllib.request.urlopen", return_value=fake):
            result = uc.fetch_latest_release()
        self.assertTrue(result.ok)
        self.assertTrue(fake.closed)

    def test_fetch_no_url_in_bare_mock_response(self):
        fake = mock.Mock()
        fake.status = 200
        fake.headers = {}
        fake.read.return_value = json.dumps(release_payload()).encode()
        # A plain Mock auto-creates truthy attributes for url/geturl; fallback URL must be used.
        fake.geturl = mock.Mock(return_value=None)
        fake.url = None
        def opener(request, timeout=None):
            return fake
        result = uc.fetch_latest_release(opener=opener)
        self.assertTrue(result.ok)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-update-cache-")
        self.cache_file = Path(self.tmp.name) / "update-check.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_cache_dir_honors_xdg_and_fallback(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.tmp.name}):
            self.assertEqual(uc.cache_dir(), Path(self.tmp.name) / "package-purger")
            self.assertEqual(uc.cache_path(), Path(self.tmp.name) / "package-purger" / "update-check.json")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": ""}):
            self.assertEqual(uc.cache_dir(), uc.invoking_home() / ".cache" / "package-purger")

    def test_save_and_load_cache_file_mode(self):
        uc.save_cache({"last_checked": "x"}, self.cache_file)
        self.assertEqual(uc.load_cache(self.cache_file), {"last_checked": "x"})
        self.assertEqual(self.cache_file.stat().st_mode & 0o777, 0o600)
        self.cache_file.write_text("not json")
        self.assertEqual(uc.load_cache(self.cache_file), {})

    def test_throttle_24h_and_force(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        cache = {"last_checked": uc._iso(now - timedelta(hours=23))}
        self.assertFalse(uc.should_check(cache, now=now))
        self.assertTrue(uc.should_check(cache, force=True, now=now))
        self.assertTrue(uc.should_check({"last_checked": uc._iso(now - timedelta(hours=25))}, now=now))

    def test_failure_cached_one_hour(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        cache = {"last_failure": uc._iso(now - timedelta(minutes=30)), "last_error": "network"}
        self.assertFalse(uc.should_check(cache, now=now))
        old_fail = {"last_failure": uc._iso(now - timedelta(minutes=61)), "last_error": "network"}
        self.assertTrue(uc.should_check(old_fail, now=now))

    def test_failure_after_older_success_retries_after_one_hour(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        cache = {
            "last_checked": uc._iso(now - timedelta(hours=2)),
            "last_failure": uc._iso(now - timedelta(minutes=61)),
        }
        self.assertTrue(uc.should_check(cache, now=now))
        cache["last_failure"] = uc._iso(now - timedelta(minutes=10))
        self.assertFalse(uc.should_check(cache, now=now))

    def test_check_for_update_throttles_second_call(self):
        first = json.dumps(release_payload()).encode()
        fake = FakeResponse(first, headers={"ETag": '"e1"'}, url=uc.LATEST_URL)
        with (
            mock.patch.object(uc, "__version__", "1.0.2"),
            mock.patch.object(uc, "fetch_latest_release", return_value=uc.fetch_latest_release(opener=lambda *a, **k: fake)) as fetch,
        ):
            r1 = uc.check_for_update(
                method_info={"method": "AppImage"},
                os_info={},
                cache_file=self.cache_file,
                now=datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc),
            )
            r2 = uc.check_for_update(
                method_info={"method": "AppImage"},
                os_info={},
                cache_file=self.cache_file,
                now=datetime(2026, 12, 22, 12, 5, tzinfo=timezone.utc),
            )
            r3 = uc.check_for_update(
                force=True,
                method_info={"method": "AppImage"},
                os_info={},
                cache_file=self.cache_file,
                now=datetime(2026, 12, 22, 12, 6, tzinfo=timezone.utc),
            )
        self.assertTrue(r1.ok)
        self.assertTrue(r1.available)
        self.assertEqual(r1.latest, "1.0.3")
        self.assertIsNotNone(r1.asset)
        self.assertFalse(r1.from_cache)
        self.assertTrue(r2.from_cache)
        self.assertTrue(r2.available)
        self.assertFalse(r2.from_cache is False)
        self.assertFalse(r3.from_cache)
        self.assertEqual(fetch.call_count, 2)
        saved = uc.load_cache(self.cache_file)
        self.assertEqual(saved["latest_version"], "1.0.3")
        self.assertEqual(saved["etag"], '"e1"')
        self.assertEqual(saved["dismissed_version"], "")

    def test_check_failure_cached_and_etag_304(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        fail = uc.FetchResult(False, "error", error="network", message="down")
        with mock.patch.object(uc, "fetch_latest_release", return_value=fail) as fetch:
            r1 = uc.check_for_update(
                force=True, method_info={"method": "AppImage"}, os_info={}, cache_file=self.cache_file, now=now
            )
            r2 = uc.check_for_update(
                method_info={"method": "AppImage"},
                os_info={},
                cache_file=self.cache_file,
                now=now + timedelta(minutes=10),
            )
            r3 = uc.check_for_update(
                force=True,
                method_info={"method": "AppImage"},
                os_info={},
                cache_file=self.cache_file,
                now=now + timedelta(minutes=20),
            )
        self.assertFalse(r1.ok)
        self.assertEqual(r1.error, "network")
        self.assertFalse(r2.ok)
        self.assertEqual(r2.error, "network")
        self.assertFalse(r3.ok)
        self.assertEqual(fetch.call_count, 2)

    def test_check_304_keeps_cached_release(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        uc.save_cache(
            {
                "last_checked": uc._iso(now - timedelta(days=2)),
                "etag": '"e1"',
                "latest_version": "1.0.3",
                "latest_tag": "v1.0.3",
                "html_url": "https://example.test/release",
                "dismissed_version": "",
                "release": uc.ReleaseInfo(
                    version="1.0.3",
                    tag="v1.0.3",
                    html_url="https://example.test/release",
                    assets=[uc.Asset("package-purger-gui-1.0.3-x86_64.AppImage", "https://example.test/app")],
                ).to_dict(),
            },
            self.cache_file,
        )
        not_mod = uc.FetchResult(True, "not_modified", etag='"e1"', status_code=304)
        with (
            mock.patch.object(uc, "__version__", "1.0.2"),
            mock.patch.object(uc, "fetch_latest_release", return_value=not_mod) as fetch,
        ):
            result = uc.check_for_update(
                method_info={"method": "AppImage"}, os_info={}, cache_file=self.cache_file, now=now
            )
        self.assertTrue(result.ok)
        self.assertTrue(result.available)
        self.assertIsNotNone(result.asset)
        self.assertTrue(result.from_cache)
        self.assertEqual(fetch.call_args.kwargs["etag"], '"e1"')

    def test_check_ignored_prerelease_updates_last_checked(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        ignored = uc.FetchResult(False, "ignored", error="prerelease", message="ignored")
        with mock.patch.object(uc, "fetch_latest_release", return_value=ignored):
            result = uc.check_for_update(
                force=True, method_info={"method": "AppImage"}, os_info={}, cache_file=self.cache_file, now=now
            )
        self.assertTrue(result.ok)
        self.assertFalse(result.available)
        self.assertEqual(uc.load_cache(self.cache_file)["last_checked"], uc._iso(now))

    def test_cached_result_and_dismissed(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        uc.save_cache(
            {
                "last_checked": uc._iso(now),
                "release": uc.ReleaseInfo("1.2.0", "v1.2.0", "https://x").to_dict(),
                "dismissed_version": "",
            },
            self.cache_file,
        )
        uc.set_dismissed_version("v1.2.0", self.cache_file)
        self.assertEqual(uc.load_cache(self.cache_file)["dismissed_version"], "v1.2.0")
        # cached_result uses the environment-selected cache path; exercise it with env.
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(Path(self.tmp.name) / "xdg")}):
            path = uc.cache_path()
            uc.save_cache(uc.load_cache(self.cache_file), path)
            result = uc.cached_result(method_info={"method": "Unknown"}, os_info={})
        self.assertIsNotNone(result)
        self.assertEqual(result.latest, "1.2.0")
        self.assertTrue(result.from_cache)


class AssetSelectionTests(unittest.TestCase):
    def release(self, version="1.0.3", extra=None):
        assets = [
            uc.Asset(f"package-purger-gui-{version}-x86_64.AppImage", "https://e/app"),
            uc.Asset(f"package-purger-gui-{version}-aarch64.AppImage", "https://e/arm"),
            uc.Asset(f"package-purger-gui_{version}-1_all.deb", "https://e/deb"),
            uc.Asset(f"package-purger-gui-{version}-1.fedora.noarch.rpm", "https://e/fedora"),
            uc.Asset(f"package-purger-gui-{version}-1.suse.noarch.rpm", "https://e/suse"),
            uc.Asset(f"package-purger-gui-{version}-1-any.pkg.tar.zst", "https://e/arch"),
            uc.Asset(f"package-purger-gui-{version}-r0-noarch.apk", "https://e/alpine"),
            uc.Asset(f"package-purger-gui-{version}-source.zip", "https://e/source"),
        ]
        if extra:
            assets.extend(extra)
        return uc.ReleaseInfo(version, f"v{version}", "https://e/release", assets=assets)

    def test_appimage_selects_x86_64_only(self):
        release = self.release()
        asset = uc.select_asset(release, {"method": "AppImage"}, {})
        self.assertIsNotNone(asset)
        self.assertTrue(asset.name.endswith("-x86_64.AppImage"))
        arm_only = uc.ReleaseInfo("1.0.3", "v1.0.3", "https://e", assets=[uc.Asset("package-purger-gui-1.0.3-aarch64.AppImage", "https://e/arm")])
        self.assertIsNone(uc.select_asset(arm_only, {"method": "AppImage"}, {}))

    def test_debian_ubuntu_assets(self):
        release = self.release()
        for os_info in ({"id": "debian"}, {"id": "ubuntu"}, {"id": "linuxmint"}):
            asset = uc.select_asset(release, {"method": "Debian package (.deb)"}, os_info)
            self.assertEqual(asset.name, "package-purger-gui_1.0.3-1_all.deb")

    def test_rpm_family_table(self):
        release = self.release()
        for os_info in (
            {"id": "fedora"},
            {"id": "rocky", "id_like": ["rhel"]},
            {"id": "centos"},
            {"id": "alma"},
        ):
            asset = uc.select_asset(release, {"method": "RPM package (.rpm)"}, os_info)
            self.assertEqual(asset.name, "package-purger-gui-1.0.3-1.fedora.noarch.rpm")
        for os_info in (
            {"id": "opensuse-leap"},
            {"id": "opensuse-tumbleweed"},
            {"id": "sles"},
            {"id": "suse"},
        ):
            asset = uc.select_asset(release, {"method": "RPM package (.rpm)"}, os_info)
            self.assertEqual(asset.name, "package-purger-gui-1.0.3-1.suse.noarch.rpm")
        self.assertIsNone(uc.select_asset(release, {"method": "RPM package (.rpm)"}, {"id": "unknown"}))

    def test_arch_alpine_assets(self):
        release = self.release()
        self.assertEqual(
            uc.select_asset(release, {"method": "Arch package"}, {"id": "arch"}).name,
            "package-purger-gui-1.0.3-1-any.pkg.tar.zst",
        )
        self.assertEqual(
            uc.select_asset(release, {"method": "Alpine package (.apk)"}, {"id": "alpine"}).name,
            "package-purger-gui-1.0.3-r0-noarch.apk",
        )

    def test_pip_source_snap_unknown_return_none(self):
        release = self.release()
        for method in ("Python package (pip)", "Source checkout", "Snap", "Unknown"):
            self.assertIsNone(uc.select_asset(release, {"method": method}, {"id": "arch"}))

    def test_asset_name_safety(self):
        bad = [
            uc.Asset("../../evil.AppImage", "https://e/x"),
            uc.Asset("sub/dir/evil.AppImage", "https://e/x"),
            uc.Asset("sub\\evil.AppImage", "https://e/x"),
            uc.Asset("..", "https://e/x"),
            uc.Asset("", "https://e/x"),
        ]
        release = uc.ReleaseInfo("1.0.3", "v1.0.3", "https://e", assets=bad)
        self.assertIsNone(uc.select_asset(release, {"method": "AppImage"}, {}))
        self.assertIsNone(uc.validate_asset_name("../x"))
        self.assertIsNone(uc.validate_asset_name("a/b"))
        self.assertIsNone(uc.validate_asset_name("a\\b"))
        self.assertIsNone(uc.validate_asset_name("a..b"))
        self.assertEqual(uc.validate_asset_name("good.AppImage"), "good.AppImage")

    def test_release_info_from_dict_round_trip(self):
        release = self.release()
        clone = uc.ReleaseInfo.from_dict(release.to_dict())
        self.assertEqual(clone.version, release.version)
        self.assertEqual(clone.asset_named("package-purger-gui-1.0.3-x86_64.AppImage").url, "https://e/app")

    def test_release_info_accepts_dict_assets(self):
        release = uc.ReleaseInfo("1.0.3", "v1.0.3", "https://e", assets=[{"name": "a", "url": "https://e/a"}])
        self.assertEqual(release.assets[0].name, "a")


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-verify-")
        self.path = Path(self.tmp.name) / "pkg.deb"
        self.data = b"package-bytes"
        self.path.write_bytes(self.data)
        self.digest = hashlib.sha256(self.data).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def test_matching_hash(self):
        result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb")
        self.assertTrue(result.ok)
        self.assertEqual(result.sha256, self.digest)
        self.assertEqual(result.signature, "unavailable")
        self.assertTrue(self.path.exists())

    def test_star_and_path_sums_entries_accepted(self):
        result = uc.verify_download(self.path, f"{self.digest} *dist/release/pkg.deb\n", "pkg.deb")
        self.assertTrue(result.ok)

    def test_mismatched_hash_deletes_file(self):
        result = uc.verify_download(self.path, f"{'0' * 64}  pkg.deb\n", "pkg.deb")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "checksum_mismatch")
        self.assertFalse(self.path.exists())

    def test_missing_entry_deletes_file(self):
        result = uc.verify_download(self.path, f"{self.digest}  other.deb\n", "pkg.deb")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "missing_entry")
        self.assertFalse(self.path.exists())

    def test_missing_sums_deletes_file(self):
        for sums in (None, "", "   "):
            self.path.write_bytes(self.data)
            result = uc.verify_download(self.path, sums, "pkg.deb")
            self.assertFalse(result.ok)
            self.assertEqual(result.error, "missing_sums")
            self.assertFalse(self.path.exists())

    def test_invalid_asset_name_deletes_file(self):
        result = uc.verify_download(self.path, f"{self.digest}  ../pkg.deb\n", "../pkg.deb")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "invalid_name")
        self.assertFalse(self.path.exists())

    def test_gpg_unavailable(self):
        with mock.patch.object(uc.shutil, "which", return_value=None):
            result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb", sig_text="sig")
        self.assertTrue(result.ok)
        self.assertEqual(result.signature, "unavailable")

    def test_gpg_key_absent(self):
        proc = subprocess.CompletedProcess(["gpg"], 1, stdout="", stderr="not found")
        with mock.patch.object(uc.shutil, "which", return_value="/usr/bin/gpg"), mock.patch.object(
            uc.subprocess, "run", return_value=proc
        ):
            result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb", sig_text="sig")
        self.assertTrue(result.ok)
        self.assertEqual(result.signature, "unavailable")

    def test_gpg_present_and_valid(self):
        procs = [
            subprocess.CompletedProcess(["gpg"], 0, stdout=f"pub:u:...:\nsub:...:\nfpr:::::::::{uc.MAINTAINER_FPR}:\n", stderr=""),
            subprocess.CompletedProcess(["gpg"], 0, stdout=f"[GNUPG:] VALIDSIG {uc.MAINTAINER_FPR} 2026-12-20\n", stderr=""),
        ]
        with mock.patch.object(uc.shutil, "which", return_value="/usr/bin/gpg"), mock.patch.object(
            uc.subprocess, "run", side_effect=procs
        ) as run:
            result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb", sig_text="sig")
        self.assertTrue(result.ok)
        self.assertEqual(result.signature, "verified")
        all_args = " ".join(" ".join(call.args[0]) for call in run.call_args_list)
        self.assertNotIn("--import", all_args)
        self.assertIn("--no-auto-key-retrieve", all_args)
        self.assertIn(uc.MAINTAINER_FPR, all_args)

    def test_gpg_invalid_signature_blocks_install(self):
        procs = [
            subprocess.CompletedProcess(["gpg"], 0, stdout=f"pub:...\nfpr:::::::::{uc.MAINTAINER_FPR}:\n", stderr=""),
            subprocess.CompletedProcess(["gpg"], 1, stdout="[GNUPG:] BADSIG\n", stderr="bad"),
        ]
        with mock.patch.object(uc.shutil, "which", return_value="/usr/bin/gpg"), mock.patch.object(
            uc.subprocess, "run", side_effect=procs
        ):
            result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb", sig_text="sig")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "signature_failed")
        self.assertEqual(result.signature, "failed")
        self.assertFalse(self.path.exists())

    def test_gpg_valid_but_wrong_fingerprint_blocks(self):
        procs = [
            subprocess.CompletedProcess(["gpg"], 0, stdout=f"pub:...\nfpr:::::::::{uc.MAINTAINER_FPR}:\n", stderr=""),
            subprocess.CompletedProcess(["gpg"], 0, stdout="[GNUPG:] VALIDSIG DEADBEEF\n", stderr=""),
        ]
        with mock.patch.object(uc.shutil, "which", return_value="/usr/bin/gpg"), mock.patch.object(
            uc.subprocess, "run", side_effect=procs
        ):
            result = uc.verify_download(self.path, f"{self.digest}  pkg.deb\n", "pkg.deb", sig_text="sig")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "signature_failed")


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-download-")
        self.dest = Path(self.tmp.name) / "dl"
        self.data = b"abcdef" * 1000
        self.asset = uc.Asset("app.AppImage", "https://github.com/x/app.AppImage", size=len(self.data))

    def tearDown(self):
        self.tmp.cleanup()

    def test_download_success_atomic_and_dir_mode(self):
        progress = []
        chunks = [self.data[:1000], self.data[1000:], b""]
        def opener(request, timeout=None):
            return FakeResponse(chunks=chunks, url=self.asset.url, headers={"Content-Length": str(len(self.data))})
        result = uc.download_asset(self.asset, self.dest, progress=lambda d, t: progress.append((d, t)), opener=opener, timeout=5)
        self.assertTrue(result.ok, result.message)
        self.assertEqual(result.path, self.dest / "app.AppImage")
        self.assertEqual(result.path.read_bytes(), self.data)
        self.assertFalse((self.dest / "app.AppImage.part").exists())
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
        self.assertEqual(progress[-1], (len(self.data), len(self.data)))

    def test_download_cancel_removes_partial(self):
        def opener(request, timeout=None):
            return FakeResponse(chunks=[self.data[:100], self.data[100:], b""], url=self.asset.url)

        result = uc.download_asset(self.asset, self.dest, cancel=lambda: True, opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "cancelled")
        self.assertFalse((self.dest / "app.AppImage").exists())
        self.assertFalse((self.dest / "app.AppImage.part").exists())

    def test_download_redirect_non_https_rejected(self):
        def opener(request, timeout=None):
            return FakeResponse(body=self.data, url="http://github.com/app")
        result = uc.download_asset(self.asset, self.dest, opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "insecure_redirect")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_download_oversized_body_rejected(self):
        big = b"x" * (60 * 1024)
        def opener(request, timeout=None):
            return FakeResponse(chunks=[big, b""], url=self.asset.url)
        small_asset = uc.Asset("tiny.AppImage", self.asset.url, size=1024)
        result = uc.download_asset(small_asset, self.dest, opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "too_large")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_download_content_length_too_large_rejected(self):
        def opener(request, timeout=None):
            return FakeResponse(
                    body=b"", url=self.asset.url, headers={"Content-Length": str(10 * 1024 * 1024)}
                )
        small_asset = uc.Asset("tiny.AppImage", self.asset.url, size=10)
        result = uc.download_asset(small_asset, self.dest, opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "too_large")

    def test_download_verify_failure_removes_partial(self):
        def verify(path):
            return uc.VerifyResult(False, error="checksum_mismatch", message="bad")

        def opener(request, timeout=None):
            return FakeResponse(body=self.data, url=self.asset.url)
        result = uc.download_asset(self.asset, self.dest, opener=opener, verify=verify)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "checksum_mismatch")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_download_verify_bool_interface(self):
        def opener(request, timeout=None):
            return FakeResponse(body=self.data, url=self.asset.url)
        result = uc.download_asset(self.asset, self.dest, opener=opener, verify=lambda _p: True)
        self.assertTrue(result.ok)
        self.assertTrue(result.path.exists())

    def test_download_invalid_asset_names_and_http_rejected(self):
        for name in ("../x", "a/b", "a\\b", "..", ""):
            result = uc.download_asset(uc.Asset(name, "https://e/x"), self.dest)
            self.assertFalse(result.ok)
            self.assertEqual(result.error, "invalid_name")
        result = uc.download_asset(uc.Asset("x", "http://e/x"), self.dest)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "insecure_url")

    def test_download_error_and_timeout_remove_partial(self):
        def error_opener(request, timeout=None):
            return FakeResponse(chunks=[self.data[:10], TimeoutError("timed out")], url=self.asset.url)

        result = uc.download_asset(self.asset, self.dest, opener=error_opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "timeout")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_download_http_error(self):
        def opener(request, timeout=None):
            raise urllib.error.HTTPError(self.asset.url, 404, "not found", {}, None)

        result = uc.download_asset(self.asset, self.dest, opener=opener)
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "not_found")

    def test_download_dir_rejects_bad_version(self):
        self.assertEqual(uc.download_dir("../../etc").name, "unknown")
        self.assertEqual(uc.download_dir("1.0.3", base=self.dest), self.dest / "updates" / "1.0.3")

    def test_download_does_not_chmod_existing_appimage_parent(self):
        with tempfile.TemporaryDirectory(prefix="pp-appimage-parent-") as tmp:
            parent = Path(tmp)
            os.chmod(parent, 0o755)
            def opener(request, timeout=None):
                return FakeResponse(body=self.data, url=self.asset.url)

            result = uc.download_asset(self.asset, parent, opener=opener)
            self.assertTrue(result.ok, result.message)
            self.assertEqual(parent.stat().st_mode & 0o777, 0o755)


class PlanTests(unittest.TestCase):
    def test_native_commands_per_family(self):
        asset = uc.Asset("pkg", "https://e/pkg")
        cases = [
            ({"method": "Arch package"}, {"id": "arch"}, ["sudo", "pacman", "-U", "pkg"]),
            ({"method": "Debian package (.deb)"}, {"id": "ubuntu", "id_like": ["debian"]}, ["sudo", "apt", "install", "pkg"]),
            ({"method": "RPM package (.rpm)"}, {"id": "fedora"}, ["sudo", "dnf", "install", "pkg"]),
            ({"method": "RPM package (.rpm)"}, {"id": "opensuse-leap", "id_like": ["suse"]}, ["sudo", "zypper", "install", "pkg"]),
            ({"method": "Alpine package (.apk)"}, {"id": "alpine"}, ["sudo", "apk", "add", "pkg"]),
        ]
        for method, os_info, expected in cases:
            plan = uc.update_plan(method, os_info, asset)
            self.assertEqual(plan.kind, "command")
            self.assertEqual(plan.command, expected)
            self.assertIn(" ".join(expected), uc.update_hint(plan))

    def test_alpine_note_mentions_key(self):
        plan = uc.update_plan({"method": "Alpine package (.apk)"}, {"id": "alpine"}, uc.Asset("a.apk", "https://e/a"))
        self.assertIn("apk", plan.note.lower())
        self.assertIn("key", plan.note.lower())

    def test_unknown_rpm_family_manual(self):
        plan = uc.update_plan({"method": "RPM package (.rpm)"}, {"id": "unknown"}, uc.Asset("a.rpm", "https://e/a"))
        self.assertEqual(plan.kind, "manual")
        self.assertEqual(plan.reason, "unknown_distro")

    def test_pip_source_snap_manual_hints(self):
        pip = uc.update_plan({"method": "Python package (pip)"}, {}, None)
        self.assertEqual(pip.kind, "manual")
        self.assertIn("pipx", pip.hint)
        source = uc.update_plan({"method": "Source checkout"}, {}, None)
        self.assertEqual(source.kind, "manual")
        self.assertIn("git pull", source.hint)
        snap = uc.update_plan({"method": "Snap"}, {}, None)
        self.assertEqual(snap.kind, "manual")

    def test_unknown_method_manual(self):
        plan = uc.update_plan({"method": "Unknown"}, {}, None)
        self.assertEqual(plan.kind, "manual")

    def test_appimage_self_replace_plan_and_nonwritable_fallback(self):
        with tempfile.TemporaryDirectory(prefix="pp-appimage-") as tmp:
            root = Path(tmp)
            target = root / "PackagePurger.AppImage"
            target.write_text("old")
            asset = uc.Asset("package-purger-gui-1.0.3-x86_64.AppImage", "https://e/a")
            with mock.patch.dict(os.environ, {"APPIMAGE": str(target)}):
                plan = uc.update_plan({"method": "AppImage"}, {}, asset)
            self.assertEqual(plan.kind, "self_replace")
            self.assertEqual(plan.target, target)
            self.assertTrue(plan.writable)
            os.chmod(root, 0o555)
            try:
                with mock.patch.dict(os.environ, {"APPIMAGE": str(target)}):
                    plan = uc.update_plan({"method": "AppImage"}, {}, asset)
                self.assertEqual(plan.kind, "manual")
                self.assertEqual(plan.reason, "not_writable")
            finally:
                os.chmod(root, 0o755)

    def test_appimage_replace_and_backup_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="pp-replace-") as tmp:
            root = Path(tmp)
            target = root / "PackagePurger.AppImage"
            target.write_text("old")
            os.chmod(target, 0o755)
            new = root / "package-purger-gui-1.0.3-x86_64.AppImage"
            new.write_text("new")
            result = uc.replace_appimage(new, target)
            self.assertTrue(result.ok, result.message)
            self.assertEqual(target.read_text(), "new")
            self.assertEqual(target.stat().st_mode & 0o777, 0o755)
            self.assertFalse(new.exists())
            backup = uc.backup_path_for(target)
            self.assertTrue(backup.exists())
            self.assertEqual(backup.read_text(), "old")
            self.assertTrue(uc.cleanup_old_backup(target))
            self.assertFalse(backup.exists())
            self.assertFalse(uc.cleanup_old_backup(target))

    def test_appimage_replace_rejects_different_directory_and_missing(self):
        with tempfile.TemporaryDirectory(prefix="pp-replace-") as tmp:
            root = Path(tmp)
            target_dir = root / "a"
            new_dir = root / "b"
            target_dir.mkdir()
            new_dir.mkdir()
            target = target_dir / "App.AppImage"
            target.write_text("old")
            new = new_dir / "App.AppImage"
            new.write_text("new")
            result = uc.replace_appimage(new, target)
            self.assertFalse(result.ok)
            self.assertEqual(result.error, "not_same_directory")
            self.assertTrue(new.exists())
            self.assertEqual(target.read_text(), "old")
            self.assertEqual(uc.replace_appimage(new_dir / "missing", target).error, "missing_download")
            self.assertEqual(uc.replace_appimage(new, target_dir / "missing").error, "missing_target")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-cli-update-")
        self.old_config = os.environ.get("PACKAGE_PURGER_CONFIG")
        self.old_cache = os.environ.get("XDG_CACHE_HOME")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")
        os.environ["XDG_CACHE_HOME"] = str(Path(self.tmp.name) / "cache")

    def tearDown(self):
        self.tmp.cleanup()
        for key, old in (("PACKAGE_PURGER_CONFIG", self.old_config), ("XDG_CACHE_HOME", self.old_cache)):
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old

    def _run(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(cli, "setup_logging"), mock.patch.object(
            cli, "install_excepthook"
        ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli.main(argv)
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else 1
        return rc, out.getvalue(), err.getvalue()

    def test_version_flag(self):
        rc, out, err = self._run(["--version"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), f"Package Purger {cli.__version__}")
        self.assertEqual(err, "")

    def test_parser_update_check_options(self):
        args = cli.build_parser().parse_args(["update", "check", "--json", "--force"])
        self.assertEqual(args.command, "update")
        self.assertEqual(args.update_action, "check")
        self.assertTrue(args.json)
        self.assertTrue(args.force)

    def _result(self, **overrides):
        base = dict(
            ok=True,
            current="1.0.2",
            latest="1.0.3",
            available=True,
            release=uc.ReleaseInfo(
                "1.0.3",
                "v1.0.3",
                "https://github.com/CutTheMike/package-purger/releases/tag/v1.0.3",
                assets=[uc.Asset("package-purger-gui-1.0.3-1-any.pkg.tar.zst", "https://e/a")],
            ),
            asset=uc.Asset("package-purger-gui-1.0.3-1-any.pkg.tar.zst", "https://e/a"),
            method={"method": "Arch package", "detail": "1.0.2-1"},
            error=None,
            from_cache=False,
            checked_at="2026-12-22T12:00:00Z",
            message="",
        )
        base.update(overrides)
        return uc.CheckResult(**base)

    def test_update_check_json_update_available(self):
        result = self._result()
        with mock.patch.object(uc, "check_for_update", return_value=result) as check, mock.patch.object(
            cli.os_detect, "detect_os", return_value={"id": "arch", "family": "arch"}
        ):
            rc, out, err = self._run(["update", "check", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["current"], "1.0.2")
        self.assertEqual(data["latest"], "1.0.3")
        self.assertTrue(data["available"])
        self.assertIn("releases/tag/v1.0.3", data["url"])
        self.assertEqual(data["asset"], "package-purger-gui-1.0.3-1-any.pkg.tar.zst")
        self.assertEqual(data["method"], "Arch package")
        self.assertIsNone(data["error"])
        check.assert_called_once_with(force=False)

    def test_update_check_text_update_available(self):
        result = self._result()
        with mock.patch.object(uc, "check_for_update", return_value=result), mock.patch.object(
            cli.os_detect, "detect_os", return_value={"id": "arch", "family": "arch"}
        ):
            rc, out, err = self._run(["update", "check"])
        self.assertEqual(rc, 0, err)
        self.assertIn("Update available: v1.0.3", out)
        self.assertIn("https://github.com/CutTheMike/package-purger/releases/tag/v1.0.3", out)
        self.assertIn("sudo pacman -U", out)

    def test_update_check_up_to_date_and_force(self):
        result = uc.CheckResult(ok=True, current="1.0.2", latest="1.0.2", available=False, method={"method": "Unknown"})
        with mock.patch.object(uc, "check_for_update", return_value=result) as check:
            rc, out, err = self._run(["update", "check", "--force"])
        self.assertEqual(rc, 0, err)
        self.assertIn("Up to date (v1.0.2).", out)
        check.assert_called_once_with(force=True)

    def test_update_check_failure_exit_1_and_json(self):
        result = uc.CheckResult(ok=False, current="1.0.2", error="network", method={"method": "Unknown"})
        with mock.patch.object(uc, "check_for_update", return_value=result):
            rc, out, err = self._run(["update", "check"])
        self.assertEqual(rc, 1)
        self.assertIn("network", err)
        with mock.patch.object(uc, "check_for_update", return_value=result):
            rc, out, err = self._run(["update", "check", "--json"])
        self.assertEqual(rc, 1)
        data = json.loads(out)
        self.assertEqual(data["error"], "network")
        self.assertFalse(data["available"])

    def test_update_check_disabled_makes_no_network_call(self):
        config.save_gui_settings({"check_updates": False})
        with mock.patch.object(uc, "check_for_update") as check, mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("network call")
        ):
            rc, out, err = self._run(["update", "check"])
            rc_json, out_json, _ = self._run(["update", "check", "--json"])
        self.assertEqual(rc, 1)
        self.assertIn("disabled", err.lower())
        self.assertEqual(rc_json, 1)
        self.assertEqual(json.loads(out_json)["error"], "disabled")
        check.assert_not_called()


class SettingsKeyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pp-settings-update-")
        self.old = os.environ.get("PACKAGE_PURGER_CONFIG")
        os.environ["PACKAGE_PURGER_CONFIG"] = str(Path(self.tmp.name) / "config.json")

    def tearDown(self):
        self.tmp.cleanup()
        if self.old is None:
            os.environ.pop("PACKAGE_PURGER_CONFIG", None)
        else:
            os.environ["PACKAGE_PURGER_CONFIG"] = self.old

    def test_defaults(self):
        settings = config.gui_settings()
        self.assertIs(settings["check_updates"], True)
        self.assertEqual(settings["update_dismissed_version"], "")

    def test_save_and_clamp_new_keys(self):
        config.save_gui_settings({"check_updates": False, "update_dismissed_version": " v1.0.3 "})
        settings = config.gui_settings()
        self.assertIs(settings["check_updates"], False)
        self.assertEqual(settings["update_dismissed_version"], "1.0.3")

    def test_invalid_shapes_normalized(self):
        path = config.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"gui": {"check_updates": 0, "update_dismissed_version": 123}}))
        settings = config.gui_settings()
        self.assertIsInstance(settings["check_updates"], bool)
        self.assertIs(settings["check_updates"], False)
        self.assertEqual(settings["update_dismissed_version"], "")


if __name__ == "__main__":
    unittest.main()
