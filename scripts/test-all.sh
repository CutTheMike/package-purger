#!/usr/bin/env bash
# test-all.sh — one local entry point for Package Purger tests.
#
# Modes:
#   --fast    host checks: pytest, ruff, pyflakes, mypy, compileall
#   --distro  container matrix (scripts/distro-test.sh)
#   --full    fast + host GUI/CLI/metadata smoke + distro matrix with artifacts
#
# Options:
#   --only LIST   pass through matrix id prefixes to distro-test.sh
#   --jobs N      parallel containers for the distro matrix (default 1)
#   --run-dir DIR override run dir (default dist/test-runs/<UTC stamp>)
#
# Every check writes a log to <run-dir>/logs/ and one PASS/FAIL/SKIPPED line
# to <run-dir>/summary.txt. Exit 0 only when all required checks pass.
# Never mounts the host repository writable into a destructive container.
set -euo pipefail

bash -n "${BASH_SOURCE[0]}" || exit 1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE=""
ONLY=""
JOBS="${JOBS:-1}"
RUN_DIR=""

usage() {
    sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --fast) MODE="fast"; shift;;
        --distro) MODE="distro"; shift;;
        --full) MODE="full"; shift;;
        --only) ONLY="${2:?--only needs LIST}"; shift 2;;
        --jobs) JOBS="${2:?--jobs needs N}"; shift 2;;
        --run-dir) RUN_DIR="${2:?--run-dir needs DIR}"; shift 2;;
        -h|--help) usage; exit 0;;
        *) echo "test-all.sh: unknown option: $1 (see --help)" >&2; exit 2;;
    esac
done

case "$JOBS" in
    ''|*[!0-9]*|0) echo "test-all.sh: --jobs must be a positive integer" >&2; exit 2;;
esac
: "${MODE:=fast}"

if [ -n "${PYTHON:-}" ]; then
    PY="$PYTHON"
elif [ -x "$ROOT/.venv/bin/python" ]; then
    PY="$ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PY="$(command -v python3)"
else
    echo "test-all.sh: no python interpreter found (set PYTHON or create .venv)" >&2
    exit 2
fi
PY="$(command -v "$PY" 2>/dev/null || printf '%s' "$PY")"

if [ -z "$RUN_DIR" ]; then
    RUN_DIR="$ROOT/dist/test-runs/$(date -u +%Y%m%dT%H%M%SZ)"
fi
mkdir -p "$RUN_DIR/logs"
RUN_DIR="$(cd "$RUN_DIR" && pwd)"
SUMMARY="$RUN_DIR/summary.txt"
: > "$SUMMARY"

FAILURES=0
TOTAL=0

record() { # state name detail
    local state="$1" name="$2" detail="${3:-}"
    detail="$(printf '%s' "$detail" | tr '\t\n' '  ' | cut -c1-200)"
    printf '%s\t%s\t%s\n' "$state" "$name" "$detail" >> "$SUMMARY"
    printf '%s %s%s\n' "$state" "$name" "${detail:+: $detail}" >&2
    TOTAL=$((TOTAL + 1))
    if [ "$state" = "FAIL" ]; then FAILURES=$((FAILURES + 1)); fi
}

last_line() { # file -> last non-empty output line (skip logged command)
    tail -n +2 "$1" 2>/dev/null | awk 'NF { line = $0 } END { print line }' || true
}

run_check() { # name cmd...
    local name="$1"; shift
    local log="$RUN_DIR/logs/$name.log"
    local rc=0
    printf '$ %s\n' "$*" > "$log"
    ( cd "$ROOT" && "$@" ) >> "$log" 2>&1 || rc=$?
    if [ "$rc" -eq 0 ]; then
        local detail
        detail="$(last_line "$log")"
        [ -n "$detail" ] || detail="ok"
        record PASS "$name" "$detail"
    else
        record FAIL "$name" "exit $rc (see logs/$name.log)"
        tail -n 15 "$log" >&2 || true
    fi
    return 0
}

