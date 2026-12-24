#!/usr/bin/env bash
# distro-test.sh — run the container distro test matrix for Package Purger.
#
# Reads tests/matrix.tsv (id, image, kind, tier, notes), runs one disposable
# rootless Podman container per row, and writes PASS/FAIL/SKIPPED per row.
#
# Safety: the host repository is mounted READ-ONLY at /src; each container
# gets its own writable work directory under the run dir; containers are
# started with --rm and never touch host package managers.
#
# Usage: scripts/distro-test.sh [options]
#   --only LIST        Comma-separated matrix id prefixes (e.g. arch,fedora)
#   --jobs N           Parallel containers (default 1)
#   --run-dir DIR      Output dir (default dist/test-runs/<UTC stamp>/distro)
#   --artifacts        Require + install built artifacts from --artifact-dir
#   --artifact-dir DIR Release artifact dir (default: newest dist/release/v*)
#   -h, --help         This help
set -euo pipefail

bash -n "${BASH_SOURCE[0]}" || exit 1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MATRIX="$ROOT/tests/matrix.tsv"
ONLY=""
JOBS=1
RUN_DIR=""
WITH_ARTIFACTS=0
ARTIFACT_DIR=""
CONTAINER_TIMEOUT="${CONTAINER_TIMEOUT:-1800}"

usage() {
    sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --only) ONLY="${2:?--only needs LIST}"; shift 2;;
        --jobs) JOBS="${2:?--jobs needs N}"; shift 2;;
        --run-dir) RUN_DIR="${2:?--run-dir needs DIR}"; shift 2;;
        --artifacts) WITH_ARTIFACTS=1; shift;;
        --artifact-dir) ARTIFACT_DIR="${2:?--artifact-dir needs DIR}"; shift 2;;
        -h|--help) usage; exit 0;;
        *) echo "distro-test.sh: unknown option: $1 (see --help)" >&2; exit 2;;
    esac
done

case "$JOBS" in
    ''|*[!0-9]*|0) echo "distro-test.sh: --jobs must be a positive integer" >&2; exit 2;;
esac

[ -f "$MATRIX" ] || { echo "distro-test.sh: matrix not found: $MATRIX" >&2; exit 2; }

if [ -z "$RUN_DIR" ]; then
    RUN_DIR="$ROOT/dist/test-runs/$(date -u +%Y%m%dT%H%M%SZ)/distro"
fi
mkdir -p "$RUN_DIR/logs" "$RUN_DIR/status" "$RUN_DIR/work"
RUN_DIR="$(cd "$RUN_DIR" && pwd)"

if [ "$WITH_ARTIFACTS" -eq 1 ] && [ -z "$ARTIFACT_DIR" ]; then
    # newest dist/release/v* dir that contains at least one file
    while IFS= read -r d; do
        [ -d "$d" ] || continue
        if [ -n "$(find "$d" -maxdepth 1 -type f -print -quit 2>/dev/null)" ]; then
            ARTIFACT_DIR="$d"
        fi
    done < <(find "$ROOT/dist/release" -maxdepth 1 -mindepth 1 -type d -name 'v*' 2>/dev/null | sort -V)
fi

have() { command -v "$1" >/dev/null 2>&1; }
log() { printf '==> %s\n' "$*" >&2; }

write_status() { # id state reason
    local id="$1" state="$2" reason="${3:-}"
    reason="$(printf '%s' "$reason" | tr '\t\n' '  ' | cut -c1-300)"
    printf '%s\t%s\t%s\n' "$state" "$id" "$reason" > "$RUN_DIR/status/$id.status"
}

find_artifact() { # kind
    local kind="$1" dir="$ARTIFACT_DIR" arch
    [ -n "$dir" ] && [ -d "$dir" ] || return 1
    arch="$(uname -m)"
    case "$kind" in
        arch)    find "$dir" -maxdepth 1 -type f -name 'package-purger-gui-*.pkg.tar.zst' ! -name '*.sig' | sort -V | tail -n1;;
        debian)  find "$dir" -maxdepth 1 -type f -name 'package-purger-gui_*_all.deb' | sort -V | tail -n1;;
        fedora)  find "$dir" -maxdepth 1 -type f -name 'package-purger-gui-*.fedora.noarch.rpm' | sort -V | tail -n1;;
        suse)    find "$dir" -maxdepth 1 -type f -name 'package-purger-gui-*.suse.noarch.rpm' | sort -V | tail -n1;;
        alpine)  find "$dir" -maxdepth 1 -type f -name 'package-purger-gui-*-noarch.apk' | sort -V | tail -n1;;
        appimage) find "$dir" -maxdepth 1 -type f -name "package-purger-gui-*-${arch}.AppImage" | sort -V | tail -n1;;
        *) return 1;;
    esac
}

