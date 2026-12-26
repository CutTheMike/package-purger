#!/usr/bin/env python3
"""Audit release artifacts for locale catalogs and update-flow asset names.

Usage:
    scripts/audit_artifacts.py [DIR] [--version X.Y.Z]

When DIR is omitted, the newest dist/release/v* directory is used. The audit
checks that every update-flow artifact name returned by update_check.py exists
in DIR, that SHA256SUMS covers the shipped artifacts, and that every format
contains the compiled gettext catalog
``package_purger/locale/<lang>/LC_MESSAGES/package-purger.mo`` and the
standalone MCP server module ``package_purger/mcp.py``.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from package_purger import update_check  # noqa: E402

_LOCALE_MO_RE = re.compile(r"(?:^|/)package_purger/locale/[^/]+/LC_MESSAGES/package-purger\.mo$")
_MCP_MODULE_RE = re.compile(r"(?:^|/)package_purger/mcp\.py$")
_TAR_SUFFIXES = (
    ".tar.gz",
    ".tgz",
    ".tar",
    ".tar.xz",
    ".tar.bz2",
    ".tar.zst",
    ".pkg.tar.zst",
    ".apk",
)


def expected_update_assets(version: str) -> dict[str, str]:
    """Return the update-flow artifact names for *version*, keyed by kind."""
    return {
        "appimage": f"package-purger-gui-{version}-x86_64.AppImage",
        "debian": f"package-purger-gui_{version}-1_all.deb",
        "fedora": f"package-purger-gui-{version}-1.fedora.noarch.rpm",
        "suse": f"package-purger-gui-{version}-1.suse.noarch.rpm",
        "arch": f"package-purger-gui-{version}-1-any.pkg.tar.zst",
        "alpine": f"package-purger-gui-{version}-r0-noarch.apk",
    }


def expected_source_asset(version: str) -> str:
    return f"package-purger-gui-{version}-source.zip"


def verify_asset_mapping(version: str) -> list[str]:
    """Ensure update_check.select_asset selects every expected release name."""
    assets = {name: update_check.Asset(name, f"https://example.test/{name}") for name in expected_update_assets(version).values()}
    assets[update_check.SUMS_ASSET_NAME] = update_check.Asset(
        update_check.SUMS_ASSET_NAME, f"https://example.test/{update_check.SUMS_ASSET_NAME}"
    )
    release = update_check.ReleaseInfo(
        version=version,
        tag=f"v{version}",
        html_url=f"https://github.com/{update_check.REPO}/releases/tag/v{version}",
        assets=list(assets.values()),
    )
    expected = expected_update_assets(version)
    cases = [
        ("appimage", {"method": "AppImage"}, {}),
        ("debian", {"method": "Debian package (.deb)"}, {"id": "ubuntu"}),
        ("fedora", {"method": "RPM package (.rpm)"}, {"id": "fedora"}),
        ("suse", {"method": "RPM package (.rpm)"}, {"id": "opensuse-tumbleweed"}),
        ("arch", {"method": "Arch package"}, {"id": "arch"}),
        ("alpine", {"method": "Alpine package (.apk)"}, {"id": "alpine"}),
    ]
    failures: list[str] = []
    for kind, method_info, os_info in cases:
        asset = update_check.select_asset(release, method_info, os_info)
        selected = asset.name if asset is not None else None
        if selected != expected[kind]:
            failures.append(f"select_asset({kind}) selected {selected!r}, expected {expected[kind]!r}")
    for name in list(expected.values()) + [expected_source_asset(version)]:
        if update_check.validate_asset_name(name) != name:
            failures.append(f"update_check.validate_asset_name rejected {name!r}")
    if update_check.select_asset(release, {"method": "pip"}, {"id": "arch"}) is not None:
        failures.append("select_asset(pip) must return None")
    return failures


def _run(args: list[str], *, input_bytes: bytes | None = None) -> str:
    proc = subprocess.run(args, input=input_bytes, capture_output=True, check=False, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed rc={proc.returncode}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout.decode("utf-8", errors="replace")


def _listing_from_zip(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def _listing_from_tar(path: Path) -> list[str]:
    with tarfile.open(path) as archive:
        return archive.getnames()


def _listing_from_deb(path: Path) -> list[str]:
    if shutil.which("dpkg-deb"):
        output = _run(["dpkg-deb", "-c", str(path)])
        return [line.split()[-1] for line in output.splitlines() if line.strip()]
    if shutil.which("ar") and shutil.which("bsdtar"):
        members = _run(["ar", "t", str(path)]).splitlines()
        data_member = next((m for m in members if m.startswith("data.tar")), "")
        if not data_member:
            raise RuntimeError(f"no data.tar member in {path.name}")
        data = subprocess.run(["ar", "p", str(path), data_member], capture_output=True, check=True, timeout=120).stdout
        output = _run(["bsdtar", "-tf", "-"], input_bytes=data)
        return [line for line in output.splitlines() if line]
    raise RuntimeError("neither dpkg-deb nor ar+bsdtar is available")


def _listing_from_rpm(path: Path) -> list[str]:
    if not shutil.which("rpm"):
        raise RuntimeError("rpm is not available")
    return [line for line in _run(["rpm", "-qpl", str(path)]).splitlines() if line]


def _listing_from_appimage(path: Path) -> list[str]:
    if not shutil.which("unsquashfs"):
        raise RuntimeError("unsquashfs is not available")
    offset: str | None = None
    if path.stat().st_mode & 0o111:
        proc = subprocess.run([str(path), "--appimage-offset"], capture_output=True, check=False, timeout=30)
        if proc.returncode == 0:
            offset = proc.stdout.decode("utf-8", errors="replace").strip()
    args = ["unsquashfs"]
    if offset:
        args.extend(["-o", offset])
    args.extend(["-l", str(path)])
    try:
        lines = _run(args).splitlines()
    except RuntimeError:
        if not offset:
            raise
        lines = _run(["unsquashfs", "-l", str(path)]).splitlines()
    # unsquashfs prints a banner line first.
    return lines[1:] if lines else []


def artifact_listing(path: Path) -> list[str]:
    name = path.name
    if name.endswith((".zip", ".whl")):
        return _listing_from_zip(path)
    if name.endswith(".AppImage"):
        return _listing_from_appimage(path)
    if name.endswith(".deb"):
        return _listing_from_deb(path)
    if name.endswith(".rpm"):
        return _listing_from_rpm(path)
    if name.endswith(_TAR_SUFFIXES):
        return _listing_from_tar(path)
    raise RuntimeError(f"unknown artifact format: {name}")


def has_locale_catalog(entries: list[str]) -> bool:
    return any(_LOCALE_MO_RE.search(entry) for entry in entries)


def has_mcp_module(entries: list[str]) -> bool:
    return any(_MCP_MODULE_RE.search(entry) for entry in entries)


def audit_artifact(path: Path) -> tuple[bool, str]:
    """Return (ok, detail) for one artifact's locale catalog and MCP module."""
    if not path.is_file():
        return False, "missing"
    try:
        entries = artifact_listing(path)
    except Exception as exc:
        return False, f"could not list artifact: {exc}"
    if not entries:
        return False, "empty artifact listing"
    missing = []
    if not has_locale_catalog(entries):
        missing.append("package_purger/locale/*/LC_MESSAGES/package-purger.mo")
    if not has_mcp_module(entries):
        missing.append("package_purger/mcp.py")
    if missing:
        return False, "no " + ", no ".join(missing)
    return True, f"compiled locale catalog and MCP module present ({len(entries)} entries)"


