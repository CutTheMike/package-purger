#!/usr/bin/env bash
# Build a self-contained GTK4/libadwaita GUI AppImage with Python + PyGObject.
# The resulting image needs no host app runtime; it still operates on the host
# package manager/database, privilege helper, display server, and kernel.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_NAME="package-purger-gui"
PYTHON="${PYTHON:-python3}"
LINUXDEPLOY="${LINUXDEPLOY:-linuxdeploy}"
APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
LINUXDEPLOY_PLUGIN_GTK="${LINUXDEPLOY_PLUGIN_GTK:-}"
OUT_DIR="${OUT_DIR:-$ROOT/dist}"

for tool in "$PYTHON" "$LINUXDEPLOY" "$APPIMAGETOOL" pkg-config glib-compile-schemas patchelf; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "error: required build tool not found on PATH: $tool" >&2
        exit 1
    fi
done
if ! "$PYTHON" -m pip --version >/dev/null 2>&1; then
    echo "error: $PYTHON has no pip module; install pip on the build host" >&2
    exit 1
fi
if ! "$PYTHON" -c 'import gi' >/dev/null 2>&1; then
    echo "error: build host PyGObject (gi) not found for $PYTHON" >&2
    exit 1
fi
if ! pkg-config --exists gtk4 libadwaita-1; then
    echo "error: build host GTK4 + libadwaita development files not found" >&2
    exit 1
fi

VERSION="$("$PYTHON" - "$ROOT" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
print(tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"])
PY
)"

PY_VERSION="$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
PY_BIN="$("$PYTHON" -c 'import sys; print(sys.executable)')"
PY_BIN="$(readlink -f "$PY_BIN")"
PY_STDLIB="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"
PY_SITE="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
PY_LIBDIR="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_config_var("LIBDIR") or "")')"
PY_LIBRARY="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_config_var("LDLIBRARY") or "")')"
PY_SONAME="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_config_var("INSTSONAME") or "")')"
GI_DIR="$("$PYTHON" -c 'import gi; from pathlib import Path; print(Path(gi.__file__).parent)')"
ADWAITA_LIBDIR="$(pkg-config --variable=libdir libadwaita-1)"
ADWAITA_LIB="$ADWAITA_LIBDIR/libadwaita-1.so.0"

# Bundle the host glibc + dynamic loader. The AppImage type-2 runtime is
# independent, but Python and GTK still need a compatible libc. Building on a
# rolling Arch host must not leak its newer GLIBC_* requirements into another
# distro. Keep the app's own libc first; system NSS modules still come from the
# target host. This does not make AppImage work on every CPU/kernel/display.
LD_SO="$(ldd "$PY_BIN" | grep -oE '/[^[:space:]]*ld-linux[^[:space:]]*' | head -n 1 || true)"
if [[ -z "$LD_SO" ]]; then
    case "$(uname -m)" in
        x86_64|amd64) LD_SO=/lib64/ld-linux-x86-64.so.2 ;;
        aarch64|arm64) LD_SO=/lib/ld-linux-aarch64.so.1 ;;
    esac
fi
LD_SO="$(readlink -f "$LD_SO" || true)"
LIBC_PATH="$(ldd "$PY_BIN" | awk '$1 == "libc.so.6" { print $3; exit }')"
LIBM_PATH="$(ldd "$PY_BIN" | awk '$1 == "libm.so.6" { print $3; exit }')"
if [[ ! -f "$LD_SO" || ! -f "$LIBC_PATH" || ! -f "$LIBM_PATH" ]]; then
    echo "error: glibc dynamic loader, libc.so.6, and libm.so.6 are required on the glibc build host" >&2
    exit 1
fi
LD_SO_NAME="$(basename "$LD_SO")"
NSS_DIR="$(dirname "$LIBC_PATH")"

case "$(uname -m)" in
    x86_64|amd64) ARCH="x86_64" ;;
    aarch64|arm64) ARCH="aarch64" ;;
    *) ARCH="$(uname -m)" ;;
esac

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT
APPDIR="$WORK_DIR/AppDir"
APP_BIN="$APPDIR/usr/bin"
APP_LIB="$APPDIR/usr/lib"
APP_SITE="$APP_LIB/python$PY_VERSION/site-packages"
OUTPUT="${OUTPUT:-$OUT_DIR/$APP_NAME-$VERSION-$ARCH.AppImage}"
CUSTOM_APPRUN="$WORK_DIR/AppRun"