write_check_script() { # path
    local path="$1"
    cat > "$path" <<'CHECKS'
#!/bin/sh
# Per-container check. Runs as container root (mapped to host user by keep-id).
set -eu

KIND="${KIND:-}"
PY="${PYTHON_CMD:-python3}"
PKG_FILE="${PKG_FILE:-}"
RUN_SOURCE="${RUN_SOURCE:-0}"

echo "== os-release =="
cat /etc/os-release || true

echo "== install runtime packages (kind=$KIND) =="
export DEBIAN_FRONTEND=noninteractive
case "$KIND" in
    arch)
        pacman -Syu --noconfirm --needed python python-pytest gtk4 libadwaita python-gobject xorg-server-xvfb >/dev/null
        ;;
    debian)
        apt-get update -qq
        apt-get install -y -qq python3 python3-pytest python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 xvfb >/dev/null
        ;;
    fedora)
        dnf -q -y install python3 python3-gobject gtk4 libadwaita >/dev/null
        if ! dnf -q -y install python3-pytest >/dev/null 2>&1; then
            dnf -q -y install python3-pip >/dev/null
            python3 -m pip install -q --break-system-packages pytest
        fi
        # Rocky/RHEL 10 dropped the Xorg server; GUI smoke is skipped there.
        dnf -q -y install xorg-x11-server-Xvfb >/dev/null 2>&1 || true
        ;;
    suse)
        zypper -nq refresh >/dev/null
        zypper -nq install python313 python313-pytest python313-gobject python313-gobject-Gdk python313-gobject-cairo libgtk-4-1 libadwaita-1-0 typelib-1_0-Adw-1 typelib-1_0-Gtk-4_0 xorg-x11-server-Xvfb >/dev/null
        PY="$(command -v python3 || command -v python3.13)"
        ;;
    alpine)
        apk add --no-cache python3 py3-pytest py3-gobject3 gtk4.0 libadwaita xvfb util-linux bash >/dev/null
        ;;
    appimage)
        IDS=" $(. /etc/os-release 2>/dev/null; echo "${ID:-} ${ID_LIKE:-}") "
        case "$IDS" in
            *debian*|*ubuntu*)
                apt-get update -qq
                apt-get install -y -qq xvfb libegl1 libgbm1 >/dev/null
                apt-get install -y -qq libfuse2t64 >/dev/null 2>&1 \
                    || apt-get install -y -qq libfuse2 >/dev/null 2>&1 || true
                ;;
            *fedora*|*rhel*)
                dnf -q -y install xorg-x11-server-Xvfb libglvnd-egl mesa-libgbm >/dev/null 2>&1 || true
                dnf -q -y install fuse-libs >/dev/null 2>&1 || true
                ;;
            *suse*|*opensuse*)
                zypper -nq refresh >/dev/null 2>&1 || true
                zypper -nq install xorg-x11-server-Xvfb Mesa-libEGL1 libgbm1 fuse3 >/dev/null 2>&1 || true
                ;;
        esac
        ;;
    *)
        echo "unknown matrix kind: $KIND" >&2
        exit 1
        ;;
esac

# Test user: uid 1000 from --userns=keep-id. Running tests as root would
# skip/alter privilege tests (askpass, sudo paths) and is not the app model.
U="$(sed -n 's/^\([^:]*\):[^:]*:1000:.*/\1/p' /etc/passwd | head -n1)"
if [ -z "$U" ]; then
    echo "uid 1000 user not found in /etc/passwd (--userns=keep-id required)" >&2
    exit 1
fi

mkdir -p /work/home/.config /work/home/.local/share /work/home/.local/state /work/home/.cache /work/home/run
chmod 700 /work/home/run
mkdir -p /tmp/.X11-unix
chmod 1777 /tmp/.X11-unix

echo "== copy repo =="
rm -rf /work/repo
mkdir -p /work/repo
for entry in /src/* /src/.[!.]*; do
    [ -e "$entry" ] || continue
    case "${entry##*/}" in
        dist|.git|.venv|__pycache__|.pytest_cache|.mypy_cache|.ruff_cache) continue;;
    esac
    cp -a "$entry" /work/repo/ || true
done
chown -R 1000:1000 /work/repo /work/home

