#!/usr/bin/env bash
# Phase 5: stamp version X.Y.Z everywhere (version source: git tag vX.Y.Z -> pyproject -> metadata -> __version__).
#   scripts/set-version.sh 1.0.0
# In CI: scripts/set-version.sh "${GITHUB_REF_NAME#v}"
set -euo pipefail

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
    echo "usage: scripts/set-version.sh X.Y.Z" >&2
    exit 1
fi
# strip leading v
VERSION="${VERSION#v}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! printf '%s' "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$'; then
    echo "error: not a semver-like version: $VERSION" >&2
    exit 1
fi

sed_ver() { # file pattern
    local f="$1" pat="$2"
    [ -f "$f" ] || return 0
    sed -i -E "$pat" "$f"
}

# pyproject
sed_ver pyproject.toml 's/^version = "[^"]*"/version = "'"$VERSION"'"/'

# in-source fallback __version__
sed_ver package_purger/__init__.py 's/_FALLBACK_VERSION = "[^"]*"/_FALLBACK_VERSION = "'"$VERSION"'"/'

# RPM
for spec in packaging/rpm/package-purger.spec packaging/suse/package-purger.spec; do
    [ -f "$spec" ] && sed_ver "$spec" 's/^(Version:[[:space:]]+).*/\1'"$VERSION"'/'
done

# nfpm
sed_ver packaging/rpm/nfpm.yaml 's/^version:.*/version: ${VERSION}/'  # nfpm reads VERSION env; keep, ensure line exists

# Arch
[ -f packaging/arch/PKGBUILD ] && sed_ver packaging/arch/PKGBUILD 's/(pkgver=)[^\n]*/\1'"$VERSION"'/'
if [ -f packaging/arch/.SRCINFO ]; then
    sed -i -E 's/[0-9]+\.[0-9]+\.[0-9]+/'"$VERSION"'/g' packaging/arch/.SRCINFO
fi

# Alpine
sed_ver packaging/alpine/APKBUILD 's/^pkgver=.*/pkgver='"$VERSION"'/'

# Debian changelog (prepend entry if version differs; caller still reviews)
if [ -f packaging/debian/debian/changelog ]; then
    cur="$(head -1 packaging/debian/debian/changelog | sed -E 's/^[^(]*\(([^-]+).*/\1/')"
    if [ "$cur" != "$VERSION" ]; then
        ts="$(date -u '+%a, %d %b %Y %H:%M:%S +0000')"
        tmp="$(mktemp)"
        {
            echo "package-purger-gui ($VERSION-1) unstable; urgency=medium"
            echo
            echo "  * v$VERSION."
            echo
            echo " -- cutthemike <cutthemike@users.noreply.github.com>  $ts"
            echo
            cat packaging/debian/debian/changelog
        } > "$tmp"
        cat "$tmp" > packaging/debian/debian/changelog
        rm -f "$tmp"
    fi
fi


# AppStream metainfo <releases> (GNOME Software); shipped in native packages.
# The release date comes from the matching CHANGELOG.md heading (or
# RELEASE_DATE); the release description comes from RELEASE_DESCRIPTION or is
# kept when the release already has one. The updated XML must stay valid.
META="package_purger/data/com.packagepurger.Gui.metainfo.xml"
if [ -f "$META" ]; then
    VER="$VERSION" python3 - "$META" "$ROOT/CHANGELOG.md" <<'PYEOF'
import datetime
import os
import pathlib
import re
import sys
from xml.etree import ElementTree

p = pathlib.Path(sys.argv[1])
changelog = pathlib.Path(sys.argv[2])
ver = os.environ["VER"]

date = os.environ.get("RELEASE_DATE", "").strip()
if not date and changelog.is_file():
    pattern = rf"^##\s+\[?{re.escape(ver)}\]?\s+-\s+(\d{{4}}-\d{{2}}-\d{{2}})\s*$"
    match = re.search(pattern, changelog.read_text(encoding="utf-8"), re.MULTILINE)
    if match:
        date = match.group(1)

description = os.environ.get("RELEASE_DESCRIPTION", "").strip()
s = p.read_text(encoding="utf-8")

def xml_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def release_block(version: str, release_date: str, desc: str) -> str:
    return (
        f'    <release version="{version}" date="{release_date}">\n'
        "      <description>\n"
        f"        <p>{xml_text(desc)}</p>\n"
        "      </description>\n"
        "    </release>"
    )

if "<releases>" not in s or "</releases>" not in s:
    fallback_date = date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    fallback_desc = description or f"Release {ver}."
    block = f"  <releases>\n{release_block(ver, fallback_date, fallback_desc)}\n  </releases>"
    s = s.replace("</component>", block + "\n</component>", 1)
else:
    rel_match = re.search(
        rf'(<release\s+version="{re.escape(ver)}"\s+date=")([^"]*)("\s*)(/>|>(.*?)</release>)',
        s,
        re.DOTALL,
    )
    if rel_match:
        old_body = rel_match.group(5) if rel_match.group(4) != "/>" else ""
        new_date = date or rel_match.group(2)
        desc_match = re.search(r"<description>(.*?)</description>", old_body, re.DOTALL)
        if desc_match and desc_match.group(1).strip() and not description:
            body = old_body
        else:
            body = (
                "\n      <description>\n        <p>"
                + xml_text(description or f"Release {ver}.")
                + "</p>\n      </description>\n    "
            )
        replacement = rel_match.group(1) + new_date + rel_match.group(3) + ">" + body + "</release>"
        s = s[: rel_match.start()] + replacement + s[rel_match.end() :]
    else:
        new_date = date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        new_desc = description or f"Release {ver}."
        block = release_block(ver, new_date, new_desc)
        s = s.replace("<releases>", "<releases>\n" + block, 1)

try:
    ElementTree.fromstring(s)
except ElementTree.ParseError as exc:
    raise SystemExit(f"error: metainfo XML invalid after stamping: {exc}")
p.write_text(s, encoding="utf-8")
PYEOF
fi

echo "stamped version $VERSION"
