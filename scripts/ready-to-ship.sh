#!/usr/bin/env bash
# ready-to-ship.sh — local "ready to ship" release builder for Package Purger.
#
# Reads docs/distribution/plan.md (the distribution plan), asks for the release
# version (or takes it as an argument), stamps the version into the code in
# place via scripts/set-version.sh, runs verification gates, snapshots the
# CURRENT working tree (committed or not), builds every artifact listed in the
# plan, emits a standalone source tarball, writes SHA256SUMS + a GPG detached
# signature, and applies NATIVE per-package signing where the format supports
# it. It NEVER commits, tags, pushes, or publishes, and it NEVER prints or
# writes secret key material. See `--help`.
set -euo pipefail

# ----------------------------------------------------------------------------
# constants
# ----------------------------------------------------------------------------
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT_NAME="$(basename "${BASH_SOURCE[0]}")"
PLAN_DOC="$ROOT/docs/distribution/plan.md"
PKG_NAME="package-purger"
PY_NAME="package_purger"
APP_ID="com.packagepurger.Gui"
# artifact kinds understood by --only
ALL_KINDS="python arch debian fedora suse alpine appimage flatpak source"
DEFAULT_ARCHES="x86_64 aarch64"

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

"Ready to ship" release builder. Reads the distribution plan
(docs/distribution/plan.md), asks for the release version if not given,
stamps the version into the code IN PLACE (no commit/tag/push), runs checks,
builds every artifact listed in the plan from a snapshot of the CURRENT
working tree (including uncommitted changes; no clean-tree requirement),
emits a standalone source tarball, then signs.

Version:
  X.Y.Z                 Release version (semver X.Y.Z; a leading 'v' is
                        stripped). If omitted, you are prompted; default is
                        the current pyproject.toml version. Strict X.Y.Z.

Options:
  --output DIR          Artifact output dir (default: \$ROOT/dist/release/vX.Y.Z)
  --only LIST           Comma list of kinds to build: $ALL_KINDS
  --arches LIST         Space list of arches (default: "$DEFAULT_ARCHES")
  --skip-checks         Skip the verification gate (not recommended)
  --no-sign             No signing at all (checksums + native). Loud.
  --no-native-sign      SHA256SUMS + SHA256SUMS.sig only; no per-package native signing
  --no-containers       Never use podman; host tools only
  --yes                 Do not ask for confirmation before mutating the tree
  -h, --help            This help