# util-linux setpriv (Arch/Debian/Fedora/SUSE/Alpine util-linux) changes uid;
# do not override XDG_* dirs here: tests expect default $HOME-based XDG paths.
as_user() {
    setpriv --reuid=1000 --regid=1000 --clear-groups \
        env HOME=/work/home XDG_RUNTIME_DIR=/work/home/run DISPLAY="${DISPLAY_VAL}" \
        GDK_BACKEND="${DISPLAY_VAL:+x11}" GSK_RENDERER=cairo PYTHONPATH=/work/repo "$@"
}

DISPLAY_VAL=:99
echo "== start Xvfb :99 =="
if command -v Xvfb >/dev/null 2>&1; then
    rm -f /tmp/.X99-lock
    su "$U" -s /bin/sh -c 'exec Xvfb :99 -screen 0 1280x800x24 -nolisten tcp' >/work/xvfb.log 2>&1 &
    XVFB_PID=$!
    trap 'kill "$XVFB_PID" 2>/dev/null || true' EXIT
    n=0
    while [ ! -S /tmp/.X11-unix/X99 ] && [ "$n" -lt 50 ]; do n=$((n + 1)); sleep 0.2; done
    if [ ! -S /tmp/.X11-unix/X99 ]; then
        echo "Xvfb failed to start on :99" >&2
        cat /work/xvfb.log >&2 || true
        exit 1
    fi
else
    # No Xvfb package (Rocky/RHEL 10): source tests run without a display;
    # GUI launch smoke is recorded as skipped, not passed.
    echo "Xvfb not available in this image; running without a display"
    DISPLAY_VAL=""
fi

cd /work/repo
if [ "$RUN_SOURCE" = "1" ]; then
    echo "== source test suite (user $U) =="
    if [ -n "$DISPLAY_VAL" ]; then
        as_user "$PY" -m pytest -q -p no:cacheprovider
    else
        # No headless display: modules that import the GUI package cannot run.
        IGNORES=""
        for f in tests/test_*.py; do
            if grep -qE 'package_purger[.]gui|from package_purger import gui' "$f"; then
                IGNORES="$IGNORES --ignore=$f"
            fi
        done
        echo "no display: excluding GUI test modules"
        # shellcheck disable=SC2086  # word splitting builds the --ignore args
        as_user "$PY" -m pytest -q -p no:cacheprovider $IGNORES
    fi
fi

if [ "${RUN_DUMMY:-0}" = "1" ]; then
    echo "== destructive dummy package purge check =="
    PKG_KIND="$KIND" PYTHON_CMD="$PY" sh /work/repo/scripts/distro-dummy-test.sh
fi

if [ -n "$PKG_FILE" ] && [ ! -f "/pkg/$PKG_FILE" ]; then
    echo "artifact not found in container: /pkg/$PKG_FILE" >&2
    exit 1
fi

if [ -n "$PKG_FILE" ] && [ -f "/pkg/$PKG_FILE" ]; then
    echo "== install artifact: $PKG_FILE =="
    if [ -s /work/release-pub.asc ]; then
        case "$KIND" in
            arch)
                pacman-key --init >/dev/null 2>&1 || true
                pacman-key --add /work/release-pub.asc >/dev/null 2>&1 || true
                if [ -s /work/release-pub.fpr ]; then
                    pacman-key --lsign-key "$(cat /work/release-pub.fpr)" >/dev/null 2>&1 || true
                fi
                ;;
            fedora|suse) rpm --import /work/release-pub.asc >/dev/null;;
        esac
    fi
    case "$KIND" in
        arch)    pacman -U --noconfirm "/pkg/$PKG_FILE" >/dev/null;;
        debian)  apt-get install -y -qq "/pkg/$PKG_FILE" >/dev/null;;
        fedora)  dnf -q -y install "/pkg/$PKG_FILE" >/dev/null;;
        suse)    zypper -nq install "/pkg/$PKG_FILE" >/dev/null;;
        alpine)  apk add --allow-untrusted "/pkg/$PKG_FILE" >/dev/null;;
        appimage)
            cp "/pkg/$PKG_FILE" /work/app.AppImage
            chmod 755 /work/app.AppImage
            ;;
    esac

    if [ "$KIND" != "appimage" ]; then
        echo "== CLI smoke =="
        as_user "$PY" -m package_purger --help >/dev/null
        as_user "$PY" -m package_purger scan --help >/dev/null 2>&1 || true
    fi

    if [ -n "$DISPLAY_VAL" ]; then
        echo "== GUI smoke (Xvfb :99) =="
        LOG="/work/gui-smoke.log"
        set +e
        if [ "$KIND" = "appimage" ]; then
            as_user env APPIMAGE_EXTRACT_AND_RUN=1 timeout 8 /work/app.AppImage >"$LOG" 2>&1
        elif command -v package-purger-gui >/dev/null 2>&1; then
            as_user timeout 8 package-purger-gui >"$LOG" 2>&1
        else
            as_user timeout 8 "$PY" -m package_purger.gui >"$LOG" 2>&1
        fi
        rc=$?
        set -e
        cat "$LOG" || true
        if grep -Eiq 'Traceback|ModuleNotFoundError|NameError|AttributeError|ImportError' "$LOG"; then
            echo "GUI smoke FAILED: crash output" >&2
            exit 1
        fi
        case "$rc" in
            0|124|143) echo "GUI smoke OK (rc=$rc)";;
            *) echo "GUI smoke suspicious rc=$rc" >&2; exit 1;;
        esac
    else
        echo "GUI smoke SKIPPED: no Xvfb available in this image"
    fi
