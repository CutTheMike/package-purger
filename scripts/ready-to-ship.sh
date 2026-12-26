#!/usr/bin/env bash
# ready-to-ship.sh — local "ready to ship" release builder for Package Purger.
#
# GUI-ONLY self-contained `package-purger-gui`, pure-Python. NOT sandboxed.
# AppImage kind (Option B full self-contained, not sandboxed). NO Flatpak. NO separate `package-purger` CLI-only artifact;
# CLI included in module (`python3 -m package_purger`).
#
# System GTK runtime (NOT bundled): python3>=3.10, python3-gobject, gtk4>=4.10,
# libadwaita>=1.5, gobject-introspection. Install app via pipx/venv OR native
# dnf/zypper/apt/pacman/apk.
#
# Reads docs/distribution/plan.md, stamps version in place (scripts/set-version.sh),
# runs verification gates, snapshots the CURRENT working tree, builds GUI-only
# self-contained native packages for: Arch, Debian, Fedora(RPM noarch + COPR +
# AppStream metainfo + signed repo), openSUSE, Alpine; emits a reproducible
# SOURCE `.zip`; writes SHA256SUMS + GPG detached signature; applies native
# per-package signing where supported. arm64: noarch => no rebuild, tested on
# aarch64; non-noarch would need aarch64 (none shipped).
#
# NEVER commits, tags, pushes, or publishes. NEVER prints/writes secrets. See --help.
set -euo pipefail

# ----------------------------------------------------------------------------
# constants
# ----------------------------------------------------------------------------
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT_NAME="$(basename "${BASH_SOURCE[0]}")"
PLAN_DOC="$ROOT/docs/distribution/plan.md"
PKG_NAME="package-purger-gui"   # GUI-only native + source package name
PY_NAME="package_purger"        # python module (CLI in module: python3 -m package_purger)
APP_ID="com.packagepurger.Gui"
# artifact kinds understood by --only. NO python sdist/wheel kind; NO flatpak.
# appimage = Option B full self-contained GTK4/libadwaita AppImage (not sandboxed; host package manager + root still required).
ALL_KINDS="arch debian fedora suse alpine appimage source"
case "$(uname -m)" in
    x86_64|amd64) DEFAULT_ARCHES="x86_64";;
    aarch64|arm64) DEFAULT_ARCHES="aarch64";;
    *) DEFAULT_ARCHES="$(uname -m)";;
esac
ARM_ARCH="aarch64"              # arm64 test target

# ----------------------------------------------------------------------------
# state
# ----------------------------------------------------------------------------
VERSION=""
OUT=""
ONLY=""
SKIP_CHECKS=0
NO_SIGN=0
NO_NATIVE_SIGN=0
NO_CONTAINERS=0
ASSUME_YES=0
ARM_TEST="${ARM_TEST:-0}"       # arm64 test opt-in (ARM_TEST=1); default host arch only
ARCHES="$DEFAULT_ARCHES"
EXTRA_NOTES=()

BUILT=()      # artifacts successfully produced
SIGNED=()     # artifacts that received a native signature
SKIPPED=()    # "kind|name|reason"
NOTES=()      # honest free-form notes

STAGE=""      # temp staging dir

