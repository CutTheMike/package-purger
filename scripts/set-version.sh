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


# AppStream metainfo <releases> (GNOME Software); shipped in native packages
META="package_purger/data/com.packagepurger.Gui.metainfo.xml"
if [ -f "$META" ]; then
    ts="$(date -u '+%Y-%m-%d')"
    VER="$VERSION" TS="$ts" python3 - "$META" <<'PYEOF'
import os, re, sys, pathlib
p = pathlib.Path(sys.argv[1])
s = p.read_text()
ver = os.environ["VER"]
date = os.environ["TS"]
rel = f'<release version="{ver}" date="{date}"/>'
if "<releases>" in s:
    if re.search(r'<release\s+version="[^"]*"', s):
        s = re.sub(r'(<release\s+version=")[^"]*(")', rf'\g<1>{ver}\g<2>', s, count=1)
    else:
        s = s.replace("<releases>", "<releases>\n    " + rel, 1)
else:
    s = s.replace("</component>", "  <releases>\n    " + rel + "\n  </releases>\n</component>", 1)
p.write_text(s)
PYEOF
fi

echo "stamped version $VERSION"
