#!/usr/bin/env bash
# Build a pure-Python, version-agnostic .rpm for Package Purger WITHOUT rpmbuild.
#
# Two RPM paths are provided:
#   1. This script -> nfpm -> dist/package-purger-gui-<ver>-1.noarch.rpm   (single pkg; works anywhere; no rpmbuild)
#   2. Canonical Fedora spec -> packaging/rpm/package-purger.spec      (rpmbuild; GUI-only package-purger-gui)
#
# Pure-Python app + wheel + standard pip install; CLI + GUI entry points.
# Runtime needs host python3 + GTK4 + libadwaita + python3-gobject on the target.
# For the canonical `rpmbuild` artifact, build `python -m build --sdist` and use the .spec.
#
# Requirements (build host): python3, `nfpm` on PATH or NFPM=..., `tar`.
# NFPM=https://github.com/goreleaser/nfpm/releases  (single static binary)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

APP_NAME="package-purger-gui"
VERSION="$(python3 - "$ROOT" <<'PY'
import sys, pathlib
root = pathlib.Path(sys.argv[1])
# Phase 4: do not require Python >= 3.11 `tomllib` on the build host.
try:
    import tomllib
    print(tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]); sys.exit(0)
except Exception:
    pass
# `tomli` backport, then stdlib-free regex scan, then package fallback.
try:
    import tomli
    print(tomli.loads((root / "pyproject.toml").read_text())["project"]["version"]); sys.exit(0)
except Exception:
    pass
try:
    import re
    text = (root / "pyproject.toml").read_text()
    m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    if m:
        print(m.group(1)); sys.exit(0)
except Exception:
    pass
sys.path.insert(0, str(root))
try:
    from importlib.metadata import version as _v, PackageNotFoundError
    print(_v("package-purger")); sys.exit(0)
except Exception:
    pass
from package_purger import __version__
print(__version__)
PY
)"

ARCH="$(uname -m)"
case "$ARCH" in x86_64|amd64) ARCH=x86_64;; aarch64|arm64) ARCH=aarch64;; esac

NFPM="${NFPM:-$(command -v nfpm || true)}"
if [ -z "$NFPM" ]; then
    echo "error: nfpm not found on PATH (set NFPM=...)" >&2
    echo "       https://github.com/goreleaser/nfpm/releases" >&2
    exit 1
fi

RPM_DIR="$ROOT/packaging/rpm"
STAGE="$RPM_DIR/staging"
OUT_DIR="$ROOT/dist"
OUTPUT="${OUTPUT:-$OUT_DIR/$APP_NAME-$VERSION-1.noarch.rpm}"

mkdir -p "$OUT_DIR"
rm -rf "$STAGE"
mkdir -p "$STAGE/usr/share/package-purger" "$STAGE/usr/share/applications" "$STAGE/usr/share/icons" "$STAGE/usr/share/metainfo"

echo "==> Staging pure-Python package_purger (version $VERSION)"
# copy app source; exclude caches
tar -C "$ROOT" --exclude='__pycache__' --exclude='*.pyc' -cf - package_purger | tar -C "$STAGE/usr/share/package-purger" -xf -

# system data-files
cp "$ROOT/package_purger/data/com.packagepurger.Gui.desktop" "$STAGE/usr/share/applications/com.packagepurger.Gui.desktop"
cp "$ROOT/package_purger/data/com.packagepurger.Gui.metainfo.xml" "$STAGE/usr/share/metainfo/com.packagepurger.Gui.metainfo.xml"
if [ -d "$ROOT/package_purger/data/icons/hicolor" ]; then
    cp -r "$ROOT/package_purger/data/icons/hicolor/." "$STAGE/usr/share/icons/hicolor/"
fi
cp "$ROOT/LICENSE" "$STAGE/LICENSE"
cp "$ROOT/README.md" "$STAGE/README.md"
cp "$ROOT/docs/gui-settings-draft.md" "$STAGE/docs-gui-settings-draft.md"

echo "==> Building RPM with nfpm -> $OUTPUT"
( cd "$RPM_DIR" && NFPM_ARCH="${NFPM_ARCH:-noarch}" VERSION="$VERSION" "$NFPM" package -f nfpm.yaml -p rpm -t "$OUTPUT" --packager rpm )

# stamp version + arch into a generated copy is not needed; nfpm reads nfpm.yaml.
echo
echo "Built: $OUTPUT"
echo "Install on Fedora/RHEL: sudo dnf install ./$(basename "$OUTPUT")"