def _parse_sums(path: Path) -> set[str]:
    names: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        name = parts[1].strip()
        if name.startswith("*"):
            name = name[1:]
        names.add(name)
    return names


def audit_directory(directory: Path, version: str) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    if not directory.is_dir():
        return [("artifact-dir", False, f"missing directory: {directory}")]

    mapping_failures = verify_asset_mapping(version)
    results.append(
        (
            "update-asset-mapping",
            not mapping_failures,
            "; ".join(mapping_failures) if mapping_failures else "update_check.select_asset matches all release asset names",
        )
    )

    names = list(expected_update_assets(version).values()) + [expected_source_asset(version)]
    for name in names:
        ok, detail = audit_artifact(directory / name)
        results.append((name, ok, detail))

    sums_path = directory / "SHA256SUMS"
    if not sums_path.is_file():
        results.append(("SHA256SUMS", False, "missing"))
    else:
        try:
            entries = _parse_sums(sums_path)
        except OSError as exc:
            results.append(("SHA256SUMS", False, str(exc)))
        else:
            missing = [name for name in names if name not in entries]
            results.append(
                (
                    "SHA256SUMS",
                    not missing,
                    f"missing entries: {', '.join(missing)}" if missing else f"covers all {len(names)} release artifacts",
                )
            )
    return results


def newest_release_dir() -> Path | None:
    release_root = ROOT / "dist" / "release"
    candidates = sorted(path for path in release_root.glob("v*") if path.is_dir())
    for candidate in reversed(candidates):
        if any(candidate.iterdir()):
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit release artifacts for locale catalogs and update asset names.")
    parser.add_argument("dir", nargs="?", help="artifact directory (default: newest dist/release/v*)")
    parser.add_argument("--version", help="release version X.Y.Z (default: parse from pyproject.toml)")
    args = parser.parse_args(argv)

    directory = Path(args.dir) if args.dir else newest_release_dir()
    if directory is None:
        print("FAIL artifact-dir: no release artifact directory found", file=sys.stderr)
        return 1
    version = args.version
    if not version:
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject)
        if not match:
            print("FAIL version: could not read version from pyproject.toml", file=sys.stderr)
            return 1
        version = match.group(1)
    version = version[1:] if version[:1] in ("v", "V") else version

    results = audit_directory(directory, version)
    failed = 0
    for name, ok, detail in results:
        state = "PASS" if ok else "FAIL"
        print(f"{state}\t{name}\t{detail}")
        if not ok:
            failed += 1
    print(f"artifact audit: {len(results)} checks, {failed} failed (dir={directory}, version={version})")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
