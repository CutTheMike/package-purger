#!/bin/sh
# distro-dummy-test.sh — destructive dummy-package purge check.
#
# Runs INSIDE a disposable container (never on the host). Installs a harmless
# test package, creates extra leftover files it does not own, runs the purge
# workflow, then verifies removal and trash/quarantine recovery.
#
# Environment (set by scripts/distro-test.sh):
#   PYTHON_CMD      interpreter to use (default python3)
#   PKG_KIND        arch | debian | fedora | suse | alpine
#   HOME            /work/home (uid-1000 home mapped into the container)
set -eu

B="/work/dummy-build"
PY="${PYTHON_CMD:-python3}"
KIND="${PKG_KIND:?PKG_KIND is required}"
PKG="pp-dummy"

# openSUSE Tumbleweed 20261201 rpm-build/libLua ABI mismatch prevents rpmbuild
# (rpm needs Lua 5.4, librpmbuild links Lua 5.5 in the same process). Use the
# tiny repository `hello` package as the harmless test package there.
if [ "$KIND" = "suse" ]; then
    PKG="hello"
fi

export HOME=/work/home
export XDG_DATA_HOME=/work/home/.local/share
export XDG_CONFIG_HOME=/work/home/.config
export XDG_STATE_HOME=/work/home/.local/state
export XDG_CACHE_HOME=/work/home/.cache
export PYTHONPATH=/work/repo

rm -rf "$B"
mkdir -p "$B"

echo "== dummy package: build ($KIND, $PKG) =="
case "$KIND" in
    arch)
        command -v zstd >/dev/null 2>&1 || pacman -S --noconfirm --needed zstd >/dev/null
        mkdir -p "$B/pkg/usr/share/$PKG"
        echo "1.0" > "$B/pkg/usr/share/$PKG/version"
        cat > "$B/pkg/.PKGINFO" <<EOF
pkgname = $PKG
pkgver = 1.0-1
pkgdesc = package-purger disposable test package
url = https://example.invalid
builddate = 1700000000
packager = test
size = 1
arch = any
license = MIT
EOF
        ( cd "$B/pkg" && tar -cf - .PKGINFO usr ) | zstd -q -o "$B/$PKG-1.0-1-any.pkg.tar.zst"
        pacman -U --noconfirm "$B/$PKG-1.0-1-any.pkg.tar.zst" >/dev/null
        ;;
    debian)
        DEB="$B/deb"
        mkdir -p "$DEB/DEBIAN" "$DEB/usr/share/$PKG"
        echo "1.0" > "$DEB/usr/share/$PKG/version"
        cat > "$DEB/DEBIAN/control" <<EOF
Package: $PKG
Version: 1.0-1
Section: misc
Priority: optional
Architecture: all
Maintainer: Package Purger Test <test@example.invalid>
Description: disposable dummy package for package-purger tests
EOF
        dpkg-deb --build "$DEB" "$B/${PKG}_1.0-1_all.deb" >/dev/null
        dpkg -i "$B/${PKG}_1.0-1_all.deb" >/dev/null
        ;;
    fedora)
        command -v rpmbuild >/dev/null 2>&1 || dnf -q -y install rpm-build >/dev/null
        mkdir -p "$B/rpmbuild/SPECS"
        cat > "$B/rpmbuild/SPECS/$PKG.spec" <<'EOF'
Name: pp-dummy
Version: 1.0
Release: 1
Summary: package-purger disposable test package
License: MIT
BuildArch: noarch

%description
Disposable dummy package for package-purger container tests.

%install
mkdir -p %{buildroot}/usr/share/pp-dummy
echo 1.0 > %{buildroot}/usr/share/pp-dummy/version