fi

echo "== container checks complete =="
CHECKS
}

run_row() { # id image kind tier notes
    local id="$1" image="$2" kind="$3" tier="$4" notes="$5"
    local log="$RUN_DIR/logs/$id.log" work="$RUN_DIR/work/$id"
    log "start $id ($tier, $kind, image=$image)${notes:+ — $notes}" >&2
    : > "$log"

    if ! have podman; then
        write_status "$id" SKIPPED "podman not installed"
        log "SKIPPED $id: podman not installed" >&2
        return 0
    fi

    local run_source=1 pkg="" pkg_path="" pkg_arg=() run_dummy=1
    if [ "$kind" = "appimage" ]; then
        run_source=0
        run_dummy=0
    fi
    if [ "$WITH_ARTIFACTS" -eq 1 ] || [ "$kind" = "appimage" ]; then
        pkg_path="$(find_artifact "$kind" 2>/dev/null || true)"
        if [ -z "$pkg_path" ]; then
            if [ "$kind" = "appimage" ]; then
                write_status "$id" SKIPPED "AppImage artifact not built"
            else
                write_status "$id" SKIPPED "artifact not built for kind $kind"
            fi
            log "SKIPPED $id: artifact not built ($kind)" >&2
            return 0
        fi
        pkg="$(basename "$pkg_path")"
        pkg_arg=(-v "$(dirname "$pkg_path"):/pkg:ro,Z" -e "PKG_FILE=$pkg")
    fi

    if ! podman image exists "$image" >/dev/null 2>&1; then
        printf 'image %s not local; pulling...\n' "$image" >> "$log"
        if ! timeout "$CONTAINER_TIMEOUT" podman pull -q "$image" >> "$log" 2>&1; then
            write_status "$id" SKIPPED "image unavailable: $image"
            log "SKIPPED $id: image unavailable ($image)" >&2
            return 0
        fi
    fi

    rm -rf "$work"
    mkdir -p "$work"
    write_check_script "$work/check.sh"
    chmod 755 "$work/check.sh"
    if [ -n "$pkg_path" ] && command -v gpg >/dev/null 2>&1; then
        local gpg_key_id=""
        case "$kind" in
            arch)
                if [ -f "$pkg_path.sig" ]; then
                    gpg_key_id="$(gpg --list-packets "$pkg_path.sig" 2>/dev/null \
                        | sed -nE 's/.*keyid ([0-9A-Fa-f]+).*/\1/p' | head -n1 || true)"
                fi
                ;;
            fedora|suse)
                if command -v rpm >/dev/null 2>&1; then
                    gpg_key_id="$(rpm -qp --qf '%{RSAHEADER:pgpsig}\n%{OPENPGP:pgpsig}\n' "$pkg_path" 2>/dev/null \
                        | sed -nE 's/.*Key ID ([0-9a-fA-F]+).*/\1/p' | head -n1 || true)"
                fi
                ;;
        esac
        if [ -n "$gpg_key_id" ]; then
            gpg --armor --export "$gpg_key_id" > "$work/release-pub.asc" 2>/dev/null || true
            gpg --with-colons --list-keys "$gpg_key_id" 2>/dev/null \
                | awk -F: '/^fpr:/{print $10; exit}' > "$work/release-pub.fpr" || true
            [ -s "$work/release-pub.asc" ] || rm -f "$work/release-pub.asc" "$work/release-pub.fpr"
        fi
    fi

    local py_cmd="python3"
    [ "$kind" = "arch" ] && py_cmd="python"

    set +e
    timeout "$CONTAINER_TIMEOUT" podman run --rm \
        --userns=keep-id --user 0:0 \
        --hostname "$id" \
        -v "$ROOT:/src:ro,Z" \
        -v "$work:/work:Z" \
        "${pkg_arg[@]}" \
        -e "KIND=$kind" \
        -e "PYTHON_CMD=$py_cmd" \
        -e "RUN_SOURCE=$run_source" \
        -e "RUN_DUMMY=$run_dummy" \
        -e "PKG_FILE=$pkg" \
        "$image" sh /work/check.sh >> "$log" 2>&1
    local rc=$?
    set -e

    if [ "$rc" -eq 124 ]; then
        write_status "$id" FAIL "container timed out after ${CONTAINER_TIMEOUT}s"
        log "FAIL $id: timeout" >&2
    elif [ "$rc" -ne 0 ]; then
        write_status "$id" FAIL "container exited $rc (see logs/$id.log)"
        log "FAIL $id: rc=$rc" >&2
    else
        write_status "$id" PASS "ok"
        log "PASS $id" >&2
    fi
}