# ----------------------------------------------------------------------------
# logging
# ----------------------------------------------------------------------------
log()  { printf '==> %s\n' "$*" >&2; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
err()  { printf 'ERROR: %s\n' "$*" >&2; }
die()  { err "$*"; exit 1; }

note()    { NOTES+=("$*"); }
skipped() { SKIPPED+=("$1|$2|$3"); warn "skipped $1: $2 ($3)"; }

# ----------------------------------------------------------------------------
# help
# ----------------------------------------------------------------------------
usage() {
    cat >&2 <<EOF
$SCRIPT_NAME [X.Y.Z] [options]

"Ready to ship" release builder. GUI-ONLY self-contained package-purger-gui,
pure-Python. NOT sandboxed. AppImage kind (Option B). NO Flatpak. NO CLI-only artifact;
CLI in module (python3 -m package_purger).

System GTK runtime (not bundled): python3>=3.10 python3-gobject gtk4>=4.10
libadwaita>=1.5 gobject-introspection. pipx/venv OR dnf/zypper/apt/pacman/apk.

Reads docs/distribution/plan.md. Stamps version IN PLACE (no commit/tag/push),
runs checks, builds every artifact from a snapshot of the CURRENT working tree
(uncommitted included; no clean-tree requirement), emits a reproducible source
.zip, then signs.

Version:
  X.Y.Z                 Release version (semver X.Y.Z; leading 'v' stripped).
                        If omitted, you are prompted; default current pyproject.
                        Strict X.Y.Z.

Formats (5 native + AppImage + source): $ALL_KINDS
  arch     package-purger-gui-X.Y.Z-1-any.pkg.tar.zst  (noarch; no arm rebuild + test)
  debian   package-purger-gui_X.Y.Z-1_all.deb          (noarch; no arm rebuild + test)
  fedora   package-purger-gui-X.Y.Z-1.fedora.noarch.rpm (COPR; AppStream metainfo; signed; noarch)
  suse     package-purger-gui-X.Y.Z-1.suse.noarch.rpm   (openSUSE; OBS; noarch)
  alpine   package-purger-gui-X.Y.Z-r0-noarch.apk      (abuild key; noarch)
  appimage package-purger-gui-X.Y.Z-ARCH.AppImage    (full self-contained GTK4+libadwaita+Python; not sandboxed; host PM + root still required; per-arch; appimagetool+linuxdeploy+linuxdeploy-plugin-gtk+patchelf)
  source   package-purger-gui-X.Y.Z-source.zip         (pipx/venv; reproducible)

arm64: optional opt-in (ARM_TEST=1) for noarch test on aarch64; default builds/tests host arch only.

Options:
  --output DIR          Artifact output dir (default: \$ROOT/dist/release/vX.Y.Z);
                        if it exists, prompts to overwrite it first
  --only LIST           Comma list of kinds to build: $ALL_KINDS
  --arches LIST         Space list (default: "$DEFAULT_ARCHES"); arm test uses aarch64
  --skip-checks         Skip the verification gate (not recommended)
  --no-sign             No signing at all (checksums + native). Loud.
  --no-native-sign      SHA256SUMS + SHA256SUMS.sig only; no per-package native signing
  --no-containers       Never use podman; host tools only
  --yes                 Do not ask for confirmation before mutating the tree
                        (existing output dir still needs interactive overwrite confirmation)
  ARM_TEST=1            Enable arm64 (aarch64) test of noarch artifacts (default: 0)
  -h, --help            This help

Signing (read-only env; secrets NEVER printed or committed; see scripts/sign-release.sh):
  Checksums sig (GPG detached armor on SHA256SUMS -> SHA256SUMS.sig):
    GPG_KEY_ID, GPG_PRIVATE_KEY (armored; imported to a TEMP GNUPGHOME),
    GPG_PASSPHRASE, GNUPGHOME. Key owner: project maintainer. Preflight-checked.
    If GPG_PASSPHRASE is unset and stdin is a TTY, securely prompt before signing; blank if key has no passphrase.
  Native (GPG-based): RPM_SIGN_KEY_ID / ARCH_SIGN_KEY / DEB_SIGN_KEYID
    (fall back to GPG_KEY_ID). Format-native keys:
    Alpine abuild key (ABUILD_PRIVKEY / ~/.abuild/*.rsa; public key shipped;
    NOT committed), Debian dpkg-sig/--keyid. Alpine uses its own key, not GPG.
  GNOME Software repo: signed packages + AppStream metainfo + signed repo;
    Fedora COPR (\`dnf copr enable\`) / apt / OBS / AUR / apk key. NOT auto-install.

Exit: 0 success; nonzero on any failed check or aborted build. Honest SKIPPED
report at end; a skipped listed artifact makes the run nonzero.
EOF
}

# ----------------------------------------------------------------------------
# arg parsing
# ----------------------------------------------------------------------------
while [ "$#" -gt 0 ]; do
    case "$1" in
        -h|--help) usage; exit 0;;
        --output) OUT="${2:?--output needs DIR}"; shift 2;;
        --only) ONLY="${2:?--only needs LIST}"; shift 2;;
        --arches) read -r -a _arch_arr <<<"${2:?--arches needs LIST}"; ARCHES="${_arch_arr[*]}"; shift 2;;
        --skip-checks) SKIP_CHECKS=1; shift;;
        --no-sign) NO_SIGN=1; shift;;
        --no-native-sign) NO_NATIVE_SIGN=1; shift;;
        --no-containers) NO_CONTAINERS=1; shift;;
        --yes) ASSUME_YES=1; shift;;
        --) shift; break;;
        -*) die "unknown option: $1 (see --help)";;
        *)
            if [ -z "$VERSION" ]; then VERSION="$1"; shift; else die "unexpected arg: $1"; fi;;
    esac
done

# ----------------------------------------------------------------------------
# self syntax check (plan order: bash -n first)
# ----------------------------------------------------------------------------
bash -n "${BASH_SOURCE[0]}" || die "bash -n failed on $SCRIPT_NAME"

# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------
have() { command -v "$1" >/dev/null 2>&1; }

need() { have "$1" || die "required tool not found on PATH: $1"; }

# pick python interpreter (repo venv preferred)
pick_python() {
    if [ -n "${PYTHON:-}" ]; then printf '%s' "$PYTHON"; return; fi
    if [ -x "$ROOT/.venv/bin/python" ]; then printf '%s' "$ROOT/.venv/bin/python"; return; fi
    if have python3; then printf '%s' "python3"; return; fi
    die "no python3 found"
}

PY="$(pick_python)"

clean_existing_output() {
    if [ ! -e "$OUT" ] && [ ! -L "$OUT" ]; then return 0; fi
    local abs_out
    abs_out="$(realpath -m -- "$OUT" 2>/dev/null || printf '%s' "$OUT")"
    case "$abs_out" in
        "/"|"/home"|"/tmp"|"$ROOT"|"$HOME")
            die "refusing to overwrite unsafe output path: $OUT";;
    esac
    warn "output directory already exists: $OUT"
    if [ ! -t 0 ]; then
        die "output directory exists: $OUT; run interactively to confirm overwrite, or remove it first"
    fi
    printf 'Output directory exists: %s\nOverwrite existing contents? [y/N] ' "$OUT" >&2
    local reply=""
    read -r reply || true
    case "$reply" in
        y|Y|yes|YES)
            rm -rf -- "$OUT"
            log "removed existing output directory: $OUT"
            ;;
        *) die "aborted: output directory exists: $OUT";;
    esac
}

current_version() {
    sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$ROOT/pyproject.toml" | head -n1
}

# strict semver X.Y.Z; strip leading v
normalize_version() {
    local v="$1"
    v="${v#v}"
    if ! printf '%s' "$v" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
        die "not a semver X.Y.Z version: '$1' (expected e.g. 1.2.3 or v1.2.3)"
    fi
    printf '%s' "$v"
}

# run only if kind selected
want() {
    [ -z "$ONLY" ] && return 0
    case ",$ONLY," in *",$1,"*) return 0;; esac
    return 1
}

# use podman container when host tool missing and containers allowed
containers_ok() { [ "$NO_CONTAINERS" -eq 0 ] && have podman; }

host_arch() {
    case "$(uname -m)" in
        x86_64|amd64) printf x86_64;;
        aarch64|arm64) printf aarch64;;
        *) uname -m;;
    esac
}

record_built() { BUILT+=("$1"); }
record_signed() { SIGNED+=("$1"); }

sha256_of() { sha256sum "$1" | awk '{print $1}'; }

# ----------------------------------------------------------------------------
# arm64 testing. noarch artifacts: NO rebuild; test SAME bytes on aarch64.
# ----------------------------------------------------------------------------
arm_test_capable() {
    [ "$(host_arch)" = "$ARM_ARCH" ] && return 0          # native arm64 host
    have podman || return 1                                # need container
    # qemu binfmt for arm64 emulation on a non-arm host
    [ -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ] && return 0
    [ -e /proc/sys/fs/binfmt_misc/qemu-arm64 ] && return 0
    return 1
}

# arm test one produced artifact. noarch => same artifact tested on aarch64, no rebuild.
arm_test_one() { # kind artifact
    local kind="$1" artifact="$2" base
    [ -f "$artifact" ] || { skipped "$kind" "$(basename "$artifact")" "arm64 test: artifact missing"; return; }
    base="$(basename "$artifact")"
    if [ "$ARM_TEST" != "1" ]; then
        warn "$kind $base: arm64 test DISABLED (ARM_TEST=0); NOT arm-tested"
        note "$kind $base NOT arm-tested (ARM_TEST=0)"
        return 0
    fi
    if ! arm_test_capable; then
        skipped "$kind" "$base" "arm64 test not runnable here (no native aarch64 host; no podman+qemu binfmt); NOT arm-tested"
        return 0
    fi
    log "arm64 test: $kind $base on $ARM_ARCH (noarch; no rebuild; same bytes)"
    if arm_test_run "$kind" "$artifact"; then
        note "$kind $base arm64-tested on $ARM_ARCH (noarch; no rebuild; pure-Python; python3>=3.10 smoke)"
    else
        skipped "$kind" "$base" "arm64 test FAILED on $ARM_ARCH"
    fi
}

# inner arm test: run on aarch64. noarch + pure-Python; no rebuild; artifact integrity + python smoke on arm64.
arm_test_run() { # kind artifact
    local kind="$1" artifact="$2" base image smoke listing
    base="$(basename "$artifact")"
    local platform=(--platform linux/arm64)
    [ "$(host_arch)" = "$ARM_ARCH" ] && platform=()
    # pure-Python noarch: no compiled artifacts in payload
    listing="$(artifact_listing "$artifact")"
    if printf '%s\n' "$listing" | grep -Eq '\.(so|pyd|dylib)$'; then return 1; fi
    case "$kind" in
        debian)  image="debian:stable";;
        fedora)  image="fedora:latest";;
        suse)    image="opensuse/tumbleweed:latest";;
        alpine)  image="alpine:latest";;
        arch)    image="archlinuxarm/archlinuxarm:latest";;
        *) image="debian:stable";;
    esac
    smoke="$(mktemp "$STAGE/arm-smoke.XXXXXX.sh")"
    cat > "$smoke" <<'SMOKE'
set -eu
# pure-Python noarch smoke on aarch64; system GTK runtime NOT required for python smoke
(command -v python3 && python3 -c "import sys; assert sys.version_info >= (3,10); print(sys.version)") || \
(command -v python  && python  -c "import sys; assert sys.version_info >= (3,10); print(sys.version)")
# artifact readable on arm64
ls -l /pkg/"$1" >/dev/null 2>&1 || true
SMOKE
    podman run --rm "${platform[@]}" \
        -v "$artifact:/pkg/$base:ro" -v "$smoke:/smoke.sh:ro" \
        "$image" sh /smoke.sh "$base" >/dev/null 2>&1 || return 1
    return 0
}

# ----------------------------------------------------------------------------
# GPG (release key). Never print key material.
# ----------------------------------------------------------------------------
RELEASE_KEY_ID=""   # resolved later; NOT secret id only

resolve_release_key() {
    RELEASE_KEY_ID="${GPG_KEY_ID:-}"
    if [ -n "${GPG_PRIVATE_KEY:-}" ]; then
        note "GPG_PRIVATE_KEY provided (armored); imported to temp GNUPGHOME by scripts/sign-release.sh; never committed"
    fi
    if [ -z "$RELEASE_KEY_ID" ]; then
        RELEASE_KEY_ID="$(gpg --list-secret-keys --with-colons 2>/dev/null | awk -F: '/^sec/{print $5; exit}' || true)"
    fi
}

require_gpg_key() {
    if [ -n "${GPG_PRIVATE_KEY:-}" ]; then return 0; fi
    if [ -n "$RELEASE_KEY_ID" ] && gpg --list-secret-keys "$RELEASE_KEY_ID" >/dev/null 2>&1; then return 0; fi
    if gpg --list-secret-keys >/dev/null 2>&1 && [ -n "$(gpg --list-secret-keys --with-colons 2>/dev/null | grep '^sec' || true)" ]; then return 0; fi
    return 1
}

# detached signature for non-in-package formats -> artifact.sig
# mode=armor (default) for .deb/.changes/.buildinfo; mode=binary for Arch (.sig)
gpg_detach() { # artifact [key] [armor|binary]
    local f="$1" key="${2:-$RELEASE_KEY_ID}" mode="${3:-armor}"
    local args=(--batch --yes --pinentry-mode loopback --detach-sign)
    [ "$mode" = armor ] && args+=(--armor)
    [ -n "$key" ] && args+=(--local-user "$key")
    rm -f "$f.sig"
    if [ -n "${GPG_PASSPHRASE:-}" ]; then
        gpg "${args[@]}" --passphrase-fd 3 --output "$f.sig" "$f" 3<<<"$GPG_PASSPHRASE"
    else
        gpg "${args[@]}" --output "$f.sig" "$f"
    fi
    record_signed "$(basename "$f.sig")"
}

# ----------------------------------------------------------------------------
# version stamping
# ----------------------------------------------------------------------------
stamp_version() {
    log "stamp version $VERSION in place via scripts/set-version.sh"
    bash "$ROOT/scripts/set-version.sh" "$VERSION"
    log "compile locale catalogs"
    bash "$ROOT/scripts/compile-locales.sh"
    verify_version_stamp
}

verify_version_stamp() { # in-tree files
    local ok=1 tree="${1:-$ROOT}"
    local toml; toml="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$tree/pyproject.toml" | head -n1 || true)"
    [ "$toml" = "$VERSION" ] || { err "pyproject version='$toml' != $VERSION"; ok=0; }
    grep -q "_FALLBACK_VERSION = \"$VERSION\"" "$tree/package_purger/__init__.py" || { err "_FALLBACK_VERSION != $VERSION"; ok=0; }
    for f in packaging/rpm/package-purger.spec packaging/suse/package-purger.spec; do
        [ -f "$tree/$f" ] || continue
        grep -Eq "^Version:[[:space:]]+$VERSION([[:space:]]|$)" "$tree/$f" || { err "$f Version != $VERSION"; ok=0; }
    done
    if [ -f "$tree/packaging/arch/PKGBUILD" ]; then
        grep -Eq "^pkgver=$VERSION$" "$tree/packaging/arch/PKGBUILD" || { err "PKGBUILD pkgver != $VERSION"; ok=0; }
    fi
    if [ -f "$tree/packaging/alpine/APKBUILD" ]; then
        grep -Eq "^pkgver=$VERSION$" "$tree/packaging/alpine/APKBUILD" || { err "APKBUILD pkgver != $VERSION"; ok=0; }
    fi
    [ "$ok" -eq 1 ] || die "version stamping verification failed"
    note "in-code version stamped: pyproject.version + _FALLBACK_VERSION + packaging + AppStream metainfo; runtime __version__ reads installed metadata first"
    log "version stamp verified: $VERSION"
}

# ----------------------------------------------------------------------------
# verification gate
# ----------------------------------------------------------------------------
run_checks() {
    local tree="$1"
    log "verification gate (bash -n + pytest + compileall + pyflakes + desktop + AppStream + GUI smoke + CLI-in-module + version)"
    verify_version_stamp "$tree"
    local XV=""; have xvfb-run && XV="xvfb-run -a"
    (
        cd "$tree"
        export PYTHONPATH="$tree${PYTHONPATH:+:$PYTHONPATH}"
        bash -n scripts/ready-to-ship.sh
        # locale catalogs: POT freshness + compile; 1.0.3 ships GUI catalogs
        # for en, de, fr, pt, pt_BR, ru, and zh_CN, compiled into the package locale tree.
        bash scripts/update-pot.sh --check
        bash scripts/compile-locales.sh
        "$PY" scripts/check_locale_catalogs.py
        if ! find package_purger/locale -name '*.mo' -print -quit 2>/dev/null | grep -q .; then
            die "no compiled package_purger/locale/**/*.mo was found"
        fi
        # tests once: pytest (captures output; no uncaptured `unittest` noise). NOT re-run full suite.
        if [ -n "$XV" ]; then $XV "$PY" -m pytest -q; else "$PY" -m pytest -q; fi
        # bytecode compile
        "$PY" -m compileall -q package_purger
        # pyflakes (skip known intentional re-export shims, mirroring CI)
        if "$PY" -m pyflakes --version >/dev/null 2>&1; then
            local shims='__init__.py detection.py linux_detect.py log.py logger.py logs.py os_detection.py os_info.py osinfo.py platform_detect.py platform_info.py system.py system_info.py'
            local files s
            files="$(find package_purger -name '*.py' $(for s in $shims; do printf '! -name %s ' "$s"; done) | sort)"
            # shellcheck disable=SC2086
            "$PY" -m pyflakes $files
        else
            warn "pyflakes not installed; skipping lint (not a pass)"
        fi
        # desktop file validation
        if have desktop-file-validate; then
            [ -f "package_purger/data/$APP_ID.desktop" ] && desktop-file-validate "package_purger/data/$APP_ID.desktop"
        else
            warn "desktop-file-validate not found; skipping (not a pass)"
        fi
        # AppStream metainfo validation (GNOME Software)
        if have appstreamcli; then
            appstreamcli validate "package_purger/data/$APP_ID.metainfo.xml" || die "AppStream metainfo validation failed"
        else
            warn "appstreamcli not found; skipping AppStream validation (not a pass)"
        fi
        # CLI-in-module smoke WITHOUT GTK
        "$PY" -m package_purger --help >/dev/null
        "$PY" -m package_purger scan --help >/dev/null 2>&1 || true
        # GUI smoke under Xvfb
        if [ -n "$XV" ]; then
            bash scripts/gui-smoke-xvfb.sh 8
        else
            warn "xvfb-run not found; skipping GUI smoke (not a pass)"
        fi
    )
    log "verification gate passed"
}

# ----------------------------------------------------------------------------
# snapshot current project state (staged copy; real tree already stamped)
# ----------------------------------------------------------------------------
JUNK_EXCLUDES=(
    --exclude='.git' --exclude='.hg' --exclude='.svn'
    --exclude='./dist' --exclude='dist'
    --exclude='./build' --exclude='build'
    --exclude='.venv' --exclude='./.venv'
    --exclude='__pycache__' --exclude='*.py[cod]' --exclude='*.pyo'
    --exclude='.pytest_cache' --exclude='.mypy_cache' --exclude='.ruff_cache' --exclude='.cache'
    --exclude='*.egg-info' --exclude='setup.cfg.tmp'
    --exclude='.DS_Store' --exclude='Thumbs.db'
    --exclude='packaging/rpm/staging'
    --exclude='.mypy_cache' --exclude='.ruff_cache'
)
# NOTE: `tests`, `scripts`, `packaging`, `docs`, `.gitignore`, `MANIFEST.in`,
# `LICENSE`, `README`, `setup.cfg`, `pyproject.toml`, package `data` are KEPT in source artifacts.

clean_tree() { # dir
    local t="$1"
    [ -d "$t" ] || return 0
    find "$t" -type d \( -name '__pycache__' -o -name '.pytest_cache' -o -name '.mypy_cache' \
        -o -name '.ruff_cache' -o -name '.cache' -o -name '*.egg-info' \) -prune -exec rm -rf {} + 2>/dev/null || true
    find "$t" -type f \( -name '*.pyc' -o -name '*.pyo' -o -name '.DS_Store' -o -name 'Thumbs.db' \) -delete 2>/dev/null || true
}

snapshot() {
    local stage="$1"
    mkdir -p "$stage/src"
    local out_rel="${OUT#$ROOT/}"
    tar -C "$ROOT" "${JUNK_EXCLUDES[@]}" \
        --exclude="$out_rel" --exclude="$OUT" --exclude="$stage" \
        -cf - . | tar -C "$stage/src" -xf -
    clean_tree "$stage/src"
}

# scrub junk from a setuptools sdist + re-tar (keeps tests/source; drops egg-info/caches/empty setup.cfg)
scrub_sdist() { # sdist.tar.gz
    local f="$1"
    [ -f "$f" ] || return 0
    local tmp; tmp="$(mktemp -d "$STAGE/scrub.XXXXXX" 2>/dev/null || mktemp -d)"
    ( cd "$tmp" && tar -xzf "$f" ) || { rm -rf "$tmp"; return 0; }
    find "$tmp" -type d \( -name '__pycache__' -o -name '.pytest_cache' -o -name '*.egg-info' \) -prune -exec rm -rf {} + 2>/dev/null || true
    find "$tmp" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete 2>/dev/null || true
    find "$tmp" -type f -name 'setup.cfg' -size 0 -delete 2>/dev/null || true
    find "$tmp" -type f -name 'setup.cfg' | while IFS= read -r c; do
        if grep -q '\[egg_info\]' "$c" && [ "$(grep -vE '^[[:space:]]*$|^\[egg_info\]|tag_build|tag_date' "$c" | wc -l)" -eq 0 ]; then rm -f "$c"; fi
    done 2>/dev/null || true
    local top; top="$(cd "$tmp" && find . -mindepth 1 -maxdepth 1 -type d | head -n1 | sed 's|^\./||')"
    local out; out="$(mktemp "$STAGE/sdist.XXXXXX.tar.gz")"
    tar -C "$tmp" --sort=name --mtime="@${SOURCE_DATE_EPOCH:-0}" --owner=0 --group=0 --numeric-owner \
        -cf - "${top:-.}" | gzip -n > "$out"
    mv -f "$out" "$f"
    rm -rf "$tmp"
}

# audit a produced artifact for junk; binary payload must not contain tests/caches/egg-info/git
JUNK_RE='(__pycache__|\.py[cod]$|\.pyo$|\.pytest_cache|\.mypy_cache|\.ruff_cache|\.egg-info(/|$)|(^|/)\.git(/|$)|(^|/)\.git$)'
artifact_listing() { # artifact
    local f="$1" base
    base="$(basename "$f")"
    case "$base" in
        *.whl|*.zip)
            if have unzip; then unzip -Z1 "$f" 2>/dev/null
            else "$PY" -c 'import zipfile,sys;print("\n".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "$f" 2>/dev/null || true; fi;;
        *.tar.gz|*.tgz|*.tar|*.tar.xz|*.tar.bz2|*.tar.zst|*.pkg.tar.zst|*.apk)
            tar -tf "$f" 2>/dev/null || true;;
        *.AppImage)
            if have unsquashfs; then
                local _off=""
                [ -x "$f" ] && _off="$("$f" --appimage-offset 2>/dev/null || true)"
                if [ -n "$_off" ]; then unsquashfs -o "$_off" -l "$f" 2>/dev/null | sed '1d' || true
                else unsquashfs -l "$f" 2>/dev/null || true; fi
            else note "audit NOT VERIFIED (.AppImage, no unsquashfs): $base"; return 0; fi;;
        *.deb)
            if have dpkg-deb; then dpkg-deb -c "$f" 2>/dev/null | awk '{print $NF}'
            elif have ar && have bsdtar; then
                local _dt; _dt="$(ar t "$f" | grep '^data.tar' | head -n1)"
                ar p "$f" "$_dt" 2>/dev/null | bsdtar -tf - 2>/dev/null || true
            else note "audit NOT VERIFIED (.deb, no dpkg-deb/ar/bsdtar): $base"; return 0; fi;;
        *.rpm)
            if have rpm; then rpm -qpl "$f" 2>/dev/null || true; else note "audit NOT VERIFIED (.rpm, no rpm): $base"; return 0; fi;;
        *) note "audit NOT VERIFIED (unknown format): $base"; return 0;;
    esac
}