%files
/usr/share/pp-dummy/version
EOF
        rpmbuild -bb --quiet --define "_topdir $B/rpmbuild" "$B/rpmbuild/SPECS/$PKG.spec" >/dev/null
        RPM="$B/rpmbuild/RPMS/noarch/$PKG-1.0-1.noarch.rpm"
        dnf -q -y install "$RPM" >/dev/null
        ;;
    suse)
        zypper -nq install -y "$PKG" >/dev/null
        ;;
    alpine)
        apk add --no-cache abuild >/dev/null
        abuild-keygen -a -n >/dev/null 2>&1
        key_pub="$(find "$HOME/.abuild" "$HOME/.config/abuild" -maxdepth 1 -name '*.rsa.pub' 2>/dev/null | head -n1)"
        [ -n "$key_pub" ] || { echo "abuild-keygen did not create an abuild public key" >&2; exit 1; }
        cp "$key_pub" /etc/apk/keys/
        mkdir -p "$B/abuild/$PKG"
        cat > "$B/abuild/$PKG/APKBUILD" <<'EOF'
pkgname=pp-dummy
pkgver=1.0
pkgrel=0
pkgdesc="disposable test package for package-purger"
url="https://example.invalid"
arch="noarch"
license="MIT"
source=""
options="!check"
builddir="$srcdir/$pkgname-$pkgver"
package() {
  mkdir -p "$pkgdir/usr/share/pp-dummy"
  echo 1.0 > "$pkgdir/usr/share/pp-dummy/version"
}
EOF
        ( cd "$B/abuild/$PKG" && abuild -r -d -F >/dev/null )
        # abuild 3.18 writes to $HOME/packages; newer abuild uses
        # ${XDG_DATA_HOME:-$HOME/.local/share}/abuild when XDG_DATA_HOME is set.
        APK_PKG="$(find "$HOME/packages" "${XDG_DATA_HOME:-$HOME/.local/share}/abuild" \
            -name "${PKG}-*.apk" 2>/dev/null | head -n1)"
        [ -n "$APK_PKG" ] || { echo "abuild did not produce $PKG apk" >&2; exit 1; }
        apk add --allow-untrusted "$APK_PKG" >/dev/null
        ;;
    *)
        echo "distro-dummy-test: unknown kind: $KIND" >&2
        exit 1
        ;;
esac

echo "== dummy package: installed =="
"$PY" - "$PKG" <<'PY'
import sys
from package_purger import pkgman

sys.exit(0 if pkgman.is_installed(sys.argv[1]) else 1)
PY

# Leftovers the package manager does not own: one system dir, one user dir.
mkdir -p "/opt/$PKG" "/work/home/.config/$PKG"
echo "system leftover data" > "/opt/$PKG/data.txt"
echo "user leftover config" > "/work/home/.config/$PKG/config.ini"

echo "== dummy package: purge via CLI =="
"$PY" -m package_purger remove "$PKG" --yes --no-snapshot >"$B/purge.log" 2>&1 || {
    cat "$B/purge.log" >&2
    echo "dummy purge command failed" >&2
    exit 1
}
cat "$B/purge.log"

echo "== dummy package: verify removal =="
if "$PY" - "$PKG" <<'PY'
import sys
from package_purger import pkgman

raise SystemExit(0 if pkgman.is_installed(sys.argv[1]) else 1)
PY
then
    echo "package $PKG is still installed after purge" >&2
    exit 1
fi
for leftover in "/opt/$PKG" "/work/home/.config/$PKG"; do
    if [ -e "$leftover" ]; then
        echo "leftover still present after purge: $leftover" >&2
        exit 1
    fi
done

echo "== dummy package: verify trash entries =="
"$PY" -m package_purger trash list >"$B/trash.log" 2>&1
cat "$B/trash.log"
grep -q "/opt/$PKG" "$B/trash.log" || { echo "missing quarantine entry for /opt/$PKG" >&2; exit 1; }
grep -q "/work/home/.config/$PKG" "$B/trash.log" || { echo "missing trash entry for user config" >&2; exit 1; }

echo "== dummy package: verify recovery =="
for original in "/opt/$PKG" "/work/home/.config/$PKG"; do
    "$PY" -m package_purger trash restore "$original" >"$B/restore.log" 2>&1 || {
        cat "$B/restore.log" >&2
        echo "restore failed for $original" >&2
        exit 1
    }
    cat "$B/restore.log"
done
grep -q "system leftover data" "/opt/$PKG/data.txt" || { echo "system leftover not restored" >&2; exit 1; }
grep -q "user leftover config" "/work/home/.config/$PKG/config.ini" || {
    echo "user config not restored" >&2
    exit 1
}

echo "== dummy package: PASS =="