# --- selection ---
ROWS=()
while IFS=$'\t' read -r id image kind tier notes; do
    [ -n "${id:-}" ] || continue
    case "$id" in \#*|id) continue;; esac
    if [ -n "$ONLY" ]; then
        matched=0
        IFS=',' read -r -a _toks <<< "$ONLY"
        for tok in "${_toks[@]}"; do
            tok="${tok// /}"
            [ -n "$tok" ] || continue
            case "$id" in "$tok"*) matched=1;; esac
        done
        [ "$matched" -eq 1 ] || continue
    fi
    ROWS+=("$id"$'\x1f'"$image"$'\x1f'"$kind"$'\x1f'"$tier"$'\x1f'"$notes")
done < "$MATRIX"

if [ "${#ROWS[@]}" -eq 0 ]; then
    echo "distro-test.sh: no matrix rows matched --only '$ONLY'" >&2
    exit 2
fi

if [ -n "$ONLY" ]; then
    IFS=',' read -r -a _toks <<< "$ONLY"
    for tok in "${_toks[@]}"; do
        tok="${tok// /}"
        [ -n "$tok" ] || continue
        hit=0
        for row in "${ROWS[@]}"; do
            rid="${row%%$'\x1f'*}"
            case "$rid" in "$tok"*) hit=1;; esac
        done
        [ "$hit" -eq 1 ] || { echo "distro-test.sh: unknown matrix id: $tok" >&2; exit 2; }
    done
fi

# --- run in bounded parallel batches ---
batch=()
for row in "${ROWS[@]}"; do
    batch+=("$row")
    if [ "${#batch[@]}" -ge "$JOBS" ]; then
        pids=()
        for item in "${batch[@]}"; do
            IFS=$'\x1f' read -r id image kind tier notes <<< "$item"
            run_row "$id" "$image" "$kind" "$tier" "$notes" &
            pids+=("$!")
        done
        for pid in "${pids[@]}"; do wait "$pid" || true; done
        batch=()
    fi
done
if [ "${#batch[@]}" -gt 0 ]; then
    pids=()
    for item in "${batch[@]}"; do
        IFS=$'\x1f' read -r id image kind tier notes <<< "$item"
        run_row "$id" "$image" "$kind" "$tier" "$notes" &
        pids+=("$!")
    done
    for pid in "${pids[@]}"; do wait "$pid" || true; done
fi

# --- aggregate in matrix order ---
SUMMARY="$RUN_DIR/distro-summary.txt"
: > "$SUMMARY"
failures=0
required_skips=0
for row in "${ROWS[@]}"; do
    IFS=$'\x1f' read -r id image kind tier notes <<< "$row"
    sf="$RUN_DIR/status/$id.status"
    if [ ! -f "$sf" ]; then
        write_status "$id" FAIL "no status recorded"
    fi
    IFS=$'\t' read -r state rid reason < "$sf"
    printf '%s\t%s\t%s\n' "$state" "$rid" "$reason" >> "$SUMMARY"
    case "$state" in
        FAIL) failures=$((failures + 1));;
        SKIPPED) [ "$tier" = "T1" ] && required_skips=$((required_skips + 1));;
    esac
done

cat "$SUMMARY"
echo "distro summary: $SUMMARY" >&2
if [ "$failures" -gt 0 ] || [ "$required_skips" -gt 0 ]; then
    exit 1
fi
exit 0