mkdir -p "$APP_BIN" "$APP_SITE" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor" "$APPDIR/usr/share/metainfo" "$OUT_DIR"

cp "$PY_BIN" "$APP_BIN/python$PY_VERSION.elf"
cp -a "$PY_STDLIB" "$APP_LIB/"
rm -rf "$APP_SITE"
mkdir -p "$APP_SITE"
find "$APP_LIB/python$PY_VERSION" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$APP_LIB/python$PY_VERSION" -type f -name '*.pyc' -delete
find "$APP_LIB/python$PY_VERSION" -maxdepth 2 -name '_tkinter*' -delete
rm -rf "$APP_LIB/python$PY_VERSION/tkinter" "$APP_LIB/python$PY_VERSION/idlelib"

if [[ -n "$PY_LIBDIR" && -n "$PY_LIBRARY" && -f "$PY_LIBDIR/$PY_LIBRARY" ]]; then
    cp -L "$PY_LIBDIR/$PY_LIBRARY" "$APP_LIB/${PY_SONAME:-$PY_LIBRARY}"
fi

# Compile bundled translation catalogs before packaging.
if [[ -x "$ROOT/scripts/compile-locales.sh" ]]; then
    bash "$ROOT/scripts/compile-locales.sh"
fi

"$PYTHON" -m pip install "$ROOT" \
    --no-deps --no-index --no-build-isolation --no-compile \
    --target "$APP_SITE"
cp -a "$GI_DIR" "$APP_SITE/gi"
if [[ -d "$PY_SITE/cairo" ]]; then
    cp -a "$PY_SITE/cairo" "$APP_SITE/cairo"
fi

cp "$ROOT/LICENSE" "$APPDIR/LICENSE"
cp "$ROOT/README.md" "$APPDIR/README.md"
cp "$ROOT/package_purger/data/icons/hicolor/256x256/apps/package-purger.png" "$APPDIR/package-purger.png"
cp "$ROOT/package_purger/data/icons/hicolor/256x256/apps/package-purger.png" "$APPDIR/com.packagepurger.Gui.png"
cp -a "$ROOT/package_purger/data/icons/hicolor/." "$APPDIR/usr/share/icons/hicolor/"
# AppStream metainfo (silences appimagetool; appstreamcli-validate ready). Bundled copy also ships in package data.
if [[ -f "$ROOT/package_purger/data/com.packagepurger.Gui.metainfo.xml" ]]; then
    cp "$ROOT/package_purger/data/com.packagepurger.Gui.metainfo.xml" "$APPDIR/usr/share/metainfo/com.packagepurger.Gui.metainfo.xml"
fi
if [[ -d /usr/share/icons/Adwaita ]]; then
    cp -a /usr/share/icons/Adwaita "$APPDIR/usr/share/icons/"
fi

cat > "$APPDIR/com.packagepurger.Gui.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Package Purger
Comment=Remove packages and their leftover files
Exec=AppRun
Icon=com.packagepurger.Gui
Terminal=false
Categories=System;
StartupNotify=true
StartupWMClass=com.packagepurger.Gui
EOF
cp "$APPDIR/com.packagepurger.Gui.desktop" "$APPDIR/usr/share/applications/com.packagepurger.Gui.desktop"

cat > "$CUSTOM_APPRUN" <<EOF
#!/bin/sh
set -eu

if [ -z "\${APPDIR:-}" ]; then
    APPDIR=\$(CDPATH= cd -- "\$(dirname -- "\$0")" && pwd)
fi
export APPDIR

APP_LIB="\$APPDIR/usr/lib"
APP_SITE="\$APP_LIB/python$PY_VERSION/site-packages"
export PYTHONHOME="\$APPDIR/usr"
export PYTHONPATH="\$APP_SITE\${PYTHONPATH:+:\$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1
export PATH="\$APPDIR/usr/bin\${PATH:+:\$PATH}"
# Standalone stdio MCP server; no GUI display or GTK initialization.
if [ "\${1:-}" = "--mcp" ]; then
    shift
    exec "\$APPDIR/usr/bin/python$PY_VERSION" -m package_purger.mcp "\$@"