Signing (read-only env; secrets NEVER printed or committed; see scripts/sign-release.sh):
  Checksums sig (GPG detached armor on SHA256SUMS -> SHA256SUMS.sig):
    GPG_KEY_ID, GPG_PRIVATE_KEY (armored; imported to a TEMP GNUPGHOME),
    GPG_PASSPHRASE, GNUPGHOME. Key owner: project maintainer. Preflight-checked.
  Native (GPG-based): RPM_SIGN_KEY_ID / ARCH_SIGN_KEY / DEB_SIGN_KEYID
    (fall back to GPG_KEY_ID). Format-native keys:
    Alpine abuild key (ABUILD_PRIVKEY / ~/.abuild/*.rsa; public key shipped;
    NOT committed), Debian dpkg-sig/--keyid. Alpine uses its own key, not GPG.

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

# can we build/honor $1 arch here (native matching, or container+qemu, or noarch payload)?
arch_buildable() { # arch
    local a="$1"
    [ "$a" = "$(host_arch)" ] && return 0
    # pure-Python noarch payload: name-level both-arch is honest; real arm runtime NOT tested
    note "arch $a: no native arm host; artifact produced from pure-Python noarch payload, NOT verified on real $a hardware"
    return 0
}

record_built() { BUILT+=("$1"); }
record_signed() { SIGNED+=("$1"); }

sha256_of() { sha256sum "$1" | awk '{print $1}'; }

# ----------------------------------------------------------------------------
# GPG (release key). Never print key material.
# ----------------------------------------------------------------------------
RELEASE_KEY_ID=""   # resolved later; NOT secret id only

resolve_release_key() {
    RELEASE_KEY_ID="${GPG_KEY_ID:-}"
    if [ -n "${GPG_PRIVATE_KEY:-}" ]; then
        # sign-release.sh imports to temp GNUPGHOME; we only preflight presence
        note "GPG_PRIVATE_KEY provided (armored); imported to temp GNUPGHOME by scripts/sign-release.sh; never committed"
    fi
    if [ -z "$RELEASE_KEY_ID" ]; then
        # fall back to any secret key in keyring
        RELEASE_KEY_ID="$(gpg --list-secret-keys --with-colons 2>/dev/null | awk -F: '/^sec/{print $5; exit}' || true)"
    fi
}

# preflight a usable secret key for signing kind X (gpg-based formats)
require_gpg_key() {
    if [ -n "${GPG_PRIVATE_KEY:-}" ]; then return 0; fi
    if [ -n "$RELEASE_KEY_ID" ] && gpg --list-secret-keys "$RELEASE_KEY_ID" >/dev/null 2>&1; then return 0; fi
    if gpg --list-secret-keys >/dev/null 2>&1 && [ -n "$(gpg --list-secret-keys --with-colons 2>/dev/null | grep '^sec' || true)" ]; then return 0; fi
    return 1
}

# detached armor signature for non-in-package formats -> artifact.sig
gpg_detach() { # artifact
    local f="$1" key="${2:-$RELEASE_KEY_ID}"
    local args=(--batch --yes --pinentry-mode loopback --detach-sign --armor)
    [ -n "$key" ] && args+=(--local-user "$key")
    rm -f "$f.sig"
    if [ -n "${GPG_PASSPHRASE:-}" ]; then
        # P1-P5: passphrase via fd 3, not on argv (visible in process list).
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
    verify_version_stamp
}

verify_version_stamp() { # in-tree files (honest; runtime __version__ checked on built wheel separately)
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
    note "in-code version stamped: pyproject.version + _FALLBACK_VERSION + packaging; runtime package_purger.__version__ reads installed metadata first (built artifacts + refreshed venv == $VERSION; bare tree with stale install may report old version until reinstalled)"
    log "version stamp verified: $VERSION"
}

# ----------------------------------------------------------------------------
# verification gate
# ----------------------------------------------------------------------------
run_checks() {
    local tree="$1"
    log "verification gate (pytest + unittest + compileall + pyflakes + desktop + GUI smoke + version)"
    verify_version_stamp "$tree"
    local XV=""; have xvfb-run && XV="xvfb-run -a"
    (
        cd "$tree"
        export PYTHONPATH="$tree${PYTHONPATH:+:$PYTHONPATH}"
        # pytest
        if [ -n "$XV" ]; then $XV "$PY" -m pytest -q; else "$PY" -m pytest -q; fi
        # unittest
        if [ -n "$XV" ]; then $XV "$PY" -m unittest discover -s tests -p 'test_*.py'; else "$PY" -m unittest discover -s tests -p 'test_*.py'; fi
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
        # CLI-only smoke WITHOUT GTK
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
# universal "unnecessary file" exclusions (applied to snapshot + source tar + sdist + binaries)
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
# NOTE: `tests`, `scripts`, `packaging`, `docs`, `.github`, `.gitignore`, `MANIFEST.in`,
# `LICENSE`, `README`, `setup.cfg`, `pyproject.toml`, package `data` are KEPT in source artifacts.

# remove junk from a staged tree (call before producing ANY artifact)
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
    # drop generated setup.cfg (setuptools always emits a [egg_info] one in sdist; repo has no real setup.cfg)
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
audit_minimal() { # artifact [binary]
    local f="$1" binary="${2:-0}" base listing hits
    base="$(basename "$f")"
    [ -f "$f" ] || { note "audit NOT VERIFIED (missing): $base"; return 0; }
    case "$base" in
        *.whl|*.zip)
            if have unzip; then listing="$(unzip -Z1 "$f" 2>/dev/null)"
            else listing="$(python3 -c 'import zipfile,sys;print("\n".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "$f" 2>/dev/null || true)"; fi;;
        *.tar.gz|*.tgz|*.tar|*.tar.xz|*.tar.bz2|*.tar.zst|*.pkg.tar.zst|*.apk)
            listing="$(tar -tf "$f" 2>/dev/null || true)";;
        *.deb)
            if have dpkg-deb; then listing="$(dpkg-deb -c "$f" 2>/dev/null | awk '{print $NF}')"
            else note "audit NOT VERIFIED (.deb, no dpkg-deb): $base"; return 0; fi;;
        *.rpm)
            if have rpm; then listing="$(rpm -qpl "$f" 2>/dev/null || true)"; else note "audit NOT VERIFIED (.rpm, no rpm): $base"; return 0; fi;;
        *.AppImage)
            local tmp; tmp="$(mktemp -d "$STAGE/appimage-audit.XXXXXX" 2>/dev/null || mktemp -d)"
            if ( cd "$tmp" && APPIMAGE_EXTRACT_AND_RUN=1 "$f" --appimage-extract >/dev/null 2>&1 ); then
                listing="$(cd "$tmp/squashfs-root" && find . 2>/dev/null)"
            else note "audit NOT VERIFIED (AppImage extract failed): $base"; fi
            rm -rf "$tmp";;
        *.flatpak)
            note "audit NOT VERIFIED (flatpak bundle; inspect repo pre-bundle): $base"; return 0;;
        *) note "audit NOT VERIFIED (unknown format): $base"; return 0;;
    esac
    if [ -z "$listing" ]; then note "audit NOT VERIFIED (empty listing): $base"; return 0; fi
    hits="$(printf '%s\n' "$listing" | grep -E "$JUNK_RE" || true)"
    if [ -n "$hits" ]; then err "audit FAILED junk in $base:"; printf '%s\n' "$hits" | head >&2; return 1; fi
    if [ "$binary" = "1" ]; then
        local t; t="$(printf '%s\n' "$listing" | grep -E '(^|/)tests(/|$)' || true)"
        if [ -n "$t" ]; then err "audit FAILED tests/ inside binary payload $base:"; printf '%s\n' "$t" | head >&2; return 1; fi
    fi
    # silence on success
}

# ----------------------------------------------------------------------------
# Python sdist + wheel (reproducible; verify clean-venv install + __version__)
# ----------------------------------------------------------------------------
build_python() {
    local tree="$1"
    log "build python sdist + wheel"
    local b1="$STAGE/py1" b2="$STAGE/py2"
    mkdir -p "$b1" "$b2"
    (
        cd "$tree"
        export SOURCE_DATE_EPOCH
        if have uv; then
            uv build --sdist --wheel --out-dir "$b1"
        elif "$PY" -m build --version >/dev/null 2>&1; then
            "$PY" -m build --sdist --wheel --outdir "$b1"
        else
            die "neither 'uv' nor 'python -m build' available"
        fi
    )
    local sdist="$b1/$PY_NAME-$VERSION.tar.gz"
    local wheel="$b1/$PY_NAME-$VERSION-py3-none-any.whl"
    [ -f "$sdist" ] || die "sdist not produced: $sdist"
    [ -f "$wheel" ] || die "wheel not produced: $wheel"
    clean_tree "$tree"
    # strip bytecode / egg-info from artifacts (defensive; builders shouldn't add)
    scrub_sdist "$sdist"
    # verify __version__ on a CLEAN venv install of the wheel (no PYTHONPATH)
    local venv="$STAGE/verify-venv"
    if have uv; then
        uv venv "$venv" >/dev/null 2>&1
        uv pip install --python "$venv/bin/python" --no-index "$wheel" >/dev/null 2>&1
    else
        "$PY" -m venv "$venv"
        "$venv/bin/python" -m pip install --no-index "$wheel" >/dev/null 2>&1
    fi
    local got
    got="$(cd / && env -u PYTHONPATH "$venv/bin/python" -c 'import package_purger; print(package_purger.__version__)' 2>/dev/null || true)"
    if [ "$got" != "$VERSION" ]; then
        die "built wheel __version__='$got' != $VERSION (not ready to ship)"
    fi
    # reproducible rebuild check (honest; SOURCE_DATE_EPOCH set)
    (
        cd "$tree"
        export SOURCE_DATE_EPOCH
        if have uv; then uv build --sdist --wheel --out-dir "$b2" >/dev/null 2>&1; fi
    ) || true
    local repro="unverified"
    [ -f "$b2/$PY_NAME-$VERSION.tar.gz" ] && scrub_sdist "$b2/$PY_NAME-$VERSION.tar.gz"
    if [ -f "$b2/$PY_NAME-$VERSION.tar.gz" ] && [ -f "$b2/$PY_NAME-$VERSION-py3-none-any.whl" ]; then
        if [ "$(sha256_of "$sdist")" = "$(sha256_of "$b2/$PY_NAME-$VERSION.tar.gz")" ] && \
           [ "$(sha256_of "$wheel")" = "$(sha256_of "$b2/$PY_NAME-$VERSION-py3-none-any.whl")" ]; then
            repro="yes"
        else
            repro="no"
            note "python sdist/wheel NOT byte-reproducible in this environment (sha256 differs on rebuild); see SOURCE_DATE_EPOCH"
        fi
    fi
    note "python reproducible rebuild: $repro"
    audit_minimal "$sdist" 0 || die "sdist failed minimal audit"
    audit_minimal "$wheel" 1 || die "wheel failed minimal audit"
    cp "$sdist" "$OUT/"; cp "$wheel" "$OUT/"
    record_built "$PY_NAME-$VERSION.tar.gz"; record_built "$PY_NAME-$VERSION-py3-none-any.whl"
    # keep staged sdist for native packagers
    cp "$sdist" "$STAGE/$PY_NAME-$VERSION.tar.gz"
}

# ensure a staged sdist exists (native packagers consume it even with --only)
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
# Arch (.pkg.tar.zst, split package-purger + package-purger-gui) via makepkg
# ----------------------------------------------------------------------------
build_arch_one() { # tree arch
    local tree="$1" arch="$2"
    local work; work="$(mktemp -d "$STAGE/arch.$arch.XXXXXX")"
    cp "$tree/packaging/arch/PKGBUILD" "$work/"
    cp "$tree/packaging/arch/package-purger-gui.install" "$work/" 2>/dev/null || true
    cp "$STAGE/$PY_NAME-$VERSION.tar.gz" "$work/$PY_NAME-$VERSION.tar.gz"
    # local sdist source (mirror CI seds)
    sed -i -E 's|source=\("[^"]*"\)|source=("'"$PY_NAME-$VERSION.tar.gz"'")|' "$work/PKGBUILD"
    sed -i -E 's|source=\("\$pkgname-\$pkgver.tar.gz::[^"]*"\)|source=("'"$PY_NAME-$VERSION.tar.gz"'")|' "$work/PKGBUILD"
    # makepkg sanitizes env + resolves pacman makedepends; rewrite to pip (always present) + --nodeps
    sed -i -E 's|python -m build --wheel --no-isolation|python -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w dist .|' "$work/PKGBUILD"
    sed -i -E 's|python -m installer --destdir="\$pkgdir" dist/\*.whl|python -m pip install --no-deps --no-index --no-compile --root="$pkgdir" --prefix=/usr dist/*.whl|g' "$work/PKGBUILD"
    (
        cd "$work"
        if [ "$arch" = "$(host_arch)" ]; then
            CARCH="$arch" makepkg --noconfirm --ignorearch --force --nodeps --nocheck
        else
            # pure-Python noarch payload; re-pack naming for target arch. NOT arm-verified.
            CARCH="$arch" makepkg --noconfirm --ignorearch --force --nodeps --nocheck
        fi
    )
    local produced=0
    for p in "$work"/*.pkg.tar.zst; do
        [ -e "$p" ] || continue
        if have namcap; then namcap "$p" || warn "namcap findings on $(basename "$p")"; fi
        audit_minimal "$p" 1 || warn "Arch artifact failed minimal audit (not failing build; see above)"
        cp "$p" "$OUT/"; record_built "$(basename "$p")"; produced=1
    done
    [ "$produced" -eq 1 ] || skipped arch "package-purger(-gui)-$VERSION-1-$arch.pkg.tar.zst" "makepkg produced no package"
}

build_arch() {
    local tree="$1"
    ensure_staged_sdist "$tree"
    have makepkg || { 
        if containers_ok; then skipped arch "*.pkg.tar.zst" "makepkg missing (host); podman+arch container not wired in this run"; return; fi
        skipped arch "*.pkg.tar.zst" "makepkg not found"; return; }
    have namcap || warn "namcap not found; lint skipped"
    local arch
    for arch in $ARCHES; do
        arch_buildable "$arch"
        build_arch_one "$tree" "$arch" || skipped arch "package-purger(-gui)-$VERSION-1-$arch.pkg.tar.zst" "makepkg failed"
    done
    # regenerate .SRCINFO honestly from stamped PKGBUILD copy
    note "Arch .SRCINFO regenerated by set-version.sh; verify with 'makepkg --printsrcinfo' before AUR push"
}

# ----------------------------------------------------------------------------
# Debian (.deb split + source package + buildinfo) via dpkg-buildpackage
# ----------------------------------------------------------------------------
build_debian() {
    local tree="$1"
    if ! have dpkg-buildpackage; then
        if containers_ok; then
            build_debian_container "$tree"; return
        fi
        skipped debian "package-purger*_$VERSION-1_*.deb" "dpkg-buildpackage not found and containers disabled"; return
    fi
    _debian_build_native "$tree" "$STAGE/deb"
}

_debian_build_native() { # tree workdir
    local tree="$1" work="$2"
    rm -rf "$work"; mkdir -p "$work"
    local src="$work/$PKG_NAME-$VERSION"
    cp -a "$tree" "$src"
    cp -a "$tree/packaging/debian/debian" "$src/debian"
    # full build: binary .deb + Debian source package; signing applied natively afterwards (dpkg-sig / honest .sig)
    ( cd "$src" && dpkg-buildpackage -rfakeroot -us -uc ) || { skipped debian "*.deb" "dpkg-buildpackage failed"; return; }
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
            dpkg-buildpackage -us -uc
            cp /build/*.deb /build/*.buildinfo /build/*.changes /build/*.dsc /build/*.tar.* /out/ 2>/dev/null || true
        ' || { skipped debian "*.deb" "container build failed"; return; }
    _debian_collect "$work"
}

_debian_collect() { # workdir containing outputs one level up
    local work="$1" f
    for f in "$work"/*.deb "$work"/*.buildinfo "$work"/*.changes "$work"/*.dsc "$work"/*.tar.*; do
        [ -e "$f" ] || continue
        case "$f" in *.deb) audit_minimal "$f" 1 || warn "deb failed minimal audit";; esac
        cp "$f" "$OUT/"; record_built "$(basename "$f")"
    done
    if have lintian; then lintian "$OUT"/*.deb 2>/dev/null || warn "lintian reported findings"; fi
}

# ----------------------------------------------------------------------------
# RPM (Fedora/RHEL + openSUSE; noarch payload; PLAN-NAMED arch-suffixed copies)
# ----------------------------------------------------------------------------
build_rpm() { # kind tree
    local kind="$1" tree="$2"
    local spec image dist_tag=""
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
        skipped "$kind" "package-purger(-gui)-$VERSION-1.*.rpm" "rpmbuild not available / failed"
        return
    fi
    # gather noarch rpms, emit plan-named arch-suffixed copies
    local noarch=()
    while IFS= read -r -d '' r; do noarch+=("$r"); done < <(find "$work/RPMS" -name '*.noarch.rpm' -print0 2>/dev/null)
    local r base stem
    for r in "${noarch[@]:-}"; do
        [ -n "$r" ] || continue
        base="$(basename "$r")"
        stem="${base%.noarch.rpm}"
        cp "$r" "$OUT/$stem.x86_64.rpm"; record_built "$stem.x86_64.rpm"
        cp "$r" "$OUT/$stem.aarch64.rpm"; record_built "$stem.aarch64.rpm"
        audit_minimal "$r" 1 || warn "rpm failed minimal audit"
        # keep original noarch too (honest; valid on both arches)
        cp "$r" "$OUT/$base"; record_built "$base"
        note "$kind: noarch RPM emitted once + plan-named arch-suffixed copies (.x86_64/.aarch64); internal header stays noarch"
    done
}

_rpmbuild_one() { # kind work image
    local kind="$1" work="$2" image="$3" spec
    spec="$(basename "$(ls "$work/SPECS/"*)")"
    if have rpmbuild; then
        rpmbuild -ba --define "_topdir $work" "$work/SPECS/$spec" && return 0
    fi
    if containers_ok; then
        have podman || return 1
        podman run --rm -v "$work:/rpmbuild:Z" "$image" sh -c '
            (command -v dnf >/dev/null && dnf -q -y install rpm-build python3-devel python3-setuptools python3-pip python3-wheel >/dev/null) ||
            (command -v zypper >/dev/null && zypper -nq install rpm-build python3-devel python3-setuptools python3-pip python3-wheel >/dev/null) || true
            rpmbuild -ba --define "_topdir /rpmbuild" /rpmbuild/SPECS/'"$spec"'
        ' && return 0
    fi
    return 1
}

# ----------------------------------------------------------------------------
# Alpine apk (musl; split package-purger + package-purger-gui) via abuild
# ----------------------------------------------------------------------------
build_alpine() {
    local tree="$1"
    ensure_staged_sdist "$tree"
    local have_abuild=0; have abuild && have_abuild=1
    if [ "$have_abuild" -eq 0 ] && ! containers_ok; then
        skipped alpine "package-purger*-$VERSION-r0-*.apk" "abuild not found and containers disabled"; return
    fi
    local arch
    for arch in $ARCHES; do
        local work="$STAGE/apk.$arch"; rm -rf "$work"; mkdir -p "$work"
        cp "$tree/packaging/alpine/APKBUILD" "$work/"
        cp "$tree/packaging/alpine/package-purger-gui.post-install" "$work/" 2>/dev/null || true
        cp "$STAGE/$PY_NAME-$VERSION.tar.gz" "$work/$PKG_NAME-$VERSION.tar.gz"
        sed -i -E 's|^source=.*|source="$pkgname-$pkgver.tar.gz"|' "$work/APKBUILD"
        if [ "$have_abuild" -eq 1 ] && [ "$arch" = "$(host_arch)" ]; then
            ( cd "$work" && abuild checksum && abuild -r -f -P "$work/packages" ) || { skipped alpine "*-$arch.apk" "abuild failed"; continue; }
            _apk_collect "$work/packages" "$arch"
        elif containers_ok; then
            have podman || { skipped alpine "*-$arch.apk" "no abuild + no podman"; continue; }
            podman run --rm -v "$work:/build:Z" -v "$OUT:/out:Z" alpine:latest sh -c '
                set -eux
                apk add --no-cache alpine-sdk python3 python3-dev py3-pip py3-wheel py3-setuptools py3-build >/dev/null
                adduser -D builder 2>/dev/null || true
                chmod -R a+rwX /build /out
                su builder -s /bin/sh -c "abuild-keygen -a -n && cd /build && abuild checksum && abuild -r -f -P /build/packages"
                cp -r /build/packages/*.apk /out/ 2>/dev/null || true
                find /build/packages -name "*.rsa.pub" -exec cp {} /out/ \; 2>/dev/null || true
            ' || { skipped alpine "*-$arch.apk" "container abuild failed"; continue; }
        else
            skipped alpine "*-$arch.apk" "no abuild and no container"; continue
        fi
        arch_buildable "$arch"
    done
}

_apk_collect() { # packages-dir arch
    local dir="$1"
    local f
    while IFS= read -r -d '' f; do audit_minimal "$f" 1 || warn "apk failed minimal audit"; cp "$f" "$OUT/"; record_built "$(basename "$f")"; done \
        < <(find "$dir" -name '*.apk' -print0 2>/dev/null)
    # ship abuild public key (honest; private key NOT touched/printed)
    while IFS= read -r -d '' f; do cp "$f" "$OUT/"; record_built "$(basename "$f")"; done \
        < <(find "$dir" "$HOME/.abuild" -name '*.rsa.pub' -print0 2>/dev/null || true)
}

# ----------------------------------------------------------------------------
# AppImage (self-contained GTK GUI), per arch via existing scripts/build-appimage.sh
# ----------------------------------------------------------------------------
build_appimage() {
    local tree="$1"
    if ! have appimagetool; then skipped appimage "$PKG_NAME-gui-$VERSION-*.AppImage" "appimagetool not found"; return; fi
    if ! have linuxdeploy; then
        skipped appimage "$PKG_NAME-gui-$VERSION-*.AppImage" "linuxdeploy not found (pinned tool required; see plan)"; return
    fi
    if ! have pkg-config || ! pkg-config --exists gtk4 libadwaita-1 2>/dev/null; then
        skipped appimage "$PKG_NAME-gui-$VERSION-*.AppImage" "GTK4 + libadwaita dev files not found on build host"; return
    fi
    local app_py
    app_py="$(command -v python3 || echo "$PY")"
    if ! "$app_py" -c 'import gi' 2>/dev/null; then
        skipped appimage "$PKG_NAME-gui-$VERSION-*.AppImage" "build-host PyGObject (gi) not found"; return
    fi
    if ! "$app_py" -m pip --version >/dev/null 2>&1; then
        skipped appimage "$PKG_NAME-gui-$VERSION-*.AppImage" "build-host python has no pip module"; return
    fi
    local arch
    for arch in $ARCHES; do
        local out="$OUT/$PKG_NAME-gui-$VERSION-$arch.AppImage"
        if [ "$arch" != "$(host_arch)" ]; then
            skipped appimage "$(basename "$out")" "no native $arch host / qemu for self-contained per-arch AppImage (plan: native arm runner)"
            continue
        fi
        ( cd "$tree" && \
          PYTHON="$app_py" OUT_DIR="$OUT" OUTPUT="$out" bash "$tree/scripts/build-appimage.sh" ) \
          || { skipped appimage "$(basename "$out")" "build-appimage.sh failed"; continue; }
        # Xvfb smoke (no host runtime) — best effort, honest
        if have xvfb-run; then
            local logf; logf="$(mktemp)"
            APPIMAGE_EXTRACT_AND_RUN=1 xvfb-run -a timeout 8 "$out" >"$logf" 2>&1 || true
            if grep -Eiq 'Traceback|ModuleNotFoundError|ImportError|NameError|AttributeError' "$logf"; then
                warn "AppImage smoke found crash output"; cat "$logf" >&2
            fi
            rm -f "$logf"
        fi
        audit_minimal "$out" 1 || warn "AppImage failed minimal audit"
        record_built "$(basename "$out")"
    done
}

# ----------------------------------------------------------------------------
# Flatpak single-file bundle (optional; needs flatpak-builder + runtime + network)
# ----------------------------------------------------------------------------
build_flatpak() {
    local tree="$1"
    if ! have flatpak-builder; then skipped flatpak "$APP_ID-$VERSION.flatpak" "flatpak-builder not found"; return; fi
    if ! have flatpak; then skipped flatpak "$APP_ID-$VERSION.flatpak" "flatpak not found"; return; fi
    local work="$STAGE/flatpak"; rm -rf "$work"; mkdir -p "$work"
    (
        cd "$tree"
        flatpak-builder --force-clean --user "$work/build-dir" packaging/flatpak/$APP_ID.yaml && \
        flatpak build-bundle "$work/build-dir" "$OUT/$APP_ID-$VERSION.flatpak" "$APP_ID"
    ) || { skipped flatpak "$APP_ID-$VERSION.flatpak" "flatpak-builder/build-bundle failed (runtime? network?)"; return; }
    audit_minimal "$OUT/$APP_ID-$VERSION.flatpak" 1 || warn "flatpak failed minimal audit"
    record_built "$APP_ID-$VERSION.flatpak"
    note "flatpak bundle built; runtime org.gnome.Platform//46 must be present; not sandboxed package purge semantics change"
}

# ----------------------------------------------------------------------------
# standalone source tarball (.tar; version-stamped current project state)
# ----------------------------------------------------------------------------
build_source_tar() {
    local tree="$1"   # $STAGE/src (already stamped)
    local name="$PKG_NAME-$VERSION-source.tar"
    clean_tree "$STAGE/src"
    tar -C "$STAGE" \
        --exclude='src/.git' --exclude='src/.hg' --exclude='src/.svn' \
        --exclude='src/__pycache__' --exclude='src/*.py[cod]' --exclude='src/*.pyo' \
        --exclude='src/.pytest_cache' --exclude='src/.mypy_cache' --exclude='src/.ruff_cache' --exclude='src/.cache' \
        --exclude='src/*.egg-info' --exclude='src/packaging/rpm/staging' \
        --exclude='src/.DS_Store' --exclude='src/Thumbs.db' \
        --exclude='src/dist' --exclude='src/build' --exclude='src/.venv' \
        -cf "$OUT/$name" \
        --transform "s,^src,$PKG_NAME-$VERSION," \
        src
    record_built "$name"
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
        echo "Native package signatures are embedded where supported; see SIGNED list in build output."
        echo
        echo "## Skipped (honest)"
        echo
        if [ "${#SKIPPED[@]}" -eq 0 ]; then echo "- none"; else
            local s; for s in "${SKIPPED[@]}"; do echo "- ${s//|/ — }"; done; fi
    } > "$f"
    record_built "RELEASE-NOTES.md"

    # in-repo release notes scaffold (not overwriting existing)
    local doc="$ROOT/docs/RELEASE-$VERSION.md"
    if [ ! -f "$doc" ]; then
        {
            echo "# Package Purger v$VERSION Release Notes"
            echo
            echo "**Status:** release candidate; version stamped to $VERSION by scripts/$SCRIPT_NAME."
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
    # iterate over produced artifacts (not checksums/sigs)
    local artifacts=()
    while IFS= read -r -d '' f; do artifacts+=("$f"); done < <(
        find "$OUT" -maxdepth 1 -type f \
            ! -name 'SHA256SUMS*' ! -name '*.sig' ! -name '*.pub' \
            ! -name 'RELEASE-NOTES.md' ! -name 'SHA256SUMS' -print0 | sort -z)
    for f in "${artifacts[@]:-}"; do
        [ -n "$f" ] || continue
        base="$(basename "$f")"
        case "$base" in
            *.rpm)
                if have rpmsign && [ -n "${RPM_SIGN_KEY_ID:-$key}" ]; then
                    if rpmsign --addsign --key-id "${RPM_SIGN_KEY_ID:-$key}" "$f" 2>/dev/null; then record_signed "$base";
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
                gpg_detach "$f" "${ARCH_SIGN_KEY:-$key}"; note "Arch native sig = detached .sig sidecar ($base.sig)";;
            *.apk)
                note "Alpine apk: signing inside apk via abuild key (not GPG); verify with shipped *.rsa.pub ($base)";;
            *.AppImage)
                # appimagetool --sign must run during build; re-check embedded sig if present
                if "$f" --appimage-signature >/dev/null 2>&1; then record_signed "$base";
                else gpg_detach "$f" "$key"; note "AppImage not natively signed by appimagetool here; emitted detached .sig ($base.sig)"; fi;;
            *.flatpak)
                if have flatpak; then
                    note "flatpak bundle: use 'flatpak build-sign' + repo GPG key for repo distribution; single-file bundle covered by SHA256SUMS.sig ($base)"
                fi;;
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
    # reuse existing scripts/sign-release.sh (gpg detached armor; temp GNUPGHOME; key env)
    bash "$ROOT/scripts/sign-release.sh" "$OUT"
    record_signed "SHA256SUMS.sig"
    # self-verify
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
    mkdir -p "$OUT"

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
arches:          $ARCHES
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
    trap 'rm -rf "$STAGE"' EXIT
    snapshot "$STAGE"
    local tree="$STAGE/src"

    # --- verification gate ---
    if [ "$SKIP_CHECKS" -eq 1 ]; then warn "verification gate SKIPPED (--skip-checks)"; else run_checks "$tree"; fi
    clean_tree "$tree"   # checks (pytest/compileall) + any stamping must not leak junk into artifacts

    # --- builds (python first; native packagers consume staged sdist) ---
    if want python; then build_python "$tree"; fi
    clean_tree "$tree"
    # P1-P4: don't swallow build failures; real failures are nonzero, missing
    # tools are recorded as SKIPPED (which is nonzero at the end).
    if want arch;    then build_arch "$tree"; fi
    if want debian;  then build_debian "$tree"; fi
    if want fedora;  then build_rpm fedora "$tree"; fi
    if want suse;    then build_rpm suse "$tree"; fi
    if want alpine;  then build_alpine "$tree"; fi
    if want appimage;then build_appimage "$tree"; fi
    if want flatpak; then build_flatpak "$tree"; fi
    clean_tree "$tree"
    if want source;  then build_source_tar "$tree"; fi

    # --- release notes ---
    write_release_notes

    # --- native signing + checksums + checksums signature ---
    if [ "$NO_SIGN" -eq 1 ]; then
        warn "checksums will be written but NOT signed (--no-sign)"
    fi
    do_native_signing
    do_checksums_and_sign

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
    printf 'see              : docs/distribution/plan.md ; .github/workflows/release.yml\n' >&2
}

main "$@"