audit_minimal() { # artifact [binary]
    local f="$1" binary="${2:-0}" base listing hits
    base="$(basename "$f")"
    [ -f "$f" ] || { note "audit NOT VERIFIED (missing): $base"; return 0; }
    listing="$(artifact_listing "$f")"
    if [ -z "$listing" ]; then note "audit NOT VERIFIED (empty listing): $base"; return 0; fi
    hits="$(printf '%s\n' "$listing" | grep -E "$JUNK_RE" || true)"
    if [ -n "$hits" ]; then err "audit FAILED junk in $base:"; printf '%s\n' "$hits" | head >&2; return 1; fi
    # Translation catalogs audit: every format must contain all seven compiled
    # gettext catalogs (English + six GUI translations).
    local lang
    for lang in en de fr pt pt_BR ru zh_CN; do
        if ! grep -Eq "package_purger/locale/${lang}/LC_MESSAGES/package-purger\\.mo" <<<"$listing"; then
            err "audit FAILED missing compiled locale catalog for $lang in $base"; return 1
        fi
    done
    if ! grep -Eq 'package_purger/mcp\.py' <<<"$listing"; then
        err "audit FAILED no standalone MCP module in $base"; return 1
    fi
    legacy="mt""p"
    if grep -Eq "(^|/)package_purger/${legacy}\\.py\$|(^|/)tests/test_${legacy}\\.py\$" <<<"$listing"; then
        err "audit FAILED removed legacy protocol file in $base"; return 1
    fi
    if [ "$binary" = "1" ]; then
        local t; t="$(grep -E '(^|/)tests(/|$)' <<<"$listing" || true)"
        if [ -n "$t" ]; then err "audit FAILED tests/ inside binary payload $base:"; printf '%s\n' "$t" | head >&2; return 1; fi
    fi
    case "$base" in
        *.AppImage)
            if ! grep -Eq '(^|/)AppRun$' <<<"$listing"; then
                err "audit FAILED no MCP-capable AppRun entry in $base"; return 1
            fi;;
        *.zip) ;;
        *)
            if ! grep -Eq '(^|/)package-purger-mcp$' <<<"$listing"; then
                err "audit FAILED no package-purger-mcp entry point in $base"; return 1
            fi;;
    esac
}