run_optional_tool() { # name tool cmd...
    local name="$1" tool="$2"; shift 2
    if ! command -v "$tool" >/dev/null 2>&1; then
        record SKIPPED "$name" "$tool not installed"
        return 0
    fi
    run_check "$name" "$@"
}

run_fast() {
    run_check pot bash scripts/update-pot.sh --check
    run_check locales bash scripts/compile-locales.sh
    run_check locale-catalogs "$PY" scripts/check_locale_catalogs.py
    run_check i18n-lint "$PY" scripts/check_i18n_lint.py
    run_check pytest bash -c '
        if command -v xvfb-run >/dev/null 2>&1; then
            xvfb-run -a "$1" -m pytest -q -p no:cacheprovider
        else
            "$1" -m pytest -q -p no:cacheprovider
        fi' _ "$PY"
    run_check ruff "$PY" -m ruff check .
    run_check pyflakes "$PY" -m pyflakes package_purger
    run_check mypy "$PY" -m mypy package_purger
    run_check compileall "$PY" -m compileall -q package_purger
}

run_full_extras() {
    run_optional_tool desktop-file desktop-file-validate \
        desktop-file-validate package_purger/data/com.packagepurger.Gui.desktop
    run_optional_tool appstream appstreamcli \
        appstreamcli validate package_purger/data/com.packagepurger.Gui.metainfo.xml
    run_check cli-smoke bash -c '
        "$1" -m package_purger --help >/dev/null
        "$1" -m package_purger scan --help >/dev/null' _ "$PY"
    if ! command -v xvfb-run >/dev/null 2>&1; then
        record SKIPPED gui-smoke "xvfb-run not installed"
    else
        run_check gui-smoke env PACKAGE_PURGER_GUI= PYTHON="$PY" PATH="$ROOT/.venv/bin:$PATH" \
            bash scripts/gui-smoke-xvfb.sh 8
    fi
}

run_distro() {
    local extra=() args=()
    if [ "$MODE" = "full" ]; then extra+=(--artifacts); fi
    args=(--run-dir "$RUN_DIR/distro" --jobs "$JOBS")
    [ -n "$ONLY" ] && args+=(--only "$ONLY")
    args+=("${extra[@]}")
    local rc=0
    bash "$ROOT/scripts/distro-test.sh" "${args[@]}" > "$RUN_DIR/logs/distro-driver.log" 2>&1 || rc=$?
    local dsum="$RUN_DIR/distro/distro-summary.txt"
    if [ ! -f "$dsum" ]; then
        record FAIL distro-matrix "no distro summary (rc=$rc; see logs/distro-driver.log)"
        return 0
    fi
    local state id reason
    while IFS=$'\t' read -r state id reason; do
        [ -n "${id:-}" ] || continue
        printf '%s\t%s\t%s\n' "$state" "distro:$id" "$reason" >> "$SUMMARY"
        printf '%s distro:%s%s\n' "$state" "$id" "${reason:+: $reason}" >&2
        TOTAL=$((TOTAL + 1))
        if [ "$state" = "FAIL" ]; then FAILURES=$((FAILURES + 1)); fi
    done < "$dsum"
    if [ "$rc" -ne 0 ] && [ "$FAILURES" -eq 0 ]; then
        # required distro skipped (distro-test.sh treats T1 SKIPPED as failure)
        record FAIL distro-matrix "required distro row skipped (rc=$rc)"
    fi
}

case "$MODE" in
    fast) run_fast;;
    distro) run_distro;;
    full) run_fast; run_full_extras; run_distro;;
esac

STATUS="PASS"
if [ "$FAILURES" -gt 0 ]; then STATUS="FAIL"; fi
printf '\n%s: %d checks recorded, %d failed\n' "$STATUS" "$TOTAL" "$FAILURES"
printf 'summary: %s\n' "$SUMMARY"
if command -v notify-send >/dev/null 2>&1; then
    notify-send -a "Package Purger tests" "Package Purger tests: $STATUS" "$TOTAL checks, $FAILURES failed — $SUMMARY" 2>/dev/null || true
fi
[ "$FAILURES" -eq 0 ]