fi
# Bundle libadwaita/GTK4 + Adwaita stylesheets + icons + typelibs. linuxdeploy
# (gtk plugin) drops hooks in apprun-hooks; source them. Prefer bundled over host.
for _hook in "\$APPDIR"/apprun-hooks/*.sh; do
    [ -f "\$_hook" ] && . "\$_hook"
done
export XDG_DATA_DIRS="\$APPDIR/usr/share\${XDG_DATA_DIRS:+:\$XDG_DATA_DIRS}"
export GI_TYPELIB_PATH="\$APP_LIB/girepository-1.0\${GI_TYPELIB_PATH:+:\$GI_TYPELIB_PATH}"
# linuxdeploy-plugin-gtk forces GTK_THEME=Adwaita; libadwaita apps must NOT inherit
# it or app theming + AdwStyleManager break. Let libadwaita pick the theme.
unset GTK_THEME
# Do NOT force GTK_EXE_PREFIX=\$APPDIR/usr: it makes GLib look for
# `gio-launch-desktop` in the appimage, which is not bundled, breaking
# Gio.AppInfo.launch_default_for_uri (About support links). Use system.
unset GTK_EXE_PREFIX
export GTK_PATH="\$APPDIR/usr/lib/gtk-4.0\${GTK_PATH:+:\$GTK_PATH}"
export GSETTINGS_SCHEMA_DIR="\$APPDIR/usr/share/glib-2.0/schemas\${GSETTINGS_SCHEMA_DIR:+:\$GSETTINGS_SCHEMA_DIR}"
# Source hooks first (they set GDK_BACKEND=x11); prefer Wayland, fall back to
# X11/XWayland, permit explicit override. GTK4 supports native Wayland.
export GDK_BACKEND="\${PACKAGE_PURGER_GDK_BACKEND:-wayland,x11}"

exec "\$APPDIR/usr/bin/python$PY_VERSION" -m package_purger.gui "\$@"
EOF
chmod 0755 "$CUSTOM_APPRUN"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPDIR/com.packagepurger.Gui.desktop"
fi

LINUXDEPLOY_REAL="$(command -v "$LINUXDEPLOY")"
LINUXDEPLOY_REAL="$(readlink -f "$LINUXDEPLOY_REAL")"
LINUXDEPLOY_DIR="$(dirname "$LINUXDEPLOY_REAL")"
export PATH="$LINUXDEPLOY_DIR:$PATH"
if [[ -n "$LINUXDEPLOY_PLUGIN_GTK" ]]; then
    PLUGIN_REAL="$(readlink -f "$LINUXDEPLOY_PLUGIN_GTK")"
    if [[ ! -f "$PLUGIN_REAL" ]]; then
        echo "error: GTK linuxdeploy plugin not found: $LINUXDEPLOY_PLUGIN_GTK" >&2
        exit 1
    fi
    ln -s "$PLUGIN_REAL" "$WORK_DIR/linuxdeploy-plugin-gtk.sh"
    export PATH="$WORK_DIR:$PATH"
fi

APPIMAGETOOL_REAL="$(command -v "$APPIMAGETOOL")"
export PATH="$(dirname "$(readlink -f "$APPIMAGETOOL_REAL")"):$PATH"
export DEPLOY_GTK_VERSION=4
export APPIMAGE_EXTRACT_AND_RUN=1
export ARCH="$ARCH"

LIBRARY_ARGS=(--library="$ADWAITA_LIB")

# linuxdeploy's default exclude list keeps these "system" libraries out of the
# AppDir, but minimal Debian/Ubuntu images lack fribidi, harfbuzz, fontconfig
# (and occasionally freetype). GTK/Pango need them at startup, so bundle them
# explicitly for a truly self-contained runtime.
add_runtime_library() { # pkg-config name soname
    local pkg="$1" soname="$2" libdir candidate
    libdir="$(pkg-config --variable=libdir "$pkg" 2>/dev/null || true)"
    candidate=""
    if [[ -n "$libdir" && -f "$libdir/$soname" ]]; then
        candidate="$libdir/$soname"
    fi
    if [[ -z "$candidate" ]]; then
        candidate="$(ldconfig -p 2>/dev/null | awk -v n="$soname" '$1 == n { print $NF; exit }' || true)"
    fi
    if [[ -z "$candidate" || ! -f "$candidate" ]]; then
        echo "error: required runtime library not found: $soname (pkg-config $pkg)" >&2
        exit 1
    fi
    LIBRARY_ARGS+=(--library="$candidate")
}
add_soname_library() { # soname
    local soname="$1" candidate
    candidate="$(ldconfig -p 2>/dev/null | awk -v n="$soname" '$1 == n { print $NF; exit }' || true)"
    if [[ -z "$candidate" || ! -f "$candidate" ]]; then
        echo "error: required runtime library not found: $soname" >&2
        exit 1
    fi
    LIBRARY_ARGS+=(--library="$candidate")
}
add_runtime_library fribidi libfribidi.so.0
add_runtime_library harfbuzz libharfbuzz.so.0
add_runtime_library fontconfig libfontconfig.so.1
add_runtime_library freetype2 libfreetype.so.6
# Bundled libicuuc comes from the build host and needs the build host's newer
# libstdc++ symbols (e.g. GLIBCXX_3.4.30); linuxdeploy blacklists both, so add
# them explicitly for older hosts such as RHEL 9.
add_soname_library libstdc++.so.6
add_soname_library libgcc_s.so.1

if [[ -n "$PY_SONAME" && -f "$APP_LIB/$PY_SONAME" ]]; then
    LIBRARY_ARGS+=(--library="$APP_LIB/$PY_SONAME")
fi
WAYLAND_CLIENT=
if pkg-config --exists wayland-client; then
    WAYLAND_CLIENT="$(pkg-config --variable=libdir wayland-client)/libwayland-client.so.0"
fi
if [[ -n "$WAYLAND_CLIENT" && -f "$WAYLAND_CLIENT" ]]; then
    LIBRARY_ARGS+=(--library="$WAYLAND_CLIENT")
fi

"$LINUXDEPLOY_REAL" \
    --appdir="$APPDIR" \
    --executable="$APP_BIN/python$PY_VERSION.elf" \
    --desktop-file="$APPDIR/com.packagepurger.Gui.desktop" \
    --icon-file="$APPDIR/com.packagepurger.Gui.png" \
    --icon-filename=com.packagepurger.Gui \
    --custom-apprun="$CUSTOM_APPRUN" \
    --deploy-deps-only="$APPDIR/usr" \
    "${LIBRARY_ARGS[@]}" \
    --plugin=gtk

# linuxdeploy copies every typelib. This application explicitly requires GTK4;
# remove the inert GTK3 typelib so inspection cannot imply a GTK3 fallback.
rm -f "$APP_LIB/girepository-1.0/Gtk-3.0.typelib"

# Use the bundled dynamic loader for every Python launch, including the
# sys.executable helper invoked by package_purger.mcp. The wrapper name passed
# as argv[0] is the public sys.executable value, not the underlying ELF name.
cp -L "$LD_SO" "$APP_LIB/$LD_SO_NAME"
cp -L "$LIBC_PATH" "$APP_LIB/libc.so.6"
cp -L "$LIBM_PATH" "$APP_LIB/libm.so.6"
for nss_lib in libnss_files.so.2 libnss_dns.so.2 libnss_compat.so.2 libresolv.so.2; do
    if [[ -f "$NSS_DIR/$nss_lib" ]]; then
        cp -L "$NSS_DIR/$nss_lib" "$APP_LIB/$nss_lib"
    fi
done

cat > "$APP_BIN/python$PY_VERSION" <<EOF
#!/bin/sh
set -eu

if [ -z "\${APPDIR:-}" ]; then
    APPDIR=\$(CDPATH= cd -- "\$(dirname -- "\$0")/../.." && pwd)
fi
APP_LIB="\$APPDIR/usr/lib"
PY_VERSION=$PY_VERSION
APP_SITE="\$APP_LIB/python\$PY_VERSION/site-packages"
export PYTHONHOME="\$APPDIR/usr"
export PYTHONPATH="\$APP_SITE\${PYTHONPATH:+:\$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1
exec "\$APP_LIB/$LD_SO_NAME" \
    --argv0 "\$APPDIR/usr/bin/python\$PY_VERSION" \
    --library-path "\$APP_LIB" \
    "\$APPDIR/usr/bin/python\$PY_VERSION.elf" "\$@"
EOF
chmod 0755 "$APP_BIN/python$PY_VERSION"

# No bytecode caches in the shipped image: copied gi/cairo trees carry the
# build host's __pycache__; runtime sets PYTHONDONTWRITEBYTECODE=1.
find "$APPDIR" -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
find "$APPDIR" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete 2>/dev/null || true

rm -f "$OUTPUT"
APPIMAGE_EXTRACT_AND_RUN=1 ARCH="$ARCH" "$APPIMAGETOOL_REAL" "$APPDIR" "$OUTPUT"

printf 'Built: %s\n' "$OUTPUT"