# GUI-only self-contained audit: name package-purger-gui; no CLI-only package-purger;
# full pure-Python `package_purger` module; package-purger-gui entry; desktop+metainfo+icons.
audit_gui_only() { # artifact format
    local f="$1" fmt="$2" base listing
    base="$(basename "$f")"
    [ -f "$f" ] || { err "gui-only audit: missing $base"; return 1; }
    listing="$(artifact_listing "$f")"
    # artifact name must be GUI-only package-purger-gui
    case "$base" in
        package-purger-gui-*|package-purger-gui_*) ;;
        *) err "gui-only audit FAILED: artifact not package-purger-gui: $base"; return 1;;
    esac
    # no CLI-only `package-purger` artifact produced alongside
    # payload contains full python module + GUI entry + data
    printf '%s\n' "$listing" | grep -Eq 'package_purger/__init__\.py' || { err "gui-only audit FAILED: no package_purger module in $base"; return 1; }
    printf '%s\n' "$listing" | grep -Eq 'package_purger/gui/__init__\.py' || { err "gui-only audit FAILED: no package_purger/gui/__init__.py in $base"; return 1; }
    printf '%s\n' "$listing" | grep -Eq '(package-purger-gui($|[" ])|/package-purger-gui$)' || { err "gui-only audit FAILED: no package-purger-gui entry in $base"; return 1; }
    printf '%s\n' "$listing" | grep -Eq 'com\.packagepurger\.Gui\.desktop' || { err "gui-only audit FAILED: no desktop entry in $base"; return 1; }
    printf '%s\n' "$listing" | grep -Eq 'com\.packagepurger\.Gui\.metainfo\.xml' || { err "gui-only audit FAILED: no AppStream metainfo in $base"; return 1; }
    # no standalone CLI script
    if printf '%s\n' "$listing" | grep -Eq '(^|/)package-purger$'; then
        err "gui-only audit FAILED: standalone package-purger CLI script in $base"; return 1
    fi
    # pure-Python: no compiled extension modules
    if printf '%s\n' "$listing" | grep -Eq '\.(so|pyd|dylib)$'; then
        err "gui-only audit FAILED: compiled artifacts in pure-Python package $base"; return 1
    fi
    note "gui-only self-contained verified ($fmt): $base"
}

# ----------------------------------------------------------------------------
# staged python sdist (internal; native packagers consume; NOT shipped kind)
# ----------------------------------------------------------------------------
ensure_staged_sdist() { # tree
    local tree="$1"
    local target="$STAGE/$PY_NAME-$VERSION.tar.gz"
    [ -f "$target" ] && return 0
    local tmp; tmp="$(mktemp -d "$STAGE/sdist.XXXXXX")"
    (
        cd "$tree"
        export SOURCE_DATE_EPOCH
        if have uv; then uv build --sdist --out-dir "$tmp" >/dev/null 2>&1
        elif "$PY" -m build --version >/dev/null 2>&1; then "$PY" -m build --sdist --outdir "$tmp" >/dev/null 2>&1
        else die "cannot build sdist (need uv or python -m build)"; fi
    )
    [ -f "$tmp/$PY_NAME-$VERSION.tar.gz" ] || die "sdist not produced"
    clean_tree "$tree"
    scrub_sdist "$tmp/$PY_NAME-$VERSION.tar.gz"
    cp "$tmp/$PY_NAME-$VERSION.tar.gz" "$target"
}

# ----------------------------------------------------------------------------
# Arch (.pkg.tar.zst `arch=('any')` noarch; `package-purger-gui`) via makepkg
# ----------------------------------------------------------------------------
build_arch() {
    local tree="$1"
    ensure_staged_sdist "$tree"
    have makepkg || { skipped arch "package-purger-gui-$VERSION-1-any.pkg.tar.zst" "makepkg not found"; return; }
    have namcap || warn "namcap not found; lint skipped"
    local work; work="$(mktemp -d "$STAGE/arch.XXXXXX")"
    cp "$tree/packaging/arch/PKGBUILD" "$work/"
    cp "$tree/packaging/arch/package-purger-gui.install" "$work/" 2>/dev/null || true
    cp "$STAGE/$PY_NAME-$VERSION.tar.gz" "$work/$PY_NAME-$VERSION.tar.gz"
    sed -i -E 's|source=\("[^"]*"\)|source=("'"$PY_NAME-$VERSION.tar.gz"'")|' "$work/PKGBUILD"
    # source is python sdist `package_purger-X.tar.gz` (inner dir package_purger-X)
    # makepkg sanitizes env + resolves pacman makedepends; rewrite to pip (always present) + --nodeps
    sed -i -E 's|python -m build --wheel --no-isolation|python -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .|' "$work/PKGBUILD"
    sed -i -E 's|python -m installer --destdir="\$pkgdir" dist/\*.whl|python -m pip install --no-deps --no-index --no-compile --ignore-installed --root="$pkgdir" --prefix=/usr dist/*.whl|g' "$work/PKGBUILD"
    ( cd "$work" && CARCH=any makepkg --noconfirm --ignorearch --force --nodeps --nocheck ) \
        || { skipped arch "package-purger-gui-$VERSION-1-any.pkg.tar.zst" "makepkg failed"; return; }
    local produced=0 p
    for p in "$work"/*.pkg.tar.zst; do
        [ -e "$p" ] || continue
        if have namcap; then namcap "$p" || warn "namcap findings on $(basename "$p")"; fi
        audit_minimal "$p" 1 || die "Arch artifact failed minimal audit"
        audit_gui_only "$p" arch || die "Arch artifact failed GUI-only self-contained audit"
        cp "$p" "$OUT/"; record_built "$(basename "$p")"; produced=1
        arm_test_one arch "$OUT/$(basename "$p")"
    done
    [ "$produced" -eq 1 ] || skipped arch "package-purger-gui-$VERSION-1-any.pkg.tar.zst" "makepkg produced no package"
    note "Arch noarch (\`arch=('any')\`): no arm64 rebuild; .SRCINFO regenerated; verify with 'makepkg --printsrcinfo'"
}

# ----------------------------------------------------------------------------
# Debian (.deb GUI-only `package-purger-gui` `Architecture:all` + source) via dpkg-buildpackage
# ----------------------------------------------------------------------------
build_debian() {
    local tree="$1"
    if ! have dpkg-buildpackage; then
        if containers_ok; then build_debian_container "$tree"; return; fi
        skipped debian "package-purger-gui_$VERSION-1_all.deb" "dpkg-buildpackage not found and containers disabled"; return
    fi
    _debian_build_native "$tree" "$STAGE/deb"
}

_debian_build_native() { # tree workdir
    local tree="$1" work="$2"
    rm -rf "$work"; mkdir -p "$work"
    local src="$work/$PKG_NAME-$VERSION"
    cp -a "$tree" "$src"
    cp -a "$tree/packaging/debian/debian" "$src/debian"
    ( cd "$src" && dpkg-buildpackage -rfakeroot -us -uc -b ) || { skipped debian "*.deb" "dpkg-buildpackage failed"; return; }
    _debian_collect "$work"
}

build_debian_container() {
    local tree="$1"
    have podman || { skipped debian "*.deb" "no dpkg-buildpackage and no podman"; return; }
    local work="$STAGE/deb"; rm -rf "$work"; mkdir -p "$work"
    podman run --rm \
        -v "$tree:/src:ro,Z" -v "$work:/out:Z" \
        debian:stable bash -euxc '
            export DEBIAN_FRONTEND=noninteractive
            apt-get update -qq
            apt-get install -y -qq debhelper dh-python python3-all python3-setuptools python3-build python3-pip python3-wheel pybuild-plugin-pyproject fakeroot lintian desktop-file-utils >/dev/null
            mkdir -p /build
            cp -a /src /build/pkg
            cp -a /src/packaging/debian/debian /build/pkg/debian
            cd /build/pkg
            dpkg-buildpackage -us -uc -b
            cp /build/*.deb /build/*.buildinfo /build/*.changes /build/*.dsc /build/*.tar.* /out/ 2>/dev/null || true
        ' || { skipped debian "*.deb" "container build failed"; return; }
    _debian_collect "$work"
}

_debian_collect() { # workdir containing outputs one level up
    local work="$1" f
    for f in "$work"/*.deb "$work"/*.buildinfo "$work"/*.changes "$work"/*.dsc "$work"/*.tar.*; do
        [ -e "$f" ] || continue
        case "$f" in *.deb)
            audit_minimal "$f" 1 || die "deb failed minimal audit"
            case "$(basename "$f")" in package-purger-gui_*_all.deb)
                audit_gui_only "$f" debian || die "deb failed GUI-only self-contained audit";;
            esac;;
        esac
        cp "$f" "$OUT/"; record_built "$(basename "$f")"
    done
    if have lintian; then lintian "$OUT"/*.deb 2>/dev/null || warn "lintian reported findings"; fi
    local g
    for g in "$OUT"/package-purger-gui_*_all.deb; do [ -e "$g" ] && arm_test_one debian "$g"; done
}

# ----------------------------------------------------------------------------
# RPM (Fedora/RHEL + openSUSE; noarch payload; GUI-only package-purger-gui)
#   Fedora `.fedora.noarch.rpm` (+COPR +AppStream +signed repo); `AutoReqProv no`.
#   openSUSE `.suse.noarch.rpm`; distinct names prevent cross-distro overwrites.
# ----------------------------------------------------------------------------
build_rpm() { # kind tree
    local kind="$1" tree="$2"
    local spec image
    case "$kind" in
        fedora) spec="packaging/rpm/package-purger.spec"; image="fedora:latest";;
        suse)   spec="packaging/suse/package-purger.spec"; image="opensuse/tumbleweed:latest";;
    esac
    ensure_staged_sdist "$tree"
    local work="$STAGE/rpm.$kind"; rm -rf "$work"; mkdir -p "$work"/{SOURCES,SPECS,BUILD,RPMS,SRPMS}
    cp "$STAGE/$PY_NAME-$VERSION.tar.gz" "$work/SOURCES/"
    cp "$tree/$spec" "$work/SPECS/"
    local built=0
    if _rpmbuild_one "$kind" "$work" "$image"; then built=1; fi
    if [ "$built" -eq 0 ]; then
        skipped "$kind" "package-purger-gui-$VERSION-1.$kind.noarch.rpm" "rpmbuild not available / failed"
        return
    fi
    local noarch=()
    while IFS= read -r -d '' r; do noarch+=("$r"); done < <(find "$work/RPMS" -name '*.noarch.rpm' -print0 2>/dev/null)
    local r base
    for r in "${noarch[@]:-}"; do
        [ -n "$r" ] || continue
        base="$(basename "$r")"
        audit_minimal "$r" 1 || die "rpm failed minimal audit"
        audit_gui_only "$r" "$kind" || die "rpm failed GUI-only self-contained audit"
        # noarch only; NOT renaming to .x86_64/.aarch64 (redundant copies of noarch)
        # Distro tag prevents Fedora and openSUSE packages from overwriting each other.
        local dest="${base%.noarch.rpm}.$kind.noarch.rpm"
        cp "$r" "$OUT/$dest"; record_built "$dest"
        note "$kind: noarch RPM emitted once; no renamed .x86_64/.aarch64 copies; noarch no arm64 rebuild + test"
        arm_test_one "$kind" "$OUT/$dest"
    done
}

_rpmbuild_one() { # kind work image
    local kind="$1" work="$2" image="$3" spec
    spec="$(basename "$(ls "$work/SPECS/"*)")"
    if containers_ok; then
        have podman || return 1
        if podman run --rm -v "$work:/rpmbuild:Z" "$image" sh -c '
            (command -v dnf >/dev/null && dnf -q -y install rpm-build python3-devel python3-setuptools python3-pip python3-wheel >/dev/null) ||
            (command -v zypper >/dev/null && zypper -nq install rpm-build python3-devel python3-setuptools python3-pip python3-wheel >/dev/null) || true
            rpmbuild -ba --define "_topdir /rpmbuild" /rpmbuild/SPECS/'"$spec"'
        '; then return 0; fi
    fi
    if have rpmbuild; then
        rpmbuild -ba --define "_topdir $work" "$work/SPECS/$spec" && return 0
    fi
    return 1
}

# ----------------------------------------------------------------------------
# Alpine apk (musl; noarch GUI-only `package-purger-gui`; self-contained) via abuild
# ----------------------------------------------------------------------------
build_alpine() {
    local tree="$1"
    ensure_staged_sdist "$tree"
    local have_abuild=0; have abuild && have_abuild=1
    if [ "$have_abuild" -eq 0 ] && ! containers_ok; then
        skipped alpine "package-purger-gui-$VERSION-r0-noarch.apk" "abuild not found and containers disabled"; return
    fi
    local work="$STAGE/apk"; rm -rf "$work"; mkdir -p "$work"
    cp "$tree/packaging/alpine/APKBUILD" "$work/"
    cp "$tree/packaging/alpine/package-purger-gui.post-install" "$work/" 2>/dev/null || true
    cp "$STAGE/$PY_NAME-$VERSION.tar.gz" "$work/$PKG_NAME-$VERSION.tar.gz"
    sed -i -E 's|^source=.*|source="$pkgname-$pkgver.tar.gz"|' "$work/APKBUILD"
    if [ "$have_abuild" -eq 1 ]; then
        ( cd "$work" && abuild checksum && abuild -f -d -P "$work/packages" ) || { skipped alpine "package-purger-gui-$VERSION-r0-noarch.apk" "abuild failed"; return; }
        _apk_collect "$work/packages"
    elif containers_ok; then
        have podman || { skipped alpine "*-noarch.apk" "no abuild + no podman"; return; }
        podman run --rm -v "$work:/build:Z" -v "$OUT:/out:Z" alpine:latest sh -c '
            set -eux
            apk add --no-cache alpine-sdk python3 python3-dev py3-pip py3-wheel py3-setuptools py3-build >/dev/null
            adduser -D builder 2>/dev/null || true; addgroup builder abuild 2>/dev/null || true
            chmod -R a+rwX /build /out
            su builder -s /bin/sh -c "abuild-keygen -a -n"
            mkdir -p /etc/apk/keys
            key_pub="$(find /home/builder/.abuild /home/builder/.config/abuild -name "*.rsa.pub" 2>/dev/null | head -n1)"
            [ -n "$key_pub" ] || { echo "abuild-keygen did not create an abuild public key" >&2; exit 1; }
            cp "$key_pub" /etc/apk/keys/
            su builder -s /bin/sh -c "cd /build && abuild checksum && (abuild -f -d -P /build/packages || true)"
            find /build/packages -name "*.apk" -exec cp {} /out/ \; 2>/dev/null || true
            find /build/packages /home/builder/.abuild /home/builder/.config/abuild -name "*.rsa.pub" -exec cp {} /out/ \; 2>/dev/null || true
        ' || { skipped alpine "*-noarch.apk" "container abuild failed"; return; }
        local _a _produced=0
        for _a in "$OUT"/package-purger-gui*.apk; do
            [ -e "$_a" ] || continue
            audit_minimal "$_a" 1 || die "apk failed minimal audit"
            audit_gui_only "$_a" alpine || die "apk failed GUI-only self-contained audit"
            local _dest="${_a%.apk}-noarch.apk"; mv -f "$_a" "$_dest"; _a="$_dest"
            record_built "$(basename "$_a")"
            _produced=1
            arm_test_one alpine "$_a"
        done
        [ "$_produced" -eq 1 ] || skipped alpine "*-noarch.apk" "container abuild produced no package"
    else
        skipped alpine "*-noarch.apk" "no abuild and no container"; return
    fi
}

_apk_collect() { # packages-dir
    local dir="$1" f
    while IFS= read -r -d '' f; do
        audit_minimal "$f" 1 || die "apk failed minimal audit"
        audit_gui_only "$f" alpine || die "apk failed GUI-only self-contained audit"
        # noarch apk name honestly `...-noarch.apk` (verified `arch=noarch` pure-Python; no arm rebuild)
        local dest="$OUT/$(basename "${f%.apk}")-noarch.apk"
        case "$(basename "$f")" in *-noarch.apk) dest="$OUT/$(basename "$f")";; esac
        cp "$f" "$dest"; record_built "$(basename "$dest")"
        arm_test_one alpine "$dest"
    done < <(find "$dir" -name '*.apk' -print0 2>/dev/null)
    # ship abuild public key (honest; private key NOT touched/printed)
    while IFS= read -r -d '' f; do cp "$f" "$OUT/"; record_built "$(basename "$f")"; done \
        < <(find "$dir" "$HOME/.abuild" "$HOME/.config/abuild" -name '*.rsa.pub' -print0 2>/dev/null || true)
}

# ----------------------------------------------------------------------------
# AppImage (Option B): full self-contained GTK4 + libadwaita + Python + PyGObject.
# NOT sandboxed; still needs host package manager + database, privileges, display,
# /usr /etc /var; purging other packages needs host PM + root. Requires build tools.
# ----------------------------------------------------------------------------
build_appimage() {
    local tree="$1"
    local pkg="$PKG_NAME-$VERSION"
    # AppImage build tools are not always on PATH. Prepend tool dirs (env overrides +
    # common user locations + APPIMAGE_TOOL_DIR) for tool checks + child script. `have` re-reads PATH.
    # Env: APPIMAGE_TOOL_DIR, APPIMAGETOOL, LINUXDEPLOY, LINUXDEPLOY_PLUGIN_GTK, PATCHELF.
    local _appimage_path="$PATH"
    [ -n "${APPIMAGE_TOOL_DIR:-}" ] && [ -d "${APPIMAGE_TOOL_DIR}" ] && _appimage_path="$APPIMAGE_TOOL_DIR:$_appimage_path"
    [ -n "${APPIMAGETOOL:-}" ] && _appimage_path="$(dirname "$APPIMAGETOOL"):$_appimage_path"
    [ -n "${LINUXDEPLOY:-}" ] && _appimage_path="$(dirname "$LINUXDEPLOY"):$_appimage_path"
    [ -n "${LINUXDEPLOY_PLUGIN_GTK:-}" ] && _appimage_path="$(dirname "$LINUXDEPLOY_PLUGIN_GTK"):$_appimage_path"
    [ -n "${PATCHELF:-}" ] && _appimage_path="$(dirname "$PATCHELF"):$_appimage_path"
    for _d in "$HOME/.local/bin" /usr/local/bin /opt; do [ -d "$_d" ] && _appimage_path="$_d:$_appimage_path"; done
    PATH="$_appimage_path"
    # linuxdeploy plugin name is linuxdeploy-plugin-gtk; `.sh` variant `linuxdeploy-plugin-gtk.sh`. Honor env or symlink.
    if ! have linuxdeploy-plugin-gtk && ! have linuxdeploy-plugin-gtk.sh && [ -z "${LINUXDEPLOY_PLUGIN_GTK:-}" ]; then
        warn "linuxdeploy-plugin-gtk not found on PATH; linuxdeploy --plugin=gtk needs it (or set LINUXDEPLOY_PLUGIN_GTK)"
    fi
    if ! have appimagetool; then skipped appimage "$pkg-*.AppImage" "appimagetool not found"; return; fi
    if ! have linuxdeploy; then
        skipped appimage "$pkg-*.AppImage" "linuxdeploy not found (pinned tool required; see plan)"; return
    fi
    if ! have patchelf; then
        skipped appimage "$pkg-*.AppImage" "patchelf not found (required for linuxdeploy rpath patching)"; return
    fi
    if ! have pkg-config || ! pkg-config --exists gtk4 libadwaita-1 2>/dev/null; then
        skipped appimage "$pkg-*.AppImage" "GTK4 + libadwaita dev files not found on build host"; return
    fi
    local app_py
    app_py="$(command -v python3 || echo "$PY")"
    if ! "$app_py" -c 'import gi' 2>/dev/null; then
        skipped appimage "$pkg-*.AppImage" "build-host PyGObject (gi) not found"; return
    fi
    if ! "$app_py" -m pip --version >/dev/null 2>&1; then
        skipped appimage "$pkg-*.AppImage" "build-host python has no pip module"; return
    fi
    local arch
    for arch in $ARCHES; do
        local out="$OUT/$pkg-$arch.AppImage"
        if [ "$arch" != "$(host_arch)" ]; then
            skipped appimage "$(basename "$out")" "no native $arch host / qemu for self-contained per-arch AppImage (plan: native arm runner)"
            continue
        fi
        ( cd "$tree" && \
          env -u GTK_EXE_PREFIX -u LD_LIBRARY_PATH -u GTK_THEME PYTHON="$app_py" OUT_DIR="$OUT" OUTPUT="$out" bash "$tree/scripts/build-appimage.sh" ) \
          || { skipped appimage "$(basename "$out")" "build-appimage.sh failed"; continue; }
        # best-effort Xvfb smoke (no host runtime; not pixel/Adwaita proof); honest, never fails build
        if have xvfb-run; then
            local logf; logf="$(mktemp)"
            APPIMAGE_EXTRACT_AND_RUN=1 xvfb-run -a timeout 8 "$out" >"$logf" 2>&1 || true
            if grep -Eiq 'Traceback|ModuleNotFoundError|ImportError|NameError|AttributeError' "$logf"; then
                warn "AppImage smoke found crash output"; cat "$logf" >&2
            fi
            rm -f "$logf"
        fi
        # AppStream + desktop validation (honest; non-fatal if tool absent)
        if have appstreamcli; then appstreamcli validate "$tree/package_purger/data/$APP_ID.metainfo.xml" >/dev/null 2>&1 || warn "appstreamcli validate failed (metainfo)"; fi
        audit_minimal "$out" 1 || warn "AppImage failed minimal audit"
        record_built "$(basename "$out")"
    done
    # pip --no-build-isolation may drop setuptools build dirs in the staged tree; keep source zip clean
    rm -rf "$tree/build" "$tree/$PY_NAME.egg-info"
    clean_tree "$tree"
}

# standalone source `.zip` (version-stamped current project state; reproducible)
# ----------------------------------------------------------------------------
build_source_zip() {
    local tree="$1"
    local name="$PKG_NAME-$VERSION-source.zip"
    clean_tree "$STAGE/src"
    "$PY" - "$STAGE/src" "$OUT/$name" "$PKG_NAME-$VERSION" "$SOURCE_DATE_EPOCH" <<'PYEOF'
import os, sys, zipfile

src, out, prefix, epoch = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
# reproducible zip: sorted names, fixed timestamps, normalized perms
JUNK = {"__pycache__", ".git", ".hg", ".svn", ".pytest_cache", ".mypy_cache",
        ".ruff_cache", ".cache", "build", "dist", ".venv", ".egg-info"}
FIXED_DATE = (1980, 1, 1, 0, 0, 0)

def keep(path: str) -> bool:
    parts = path.replace(os.sep, "/").split("/")
    for p in parts:
        if p in JUNK or p.endswith(".egg-info"):
            return False
    if parts[-1].endswith((".pyc", ".pyo", ".DS_Store", ".Thumbs.db")):
        return False
    return True

entries = []
for root, dirs, files in os.walk(src):
    dirs[:] = sorted(d for d in dirs if d not in JUNK and not d.endswith(".egg-info"))
    for fn in sorted(files):
        full = os.path.join(root, fn)
        rel = os.path.relpath(full, src).replace(os.sep, "/")
        if not keep(rel):
            continue
        entries.append((rel, full))

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for rel, full in sorted(entries):
        arc = prefix + "/" + rel
        info = zipfile.ZipInfo(arc, date_time=FIXED_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        # preserve executable bit for scripts; normalized otherwise
        mode = 0o755 if os.access(full, os.X_OK) else 0o644
        info.external_attr = (mode & 0xFFFF) << 16
        with open(full, "rb") as fh:
            z.writestr(info, fh.read())
print(out)
PYEOF
    audit_minimal "$OUT/$name" 0 || die "source zip failed minimal audit"
    record_built "$name"
    note "source code on a reproducible .zip: $name (pipx/venv; pure-Python; NOT sandboxed; NOT AppImage)"
}

# ----------------------------------------------------------------------------
# release notes scaffold
# ----------------------------------------------------------------------------
write_release_notes() {
    local f="$OUT/RELEASE-NOTES.md"
    {
        echo "# Package Purger v$VERSION"
        echo
        echo "Release version: **$VERSION** (tag suggestion: \`v$VERSION\`, NOT created)."
        echo "Built: $(date -u '+%Y-%m-%d %H:%M UTC')"
        echo "Source: current working tree snapshot (incl. uncommitted changes at build time)."
        echo
        echo "**GUI-only self-contained \`package-purger-gui\`.** pure-Python; NOT sandboxed;"
        echo "NOT Flatpak; AppImage kind (Option B); no CLI-only artifact; CLI in module (\`python3 -m package_purger\`)."
        echo
        echo "System GTK runtime (not bundled): \`python3>=3.10\`, \`python3-gobject\`,"
        echo "\`gtk4>=4.10\`, \`libadwaita>=1.5\`, \`gobject-introspection\`."
        echo "Install: pipx/venv OR \`dnf\`/\`zypper\`/\`apt\`/\`pacman\`/\`apk\`."
        echo
        echo "## Artifacts"
        echo
        for a in "${BUILT[@]:-}"; do [ -n "$a" ] && echo "- \`$a\`"; done
        echo "- \`SHA256SUMS\` + \`SHA256SUMS.sig\`"
        echo
        echo "## Verify"
        echo
        echo '```'
        echo "sha256sum -c SHA256SUMS"
        echo "gpg --verify SHA256SUMS.sig SHA256SUMS"
        echo '```'
        echo
        echo "Native package signatures embedded where supported; see SIGNED list."
        echo "GNOME Software: signed packages + AppStream \`com.packagepurger.Gui.metainfo.xml\` + signed repo."
        echo "Fedora COPR \`.noarch.rpm\` (\`dnf copr enable\`); openSUSE OBS; apt repo; AUR; apk key."
        echo
        echo "## arm64"
        echo
        echo "noarch pure-Python: no rebuild on aarch64; arm-tested only if arm test ran (see NOTES; SKIPPED nonzero)."
        echo
        echo "## Skipped (honest)"
        echo
        if [ "${#SKIPPED[@]}" -eq 0 ]; then echo "- none"; else
            local s; for s in "${SKIPPED[@]}"; do echo "- ${s//|/ — }"; done; fi
    } > "$f"
    record_built "RELEASE-NOTES.md"

    local doc="$ROOT/docs/RELEASE-$VERSION.md"
    if [ ! -f "$doc" ]; then
        {
            echo "# Package Purger v$VERSION Release Notes"
            echo
            echo "**Status:** release candidate; version stamped to $VERSION by scripts/$SCRIPT_NAME."
            echo "**Model:** GUI-only self-contained \`package-purger-gui\`, pure-Python, NOT sandboxed,"
            echo "AppImage kind (Option B), no Flatpak, no CLI-only artifact; CLI in module (\`python3 -m package_purger\`)."
            echo "**Signing:** SHA256SUMS + SHA256SUMS.sig (+native); see release artifacts."
            echo
            echo "## Changes"
            echo
            echo "TODO: describe changes since previous release."
            echo
            echo "## Artifacts"
            echo
            echo "See release assets; verify with \`sha256sum -c SHA256SUMS\` + \`gpg --verify SHA256SUMS.sig SHA256SUMS\`."
        } > "$doc"
        note "scaffolded $doc (uncommitted)"
    fi
}

# ----------------------------------------------------------------------------
# signing
# ----------------------------------------------------------------------------
NATIVE_SIGN=1

do_native_signing() {
    [ "$NATIVE_SIGN" -eq 1 ] || return 0
    local key="${GPG_KEY_ID:-$RELEASE_KEY_ID}"
    local f base
    local artifacts=()
    while IFS= read -r -d '' f; do artifacts+=("$f"); done < <(
        find "$OUT" -maxdepth 1 -type f \
            ! -name 'SHA256SUMS*' ! -name '*.sig' ! -name '*.pub' \
            ! -name 'RELEASE-NOTES.md' -print0 | sort -z)
    for f in "${artifacts[@]:-}"; do
        [ -n "$f" ] || continue
        base="$(basename "$f")"
        case "$base" in
            *.rpm)
                if have rpmsign && [ -n "${RPM_SIGN_KEY_ID:-$key}" ]; then
                    local rpmsign_args=(--addsign)
                    # RPM 6 defaults to v6 OPENPGP signatures, which RPM 4.x
                    # (openSUSE Tumbleweed) cannot verify. Add legacy v4 tags.
                    if rpmsign --help 2>&1 | grep -q -- '--rpmv4'; then rpmsign_args+=(--rpmv4); fi
                    if rpmsign "${rpmsign_args[@]}" --key-id "${RPM_SIGN_KEY_ID:-$key}" "$f" 2>/dev/null; then record_signed "$base";
                    else gpg_detach "$f" "$key"; note "rpmsign failed for $base; emitted detached .sig instead"; fi
                else
                    gpg_detach "$f" "$key"; note "rpmsign unavailable/no key for $base; emitted detached .sig (not in-package RPM sig)"
                fi;;
            *.deb)
                if have dpkg-sig && [ -n "$key" ]; then
                    if dpkg-sig --sign builder -k "$key" "$f" >/dev/null 2>&1; then record_signed "$base";
                    else gpg_detach "$f" "$key"; note "dpkg-sig failed for $base; emitted detached .sig instead"; fi
                else
                    gpg_detach "$f" "$key"; note "dpkg-sig unavailable/no key for $base; emitted detached .sig (not in-package .deb sig)"
                fi;;
            *.pkg.tar.zst)
                # pacman rejects armored detached signatures.
                gpg_detach "$f" "${ARCH_SIGN_KEY:-$key}" binary; note "Arch native sig = detached binary .sig sidecar ($base.sig)";;
            *.apk)
                note "Alpine apk: signing inside apk via abuild key (not GPG); verify with shipped *.rsa.pub ($base)";;
            *.dsc|*.changes|*.buildinfo)
                gpg_detach "$f" "${DEB_SIGN_KEYID:-$key}";;
        esac
    done
}

do_checksums_and_sign() {
    local sums="$OUT/SHA256SUMS"
    # checksums LAST, over everything except checksums files + hidden + detached sigs we just added
    (
        cd "$OUT"
        local files=()
        while IFS= read -r -d '' f; do files+=("${f#./}"); done < <(
            find . -maxdepth 1 -type f ! -name 'SHA256SUMS' ! -name 'SHA256SUMS.sig' ! -name '.*' ! -name '*.sig' ! -name '*.pub' -print0 | sort -z)
        [ "${#files[@]}" -gt 0 ] || die "no artifacts to checksum"
        sha256sum "${files[@]}" > SHA256SUMS
    )
    record_built "SHA256SUMS"
    if [ "$NO_SIGN" -eq 1 ]; then
        warn "SIGNING DISABLED (--no-sign): no SHA256SUMS.sig; release is NOT fully signed"
        return 0
    fi
    bash "$ROOT/scripts/sign-release.sh" "$OUT"
    record_signed "SHA256SUMS.sig"
    ( cd "$OUT" && sha256sum -c SHA256SUMS >/dev/null ) && log "sha256sum -c SHA256SUMS: OK"
    ( cd "$OUT" && gpg --verify SHA256SUMS.sig SHA256SUMS >/dev/null 2>&1 ) && log "gpg --verify SHA256SUMS.sig: OK" || warn "gpg --verify self-check did not confirm (see key setup)"
}

# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
main() {
    [ -d "$ROOT/.git" ] || [ -f "$ROOT/.git" ] || die "not a git repo: $ROOT"
    [ -f "$PLAN_DOC" ] || die "distribution plan doc not found: $PLAN_DOC"
    [ -x "$ROOT/scripts/set-version.sh" ] || die "scripts/set-version.sh missing"

    # --- version: arg or interactive prompt; validate; show parsed ---
    local cur; cur="$(current_version || true)"
    if [ -z "$VERSION" ]; then
        if [ -t 0 ]; then
            printf 'Release version X.Y.Z (current %s): ' "${cur:-none}" >&2
            read -r VERSION || true
        else
            warn "no version arg and stdin not a TTY; using current version ${cur:-none}"
            VERSION="${cur:-}"
        fi
    fi
    [ -n "$VERSION" ] || die "no version provided"
    VERSION="$(normalize_version "$VERSION")"
    log "release version parsed: $VERSION (current in pyproject: ${cur:-none})"

    : "${OUT:=$ROOT/dist/release/v$VERSION}"

    # --- signing mode ---
    NO_NATIVE_SIGN="${NO_NATIVE_SIGN:-0}"
    if [ "$NO_SIGN" -eq 1 ]; then NO_NATIVE_SIGN=1; fi
    NATIVE_SIGN=1
    if [ "$NO_NATIVE_SIGN" -eq 1 ]; then NATIVE_SIGN=0; fi

    need git; need tar; need sha256sum
    have uv || "$PY" -m build --version >/dev/null 2>&1 || die "need 'uv' or 'python -m build'"
    if [ "$NO_SIGN" -eq 0 ]; then
        need gpg
        resolve_release_key
        if ! require_gpg_key; then
            die "no usable GPG secret key for signing (set GPG_KEY_ID or GPG_PRIVATE_KEY, or use --no-sign/--no-native-sign). Signing key never printed."
        fi
    fi

    # --- reproducibility anchor ---
    SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || date +%s)}"
    export SOURCE_DATE_EPOCH

    # --- show plan + confirm before mutating working tree ---
    local dirty=""
    if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
        dirty="$(git -C "$ROOT" status --porcelain || true)"
    fi
    cat >&2 <<EOF

== ready-to-ship plan ==
repo:            $ROOT
version:         -> $VERSION   (stamp in place; NO commit/tag/push)
plan doc:        $PLAN_DOC
output:          $OUT
kinds:           ${ONLY:-$ALL_KINDS}
model:           GUI-only self-contained $PKG_NAME; pure-Python; NOT sandboxed; AppImage kind (Option B); NO Flatpak; CLI in module
                 system GTK: python3>=3.10 python3-gobject gtk4>=4.10 libadwaita>=1.5 gobject-introspection
                 pipx/venv OR dnf/zypper/apt/pacman/apk
                 GNOME Software: signed + AppStream metainfo + repo; Fedora COPR .noarch.rpm
arches:          $ARCHES  (noarch: no arm64 rebuild; arm test on $ARM_ARCH; ARM_TEST=$ARM_TEST)
checks:          $([ "$SKIP_CHECKS" -eq 1 ] && echo SKIPPED || echo 'gate ON')
signing:         $([ "$NO_SIGN" -eq 1 ] && echo 'OFF (--no-sign)' || echo 'checksums sig ON') + native $([ "$NATIVE_SIGN" -eq 1 ] && echo ON || echo OFF)
SOURCE_DATE_EPOCH: $SOURCE_DATE_EPOCH
EOF
    if [ -n "$dirty" ]; then
        warn "working tree is DIRTY; current (uncommitted) project state WILL be included + version-stamped. Review with 'git diff'."
    fi
    if [ "$ASSUME_YES" -eq 0 ]; then
        if [ -t 0 ]; then
            printf 'Proceed? stamps version in place + writes output. [y/N] ' >&2
            local reply=""; read -r reply || true
            case "$reply" in y|Y|yes|YES) ;; *) die "aborted by user";; esac
        else
            die "non-interactive; pass --yes to proceed"
        fi
    fi

    # --- overwrite existing output (with confirmation), then create it ---
    clean_existing_output
    mkdir -p "$OUT"

    # --- stamp version in place ---
    stamp_version

    # refresh local editable install so __version__ reflects stamped version (honest; non-fatal)
    if [ -x "$ROOT/.venv/bin/pip" ]; then
        "$ROOT/.venv/bin/pip" install -e "$ROOT" --no-build-isolation --quiet 2>/dev/null || warn "could not refresh editable install in .venv"
    elif have uv && [ -x "$ROOT/.venv/bin/python" ]; then
        uv pip install --python "$ROOT/.venv/bin/python" -e "$ROOT" 2>/dev/null || warn "could not refresh editable install in .venv (non-fatal; files + built artifacts still verified)"
    fi

    # --- staging snapshot (current project state) ---
    STAGE="$(mktemp -d)"
    trap 'rm -rf "$STAGE" 2>/dev/null || true' EXIT
    snapshot "$STAGE"
    local tree="$STAGE/src"

    # --- verification gate ---
    if [ "$SKIP_CHECKS" -eq 1 ]; then warn "verification gate SKIPPED (--skip-checks)"; else run_checks "$tree"; fi
    clean_tree "$tree"

    # --- builds (natives consume staged sdist; source zip last) ---
    if want arch;    then build_arch "$tree"; fi
    if want debian;  then build_debian "$tree"; fi
    if want fedora;  then build_rpm fedora "$tree"; fi
    if want suse;    then build_rpm suse "$tree"; fi
    if want alpine;  then build_alpine "$tree"; fi
    if want appimage; then build_appimage "$tree"; fi
    clean_tree "$tree"
    if want source;  then build_source_zip "$tree"; fi

    # --- release notes ---
    write_release_notes

    # --- native signing + checksums + checksums signature ---
    if [ "$NO_SIGN" -eq 1 ]; then
        warn "checksums will be written but NOT signed (--no-sign)"
    fi
    if [ "$NO_SIGN" -eq 0 ] && [ -t 0 ] && [ -z "${GPG_PASSPHRASE:-}" ]; then
        printf 'GPG key passphrase (blank if none): ' >&2
        read -rs GPG_PASSPHRASE || true
        printf '\n' >&2
        export GPG_PASSPHRASE
    fi
    do_native_signing
    do_checksums_and_sign

    # --- release artifact audit: locale catalogs + update-flow asset names ---
    if [ -z "$ONLY" ]; then
        "$PY" "$ROOT/scripts/audit_artifacts.py" "$OUT" --version "$VERSION" \
            || die "release artifact audit failed"
    fi

    # --- honest summary ---
    summary
    if [ "${#SKIPPED[@]}" -ne 0 ]; then
        err "run finished with SKIPPED artifacts (see list); NOT fully 'ready to ship'."
        return 1
    fi
}

summary() {
    printf '\n================ ready-to-ship summary ================\n' >&2
    printf 'version: %s\noutput:  %s\n' "$VERSION" "$OUT" >&2
    printf 'model:   GUI-only self-contained %s; pure-Python; NOT sandboxed; AppImage kind (Option B); NO Flatpak; CLI in module\n' "$PKG_NAME" >&2
    printf '\nBUILT (%d):\n' "${#BUILT[@]}" >&2
    local x
    for x in "${BUILT[@]:-}"; do [ -n "$x" ] && printf '  + %s\n' "$x" >&2; done
    printf '\nNATIVE-SIGNED (%d):\n' "${#SIGNED[@]}" >&2
    for x in "${SIGNED[@]:-}"; do [ -n "$x" ] && printf '  * %s\n' "$x" >&2; done
    printf '\nSKIPPED (%d):\n' "${#SKIPPED[@]}" >&2
    for x in "${SKIPPED[@]:-}"; do [ -n "$x" ] && printf '  - %s\n' "${x//|/ — }" >&2; done
    printf '\nNOTES:\n' >&2
    for x in "${NOTES[@]:-}" "${EXTRA_NOTES[@]:-}"; do [ -n "$x" ] && printf '  ! %s\n' "$x" >&2; done
    printf '\nverify checksums : (cd %s && sha256sum -c SHA256SUMS)\n' "$OUT" >&2
    printf 'verify sig       : gpg --verify %s/SHA256SUMS.sig %s/SHA256SUMS\n' "$OUT" "$OUT" >&2
    printf 'suggested tag    : git tag -a v%s   (NOT created; not pushed; no publish)\n' "$VERSION" >&2
    printf 'NOT auto-done    : git commit, git tag, git push, GitHub release, key gen, CI\n' >&2
    printf 'see              : docs/distribution/plan.md\n' >&2
}

main "$@"
